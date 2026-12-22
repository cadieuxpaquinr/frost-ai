"""Check the decoded RTSP result, including frames at open GOP boundaries."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
from unittest import TestCase

import av
import cv2 as cv
import numpy as np

from inv.capture import replay
from inv.nodes.sample import steps
from inv.rtsp import file_publisher
from inv.replay_media import describe, upright


class DirectReplay(TestCase):
    def test_rotation(self):
        a = np.arange(12, dtype=np.uint8).reshape(4, 3)
        for angle in (0, 90, 180, 270):
            np.testing.assert_array_equal(upright(a, angle), np.rot90(a, angle // 90))

    def test_open_gops_and_portrait(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.mp4"
            phone = root / "phone.mov"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=320x180:rate=60:duration=2",
                    "-c:v",
                    "libx265",
                    "-pix_fmt",
                    "yuv420p10le",
                    "-x265-params",
                    "pools=2:log-level=error:open-gop=1:keyint=30:min-keyint=30:bframes=3",
                    str(source),
                ],
                check=True,
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-display_rotation:v:0",
                    "-90",
                    "-i",
                    str(source),
                    "-c",
                    "copy",
                    str(phone),
                ],
                check=True,
            )
            meta = describe(phone)
            self.assertTrue(meta["direct"])
            self.assertFalse(describe(phone, 0.5, 1)["direct"])
            cmd = file_publisher(
                phone, "rtsp://localhost", 0, None, direct_codec=meta["codec"]
            )
            self.assertEqual(cmd[cmd.index("-c:v") + 1], "copy")
            job = replay(root, phone, {"_dev_preview": True})
            self.assertEqual(
                json.loads((job / "replay.json").read_text())["rotation"], 270
            )
            (recording,) = job.glob("*.mkv")
            with av.open(phone) as src, av.open(recording) as dst:
                self.assertEqual(dst.streams.video[0].codec_context.name, "hevc")
                for i, (original, frame) in enumerate(
                    zip(src.decode(video=0), dst.decode(video=0), strict=True)
                ):
                    self.assertAlmostEqual(original.time, frame.time, delta=0.001)
                    np.testing.assert_array_equal(
                        original.to_ndarray(format="gray"),
                        frame.to_ndarray(format="gray"),
                    )
                    if i == 0:
                        expected = cv.rotate(
                            frame.to_ndarray(format="bgr24"), cv.ROTATE_90_CLOCKWISE
                        )
                self.assertEqual(i + 1, 120)
            for sampling in ("fixed", "adaptive"):
                folder = job / "frames"
                folder.mkdir(exist_ok=True)
                result = next(
                    steps(
                        [str(recording)],
                        folder,
                        dict(
                            sampling=sampling, min_edge=0, min_detail=0, stable_delta=1
                        ),
                    )
                )
                first = result["frames"][0]
                self.assertEqual((first["width"], first["height"]), (180, 320))
                actual = cv.imread(first["path"])
                self.assertLess(cv.absdiff(actual, expected).mean(), 25)

    def test_late_publisher_cannot_shift_close(self):
        import time
        from inv.rtsp import record

        with TemporaryDirectory() as tmp:
            job = Path(tmp)
            source = job / "clip.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=160x90:rate=30:duration=1",
                    "-c:v",
                    "libx264",
                    str(source),
                ],
                check=True,
            )
            opened = time.monotonic() - 5
            signals = []
            record(job, source, opened=opened, on_close=signals.append)
            self.assertEqual(signals, [opened + 1])
            report = json.loads((job / "recording.json").read_text())
            self.assertEqual(report["door_seconds"], 1)
            self.assertGreater(report["capture_seconds"], 5)
            self.assertEqual(int(report["nb_read_packets"]), 30)
            self.assertLess(
                (job / "draining").stat().st_mtime, (job / "closed").stat().st_mtime - 3
            )
