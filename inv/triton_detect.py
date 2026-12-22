"""CPU preprocessing and decoding for the fixed packaged Grounding DINO graph."""

import cv2 as cv
import numpy as np
from inv import frame_cache
from PIL import Image

from inv.triton import infer

TOKENS = (
    "",
    "bottle",
    ".",
    "jar",
    ".",
    "can",
    ".",
    "cart",
    "##on",
    ".",
    "packaged",
    "food",
    ".",
    "",
)
PROMPT = "bottle. jar. can. carton. packaged food."


def preprocess(x):
    image = Image.fromarray(cv.cvtColor(x, cv.COLOR_BGR2RGB))
    scale = min(750 / image.width, 1333 / image.height)
    size = tuple(max(1, round(n * scale)) for n in image.size)
    size = tuple(
        target if target - n <= 1 else n for n, target in zip(size, (750, 1333))
    )
    a = (
        np.asarray(image.resize(size, Image.Resampling.BILINEAR), dtype=np.float32)
        / 255
    )
    a = (a - np.array([0.485, 0.456, 0.406], np.float32)) / np.array(
        [0.229, 0.224, 0.225], np.float32
    )
    canvas = np.zeros((1, 3, 1333, 750), dtype=np.float32)
    canvas[0, :, : size[1], : size[0]] = a.transpose(2, 0, 1)
    return canvas, size


def group_box(candidate, detections):
    """Reject a generic envelope over two separately detected products before NMS."""
    specific = {"bottle", "jar", "carton", "can"}
    if specific.intersection(candidate["label"].split()):
        return False

    def area(box):
        return (box[2] - box[0]) * (box[3] - box[1])

    def overlap(a, b):
        return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
            0, min(a[3], b[3]) - max(a[1], b[1])
        )

    outer = candidate["box"]
    total = area(outer)
    parts = []
    for obj in detections:
        if not specific.intersection(obj["label"].split()):
            continue
        box = obj["box"]
        size = area(box)
        if not 0.2 * total <= size <= 0.8 * total or overlap(outer, box) < 0.9 * size:
            continue
        for other in parts:
            shared = overlap(box, other)
            if (
                shared <= 0.1 * min(size, area(other))
                and size + area(other) - shared >= 0.75 * total
            ):
                return True
        parts.append(box)
    return False


def run(d, c):
    if c["prompt"] != PROMPT or c["tiles"]:
        raise ValueError("Triton detector expects the packaged prompt and full frames")
    objects = []
    threshold = c["threshold"]
    for frame in d["views"]:
        x = frame_cache.read(frame["path"], frame["width"], frame["height"])
        h, w = x.shape[:2]
        data, (rw, rh) = preprocess(x)
        pred = infer(c["triton"], "detect", data)
        if pred.shape != (1, 900, 18):
            raise ValueError("Unexpected detector output")
        found = []
        boxes = []
        for row in pred[0]:
            score = float(row[4:].max())
            if score <= threshold:
                continue
            cx, cy, bw, bh = row[:4]
            sx, sy = 750 * w / rw, 1333 * h / rh
            l, t = max(0, int((cx - bw / 2) * sx)), max(0, int((cy - bh / 2) * sy))
            r, b = min(w, int((cx + bw / 2) * sx)), min(h, int((cy + bh / 2) * sy))
            if r - l < 14 or b - t < 14:
                continue
            label = " ".join(
                token for token, p in zip(TOKENS, row[4:]) if token and p > 0.25
            ).replace(" ##", "")
            boxes.append([l, t, r - l, b - t])
            found.append(dict(frame, box=[l, t, r, b], score=score, label=label))
        if boxes:
            scores = [0.0 if group_box(o, found) else o["score"] for o in found]
            keep = cv.dnn.NMSBoxes(boxes, scores, threshold, 0.52)
            objects.extend(found[int(i)] for i in keep)
    return dict(objects=objects)
