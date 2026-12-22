"""Select display evidence independently of recognition and its crop cache."""

from pathlib import Path
import time
from inv.visibility import coverage


def candidate(track, view, peers, overlap=0.35):
    box = view["box"]
    a, b, r, z = box
    area = (r - a) * (z - b)
    # An inferred strip can be sharp despite showing very little packaging.
    partial = (
        min(a, b, view["width"] - r, view["height"] - z) < 2
        or track.get("visibility", "visible") != "visible"
        or "matched_cells" in view
        or track.get("evidence", {}).get("corroboration") == "visible_strip"
        or coverage(box, [p for p in peers if coverage(p, [box]) < 0.98 or p == box])
        > overlap
    )
    quality = area**0.5 * max(1, view.get("detail", 1)) ** 0.5
    return (not partial, quality * (1 - view.get("blur", 0)), view["time"])


def aspect(view):
    a, b, r, z = view["box"]
    return (r - a) / max(1, z - b)


def retain(snapshot, baseline, views, folder, camera, settings, clear):
    import cv2
    from inv import frame_cache

    old = baseline.get("scene")
    if old:
        snapshot["scene"] = old
    if not views or not settings.get("retain_photos", True):
        return
    session = snapshot["session"]
    now = time.time()
    frames = {v["time"]: v["path"] for v in views}
    tracks = snapshot["observations"]
    selected = {}
    for item in snapshot["inventory"]:
        if item["state"] not in ("present", "unknown_present"):
            continue
        options = []
        for tr in tracks:
            if tr.get("object_id") != item["id"] and not (
                not tr.get("object_id") and tr.get("views") == item.get("views")
            ):
                continue
            for v in tr["views"]:
                if v.get("time") not in frames or not all(
                    k in v for k in ("width", "height", "box")
                ):
                    continue
                peers = [
                    w["box"]
                    for other in tracks
                    if other is not tr
                    for w in other["views"]
                    if w["time"] == v["time"]
                ]
                options.append(
                    (candidate(tr, v, peers, settings.get("photo_overlap", 0.35)), v)
                )
        if not options:
            continue
        previous = item.get("photo")

        # A blocker may leave a narrow strip that still receives a full detection.
        widest = max(
            [aspect(view) for _, view in options] + [(previous or {}).get("aspect", 0)]
        )

        def rank(option):
            (whole, score, t), view = option
            return whole and aspect(view) >= widest * 0.65, score, t

        best = max(options, key=rank)
        (_, v) = best
        whole, score, _ = rank(best)
        if (
            previous
            and not whole
            and (not previous["partial"] or previous["score"] >= score)
        ):
            continue
        selected.setdefault(frames[v["time"]], []).append((item, v, whole, score))

    # Decode each selected full-resolution scene once, keeping only one
    # scene in memory even when different products prefer different views.
    for path, products in selected.items():
        first = products[0][1]
        image = frame_cache.read(path, first["width"], first["height"])
        if image is None:
            continue
        for item, v, whole, score in products:
            a, b, r, z = map(int, v["box"])
            pad = int(max(r - a, z - b) * 0.04)
            crop = image[max(0, b - pad) : z + pad, max(0, a - pad) : r + pad]
            dest = folder / ("item-" + Path(v["crop"]).name)
            if crop.size and cv2.imwrite(str(dest), crop):
                item["photo"] = dict(
                    session=session,
                    file=dest.name,
                    partial=not whole,
                    aspect=aspect(v),
                    score=score,
                    stamp=now,
                )
        del crop, image
    if clear:
        import shutil

        frame = views[-1]
        shutil.copyfile(frame["path"], folder / "scene.jpg")
        snapshot["scene"] = dict(
            session=session,
            camera=camera,
            stamp=now,
            width=frame["width"],
            height=frame["height"],
            time=frame["time"],
        )
