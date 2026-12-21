"""Explicit detector and recognizer pairings, independent of directory order."""

from pathlib import Path

READERS = {
    "mobile": ("mobile", "mobile"),
    "server": ("server", "server"),
    "v6-tiny": ("tiny", "tiny"),
    "v6-small": ("small", "small"),
    "v6-medium": ("medium", "medium"),
    "v6-tiny-latin": ("tiny", "mobile"),
}


def weights(name):
    if name not in READERS:
        raise ValueError(f"Unknown OCR reader {name}. Choose from {', '.join(READERS)}")
    for stage, size in zip(("Det", "Rec"), READERS[name]):
        v6 = size not in ("server", "mobile")
        lang = "latin" if stage == "Rec" and size == "mobile" else "ch"
        prefix = "PP-OCRv6" if v6 else f"{lang}_PP-OCRv5"
        yield (
            stage,
            size,
            lang,
            v6,
            Path("weights/ocr") / f"{prefix}_{stage.lower()}_{size}.onnx",
        )
