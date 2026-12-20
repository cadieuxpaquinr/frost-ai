import cv2 as cv


def scan(d, c, kind):
    from reach import build

    model = build(kind)
    res = []
    for f in d["frames"]:
        x = cv.imread(f["path"])
        s = min(1, 960 / max(x.shape[:2]))
        for p in model(cv.resize(x, None, fx=s, fy=s)):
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
