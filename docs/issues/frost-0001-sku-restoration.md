---
type: issue
title: "FROST-0001 — Prevent incorrect SKU restoration"
description: "Reconciliation can silently undo a spatial identity rejection."
---

# FROST-0001 — Prevent incorrect SKU restoration

**Open.** Reproduced on `279bff3` (0.13.6) on 2026/12/31. See the [original audit](../validation/audit.md) for earlier revisions.

A replacement in the same shelf position can inherit the previous product's SKU. The inventory can then use the replacement's appearance to support the wrong SKU in subsequent sessions.

## Reproduce the reducer failure

Run this from the repository root after [setup](../setup/install.md). It uses the [spatial test helpers](../../tests/test_spatial.py) and keeps all state in memory.

```shell
PYTHONPATH=tests .venv/bin/python - <<'PY'
from test_spatial import product, scene

prior = scene([product("A", appearance=[127, 0])])
replacement = product(
    None, group=1, appearance=[0, 127],
    evidence={"barcode": [], "candidates": [{"code": "A", "conflict": True}]},
)
replacement["confidence"] = "low"
opening = product("A", appearance=[127, 0])
result = scene([opening, replacement], prior, session="two")
print("New spatial ID:", replacement["object_id"] != prior[0]["id"])
for unit in result:
    print(unit["sku"], unit["state"], unit["confidence"],
          unit.get("evidence", {}).get("carried_from_prior"), unit["appearance"])
PY
```

The fixture uses two sightings per track, identical boxes and identical color signatures. The replacement has an orthogonal appearance descriptor and conflicting evidence for A.

The affected revision produced this output.

```text
New spatial ID: True
A present medium True [0, 127]
```

Expected behavior is to leave the replacement unidentified or flag it for review. Keep the last trusted appearance for A separate until positive evidence supports a match. A rejected match alone does not prove removal.

## Confirmed cause

1. [Spatial affinity](../../inv/nodes/spatial.py) rejects the known-to-unknown pair when A has a conflicting candidate or appearance similarity falls below `reid_similarity` (default `0.94`). The replacement keeps its new `object_id`. The output omits the reason for rejection.
2. [The pipeline](../../inv/pipeline.py) passes the original inventory and spatial closing observations into [reconciliation](../../inv/nodes/reconcile.py). Its `match` function protects IDs already assigned to existing units. A new ID can still compete for an unreserved prior unit.
3. For this visible, automatically identified unit, `affinity` accepts the unknown with box overlap of at least `0.55` and mean signature difference at most `30` when no barcode contradicts A. It ignores the candidate conflict and appearance mismatch. The fixture scores `2` in reconciliation after scoring `-1` in spatial matching.
4. The merge copies the replacement's appearance, resets its object ID to the old ID and restores A with medium confidence and `carried_from_prior=True`. The unit stays present in the same position, so the change list is empty. The [store](../../inv/nodes/store.py) persists this result.

## Pipeline verification

A separate isolated run used synthetic tracks, candidate scores and OCR strings with `pipeline.analyze`. It exercised the real fusion, consolidation, spatial, reconciliation and storage workers. Each final snapshot matched the SQLite readback. Capture, model inference, optical flow and photo retention were outside this check.

The first session confirmed A with a catalog size of `750 g`. The second opened on A and closed after motion with a low-confidence observation in the same box. The [fusion worker](../../inv/nodes/fusion.py) received a visual score of `0.55` for A and `0.30` for B. Reading `500 g` created a genuine quantity conflict for A, independent of the [quantity normalization issue](frost-0003-package-quantities.md).

| Closing evidence | Observed outcome |
| --- | --- |
| Conflicting size and orthogonal appearance | New spatial ID. Reconciliation restored A without a change or review flag. |
| Conflicting size and identical appearance | The conflict alone rejected the spatial match. Reconciliation restored A. |
| No text and orthogonal appearance | Appearance alone rejected the spatial match. Reconciliation restored A. |
| No text and missing appearance | Reconciliation carried A forward despite missing support. |
| No text and identical appearance | Spatial tracking corroborated A directly. |
| Conflicting barcode C | Reconciliation kept the unknown separate. With A visible at opening and motion, A became `recently_removed`. |
| Spatial tracking disabled and size conflict | Reconciliation still restored A. |

The combined failure also occurred with only the closing group. In a third session the replacement appeared again without text. Spatial tracking matched the overwritten descriptor and returned A with `corroboration="appearance"`. These tests establish a failure path. Its frequency in real recordings remains unknown.

## Proposed change and regression checks

- Preserve explicit conflicts for each prior unit and observation pair. Apply the same decision to fallback assignment and the overlap check that can suppress removal. Check the opening visibility path separately because it also calls `affinity`.
- Distinguish missing evidence from contradictory evidence. A new ID can also result from competing assignments. Keep manual identities and genuine occlusions separate from automatic SKU carryover.
- Test a three-session sequence through SQLite. Check the observed ID, final SKU, stored appearance, change list and review flag. Verify that an unresolved replacement cannot silently reinforce A on the next pass.
- Cover both tracking modes, a matching appearance, a conflicting barcode, a confirmed different SKU, duplicate units and a manual correction. Extend the [spatial](../../tests/test_spatial.py) and [inventory](../../tests/test_inventory.py) tests. The existing unrelated-unknown test uses a large color difference that already blocks fallback.
