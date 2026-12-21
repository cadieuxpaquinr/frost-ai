import os
import unittest
from unittest.mock import patch
from inv.triton import settings


class Client(unittest.TestCase):
    def test_local_only(self):
        for url in (
            "http://example.org:18000",
            "http://localhost:1/other",
            "http://foo@localhost:1",
            "http://0.0.0.0:8000",
        ):
            with (
                patch.dict(os.environ, FROST_TRITON_URL=url),
                self.assertRaises(ValueError),
            ):
                settings()

    def test_overrides(self):
        with patch.dict(
            os.environ,
            FROST_TRITON_URL="http://localhost:18001",
            FROST_TRITON_DETECT="dino",
            FROST_TRITON_TIMEOUT="8",
        ):
            c = settings()
            self.assertEqual(c["endpoint"], "127.0.0.1:18001")
            self.assertEqual(c["models"]["detect"], "dino")
            self.assertEqual(c["timeout"], 8)
