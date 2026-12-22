import cv2, numpy as np, tempfile, unittest
from inv.nodes.track import run


class Tracking(unittest.TestCase):
    def test_instances(self):
        with tempfile.TemporaryDirectory() as t:
            p = t + "/a.jpg"
            cv2.imwrite(p, np.zeros((32, 32, 3), np.uint8))
            items = [
                dict(
                    time=i,
                    crop=p,
                    box=[a, 0, a + 30, 30],
                    group=0,
                    detail=2,
                    score=0.7,
                    label="jar",
                )
                for i in range(4)
                for a in (0, 35)
            ]
            self.assertEqual(
                [t["count"] for t in run(dict(segments=items), {})["tracks"]], [4, 4]
            )

            self.assertEqual(
                [len(t["views"]) for t in run(dict(segments=items), {})["tracks"]],
                [1, 1],
            )
            self.assertEqual(
                run(dict(segments=items), dict(parallel_crops=True)),
                run(dict(segments=items), {}),
            )
