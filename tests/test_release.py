import io
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from inv.release import Server, Conflict
from inv.profiles import load
from inv.nodes.store import db, commit, latest, history
from inv.server_config import Options


class ReleaseTests(TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.cfg = {"server": {"queue_depth": 1}, "settings": {}}
        self.s = Server(self.cfg, self.root)

    def test_options(self):
        with patch.dict(os.environ, FROST_SERVER_CONTROL_PORT="25552"):
            self.assertEqual(Options.read({}).control_port, 25552)
        self.assertEqual(
            load(config="inventory.yaml", release=True)["log_level"], "release"
        )
        with self.assertRaises(ValueError):
            Options.read({"server": {"input": "unknown"}})

    def test_queue(self):
        with self.assertRaises(Conflict):
            self.s.door("open")
        with self.assertRaises(ValueError):
            self.s.upload("bad.mp4", 12, io.BytesIO(b"not a video!"))
        self.assertFalse(self.s.waiting)
        job = self.s.new()
        self.s.enqueue(job, "file")
        with self.assertRaises(Conflict):
            self.s.room()
        other = Server(self.cfg, self.root)
        other.restore()
        self.assertEqual(other.lookup(job.name)["position"], 1)

    def test_retry(self):
        job = self.s.new()
        self.s.enqueue(job, "push")
        (job / "closed").touch()
        with patch("inv.release.consume", side_effect=RuntimeError) as run:
            self.s.process(job, None)
            self.assertEqual(run.call_count, 2)
        self.assertEqual(self.s.last["state"], "failed")
        self.assertTrue((job / "done").exists())

    def test_partial(self):
        job = self.s.new()
        self.s.enqueue(job, "push")
        con = db(self.root)
        self.addCleanup(con.close)
        commit(
            con,
            job.name,
            False,
            dict(session=job.name, inventory=[dict(id="x", sku="a", state="present")]),
        )
        self.s.process(job, None)
        self.assertTrue(latest(con)["needs_review"])
        self.assertEqual(history(con), {})
        self.assertEqual(self.s.last["state"], "review")
        other = Server(self.cfg, self.root)
        other.restore()
        self.assertFalse(other.waiting)

    def test_unclear_end_and_next_session(self):
        from inv.nodes.reconcile import run

        con = db(self.root)
        self.addCleanup(con.close)
        item = dict(
            id="a", sku="one", state="present", box=[0, 0, 1, 1], sig=[0], misses=0
        )
        commit(con, "a", False, dict(inventory=[item], changes=[dict(id="a")]))
        commit(con, "a", True, dict(inventory=[], changes=[], needs_review=True))
        snapshot = latest(con)
        self.assertTrue(snapshot["inventory"][0]["needs_review"])
        self.assertFalse(history(con))
        result = run(
            dict(
                inventory=snapshot["inventory"],
                before=[],
                after=[],
                events=[],
                clear=True,
            ),
            {},
        )
        self.assertEqual(result["inventory"][0]["state"], "recently_removed")
        self.assertNotIn("needs_review", result["inventory"][0])
