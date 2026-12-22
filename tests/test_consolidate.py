import unittest
from inv.nodes.consolidate import run


def track(box, sku="a", group=0):
    return dict(
        group=group,
        box=box,
        sku=sku,
        count=3,
        confidence="high",
        evidence={"candidates": [{"code": "a", "score": 0.4}]},
    )


class Consolidation(unittest.TestCase):
    def test_nested_and_disjoint_units(self):
        a = track([0, 0, 10, 10])
        b = track([20, 0, 30, 10])
        combined = track([0, 0, 30, 10])
        self.assertEqual(run({"items": [combined, a, b]}, {})["items"], [a, b])

    def test_occluded_requires_current_detection(self):
        prior = track([0, 0, 10, 10])
        partial = track([0, 0, 9, 10], None, 1)
        front = track([6, 0, 16, 10], "b", 1)
        self.assertEqual(run({"items": [prior, front]}, {})["items"], [prior, front])
        self.assertIsNone(run({"items": [prior, partial]}, {})["items"][-1]["sku"])
        result = run({"items": [prior, partial, front]}, {})["items"]
        self.assertEqual(result[1]["sku"], "a")
        self.assertIsNone(partial["sku"])
        partial["evidence"]["barcode"] = ["unknown"]
        self.assertIsNone(
            run({"items": [prior, partial, front]}, {})["items"][1]["sku"]
        )

    def test_stationary_fragment_must_survive_outside_foreground(self):
        import cv2, tempfile
        from pathlib import Path
        import numpy as np
        from inv.nodes.consolidate import verify_visible_strip

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            image = np.random.default_rng(42).integers(
                0, 256, (380, 380, 3), dtype=np.uint8
            )
            box = [0, 0, 380, 380]
            prev = root / "old.jpg"
            cv2.imwrite(str(prev), image)
            old = dict(
                track(box),
                views=[dict(crop=str(prev), box=box)],
                label="jar",
                category="unknown",
                id="old",
                sig=[1.0],
            )
            frames = [
                dict(width=380, height=380, path=str(root / f"{i}.jpg"), group=1)
                for i in range(2)
            ]
            for f in frames:
                cv2.imwrite(f["path"], image)
            from inv.nodes.consolidate import aligned_features, _aligned
            other = dict(views=[dict(crop=frames[0]["path"], box=box)])
            before = _aligned.cache_info().hits
            matches = aligned_features(old, other)
            self.assertGreater(matches, 10)
            self.assertEqual(aligned_features(old, other), matches)
            self.assertEqual(_aligned.cache_info().hits, before + 1)
            self.assertEqual(aligned_features(old, other, [box]), 0)
            cv2.imwrite(frames[0]["path"], np.zeros_like(image))
            self.assertEqual(aligned_features(old, other), 0)
            cv2.imwrite(frames[0]["path"], image)
            blocked = [[180, 0, 380, 380]]
            self.assertTrue(verify_visible_strip(old, blocked, frames))
            self.assertIsNone(verify_visible_strip(old, [box], frames))
            image[:, :180] = 0
            cv2.imwrite(frames[1]["path"], image)
            self.assertIsNone(verify_visible_strip(old, blocked, frames))

    def test_background_filter_is_opt_in_and_respects_evidence(self):
        candidate = dict(
            track([0, 0, 50, 50], None), category="unknown", views=[dict(score=0.35)]
        )
        cfg = {"background_similarity_floor": 0.45}
        data = {"items": [candidate]}
        self.assertEqual(len(run(data, {})["items"]), 1)
        self.assertEqual(len(run(data, cfg)["items"]), 0)
        candidate["evidence"]["text"] = ["I"]
        self.assertEqual(len(run(data, cfg)["items"]), 1)
        cfg["background_min_text"] = 2
        self.assertEqual(len(run(data, cfg)["items"]), 0)
        candidate["evidence"]["text"] = ["BRAND"]
        self.assertEqual(len(run(data, cfg)["items"]), 1)
        candidate["evidence"]["text"] = []
        candidate["category"] = "container"
        self.assertEqual(len(run(data, cfg)["items"]), 1)
