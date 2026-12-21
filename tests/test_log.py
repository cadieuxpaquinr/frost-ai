import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from inv.log import DEBUG, DEV, RELEASE, configure, log


class LogTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("FROST_LOG_LEVEL", None)

    def test_levels(self):
        self.assertEqual(configure(), DEV)
        for level, expected in [(DEBUG, 3), (DEV, 2), (RELEASE, 1)]:
            configure(override=level)
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                for k in (DEBUG, DEV, RELEASE):
                    log(k, "test\nmessage")
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(len(err.getvalue().splitlines()), expected)
            self.assertIn("[RELEASE]", err.getvalue())
            self.assertIn("test\\nmessage", err.getvalue())

    def test_precedence_and_children(self):
        self.assertEqual(configure("DEBUG"), DEBUG)
        self.assertEqual(configure(DEV), DEBUG)
        self.assertEqual(configure(DEV, RELEASE), RELEASE)
        child = subprocess.run(
            [
                sys.executable,
                "-c",
                "from inv.log import *; log(DEV,'hidden'); log(RELEASE,'visible')",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertNotIn("hidden", child.stderr)
        self.assertIn("visible", child.stderr)

    def test_invalid(self):
        with self.assertRaises(ValueError):
            configure("noisy")

    def test_cli_override_preserves_json_and_yaml(self):
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom.yaml"
            content = (
                f"profile: fast\nstate: {tmp}\ndevelopment: {{log_level: debug}}\n"
            )
            path.write_text(content)
            args = [sys.executable, "-m", "inv.cli", "list", "--config", str(path)]
            for env, flags, verbose in [
                ({}, [], True),
                ({"FROST_LOG_LEVEL": "release"}, [], False),
                ({"FROST_LOG_LEVEL": "release"}, ["--log-level", "debug"], True),
            ]:
                result = subprocess.run(
                    args + flags,
                    env={**os.environ, **env},
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertEqual("[DEBUG]" in result.stderr, verbose)
                self.assertEqual(json.loads(result.stdout)["items"], [])
            self.assertEqual(path.read_text(), content)

    def test_web_diagnostics(self):
        import tempfile
        from pathlib import Path
        from inv.web import handler
        from inv import master

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.yaml"
            path.write_text("development: {log_level: release}")
            with patch.object(master, "MASTER", path):
                options = master.web_options()
            configure(options["FROST_LOG_LEVEL"])
            cls = handler(Path(d), True)
            req = cls.__new__(cls)
            req.command = "GET"
            req.path = "/api/status?token=private"
            err = io.StringIO()
            with redirect_stderr(err):
                req.log_request(200)
                req.log_request(404)
                self.assertEqual(err.getvalue(), "")
                req.log_request(503)
                configure(override=DEV)
                req.log_request(200)
                self.assertNotIn("status=200", err.getvalue())
                configure(override=DEBUG)
                req.log_request(200)
            self.assertIn("status=503", err.getvalue())
            self.assertIn("status=200", err.getvalue())
            self.assertNotIn("private", err.getvalue())
