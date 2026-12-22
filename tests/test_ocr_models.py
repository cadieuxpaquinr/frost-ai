import unittest
from inv.ocr_models import weights


class Readers(unittest.TestCase):
    def test_files(self):
        for name, det, rec in [
            ("mobile", "ch_PP-OCRv5_det_mobile", "latin_PP-OCRv5_rec_mobile"),
            ("server", "ch_PP-OCRv5_det_server", "ch_PP-OCRv5_rec_server"),
            ("v6-tiny-latin", "PP-OCRv6_det_tiny", "latin_PP-OCRv5_rec_mobile"),
            *[
                (f"v6-{s}", f"PP-OCRv6_det_{s}", f"PP-OCRv6_rec_{s}")
                for s in ("tiny", "small", "medium")
            ],
        ]:
            self.assertEqual([p.stem for *_, p in weights(name)], [det, rec])
        with self.assertRaises(ValueError):
            list(weights("bogus"))

    def test_hybrid_uses_cpu_only_for_text(self):
        import os
        from unittest.mock import patch
        from inv.backend import execute
        from inv.profiles import load
        from inv.triton import check

        with patch.dict(os.environ, FROST_OCR_READER="v6-tiny", FROST_OCR_WORKERS="3"):
            c = load("triton")["settings"]
            self.assertEqual(c["ocr_workers"], 3)
            self.assertEqual(
                execute("ocr", c, lambda m: m["device"]), ("cpu", "cpu", None)
            )
            self.assertEqual(
                execute("visual", c, lambda m: m["device"]), ("cpu", "triton", None)
            )
            with (
                patch("inv.triton.connect") as conn,
                patch("inv.triton.check_layout"),
                patch("pathlib.Path.is_file", return_value=True),
            ):
                conn.return_value.get_model_config.return_value = dict(
                    backend="test", instance_group=[dict(kind="KIND_GPU", count=1)]
                )
                result = check(c["triton"])
                self.assertEqual(result["models"]["ocr"]["name"], "v6-tiny")
                self.assertEqual(conn.return_value.is_model_ready.call_count, 2)
        for env in [
            dict(FROST_OCR_WORKERS="0"),
            dict(FROST_OCR_THREADS="0"),
            dict(FROST_OCR_READER="fake"),
            dict(FROST_OCR_BACKEND="triton", FROST_OCR_READER="server"),
        ]:
            with patch.dict(os.environ, **env), self.assertRaises(ValueError):
                load("triton")

    def test_compact_ctc(self):
        import numpy as np
        from unittest.mock import patch
        from inv.triton import settings, check_layout
        from inv.triton_ocr import Session

        cfg = settings("v6-tiny")
        self.assertTrue(cfg["compact_ctc"])
        meta = dict(
            inputs=[dict(name="x", datatype="FP32", shape=[-1, 3, 48, -1])],
            outputs=[dict(name="ctc", datatype="FP32", shape=[-1, -1, 2])],
        )
        check_layout("ocr_rec", meta, True)
        with self.assertRaises(ValueError):
            check_layout("ocr_rec", meta)
        with patch(
            "inv.triton_ocr.infer",
            return_value=np.array([[[2, 0.7], [1, 0.9]]], dtype=np.float32),
        ):
            ids, conf = Session(cfg, "ocr_rec").infer_argmax([None])
            np.testing.assert_array_equal(ids, [[2, 1]])
            np.testing.assert_allclose(conf, [[0.7, 0.9]])

    def test_v6_latin_keeps_deployed_recognizer(self):
        from inv.triton import settings

        cfg = settings("v6-tiny-latin")
        self.assertFalse(cfg["compact_ctc"])
        self.assertEqual(cfg["models"]["ocr_det"], "frost_ocr_v6_tiny_det")
        self.assertEqual(cfg["models"]["ocr_rec"], settings()["models"]["ocr_rec"])

    def test_cpu_slots_have_private_engines_and_ordered_results(self):
        import threading
        from unittest.mock import patch
        from inv.nodes.ocr import run, cpu_pool

        self.addCleanup(cpu_pool.cache_clear)
        barrier = threading.Barrier(2)

        def build(name, device, threads):
            self.assertEqual(threads, 3)
            self.assertEqual((name, device), ("v6-tiny", "cpu"))
            owner = threading.get_ident()

            def infer(x):
                self.assertEqual(owner, threading.get_ident())
                barrier.wait(timeout=3)
                return x.upper()

            return infer

        cfg = dict(
            reader="v6-tiny",
            triton={"queue_depth": 1},
            ocr_backend="cpu",
            ocr_workers=2,
            ocr_threads=3,
            always_ocr=True,
        )
        d = dict(
            tracks=[dict(views=[dict(crop=k) for k in "abcd"])],
            matches=[[dict(score=0.5), dict(score=0.4)]],
        )
        with (
            patch("inv.nodes.ocr.build", side_effect=build) as factory,
            patch("inv.nodes.ocr.cv2.imread", side_effect=str),
        ):
            self.assertEqual(run(d, cfg)["texts"], [list("ABCD")])
            self.assertEqual(factory.call_count, 2)

    def test_background_evidence_override(self):
        import os
        from unittest.mock import patch
        from inv.profiles import load
        from inv.nodes.consolidate import background

        obj = dict(
            category="unknown",
            evidence=dict(candidates=[dict(score=0.35)], text=["! 1"]),
            views=[dict(score=0.44)],
        )
        with patch.dict(os.environ, FROST_BACKGROUND_MIN_TEXT="6"):
            c = load("triton")["settings"]
            self.assertTrue(
                background(
                    obj, c["background_similarity_floor"], c["background_min_text"]
                )
            )
            self.assertFalse(background(dict(obj, sku="known"), 0.4, 6))
            self.assertFalse(background(dict(obj, category="apple"), 0.4, 6))
            self.assertFalse(
                background(
                    dict(obj, evidence=dict(obj["evidence"], text=["tomato"])), 0.4, 6
                )
            )
        with (
            patch.dict(os.environ, FROST_BACKGROUND_MIN_TEXT="-1"),
            self.assertRaises(ValueError),
        ):
            load("triton")
