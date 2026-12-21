import unittest
from unittest.mock import patch

import numpy as np
from inv.nodes import visual, ocr


class CropDispatch(unittest.TestCase):
    def test_early_embeddings_join_by_path_and_keep_barcode_priority(self):
        images = {"first": 0, "second": 1}
        cfg = dict(
            triton={"slots": {"visual": 2}}, sku_history={"known": ["A", "", ""]}
        )
        with (
            patch.object(
                visual, "remote_encoder", return_value=lambda x: np.eye(2)[x[0, 0, 0]]
            ),
            patch.object(
                visual.cv,
                "imread",
                side_effect=lambda p: np.full((10, 10, 3), images[p]),
            ),
        ):
            result = visual.run(dict(crops=list(images), tracks=[], codes=[]), cfg)
        tracks = [dict(views=[dict(crop=p)]) for p in reversed(images)]
        bank = (["a", "b"], np.eye(2), {"a": ["A"], "b": ["B"]})
        with (
            patch.object(visual, "catalog", return_value=bank),
            patch.object(visual, "remote_encoder", side_effect=AssertionError),
        ):
            matches = visual.run(
                dict(
                    tracks=tracks,
                    codes=[[], ["known"]],
                    vectors=dict(zip(images, result["vectors"])),
                ),
                cfg,
            )["matches"]
        self.assertEqual([m[0]["code"] for m in matches], ["b", "known"])

    def test_unconditional_ocr_by_crop(self):
        with (
            patch.object(ocr, "reader", return_value=str.upper),
            patch.object(ocr.cv2, "imread", side_effect=lambda p: p),
        ):
            texts = ocr.run(
                dict(crops=["a", "b"], tracks=[], matches=[]), dict(device="cpu")
            )
        self.assertEqual(texts["texts"], [["A"], ["B"]])
