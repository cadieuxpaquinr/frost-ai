import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from inv import monitor, telemetry
from inv.dashboard import Dashboard, Timeline
from inv.eventhub import EventHub


class HubTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dashboard = Dashboard(self.root)
        self.hub = EventHub(self.dashboard)
        self.addCleanup(self.hub.close)
        self.rev = 0
        self.until(lambda s: not s["running"])

    def until(self, test):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            self.rev, s = self.hub.wait(self.rev, "auto", 0.5)
            if s and test(s):
                return s
        self.fail("No matching notification")

    def drain(self):
        # File creation, writing and closing can arrive in separate batches.
        while True:
            self.rev, update = self.hub.wait(self.rev, "auto", 0.05)
            if not update:
                return

    def test_worker_exit_without_final_event(self):
        p = self.root / "worker"
        p.mkdir()
        with subprocess.Popen(["sleep", "30"]) as proc:
            try:
                self.dashboard.proc = proc
                live = self.root / f"live-{proc.pid}-test" / "session-test"
                live.mkdir(parents=True)
                (live / "ready").touch()
                self.until(lambda s: s.get("run") == "session-test")
                proc.kill()
                self.until(lambda s: not s["sources"])
            finally:
                proc.kill()

    def test_external(self):
        cfg = {
            "_monitor": str(self.root),
            "settings": {"reader": "server"},
            "storage": "test",
        }
        with monitor.publisher(cfg), monitor.session(cfg, self.root):
            self.until(lambda s: s["running"])
            telemetry.emit("queue", stage="hands", image=None, id="a")
            telemetry.emit("start", stage="hands", slot=0, id="a")
            active = self.until(lambda s: s["stages"]["hands"]["slots"][0])
            telemetry.emit("finish", stage="hands", id="a")
            self.until(lambda s: s["stages"]["hands"]["actual"] == 1)
            self.assertTrue(active["stages"]["hands"]["slots"][0]["busy"])
            self.drain()
            with patch.object(
                self.dashboard, "replay_status", wraps=self.dashboard.replay_status
            ) as read:
                self.until(lambda s: s["stages"]["hands"]["actual"] == 0)
                read.assert_not_called()
            (self.root / "camera.tmp").write_bytes(b"\xff\xd8abc")
            (self.root / "camera.tmp").replace(self.root / "camera.jpg")
            self.until(lambda s: s["camera"])
            (self.root / "closed").touch()
            self.until(lambda s: s["phase"] == "Draining")
        self.until(lambda s: not s["running"])

    def test_burst_slow_viewer_and_reconnection(self):
        from inv.dashboard import Updates

        cfg = {
            "_monitor": str(self.root),
            "settings": {"reader": "cpu"},
            "storage": "test",
        }
        with monitor.publisher(cfg), monitor.session(cfg, self.root):
            initial = self.until(lambda s: s["running"])
            slow = Updates()

            def consume(viewer, status):
                packet = viewer.encode(status, trace=self.dashboard.trace_data)
                return json.loads(packet.removeprefix(b"data: "))

            consume(slow, initial)
            for i in range(50):
                telemetry.emit("queue", stage="hands", image=None, id=str(i))
                telemetry.emit("start", stage="hands", slot=0, id=str(i))
                telemetry.emit("finish", stage="hands", id=str(i))
            latest = self.until(lambda s: s["stages"]["hands"]["count"] == 50)
            self.assertEqual(latest["stages"]["hands"]["slots"][0]["id"], "49")
            for viewer in (slow, Updates()):
                packet = consume(viewer, latest)
                self.assertEqual(len(packet["timeline"]["spans"]), 50)
            self.assertEqual(initial["stages"]["hands"]["count"], 0)

    def test_replace_and_idle(self):
        p = self.root / "run"
        p.mkdir()
        self.dashboard.timeline = Timeline(p)
        path = p / "events.jsonl"

        def init(n):
            return (
                json.dumps(
                    {
                        "event": "init",
                        "total": n,
                        "reader": "cpu",
                        "stages": {},
                        "time": time.monotonic(),
                    }
                )
                + "\n"
            )

        path.write_text(init(1))
        self.dashboard.pointer.write_text("run")
        first = self.until(lambda s: s.get("total") == 1)
        (p / "tmp").write_text(init(2))
        (p / "tmp").replace(path)
        second = self.until(lambda s: s.get("total") == 2)
        self.assertNotEqual(first["generation"], second["generation"])
        self.assertEqual(self.hub.wait(0, "dev")[1]["total"], 2)
        self.drain()
        with patch.object(self.dashboard, "replay_status") as read:
            self.assertIsNone(self.hub.wait(self.rev, "dev", 0.15)[1])
            read.assert_not_called()
