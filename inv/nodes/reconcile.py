"""Deterministic, side-effect free session reducer."""

from copy import deepcopy
from inv.nodes.track import iou
import uuid


def manual_match(x, y):
    if x.get("state") == "recently_removed" or x["label"] != y["label"]:
        return False
    if x.get("appearance") and y.get("appearance"):
        from inv.nodes.spatial import similarity

        return similarity(x["appearance"], y["appearance"]) >= 0.94
    return (
        iou(x["box"], y["box"]) >= 0.6
        and sum(abs(a - b) for a, b in zip(x["sig"], y["sig"])) / len(x["sig"]) < 20
    )


def affinity(x, y):
    if x.get("identity"):
        return 3 + iou(x["box"], y["box"]) if manual_match(x, y) else -1
    if x.get("sku") and y.get("sku") and x["sku"] != y["sku"]:
        return -1
    same = x.get("sku") and x["sku"] == y.get("sku")
    dist = sum(abs(a - b) for a, b in zip(x["sig"], y["sig"])) / len(x["sig"])
    overlap = iou(x["box"], y["box"])
    if same:
        return 2 + overlap - dist / 255
    if x.get("sku") and not y.get("sku"):
        hits = y.get("evidence", {}).get("barcode", [])
        if (hits and set(hits) != {x["sku"]}) or dist > 30 or overlap < 0.55:
            return -1
        if x.get("state") in ("recently_removed", "pending_addition"):
            return -1
    if dist > 60 or overlap < 0.35 and (dist > 15 or x["label"] != y["label"]):
        return -1
    return overlap + 1 - dist / 100


def run(d, c):
    inv = deepcopy(d["inventory"])
    changes = []
    if not d["clear"]:
        return dict(inventory=inv, changes=[])
    after = d["after"]
    used = set()
    seen = set()

    def change(x, state):
        changes.append(
            dict(id=x["id"], previous=x.get("state"), state=state, sku=x.get("sku"))
        )
        x["state"] = state

    def admit(x):
        if x["count"] < 2:
            return "pending_addition"
        if x["sku"] and x["confidence"] in ("medium", "high"):
            return "present"
        if x["category"] != "unknown":
            return "unknown_present"
        return "pending_addition"

    reserved = {y.get("object_id") for y in after}

    def match(x, y):
        if x.get("camera") and y.get("camera") and x["camera"] != y["camera"]:
            return -1
        if x["id"] in reserved:
            return 10 if x["id"] == y.get("object_id") else -1
        if y.get("visibility") == "occluded" or y.get("object_id") in existing:
            return -1
        if x.get("visibility") == "occluded" and y.get("object_id"):
            return -1
        return affinity(x, y)

    existing = {x["id"] for x in inv}
    pairs = sorted(
        (
            (match(x, y), i, j)
            for i, x in enumerate(inv)
            if x["state"] != "removed"
            for j, y in enumerate(after)
        ),
        reverse=True,
    )
    for score, i, j in pairs:
        if score < 0 or i in seen or j in used:
            continue
        seen.add(i)
        used.add(j)
        x = inv[i]
        y = after[j]
        if y["count"] < 2:
            continue
        if y.get("visibility") != "occluded":
            x.pop("needs_review", None)
        moved = iou(x["box"], y["box"]) < 0.3
        if x.get("identity"):
            y = dict(y, sku=x.get("sku"), sku_meta=x.get("sku_meta"))
        old = x.get("sku")
        x.update({k: v for k, v in y.items() if k != "id"})
        if "object_id" in x:
            x["object_id"] = x["id"]
        if old and not x["sku"]:
            x["sku"] = old
            x["confidence"] = "medium"
            x["evidence"] = dict(x.get("evidence", {}), carried_from_prior=True)
        x["misses"] = 0
        state = (
            "present"
            if x["sku"]
            else "unknown_present"
            if x.get("identity")
            else admit(y)
        )
        if x["state"] != state:
            change(x, state)
        elif moved:
            changes.append(dict(id=x["id"], event="move", sku=x["sku"]))
    for i, x in enumerate(inv):
        if i in seen or x["state"] == "removed":
            continue
        exposed = x.get("visibility") == "occluded"
        if "visibility" in x:
            x.update(visibility="unobserved", occluded_by=[], visible_fraction=0.0)
        if exposed and x["state"] in ("present", "unknown_present"):
            x["misses"] = 0
            change(x, "recently_removed")
            continue
        # A different confirmed SKU can be revealed behind a removed unit.
        # Unresolved overlaps still protect against a spurious removal.
        if any(
            iou(x["box"], y["box"]) > 0.3
            and (not x.get("sku") or affinity(x, y) >= 0 or y["count"] < 2)
            and not (
                x.get("sku")
                and y.get("sku")
                and x["sku"] != y["sku"]
                and admit(y) == "present"
            )
            for y in after
        ):
            continue
        recheck = x.pop("needs_review", False)
        if x["state"] == "recently_removed":
            x["misses"] += 1
            if x["misses"] >= c.get("confirmation_sessions", 2):
                change(x, "removed")
            continue
        was_visible = any(affinity(x, y) >= 0 for y in d["before"])
        a, b, r, z = x["box"]
        pad = max(r - a, z - b) * 0.6
        reach = any(
            "box" in e and iou([a - pad, b - pad, r + pad, z + pad], e["box"]) > 0
            for e in d["events"]
        )
        if (
            recheck
            or was_visible
            and (reach or any(e["kind"] == "motion" for e in d["events"]))
        ):
            x["misses"] = 0
            change(
                x, "recently_removed" if x["state"] != "pending_addition" else "removed"
            )
    for j, y in enumerate(after):
        if j in used:
            continue
        x = dict(
            y,
            id=y.get("object_id")
            or uuid.uuid5(uuid.NAMESPACE_URL, d.get("session", "") + ":" + str(j)).hex,
            misses=0,
        )
        state = admit(y)
        if x.get("visibility") != "occluded" and any(
            iou(x["box"], z["box"]) > 0.5
            and z["state"] in ("present", "unknown_present")
            for z in inv
        ):
            state = "pending_addition"
        change(x, state)
        inv.append(x)
    return dict(inventory=inv, changes=changes)
