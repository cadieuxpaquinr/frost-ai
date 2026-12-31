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
