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
