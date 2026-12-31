---
type: issue
title: "FROST-0004 — Measure exact inventory correctness"
description: "Replay previously accepted matching SKU counts despite unexpected units or manual review."
---

# FROST-0004 — Measure exact inventory correctness

**Fixed on 2026/12/31 in commit `6f39cf0`.** See the [audit scope](../validation/audit.md) for tested revisions.

## Observed behavior

[Evaluation](../../inv/evaluation.py) counted confirmed SKUs and reported unknown units separately. Expected A versus A plus an unexpected unknown yielded empty missing and extra counts. [Replay assertions](../../tests/replay.sh) accepted those counts.

## Investigation at `30e70c0`

With one expected SKU A, both A plus an unknown and A alone with `needs_review` passed the replay predicate. The report omitted review flags. The scenario runner compared each snapshot independently, so it could not score a disappearance against a labeled previous session.

At the pinned AKS revision, `recommend` accepted two synthetic configurations with identical five-clip outputs containing A plus an unknown. Both profiles selected a configuration despite an A-only reference. The selector checks agreement and execution constraints. It receives no labels.

## Acceptance criteria

- Validate nonnegative counts before capture. Keep expected SKU mappings and barcode photos compatible. Allow explicit unknown and pending counts. Leave unlabeled results unscored.
- Compare confirmed physical totals, SKU multiplicities, unknown and pending counts. Report exact inventory separately from intervention-free success. Test expected and unexpected unknowns, pending units and correct counts under review.
- Compare net additions and removals between adjacent labeled sessions. Identify excess retained units and false removals only where the prior count had support. Skip gaps. Counts cannot distinguish individual copies of the same SKU.
- Require intervention-free success in [replay](../../tests/replay.sh). Check the [AKS output format](https://github.com/cadieuxpaquinr/frost-ai/blob/35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee/inv/azure.py) against synthetic labels offline. Keep live deployment and [recording labels](../validation/field.md#frost-0006) separate.

## Verification

The [evaluation tests](../../tests/test_evaluation.py) distinguished an expected unknown from an extra unit and separated correct counts under review from intervention-free success. They also caught a stale SKU and a false removal despite an unchanged total. The [scenario tests](../../tests/test_scenario.py) rejected invalid later labels before the first capture.

The full unit suite, five-session replay and live simulation passed with three local dependency skips for CUDA/NVDEC and GStreamer. Replay checked exact inventory, intervention-free success and the fixture addition and removal.

The [offline calibration check](../validation/replay.md#check-an-aks-recommendation-offline) accepted five matching synthetic outputs and rejected an incorrect label. These fixtures establish scoring behavior. They provide no field accuracy measurement or live AKS validation.
