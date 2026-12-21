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
