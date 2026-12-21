import json
from pathlib import Path
import tempfile
import time
import unittest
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

    def test_external(self):
        cfg = dict(
            _monitor=str(self.root), settings={"reader": "server"}, storage="test"
        )
        with monitor.publisher(cfg), monitor.session(cfg, self.root):
            self.until(lambda s: s["running"])
            telemetry.emit("queue", stage="hands", image=None, id="a")
            telemetry.emit("start", stage="hands", slot=0, id="a")
            active = self.until(lambda s: s["stages"]["hands"]["slots"][0])
            telemetry.emit("finish", stage="hands", id="a")
            self.until(lambda s: s["stages"]["hands"]["actual"] == 1)
            self.assertTrue(active["stages"]["hands"]["slots"][0]["busy"])
            while self.hub.wait(self.rev, "auto", 0.05)[1] is not None:
                self.rev, _ = self.hub.wait(self.rev, "auto")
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

    def test_replace_and_idle(self):
        p = self.root / "run"
        p.mkdir()
        self.dashboard.timeline = Timeline(p)
        path = p / "events.jsonl"

        def init(n):
            return (
                json.dumps(
                    dict(
                        event="init",
                        total=n,
                        reader="cpu",
                        stages={},
                        time=time.monotonic(),
                    )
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
        with patch.object(self.dashboard, "replay_status") as read:
            self.assertIsNone(self.hub.wait(self.rev, "dev", 0.15)[1])
            read.assert_not_called()
