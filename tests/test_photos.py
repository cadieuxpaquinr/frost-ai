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
