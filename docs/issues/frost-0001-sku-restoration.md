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

## Why assignment alone is insufficient

On `8d38752`, an in-memory probe forced the reducer to reject the fixture's unknown during pair selection. The overlap check still protected A from removal. Rejecting the same pair during both checks moved A to `recently_removed` when the opening showed A and motion occurred. Without motion, A stayed present. An opening that showed only the conflicting unknown also left A present. Neither retained case requested review.

A separate temporary SQLite probe committed a provisional change and then a final snapshot with `needs_review=True` and no changes. [Storage](../../inv/nodes/store.py) substituted the provisional inventory, including its appearance descriptor. The [interrupted-session test](../../tests/test_release.py) depends on this recovery behavior. A clear identity dispute needs to remain distinguishable from an interrupted capture.

## Implementation scope

Prevent a visible, unidentified closing observation from inheriting an automatically assigned SKU without positive evidence. Apply the decision per physical unit and observation, including when spatial tracking is disabled. Preserve the existing handling of manual identities, inferred occlusion, independently recognized SKUs and different cameras.

Keep the current worker interfaces and SQLite schema. Leave quantity parsing to [FROST-0003](frost-0003-package-quantities.md). This change prevents new contamination. Existing snapshots do not reliably identify which historical matches were wrong, so leave them intact.

## Matching policy

Evaluate the following rules in order for a clear close. They apply to a prior present unit A and a visible unknown with at least two sightings.

| Evidence for this pair | Decision |
| --- | --- |
| A barcode contradicts A, or a candidate for A has `conflict=True` | Reject even if appearance matches. A conflict for a different SKU has no effect on A. |
| Both descriptors are usable and cosine similarity is below the configured `reid_similarity` | Reject. Zero similarity between valid vectors is a mismatch. |
| Either descriptor is absent, empty, zero-norm or incompatible in dimension | Insufficient evidence. Do not transfer the SKU or infer removal from missing evidence. |
| Usable descriptors meet the threshold | Keep positive spatial matches. For a direct reducer call without a spatial assignment, require the existing state and signature checks and box overlap of at least `0.60`. |
| Spatial tracking assigned a distinct ID despite compatible appearance | Respect the assignment. Do not merge by proximity or treat a competing assignment as proof of replacement. |

The [visual worker](../../inv/nodes/visual.py) can omit descriptors on a barcode hit or when spatial tracking is disabled. Expect more unresolved cases in those paths. Keep direct barcode identification and confirmed same-SKU matching intact.

## Implementation steps

1. Share the candidate, barcode and descriptor checks between [spatial association](../../inv/nodes/spatial.py) and [reconciliation](../../inv/nodes/reconcile.py). Use a pure helper with three outcomes for each pair, supported, contradicted or insufficient. Read the configured threshold and retain its existing default. Check descriptor validity before calling `similarity`, which returns zero for missing data too.
2. Apply the decision before fallback assignment or copying fields. Preserve the spatial worker's existing appearance corroboration and motion-adjusted geometry. A fresh `object_id` precludes fallback to A. An ID match alone cannot override contradictory evidence on an unidentified observation. Never copy the rejected crop, signature, descriptor or last-seen metadata onto A.
3. In the unmatched-unit pass, a contradiction cannot shield A through the overlap check or establish that A was visible at opening. Apply the existing removal rules when independent evidence warrants it. Keep weak sightings and insufficient evidence conservative. Restrict changes to this pair so another unit can still match.
4. Admit the unmatched observation through the existing state rules. If A remains present at the disputed location, keep the unknown pending and mark it for review. Use the pending unit for `needs_review` because the reducer treats a prior review flag on A as a reason to remove A on recheck. Preserve review while the ambiguity persists and clear it on resolution.
5. In [snapshot assembly](../../inv/pipeline.py), distinguish a clear identity review from an unclear capture using an optional review reason. In `store.commit`, retain the clear final decision even when its change list is empty. Keep interrupted-session recovery and SKU history filtering intact. Older snapshots without the reason retain their current behavior.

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

Extend the [spatial](../../tests/test_spatial.py), [inventory](../../tests/test_inventory.py), [storage](../../tests/test_store.py) and [release](../../tests/test_release.py) tests. Include a three-session case through `pipeline.analyze` with synthetic recognition inputs. Demonstrate the regression on the affected revision before implementing the fix. The existing unrelated-unknown test already blocks fallback through a large signature difference and cannot detect this failure.

Run the [unit and integration checks](../CONTRIBUTING.md#verify-changes) and update the [tracking reference](../reference/recognition.md#spatial-tracking) with the verified behavior before closing the issue.
