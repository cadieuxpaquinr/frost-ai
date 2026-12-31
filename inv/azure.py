"""Workstation deployment client. No Azure credentials in inference containers."""

import argparse, json, os, re, subprocess, time, sys
from pathlib import Path
from inv.profiles import read
from inv.capture import write

ROOT = Path("deploy/azure")
RESULTS = Path("results/azure")
TAG = "0.14.0"


def access_parameters():
    """Reject missing or ambiguous access boundaries before creating resources."""
    from ipaddress import IPv4Network
    from uuid import UUID

    try:
        group = UUID(os.environ["FROST_AZURE_ADMIN_GROUP"])
        if not group.int:
            raise ValueError
    except (KeyError, ValueError) as exc:
        raise ValueError(
            "Set FROST_AZURE_ADMIN_GROUP to the Entra administrator group object ID"
        ) from exc
    try:
        ranges = [
            IPv4Network(value.strip())
            for value in os.environ["FROST_AZURE_API_CIDRS"].split(",")
        ]
        if any(
            not net.prefixlen or not net.is_global or net.is_multicast for net in ranges
        ):
            raise ValueError
    except (KeyError, ValueError) as exc:
        raise ValueError(
            "Set FROST_AZURE_API_CIDRS to comma-separated public administrator egress networks"
        ) from exc
    return [
        "adminGroup=" + str(group),
        "apiRanges=" + json.dumps([str(net) for net in ranges]),
    ]


def rate(gpus):
    return round(1.0994 + 0.836 * gpus, 4)


def distributions(limit):
    for total in range(2, limit + 1):
        for d in range(1, total):
            yield d, total - d


def recommend(rows, profile):
    if not rows:
        raise ValueError("No samples")
    good = [
        r
        for r in rows
        if r["outputs"] == rows[0]["outputs"] and r["realtime"] <= 1.5 * r["media"]
    ]
    if not good:
        raise ValueError("No equivalent real-time configuration")
    if profile == "cheap":
        return min(good, key=lambda r: (r["cost"], r["post"]))
    best = min(r["post"] for r in good)
    return min(
        (r for r in good if r["post"] <= best * 1.025),
        key=lambda r: (r["gpus"], r["accelerated"]),
    )


def inside(runs):
    from inv.aks import status
    from inv.dashboard import Dashboard
    from inv.benchmarks import summary
    import sqlite3
    from contextlib import closing

    root = Path("state/development").resolve()
    dash = Dashboard(root)
    output = []
    for _ in range(runs):
        initial = status()
        dash.start(None)
        if dash.proc.wait():
            raise RuntimeError("Check development run.log")
        folder = root / dash.pointer.read_text()
        row = summary(folder)
        clips = row["clips"]
        if len(clips) != 5:
            raise RuntimeError("Incomplete suite")
        outputs = []
        for n in (1, 2, 3):
            with closing(
                sqlite3.connect(folder / f"scenario-{n}/inventory.sqlite")
            ) as con:
                for (data,) in con.execute(
                    "select data from sessions where final=1 order by id"
                ):
                    s = json.loads(data)
                    outputs.append(
                        [
                            sorted(
                                [
                                    x.get("sku") or "",
                                    x.get("state"),
                                    x.get("needs_review", False),
                                ]
                                for x in s["inventory"]
                            ),
                            s.get("needs_review", False),
                            [
                                {k: v for k, v in c.items() if k != "id"}
                                for c in s["changes"]
                            ],
                        ]
                    )
        if len(outputs) != 5:
            raise ValueError("Missing finalized inventory")
        cost = round(status()["cost"] - initial["cost"], 4)
        mode = os.getenv("FROST_REPLAY_MODE", "realtime")
        write(
            Path("state") / f"azure-{initial['profile']}-{mode}.json",
            dict(elapsed=row["elapsed"], cost=cost),
        )
        output.append(
            dict(
                estimated_cad=cost,
                elapsed=row["elapsed"],
                media=sum(c["media"] for c in clips),
                post=[c["post"] for c in clips],
                outputs=outputs,
            )
        )
    print(json.dumps(output))


def run(*cmd, capture=False):
    proc = subprocess.run(
        list(map(str, cmd)),
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    )
    return proc.stdout.strip() if capture else None


