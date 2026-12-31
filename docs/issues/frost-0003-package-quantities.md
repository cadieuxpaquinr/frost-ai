---
type: issue
title: "FROST-0003 — Normalize package quantities"
description: "Equivalent metric quantities can produce conflicts or miss a size match."
---

# FROST-0003 — Normalize package quantities

**Open.** See the [audit scope](../validation/audit.md) for tested revisions.

## Observed behavior

Compare the catalog quantity and OCR reading with matching brand and product text.

Test `1,5 L` against `1.5 L` and `1.0 L` against `1 L`. Both currently conflict. Test `1 L` against `1000 mL` and `0.75 kg` against `750 g`. Both currently receive neither a match nor a conflict.

## Proposed change and checks

Normalize quantities before [fusion](../../inv/nodes/fusion.py). Compare exact decimal quantities in mL or g. Keep mass and volume separate. Preserve original OCR evidence. Cover genuine mismatches, mixed dimensions, missing units and the brand and product evidence required for a size bonus.
