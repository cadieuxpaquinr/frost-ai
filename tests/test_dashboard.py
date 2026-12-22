import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from inv.dashboard import Dashboard, Timeline


class DashboardTests(unittest.TestCase):
    def test_background_trace_pages_are_bounded_and_generation_scoped(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            dashboard = Dashboard(root)
            timeline = dashboard.timeline = Timeline(root)
            generation = str(timeline.generation)
            trace = timeline.trace
            trace.spans.extend({"start": i} for i in range(513))
            trace.pending["job"] = {"queued": 1}
            self.assertIsNone(dashboard.trace_data(root.name, generation="old"))
            first = dashboard.trace_data(root.name, generation=generation)
            self.assertTrue(first["more"])
            self.assertEqual(first["offset"], 512)
            last = dashboard.trace_data(root.name, first["offset"], generation=generation)
            self.assertEqual(first["spans"] + last["spans"], trace.spans)
            self.assertEqual(last["offset"], 513)
            trace.pending["job"]["start"] = 2
            self.assertEqual(last["pending"], [{"queued": 1}])
            self.assertEqual(len(dashboard.trace_data(root.name)["spans"]), 513)

    def test_follow_live_workers(self):
        from inv import monitor, telemetry

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            dashboard = Dashboard(root)
            cfg = dict(_monitor=d, settings={"reader": "server"}, storage="test")
            with monitor.publisher(cfg):
                for _ in range(2):
                    with monitor.session(cfg, root):
                        telemetry.emit("queue", stage="visual", image=None, id="id")
                        telemetry.emit("start", stage="visual", slot=0, id="id")
                        live = dashboard.status()
                        self.assertTrue(live["running"])
                        self.assertTrue(live["stages"]["visual"]["slots"][0]["busy"])
                        self.assertFalse(dashboard.status("dev")["running"])
                        (root / "closed").touch()
                        self.assertEqual(dashboard.status()["phase"], "Draining")
                        (root / "closed").unlink()
                    self.assertFalse(dashboard.status()["sources"])
            self.assertIsNone(telemetry.folder)

    def test_follow_existing_trace_skips_previous_runs(self):
        from inv import monitor, telemetry
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            folder = root / "trace"
            folder.mkdir()
            (folder / "events.jsonl").write_text("older run\n")
            (folder / ("a" * 32 + ".jpg")).write_bytes(b"trace")
            dashboard = Dashboard(root)
            cfg = dict(_monitor=d, settings={"reader": "server"}, storage="test")
            with patch.object(telemetry, "folder", folder), monitor.publisher(cfg):
                with monitor.session(cfg, root):
                    self.assertEqual(dashboard.status()["name"], "test")
                    self.assertEqual(dashboard.image("a" * 32), b"trace")
            self.assertTrue(
                (folder / "events.jsonl").read_text().startswith("older run")
            )

    def test_seed_is_a_copy(self):
        from inv.dev_run import copy_inventory, stages
        from inv.nodes.store import db
        from contextlib import closing

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            target = root / "copy"
            target.mkdir()
            with closing(db(root)) as con:
                con.execute("insert into names values('x', 'test')")
                con.commit()
                copy_inventory(root, target)
                with closing(db(target)) as other:
                    self.assertEqual(
                        other.execute("select name from names").fetchone(), ("test",)
                    )
                    other.execute("delete from names")
                    other.commit()
                self.assertEqual(
                    con.execute("select count(*) from names").fetchone(), (1,)
                )
        self.assertEqual(stages({})["ocr"], 1)

    def test_latency_and_drain_time(self):
        t = Timeline(Path("."))
        t.apply(dict(event="init", stages={"visual": 1}, time=0, total=2, reader="cpu"))
        s = t.stages["visual"]
        for i in range(1, 21):
            s.apply(dict(event="queue", id=i, image="img"))
            s.apply(dict(event="start", id=i, slot=0, time=i))
            s.apply(dict(event="finish", id=i, time=i + i / 1000))
        self.assertEqual(s.status(22, 1, False)["p95_ms"], 19)
        self.assertEqual(s.status(22, 1, False)["latest_ms"], 20)
        self.assertEqual(s.status(22, 1, False)["mean_ms"], 10.5)
        for when in (24, 40):
            t.apply(dict(event="phase", name="Draining", time=when))
            t.apply(dict(event="complete", time=when + 2))
        t.apply(dict(event="end", time=44))
        self.assertEqual(t.status(1, False)["post_close"], 4)

    def test_update_stream_resets_and_mutating_slots(self):
        from inv.dashboard import Updates

        stream = Updates()
        row = {"slots": [{"busy": True}]}
        data = dict(run="a", stages={"hands": row}, elapsed=0)

        def read():
            return json.loads(stream.encode(data).removeprefix(b"data: "))

        self.assertTrue(read()["reset"])
        self.assertIsNone(stream.encode(data))
        row["slots"][0]["busy"] = False
        self.assertEqual(read(), {"stage.hands": row})
        data.update(elapsed=2)
        self.assertEqual(read(), {"elapsed": 2})
        data.update(run="b")
        self.assertTrue(read()["reset"])

    def test_slot_changes_bypass_clock_throttle(self):
        from inv.dashboard import Updates
        from unittest.mock import patch

        stream = Updates()
        row = {"slots": [{"id": "first", "busy": False}]}
        status = dict(run="a", running=True, elapsed=1, stages={"probe": row})
        with patch("inv.dashboard.time.monotonic", return_value=1) as clock:
            stream.encode(status)
            status.update(elapsed=1.025)
            self.assertIsNone(stream.encode(status))
            row["slots"][0]["id"] = "second"
            self.assertIn(b'"second"', stream.encode(status))
            clock.return_value = 1.2
            status.update(elapsed=1.2)
            self.assertIn(b'"elapsed"', stream.encode(status))

    def test_incremental_timeline_flushes_on_close_and_restarts(self):
        from inv.dashboard import Updates
        from unittest.mock import Mock

        stream = Updates()
        read = Mock(return_value={"offset": 5})
        status = dict(run="one", running=True)
        self.assertIn(b'"timeline"', stream.encode(status, trace=read))
        read.assert_called_once_with("one", 0)
        self.assertIsNone(stream.encode(status, trace=read))
        status.update(running=False)
        self.assertIn(b'"timeline"', stream.encode(status, trace=read))
        read.assert_called_with("one", 5)
        self.assertIsNone(stream.encode(status, trace=read))
        status.update(run="two")
        self.assertIn(b'"timeline"', stream.encode(status, trace=read))
        read.assert_called_with("two", 0)

    def test_slot_thumbnail_sent_once_across_queue_and_slots(self):
        from inv.dashboard import Updates

        stream = Updates()
        stage = dict(slots=[None], queue=["thumbnail"])
        data = dict(run="a", stages={"probe": stage})

        def read():
            return json.loads(
                stream.encode(data, lambda key: b"abc").removeprefix(b"data: ")
            )

        self.assertEqual(read()["images"], {"thumbnail": "YWJj"})
        stage.update(slots=[dict(image="thumbnail")], queue=[])
        self.assertNotIn("images", read())
        data["run"] = "b"
        self.assertIn("images", read())

    def test_queue_slots_and_rates(self):
        with tempfile.TemporaryDirectory() as d:
            t = Timeline(Path(d))
            t.apply(
                dict(event="init", stages={"visual": 2}, time=5, total=1, reader="cpu")
            )
            s = t.stages["visual"]
            for key in ("a", "b", "c"):
                s.apply(dict(event="queue", id=key, image=key))
            s.apply(dict(event="start", slot=1, id="a"))
            data = s.status(6, 1, True)
            self.assertEqual(data["queue"], ["b"])
            self.assertEqual(data["waiting"], 2)
            self.assertTrue(data["slots"][1]["busy"])
            s.apply(dict(event="finish", time=6, id="a"))
            s.apply(dict(event="cancel", id="b"))
            data = s.status(6.5, 1, True)
            self.assertEqual((data["actual"], data["mean"]), (1, 1))
            self.assertFalse(data["slots"][1]["busy"])
            self.assertEqual(s.status(9, 0, True)["actual"], 0)
            self.assertEqual(s.status(9, 0, True)["queue"], [])

            self.assertEqual(s.status(9, 0, True)["mean"], 1)
            s.apply(dict(event="finish", time=10.1, id="c"))
            s.apply(dict(event="finish", time=10.8, id="d"))
            self.assertEqual(s.status(11, 0, True)["mean"], 1.5)
            self.assertEqual(s.status(100, 0, False)["mean"], 1.5)

    def test_reject_paths_and_oversize(self):
        with tempfile.TemporaryDirectory() as d:
            dashboard = Dashboard(Path(d))
            for name, size in [
                ("../test.mov", 1),
                ("x.mov", dashboard.cap + 1),
                ("x.txt", 1),
                ("x.mp4", 10),
            ]:
                with self.assertRaises(ValueError):
                    dashboard.upload(name, size, io.BytesIO(b"a"))
            self.assertEqual(list(dashboard.uploads.iterdir()), [])
            with self.assertRaises(ValueError):
                dashboard.start("../bad.mov")

    def test_bad_header_stops_before_spooling(self):
        with tempfile.TemporaryDirectory() as d:
            dashboard = Dashboard(Path(d))
            for name, prefix in [
                ("fake.mov", b"not video"),
                ("fake.mp4", b"\x1a\x45\xdf\xa3"),
                ("fake.webm", b"\x00\x00\x00\x18ftyp"),
                ("fake.mkv", b"%PDF-1.7"),
            ]:
                data = io.BytesIO(prefix + bytes(4096))
                with self.assertRaisesRegex(ValueError, "header"):
                    dashboard.upload(name, len(data.getvalue()), data)
                self.assertEqual(data.tell(), 8)
            self.assertFalse(list(dashboard.uploads.iterdir()))

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required"
    )
    def test_video_upload(self):
        with tempfile.TemporaryDirectory() as d:
            dashboard = Dashboard(Path(d))
            for ext in ("MOV", "mp4", "mkv", "webm", "m4a"):
                path = Path(d) / ("sample." + ext)
                audio = ext == "m4a"
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        "anullsrc" if audio else "color=s=32x32",
                        "-frames:a" if audio else "-frames:v",
                        "1",
                        "-c:a" if audio else "-c:v",
                        "aac" if audio else ("libvpx" if ext == "webm" else "mpeg4"),
                        str(path),
                    ],
                    check=True,
                )
                data = path.read_bytes()
                if audio:
                    with self.assertRaisesRegex(ValueError, "video stream"):
                        dashboard.upload("audio.mp4", len(data), io.BytesIO(data))
                else:
                    name = dashboard.upload(path.name, len(data), io.BytesIO(data))
                    self.assertEqual((dashboard.uploads / name).read_bytes(), data)
            self.assertEqual(len(list(dashboard.uploads.iterdir())), 4)

    def test_partial_event(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            t = Timeline(folder)
            f = folder / "events.jsonl"
            f.write_text(json.dumps(dict(event="phase", name="Ready")))
            self.assertEqual(t.status(2, True)["phase"], "Starting")
            with f.open("a") as stream:
                stream.write("\n")
            self.assertEqual(t.status(2, True)["phase"], "Ready")


class LookupGraph(unittest.TestCase):
    def test_totals_and_buckets(self):
        t = Timeline(Path("unused"))
        t.apply(
            dict(event="init", stages={}, time=1, total=2, reader="cpu", lookups=True)
        )
        for second, key, count, hits in [
            (0, "barcode", 2, 1),
            (0, "catalog", 1, 1),
            (2, "vector", 3, 0),
            (3, "candidate", 15, 4),
        ]:
            t.apply(
                dict(event="lookup", kind=key, count=count, hits=hits, time=second + 1)
            )
        self.assertEqual(t.graph(3)["bins"], [[2, 1], [0, 0], [0, 3], [15, 0]])
        data = t.graph(79)
        self.assertEqual(data["width"], 2)
        self.assertEqual(data["bins"][:2], [[2, 1], [15, 3]])
        self.assertEqual(data["totals"]["candidate"], dict(count=15, hits=4))


class UploadLifecycle(unittest.TestCase):
    def test_busy_and_incomplete_upload_leave_no_partial_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            dashboard = Dashboard(Path(tmp))
            stream = io.BytesIO(b"0000ftyp")
            with dashboard.uploading, self.assertRaises(BlockingIOError):
                dashboard.upload("sample.mp4", 10, stream)
            self.assertEqual(stream.tell(), 0)
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                dashboard.upload("sample.mp4", 10, stream)
            self.assertFalse(dashboard.uploading.locked())
            self.assertEqual(list(dashboard.uploads.iterdir()), [])
