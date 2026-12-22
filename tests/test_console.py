import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from inv import console, master


class SettingsTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(master, "MASTER", root / "config.yaml"))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        master.select("triton")

    def edit(self, **data):
        return console.edit(dict(revision=console.profiles()["revision"], **data))

    def test_saved_profile_and_reset(self):
        original = master.MASTER.read_bytes()
        self.edit(snapshot="My_fridge", changes={"settings.slots.detect": 4})
        self.assertEqual(master.MASTER.read_bytes(), original)
        self.edit(select="My_fridge")
        self.assertEqual(console.profiles()["profile"], "My_fridge")
        self.assertEqual(console.settings()["values"]["settings.slots.detect"], 4)
        self.assertIsNone(self.edit(changes={"settings.slots.detect": None})["backup"])
        self.assertNotIn("settings.slots.detect", console.settings()["values"])
        self.assertEqual(console.settings()["defaults"]["settings.slots.detect"], 2)
        self.assertTrue(self.edit(select="fast")["backup"])

    def test_bad_settings_leave_master_intact(self):
        original = master.MASTER.read_bytes()
        for data in (
            dict(snapshot="../oops"),
            dict(snapshot="triton"),
            dict(changes={"user.web.port": 22331}),
            dict(changes={"settings.slots.detect": 0}),
            dict(inventory="/missing", target="development"),
        ):
            with self.assertRaises(ValueError):
                self.edit(**data)
            self.assertEqual(master.MASTER.read_bytes(), original)
        with self.assertRaises(ValueError):
            console.edit({"revision": "stale", "select": "fast"})

    def test_inventory_destinations(self):
        from inv.nodes.store import db

        root = master.MASTER.parent / "custom"
        root.mkdir()
        db(root).close()
        self.edit(inventory=str(root), target="development")
        self.assertEqual(master.document()["user"]["storage"], "fridge")
        self.assertEqual(master.document()["development"]["inventory"], str(root))
        console.edit(
            dict(
                inventory=str(root),
                target="user",
                revision=console.profiles()["revision"],
            ),
            standalone=True,
        )
        self.assertEqual(master.web_options()["FROST_WEB_INVENTORY"], str(root))
        self.assertEqual(master.document()["user"]["storage"], "fridge")
        self.edit(inventory=str(root / "inventory.sqlite"), target="user")
        self.assertEqual(master.document()["user"]["storage"], "custom")
        self.assertEqual(master.document()["user"]["state"], str(root.parent))

    def test_admin_origin_and_busy_restart(self):
        from inv.admin import Control, allowed, access_key
        from unittest.mock import Mock

        request = Mock(
            client_address=("10.0.0.1", 80),
            headers={"Host": "test", "Origin": "http://test"},
        )
        self.assertFalse(allowed(request))
        request.headers["X-Frost-Key"] = access_key()
        self.assertTrue(allowed(request))
        request.headers["Origin"] = "http://wrong"
        self.assertFalse(allowed(request))
        dashboard = Mock()
        dashboard.status.return_value = {"running": True}
        control = Control(dashboard, None, Mock())
        with self.assertRaises(ValueError):
            control.handle(dict(action="restart", target="frost"))
        control.restart.assert_not_called()

    def test_triton_control_with_isolated_launchers(self):
        import shutil
        from inv.admin import Control
        from unittest.mock import Mock

        if not shutil.which("tmux"):
            self.skipTest("tmux unavailable")
        home = master.MASTER.parent
        (home / "nvidia").mkdir()
        stop = home / "nvidia" / "stop.sh"
        start = home / "start.sh"
        for file in (stop, start):
            file.write_text('#!/bin/sh\necho "$0" >> "' + str(home / "calls") + '"\n')
            with file.open("a") as script:
                script.write(
                    f'grep "^NoNewPrivs:" /proc/self/status >> "{home}/privs"\n'
                )
            file.chmod(0o700)
        control = Control(Mock(), None, Mock())
        with (
            patch("inv.admin.ready", return_value=True),
            patch("inv.admin.Path.home", return_value=home),
        ):
            control.restart_triton(start)
        self.assertIsNone(control.error)
        self.assertEqual((home / "privs").read_text().split(), ["NoNewPrivs:", "1"] * 2)
        self.assertEqual(
            (home / "calls").read_text().splitlines(), [str(stop), str(start)]
        )

    def test_host_only_configuration(self):
        original = master.MASTER.read_bytes()
        for name, value in [
            ("nodes", {"detect": {"command": ["fixture"]}}),
            ("x64_settings", {}),
            ("user.web.require_login", False),
            ("user.web.host", "127.0.0.1"),
            ("development.triton.url", "fixture"),
            ("user.source", "fixture"),
            ("development.videos", "fixture"),
        ]:
            with self.assertRaises(ValueError):
                self.edit(changes={name: value})
            self.assertNotIn(name, console.settings()["fields"])
        folder = master.MASTER.parent / ".local-profiles"
        folder.mkdir(exist_ok=True)
        saved = folder / "local.yaml"
        saved.write_bytes(original + b"\nnodes: {detect: {command: [fixture]}}\n")
        with self.assertRaisesRegex(ValueError, "host-only"):
            self.edit(select="local")
        self.assertEqual(master.MASTER.read_bytes(), original)
        master.select("local")
        self.assertNotIn("nodes", console.settings()["values"])
        self.assertNotIn("user.source", console.settings()["values"])
        self.edit(changes={"settings.slots.detect": 4})
        self.assertEqual(master.document()["nodes"]["detect"]["command"], ["fixture"])
