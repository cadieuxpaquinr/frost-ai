"""Reuse RapidOCR preprocessing and CTC decoding without local model sessions."""

from functools import lru_cache
import json
from pathlib import Path

from inv.triton import infer


class Session:
    def __init__(self, cfg, role):
        self.cfg = cfg
        self.role = role

    def have_key(self):
        return True

    def get_character_list(self):
        return json.loads(Path(self.cfg["characters"]).read_text())

    def __call__(self, batch):
        return infer(self.cfg, self.role, batch)

    def infer_argmax(self, batch):
        y = self(batch)
        return y.argmax(axis=-1), y.max(axis=-1)


@lru_cache(maxsize=1)
def reader(serialized):
    from rapidocr import RapidOCR, LangRec, ModelType, OCRVersion
    from rapidocr.ch_ppocr_det import main as detector
    from rapidocr.ch_ppocr_rec import main as recognizer

    cfg = json.loads(serialized)
    engine = RapidOCR(
        params={
            "Global.use_cls": False,
            "Det.limit_type": "max",
            "Det.limit_side_len": 640,
            "Rec.lang_type": LangRec.LATIN,
            "Det.model_type": ModelType.MOBILE,
            "Rec.model_type": ModelType.MOBILE,
            "Det.ocr_version": OCRVersion.PPOCRV5,
            "Rec.ocr_version": OCRVersion.PPOCRV5,
        }
    )
    # RapidOCR resolves its session factory at construction. Scope the
    # substitution to the single-threaded OCR worker's two constructors.
    for module, role, load in (
        (detector, "ocr_det", engine._load_det_model),
        (recognizer, "ocr_rec", engine._load_rec_model),
    ):
        original = module.get_engine
        try:
            module.get_engine = lambda _, key=role: lambda params: Session(cfg, key)
            load()
        finally:
            module.get_engine = original

    def read(x):
        return " ".join(engine(x).txts or [])

    return read
