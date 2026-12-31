---
type: issue
title: "FROST-0002 — Bound inventory snapshot growth"
description: "Removed units cause cumulative snapshot data to grow quadratically under repeated churn."
---

# FROST-0002 — Bound inventory snapshot growth

**Open.** See the [audit scope](../validation/audit.md) for tested revisions.

## Observed behavior

[Reconciliation](../../inv/nodes/reconcile.py) carries removed rows forward and [storage](../../inv/nodes/store.py) serializes the entire inventory per session. In a temporary SQLite database, adding and manually removing one unit per session with a 1,024-value descriptor left 200 rows after 200 sessions. Doubling sessions roughly quadrupled cumulative JSON size.

## Proposed change and checks

- Separate active, pending and recently removed units from historical events. Preserve manual corrections, stale-write protection, finalized-session idempotency and historical queries. Plan migration and restore tests for existing databases.
- Repeat the churn test for manual and automatic removals. At constant live inventory, keep active state bounded and cumulative snapshot storage at most linear.

## Investigation at `78d6c95`

An unclear session returned every input unit before matching began. In a temporary database, each iteration passed the previous inventory through that path, appended one present unit with a 1,024-value descriptor, finalized the session and called `remove_unit`. The sum of `length(data)` across sessions grew by a factor of 3.96 from 50 to 100 sessions. The CLI also depended on those copies because `explain` searched only the latest snapshot.

## Acceptance criteria

Filter terminal `removed` rows when preparing a new session and when invoking reconciliation directly. Keep the removal transition in its own snapshot. Read older finalized snapshots on demand for `explain` and apply user corrections by ID. Existing databases must work without rewriting history.

At a fixed number of active units, doubling manual or automatic removal cycles must approximately double cumulative JSON. Restore a SQLite backup with old rows and check history, corrections, pending units, removal confirmation and duplicate finalization.
