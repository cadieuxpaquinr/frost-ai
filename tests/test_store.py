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
