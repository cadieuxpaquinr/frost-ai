import cv2 as cv
from inv.telemetry import serial


def scan(d, c, kind, model):
    res = []
    for f in d["frames"]:
        x = cv.imread(f["path"])
        if d.get("cache_last") and f is d["frames"][-1]:
            from inv.frame_cache import cache

            cache(f["path"], x)
        s = min(1, 960 / max(x.shape[:2]))
        scaled = cv.resize(x, None, fx=s, fy=s)
        for p in serial("arms" if kind == "partial" else kind, scaled, model, scaled):
            if kind == "hands":
                points = p
            elif kind == "pose":
                points = [(x, y) for x, y, v in p[2:] if v > 0.72]
                if len(points) < 2:
                    continue
            else:
                a, b, u, v = p[2]
                points = [[a, b], [u, v]]
            xs, ys = zip(*points)
            res.append(
                dict(
                    time=f["time"],
                    kind=kind,
                    box=[min(xs) / s, min(ys) / s, max(xs) / s, max(ys) / s],
                )
            )
    return dict(activity=res)
