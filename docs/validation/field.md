---
type: plan
title: "Field validation"
description: "Define labels, held-out sessions and proposed inventory acceptance criteria."
---

# Field validation

Start with the [replay procedure](replay.md). Check [physical inventory and review outcomes](../issues/frost-0004-inventory-evaluation.md) before interpreting recognition scores. See [audit scope](audit.md) for the Azure branch.

## FROST-0006

**Label the five replay recordings**

Label the five existing recordings as a repeatable smoke suite. Compare local Triton and both Azure profiles against ground truth. Track drift through the linked sequence. Keep labels out of inference inputs.

## FROST-0007

**Build a real-world interaction dataset**

Build a consented dataset targeting 100–300 SKUs and at least 1,000 real interactions across refrigerators, camera angles and lighting. Include a run of 500 consecutive interactions, near-identical variants, duplicate units, bilingual labels, occlusion, swaps, simultaneous additions and removals, and out-of-catalog products. Mark events that cannot be resolved from one view.

## FROST-0009

**Agree on acceptance criteria**

Agree on acceptance criteria before evaluating the held-out set. The audit proposes the following targets. These are unvalidated proposals, not measured results.

| Metric | Proposed target |
| --- | --- |
| Known SKU precision / recall | ≥99% / ≥95% |
| Addition / removal detection | ≥98% each |
| Unknown units assigned an incorrect SKU | <1% |
| Exact inventory after each session | ≥95% |
| Sessions requiring manual intervention | <5% |
| p95 door close to final inventory at camera pace | <3 seconds |
| Lost finalized updates | 0 |
| Continuous endurance test | 30 days |

Define denominators and false-positive limits for event detection. Report both assisted and unassisted runs. Keep raw timings in ignored results files.

## FROST-0008

**Calibrate recognition thresholds**

Split tuning and held-out sessions by recording and refrigerator, with held-out products where appropriate. Calibrate [fusion](../../inv/nodes/fusion.py) thresholds and bonuses and the [re-identification](../../inv/nodes/spatial.py) threshold. Report errors by scenario, sample counts, uncertainty and confidence reliability. Treat confidence categories as heuristics until calibrated.
