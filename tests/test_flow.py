from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from inv.runtime import Runtime


class TestFlow(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.r = Runtime(
            dict(settings=dict(triton=dict(slots=dict(detect=2), queue_depth=1))),
            root.name,
        )
        self.addCleanup(self.r.close)
        self.r.begin("first")

    def test_overlap_and_reassembly(self):
        second = Event()
        ocr = Event()
        later = Event()

        def call(r, node, **data):
            self.assertEqual(r.correlation, self.r.correlation)
            self.assertEqual(r.session, self.r.session)
            if node in ("visual", "fusion"):
                self.assertEqual(r.history, {r.session: None})
            if node != "detect":
                self.assertEqual(
                    r.parent,
                    {
                        "segment": "detect",
                        "track": "segment",
                        "barcode": "track",
                        "visual": "barcode",
                        "ocr": "visual",
                        "fusion": "ocr",
                    }[node],
                )
            r.parent = node
            if node == "detect":
                i = data["views"][0]["time"]
                if i == 0:
                    self.assertTrue(second.wait(3))
                elif i == 1:
                    second.set()
                elif i == 2:
                    later.set()
                    self.assertTrue(ocr.wait(3))
                return dict(objects=data["views"])
            if node == "segment":
                return dict(segments=data["objects"])
            if node == "track":
                return dict(tracks=data["segments"])
            if node == "ocr":
                ocr.set()
                self.assertTrue(later.wait(3))
            if node == "fusion":
                return dict(items=data["tracks"])
            return dict(codes=[], matches=[], texts=[])

        with patch.object(Runtime, "call", call):
            for session in ("first", "second"):
                self.r.begin(session)
                self.assertFalse(self.r.history)
                self.r.history = {session: None}
                result = self.r.recognize(
                    [dict(time=i, group=i // 2) for i in range(12)]
                )
                self.assertEqual(
                    [(v["time"], v["id"]) for v in result], [(i, i) for i in range(12)]
                )
                self.assertEqual(self.r.parent, "fusion")

    def test_failure_drains_before_return(self):
        with patch.object(Runtime, "call", side_effect=ValueError("bad frame")):
            with self.assertRaisesRegex(ValueError, "bad frame"):
                self.r.recognize([dict(group=i) for i in range(5)])
        self.assertIsNone(self.r.flow)
        self.assertEqual(self.r.recognize([]), [])

    def test_prefetch_reused_only_when_confirmed(self):
        calls = []

        def call(r, node, **data):
            calls.append(node)
            if node == "detect":
                return dict(objects=data["views"])
            if node == "segment":
                return dict(segments=data["objects"])
            if node == "track":
                return dict(tracks=data["segments"])
            if node == "fusion":
                return dict(items=data["tracks"])
            return dict(codes=[], matches=[], texts=[])

        views = [dict(group=0, path=str(i)) for i in range(2)]
        cache = {}
        with patch.object(Runtime, "call", call):
            self.assertEqual(self.r.recognize([], cache=cache, candidate=views[0]), [])
            self.assertEqual(calls, ["detect", "segment"])
            self.assertEqual(len(self.r.recognize(views, cache=cache)), 2)
            self.assertEqual(calls.count("detect"), 2)
            self.assertEqual(calls.count("fusion"), 1)

    def test_each_frame_fans_out_before_group_finishes(self):
        from threading import Barrier

        self.r.cfg["settings"].update(parallel_crops=True, always_ocr=True)
        simultaneous = Barrier(4, timeout=4)

        def call(r, node, **data):
            if node == "detect":
                if data["views"][0]["crop"] == "second":
                    simultaneous.wait()
                return dict(objects=data["views"])
            if node == "segment":
                return dict(segments=data["objects"])
            if node == "track":
                return dict(tracks=[dict(views=list(reversed(data["segments"])))])
            if "crops" in data:
                path = data["crops"][0]
                if path == "first":
                    simultaneous.wait()
                key = {"visual": "vectors", "barcode": "codes", "ocr": "texts"}[node]
                return {key: [[path]]}
            if node == "visual":
                self.assertEqual(data["codes"], [["first", "second"]])
                self.assertEqual(
                    data["vectors"], {"first": ["first"], "second": ["second"]}
                )
                return dict(matches=[[{}, {}]])
            self.assertEqual(node, "fusion")
            self.assertEqual(data["texts"], [["second", "first"]])
            return dict(items=data["tracks"])

        with patch.object(Runtime, "call", call):
            result = self.r.recognize(
                [dict(group=0, crop=p) for p in ["first", "second"]]
            )
        self.assertEqual(len(result), 1)

    def test_selected_only_and_conditional_ocr(self):
        self.r.cfg["settings"].update(
            parallel_crops=True, eager_crops=False, always_ocr=False
        )

        def call(r, node, **data):
            if node == "detect":
                return dict(objects=data["views"])
            if node == "segment":
                return dict(segments=data["objects"])
            if node == "track":
                return dict(tracks=[dict(views=data["segments"][1:])])
            if "crops" in data:
                self.assertEqual(data["crops"], ["selected"])
                self.assertNotEqual(node, "ocr")
                return dict(codes=[[]], vectors=["vector"])
            if node == "visual":
                return dict(matches=[[{"code": "x"}]])
            if node == "ocr":
                self.assertEqual(data["matches"], [[{"code": "x"}]])
                return dict(texts=[[]])
            self.assertEqual(data["texts"], [[]])
            return dict(items=data["tracks"])

        with patch.object(Runtime, "call", call):
            items = self.r.recognize(
                [dict(group=0, crop=p) for p in ("ignored", "selected")]
            )
        self.assertEqual(items[0]["views"][0]["crop"], "selected")

    def test_failing_crop_reader_drains_other_branches(self):
        self.r.cfg["settings"].update(parallel_crops=True, always_ocr=True)
        finished = Event()

        def call(r, node, **data):
            if node == "detect":
                return dict(objects=data["views"])
            if node == "segment":
                return dict(segments=data["objects"])
            if node == "track":
                return dict(tracks=[])
            if node == "barcode":
                raise ValueError("bad barcode input")
            if node == "ocr":
                finished.set()
                return dict(texts=[[]])
            if node == "visual":
                return dict(vectors=["v"])
            self.fail("fusion must not run after a crop failure")

        with patch.object(Runtime, "call", call):
            with self.assertRaisesRegex(ValueError, "bad barcode"):
                self.r.recognize([dict(group=0, crop="x")])
        self.assertTrue(finished.is_set())
        self.assertIsNone(self.r.flow)
