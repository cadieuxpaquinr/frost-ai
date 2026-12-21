import json, subprocess, tempfile, unittest
from pathlib import Path
from inv.capture import replay
from inv.rtsp import receiver_command


class Stream(unittest.TestCase):
    def test_portrait_and_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "original.mp4"
            phone = root / "rotated.mov"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=160x90:rate=12:duration=2",
                    "-c:v",
                    "libx264",
                    str(src),
                ],
                check=True,
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-display_rotation:v:0",
                    "90",
                    "-i",
                    str(src),
                    "-c",
                    "copy",
                    str(phone),
                ],
                check=True,
            )
            old = phone.read_bytes()
            cfg = {"capture": {"backend": "argus", "encoder": "nvv4l2h264enc"}}
            job = replay(root, phone, cfg, 0.5, 1)
            self.assertEqual(old, phone.read_bytes())
            info = json.loads((job / "recording.json").read_text())
            self.assertEqual((info["width"], info["height"]), (90, 160))
            self.assertEqual(int(info["nb_read_packets"]), 12)
            self.assertEqual(info["transport"], "rtsp/tcp")
            self.assertTrue((job / "closed").exists())

    def test_camera_and_fixture_use_same_muxer(self):
        p = Path("job")
        url = "rtsp://127.0.0.1:8554/fixture"
        a, b = [receiver_command(url, p, local) for local in (True, False)]
        self.assertEqual(
            a[a.index("-rtsp_transport") :], b[b.index("-rtsp_transport") :]
        )
        self.assertNotIn("listen", b)

    def test_corrupt_input_is_never_finalizable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "bad.mov"
            source.write_bytes(b"corrupt")
            with self.assertRaises((ValueError, RuntimeError, subprocess.CalledProcessError)):
                replay(root, source, {})
            job, = (root / "queue").iterdir()
            self.assertTrue((job / "failed").exists())
            self.assertFalse((job / "closed").exists())
