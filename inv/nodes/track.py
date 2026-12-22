import cv2 as cv, numpy as np, itertools


def iou(a, b):
    x, y, w, h = a
    l, t, r, z = b
    m = max(0, min(w, r) - max(x, l)) * max(0, min(h, z) - max(y, t))
    return m / max(1e-12, (w - x) * (h - y) + (r - l) * (z - t) - m)


def fingerprint(o):
    x = cv.imread(o["crop"])
    return cv.resize(x, (6, 6), interpolation=cv.INTER_AREA).flatten().astype(float)


def run(d, c):
    if c.get("parallel_crops") and len(d["segments"]) > 1:
        from concurrent.futures import ThreadPoolExecutor

        # Keep association in time order. Only image reads are independent.
        with ThreadPoolExecutor(max_workers=4) as pool:
            signatures = pool.map(fingerprint, d["segments"])
    else:
        signatures = map(fingerprint, d["segments"])
    tracks = []
    for t, frame in itertools.groupby(d["segments"], lambda o: o["time"]):
        used = set()
        for o in frame:
            sig = next(signatures)
            best = 0.36
            hit = None
            for i, tr in enumerate(tracks):
                if i in used or tr["group"] != o["group"]:
                    continue
                diff = np.abs(sig - tr["sig"]).mean()
                overlap = iou(tr["box"], o["box"])
                score = overlap - diff / 400
                if score > best:
                    best = score
                    hit = i
            if hit is None:
                hit = len(tracks)
                tracks.append(dict(group=o["group"], id=hit, views=[]))
            used.add(hit)
            tr = tracks[hit]
            tr.update(box=o["box"], sig=sig.tolist(), label=o["label"])
            tr["views"].append(dict(o, fingerprint=sig.tolist()))
    for tr in tracks:
        tr["count"] = len(tr["views"])
        ranked = sorted(
            tr["views"], key=lambda x: x["detail"] * x["score"], reverse=True
        )
        selected = []
        for v in ranked:
            if all(
                np.abs(np.array(v["fingerprint"]) - u["fingerprint"]).mean()
                >= c.get("view_delta", 4)
                for u in selected
            ):
                selected.append(v)
            if len(selected) >= c.get("max_views", 5):
                break
        for v in selected:
            v.pop("fingerprint")
        tr["views"] = selected
    return dict(tracks=tracks)
