"""Render with Helm 3. No cluster or subscription required."""

import shutil
import subprocess
import unittest
from pathlib import Path

import yaml

CHART = Path("deploy/azure/chart")


def helm(profile, *settings):
    cmd = [
        "helm",
        "template",
        "frost",
        str(CHART),
        "-n",
        "frost",
        "-f",
        str(CHART / (profile + ".yaml")),
    ]
    for setting in settings:
        cmd.extend(["--set", setting])
    return subprocess.run(cmd, capture_output=True, text=True)


@unittest.skipUnless(shutil.which("helm"), "Helm required")
class Chart(unittest.TestCase):
    def render(self, profile, *settings):
        run = helm(profile, *settings)
        self.assertEqual(run.returncode, 0, run.stderr)
        return {
            (o["kind"], o["metadata"]["name"]): o
            for o in yaml.safe_load_all(run.stdout)
            if o
        }

    def test_scaling_and_selection(self):
        for profile in ("cheap", "optimal"):
            for fixed in (True, False):
                objs = self.render(profile, "fixed=" + str(fixed).lower())
                for obj in objs.values():
                    self.assertEqual(
                        obj["metadata"]["labels"]["app.kubernetes.io/instance"], "frost"
                    )
                for role in ("detect", "visual", "ocr"):
                    name = "frost-" + role
                    spec = objs["Deployment", name]["spec"]
                    labels = spec["template"]["metadata"]["labels"]
                    self.assertTrue(
                        objs["Service", name]["spec"]["selector"].items()
                        <= labels.items()
                    )
                    self.assertEqual("replicas" in spec, fixed)
                    self.assertEqual(("ScaledObject", name) in objs, not fixed)

    def test_invalid_values(self):
        for value in (
            "detect=0",
            "detect=3",
            "limit=4",
            "ocr=3",
            "input=push",
            "tag=latest",
            "input=segments,cameraCIDR=0.0.0.0/0",
            "clientId=orphan",
            "visaul=2",
        ):
            with self.subTest(value=value):
                self.assertNotEqual(helm("cheap", value).returncode, 0)

    def test_restricted_security_and_credentials(self):
        objs = self.render("cheap", "clientId=test,clusterId=test")
        for (kind, name), obj in objs.items():
            if kind != "Deployment":
                continue
            pod = obj["spec"]["template"]["spec"]
            self.assertFalse(pod["automountServiceAccountToken"])
            self.assertTrue(pod["securityContext"]["runAsNonRoot"])
            self.assertEqual(
                pod["securityContext"]["seccompProfile"]["type"], "RuntimeDefault"
            )
            for c in pod["containers"]:
                self.assertFalse(c["securityContext"]["allowPrivilegeEscalation"])
                self.assertEqual(c["securityContext"]["capabilities"]["drop"], ["ALL"])
                mounts = {m["name"] for m in c.get("volumeMounts", [])}
                self.assertEqual("discovery" in mounts, c["name"] == "broker")
        meta = objs["Deployment", "frost"]["spec"]["template"]["metadata"]
        self.assertEqual(
            meta["annotations"]["azure.workload.identity/skip-containers"], "broker"
        )

    def test_camera_exposure(self):
        for mode, port in (("file", None), ("segments", 22332), ("push", 8554)):
            objs = self.render("optimal", "input=" + mode, "cameraCIDR=10.2.3.0/24")
            rules = objs["NetworkPolicy", "frost-pipeline"]["spec"]["ingress"]
            self.assertEqual(("Service", "frost-push") in objs, bool(port))
            self.assertEqual(len(rules), 2 if port else 1)
            if port:
                svc = objs["Service", "frost-push"]["spec"]
                self.assertEqual(svc["ports"][0]["port"], port)
                self.assertEqual(rules[-1]["ports"][0]["port"], port)
                self.assertEqual(
                    rules[-1]["from"][0]["ipBlock"]["cidr"],
                    svc["loadBalancerSourceRanges"][0],
                )

    def test_resource_and_health_contracts(self):
        objs = self.render("optimal")
        for (kind, name), obj in objs.items():
            if kind != "Deployment":
                continue
            for c in obj["spec"]["template"]["spec"]["containers"]:
                with self.subTest(deployment=name, container=c["name"]):
                    self.assertTrue(
                        {"cpu", "memory"} <= c["resources"]["requests"].keys()
                    )
                    limits = c["resources"]["limits"]
                    self.assertIn("memory", limits)
                    gpu = name in ("frost-visual", "frost-detect")
                    self.assertEqual(limits.get("nvidia.com/gpu", 0), int(gpu))
                    self.assertTrue(
                        {"startupProbe", "readinessProbe", "livenessProbe"} <= c.keys()
                    )
                    self.assertNotIn("release.pid", str(c["readinessProbe"]))

    def test_pinned_artifacts(self):
        from unittest.mock import Mock
        from inv.azure import Cloud

        cloud = Cloud(Mock(profile="cheap"))
        cloud.az = Mock(return_value="sha256:" + "a" * 64)
        for profile in ("cheap", "optimal"):
            objs = self.render(profile, cloud.image_pins)
            for (kind, _), obj in objs.items():
                if kind == "Deployment":
                    for c in obj["spec"]["template"]["spec"]["containers"]:
                        self.assertTrue(
                            c["image"].endswith("@" + cloud.az.return_value)
                        )
        self.assertEqual(cloud.az.call_count, 3)
        self.assertNotEqual(helm("cheap", "digests.pipeline=missing").returncode, 0)

    def test_canonical_camera_networks(self):
        for cidr in (
            "192.168.001.0/24",
            "10.1.2.3/24",
            "10.2.256.0/24",
            "10.0.0.64/25",
        ):
            self.assertNotEqual(
                helm("cheap", "input=push", "cameraCIDR=" + cidr).returncode, 0, cidr
            )
        for cidr in ("10.0.0.64/26", "10.0.0.3/32", "172.16.0.0/12"):
            self.render("cheap", "input=push", "cameraCIDR=" + cidr)

    def test_egress(self):
        objs = self.render("cheap")
        models = objs["NetworkPolicy", "inference"]["spec"]
        self.assertIn("Egress", models["policyTypes"])
        self.assertEqual(models["egress"], [])
        for role in ("ocr", "detect", "visual"):
            container = objs["Deployment", "frost-" + role]["spec"]["template"]["spec"][
                "containers"
            ][0]
            self.assertTrue(container["securityContext"]["readOnlyRootFilesystem"])
        pipeline = objs["NetworkPolicy", "frost-pipeline"]["spec"]
        self.assertIn("Egress", pipeline["policyTypes"])
        rules = pipeline["egress"]
        self.assertEqual(
            set(p["port"] for r in rules for p in r["ports"]), {53, 443, 8000, 8002}
        )
        public = [r for r in rules if "ipBlock" in r["to"][0]]
        self.assertEqual(len(public), 1)
        self.assertEqual(public[0]["ports"], [{"port": 443}])
        self.assertIn("169.254.0.0/16", public[0]["to"][0]["ipBlock"]["except"])
