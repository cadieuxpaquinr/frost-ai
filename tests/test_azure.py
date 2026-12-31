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
