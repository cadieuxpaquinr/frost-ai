"""Opt-in, per-run development events shared by independent Linux workers."""

from contextlib import contextmanager
from functools import lru_cache
import json
import os
import threading
import time
import uuid
from pathlib import Path

folder = Path(os.environ["FROST_TRACE_DIR"]) if os.getenv("FROST_TRACE_DIR") else None


def emit(event, *, timestamp=None, **fields):
    if not folder:
        return
    line = (
        json.dumps(
            dict(
                event=event,
                time=timestamp if timestamp is not None else time.monotonic(),
                **fields,
            ),
            separators=(",", ":"),
        )
        + "\n"
    )
    with (folder / "events.jsonl").open("ab", buffering=0) as f:
        f.write(line.encode())


def lookup(kind, count=1, hits=0):
    if folder and count:
        emit("lookup", kind=kind, count=count, hits=hits)


def image(source, size=144):
    import cv2 as cv

    if isinstance(source, str):
        source = cv.imread(
            source, cv.IMREAD_REDUCED_COLOR_4 if size < 200 else cv.IMREAD_COLOR
        )
    if source is None:
        return None
    if source.ndim == 4:
        import numpy as np

        # Triton OCR requests use BCHW image tensors, sometimes a batch of lines.
        parts = []
        for a in source:
            a = a.transpose(1, 2, 0).astype("float32")
            parts.append(
                np.clip(
                    (a - a.min()) * 255 / max(float(np.ptp(a)), 1e-5), 0, 255
                ).astype("uint8")
            )
        source = np.vstack(parts)
    scale = min(1, size / max(source.shape[:2]))
    output = cv.resize(
        source,
        (
            max(1, round(source.shape[1] * scale)),
            max(1, round(source.shape[0] * scale)),
        ),
    )
    key = uuid.uuid4().hex
    if not cv.imwrite(
        str(folder / (key + ".jpg")), output, [cv.IMWRITE_JPEG_QUALITY, 84]
    ):
        raise IOError("Could not create development image")
    return key


class Request:
    def __init__(self, stage, source, slot=0, *, started=None):
        self.started = started
        self.slot = slot
        self.fields = dict(stage=stage, id=uuid.uuid4().hex)
        emit("queue", timestamp=started, image=image(source), **self.fields)

    def __enter__(self):
        slot = self.slot
        if slot is None:
            slot = int(threading.current_thread().name.rsplit("_", 1)[1])
        emit("start", timestamp=self.started, slot=slot, **self.fields)

    def __exit__(self, exc, *_):
        emit("failed" if exc else "finish", **self.fields)

    def cancel(self):
        emit("cancel", **self.fields)


def thumbnail(frame):
    """Avoid converting a full decoded frame just to monitor the sampler."""
    if hasattr(frame, "planes"):
        import numpy as np

        if frame.format.name not in ("gray", "yuv420p", "yuvj420p", "nv12"):
            return frame.reformat(width=144, height=144, format="gray").to_ndarray()
        plane = frame.planes[0]
        return np.frombuffer(
            plane, np.uint8, count=frame.height * plane.line_size
        ).reshape(frame.height, plane.line_size)[:, : frame.width]
    return frame


@contextmanager
def decode_batch():
    """Time consecutive decoder reads, excluding consumer work and thumbnail I/O."""
    if not folder:
        yield None
        return
    fields = dict(stage="decode", id=uuid.uuid4().hex)
    emit("queue", image=None, **fields)
    emit("start", slot=0, **fields)
    batch = {"frames": 0, "last": None}
    try:
        yield batch
        finished = batch.get("finished") or time.monotonic()
        key = image(thumbnail(batch["last"])) if batch["last"] is not None else None
    except BaseException:
        emit("failed", **fields)
        raise
    if batch["frames"]:
        emit(
            "finish",
            timestamp=finished,
            frames=batch["frames"],
            image=key,
            backend=batch.get("backend", "cpu"),
            **fields,
        )
    else:
        emit("cancel", **fields)  # EOF with no new frames


def serial(stage, source, fn, *args):
    if not folder:
        return fn(*args)
    with Request(stage, source):
        return fn(*args)


@lru_cache(maxsize=4)
def _preview_image(directory, path, inode, size, modified):
    # Keep only the thumbnail key. The provisional and final overlays refer
    # to the same immutable scene but contain different inventory details.
    return image(path, 1440)


def preview_image(view):
    if folder:
        path = view["path"]
        stat = Path(path).stat()
        return _preview_image(folder, path, stat.st_ino, stat.st_size, stat.st_mtime_ns)


def preview(view, items, final=False):
    if not folder:
        return
    from inv.inspection import describe

    boxes = []
    details = []

    def thumbnail(path):
        if path and Path(path).is_file():
            return image(path, 256)

    for x in items:
        if final and x["state"] not in ("present", "unknown_present"):
            continue
        rect = x.get("bbox") or [
            p / s for p, s in zip(x["box"], [view["width"], view["height"]] * 2)
        ]
        details.append(describe(x, thumbnail))
        boxes.append(
            dict(
                box=rect,
                sku=x.get("sku"),
                name=" ".join(str(s) for s in (x.get("sku_meta") or [])[:2] if s)
                or x["label"],
                hidden=x.get("visibility") == "occluded",
                z=x.get("z", 0),
            )
        )
    emit(
        "preview",
        image=preview_image(view),
        boxes=boxes,
        details=details,
        final=final,
        at=view["time"],
    )
