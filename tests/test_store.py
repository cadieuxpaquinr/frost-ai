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
