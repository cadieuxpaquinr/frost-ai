import unittest
from inv.nodes.reconcile import run


def item(x=0):
    return dict(
        box=[x, 0, x + 20, 20],
        sku="abc",
        category="unknown",
        confidence="high",
        sig=[1],
        label="jar",
        count=2,
    )


def step(inv, after, clear=True, activity=True):
    return run(
        dict(
            inventory=inv,
            before=inv,
            after=after,
            clear=clear,
            events=[dict(kind="hands", box=[0, 0, 10, 10])] if activity else [],
        ),
        {},
    )["inventory"]


class Inventory(unittest.TestCase):
    def test_remove(self):
        first = step([], [item()])
        self.assertEqual(step(first, [], False), first)
        self.assertEqual(step(first, [], activity=False), first)
        lost = step(first, [])
        self.assertEqual(lost[0]["state"], "recently_removed")
        self.assertEqual(step(lost, [item()])[0]["id"], first[0]["id"])
        self.assertEqual(step(step(lost, []), [])[0]["state"], "removed")

    def test_move(self):
        first = step([], [item(), item(50)])
        self.assertEqual(len(step(first, [item(70), item()])), 2)
        self.assertEqual(len(step([], [])), 0)

    def test_container(self):
        y = dict(item(), sku=None, category="container")
        self.assertEqual(step([], [y])[0]["state"], "unknown_present")

    def test_revealed_product_does_not_preserve_missing_sku(self):
        first = step([], [item()])
        after = step(first, [dict(item(), sku="other")])
        self.assertEqual(
            {x["sku"]: x["state"] for x in after},
            {"abc": "recently_removed", "other": "present"},
        )

    def test_different_barcode_cannot_restore_removed_item(self):
        first = step([], [item()])
        lost = step(first, [])
        unknown = dict(
            item(),
            sku=None,
            category="unknown",
            confidence="unknown",
            evidence=dict(barcode=["other"]),
        )
        result = step(lost, [unknown])
        self.assertFalse(any(x["state"] == "present" for x in result))

    def test_pending_single_sighting_cannot_become_sku_from_unknown(self):
        pending = step([], [dict(item(), count=1)])
        unknown = dict(item(), sku=None, category="unknown", confidence="low")
        self.assertFalse(any(x["state"] == "present" for x in step(pending, [unknown])))

    def test_unrelated_unknown_cannot_borrow_identity(self):
        first = step([], [item()])
        replacement = dict(
            item(), sku=None, sig=[51], category="unknown", confidence="low"
        )
        result = step(first, [replacement])
        self.assertFalse(any(x["state"] == "present" for x in result))
