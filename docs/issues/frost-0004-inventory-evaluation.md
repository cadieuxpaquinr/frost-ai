---
type: issue
title: "FROST-0004 — Measure exact inventory correctness"
description: "A correct SKU count can conceal an incorrect inventory or manual review."
---

# FROST-0004 — Measure exact inventory correctness

**Open.** See the [audit scope](../validation/audit.md) for tested revisions.

## Observed behavior

[Evaluation](../../inv/evaluation.py) counts confirmed SKUs and reports unknown units separately. Expected A versus A plus an unexpected unknown yields empty missing and extra counts. [Replay assertions](../../tests/replay.sh) accept those counts. Review status also needs a separate check.

## Proposed change and checks

- Extend labels and metrics for physical counts, known SKUs, expected and unexpected unknowns, pending units, stale identities, false removals, additions, removals and manual review. Test an expected unknown, an unexpected unknown and a correct count awaiting review. Report exact inventory and intervention-free success separately.
- Check [AKS calibration](https://github.com/cadieuxpaquinr/frost-ai/blob/35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee/inv/azure.py) against labeled results. Agreement across runs and GPU allocations can preserve the same incorrect answer.

## Investigation at `30e70c0`

With one expected SKU A, both A plus an unknown and A alone with `needs_review` passed the replay predicate. The report omitted review flags. The scenario runner compared each snapshot independently, so it could not score a disappearance against a labeled previous session.

At the pinned AKS revision, `recommend` accepted two synthetic configurations with identical five-clip outputs containing A plus an unknown. Both profiles selected a configuration despite an A-only reference. The selector checks agreement and execution constraints. It receives no labels.
