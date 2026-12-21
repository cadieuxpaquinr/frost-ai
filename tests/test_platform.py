from pathlib import Path
import tempfile, threading, shutil, unittest
from unittest.mock import patch
from inv.backend import execute, validate
from inv.recorders import command, settings
from inv.capture import record
import json


class Platform(unittest.TestCase):
    def test_fallback(self):
        def fake(cfg):
            if cfg["device"] == "cuda":
                raise RuntimeError("CUDA unavailable")
            return cfg["precision"]

        with patch("sys.stderr") as err:
            self.assertEqual(
                execute("model", {"device": "cuda"}, fake),
                ("fp32", "cpu", "CUDA unavailable"),
            )
            self.assertIn("WARNING", str(err.write.call_args_list))
        with self.assertRaises(RuntimeError):
            execute("model", {"device": "cuda", "allow_cpu_fallback": False}, fake)
        self.assertEqual(
            execute("model", {"device": "cpu"}, fake), ("fp32", "cpu", None)
        )
        with self.assertRaises(ValueError):
            validate(dict(device="cpu", precision="fp16"))
        with patch("inv.backend.ARM", True):
            with self.assertRaises(ValueError):
                validate(dict(precision="int8"))

    def test_jetson(self):
        with (
            patch("inv.backend.ARM", True),
            patch("inv.backend.JETSON") as board,
            patch("inv.backend.Path") as path,
        ):
            path.return_value.exists.return_value = False
            board.exists.return_value = True
            self.assertEqual(
                execute("model", {}, lambda c: c["precision"]), ("fp16", "cuda", None)
            )
            board.exists.return_value = False
            self.assertEqual(
                execute("model", {}, lambda c: c["precision"]), ("fp32", "cpu", None)
            )

    def test_recorders(self):
        for source, encoder in [
            ("csi://2", "x264enc"),
            ("csi://0", "nvv4l2h264enc"),
            ("/dev/video0", "libx264"),
            ("rtsp://camera", "copy"),
        ]:
            cfg = settings(source, dict(encoder=encoder))
            cmd = command(source, cfg, Path("test"), url="rtsp://127.0.0.1:5000/test")
            self.assertIn(encoder, cmd)
            if source.startswith("csi"):
                self.assertIn("sensor-id=" + source[-1], cmd)
                self.assertIn("nvarguscamerasrc", cmd)
        with self.assertRaises(ValueError):
            settings("csi://bad", {})

    @unittest.skipUnless(shutil.which("gst-launch-1.0"), "GStreamer required")
    def test_gstreamer(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            timer = threading.Timer(5, (root / "close").touch)
            timer.start()
            try:
                record(
                    root,
                    "csi://0",
                    dict(width=320, height=240, fps=12, encoder="x264enc"),
                    synthetic=True,
                )
                self.assertTrue((root / "closed").exists())
                self.assertGreaterEqual(len(list(root.glob("*.mkv"))), 2)
                self.assertAlmostEqual(
                    json.loads((root / "recording.json").read_text())["fps"],
                    12,
                    delta=1,
                )
            except Exception:
                print((root / "capture.log").read_text())
                raise
            finally:
                timer.cancel()
