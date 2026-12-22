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

    def test_listener_readiness(self):
        import socket
        from inv.release import listening

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            self.assertFalse(listening(os.getpid(), port))
            sock.listen()
            self.assertTrue(listening(os.getpid(), port))

    def test_options(self):
        with patch.dict(os.environ, FROST_SERVER_CONTROL_PORT="25552"):
            self.assertEqual(Options.read({}).control_port, 25552)
        self.assertEqual(
            load(config="inventory.yaml", release=True)["log_level"], "release"
        )
        with self.assertRaises(ValueError):
            Options.read({"server": {"input": "unknown"}})

        for bad in (None, {"control": 1}, {"push": "url"}):
            with self.assertRaises(ValueError):
                Options.read({"server": bad})

    def test_resubmit_only_after_failure_without_inventory(self):
        from contextlib import contextmanager

        @contextmanager
        def validated(*args):
            tmp = self.root / "staged"
            tmp.write_bytes(b"video")
            yield tmp, None

        with patch("inv.release.validated_upload", validated):
            first = self.s.upload("a.mov", 5, None)
            self.s.update(self.s.waiting.popleft(), state="failed")
            second = self.s.upload("a.mov", 5, None)
            self.assertNotEqual(first["id"], second["id"])
            job = self.s.waiting.popleft()
            self.s.update(job, state="review")
            self.s.cleanup(job, "review")
            self.assertFalse((job / "source.video").exists())
            self.assertEqual(self.s.upload("b.mov", 5, None)["id"], second["id"])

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

    def test_http_modes(self):
        import socket
        from contextlib import ExitStack
        from http.client import HTTPConnection
        from inv.web import serve_release
        from inv import access, master
        self.enterContext(patch.object(master, "MASTER", self.root / "config.yaml"))
        from inv.release import client

        with ExitStack() as ports:

            def reserve():
                sock = ports.enter_context(socket.socket())
                sock.bind(("127.0.0.1", 0))
                return sock.getsockname()[1]

            control, user, dev = reserve(), reserve(), reserve()
        cfg = {"settings": {}, "server": {"control": {"port": control}}}
        opts = {
            "FROST_WEB_PORT": str(user),
            "FROST_DEV_WEB_PORT": str(dev),
            "FROST_DEV_STATE": str(self.root / "development"),
        }

        def request(port, path, method="GET", headers=None):
            conn = HTTPConnection("127.0.0.1", port, timeout=4)
            try:
                role = {control: "control", user: "web", dev: "dev-web"}[port]
                auth = {"Authorization": access.basic(access.key(role))}
                conn.request(method, path, headers={**auth, **(headers or {})})
                res = conn.getresponse()
                res.read()
                return res.status
            finally:
                conn.close()

        for a, b in [(True, True), (True, False), (False, True), (False, False)]:
            opts.update(FROST_WEB_ENABLED=str(a), FROST_DEV_WEB_ENABLED=str(b))
            with serve_release(Server(cfg, self.root), opts):
                self.assertTrue(client(cfg, "status", [])["ready"])
                self.assertEqual(request(control, "/"), 404)
                self.assertEqual(
                    request(
                        control,
                        "/api/door/open",
                        "POST",
                        {"Content-Type": "application/json"},
                    ),
                    409,
                )
                self.assertEqual(
                    request(
                        control, "/api/upload", "POST", {"Origin": "http://unknown"}
                    ),
                    403,
                )
                for active, port in ((a, user), (b, dev)):
                    if active:
                        self.assertEqual(
                            request(port, "/api/door/open", "POST", {
                                "Origin": f"http://127.0.0.1:{port}",
                                "Content-Type": "application/json",
                            }),
                            404,
                        )
                    if active:
                        self.assertEqual(request(port, "/"), 200)
                    else:
                        with self.assertRaises(ConnectionRefusedError):
                            request(port, "/")

    def test_already_committed_after_crash(self):
        job = self.s.new()
        self.s.enqueue(job, "file")
        con = db(self.root)
        self.addCleanup(con.close)
        commit(con, job.name, True, dict(inventory=[], changes=[]))
        other = Server(self.cfg, self.root)
        other.restore()
        with patch("inv.release.consume") as run:
            other.process(other.waiting.popleft(), None)
            run.assert_not_called()
        self.assertEqual(other.last["state"], "complete")

    def test_live_capture_preserves_segment_policy(self):
        cfg = dict(self.cfg, source="rtsp://localhost/test",
                   server={"input": "pull"}, capture={"follow_segments": True})
        server = Server(cfg, self.root)
        self.assertTrue(server.capture["follow_segments"])

    def test_failed_push_receiver_never_seals_partial_capture(self):
        server = Server(dict(self.cfg, server={"input": "push"},
                             capture={"follow_segments": True}), self.root)
        job = server.new()
        (job / "0000000.mkv").touch()
        with (
            patch.object(server, "new", return_value=job),
            patch("inv.release.subprocess.Popen") as spawn,
            patch("inv.release.inspect_clip") as inspect,
            patch("inv.release.cleanup", side_effect=lambda p: server.stop.set()),
        ):
            spawn.return_value.poll.return_value = 1
            server.push()
            self.assertIn("-segment_format_options", spawn.call_args.args[0])
            inspect.assert_not_called()
        self.assertTrue((job / "failed").exists())
        self.assertFalse((job / "closed").exists())
        self.assertIsNone(server.live)
