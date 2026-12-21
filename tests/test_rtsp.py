import json, subprocess, tempfile, unittest
from pathlib import Path
from inv.capture import replay
from inv.rtsp import cleanup, endpoint, receiver_command, wait_listen


class Stream(unittest.TestCase):
    def test_camera_keyframes_keep_all_recorded_packets(self):
        self.check_push(camera=True)

    def test_push_with_reordered_h264_frames(self):
        self.check_push(camera=False)

    def check_push(self, camera):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            url = endpoint()
            receiver = subprocess.Popen(receiver_command(url, job, True, camera=camera))
            try:
                wait_listen(receiver, url)
                subprocess.run(
                    [
                        "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "color=gray:size=160x120:rate=8:duration=5",
                        "-c:v", "libx264", "-bf", "3", "-g", "8",
                        "-f", "rtsp", "-rtsp_transport", "tcp", url,
                    ],
                    check=True,
                    timeout=15,
                )
                self.assertEqual(receiver.wait(timeout=10), 0)
                if camera:
                    self.assertTrue((job/"camera.jpg").read_bytes().startswith(b"\xff\xd8"))
                counts = [
                    int(subprocess.check_output([
                        "ffprobe", "-v", "error", "-count_packets",
                        "-show_entries", "stream=nb_read_packets",
                        "-of", "csv=p=0", str(path),
                    ]))
                    for path in job.glob("*.mkv")
                ]
                self.assertEqual(sum(counts), 40)
            finally:
                cleanup(receiver)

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


class MemoryMode(unittest.TestCase):
    def test_only_input_buffers_change(self):
        from inv.rtsp import file_publisher
        from inv.profiles import load
        from unittest.mock import patch
        import os

        with patch.dict(os.environ, FROST_LOW_MEMORY="true"):
            cfg = load(config="inventory.yaml")
        self.assertTrue(cfg["settings"]["low_memory"])
        self.assertTrue(cfg["capture"]["low_memory"])
        args = ("movie.mov", "rtsp://localhost:8554", 0, None)
        old = file_publisher(*args)
        new = file_publisher(*args, low_memory=True)
        self.assertNotIn("-threads", old)
        self.assertIn("-threads", new[: new.index("-i")])
        self.assertEqual(old[old.index("-i") :], new[new.index("-i") :])
