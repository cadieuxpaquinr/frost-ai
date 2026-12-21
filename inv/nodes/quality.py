import cv2 as cv, numpy as np


def run(d, c):
    prev = None
    if d.get("previous"):
        x = cv.imread(d["previous"])
        prev = cv.resize(cv.cvtColor(x, cv.COLOR_BGR2GRAY), (200, 120))
    if d["frames"] and c.get("magika", True):
        from inv.nodes.blur import build

        prob = build(c["device"])
    for f in d["frames"]:
        if "probe_light" in f and not c.get("magika", True):
            f.update(
                delta=f["probe_delta"],
                sharp=f["probe_edge"],
                blur=0.0,
                edge=f["probe_edge"],
                acutance=f["probe_detail"],
                light=f["probe_light"],
            )
            continue
        x = cv.imread(f["path"])
        a = cv.resize(cv.cvtColor(x, cv.COLOR_BGR2GRAY), (200, 120))
        if c.get("magika", True):
            blur = prob(x)
        else:
            blur = 0.0
        edge, acutance = edge_detail(x)
        f.update(
            delta=f.get(
                "probe_delta",
                0 if prev is None else float(np.mean(cv.absdiff(a, prev))) / 255,
            ),
            sharp=float(cv.Laplacian(a, cv.CV_64F).var()),
            blur=blur,
            edge=edge,
            acutance=acutance,
            light=float(a.mean()),
        )
        prev = a
    return dict(frames=d["frames"])


def edge_detail(x):
    """Measure edge sharpness at a consistent scale without distorting portrait video."""
    h, w = x.shape[:2]
    ratio = min(1, 1280 / max(h, w))
    a = cv.resize(
        x, (max(1, int(w * ratio)), max(1, int(h * ratio))), interpolation=cv.INTER_AREA
    )
    a = cv.cvtColor(a, cv.COLOR_BGR2GRAY)
    lap = float(cv.Laplacian(a, cv.CV_32F).var())
    gradient = sum(float(cv.Sobel(a, cv.CV_32F, i, 1 - i).var()) for i in (0, 1))
    return lap, lap / (gradient + 1)
