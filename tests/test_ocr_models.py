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
            dict(FROST_OCR_READER="fake"),
            dict(FROST_OCR_BACKEND="triton", FROST_OCR_READER="v6-small"),
        ]:
            with patch.dict(os.environ, **env), self.assertRaises(ValueError):
                load("triton")
