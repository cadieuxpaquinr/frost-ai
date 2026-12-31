---
type: issue
title: "FROST-0002 — Bound inventory snapshot growth"
description: "Removed units previously caused quadratic snapshot growth under repeated churn."
---

# FROST-0002 — Bound inventory snapshot growth

**Fixed on 2026/12/31 in commit `a3c6745`.** See the [audit scope](../validation/audit.md) for tested revisions.

## Observed behavior

[Reconciliation](../../inv/nodes/reconcile.py) carried removed rows forward and [storage](../../inv/nodes/store.py) serialized the entire inventory per session. In a temporary SQLite database, adding and manually removing one unit per session with a 1,024-value descriptor left 200 rows after 200 sessions. Doubling sessions roughly quadrupled cumulative JSON size.

## Investigation at `78d6c95`

An unclear session returned every input unit before matching began. In a temporary database, each iteration passed the previous inventory through that path, appended one present unit with a 1,024-value descriptor, finalized the session and called `remove_unit`. The sum of `length(data)` across sessions grew by a factor of 3.96 from 50 to 100 sessions. The CLI also depended on those copies because `explain` searched only the latest snapshot.

## Acceptance criteria

Filter terminal `removed` rows when preparing a new session and when invoking reconciliation directly. Keep the removal transition in its own snapshot. Read older finalized snapshots on demand for `explain` and apply user corrections by ID. Existing databases must work without rewriting history.

At a fixed number of active units, doubling manual or automatic removal cycles must approximately double cumulative JSON. Restore a SQLite backup with old rows and check history, corrections, pending units, removal confirmation and duplicate finalization.

## Verification

The [storage tests](../../tests/test_store.py) failed before the fix for manual removal, automatic removal and restored history. All three paths passed after the fix. Repeating the 50-to-100-session experiment left one unit in each snapshot and doubled cumulative JSON. The backup test recovered the corrected SKU and manual removal and rejected a duplicate final write.

The full unit suite, replay and live simulation passed with three local dependency skips for CUDA/NVDEC and GStreamer. These tests cover snapshot growth. Existing database files and stored images still require a [retention policy](../validation/reliability.md#frost-0005).
