import unittest, tempfile
from pathlib import Path
from inv.nodes.store import db, commit, latest


class Persistence(unittest.TestCase):
    def test_finalize_once(self):
        with tempfile.TemporaryDirectory() as d:
            con = db(Path(d))
            commit(con, "1", False, {"status": "occupied"})
            self.assertEqual(latest(con)["status"], "uninitialized")
            self.assertEqual(latest(con, True)["status"], "occupied")
            commit(con, "1", True, {"status": "empty"})
            commit(con, "1", True, {"status": "occupied"})
            self.assertEqual(latest(con)["status"], "empty")
            con.close()

    def test_disconnect_withdraws_preview_but_retains_history(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            con = db(root)
            commit(con, "1", True, {"status": "empty"})
            commit(con, "2", False, {"status": "occupied"})
            self.assertEqual(latest(con, True, root)["status"], "occupied")
            job = root / "queue" / "2"
            job.mkdir(parents=True)
            (job / "failed").touch()
            self.assertEqual(latest(con, True, root), latest(con))
            self.assertEqual(
                con.execute("select count(*) from sessions").fetchone()[0], 2
            )
            con.close()

    def test_history_only_from_committed_present_units(self):
        from inv.nodes.store import history

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            con = db(root)
            meta = ["brand", "name", "500g"]

            def snapshot(code, state="present"):
                return dict(inventory=[dict(sku=code, state=state, sku_meta=meta)])

            commit(con, "1", False, snapshot("preview"))
            self.assertEqual(history(con), {})
            commit(con, "1", True, snapshot("a"))
            commit(con, "1", True, snapshot("retry"))
            commit(con, "2", True, snapshot("a", "removed"))
            commit(con, "3", True, snapshot("b", "pending_addition"))
            commit(con, "4", False, snapshot("preview"))
            self.assertEqual(history(con), {"a": meta})
            con.execute("drop table sku_history")
            con.close()
            with db(root) as migrated:
                self.assertEqual(history(migrated), {"a": meta})
            migrated.close()

    def test_remove_one_unit_across_late_commits(self):
        from inv.nodes.store import remove_unit, history

        with tempfile.TemporaryDirectory() as d:
            con = db(Path(d))
            items = [dict(id=i, sku="same", state="present") for i in ("a", "b")]
            commit(con, "1", True, dict(session="1", inventory=items))
            self.assertTrue(remove_unit(con, "1", "a"))
            self.assertFalse(remove_unit(con, "1", "a"))
            commit(con, "2", True, dict(session="2", inventory=items))
            self.assertFalse(remove_unit(con, "1", "b"))
            self.assertEqual(
                [x["state"] for x in latest(con)["inventory"]], ["removed", "present"]
            )
            self.assertIn("same", history(con))
            con.close()


class Identity(unittest.TestCase):
    def test_identity_override(self):
        from inv.nodes.store import identify, history
        from inv.nodes.reconcile import run

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            con = db(root)
            meta = ["brand", "pasta", ""]
            item = dict(
                id="a",
                sku="123",
                state="present",
                sku_meta=meta,
                label="bag",
                sig=[5],
                box=[0, 0, 10, 10],
                count=2,
            )
            commit(
                con, "1", True, dict(session="1", inventory=[item, dict(item, id="b")])
            )
            self.assertTrue(identify(con, "1", "a", 0, name="Leftovers"))
            self.assertFalse(identify(con, "1", "a", 0, name="stale"))
            con.close()
            con = db(root)
            self.addCleanup(con.close)
            a, b = latest(con)["inventory"]
            self.assertEqual((a["sku"], a["sku_meta"], b["sku"]), (None, None, "123"))
            result = run(
                dict(
                    inventory=[a],
                    after=[dict(item, evidence={"barcode": ["123"]})],
                    before=[],
                    events=[],
                    clear=True,
                ),
                {},
            )
            self.assertEqual(result["inventory"][0]["state"], "unknown_present")
            self.assertIsNone(result["inventory"][0]["sku"])
            commit(
                con, "2", True, dict(session="2", inventory=[dict(item, sku="wrong")])
            )
            self.assertNotIn("wrong", history(con))
            self.assertTrue(identify(con, "2", "a", 1, "456", meta))
            self.assertEqual(latest(con)["inventory"][0]["sku"], "456")
            self.assertEqual(set(history(con)), {"123", "456"})
            self.assertFalse(con.execute("select * from names").fetchall())


class SnapshotGrowth(unittest.TestCase):
    def database(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        con = db(Path(folder.name))
        self.addCleanup(con.close)
        return con

    def test_constant_inventory_churn(self):
        from inv.nodes import reconcile, store

        for manual in (True, False):
            with self.subTest(manual=manual):
                con = self.database()
                sizes = []
                for i in range(40):
                    unit = f"{i:03}"
                    data = reconcile.run(
                        dict(inventory=latest(con)["inventory"], clear=False), {}
                    )
                    self.assertEqual(data["inventory"], [])
                    data["inventory"].append(
                        dict(
                            id=unit,
                            state="present",
                            sku="A",
                            appearance=[100, -45] * 512,
                            needs_review=True,
                            box=[0, 0, 10, 10],
                        )
                    )
                    commit(con, unit, True, dict(data, session=unit))
                    if manual:
                        self.assertTrue(store.remove_unit(con, unit, unit))
                    else:
                        for j, state in enumerate(
                            ("recently_removed", "recently_removed", "removed")
                        ):
                            key = f"{unit}-{j}"
                            data = reconcile.run(
                                dict(
                                    inventory=latest(con)["inventory"],
                                    clear=True,
                                    after=[],
                                    before=[],
                                    events=[],
                                ),
                                {},
                            )
                            self.assertEqual(data["inventory"][0]["state"], state)
                            commit(con, key, True, dict(data, session=key))
                        self.assertEqual(data["changes"][0]["state"], "removed")
                    if i in (19, 39):
                        sizes.append(
                            con.execute(
                                "select sum(length(data)) from sessions"
                            ).fetchone()[0]
                        )
                self.assertLessEqual(sizes[1], 2.1 * sizes[0])
                self.assertEqual(
                    store.explain(con, latest(con), "000")["state"], "removed"
                )

    def test_restore_legacy_snapshot_and_explain_correction(self):
        from inv.nodes import reconcile, store

        source, restored = self.database(), self.database()
        inventory = [
            dict(id="old", state="removed"),
            dict(id="pending", state="pending_addition"),
            dict(id="unit", state="present", sku="A"),
        ]
        commit(source, "1", True, dict(session="1", inventory=inventory))
        self.assertTrue(store.identify(source, "1", "unit", 0, "B"))
        self.assertTrue(store.remove_unit(source, "1", "unit", 1))
        source.backup(restored)
        original = restored.execute("select data from sessions").fetchone()
        data = reconcile.run(
            dict(inventory=latest(restored)["inventory"], clear=False), {}
        )
        self.assertEqual(data["inventory"], [inventory[1]])
        commit(restored, "2", True, dict(data, session="2"))
        commit(restored, "1", True, data)
        self.assertEqual(
            restored.execute("select data from sessions where id='1'").fetchone(),
            original,
        )
        item = store.explain(restored, latest(restored), "unit")
        self.assertTrue(item["manually_removed"])
        self.assertEqual(item["sku"], "B")
        self.assertIsNone(store.explain(restored, latest(restored), "absent"))
