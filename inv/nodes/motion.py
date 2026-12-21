"""Track corners through transitions between stable observation groups."""

from itertools import groupby, pairwise
import cv2 as cv
import numpy as np
from inv.nodes.track import iou


def follow(images, box, threshold):
    start = images[0][1]
    h, w = start.shape
    scale = np.array([w, h, w, h])
    a, b, r, z = (np.clip(box, 0, 1) * scale).astype(int)
    mask = np.zeros_like(start)
    mask[b:z, a:r] = 255
    pts = cv.goodFeaturesToTrack(start, 80, 0.01, 4, mask=mask)
    if pts is None or len(pts) < 6:
        return []
    origin = pts.copy()
    path = []
    prev = start
    for t, img in images[1:]:
        nxt, status, err = cv.calcOpticalFlowPyrLK(prev, img, pts, None)
        back, valid, _ = cv.calcOpticalFlowPyrLK(img, prev, nxt, None)
        ok = (
            ((status & valid).ravel() > 0)
            & (err.ravel() < 28)
            & (np.linalg.norm(back - pts, axis=2).ravel() < 1.5)
        )
        if ok.sum() < 6:
            break
        origin, pts = origin[ok], nxt[ok]
        delta = (pts - origin).reshape(-1, 2)
        dx, dy = np.median(delta, axis=0) / [w, h]
        if max(abs(dx), abs(dy)) >= threshold:
            path.append(dict(time=t, dx=float(dx), dy=float(dy), points=len(pts)))
        prev = img
    return path


def run(d, c):
    cv.setNumThreads(1)
    groups = [(g, list(v)) for g, v in groupby(d["views"], lambda x: x["group"])]
    for (g, left), (_, right) in pairwise(groups):
        t0, t1 = left[-1]["time"], right[0]["time"]
        items = [x for x in d["items"] if x["group"] == g and x["count"] >= 2]
        if not items:
            continue
        inputs = [v for v in d["frames"] if t0 <= v["time"] <= t1]
        images = []
        for f in inputs:
            img = cv.imread(f["path"], 0)
            if img is None:
                raise IOError(f["path"])
            images.append((f["time"], cv.resize(img, (216, 384))))
        for x in items:
            x["interaction"] = any(
                t0 <= e["time"] <= t1 and "box" in e and iou(e["box"], x["box"]) > 0
                for e in d["events"]
            )
            if len(images) >= 2:
                box = np.array(x["box"]) / ([left[-1]["width"], left[-1]["height"]] * 2)
                x["motion"] = follow(images, box, c.get("flow_min_motion", 0.08))
    return dict(items=d["items"])
