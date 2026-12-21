"""Read-only diagnostic for fixed cameras. Never changes inventory."""


def coverage(box, masks):
    """Fraction covered by the union of rectangles clipped to box."""
    l, t, r, b = box
    if l >= r or t >= b:
        return 0
    rects = [
        (max(l, x), max(t, y), min(r, u), min(b, v))
        for x, y, u, v in masks
        if max(l, x) < min(r, u) and max(t, y) < min(b, v)
    ]
    edges = sorted({x for rect in rects for x in rect[::2]})
    area = 0
    for start, end in zip(edges, edges[1:]):
        bottom = t
        for top, base in sorted((y, v) for x, y, u, v in rects if x <= start < u):
            area += (end - start) * max(0, base - max(top, bottom))
            bottom = max(bottom, base)
    return area / ((r - l) * (b - t))


def possibly_occluded(snapshot):
    """Show absent SKUs seen earlier this session behind closing detections."""
    if snapshot.get("status") != "occupied":
        return []
    items = snapshot.get("observations", [])
    closing = snapshot.get("closing_group")
    if closing is None and snapshot.get("views"):
        # Older snapshots only persisted the selected frame times.
        closing = next(
            (x["group"] for x in items for v in x["views"]
             if v["time"] == snapshot["views"][-1]), None
        )
    if closing is None:
        return []
    known = {x.get("sku") for x in snapshot["inventory"] if x["state"] != "removed"}
    present = {x.get("sku") for x in snapshot["inventory"] if x["state"] == "present"}
    masks, earlier = [], {}
    for x in sorted(items, key=lambda x: x["group"]):
        sku = x.get("sku")
        if not sku or x["count"] < 2 or x["confidence"] not in ("high", "medium"):
            continue
        if x["group"] == closing and sku in present:
            masks.append(x["box"])
        elif x["group"] < closing and sku not in known:
            earlier[sku] = x
    return sorted(s for s, x in earlier.items() if coverage(x["box"], masks) >= 0.85)
