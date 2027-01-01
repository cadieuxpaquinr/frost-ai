"""Fault injection in disposable release queues and SQLite databases."""

import io
import json
import multiprocessing
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from inv.backend import execute
from inv.nodes import store
from inv.release import Server
from inv.runtime import Runtime


def snapshot(key, sku):
    return {
        "session": key,
        "inventory": [{"id": key, "sku": sku, "state": "present"}],
        "changes": [{"id": key}],
    }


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
        self.cfg = {"settings": {}, "camera": "one", "storage": "test"}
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

    def test_bad_upload_releases_capacity(self):
        data = b"\x00\x00\x00\x08ftyp"
        for size, message in [(16, "Incomplete upload"), (8, "No readable video")]:
            with self.assertRaisesRegex(ValueError, message):
                self.server.upload("test.mp4", size, io.BytesIO(data))
            self.assertFalse(self.server.waiting)
            self.assertFalse(list(self.root.glob("*.part")))
            self.assertFalse(list(self.server.folder.iterdir()))

    def test_repeated_worker_exit_then_success(self):
        marker = self.root / "once"
        cfg = dict(
            self.cfg,
            timeout=10,
            nodes={
                "arms": {"command": [sys.executable, "tests/flaky.py", str(marker)]}
            },
        )
        runtime = Runtime(cfg, self.root / "nodes")
        self.addCleanup(runtime.close)
        runtime.begin("test")
        start = runtime.start

        def crash_each_time(*args, **kwargs):
            marker.unlink(missing_ok=True)
            start(*args, **kwargs)

        with patch.object(runtime, "start", side_effect=crash_each_time) as starts:
            with self.assertRaisesRegex(RuntimeError, "unavailable arms"):
                runtime.call("arms", frames=[])
            self.assertEqual(starts.call_count, 2)
            self.assertNotIn("arms", runtime.live)
        self.assertEqual(runtime.call("arms", frames=[]), {"activity": []})

    def test_cuda_exhaustion_policy(self):
        def infer(cfg):
            if cfg["device"] == "cuda":
                raise RuntimeError("CUDA out of memory")
            return cfg["precision"]

        cfg = {"device": "cuda"}
        self.assertEqual(
            execute("visual", cfg, infer), ("fp32", "cpu", "CUDA out of memory")
        )
        with self.assertRaisesRegex(RuntimeError, "CUDA out of memory"):
            execute("visual", dict(cfg, allow_cpu_fallback=False), infer)

    @unittest.skipUnless(
        os.getenv("FROST_TEST_CUDA_OOM") == "1", "opt-in CUDA allocator test"
    )
    def test_cuda_allocator_limit(self):
        # Limit only the child allocator. Never try to fill device memory.
        subprocess.run(
            [
                sys.executable,
                "-c",
                """
import torch
from inv.backend import execute
torch.cuda.set_per_process_memory_fraction(0.001)
def allocate(cfg):
    if cfg["device"] == "cuda":
        return torch.empty(256 * 1024**2, device="cuda", dtype=torch.uint8)
    return cfg["precision"]
value, backend, reason = execute("visual", {"device":"cuda"}, allocate)
assert (value,backend) == ("fp32","cpu") and "out of memory" in reason.lower()
""",
            ],
            check=True,
            timeout=60,
        )
