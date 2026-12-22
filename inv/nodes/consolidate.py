"""Merge nested views of one product and check partial sightings across stable groups."""

from functools import lru_cache
from pathlib import Path
from inv.nodes.track import iou
import cv2
import numpy as np
from inv import frame_cache


def coverage(inner, outer):
    a, b, c, d = inner
    l, t, r, z = outer
    return (
        max(0, min(c, r) - max(a, l))
        * max(0, min(d, z) - max(b, t))
        / max(1, (c - a) * (d - b))
    )


def quality(item):
    e = item.get("evidence", {})
    l, t, r, b = item["box"]
    return (
        item["count"] >= 2,
        bool(e.get("barcode")),
        round(e.get("gap", 0), 1),
        item["count"],
        -(r - l) * (b - t),
    )


def unique(items):
    # A composite proposal can include several smaller packages. Prefer the
    # crop with direct evidence and do not suppress separate units of a SKU.
    kept = []
    for x in sorted(items, key=quality, reverse=True):
        if x["sku"] and any(
            x["sku"] == y["sku"]
            and max(coverage(x["box"], y["box"]), coverage(y["box"], x["box"])) >= 0.8
            for y in kept
        ):
            continue
        kept.append(x)
    return kept


def aligned_features(prior, current, hidden=()):
    """Check for unchanged packaging texture in the same image coordinates."""
    if not prior.get("views") or not current.get("views"):
        return 0
    v, w = prior["views"][0], current["views"][0]
    if coverage(w["box"], v["box"]) < 0.72 or coverage(v["box"], w["box"]) < 0.15:
        return 0

    def identity(view):
        path = view["crop"]
        stat = Path(path).stat()
        return (
            path,
            stat.st_dev,
            stat.st_ino,
            stat.st_size,
            stat.st_mtime_ns,
            stat.st_ctime_ns,
            tuple(view["box"]),
        )

    try:
        return _aligned(identity(v), identity(w), tuple(map(tuple, hidden)))
    except FileNotFoundError:
        return 0


