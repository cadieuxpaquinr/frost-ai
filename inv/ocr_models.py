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


def configure(c):
    """Select the OCR path independently of the visual inference backend."""
    import os

    name = os.getenv("FROST_OCR_READER", c.get("reader", "server"))
    if not isinstance(name, str) or name not in READERS:
        raise ValueError(f"Unknown OCR reader {name}. Choose from {', '.join(READERS)}")
    c["reader"] = name
    if c.get("inference") != "triton":
        if "ocr_backend" in c or "FROST_OCR_BACKEND" in os.environ:
            backend = os.getenv("FROST_OCR_BACKEND", c.get("ocr_backend", "auto"))
            if backend not in ("cpu", "auto"):
                raise ValueError(
                    "Local OCR uses cpu or auto. Select the triton profile for remote OCR"
                )
            c["ocr_backend"] = backend
        return
    backend = os.getenv(
        "FROST_OCR_BACKEND",
        c.get("ocr_backend", "triton" if name == "mobile" else "cpu"),
    )
    if backend not in ("cpu", "triton") or (backend == "triton" and name == "server"):
        raise ValueError("Use cpu for local OCR or triton with mobile or v6 readers")
    workers = c.get("ocr_workers", 2)
    if "FROST_OCR_WORKERS" in os.environ:
        workers = int(os.environ["FROST_OCR_WORKERS"])
    if type(workers) is not int or workers < 1:
        raise ValueError("ocr_workers must be a positive integer")
    threads = c.get("ocr_threads", 2)
    if "FROST_OCR_THREADS" in os.environ:
        threads = int(os.environ["FROST_OCR_THREADS"])
    if type(threads) is not int or threads < 1:
        raise ValueError("ocr_threads must be a positive integer")
    c["ocr_threads"] = threads
    c.update(ocr_backend=backend, ocr_workers=workers)
