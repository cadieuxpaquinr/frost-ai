import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from inv import master
from inv.profiles import load, PROFILES


class MasterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "config.yaml"
        for scope in (
            patch.object(master, "MASTER", self.path),
            patch.dict(os.environ, {}, clear=True),
        ):
            scope.start()
            self.addCleanup(scope.stop)

    def test_triton_detector(self):
        from inv.triton import settings

        def check(expected):
            self.assertEqual(settings()["models"]["detect"], expected)
            cfg = load("triton")["settings"]["triton"]
            self.assertEqual(cfg["models"]["detect"], expected)

        check("frost_ground_fp16")
        self.path.write_text("development:\n  triton:\n    detect: frost_ground\n")
        check("frost_ground")
        with patch.dict(os.environ, FROST_TRITON_DETECT="custom_dino"):
            check("custom_dino")

    def test_stock(self):
        for name in PROFILES:
            self.assertIsNone(master.select(name)["backup"])
            self.assertEqual(master.document()["profile"], name)
            self.assertFalse(master.select(name)["changed"])
            self.path.write_bytes(Path(PROFILES[name]).read_bytes())
        master.select("general")
        self.assertFalse(list(self.path.parent.glob("*.bkp")))

    def test_custom(self):
        edited = master.render("general") + b"# keep this\n"
        self.path.write_bytes(edited)
        with self.assertRaises(ValueError):
            master.select("unknown")
        self.assertEqual(self.path.read_bytes(), edited)
        saved = Path(master.select("fast")["backup"])
        self.assertRegex(saved.name, r"^\d{8}T\d{6}\.\d{6}Z_config.yaml.bkp$")
        self.assertEqual(saved.read_bytes(), edited)
        self.path.write_bytes(edited)
        self.assertIsNone(master.select("fast", backup=False)["backup"])
        self.assertEqual(self.path.read_bytes(), master.render("fast"))
        self.assertEqual(list(self.path.parent.glob("*.bkp")), [saved])

    def test_temporary(self):
        data = """profile: fast
user: {storage: kitchen, gallery: my-index}
development:
  triton: {url: 'http://127.0.0.1:18009'}
settings: {catalog_top_k: 7}
"""
        self.path.write_text(data)
        self.assertEqual(load()["storage"], "kitchen")
        self.assertEqual(load()["settings"]["gallery"], "my-index")
        self.assertEqual(
            load("triton")["settings"]["triton"]["endpoint"], "127.0.0.1:18009"
        )
        with patch.dict(os.environ, FROST_STORAGE="example", FROST_CATALOG_TOP_K="8"):
            self.assertEqual(load()["storage"], "example")
            self.assertEqual(load()["settings"]["catalog_top_k"], 8)
        self.assertEqual(load()["settings"]["catalog_top_k"], 7)
        self.assertEqual(self.path.read_text(), data)

    def test_web(self):
        from inv.web import listeners
        from inv.dashboard import Dashboard

        self.path.write_text("""user:
  web: {enabled: false}
development:
  web: {port: 4321}
  videos: local-clips
  queue_preview: 0
  upload_mb: 5
""")
        self.assertEqual(listeners(), {4321: True})
        with patch.dict(os.environ, FROST_WEB_ENABLED="1", FROST_WEB_PORT="4322"):
            self.assertEqual(listeners(), {4321: True, 4322: False})
        dashboard = Dashboard(self.path.parent)
        self.assertEqual(dashboard.limit, 0)
        self.assertEqual(dashboard.cap, 5 * 1024**2)
        self.assertEqual(dashboard.library, Path("local-clips").resolve())

    def test_cli_skip(self):
        from inv.cli import main

        self.path.write_bytes(b"# local edits\n")
        args = ["inventory", "profile", "fast", "--no-backup-profile"]
        with patch("sys.argv", args), patch("inv.cli.show") as show:
            main()
            show.assert_called_once_with(
                dict(profile="fast", changed=True, backup=None)
            )
        self.assertEqual(self.path.read_bytes(), master.render("fast"))
        self.assertFalse(list(self.path.parent.glob("*.bkp")))
