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

    def score(self, labels, items, **options):
        from inv.evaluation import reference

        return compare(
            dict(status="occupied", inventory=items), **reference(labels), **options
        )

    def test_exact_inventory_and_intervention(self):
        a = dict(state="present", sku="A")
        unknown = dict(state="unknown_present")
        expected = dict(expected={"A": 1})
        extra = self.score(expected, [a, unknown])
        self.assertEqual(extra["extra"], {})
        self.assertEqual(extra["unexpected_unknown_units"], 1)
        self.assertEqual(extra["physical_units"], 2)
        self.assertFalse(extra["exact_inventory"])
        labeled = dict(expected, expected_unknown_units=1)
        self.assertTrue(self.score(labeled, [a, unknown])["intervention_free_success"])
        self.assertEqual(self.score(labeled, [a])["missing_unknown_units"], 1)
        pending = [a, dict(state="pending_addition", sku="A")]
        self.assertFalse(self.score(expected, pending)["exact_inventory"])
        self.assertTrue(
            self.score(dict(expected, expected_pending_units=1), pending)[
                "exact_inventory"
            ]
        )
        for flag in (dict(needs_review=True), dict(identity="catalog")):
            row = self.score(expected, [dict(a, **flag)])
            self.assertTrue(row["exact_inventory"])
            self.assertFalse(row["intervention_free_success"])
        for flag in (dict(needs_review=True), dict(status="uncertain")):
            row = compare(
                dict(dict(status="occupied", inventory=[a]), **flag),
                expected_counts(expected),
            )
            self.assertTrue(row["exact_inventory"])
            self.assertFalse(row["intervention_free_success"])
        self.assertNotIn("exact_inventory", self.score({}, []))

    def test_labeled_transitions_and_gaps(self):
        def units(*codes):
            return [dict(sku=x, state="present") for x in codes]

        before = self.score(dict(expected={"A": 2, "B": 1}), units("A", "A", "B"))
        labels = dict(expected={"A": 1, "B": 1, "C": 1}, expected_unknown_units=1)
        items = units("A", "A", "C") + [dict(state="unknown_present")]
        row = self.score(labels, items, previous=before)
        self.assertEqual(row["physical_units"], row["expected_physical_units"])
        self.assertFalse(row["exact_inventory"])
        delta = row["transitions"]
        self.assertEqual(delta["additions"], dict(counts={"C": 1}, unknown_units=1))
        self.assertEqual(delta["removals"]["counts"], {"B": 1})
        self.assertEqual(delta["expected_removals"]["counts"], {"A": 1})
        self.assertEqual(delta["stale_retained"]["counts"], {"A": 1})
        self.assertEqual(delta["false_removals"]["counts"], {"B": 1})
        self.assertNotIn(
            "transitions", self.score(labels, items, previous=self.score({}, []))
        )
        self.assertNotIn("transitions", self.score({}, items, previous=before))

    def test_invalid_counts(self):
        from inv.evaluation import reference

        for value in (-1, True, 1.5, "1"):
            for key in ("expected_unknown_units", "expected_pending_units"):
                with self.assertRaises(ValueError):
                    reference({"expected": {}, key: value})
            with self.assertRaises(ValueError):
                reference(dict(expected={"A": value}))
        for labels in (
            dict(expected_unknown_units=1),
            dict(expected=[]),
            dict(expected={123: 1}),
        ):
            with self.assertRaises(ValueError):
                reference(labels)

    def test_prior_count_errors_are_not_new_removals(self):
        before = self.score(dict(expected={"A": 1}), [dict(sku="B", state="present")])
        after = self.score(dict(expected={"A": 1}), [])
        change = self.score(dict(expected={"A": 1}), [], previous=before)["transitions"]
        self.assertEqual(change["false_removals"]["counts"], {})
        self.assertEqual(change["stale_retained"]["counts"], {})
        self.assertFalse(after["exact_inventory"])

    def test_calibration_agreement_can_hide_errors(self):
        from inv.evaluation import calibration_scores

        a = ["A", "present", False]
        unknown = ["", "unknown_present", False]
        outputs = [[[a, unknown], False, []]] * 5
        labels = [{"expected": {"A": 1}}] * 5
        rows = calibration_scores(outputs, labels)
        self.assertTrue(all(not row["exact_inventory"] for row in rows))
        self.assertNotIn("intervention_free_success", rows[0])
        labels[0] = dict(labels[0], expected_unknown_units=1)
        outputs[1] = [[a], True, []]
        rows = calibration_scores(outputs, labels)
        self.assertTrue(rows[0]["exact_inventory"])
        self.assertTrue(rows[1]["exact_inventory"])
        self.assertTrue(rows[1]["needs_review"])
        with self.assertRaises(ValueError):
            calibration_scores(outputs, labels[:-1])
        with self.assertRaises(ValueError):
            calibration_scores(outputs, [{}] * 5)
