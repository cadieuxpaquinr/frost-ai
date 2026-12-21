"""Deterministic, side-effect free session reducer."""

from copy import deepcopy
from inv.nodes.track import iou
import uuid


def affinity(x, y):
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

    pairs = sorted(
        (
            (affinity(x, y), i, j)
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
        moved = iou(x["box"], y["box"]) < 0.3
        old = x.get("sku")
        x.update({k: v for k, v in y.items() if k != "id"})
        if old and not x["sku"]:
            x["sku"] = old
            x["confidence"] = "medium"
            x["evidence"] = dict(x.get("evidence", {}), carried_from_prior=True)
        x["misses"] = 0
        state = "present" if x["sku"] else admit(y)
        if x["state"] != state:
            change(x, state)
        elif moved:
            changes.append(dict(id=x["id"], event="move", sku=x["sku"]))
    for i, x in enumerate(inv):
        if i in seen or x["state"] == "removed":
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
        if was_visible and (reach or any(e["kind"] == "motion" for e in d["events"])):
            x["misses"] = 0
            change(
                x, "recently_removed" if x["state"] != "pending_addition" else "removed"
            )
    for j, y in enumerate(after):
        if j in used:
            continue
        x = dict(
            y,
            id=uuid.uuid5(uuid.NAMESPACE_URL, d.get("session", "") + ":" + str(j)).hex,
            misses=0,
        )
        state = admit(y)
        if any(
            iou(x["box"], z["box"]) > 0.5
            and z["state"] in ("present", "unknown_present")
            for z in inv
        ):
            state = "pending_addition"
        change(x, state)
        inv.append(x)
    return dict(inventory=inv, changes=changes)
