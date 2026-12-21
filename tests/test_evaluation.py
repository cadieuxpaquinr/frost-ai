import unittest
from unittest.mock import patch
from inv.evaluation import compare, expected_counts


class TestEvaluation(unittest.TestCase):
    @patch("inv.evaluation.barcode_label", side_effect=["001", "001", "002"])
    def test_units(self, decode):
        expected = expected_counts(dict(expected_photos=["a", "b", "c"]))
        r = compare(
            dict(
                status="occupied",
                inventory=[
                    dict(state="present", sku="001"),
                    dict(state="recently_removed", sku="002"),
                    dict(state="present", sku="003"),
                    dict(state="pending_addition", sku="001"),
                    dict(state="unknown_present", sku=None),
                ],
            ),
            expected,
        )
        self.assertEqual(r["matched"], {"001": 1})
        self.assertEqual(r["extra"], {"003": 1})
        self.assertEqual(r["missing"], {"001": 1, "002": 1})
        self.assertEqual(r["unknown_units"], 1)

    def test_empty_is_not_unlabeled(self):
        self.assertEqual(expected_counts({"expected_photos": []}), {})
        self.assertIsNone(expected_counts({}))
        with self.assertRaises(ValueError):
            expected_counts({"expected_photos": [], "expected": {}})
