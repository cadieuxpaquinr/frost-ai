---
type: issue
title: "FROST-0001 — Prevent incorrect SKU restoration"
description: "Reconciliation can silently undo a spatial identity rejection."
---

# FROST-0001 — Prevent incorrect SKU restoration

**Open.** See the [audit scope](../validation/audit.md) for tested revisions.

## Observed behavior

Reproduction — start with confirmed A, then observe an unknown in the same box with the same color signature, two views, orthogonal appearance and a conflicting candidate for A. Spatial tracking assigns a new ID. Reconciliation restores A at medium confidence with no change.

## Proposed change

In [spatial.py](../../inv/nodes/spatial.py) and [reconcile.py](../../inv/nodes/reconcile.py), preserve the reason for rejecting a prior identity. Require positive corroboration before restoring an unidentified unit. Distinguish missing evidence from conflicting evidence.

## Regression checks

Add an end-to-end reducer regression. The replacement must remain unresolved or trigger review. Check genuine re-identification, manual identities, occlusion, explicit barcode conflicts and spatial tracking disabled.
