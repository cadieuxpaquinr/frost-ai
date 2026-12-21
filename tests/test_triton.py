import os
import unittest
from unittest.mock import patch
from inv.triton import settings


class Client(unittest.TestCase):
    def test_local_only(self):
        for url in (
            "http://example.org:18000",
            "http://localhost:1/other",
            "http://foo@localhost:1",
            "http://0.0.0.0:8000",
        ):
            with (
                patch.dict(os.environ, FROST_TRITON_URL=url),
                self.assertRaises(ValueError),
            ):
                settings()

    def test_overrides(self):
        with patch.dict(
            os.environ,
            FROST_TRITON_URL="http://localhost:18001",
            FROST_TRITON_DETECT="dino",
            FROST_TRITON_TIMEOUT="8",
        ):
            c = settings()
            self.assertEqual(c["endpoint"], "127.0.0.1:18001")
            self.assertEqual(c["models"]["detect"], "dino")
            self.assertEqual(c["timeout"], 8)

    def test_triton_profile_no_local_cuda(self):
        from inv.profiles import load
        from inv.backend import execute

        with patch.dict(os.environ, FROST_PROFILE="triton", FROST_TRITON_VISUAL="sku"):
            cfg = load()["settings"]
            self.assertEqual(cfg["triton"]["models"]["visual"], "sku")
            self.assertFalse(cfg["preload"])
            self.assertNotIn("triton", load("fast")["settings"])
            output, backend, reason = execute(
                "visual", cfg, lambda c: (c["device"], c["precision"])
            )
            self.assertEqual(output, ("cpu", "fp16"))
            self.assertEqual(backend, "triton")
            self.assertIsNone(reason)
            with self.assertRaisesRegex(RuntimeError, "cuda"):
                execute(
                    "detect", cfg, lambda _: (_ for _ in ()).throw(RuntimeError("cuda"))
                )

    def test_binary_request(self):
        import numpy as np
        from inv.triton import infer

        try:
            import tritonclient.http
        except ImportError:
            self.skipTest("optional HTTP client")
        with patch("inv.triton.connect") as connect:
            client = connect.return_value
            client.infer.return_value.as_numpy.return_value = np.zeros(
                (1, 1024), np.float32
            )
            x = np.zeros((1, 3, 256, 256), np.float16)
            result = infer(settings(), "visual", x)
            request = client.infer.call_args.args[1][0]
            self.assertEqual(request.datatype(), "FP16")
            self.assertEqual(request.name(), "INPUT__0")
            self.assertEqual(result.shape, (1, 1024))

    def test_empty_probe_is_not_an_inventory_match(self):
        from inv.triton import check

        with patch("inv.triton.connect") as connect:
            connect.return_value.is_model_ready.return_value = False
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                check(settings())

    def test_same_name_wrong_model_fails_preflight(self):
        from inv.triton import check_layout

        meta = dict(
            inputs=[dict(name="INPUT__0", datatype="FP16", shape=[-1, 3, 256, 256])],
            outputs=[dict(name="OUTPUT__0", datatype="FP32", shape=[-1, 1024])],
        )
        check_layout("visual", meta)
        with self.assertRaises(ValueError):
            check_layout("detect", meta)
        meta["outputs"][0]["shape"] = [-1, 512]
        with self.assertRaises(ValueError):
            check_layout("visual", meta)

    def test_fp16_detector_warms_up_with_fp32_wire_format(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tools.export_triton import configure

        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("frost_ground_fp16", "frost_ground"):
                configure(root, name, Path(__file__))
                config = (root / name / "config.pbtxt").read_text()
                self.assertIn('name: "INPUT__0" data_type: TYPE_FP32', config)
                self.assertIn('name: "OUTPUT__0" data_type: TYPE_FP32', config)
                self.assertEqual("model_warmup" in config, name.endswith("_fp16"))
