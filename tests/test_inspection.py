from unittest import TestCase
from inv.inspection import Trace, describe


class InspectionTests(TestCase):
    def test_spans_have_slot_and_separate_queue_wait(self):
        trace = Trace()
        for event, at in (("queue", 11), ("start", 12), ("finish", 14)):
            trace.stage(
                dict(id="a", stage="detect", event=event, time=at, image="x", slot=1),
                10,
            )
        (span,) = trace.page(0)["spans"]
        self.assertEqual(
            (span["queued"], span["start"], span["end"], span["slot"]),
            (1000, 2000, 4000, 1),
        )
        self.assertEqual(trace.page(1)["spans"], [])
        self.assertEqual(trace.page(1)["pending"], [])

    def test_evidence_excludes_vectors_and_paths(self):
        result = describe(
            dict(
                views=[dict(crop="/private")],
                evidence=dict(candidates=[dict(code="01", appearance=[1])]),
            ),
            lambda p: "thumb",
        )
        self.assertEqual(result["candidates"], [{"code": "01"}])
        self.assertEqual(result["views"][0]["image"], "thumb")
        self.assertNotIn("/private", str(result))

    def test_benchmark_counts_units_and_distinguishes_ungraded_from_empty(self):
        from inv.benchmarks import dataset, score

        clips = [
            dict(scenario=1, name="a", skus=["1", "1"]),
            dict(scenario=1, name="b", skus=["2"]),
        ]
        self.assertIsNone(score(dict(clips=clips), {})["f1"])
        result = score(dict(clips=clips), {dataset(clips): [["1", "2"], []]})
        self.assertEqual(result["graded"], 2)
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["missing"], 1)
        self.assertEqual(result["extra"], 2)
        self.assertEqual(result["f1"], 0.4)
        self.assertNotEqual(dataset(clips), dataset(reversed(clips)))

    def test_snapshot_reuses_profile_and_keeps_paths_private(self):
        from inv.benchmarks import snapshot
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import json

        with TemporaryDirectory() as d:
            cfg = dict(settings={"gallery": "private", "reader": "mobile"})
            meta = snapshot(Path(d), cfg, None, {"meta": {"profile": "other"}})
            self.assertNotIn("private", str(meta))
            self.assertEqual(meta["profile"], "other")
            self.assertEqual(
                json.loads((Path(d) / "snapshot.json").read_text())["config"], cfg
            )
