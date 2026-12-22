import unittest
import numpy as np
from inv.nodes.motion import follow


class Motion(unittest.TestCase):
    def test_track_translation_without_static_drift(self):
        image = np.random.default_rng(4).integers(0, 255, (128, 128), dtype=np.uint8)
        self.assertFalse(follow([(0, image), (1, image)], [0.1, 0.1, 0.8, 0.8], 0.05))
        path = follow(
            [(i, np.roll(image, 2 * i, axis=1)) for i in range(8)],
            [0.1, 0.1, 0.8, 0.8],
            0.05,
        )
        self.assertAlmostEqual(path[-1]["dx"], 14 / 128, places=2)

    def test_cache_reuses_only_identical_transitions(self):
        import cv2 as cv
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from inv.nodes.motion import paths, run

        with TemporaryDirectory() as folder:
            inputs = [
                dict(time=i, path=str(Path(folder) / f"{i}.jpg")) for i in range(2)
            ]
            for f in inputs:
                cv.imwrite(f["path"], np.zeros((128, 128), np.uint8))
            data = dict(
                frames=inputs,
                events=[],
                views=[dict(group=i, time=i, width=128, height=128) for i in range(2)],
                items=[dict(group=0, box=[10, 10, 60, 60], count=2)],
            )
            paths.cache_clear()
            run(data, {})
            run(data, {})
            self.assertEqual(paths.cache_info().hits, 1)
            data["items"][0]["box"][2] = 70
            run(data, {})
            cv.imwrite(inputs[0]["path"], np.ones((128, 128), np.uint8))
            run(data, {})
            self.assertEqual(paths.cache_info().misses, 3)
