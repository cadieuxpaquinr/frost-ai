"""Fault injection in disposable release queues and SQLite databases."""

import json
import multiprocessing
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from inv.nodes import store
from inv.release import Server


def snapshot(key, sku):
    return dict(
        session=key,
        inventory=[dict(id=key, sku=sku, state="present")],
        changes=[dict(id=key)],
    )


def crash_writer(root, key, before_commit):
    con = store.db(root)
    con.execute("pragma wal_autocheckpoint=0")
    store.commit(con, "0", True, snapshot("0", "base"))
    store.commit(con, key, False, snapshot(key, "preview"))
    if before_commit:
        # Interrupt after both writes but before the connection commits.
        remember = store.remember

        def interrupt(con, data):
            remember(con, data)
            os._exit(41)

        store.remember = interrupt
    store.commit(con, key, True, snapshot(key, "final"))
    os._exit(42)


class Recovery(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cfg = dict(settings={}, camera="one", storage="test")
        self.server = Server(self.cfg, self.root)

    def check_restart(self, before_commit=False, torn=False):
        job = self.server.new()
        self.server.enqueue(job, "push")
        writer = multiprocessing.get_context("spawn").Process(
            target=crash_writer, args=(self.root, job.name, before_commit)
        )
        writer.start()
        writer.join(30)
        if writer.is_alive():
            writer.kill()
            writer.join()
            self.fail("writer hung")
        self.assertEqual(writer.exitcode, 41 if before_commit else 42)
        if torn:
            # Simulate losing the tail of the last transaction before durable flush.
            (self.root / "inventory.sqlite-shm").unlink(missing_ok=True)
            wal = self.root / "inventory.sqlite-wal"
            os.truncate(wal, wal.stat().st_size - 128)
        review = before_commit or torn
        with closing(store.db(self.root)) as con:
            self.assertEqual(con.execute("pragma integrity_check").fetchone(), ("ok",))
            self.assertEqual(store.latest(con)["session"], "0" if review else job.name)
            self.assertEqual(
                set(store.history(con)), {"base"} if review else {"base", "final"}
            )
        restarted = Server(self.cfg, self.root)
        restarted.restore()
        with patch("inv.release.consume") as consume:
            restarted.process(restarted.waiting.popleft(), None)
            consume.assert_not_called()
        self.assertEqual(restarted.last["state"], "review" if review else "complete")
        with closing(store.db(self.root)) as con:
            store.commit(con, job.name, True, snapshot(job.name, "retry"))
            data = store.latest(con)
            self.assertEqual(data["session"], job.name)
            self.assertEqual(
                data["inventory"][0]["sku"], "preview" if review else "final"
            )
            self.assertEqual(bool(data.get("needs_review")), review)
            self.assertEqual(
                set(store.history(con)), {"base"} if review else {"base", "final"}
            )
        again = Server(self.cfg, self.root)
        again.restore()
        self.assertFalse(again.waiting)

    def test_exit_before_commit(self):
        self.check_restart(before_commit=True)

    def test_exit_after_commit(self):
        self.check_restart()

    def test_torn_wal(self):
        self.check_restart(torn=True)

    def test_full_database_then_retry(self):
        with closing(store.db(self.root)) as con:
            store.commit(con, "0", True, snapshot("0", "base"))
            pages = con.execute("pragma page_count").fetchone()[0]
            con.execute(f"pragma max_page_count={pages}")
            data = dict(snapshot("1", "next"), evidence="x" * 262144)
            with self.assertRaises(sqlite3.OperationalError) as err:
                store.commit(con, "1", True, data)
            self.assertEqual(err.exception.sqlite_errorcode, sqlite3.SQLITE_FULL)
        with closing(store.db(self.root)) as con:
            self.assertEqual(store.latest(con), snapshot("0", "base"))
            self.assertEqual(set(store.history(con)), {"base"})
            store.commit(con, "1", True, data)
        with closing(store.db(self.root)) as con:
            self.assertEqual(store.latest(con), data)
            self.assertEqual(set(store.history(con)), {"base", "next"})

    def test_ordered_retries(self):
        keys = [f"{i:05}" for i in range(2000)]
        with closing(store.db(self.root)) as con:
            for key in keys:
                store.commit(con, key, False, snapshot(key, "preview"))
                store.commit(con, key, True, snapshot(key, key))
                store.commit(con, key, False, snapshot(key, "late"))
                store.commit(con, key, True, snapshot(key, "retry"))
        with closing(store.db(self.root)) as con:
            rows = con.execute("select id,final,data from sessions order by id")
            self.assertEqual(
                [(k, f, json.loads(d)) for k, f, d in rows],
                [(k, 1, snapshot(k, k)) for k in keys],
            )
            self.assertEqual(set(store.history(con)), set(keys))
