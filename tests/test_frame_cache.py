import tempfile
import unittest
from pathlib import Path
import numpy as np
import cv2

from inv import frame_cache


class LastFrame(unittest.TestCase):
    def test_cache_is_read_only_and_new_image_invalidates_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "last.jpg")
            x = np.full((24, 36, 3), 128, dtype=np.uint8)
            cv2.imwrite(path, x)
            frame_cache.cache(path, cv2.imread(path))
            hit = frame_cache.read(path, 36, 24)
            self.assertIsInstance(hit, np.memmap)
            self.assertFalse(hit.flags.writeable)
            np.testing.assert_array_equal(hit, cv2.imread(path))
            Path(path).unlink()
            cv2.imwrite(path, x // 2)
            np.testing.assert_array_equal(frame_cache.read(path, 36, 24), x // 2)
            Path(frame_cache.sidecar(path)).write_bytes(b"partial")
            np.testing.assert_array_equal(frame_cache.read(path, 36, 24), x // 2)
