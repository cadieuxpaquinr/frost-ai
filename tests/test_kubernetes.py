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
