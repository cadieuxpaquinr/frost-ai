import tempfile
import unittest
from pathlib import Path

from inv.profiles import load


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "unregistered.yaml"

    def test_compatibility(self):
        self.assertEqual(load(), load(config="inventory.yaml"))
        self.assertEqual(load("accuracy"), load(config="profiles/packaged.yaml"))
        self.assertEqual(load("accuracy")["settings"]["sample_hz"], 4)
        self.assertEqual(load("fast")["settings"]["sampling"], "adaptive")

    def test_standalone(self):
        self.config.write_text(Path("tests/sim.yaml").read_text())
        self.assertEqual(load(str(self.config)), load(config=self.config))

    def test_override_without_registration(self):
        overrides = "storage: test\nsettings:\n  probe_hz: 24\n  keep_warm: []\n"
        self.config.write_text(overrides)
        cfg = load("fast", self.config)
        self.assertEqual(cfg["settings"]["probe_hz"], 24)
        self.assertEqual(cfg["settings"]["sampling"], "adaptive")
        self.assertEqual(cfg["settings"]["keep_warm"], [])
        self.assertEqual(cfg["storage"], "test")
        self.config.write_text("profile: fast\n" + overrides)
        self.assertEqual(load(config=self.config), cfg)
        with self.assertRaises(ValueError):
            load("accuracy", self.config)

    def test_invalid(self):
        for value in [
            "probe_hz: 0",
            "sample_hz: .nan",
            "sampling: misspelled",
            "min_detail: -1",
            "keep_warm: detect",
            "preload: 'false'",
        ]:
            self.config.write_text(f"settings:\n  {value}\n")
            with self.subTest(value=value), self.assertRaises(ValueError):
                load("fast", self.config)
