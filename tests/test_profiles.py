import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from inv.profiles import load


class Profiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = Path(tmp.name) / "unregistered.yaml"
        self.enterContext(patch("inv.master.MASTER", Path(tmp.name) / "config.yaml"))

    def test_compatibility(self):
        self.assertEqual(load(), load(config="inventory.yaml"))
        self.assertEqual(load("Legacy_00"), load(config="profiles/packaged.yaml"))
        self.assertEqual(load("Legacy_00")["settings"]["sample_hz"], 4)
        self.assertEqual(load("fast")["settings"]["sampling"], "adaptive")

    def test_triton_crop_dispatch(self):
        settings = load("triton")["settings"]
        self.assertTrue(settings["parallel_crops"])
        self.assertFalse(settings["eager_crops"])
        with patch.dict(
            "os.environ", FROST_PARALLEL_CROPS="false", FROST_EAGER_CROPS="true"
        ):
            settings = load("triton")["settings"]
            self.assertFalse(settings["parallel_crops"])
            self.assertTrue(settings["eager_crops"])

    def test_decoder_modes(self):
        self.config.write_text("settings:\n  decoder: auto\n")
        self.assertEqual(load("fast", self.config)["settings"]["decoder"], "auto")
        with patch.dict("os.environ", FROST_DECODER="nvdec"):
            self.assertEqual(load("fast", self.config)["settings"]["decoder"], "nvdec")
            with self.assertRaisesRegex(ValueError, "adaptive"):
                load("Legacy_00")
        with patch.dict("os.environ", FROST_DECODER="unsupported"):
            with self.assertRaisesRegex(ValueError, "decoder"):
                load("fast")

    def test_sample_slots(self):
        from inv.dev_run import stages

        self.config.write_text("settings:\n  sample_slots: 2\n")
        self.assertEqual(stages(load("fast", self.config)["settings"])["sample"], 2)
        with patch.dict("os.environ", FROST_SAMPLE_SLOTS="4"):
            self.assertEqual(stages(load("fast", self.config)["settings"])["sample"], 4)
            self.assertEqual(stages(load("Legacy_00")["settings"])["sample"], 1)
        with patch.dict("os.environ", FROST_SAMPLE_SLOTS="0"):
            self.assertEqual(stages(load("fast", self.config)["settings"])["sample"], 1)
        for value in ("5", "-1", "true", "1.5"):
            with patch.dict("os.environ", FROST_SAMPLE_SLOTS=value):
                with self.assertRaises(ValueError):
                    load("fast")

    def test_balanced_triton(self):
        with patch("platform.machine", return_value="aarch64"):
            self.assertEqual(load("triton")["settings"]["decoder"], "cpu")
            self.assertFalse(load("triton")["settings"]["gpu_probes"])
            self.assertEqual(load("triton")["settings"]["sample_slots"], 0)
        with patch("platform.machine", return_value="x86_64"):
            cfg = load("triton")
            self.assertTrue(cfg["settings"]["low_memory"])
            self.assertEqual(cfg["settings"]["decoder"], "auto")
            self.assertTrue(cfg["settings"]["gpu_probes"])
            self.assertEqual(cfg["settings"]["sample_slots"], 2)
            with patch.dict("os.environ", FROST_GPU_PROBES="false"):
                self.assertFalse(load("triton")["settings"]["gpu_probes"])
            self.assertTrue(cfg["capture"]["low_memory"])
            with patch.dict("os.environ", FROST_LOW_MEMORY="false"):
                self.assertFalse(load("triton").get("capture", {}).get("low_memory"))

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
            load("Legacy_00", self.config)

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

    def test_platform_ocr_defaults(self):
        from inv.backend import execute

        for arch in ("x86_64", "AMD64", "aarch64"):
            with self.subTest(arch=arch), patch("platform.machine", return_value=arch):
                for name, old_reader, old_min in (
                    ("general", "server", 1),
                    ("fast", "mobile", 2),
                    ("triton", "mobile", 2),
                    ("Legacy_00", "server", 1),
                ):
                    c = load(name)["settings"]
                    if arch == "aarch64" or name == "Legacy_00":
                        self.assertEqual(c["reader"], old_reader)
                        self.assertEqual(c.get("background_min_text", 1), old_min)
                        self.assertEqual(
                            c.get("ocr_backend"), "triton" if name == "triton" else None
                        )
                        if name == "general":
                            self.assertNotIn("background_similarity_floor", c)
                        continue
                    self.assertEqual(
                        (c["reader"], c["ocr_backend"], c["background_min_text"]),
                        ("v6-small", "cpu", 6),
                    )
                    self.assertEqual(c["background_similarity_floor"], 0.4)
                    self.assertEqual(
                        execute("ocr", c, lambda x: x["device"]), ("cpu", "cpu", None)
                    )
                    self.assertEqual(
                        execute("detect", dict(c, device="cuda"), lambda x: None)[1],
                        "triton" if name == "triton" else "cuda",
                    )
                    if name == "triton":
                        self.assertEqual(c["triton"]["cpu_reader"], "v6-small")
                        self.assertEqual(c["ocr_workers"], 4)
                        self.assertEqual(c["ocr_threads"], 3)
                        self.assertTrue(c["follow_segments"])

    def test_x64_overrides(self):
        import os

        with patch("platform.machine", return_value="x86_64"):
            self.config.write_text(
                "settings:\n  reader: mobile\n  background_min_text: 2\n"
            )
            c = load("triton", self.config)["settings"]
            self.assertEqual(
                (c["reader"], c["ocr_backend"], c["background_min_text"]),
                ("mobile", "triton", 2),
            )
            with patch.dict(
                os.environ,
                FROST_OCR_READER="v6-tiny",
                FROST_OCR_BACKEND="auto",
                FROST_BACKGROUND_MIN_TEXT="4",
            ):
                c = load("fast", self.config)["settings"]
                self.assertEqual(
                    (c["reader"], c["ocr_backend"], c["background_min_text"]),
                    ("v6-tiny", "auto", 4),
                )

    def test_catalog_env_overrides(self):

        env = dict(
            FROST_GALLERY="/tmp/custom",
            FROST_CATALOG_CACHE="0",
            FROST_CATALOG_TOP_K="7",
            FROST_INVENTORY_BARCODE_FIRST="false",
            FROST_HISTORY_BONUS="0",
            FROST_ALWAYS_OCR="1",
            FROST_OCR_GAP="0.2",
        )
        with patch.dict("os.environ", env):
            for profile in ("general", "fast", "Legacy_00", "triton"):
                settings = load(profile)["settings"]
                self.assertFalse(settings["inventory_barcode_first"])
                self.assertFalse(settings["catalog_cache"])
                self.assertEqual(settings["history_bonus"], 0)
                self.assertEqual(settings["gallery"], "/tmp/custom")
                self.assertEqual(settings["catalog_top_k"], 7)
                self.assertTrue(settings["always_ocr"])
                self.assertEqual(settings["ocr_gap"], 0.2)
        for key, value in (
            ("HISTORY_BONUS", "nan"),
            ("HISTORY_BONUS", "0.04"),
            ("INVENTORY_BARCODE_FIRST", "maybe"),
            ("CATALOG_CACHE", ""),
            ("OCR_GAP", "-1"),
            ("CATALOG_TOP_K", "1"),
        ):
            with (
                patch.dict("os.environ", {"FROST_" + key: value}),
                self.assertRaises(ValueError),
            ):
                load("fast")

    def test_spatial_controls(self):

        env = dict(
            FROST_SPATIAL_TRACKING="1",
            FROST_OPTICAL_FLOW="false",
            FROST_OCCLUSION_TRACKING="0",
            FROST_REUSE_RECOGNITION="false",
            FROST_PROBE_HZ="16",
            FROST_REID_SIMILARITY="0.99",
            FROST_OCCLUSION_MIN="0.92",
            FROST_OCCLUSION_ENTRY="0.42",
            FROST_FLOW_MIN_MOTION="0.09",
            FROST_CONFIRMATION_SESSIONS="3",
            FROST_REUSE_DELTA="1",
        )
        with patch.dict("os.environ", env):
            c = load("fast")["settings"]
            for key, value in env.items():
                self.assertEqual(
                    c[key[6:].lower()], False if value == "false" else float(value)
                )
        for key, value in (
            ("OCCLUSION_MIN", ".2"),
            ("REID_SIMILARITY", "nan"),
            ("SPATIAL_TRACKING", "maybe"),
            ("CONFIRMATION_SESSIONS", "1.5"),
        ):
            with (
                patch.dict("os.environ", {"FROST_" + key: value}),
                self.assertRaises(ValueError),
            ):
                load("fast")
