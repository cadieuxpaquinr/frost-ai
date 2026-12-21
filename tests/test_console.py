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
        for data in (dict(snapshot="../oops"), dict(snapshot="triton"),
                     dict(changes={"user.web.port": 22331}),
                     dict(changes={"settings.slots.detect": 0}),
                     dict(inventory="/missing", target="development")):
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
        self.edit(inventory=str(root / "inventory.sqlite"), target="user")
        self.assertEqual(master.document()["user"]["storage"], "custom")
        self.assertEqual(master.document()["user"]["state"], str(root.parent))