@lru_cache(maxsize=256)
def _aligned(v, w, hidden):
    # Store scalar results only. A door's worker sees the same crop pairs
    # across provisional and final updates, but blockers may have changed.
    sift = cv2.SIFT_create()

    def extract(view):
        img = cv2.imread(view[0], 0)
        if img is None:
            return None, None
        k, d = sift.detectAndCompute(img, None)
        if d is None or len(k) < 2:
            return None, None
        return np.array([p.pt for p in k]) + view[-1][:2], d

    a, da = extract(v)
    b, db = extract(w)
    if da is None or db is None:
        return 0
    l, t, r, z = v[-1]
    scale = max(r - l, z - t)
    cells = set()
    for m, n in cv2.BFMatcher().knnMatch(da, db, k=2):
        x = a[m.queryIdx]
        if any(l <= x[0] <= r and t <= x[1] <= b for (l, t, r, b) in hidden):
            continue
        if (
            m.distance < 0.72 * n.distance
            and np.linalg.norm(x - b[m.trainIdx]) < 0.025 * scale
        ):
            cells.add(tuple((x // max(6, 0.01 * scale)).astype(int)))
    return len(cells)


def run(d, c):
    out = []
    previous = []
    for group in sorted({x["group"] for x in d["items"]}):
        items = unique([x for x in d["items"] if x["group"] == group])
        direct = [x for x in items if x["sku"] and x["count"] >= 2]
        confirmed = {x["sku"] for x in items if x["sku"]}
        for idx, x in enumerate(items):
            e = x.get("evidence", {})
            if x["count"] < 2 or x["sku"] or e.get("barcode"):
                continue
            # Only restore a partially covered candidate if a different known
            # product now overlaps it. Never restore an absent detection.
            if not any(
                y["sku"] and y["count"] >= 2 and coverage(x["box"], y["box"]) > 0.15
                for y in direct
            ):
                continue
            codes = {
                m["code"]
                for m in e.get("candidates", [])
                if (m["score"] or 0) >= 0.30 and not m.get("conflict")
            }
            hits = [
                y
                for y in previous
                if y["group"] == group - 1
                and y["count"] >= 2
                and y["sku"] in codes - confirmed
                and y["confidence"] == "high"
                and iou(x["box"], y["box"]) > 0.65
            ]
            method = "candidate"
            if not hits and c.get("stationary_features", True):
                hits = [
                    y
                    for y in previous
                    if y["group"] == group - 1
                    and y.get("sku")
                    and y["sku"] not in confirmed
                    and y["count"] >= 2
                    and (
                        y["confidence"] == "high"
                        or y.get("evidence", {}).get("corroboration") == "geometry"
                        or any(
                            m.get("size_match") and m["code"] == y["sku"]
                            for m in y.get("evidence", {}).get("candidates", [])
                        )
                    )
                    and aligned_features(y, x) >= 10
                ]
                method = "geometry"
            if len(hits) == 1:
                x = dict(
                    x,
                    sku=hits[0]["sku"],
                    sku_meta=hits[0].get("sku_meta"),
                    confidence="medium",
                    evidence=dict(
                        e, corroborated_by_group=group - 1, corroboration=method
                    ),
                )
                confirmed.add(x["sku"])
                items[idx] = x
        if c.get("stationary_features", True):
            for old in d.get("inventory", []):
                if (
                    old.get("state") != "present"
                    or not old.get("sku")
                    or old["sku"] in confirmed
                    or not old.get("views")
                ):
                    continue
                # Test only blocked locations. Two current frames must provide
                # independent spatial evidence outside the foreground boxes.
                blockers = [
                    y["box"] for y in direct if coverage(old["box"], y["box"]) > 0.25
                ]
                if not blockers or any(iou(old["box"], y["box"]) > 0.65 for y in items):
                    continue
                group_views = [v for v in d.get("views", []) if v["group"] == group]
                if len(group_views) < 2:
                    continue
                retained = verify_visible_strip(
                    old, blockers, [group_views[0], group_views[-1]]
                )
                if retained:
                    items.append(retained)
                    confirmed.add(old["sku"])
        # Optional for packaged-only installations. Preserve unknown units,
        # legible text, and barcode observations even outside the catalog.
        floor = c.get("background_similarity_floor", 0)
        out.extend(
            x
            for x in items
            if not background(x, floor, c.get("background_min_text", 1))
        )
        previous = items
    return dict(items=out)


def verify_visible_strip(old, blockers, frames):
    from uuid import uuid4

    views = []
    l, t, r, b = old["box"]
    for frame in frames:
        if not 0 <= l < r <= frame["width"] or not 0 <= t < b <= frame["height"]:
            return
        img = frame_cache.read(frame["path"], frame["width"], frame["height"])
        if img is None:
            return
        crop = img[t:b, l:r]
        dest = Path(frame["path"]).with_name(uuid4().hex + ".jpg")
        if not cv2.imwrite(str(dest), crop):
            raise IOError(dest)
        view = dict(
            frame,
            crop=str(dest),
            box=old["box"],
            label=old["label"],
            detail=float(cv2.Laplacian(crop, cv2.CV_32F).var()),
            score=0.0,
            fill=1.0,
        )
        support = aligned_features(old, dict(views=[view]), blockers)
        if support < 10:
            return
        view["matched_cells"] = support
        views.append(view)
    return dict(
        group=frames[-1]["group"],
        label=old["label"],
        box=old["box"],
        count=len(views),
        views=views,
        sku=old["sku"],
        sku_meta=old.get("sku_meta"),
        category=old["category"],
        confidence="medium",
        sig=old["sig"],
        evidence=dict(corroboration="visible_strip", previous_id=old["id"]),
    )


def background(item, floor, min_text=1):
    e = item.get("evidence", {})
    candidates = e.get("candidates", [])
    return bool(
        floor
        and candidates
        and not item.get("sku")
        and item.get("category") == "unknown"
        and not e.get("barcode")
        and not any(len(t.strip()) >= min_text for t in e.get("text", []))
        and max(m.get("score") or 0 for m in candidates) < floor
        and max((v.get("score", 1) for v in item["views"]), default=1) < 0.6
    )
