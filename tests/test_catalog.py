import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import cv2
import numpy as np
from inv.index import index
from inv.nodes.visual import run


class CatalogTest(unittest.TestCase):
    @patch("inv.index.build")
    def test_local_reference_and_cached_barcode(self, build):
        build.return_value.return_value = np.array([1.0, 0.0], dtype=np.float32)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            meta = ["Ferme", "Lait", "1 L"]
            (root / "metadata.json").write_text(json.dumps({"012": meta}))
            cv2.imwrite(str(root / "012-front.jpg"), np.zeros((32, 32, 3), np.uint8))
            for _ in range(2):
                index(root, "fp16", root)
            build.assert_called_once_with("fp16", "cuda")
            result = run({"tracks": [{}], "codes": [["012"]]}, {"gallery": tmp})
            self.assertEqual(result["matches"][0][0]["meta"], meta)
