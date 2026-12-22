import unittest
from inv.photos import candidate


class Photos(unittest.TestCase):
    def test_complete_beats_strip_and_obstruction(self):
        v = dict(box=[10, 10, 50, 80], width=100, height=100, time=1)
        good = candidate({}, v, [])
        sharper = dict(v, detail=1000, time=2)
        self.assertGreater(good, candidate({}, sharper, [v["box"]]))
        self.assertGreater(good, candidate({}, dict(sharper, matched_cells=5), []))
        self.assertGreater(good, candidate({}, dict(sharper, box=[0, 1, 50, 80]), []))

    def test_decode_once_per_chosen_scene(self):
        from pathlib import Path
        from unittest.mock import patch
        import numpy as np
        from inv.photos import retain

        items = [dict(id=i, state="present") for i in range(3)]
        views = [
            dict(time=i % 2, crop=f"{i}.jpg", box=[10, 10, 40, 40], width=60, height=60)
            for i in range(3)
        ]
        tracks = [dict(object_id=i, views=[v]) for i, v in enumerate(views)]
        snapshot = dict(inventory=items, observations=tracks, session="one")
        frames = [dict(time=i, path=f"scene{i}") for i in range(2)]
        with patch("cv2.imread", return_value=np.zeros((60, 60, 3))) as read, patch(
            "cv2.imwrite", return_value=True
        ):
            retain(snapshot, {}, frames, Path("."), "front", {}, False)
        self.assertEqual(read.call_count, 2)
        self.assertEqual([i["photo"]["file"] for i in items], [f"item-{i}.jpg" for i in range(3)])
