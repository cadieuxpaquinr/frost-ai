"""Persistent fixed-camera tracks. Inferred objects never become observations."""

from uuid import uuid5, NAMESPACE_URL
import numpy as np
from inv.association import assign
from inv.nodes.track import iou
from inv.visibility import coverage


def normalized(item, view):
    return [v / s for v, s in zip(item["box"], [view["width"], view["height"]] * 2)]


def similarity(a, b):
    if not a or not b or len(a) != len(b):
        return 0
    x, y = np.asarray(a, float), np.asarray(b, float)
    return float(x @ y / max(1e-8, np.linalg.norm(x) * np.linalg.norm(y)))


def affinity(x, y, c):
    if x.get("identity"):
        if x.get("state") == "recently_removed":
            return -1
        similarity_score = similarity(x.get("appearance"), y.get("appearance"))
        overlap = iou(x["bbox"], y["bbox"])
        if similarity_score >= c.get("reid_similarity", 0.94):
            return 3 + overlap + similarity_score
        if similarity_score or overlap < 0.6:
            return -1
        from inv.nodes.reconcile import manual_match

        return overlap if manual_match(x, y) else -1
    if x.get("sku") and y.get("sku") and x["sku"] != y["sku"]:
        return -1
    if (
        x.get("sku")
        and y.get("evidence", {}).get("barcode")
        and y["evidence"]["barcode"] != [x["sku"]]
    ):
        return -1
    a, b = x["bbox"], y["bbox"]
    appearance = similarity(x.get("appearance"), y.get("appearance"))
    overlap = iou(a, b)
    motion = x.get("motion")
    if motion:
        last = motion[-1]
        predicted = [p + shift for p, shift in zip(a, [last["dx"], last["dy"]] * 2)]
        overlap = max(overlap, iou(predicted, b))
    if x.get("sku") and x["sku"] == y.get("sku"):
        return 3 + overlap + appearance
    if (
        x.get("state") in ("recently_removed", "pending_addition")
        or x.get("visibility") == "occluded"
    ):
        return -1
    if x.get("sku") and not y.get("sku"):
        if any(
            m["code"] == x["sku"] and m.get("conflict")
            for m in y.get("evidence", {}).get("candidates", [])
        ):
            return -1
        if appearance < c.get("reid_similarity", 0.94) or overlap < 0.6:
            return -1
    elif overlap < 0.45 or x["label"] != y["label"]:
        return -1
    return overlap + appearance


def reliable(x):
    return (
        (x.get("identity") or x.get("sku"))
        and x["count"] >= 2
        and (x.get("identity") or x["confidence"] in ("high", "medium"))
    )


def depths(scene):
    # Blocker edges point from a lower to a higher layer. Unrelated units share Z.
    index = {x["object_id"]: x for x in scene}
    for x in scene:
        x["z"] = 0
    for _ in range(len(scene)):
        changed = False
        for x in scene:
            for key in x["occluded_by"]:
                if key in index and index[key]["z"] <= x["z"]:
                    index[key]["z"] = x["z"] + 1
                    changed = True
        if not changed:
            break


