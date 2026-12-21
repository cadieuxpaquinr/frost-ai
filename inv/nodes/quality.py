import cv2 as cv, numpy as np


def run(d, c):
    prev = None
    if d["frames"] and c.get("magika", True):
        from inv.nodes.blur import build

        prob = build(c["device"])
    for f in d["frames"]:
        x = cv.imread(f["path"])
        a = cv.resize(cv.cvtColor(x, cv.COLOR_BGR2GRAY), (200, 120))
        if c.get("magika", True):
            blur = prob(x)
        else:
            blur = 0.0
        f.update(
            delta=0 if prev is None else float(np.mean(cv.absdiff(a, prev))) / 255,
            sharp=float(cv.Laplacian(a, cv.CV_64F).var()),
            blur=blur,
            light=float(a.mean()),
        )
        prev = a
    return dict(frames=d["frames"])
