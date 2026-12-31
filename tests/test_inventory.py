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


class SkuRestoration(unittest.TestCase):
    def setUp(self):
        self.old = dict(item(), id="old", state="present", misses=0, appearance=[1, 0])
        self.unknown = dict(item(), sku=None, confidence="low", appearance=[0, 1])

    def reduce(self, observation, prior=None, before=None, motion=True, **settings):
        return run(
            dict(
                inventory=prior or [self.old],
                before=[self.old] if before is None else before,
                after=[observation],
                clear=True,
                session="two",
                events=[dict(kind="motion")] if motion else [],
            ),
            settings,
        )

    def test_conflicts_cannot_restore_or_protect_sku(self):
        for overrides in (
            {},
            dict(
                appearance=[1, 0],
                evidence=dict(candidates=[dict(code="abc", conflict=True)]),
            ),
            dict(
                appearance=None,
                evidence=dict(candidates=[dict(code="abc", conflict=True)]),
            ),
            dict(appearance=[1, 0], evidence=dict(barcode=["other"])),
            dict(object_id="old"),
        ):
            with self.subTest(overrides=overrides):
                result = self.reduce(dict(self.unknown, **overrides))
                old, new = result["inventory"]
                self.assertEqual(old["state"], "recently_removed")
                self.assertEqual(old["appearance"], [1, 0])
                self.assertNotEqual(old["id"], new["id"])
                self.assertIsNone(new["sku"])
                self.assertEqual(
                    [ch["state"] for ch in result["changes"]],
                    ["recently_removed", "pending_addition"],
                )

    def test_insufficient_descriptors_require_review(self):
        for appearance in (None, [], [0, 0], [1]):
            with self.subTest(appearance=appearance):
                obs = dict(self.unknown, appearance=appearance, category="container")
                result = self.reduce(obs)
                old, pending = result["inventory"]
                self.assertEqual(old["state"], "present")
                self.assertNotIn("needs_review", old)
                self.assertEqual(pending["state"], "pending_addition")
                self.assertTrue(pending["needs_review"])
                again = self.reduce(obs, prior=result["inventory"])
                self.assertEqual(again["inventory"], result["inventory"])
                self.assertFalse(again["changes"])
                resolved = self.reduce(
                    dict(item(), appearance=[1, 0]), prior=again["inventory"]
                )
                self.assertFalse(
                    any(x.get("needs_review") for x in resolved["inventory"])
                )
                self.assertEqual(resolved["inventory"][0]["id"], "old")

    def test_later_appearance_resolves_pending_dispute(self):
        first = self.reduce(dict(self.unknown, appearance=None))
        result = self.reduce(
            dict(self.unknown, appearance=[1, 0]), prior=first["inventory"]
        )
        old, pending = result["inventory"]
        self.assertTrue(old["evidence"]["carried_from_prior"])
        self.assertEqual(pending["state"], "removed")
        self.assertFalse(pending.get("needs_review"))

    def test_opening_unknown_or_no_motion_does_not_prove_removal(self):
        for opts in [dict(before=[self.unknown]), dict(motion=False)]:
            old, pending = self.reduce(self.unknown, **opts)["inventory"]
            self.assertEqual(old["state"], "present")
            self.assertEqual(old["appearance"], [1, 0])
            self.assertTrue(pending["needs_review"])

    def test_appearance_boundary_and_unrelated_conflict(self):
        obs = dict(
            self.unknown,
            appearance=[4, 3],
            evidence=dict(candidates=[dict(code="other", conflict=True)]),
        )
        (matched,) = self.reduce(obs, reid_similarity=0.8)["inventory"]
        self.assertTrue(matched["evidence"]["carried_from_prior"])
        old, new = self.reduce(obs, reid_similarity=0.81)["inventory"]
        self.assertEqual(old["state"], "recently_removed")
        self.assertIsNone(new["sku"])
        old, new = self.reduce(dict(obs, object_id="new"), reid_similarity=0.8)[
            "inventory"
        ]
        self.assertEqual(old["state"], "present")
        self.assertEqual(new["id"], "new")
        self.assertTrue(new["needs_review"])

    def test_camera_scope_and_weak_sighting(self):
        self.old["camera"] = "front"
        old, new = self.reduce(dict(self.unknown, camera="back"))["inventory"]
        self.assertEqual(old, self.old)
        self.assertNotIn("needs_review", new)
        weak = dict(self.unknown, count=1)
        self.assertEqual(self.reduce(weak)["inventory"][0], self.old)
