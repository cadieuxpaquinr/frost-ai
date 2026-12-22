from pathlib import Path
import tempfile
import unittest
from threading import Thread
import time


class GrowingSegmentTests(unittest.TestCase):
    def test_short_read_waits_for_append_and_seal(self):
        from inv.nodes.growing import Reader, Segment

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "0000000.mkv"
            path.write_bytes(b"start")
            segment = Segment(path)

            def append():
                time.sleep(0.03)
                with path.open("ab") as out:
                    out.write(b"end")
                segment.next.touch()

            with path.open("rb") as f:
                reader = Reader(f, segment)
                self.assertEqual(reader.read(10), b"start")
                thread = Thread(target=append)
                thread.start()
                self.assertEqual(reader.read(10), b"end")
                self.assertEqual(reader.read(10), b"")
                thread.join()
                segment.failed.touch()
                with self.assertRaises(RuntimeError):
                    reader.read(10)

    def test_closed_chain_matches_sealed_sampling(self):
        import subprocess
        from inv.nodes.sample import run

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "testsrc2=size=160x128:rate=30:duration=2", "-c:v", "libx264",
                "-g", "30", "-f", "segment", "-segment_time", "1",
                "-reset_timestamps", "1", str(root / "%07d.mkv"),
            ], check=True)
            (root / "closed").touch()
            cfg = dict(sampling="adaptive", follow_segments=True, stable_delta=1)
            data = dict(folder=str(root / "frames"), files=sorted(map(str, root.glob("*.mkv"))))
            expected = run(data, cfg)
            for cursor in range(20):
                report = run(dict(data, files=data["files"][:1], cursor=cursor, follow=True), cfg)
                if report.pop("complete"):
                    break
            else:
                self.fail("No final report")
            self.assertEqual(report, expected)
