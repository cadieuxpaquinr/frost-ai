"""Local file ingestion must authorize a request before parsing media."""

import io
import os
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from inv import access, master
from inv.dashboard import validated_upload
from inv.release import Server
from inv.server_config import Options
from inv.web import ThreadingHTTPServer, handler


class Transport(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(master, "MASTER", self.root / "config.yaml"))

    def test_upload_authorization(self):
        with patch.dict(os.environ, {}, clear=True):
            defaults = Options.read({})
            service = Server({"settings": {}}, self.root)
        self.assertEqual(
            (defaults.control_host, defaults.push_host), ("127.0.0.1",) * 2
        )
        request = handler(self.root, False, service=service, control=True)
        server = self.enterContext(
            ThreadingHTTPServer((defaults.control_host, 0), request)
        )
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        with patch.object(service, "upload", return_value={"id": "fixture"}) as upload:
            for role, status in [
                (None, 401),
                ("web", 401),
                ("dev-web", 401),
                ("control", 202),
            ]:
                headers = {
                    "Content-Type": "application/octet-stream",
                    "X-Frost-Filename": "test.mp4",
                }
                if role:
                    headers["Authorization"] = access.basic(access.key(role))
                with closing(HTTPConnection(*server.server_address, timeout=5)) as conn:
                    conn.request("POST", "/api/upload", b"media", headers)
                    res = conn.getresponse()
                    self.assertEqual(res.status, status)
                    res.read()
                self.assertEqual(upload.call_count, int(status == 202))

    def test_probe_scope(self):
        data = b"\0\0\0\x08ftyp"
        with patch("inv.dashboard.subprocess.run") as probe:
            probe.return_value.returncode = 0
            probe.return_value.stdout = b"video"
            with validated_upload(self.root, 8, "test.mp4", 8, io.BytesIO(data)) as (
                path,
                _,
            ):
                self.assertEqual(path.read_bytes(), data)
                args = probe.call_args.args[0]
                self.assertEqual(args[-1], str(path))
                self.assertEqual(args[args.index("-protocol_whitelist") + 1], "file")
                self.assertEqual(
                    set(args[args.index("-format_whitelist") + 1].split(",")),
                    set(["mov", "matroska", "webm", "mp4", "m4a", "3gp", "3g2", "mj2"]),
                )
                self.assertGreater(probe.call_args.kwargs["timeout"], 0)
            self.assertFalse(path.exists())
