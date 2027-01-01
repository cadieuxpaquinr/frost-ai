"""Run from an isolated AKS archive as described in docs/validation/reliability.md."""

import os
import socket
import ssl
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from inv import access, master, segments, web
from inv.release import Server


class SegmentTLS(unittest.TestCase):
    def test_segment_exchange(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(master, "MASTER", root / "config.yaml"))
        cert, key = root / "cert.pem", root / "key.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                key,
                "-out",
                cert,
            ],
            check=True,
            stderr=subprocess.PIPE,
        )
        edge = root / "edge"
        edge.mkdir()
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=size=64x64",
                "-frames:v",
                "1",
                "-c:v",
                "libx264",
                edge / "0000000.mkv",
            ],
            check=True,
        )
        (edge / "closed").touch()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        cfg = {
            "settings": {},
            "server": {"input": "segments", "control": {"port": port}},
        }
        service = Server(cfg, root)
        options = {"FROST_WEB_ENABLED": "false", "FROST_DEV_WEB_ENABLED": "false"}
        load = ssl.SSLContext.load_cert_chain

        def mount(ctx, certfile, keyfile):
            self.assertEqual((certfile, keyfile), ("/tls/tls.crt", "/tls/tls.key"))
            load(ctx, cert, key)

        self.enterContext(patch.object(ssl.SSLContext, "load_cert_chain", mount))
        self.enterContext(web.serve_release(service, options))
        url = f"https://127.0.0.1:{port}"
        with self.assertRaisesRegex(ValueError, "HTTPS required"):
            segments.upload(edge, url.replace("https", "http"))
        self.enterContext(patch.dict(os.environ, FROST_EDGE_PASSWORD=access.key("web")))
        with (
            patch("inv.segments.time.sleep"),
            self.assertRaises(ssl.SSLCertVerificationError),
        ):
            segments.upload(edge, url)
        os.environ["SSL_CERT_FILE"] = str(cert)
        with self.assertRaisesRegex(ValueError, "401"):
            segments.upload(edge, url)
        self.assertFalse(service.waiting)
        os.environ["FROST_EDGE_PASSWORD"] = access.key("control")
        segments.upload(edge, url)
        segments.upload(edge, url)
        (job,) = service.waiting
        self.assertTrue((job / "closed").exists())
        self.assertEqual(
            (job / "0000000.mkv").read_bytes(), (edge / "0000000.mkv").read_bytes()
        )


if __name__ == "__main__":
    unittest.main()