def run(d, c):
    if not d["views"]:
        return dict(items=d["items"], after=[])
    camera = d["camera"]
    session = d["session"]
    groups = {v["group"]: v for v in d["views"]}
    first = next(iter(groups.values()))
    live = {}
    for old in d["inventory"]:
        if old["state"] == "removed" or old.get("camera", camera) != camera:
            continue
        x = dict(old, object_id=old["id"], camera=camera, motion=[], interaction=False)
        x.setdefault("bbox", normalized(old, (old.get("views") or [first])[0]))
        x.setdefault("occluded_by", [])
        live[x["id"]] = x
    # Keep unmatched tracks for re-identification, but only carry a missing
    # unit if a foreground transition explains the first loss of sight.
    hidden = {}
    previous = {
        k: x
        for k, x in live.items()
        if x["state"] == "present"
        or x.get("identity")
        and x["state"] == "unknown_present"
    }
    for group, view in groups.items():
        current = [x for x in d["items"] if x["group"] == group]
        for i, x in enumerate(current):
            x.update(
                camera=camera,
                bbox=normalized(x, view),
                last_seen_session=session,
                visibility="visible",
                occluded_by=[],
                visible_fraction=1.0,
                z=0,
                object_id=uuid5(NAMESPACE_URL, f"{session}/{camera}/{group}/{i}").hex,
            )
        prior = list(live.values())
        for i, j in assign(prior, current, lambda a, b: affinity(a, b, c)):
            x, y = prior[i], current[j]
            y["object_id"] = x["object_id"]
            if x.get("identity"):
                y.update(
                    identity=x["identity"], sku=x.get("sku"), sku_meta=x.get("sku_meta")
                )
            if reliable(x) and not y.get("sku") and y["count"] >= 2:
                y.update(sku=x["sku"], sku_meta=x.get("sku_meta"), confidence="medium")
                y["evidence"] = dict(y.get("evidence", {}), corroboration="appearance")
        visible = {x["object_id"]: x for x in current if reliable(x)}
        for obs in current:
            hidden.pop(obs["object_id"], None)
        if c.get("occlusion_tracking", True):
            for key, x in previous.items():
                if key in visible or not reliable(x):
                    continue
                # A closed-door gap cannot establish a new occlusion.
                if group == first["group"] and not x.get("occluded_by"):
                    continue
                if any(y["object_id"] == key for y in current):
                    continue
                # Require a newly arrived blocker, or continuity of one already
                # recorded. Exposure of a static background is not an arrival.
                blockers = []
                for k, y in visible.items():
                    # A different label in virtually the same box is more
                    # consistent with a replacement than a second layer.
                    if y["sku"] == x["sku"] or iou(x["bbox"], y["bbox"]) >= 0.8:
                        continue
                    old = previous.get(k)
                    if (
                        k in x.get("occluded_by", [])
                        or old is None
                        or iou(old["bbox"], y["bbox"]) < 0.35
                    ):
                        if coverage(x["bbox"], [y["bbox"]]) > 0.05:
                            blockers.append(k)
                fraction = coverage(x["bbox"], [visible[k]["bbox"] for k in blockers])
                if fraction < c.get("occlusion_entry", 0.3):
                    continue
                if (
                    not x.get("occluded_by")
                    and not (x.get("motion") and x.get("interaction"))
                    and fraction < c.get("occlusion_min", 0.8)
                ):
                    continue
                if x.get("motion"):
                    end = x["motion"][-1]
                    cx, cy = [(x["bbox"][j] + x["bbox"][j + 2]) / 2 for j in range(2)]
                    if not (0 < cx + end["dx"] < 1 and 0 < cy + end["dy"] < 1):
                        continue
                hidden[key] = dict(
                    x,
                    layers=list(x.get("occluded_by", [])),
                    occluded_by=blockers,
                    visibility="occluded",
                    visible_fraction=1 - fraction,
                    confidence="medium",
                    motion=[],
                )
            for key, x in list(hidden.items()):
                blockers = [
                    k
                    for k, y in visible.items()
                    if y["sku"] != x["sku"]
                    and (k in x["occluded_by"] or k not in previous)
                    and coverage(x["bbox"], [y["bbox"]]) > 0.05
                ]
                fraction = coverage(x["bbox"], [visible[k]["bbox"] for k in blockers])
                if fraction < c.get("occlusion_entry", 0.3):
                    del hidden[key]
                    continue
                # Keep historical depth edges only while both ends remain
                # independently covered by currently visible foreground units.
                x["layers"] = list(dict.fromkeys(x["layers"] + x["occluded_by"]))
                x.update(occluded_by=blockers, visible_fraction=1 - fraction)
            for key, y in visible.items():
                old = previous.get(key)
                if old is None or iou(old["bbox"], y["bbox"]) < 0.1:
                    continue
                blockers = [
                    k
                    for k, v in visible.items()
                    if k != key
                    and k not in previous
                    and coverage(old["bbox"], [v["bbox"]]) > 0.15
                ]
                if blockers and coverage(old["bbox"], [y["bbox"]]) < 0.85:
                    y.update(
                        visibility="partially_occluded",
                        occluded_by=blockers,
                        visible_fraction=1
                        - coverage(old["bbox"], [visible[k]["bbox"] for k in blockers]),
                    )
        depths(current + list(hidden.values()))
        live.update({x["object_id"]: x for x in current if x["count"] >= 2})
        live.update(hidden)
        previous = visible
    after = list(current)
    for x in hidden.values():
        if 1 - x["visible_fraction"] >= c.get("occlusion_min", 0.8):
            x["evidence"] = dict(x.get("evidence", {}), corroboration="occlusion")
            after.append(x)
    retained = {x["object_id"] for x in after if x["visibility"] == "occluded"}
    for x in after:
        if x["object_id"] in retained:
            x["occluded_by"].extend(
                k
                for k in x.pop("layers", [])
                if k in retained and k not in x["occluded_by"]
            )
    depths(after)
    return dict(items=d["items"], after=after)
