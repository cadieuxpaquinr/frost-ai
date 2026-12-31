"""Exercise fusion through SQLite with synthetic recognition inputs."""

import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from inv import pipeline
from inv.nodes import store
from inv.runtime import Runtime

KNOWN = ([127, 0], "750 g", 0.9)
REPLACEMENT = ([0, 127], "500 g", 0.55)
UNKNOWN = ([0, 127], "", 0.55)


class Observations:
    def __init__(self, groups, motion):
        self.groups = groups
        self.motion = motion

    def advance(self, runtime, files, work):
        self.frames = []
        for t in range(2 * len(self.groups)):
            path = work / f"{t}.jpg"
            path.touch()
            self.frames.append(
                {
                    "time": t,
                    "width": 100,
                    "height": 100,
                    "group": t // 2,
                    "path": str(path),
                }
            )
        events = [{"kind": "motion", "time": 1.5}] if self.motion else []
        return {}, {"views": self.frames, "events": events, "clear": True}

    def recognize(self, runtime, selection, final):
        items = []
        box = [20, 20, 50, 60]
        for group, (vector, text, score) in enumerate(self.groups):
            views = [
                dict(
                    v,
                    box=box,
                    crop=v["path"],
                    label="jar",
                    detail=1.0,
                    fill=1.0,
                    score=0.95,
                )
                for v in self.frames
                if v["group"] == group
            ]
            track = {
                "id": group,
                "count": 2,
                "group": group,
                "box": box,
                "sig": [5],
                "label": "jar",
                "views": views,
            }
            candidates = [
                {
                    "code": "A",
                    "score": score,
                    "meta": ["Acme", "Yogurt", "750 g"],
                    "appearance": vector,
                },
                {"code": "B", "score": 0.3, "meta": ["Else", "Cream", "500 g"]},
            ]
            if not runtime.cfg["settings"]["spatial_tracking"]:
                candidates[0].pop("appearance")
            result = runtime.call(
                "fusion",
                tracks=[track],
                codes=[[]],
                matches=[candidates],
                texts=[[text]],
            )
            items.extend(result["items"])
        return items, True


class Persistence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = {
            "storage": "fixture",
            "camera": "front",
            "settings": {
                "retain_photos": False,
                "spatial_tracking": True,
                "optical_flow": False,
            },
        }
        self.runtime = Runtime(self.cfg, self.root / "nodes")
        self.addCleanup(self.runtime.close)

    def session(self, key, *groups, motion=False):
        job = self.root / "queue" / key
        job.mkdir(parents=True)
        (job / "server.json").touch()
        self.runtime.begin(key)
        result = pipeline.analyze(
            self.cfg,
            self.root,
            job,
            [],
            True,
            self.runtime,
            Observations(groups, motion),
        )
        with closing(store.db(self.root)) as con:
            saved = store.latest(con)
        self.assertEqual(saved, result)
        return saved

    def test_replacement_cannot_reinforce_wrong_identity(self):
        prior = self.session("01", KNOWN)["inventory"][0]
        result = self.session("02", KNOWN, REPLACEMENT, motion=True)
        closing_obs = result["observations"][-1]
        self.assertIsNone(closing_obs["sku"])
        self.assertNotEqual(closing_obs["object_id"], prior["id"])
        self.assertEqual(len(result["changes"]), 2)
        for row in (result, self.session("03", UNKNOWN)):
            old, new = row["inventory"]
            self.assertEqual(old["id"], prior["id"])
            self.assertEqual(old["state"], "recently_removed")
            self.assertEqual(old["appearance"], KNOWN[0])
            self.assertEqual(new["id"], closing_obs["object_id"])
            self.assertIsNone(new["sku"])
            self.assertFalse(new["evidence"].get("carried_from_prior"))

    def test_quantity_conflict_without_spatial_tracking(self):
        self.cfg["settings"]["spatial_tracking"] = False
        self.session("01", KNOWN)
        # The nonspatial visual worker omits descriptors.
        disputed = self.session("02", KNOWN, (None, "500 g", 0.55), motion=True)
        old, new = disputed["inventory"]
        self.assertEqual(old["state"], "recently_removed")
        self.assertIsNone(new["sku"])
        self.assertNotEqual(new["id"], old["id"])

    def test_clear_dispute_survives_provisional_change(self):
        self.session("01", KNOWN)
        first = self.session("02", KNOWN, REPLACEMENT)
        self.assertTrue(first.get("needs_review"))
        with closing(store.db(self.root)) as con:
            store.commit(
                con, "03", False, {"inventory": [], "changes": [{"id": "preview"}]}
            )
        repeated = self.session("03", REPLACEMENT)
        self.assertTrue(repeated["needs_review"])
        self.assertFalse(repeated["changes"])
        self.assertEqual(len(repeated["inventory"]), 2)
        self.assertEqual(repeated["inventory"][0]["appearance"], KNOWN[0])
        with closing(store.db(self.root)) as con:
            store.commit(con, "03", True, {"inventory": [], "changes": []})
            self.assertEqual(store.latest(con), repeated)
        self.assertFalse(self.session("04", KNOWN).get("needs_review"))
