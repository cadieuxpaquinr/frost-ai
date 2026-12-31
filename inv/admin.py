"""Local control plane for the development listener only."""

import http.client
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import threading
import time

from inv import access, console
from inv.log import EXPORTED_LEVEL

BOOT = secrets.token_hex(8)


def access_key():
    return access.key("admin")


def allowed(handler):
    host = handler.headers.get("Host", "")
    if handler.headers.get("Origin") != "http://" + host:
        return False
    key = handler.headers.get("X-Frost-Key", "")
    return bool(key and key.isascii() and secrets.compare_digest(key, access_key()))


def reexec():
    if EXPORTED_LEVEL is None:
        os.environ.pop("FROST_LOG_LEVEL", None)
    else:
        os.environ["FROST_LOG_LEVEL"] = EXPORTED_LEVEL
    os.execv(sys.executable, [sys.executable, *sys.orig_argv[1:]])


def ready(endpoint):
    connection = http.client.HTTPConnection(endpoint, timeout=0.45)
    try:
        connection.request("GET", "/v2/health/ready")
        return connection.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def triton_launcher():
    from inv.triton import settings

    if os.getenv("FROST_PROFILE") in ("cheap", "optimal"):
        raise ValueError("Managed by Kubernetes")
    root = Path.home() / "nvidia"
    if (
        settings()["endpoint"] not in ("127.0.0.1:18000", "localhost:18000")
        or not shutil.which("tmux")
        or not (root / "stop.sh").is_file()
    ):
        raise ValueError("Restart requires the native loopback installation and tmux.")
    pidfile = root / "run/server.pid"
    launcher = Path("deploy/start-frost.sh").resolve()
    if pidfile.exists():
        pid, birth = pidfile.read_text().split()
        proc = Path("/proc") / pid
        if proc.is_dir():
            if (
                not (proc / "exe").samefile(root / "native/server/bin/tritonserver")
                or (proc / "stat").read_text().split()[21] != birth
            ):
                raise ValueError("Unrecognized Triton process.")
            args = (proc / "cmdline").read_bytes().decode().split("\0")
            if f"--model-repository={root}/models" in args:
                return root / "start.sh"
            if not any(
                a.startswith(f"--model-repository={root}/run/frost-models-")
                for a in args
            ):
                raise ValueError("Refusing to change an unmanaged Triton repository.")
        elif ready("127.0.0.1:18000"):
            raise ValueError("Unmanaged Triton server.")
    elif ready("127.0.0.1:18000"):
        raise ValueError("Unmanaged Triton server.")
    for name in (settings()["models"]["detect"], "frost_marqo"):
        model = root / "models" / name
        if (
            not (model / "1/model.pt").is_file()
            or not (model / "config.pbtxt").is_file()
        ):
            raise ValueError("Missing local Triton model " + name)
    return launcher


class Control:
    def __init__(self, dashboard, service, restart):
        self.dashboard = dashboard
        self.service = service
        self.restart = restart
        self.guard = threading.Lock()
        self.updated = 0
        self.status_lock = threading.Lock()
        self.changed = getattr(service, "status_changed", None) or threading.Event()
        self.restarting = None
        self.error = None
        access_key()

    def triton_status(self):
        from inv.triton import settings

        if os.getenv("FROST_PROFILE") in ("cheap", "optimal"):
            from inv.aks import status

            try:
                import json

                self.azure = status()
                self.azure["results"] = {
                    f.stem.removeprefix("azure-"): json.loads(f.read_text())
                    for f in Path("state").glob("azure-*.json")
                }
            except OSError:
                self.azure = {}
            return (
                "Ready"
                if self.azure and all(v["ready"] for v in self.azure["roles"].values())
                else "Offline"
            )
        with self.status_lock:
            if time.monotonic() - self.updated >= 2:
                self.online = ready(settings()["endpoint"])
                self.updated = time.monotonic()
            return "Ready" if self.online else "Offline"

    def status(self):
        state = self.service.status() if self.service else None
        return dict(
            console.profiles(),
            boot=BOOT,
            mode="Release" if state else "Web",
            frost="Online" if not state or state["ready"] else "Starting",
            triton=self.triton_status(),
            restarting=self.restarting,
            error=self.error,
        )

    def handle(self, data):
        action = data.get("action")
        with self.guard:
            if action == "settings":
                return console.settings()
            if self.restarting:
                raise ValueError("Restart already in progress.")
            if action == "labels":
                from inv.benchmarks import save_labels

                return save_labels(self.dashboard.root, data["run"], data["expected"])
            if action == "repeat":
                if self.dashboard.status()["running"]:
                    raise ValueError("Wait for current inference to finish.")
                self.dashboard.start(None, restore=data["run"])
                return {"started": True}
            if action == "edit":
                result = console.edit(data, standalone=self.service is None)
                self.dashboard.refresh_idle()
                return result
            if action != "restart" or data.get("target") not in ("frost", "triton"):
                raise ValueError("Unknown server action")
            state = self.service.status() if self.service else {}
            if (
                self.dashboard.status()["running"]
                or self.dashboard.replay_status()["running"]
                or any(state.get(k) for k in ("active", "capturing", "queued"))
                or self.service
                and self.service.uploading.locked()
            ):
                raise ValueError("Wait for current inference or uploads to finish.")
            target = data["target"]
            if target == "triton":
                launcher = triton_launcher()
                callback = lambda: self.restart_triton(launcher)
            else:
                if not self.restart:
                    raise ValueError("This listener cannot restart FROST.")
                callback = self.restart
            self.restarting = target
            self.error = None
            self.changed.set()
            threading.Timer(0.35, callback).start()
            return dict(boot=BOOT)

    def restart_triton(self, launcher):
        try:
            # A shared tmux daemon would spawn from its own privilege context.
            # Start a fresh one inheriting FROST restrictions, without user hooks.
            tmux = [
                "/usr/bin/setpriv",
                "--no-new-privs",
                "tmux",
                "-L",
                "frost-" + secrets.token_hex(16),
                "-f",
                "/dev/null",
            ]
            stop = str(Path.home() / "nvidia/stop.sh")
            subprocess.run(
                [
                    *tmux,
                    "new-session",
                    "-d",
                    "-s",
                    "frost-reload-" + BOOT,
                    "bash",
                    "-c",
                    '"$1" && exec "$2"',
                    "restart",
                    stop,
                    str(launcher),
                ],
                check=True,
                timeout=5,
            )
            for _ in range(200):
                time.sleep(1)
                if subprocess.run(
                    [*tmux, "has-session", "-t", "frost-reload-" + BOOT],
                    stderr=subprocess.DEVNULL,
                    check=False,
                ).returncode:
                    if ready("127.0.0.1:18000"):
                        return
                    break
            self.error = "Triton did not become ready. Check ~/nvidia/run/server.log."
        except (OSError, subprocess.SubprocessError):
            self.error = "Triton restart failed. Check tmux and the server log."
        finally:
            self.updated = 0
            self.restarting = None
            self.changed.set()
