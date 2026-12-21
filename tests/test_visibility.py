import unittest
from inv.visibility import coverage, possibly_occluded


class TestVisibility(unittest.TestCase):
    def test_clipping_and_overlap(self):
        masks = [[-1, -1, 6, 12], [2, 0, 8, 10], [2, 2, 3, 4]]
        self.assertEqual(coverage([0, 0, 10, 10], masks), 0.8)
        self.assertEqual(coverage([10, 0, 20, 10], masks), 0)

    def test_hidden_is_neither_present_nor_removed(self):
        def track(sku, group, left, right):
            return dict(sku=sku, group=group, box=[left, 0, right, 10],
                        count=2, confidence="medium")

        snap = dict(
            status="occupied", closing_group=2,
            inventory=[dict(sku=s, state="present") for s in ("a", "b")],
            observations=[track("c", 0, 0, 10), track("a", 2, 0, 6),
                          track("b", 2, 5, 10)],
        )
        self.assertEqual(possibly_occluded(snap), ["c"])
        snap["observations"].append(track("c", 1, 9, 15))
        self.assertEqual(possibly_occluded(snap), [])
        snap["observations"].pop()
        snap["inventory"].append(dict(sku="c", state="recently_removed"))
        self.assertEqual(possibly_occluded(snap), [])
