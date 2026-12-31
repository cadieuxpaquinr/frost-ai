---
type: issue
title: "FROST-0001 — Prevent incorrect SKU restoration"
description: "Conflicting observations previously inherited the prior SKU during reconciliation."
---

# FROST-0001 — Prevent incorrect SKU restoration

**Fixed on 2026/12/31 in commit `5b8c79b`.** Commit `0067359` preserves the final identity decision during SQLite review handling.

Reproduced on `279bff3` (0.13.6) on 2026/12/31. See the [original audit](../validation/audit.md) for earlier revisions.

A replacement in the same shelf position inherited the previous product's SKU. The inventory then used the replacement's appearance to support the wrong SKU in subsequent sessions.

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

## Confirmed cause on `279bff3`

1. [Spatial affinity](../../inv/nodes/spatial.py) rejects the known-to-unknown pair when A has a conflicting candidate or appearance similarity falls below `reid_similarity` (default `0.94`). The replacement keeps its new `object_id`. The output omits the reason for rejection.
2. [The pipeline](../../inv/pipeline.py) passes the original inventory and spatial closing observations into [reconciliation](../../inv/nodes/reconcile.py). Its `match` function protects IDs already assigned to existing units. A new ID can still compete for an unreserved prior unit.
3. For this visible, automatically identified unit, `affinity` accepts the unknown with box overlap of at least `0.55` and mean signature difference at most `30` when no barcode contradicts A. It ignores the candidate conflict and appearance mismatch. The fixture scores `2` in reconciliation after scoring `-1` in spatial matching.
4. The merge copies the replacement's appearance, resets its object ID to the old ID and restores A with medium confidence and `carried_from_prior=True`. The unit stays present in the same position, so the change list is empty. The [store](../../inv/nodes/store.py) persists this result.

## Pipeline verification before the fix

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

## Why assignment alone is insufficient

On `8d38752`, an in-memory probe forced the reducer to reject the fixture's unknown during pair selection. The overlap check still protected A from removal. Rejecting the same pair during both checks moved A to `recently_removed` when the opening showed A and motion occurred. Without motion, A stayed present. An opening that showed only the conflicting unknown also left A present. Neither retained case requested review.

A separate temporary SQLite probe committed a provisional change and then a final snapshot with `needs_review=True` and no changes. [Storage](../../inv/nodes/store.py) substituted the provisional inventory, including its appearance descriptor. The [interrupted-session test](../../tests/test_release.py) depends on this recovery behavior. A clear identity dispute needs to remain distinguishable from an interrupted capture.

## Implemented fix

[Spatial tracking](../../inv/nodes/spatial.py) and [reconciliation](../../inv/nodes/reconcile.py) use [shared identity checks](../../inv/nodes/identity.py). Each pair has supported, contradicted or insufficient evidence. Reconciliation checks support before transferring a SKU. Contradictory evidence cannot protect the prior unit through overlap or establish its presence at opening. A pending dispute yields to a corroborated match.

The pending unit carries the review flag. Flagging the prior unit would trigger removal on recheck. For a clear close, [snapshot assembly](../../inv/pipeline.py) records the identity review reason so [storage](../../inv/nodes/store.py) keeps the final evidence even when the change list is empty. Interrupted captures still use the existing recovery path.

See the [tracking reference](../reference/recognition.md#when-an-unknown-can-inherit-a-sku) for current behavior. Worker interfaces and the SQLite schema are unchanged. Existing snapshots cannot reliably distinguish incorrect historical matches, so the fix leaves them intact. [Quantity normalization](frost-0003-package-quantities.md) remains separate.

## Regression results

The reproduction above now returns two units. A keeps its original descriptor and the replacement has no SKU.

```text
New spatial ID: True
A recently_removed high None [127, 0]
None pending_addition low None [0, 127]
```

The [pipeline regression](../../tests/test_sku_restoration.py) failed before the fix and passed afterward. The third session left A outside active stock. A repeated dispute with no new changes retained the final SQLite evidence instead of the provisional inventory. A subsequent positive identification cleared review.

The full local unit suite passed with 214 successes and three skips for CUDA/NVDEC and GStreamer. Both the five-session replay and live simulation passed.

Run the focused checks from the repository root.

```shell
PYTHONPATH=tests .venv/bin/python -m unittest test_inventory test_spatial test_sku_restoration test_store test_release
```

## Acceptance criteria

Use the reproduction above with A at opening, motion and a clear closing group. Run the persistence cases in temporary storage. Inspect the final SQLite readback as well as the reducer output.

| Case | Required result |
| --- | --- |
| Conflicting size with identical appearance, orthogonal appearance alone, or both | A becomes `recently_removed` with its original ID and descriptor. The unknown jar has a separate ID, null SKU and `pending_addition` state. Record both transitions. |
| Third session with the replacement and no text | A remains outside active stock. The unknown cannot inherit A through appearance or `carried_from_prior`. The original descriptor stays unchanged. |
| Contradiction without motion or reach, or only an unknown observed at opening | With no independent removal evidence, retain A's trusted evidence, keep the replacement separate and flag the snapshot for review. Repeating the ambiguity must not duplicate pending units or force removal. |
| Missing or unusable descriptor with otherwise matching geometry | Keep the SKU off the unknown and request review if A remains present. Test absent, zero-norm and different-length vectors separately. |
| Positive control | With sufficient overlap and no contradiction, similarity at the configured threshold qualifies. A lower score fails. Exercise a nondefault threshold and a conflict for another SKU. |
| Spatial tracking disabled | A conflicting size still vetoes restoration. Geometry and color alone never transfer A. An independently confirmed SKU remains eligible. |
| Provisional change followed by a clear disputed final with no changes | Final readback preserves the final evidence and review flag. An interrupted close still recovers provisional changes. A duplicate final write leaves the first final intact. |
| Existing safeguards | Preserve manual corrections, duplicate-unit assignment, occlusion and reveal, confirmed replacements, conflicting barcodes, single sightings, unclear closes and camera isolation. |

The [spatial](../../tests/test_spatial.py) and [inventory](../../tests/test_inventory.py) cases cover matching and removal. The [storage](../../tests/test_store.py) and [release](../../tests/test_release.py) tests cover existing corrections and interrupted-session recovery. These synthetic checks do not measure field accuracy.
