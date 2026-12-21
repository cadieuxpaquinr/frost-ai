import unittest, threading
from unittest.mock import patch
from inv.nodes.ocr import run
from inv.triton_ocr import Session


class OCR(unittest.TestCase):
    def test_parallel_stages_keep_crop_order(self):
        cfg = {"slots": {"ocr_det": 2, "ocr_rec": 2}, "queue_depth": 1}
        det = Session(cfg, "ocr_det")
        rec = Session(cfg, "ocr_rec")
        barriers = {k: threading.Barrier(2) for k in ("ocr_det", "ocr_rec")}

        def infer(c, k, x):
            barriers[k].wait(timeout=3)
            return x + k

        data = dict(
            tracks=[
                dict(views=[dict(crop=x) for x in group]) for group in ("ab", "z", "cd")
            ],
            matches=[[dict(score=0.2)] * 2, [{}], [dict(score=0.2)] * 2],
        )
        with (
            patch("inv.triton_ocr.infer", infer),
            patch("inv.triton_ocr.reader", return_value=lambda x: rec(det(x))),
            patch("inv.nodes.ocr.cv2.imread", side_effect=lambda x: x),
        ):
            result = run(data, dict(triton=cfg))
        self.assertEqual(
            result["texts"],
            [[x + "ocr_detocr_rec" for x in g] for g in ("ab", "", "cd")],
        )
