import unittest

from inv.nodes.reconcile import run as reconcile
from inv.nodes.spatial import run


def product(code, group=0, box=(20, 20, 50, 60), **kw):
    return dict(
        sku=code,
        group=group,
        box=list(box),
        label="jar",
        category="unknown",
        sig=[5],
        confidence="high",
        count=2,
        **kw,
    )


def scene(items, inventory=(), session="one", config=None):
    views = [
        dict(group=g, width=100, height=100)
        for g in range(max([x["group"] for x in items] or [0]) + 1)
    ]
    d = dict(
        camera="front",
        session=session,
        items=items,
        inventory=list(inventory),
        views=views,
        events=[],
    )
    after = run(d, config or {})["after"]
    return reconcile(
        dict(
            d,
            before=list(inventory),
            after=after,
            clear=True,
            events=[dict(kind="motion")],
        ),
        {},
    )["inventory"]


class Spatial(unittest.TestCase):
    def test_hide_reopen_and_reveal(self):
        def foreground(g=0):
            return product("front", g, (10, 10, 60, 70))

        inv = scene([product("rear"), foreground(1)])
        back = next(x for x in inv if x["sku"] == "rear")
        self.assertEqual(back["visibility"], "occluded")
        self.assertEqual(back["bbox"], [0.2, 0.2, 0.5, 0.6])
        self.assertEqual(back["occluded_by"], [inv[0]["id"]])
        self.assertEqual(inv[0]["z"], 1)
        again = scene([foreground()], inv, "two")
        self.assertEqual(again[1]["last_seen_session"], "one")
        self.assertEqual(again[1]["state"], "present")
        revealed = scene([product("rear")], again, "three")
        self.assertEqual(revealed[1]["id"], back["id"])
        self.assertEqual(revealed[1]["visibility"], "visible")
        self.assertEqual(revealed[0]["state"], "recently_removed")
        missing = scene([], again, "three")
        self.assertEqual(missing[1]["state"], "recently_removed")

    def test_disappearance_without_arrival_does_not_create_hidden_stock(self):
        def front(g):
            return product("front", g, (10, 10, 60, 70))

        for prior in (product("rear"), product("rear", motion=[dict(dx=-0.8, dy=0)])):
            items = [prior, front(1)]
            if not prior.get("motion"):
                items.append(front(0))
            self.assertEqual([x["sku"] for x in scene(items)], ["front"])
        self.assertEqual(
            len(
                scene(
                    [product("rear"), front(1)], config=dict(occlusion_tracking=False)
                )
            ),
            1,
        )

    def test_duplicate_units_follow_appearance(self):
        first = scene(
            [
                product("a", appearance=[1, 0]),
                product("a", box=(60, 10, 90, 50), appearance=[0, 1]),
            ]
        )
        self.assertNotEqual(first[0]["id"], first[1]["id"])
        second = scene(
            [
                product("a", box=(62, 10, 92, 50), appearance=[0, 1]),
                product("a", appearance=[1, 0]),
            ],
            first,
            "two",
        )
        self.assertEqual([x["id"] for x in first], [x["id"] for x in second])
        self.assertEqual(second[1]["box"][0], 62)

    def test_replacement_and_closed_door_gap_do_not_establish_occlusion(self):
        replaced = scene([product("old"), product("new", 1)])
        self.assertEqual([x["sku"] for x in replaced], ["new"])
        inv = scene([product("old")])
        result = scene([product("new", 0, (5, 5, 60, 70))], inv, "two")
        self.assertEqual([x["sku"] for x in result if x["state"] == "present"], ["new"])

    def test_weak_sighting_is_not_a_blocker(self):
        weak = product("front", 1, (5, 5, 60, 70))
        weak["count"] = 1
        result = scene([product("old"), weak])
        self.assertFalse(any(x["state"] == "present" for x in result))

    def test_three_layers_and_reopening(self):
        def front(group=0):
            return product("front", group, (0, 0, 90, 90))

        first = scene(
            [product("rear"), product("middle", 1, (10, 10, 60, 70)), front(2)]
        )
        for inv in (first, scene([front()], first, "two")):
            self.assertEqual(
                {x["sku"]: x["z"] for x in inv}, {"rear": 0, "middle": 1, "front": 2}
            )
            self.assertTrue(all(x["state"] == "present" for x in inv))

    def test_manual_identity_tracks_unit_and_expires_on_removal(self):
        inv = scene([product("old", appearance=[1, 0])])
        inv[0].update(identity="custom", sku=None, state="unknown_present")
        again = scene(
            [product("old", appearance=[1, 0], evidence={"barcode": ["old"]})],
            inv,
            "next",
        )
        self.assertEqual(len(again), 1)
        self.assertIsNone(again[0]["sku"])
        self.assertEqual(again[0]["id"], inv[0]["id"])
        again[0]["state"] = "removed"
        replaced = scene([product("new", appearance=[0, 1])], again, "last")
        self.assertNotEqual(replaced[-1]["id"], inv[0]["id"])
        self.assertEqual(replaced[-1]["sku"], "new")
        self.assertNotIn("identity", replaced[-1])

    def test_unknown_replacement_does_not_inherit_sku(self):
        prior = scene([product("A", appearance=[127, 0])])
        for appearance, conflict in (
            ([127, 0], True),
            ([0, 127], False),
            ([0, 127], True),
        ):
            with self.subTest(appearance=appearance, conflict=conflict):
                opening = product("A", appearance=[127, 0])
                closing = product(
                    None,
                    1,
                    appearance=appearance,
                    evidence=dict(candidates=[dict(code="A", conflict=conflict)]),
                )
                old, new = scene([opening, closing], prior, "two")
                self.assertEqual(old["id"], prior[0]["id"])
                self.assertEqual(old["state"], "recently_removed")
                self.assertEqual(old["appearance"], [127, 0])
                self.assertEqual(new["id"], closing["object_id"])
                self.assertIsNone(new["sku"])

    def test_matching_appearance_preserves_assignment(self):
        prior = scene([product("A", appearance=[1, 0])])
        (unit,) = scene(
            [product(None, appearance=[4, 3])],
            prior,
            "two",
            config=dict(reid_similarity=0.8),
        )
        self.assertEqual(unit["id"], prior[0]["id"])
        self.assertEqual(unit["evidence"]["corroboration"], "appearance")