class Cloud:
    def __init__(self, o):
        self.o = o
        self.a = read(f"profiles/{o.profile}.yaml")["azure"]
        self.name = os.getenv("FROST_AZURE_NAME", "")
        self.group = self.name + "-compute"
        self.data = self.name + "-data"
        self.registry = self.name + ".azurecr.io"

    def az(self, *args):
        return run("az", *args, "--only-show-errors", "-o", "tsv", capture=True)

    def aks(self, cmd, *args):
        return self.az("aks", cmd, "-g", self.group, "-n", self.name, *args)

    def k(self, *args, capture=False):
        return run("kubectl", "-n", "frost", *args, capture=capture)

    def connect(self):
        RESULTS.mkdir(parents=True, exist_ok=True)
        config = str((RESULTS / (self.name + ".kube")).resolve())
        os.environ["KUBECONFIG"] = config
        self.aks(
            "get-credentials",
            "--file",
            config,
            "--overwrite-existing",
            "--format",
            "exec",
        )
        os.chmod(config, 0o600)
        if self.aks("show", "--query", "aadProfile.managed").lower() == "true":
            run(
                "kubelogin",
                "convert-kubeconfig",
                "--kubeconfig",
                config,
                "-l",
                "azurecli",
            )

    def provision(self):
        import shutil

        params = access_parameters()
        for tool in ("az", "kubectl", "kubelogin", "helm"):
            if not shutil.which(tool):
                raise ValueError(f"Install {tool} before provisioning")
        workspace = ""
        for g, f in ((self.data, "data"), (self.group, "main")):
            self.az("group", "create", "-n", g, "-l", "canadacentral")
            output = self.az(
                "deployment",
                "group",
                "create",
                "-g",
                g,
                "--template-file",
                ROOT / (f + ".bicep"),
                "--parameters",
                "name=" + self.name,
                *(
                    ["--query", "properties.outputs.workspaceId.value"]
                    if f == "data"
                    else [*params, "workspaceId=" + workspace]
                ),
            )
            if f == "data":
                workspace = output
                if not workspace.startswith("/subscriptions/"):
                    raise RuntimeError("Missing audit workspace ID")
        self.aks("update", "--attach-acr", self.name)
        self.connect()
        run(
            "helm",
            "upgrade",
            "--install",
            "nvidia",
            "nvidia-device-plugin",
            "--repo",
            "https://nvidia.github.io/k8s-device-plugin",
            "--version",
            "0.17.3",
            "-n",
            "kube-system",
            "--set",
            "nodeSelector.agentpool=gpu",
            "--atomic",
            "--timeout",
            "10m",
        )
        run(
            "kubectl",
            "wait",
            "node",
            "-l",
            "agentpool=gpu",
            r"--for=jsonpath={.status.allocatable.nvidia\.com/gpu}=1",
            "--timeout=10m",
        )
        if not run(
            "kubectl",
            "get",
            "namespace",
            "frost",
            "--ignore-not-found",
            "-o",
            "name",
            capture=True,
        ):
            run("kubectl", "create", "-f", ROOT / "namespace.yaml")
        self.identity()

    def identity(self):
        scope = self.aks("show", "--query", "id")
        issuer = self.aks("show", "--query", "oidcIssuerProfile.issuerUrl")
        args = ["-g", self.group, "-n", "idle"]
        principal = self.az("identity", "create", *args, "--query", "principalId")
        self.az(
            "identity",
            "federated-credential",
            "create",
            "-g",
            self.group,
            "--identity-name",
            "idle",
            "-n",
            "frost",
            "--issuer",
            issuer,
            "--subject",
            "system:serviceaccount:frost:frost",
            "--audiences",
            "api://AzureADTokenExchange",
        )
        role = "FrostStop-" + self.name
        if not self.az(
            "role", "definition", "list", "--name", role, "--query", "[].name"
        ):
            self.az(
                "role",
                "definition",
                "create",
                "--role-definition",
                json.dumps(
                    dict(
                        Name=role,
                        IsCustom=True,
                        Description="Stop benchmark only",
                        Actions=[
                            "Microsoft.ContainerService/managedClusters/stop/action"
                        ],
                        AssignableScopes=[scope.split("/providers/")[0]],
                    )
                ),
            )
        self.az(
            "role",
            "assignment",
            "create",
            "--assignee-object-id",
            principal,
            "--assignee-principal-type",
            "ServicePrincipal",
            "--role",
            role,
            "--scope",
            scope,
        )

    def build(self):
        self.az("acr", "login", "-n", self.name)
        models = Path(os.getenv("FROST_MODELS", "~/nvidia/models")).expanduser()
        for role, model in (
            ("pipeline", None),
            ("detect", "frost_ground_fp16"),
            ("visual", "frost_marqo"),
        ):
            image = f"{self.registry}/{role}:{TAG}"
            if model:
                import tempfile, shutil

                with tempfile.TemporaryDirectory() as d:
                    path = Path(d) / model
                    (path / "1").mkdir(parents=True)
                    for f in ("config.pbtxt", "1/model.pt"):
                        shutil.copyfile(models / model / f, path / f)
                    run(
                        "docker",
                        "build",
                        "-f",
                        ROOT / "model.Dockerfile",
                        "--build-arg",
                        "MODEL=" + model,
                        "-t",
                        image,
                        d,
                    )
            else:
                run("docker", "build", "-f", ROOT / "Dockerfile", "-t", image, ".")
            run("docker", "push", image)

    @property
    def image_pins(self):
        if not hasattr(self, "_pins"):
            pins = []
            for name in ("pipeline", "detect", "visual"):
                digest = self.az(
                    "acr",
                    "repository",
                    "show",
                    "--name",
                    self.name,
                    "--image",
                    f"{name}:{TAG}",
                    "--query",
                    "digest",
                )
                if not re.fullmatch("sha256:[0-9a-f]{64}", digest):
                    raise ValueError(f"Missing manifest digest for {name}:{TAG}")
                pins.append(f"digests.{name}={digest}")
            self._pins = ",".join(pins)
        return self._pins

    def deploy(self, pair=None):
        a = self.a
        d, v = pair or (a["detect"], a["visual"])
        if not pair and self.o.tuned:
            best = json.loads((RESULTS / (self.o.profile + ".json")).read_text())
            d, v = best["detect"], best["visual"]
            if (d, v) not in distributions(a["gpu_limit"]):
                raise ValueError("Invalid tuned distribution")
        scope = self.aks("show", "--query", "id")
        client = self.az(
            "identity", "show", "-g", self.group, "-n", "idle", "--query", "clientId"
        )
        run(
            "helm",
            "upgrade",
            "--install",
            "frost",
            ROOT / "chart",
            "-n",
            "frost",
            "--create-namespace",
            "-f",
            ROOT / "chart" / (self.o.profile + ".yaml"),
            "--set",
            f"registry={self.registry},detect={d},visual={v},fixed={str(bool(pair)).lower()},ocr={a['ocr_limit'] if pair else 1}",
            "--set-string",
            f"clientId={client},clusterId={scope},{self.image_pins}",
            "--atomic",
            "--wait",
            "--timeout",
            "20m",
        )
        # Helm can finish before KEDA applies the warm replica floors.
        minimum = {"detect": d, "visual": v, "ocr": a["ocr_limit"] if pair else 1}
        deadline = time.monotonic() + 900
        while True:
            data = json.loads(
                self.k(
                    "get",
                    "deployments",
                    "-l",
                    "inference=true",
                    "-o",
                    "json",
                    capture=True,
                )
            )
            ready = {
                item["metadata"]["name"]: item.get("status", {}).get(
                    "availableReplicas", 0
                )
                for item in data["items"]
            }
            if all(
                ready.get("frost-" + role, 0) >= count
                for role, count in minimum.items()
            ):
                break
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Waiting for model capacity {minimum}, available {ready}"
                )
            time.sleep(3)

    def execute(self, *args, capture=False):
        return self.k(
            "exec", "deployment/frost", "-c", "pipeline", "--", *args, capture=capture
        )

    def stage(self):
        storage = ["--account-name", self.name, "--auth-mode", "login"]
        self.az("storage", "container", "create", "--name", "inputs", *storage)
        self.execute("mkdir", "-p", "state/assets")
        pod = self.k(
            "get",
            "pods",
            "-l",
            "role=pipeline",
            "-o",
            "jsonpath={.items[0].metadata.name}",
            capture=True,
        )
        for f in [
            Path("state/fridge/index/L-fp16.npz"),
            *[Path(f"photos/custom/IMG_088{i}.mov") for i in range(3, 8)],
        ]:
            self.az(
                "storage",
                "blob",
                "upload",
                *storage,
                "-c",
                "inputs",
                "-f",
                f,
                "-n",
                f.name,
                "--overwrite",
                "--no-progress",
            )
            self.k("cp", f, pod + ":/app/state/assets/" + f.name, "-c", "pipeline")

    def bench(self, mode):
        return json.loads(
            self.execute(
                "env",
                "FROST_REPLAY_MODE=" + mode,
                ".venv/bin/python",
                "-m",
                "inv.azure",
                self.o.runs,
                capture=True,
            ).splitlines()[-1]
        )

    def calibrate(self):
        import statistics

        rows = []
        for d, v in distributions(self.a["gpu_limit"]):
            started = time.monotonic()
            self.deploy((d, v))
            setup = time.monotonic() - started
            real = self.bench("realtime")
            fast = self.bench("accelerated")
            if any(x["outputs"] != real[0]["outputs"] for x in real + fast):
                raise ValueError("Recognition mismatch")
            posts = sorted(p for r in real for p in r["post"])
            avg = statistics.mean(r["elapsed"] for r in fast)
            rows.append(
                dict(
                    detect=d,
                    visual=v,
                    gpus=d + v,
                    outputs=real[0]["outputs"],
                    post=posts[(95 * len(posts) - 1) // 100],
                    realtime=statistics.mean(r["elapsed"] for r in real),
                    media=real[0]["media"],
                    accelerated=avg,
                    cost=rate(d + v) * (avg + setup / self.o.runs) / 3600,
                )
            )
            write(RESULTS / (self.o.profile + "-sweep.json"), rows)
        best = recommend(rows, self.o.profile)
        write(RESULTS / (self.o.profile + ".json"), best)
        self.execute(
            ".venv/bin/python",
            "-c",
            "from pathlib import Path; import sys,json; from inv.capture import write; write(Path(sys.argv[1]),json.loads(sys.argv[2]))",
            "state/azure-" + self.o.profile + "-recommendation.json",
            json.dumps({k: best[k] for k in ("detect", "visual", "cost")}),
        )
        print(json.dumps(best))

    def main(self):
        o = self.o
        cmd = o.action
        a = self.a
        print(
            f"{o.profile}: CAD {rate(a['detect'] + a['visual']):.4f}/h initial, {rate(a['gpu_limit']):.4f}/h ceiling, compute only",
            flush=True,
        )
        if cmd == "cost":
            return
        if cmd == "compare":
            for k in ("cheap", "optimal"):
                print(k, (RESULTS / (k + ".json")).read_text())
            return
        if not re.fullmatch("[a-z][a-z0-9]{4,22}", self.name):
            raise ValueError(
                "Set FROST_AZURE_NAME to a unique lowercase alphanumeric prefix"
            )
        if cmd == "provision":
            return self.provision()
        if cmd == "build":
            return self.build()
        if cmd == "destroy" and not o.keep_data:
            raise ValueError("Only --keep-data teardown is supported")
        state = self.aks("show", "--query", "powerState.code")
        if cmd == "status":
            print(state)
        if state == "Stopped":
            if cmd in ("status", "stop"):
                return
            self.aks("start")
        self.connect()
        if state == "Stopped":
            self.k("rollout", "status", "deployment/frost", "--timeout=20m")
        if cmd == "status":
            return self.k("get", "pods", "-o", "wide")
        if cmd not in ("status", "stop"):
            current = self.k(
                "get",
                "deployment",
                "frost",
                "--ignore-not-found",
                "-o",
                "name",
                capture=True,
            )
            if current:
                self.execute(".venv/bin/python", "-m", "inv.idle", "check")
        if cmd == "destroy":
            volume = self.k(
                "get",
                "pvc",
                "inventory",
                "-o",
                "jsonpath={.spec.volumeName}",
                capture=True,
            )
            disk = self.k(
                "get",
                "pv",
                volume,
                "-o",
                "jsonpath={.spec.csi.volumeHandle}",
                capture=True,
            )
            if not disk:
                raise ValueError("Missing inventory disk")
            self.aks("stop")
            self.az(
                "snapshot",
                "create",
                "-g",
                self.data,
                "-n",
                "inventory-" + str(int(time.time())),
                "--source",
                disk,
            )
            return run("az", "group", "delete", "-n", self.group)
        if cmd == "stop":
            self.execute(".venv/bin/python", "-m", "inv.idle", "check")
            return self.aks("stop")
        if cmd == "stage":
            return self.stage()
        if cmd == "start":
            return self.deploy()
        try:
            if cmd == "calibrate":
                self.calibrate()
            else:
                self.deploy()
                data = self.bench(o.mode)
                write(RESULTS / f"{o.profile}-{o.mode}.json", data)
                print(json.dumps(data))
        finally:
            if o.profile == "cheap":
                self.execute(".venv/bin/python", "-m", "inv.idle", "check")
                self.aks("stop")
            elif cmd == "calibrate":
                self.deploy()


def cli():
    p = argparse.ArgumentParser(prog="inventory azure")
    p.add_argument(
        "action",
        choices="provision build start stop status stage destroy benchmark calibrate compare cost".split(),
    )
    from inv.master import document

    selected = os.getenv("FROST_PROFILE") or document().get("profile")
    p.add_argument(
        "--profile",
        choices=("cheap", "optimal"),
        default="optimal" if selected == "optimal" else "cheap",
    )
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--mode", choices=("realtime", "accelerated"), default="realtime")
    p.add_argument("--tuned", action="store_true")
    p.add_argument("--keep-data", action="store_true")
    o = p.parse_args(sys.argv[2:])
    if o.runs < 1:
        p.error("Positive runs required")
    Cloud(o).main()


if __name__ == "__main__":
    inside(int(sys.argv[1]))
