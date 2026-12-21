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
