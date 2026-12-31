"""Deterministic, side-effect free session reducer."""

import uuid
from copy import deepcopy

from inv.nodes.identity import Support, similarity, sku_support
from inv.nodes.track import iou


def manual_match(x, y):
    if x.get("state") == "recently_removed" or x["label"] != y["label"]:
        return False
    if x.get("appearance") and y.get("appearance"):
        return (similarity(x["appearance"], y["appearance"]) or 0) >= 0.94
    return iou(x["box"], y["box"]) >= 0.6 and signature_distance(x, y) < 20


def same_camera(x, y):
    return not x.get("camera") or not y.get("camera") or x["camera"] == y["camera"]


def needs_corroboration(x, y):
    return bool(x.get("sku") and not x.get("identity") and not y.get("sku"))


def support(x, y, threshold):
    score = similarity(x.get("appearance"), y.get("appearance"))
    return sku_support(x["sku"], y, score, threshold)


def signature_distance(x, y):
    return sum(abs(a - b) for a, b in zip(x["sig"], y["sig"])) / len(x["sig"])


def affinity(x, y, threshold=0.94):
    if not same_camera(x, y):
        return -1
    if x.get("identity"):
        return 3 + iou(x["box"], y["box"]) if manual_match(x, y) else -1
    if x.get("sku") and y.get("sku") and x["sku"] != y["sku"]:
        return -1
    same = x.get("sku") and x["sku"] == y.get("sku")
    dist = signature_distance(x, y)
    overlap = iou(x["box"], y["box"])
    if same:
        return 2 + overlap - dist / 255
    if x.get("sku") and not y.get("sku"):
        if (
            dist > 30
            or overlap < 0.6
            or x.get("state") in ("recently_removed", "pending_addition")
        ):
            return -1
        if support(x, y, threshold) is not Support.SUPPORTED:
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
    threshold = c.get("reid_similarity", 0.94)
    used = set()
    # Resolve pending sightings after assessing whether their prior unit left.
    deferred = []
    seen = set()

    def change(x, state):
        changes.append(
            dict(id=x["id"], previous=x.get("state"), state=state, sku=x.get("sku"))
        )
        x["state"] = state

    def update_state(x, state, moved):
        if x["state"] != state:
            change(x, state)
        elif moved:
            changes.append({"id": x["id"], "event": "move", "sku": x["sku"]})

    def admit(x):
        if x["count"] < 2:
            return "pending_addition"
        if x["sku"] and x["confidence"] in ("medium", "high"):
            return "present"
        if x["category"] != "unknown":
            return "unknown_present"
        return "pending_addition"

    confirmed = []
    reserved = {y.get("object_id") for y in after}

    def match(x, y):
        if not same_camera(x, y):
            return -1
        if (
            needs_corroboration(x, y)
            and y.get("object_id")
            and y["count"] >= 2
            and y.get("visibility") != "occluded"
        ):
            # Never undo a spatial assignment. Even an echoed ID needs support.
            if (
                y["object_id"] != x["id"]
                or support(x, y, threshold) is not Support.SUPPORTED
            ):
                return -1
        if x["id"] in reserved:
            return 10 if x["id"] == y.get("object_id") else -1
        if y.get("visibility") == "occluded" or y.get("object_id") in existing:
            return -1
        if x.get("visibility") == "occluded" and y.get("object_id"):
            return -1
        return affinity(x, y, threshold)

    def shields(x, y):
        overlap = iou(x["box"], y["box"])
        if not same_camera(x, y) or overlap <= 0.3:
            return False
        if y["count"] < 2 or not x.get("sku"):
            return True
        if needs_corroboration(x, y):
            # Missing evidence can prevent removal without granting an identity.
            return (
                x["state"] == "present"
                and overlap >= 0.55
                and signature_distance(x, y) <= 30
                and support(x, y, threshold) is not Support.CONTRADICTED
            )
        if y.get("sku") and x["sku"] != y["sku"] and admit(y) == "present":
            return False
        return affinity(x, y, threshold) >= 0

    existing = {x["id"] for x in inv}
    pairs = []
    for i, x in enumerate(inv):
        if x["state"] == "removed":
            continue
        # Prefer corroborated units over geometric matches to pending disputes.
        fallback = x.get("review_reason") == "identity" and x["id"] not in reserved
        for j, y in enumerate(after):
            score = match(x, y)
            if score >= 0:
                pairs.append((not fallback, score, i, j))

    for _, _, i, j in sorted(pairs, reverse=True):
        if i in seen or j in used:
            continue
        seen.add(i)
        used.add(j)
        x = inv[i]
        y = after[j]
        if y["count"] < 2:
            continue
        if y.get("visibility") != "occluded":
            x.pop("needs_review", None)
            x.pop("review_reason", None)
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
        if x.get("sku") and x.get("confidence") in ("medium", "high"):
            confirmed.append(x)
        if (
            not x.get("sku")
            and not x.get("identity")
            and x["state"] == "pending_addition"
        ):
            deferred.append((x, moved))
            continue
        state = (
            "present"
            if x["sku"]
            else "unknown_present"
            if x.get("identity")
            else admit(y)
        )
        update_state(x, state, moved)
    for i, x in enumerate(inv):
        if i in seen or x["state"] == "removed":
            continue
        if after and not any(same_camera(x, y) for y in after):
            continue
        exposed = x.get("visibility") == "occluded"
        if "visibility" in x:
            x.update(visibility="unobserved", occluded_by=[], visible_fraction=0.0)
        if exposed and x["state"] in ("present", "unknown_present"):
            x["misses"] = 0
            change(x, "recently_removed")
            continue
        if x.get("review_reason") == "identity" and any(
            same_camera(x, y) and iou(x["box"], y["box"]) > 0.5 for y in confirmed
        ):
            x.pop("needs_review", None)
            x.pop("review_reason")
            change(x, "removed")
            continue
        if any(shields(x, y) for y in after):
            continue
        recheck = x.pop("needs_review", False)
        x.pop("review_reason", None)
        if x["state"] == "recently_removed":
            x["misses"] += 1
            if x["misses"] >= c.get("confirmation_sessions", 2):
                change(x, "removed")
            continue
        was_visible = any(affinity(x, y, threshold) >= 0 for y in d["before"])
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
    # An unresolved overlap belongs to the pending observation. Flagging the
    # trusted unit would force its removal at the next clear recheck.
    retained = [
        x
        for i, x in enumerate(inv)
        if i not in seen
        and x["state"] == "present"
        and x.get("sku")
        and not x.get("identity")
        and x.get("visibility") != "occluded"
    ]

    def mark_dispute(y):
        if y.get("sku") or y["count"] < 2 or y.get("visibility") == "occluded":
            return False
        if any(same_camera(x, y) and iou(x["box"], y["box"]) > 0.5 for x in retained):
            y.update(needs_review=True, review_reason="identity")
            return True
        return False

    for x, moved in deferred:
        if not mark_dispute(x):
            update_state(x, admit(x), moved)

    for j, y in enumerate(after):
        if j in used:
            continue
        x = dict(
            y,
            id=y.get("object_id")
            or uuid.uuid5(uuid.NAMESPACE_URL, d.get("session", "") + ":" + str(j)).hex,
            misses=0,
        )
        if x["id"] in existing:
            # A rejected ID from a replacement worker must not duplicate a row.
            x["object_id"] = x["id"] = uuid.uuid5(
                uuid.NAMESPACE_URL, f"{d.get('session', '')}/unmatched/{j}"
            ).hex
        state = admit(y)
        if (
            mark_dispute(x)
            or x.get("visibility") != "occluded"
            and any(
                same_camera(x, z)
                and iou(x["box"], z["box"]) > 0.5
                and z["state"] in ("present", "unknown_present")
                for z in inv
            )
        ):
            state = "pending_addition"
        change(x, state)
        inv.append(x)
    return dict(inventory=inv, changes=changes)
