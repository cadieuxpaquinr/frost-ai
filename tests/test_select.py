import unittest
from inv.nodes.select import run


class Selection(unittest.TestCase):
    def test_reach(self):
        fs = [dict(time=i, blur=0, sharp=1, light=100, delta=0) for i in range(5)]
        d = dict(frames=fs, activity=[dict(time=2, kind="hands")])
        self.assertEqual([v["group"] for v in run(d, {})["views"]], [0, 0, 1, 1])
        fs[-1]["blur"] = 1
        self.assertFalse(run(d, {})["clear"])

    def test_stationary_partial_boxes(self):
        frames = [
            dict(time=t, delta=0, blur=0.1, sharp=30, light=120) for t in range(6)
        ]
        activity = [dict(time=t, kind="partial") for t in range(6)]
        frames[2]["delta"] = 0.2
        out = run(
            dict(frames=frames, activity=activity), {"partial_requires_motion": True}
        )
        self.assertTrue(out["clear"])
        self.assertEqual(
            [e["time"] for e in out["events"] if e["kind"] == "partial"], [1, 2]
        )
        activity.append(dict(time=5, kind="hands"))
        self.assertFalse(
            run(
                dict(frames=frames, activity=activity),
                {"partial_requires_motion": True},
            )["clear"]
        )
