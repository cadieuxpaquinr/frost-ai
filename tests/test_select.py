import unittest
from inv.nodes.select import run


class Selection(unittest.TestCase):
    def test_reach(self):
        fs = [dict(time=i, blur=0, sharp=1, light=100, delta=0) for i in range(5)]
        d = dict(frames=fs, activity=[dict(time=2, kind="hands")])
        self.assertEqual([v["group"] for v in run(d, {})["views"]], [0, 0, 1, 1])
        fs[-1]["blur"] = 1
        self.assertFalse(run(d, {})["clear"])
