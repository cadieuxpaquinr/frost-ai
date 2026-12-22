from unittest import TestCase
from inv.triton_detect import group_box


class DetectionGroups(TestCase):
    def test_individual_products_win_over_combined_food_box(self):
        outer = dict(label="food", box=[0, 0, 100, 100])
        can = dict(label="can", box=[0, 30, 45, 95])
        bottle = dict(label="bottle jar", box=[44, 0, 100, 100])
        self.assertTrue(group_box(outer, [outer, can, bottle]))
        self.assertFalse(group_box(bottle, [outer, can, bottle]))
        self.assertFalse(group_box(outer, [outer, bottle]))
        self.assertFalse(group_box(outer, [outer, bottle, bottle]))
        self.assertFalse(
            group_box(outer, [outer, can, dict(bottle, box=[45, 0, 160, 100])])
        )
