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
