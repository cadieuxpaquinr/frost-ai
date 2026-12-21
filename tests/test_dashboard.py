import io
import json
import tempfile
import unittest
from pathlib import Path
from inv.dashboard import Dashboard, Timeline


class DashboardTests(unittest.TestCase):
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
