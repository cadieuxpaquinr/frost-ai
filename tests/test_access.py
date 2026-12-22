from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from inv import access, master
from inv.release import Server, client
from inv.web import ThreadingHTTPServer, handler


class ListenerAccess(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.cfg = self.root / "config.yaml"
        self.cfg.write_text("user: {web: {require_login: true}}")
        self.enterContext(patch.object(master, "MASTER", self.cfg))
        self.service = Server({"settings": {}}, self.root)

    def test_key_creation_and_permissions(self):
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(len(set(pool.map(access.key, ["web"] * 16))), 1)
        path = self.root / ".local-profiles/web.key"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            access.key("web")

    def test_separate_listener_credentials(self):
        for dev, control, role, path in [
            (False, False, "web", "/api/inventory"),
            (True, False, "dev-web", "/"),
            (False, True, "control", "/api/status"),
        ]:
            request = handler(
                self.root,
                dev,
                service=self.service,
                control=control,
            )
            with ThreadingHTTPServer(("127.0.0.1", 0), request) as server:
                Thread(target=server.serve_forever, daemon=True).start()
                try:
                    for key, status in [(None, 401), ("admin", 401), (role, 200)]:
                        conn = HTTPConnection(*server.server_address, timeout=3)
                        headers = (
                            {"Authorization": access.basic(access.key(key))}
                            if key
                            else {}
                        )
                        conn.request("GET", path, headers=headers)
                        response = conn.getresponse()
                        self.assertEqual(response.status, status)
                        self.assertEqual(
                            response.getheader("Cross-Origin-Resource-Policy"),
                            "same-origin",
                        )
                        response.read()
                        conn.close()
                    if control:
                        cfg = {"server": {"control": {"port": server.server_port}}}
                        self.assertTrue(client(cfg, "status", [], self.cfg)["ready"])
                finally:
                    server.shutdown()

    def test_capacity_recovers_after_a_handler_finishes(self):
        from threading import BoundedSemaphore
        from unittest.mock import Mock

        with ThreadingHTTPServer(("127.0.0.1", 0), handler(self.root, False)) as server:
            server.connections = BoundedSemaphore(1)
            request = Mock()
            with server.connections:
                server.process_request(request, ("127.0.0.1", 1))
                request.close.assert_called_once()
            server.connections.acquire()
            with patch.object(server, "finish_request"):
                server.process_request_thread(request, ("127.0.0.1", 2))
            self.assertTrue(server.connections.acquire(False))

    def test_local_admin_only(self):
        from inv.dashboard import Dashboard

        self.assertTrue(access.require_local({}))
        self.assertFalse(access.require_local({"FROST_WEB_REQUIRE_LOGIN": "false"}))
        request = handler(self.root, True, Dashboard(self.root / "dev", {}))
        self.addCleanup(request.hub.close)
        with ThreadingHTTPServer(("127.0.0.1", 0), request) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                for host, expected in [("192.0.2.1", 403), ("127.0.0.1", 200)]:
                    authority = f"{host}:{server.server_port}"
                    conn = HTTPConnection(*server.server_address, timeout=5)
                    conn.request(
                        "POST",
                        "/api/admin",
                        b'{"action":"settings"}',
                        {
                            "Authorization": access.basic(access.key("dev-web")),
                            "Host": authority,
                            "Origin": "http://" + authority,
                            "X-Frost-Key": access.key("admin"),
                            "Content-Type": "application/json",
                        },
                    )
                    res = conn.getresponse()
                    self.assertEqual(res.status, expected, res.read())
                    conn.close()
            finally:
                server.shutdown()
