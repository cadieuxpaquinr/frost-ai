import os, unittest
from unittest.mock import patch
from inv.profiles import load


class Azure(unittest.TestCase):
    @patch.dict(os.environ, {"FROST_REPLAY_MODE": "accelerated"}, clear=True)
    def test_profiles(self):
        for name, limit in (("cheap", 3), ("optimal", 6)):
            cfg = load(name)
            self.assertTrue(cfg["capture"]["accelerated"])
            self.assertEqual(cfg["settings"]["triton"]["azure"]["gpu_limit"], limit)
            self.assertFalse(cfg["settings"]["gpu_probes"])

    def test_broker(self):
        from inv.aks import Pool

        p = Pool()
        p.ready["detect"] = {"10.0.0.1", "10.0.0.2"}
        with p.reserve("detect", 1) as a, p.reserve("detect", 1) as b:
            self.assertNotEqual(a, b)
            r = p.report(load("cheap")["azure"])
            self.assertEqual(r["target"], dict(detect=2, visual=1, ocr=1))
        self.assertFalse(p.busy)

    def test_later_segmentation(self):
        from inv.runtime import Runtime
        from inv.flow import make_flow
        from threading import Event
        from tempfile import TemporaryDirectory

        later = Event()

        def detect(d, c):
            if d["views"][0]["path"] == "a":
                self.assertTrue(later.wait(3))
            return d

        def split(d, c):
            if d["views"][0]["path"] == "b":
                later.set()
            return {"segments": []}

        with (
            TemporaryDirectory() as root,
            patch("inv.triton_detect.run", detect),
            patch("inv.nodes.segment.run", split),
        ):
            r = Runtime(load("cheap"), root)
            r.flow = make_flow(r)
            try:
                frames = [
                    r.flow.crop(("x", "y", "z"), dict(path=p, group=0), {})
                    for p in "ab"
                ]
                for f in frames:
                    f.wait()
            finally:
                r.close()

    def test_segment_retry(self):
        from inv.segments import accept
        from inv.release import Server
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import subprocess, hashlib

        data = subprocess.check_output(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=s=128x128",
                "-frames:v",
                "2",
                "-c:v",
                "libx264",
                "-f",
                "matroska",
                "-",
            ]
        )
        with TemporaryDirectory() as d:
            s = Server({"server": {"input": "segments"}, "settings": {}}, Path(d))

            def send(i, b):
                return accept(s, "a" * 32, i, hashlib.sha256(b).hexdigest(), b)

            with self.assertRaises(ValueError):
                send(1, data)
            job = send(0, data)
            self.assertEqual(send(0, data), job)
            self.assertEqual(send(1, b""), job)
            self.assertEqual(send(1, b""), job)
            self.assertEqual(len(s.waiting), 1)
            self.assertTrue((s.folder / job / "closed").exists())

    def test_calibration(self):
        from inv.azure import recommend, distributions, rate

        self.assertEqual(len(list(distributions(6))), 15)
        rows = [
            dict(
                cost=rate(g),
                gpus=g,
                media=1,
                realtime=1,
                outputs=o,
                post=p,
                accelerated=g,
            )
            for g, o, p in [(2, 1, 2), (3, 1, 1.02), (4, 1, 1), (5, 2, 0.1)]
        ]
        self.assertEqual(recommend(rows, "cheap")["gpus"], 2)
        self.assertEqual(recommend(rows, "optimal")["gpus"], 3)

    def test_release_values_and_presets_agree(self):
        import yaml
        from pathlib import Path
        from inv.profiles import read

        for name in ("cheap", "optimal"):
            c = read(f"profiles/{name}.yaml")["azure"]
            v = yaml.safe_load(Path(f"deploy/azure/chart/{name}.yaml").read_text())
            self.assertEqual(
                (c["name"], c["detect"], c["visual"], c["gpu_limit"], c["ocr_limit"]),
                (v["profile"], v["detect"], v["visual"], v["limit"], v["ocrLimit"]),
            )

    def test_profile_override(self):
        from inv.azure import cli, Cloud

        for options, expected in (([], "optimal"), (["--profile", "cheap"], "cheap")):
            with (
                patch.dict(os.environ, {"FROST_PROFILE": "optimal"}),
                patch("sys.argv", ["inventory", "azure", "cost", *options]),
                patch.object(Cloud, "main", autospec=True) as call,
            ):
                cli()
                self.assertEqual(call.call_args.args[0].a["name"], expected)

    def test_lost_pod_releases_reservation(self):
        from inv.aks import Pool

        p = Pool()
        p.ready["visual"] = {"10.0.0.4"}
        with self.assertRaises(ConnectionError):
            with p.reserve("visual", 1):
                p.ready["visual"] = {"10.0.0.5"}
                raise ConnectionError()
        with p.reserve("visual", 1) as addr:
            self.assertEqual(addr, "10.0.0.5")

    def test_idle_checks(self):
        from inv.idle import inactive
        import io, json

        for changes, expected in (
            ({}, True),
            ({"mode": "push"}, False),
            ({"uploading": True}, False),
            ({"queued": ["s"]}, False),
        ):
            response = io.BytesIO(
                json.dumps({"mode": "file", "ready": True, **changes}).encode()
            )
            with (
                patch("inv.idle.urlopen", return_value=response),
                patch("inv.idle.key", return_value="a" * 30),
                patch("inv.idle.Path.open", create=True),
                patch("inv.idle.fcntl.flock"),
            ):
                self.assertEqual(inactive(), expected)

    def test_access_boundaries(self):
        from inv.azure import access_parameters

        group = "11111111-2222-3333-4444-555555555555"
        with patch.dict(os.environ, {"FROST_AZURE_ADMIN_GROUP": group}, clear=True):
            for network in (
                "",
                "0.0.0.0/0",
                "10.0.0.0/8",
                "8.8.8.1/24",
                "169.254.169.254/32",
            ):
                os.environ["FROST_AZURE_API_CIDRS"] = network
                with self.assertRaises(ValueError):
                    access_parameters()
            os.environ["FROST_AZURE_API_CIDRS"] = "8.8.8.8/32"
            self.assertEqual(
                access_parameters(), ["adminGroup=" + group, 'apiRanges=["8.8.8.8/32"]']
            )
            del os.environ["FROST_AZURE_ADMIN_GROUP"]
            with self.assertRaises(ValueError):
                access_parameters()

    def test_secure_provisioning(self):
        from inv.azure import Cloud
        from unittest.mock import Mock

        cloud = Cloud(Mock(profile="cheap"))
        cloud.name = "testfrost"
        cloud.az = Mock(side_effect=["", "/subscriptions/test/audit", "", ""])
        cloud.aks = Mock()
        cloud.connect = Mock()
        cloud.identity = Mock()
        with (
            patch("inv.azure.run"),
            patch("shutil.which", return_value="ok"),
            patch(
                "inv.azure.access_parameters",
                return_value=["adminGroup=g", "apiRanges=[]"],
            ),
        ):
            cloud.provision()
        args = cloud.az.call_args.args
        self.assertIn("workspaceId=/subscriptions/test/audit", args)
        self.assertIn("adminGroup=g", args)
        self.assertIn("apiRanges=[]", args)
