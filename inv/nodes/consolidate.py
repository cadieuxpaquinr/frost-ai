"""Merge nested views of one product and check partial sightings across stable groups."""

from inv.nodes.track import iou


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
        e.get("gap", 0),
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


def run(d, c):
    out = []
    previous = []
    for group in sorted({x["group"] for x in d["items"]}):
        items = unique([x for x in d["items"] if x["group"] == group])
        confirmed = {x["sku"] for x in items if x["sku"]}
        for idx, x in enumerate(items):
            e = x.get("evidence", {})
            if x["count"] < 2 or x["sku"] or e.get("barcode"):
                continue
            # Only restore a partially covered candidate if a different known
            # product now overlaps it. Never restore an absent detection.
            if not any(
                y["sku"] and y["count"] >= 2 and coverage(x["box"], y["box"]) > 0.15
                for y in items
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
            if len(hits) == 1:
                x = dict(
                    x,
                    sku=hits[0]["sku"],
                    confidence="medium",
                    evidence=dict(e, corroborated_by_group=group - 1),
                )
                confirmed.add(x["sku"])
                items[idx] = x
        out.extend(items)
        previous = items
    return dict(items=out)
