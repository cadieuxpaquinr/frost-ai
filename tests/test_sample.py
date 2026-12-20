import tempfile, unittest, cv2, numpy as np
from inv.nodes.sample import run


class Sampling(unittest.TestCase):
    def test_sampling(self):
        with tempfile.TemporaryDirectory() as d:
            v = d + "/s.avi"
            writer = cv2.VideoWriter(v, cv2.VideoWriter_fourcc(*"MJPG"), 60, (96, 64))
            for i in range(60):
                writer.write(np.full((64, 96, 3), i, np.uint8))
            writer.release()
            frames = run(dict(files=[v], folder=d), dict(sample_hz=4))["frames"]
            self.assertEqual([x["time"] for x in frames], [0, 0.25, 0.5, 0.75])
