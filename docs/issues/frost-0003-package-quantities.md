---
type: issue
title: "FROST-0003 — Normalize package quantities"
description: "Equivalent metric quantities previously caused false conflicts and missed size matches."
---

# FROST-0003 — Normalize package quantities

**Fixed on 2026/12/31 in commit `48adcae`.** See the [audit scope](../validation/audit.md) for tested revisions.

## Observed behavior

At `d704109`, calling `evidence` with the brand `Farm` and product `sauce` reproduced two false conflicts. The catalog and OCR pairs were `1,5 L` and `1.5 L`, then `1.0 L` and `1 L`. The pairs `1 L` and `1000 mL`, then `0.75 kg` and `750 g`, produced neither a match nor a conflict. The same comparison missed a genuine conflict between `1 L` and `750 mL`. The parser compared literal number and unit strings.

## Acceptance criteria

Normalize quantities before [fusion](../../inv/nodes/fusion.py). Compare exact decimal quantities in mL or g. Keep mass and volume separate. Preserve original OCR evidence. Cover genuine mismatches, mixed dimensions, missing units and the brand and product evidence required for a size bonus.

Check each equivalent pair in both directions. With otherwise sufficient evidence, fusion must select the matching variant and preserve its original catalog metadata and OCR text. A different volume or mass in the same dimension must block visual acceptance. Leave barcode precedence and scoring weights unchanged.

## Verification

The [fusion regressions](../../tests/test_fusion.py) reproduced the comparison failures before normalization and passed afterward. Both directions selected the matching variant, retained the supplied text and rejected incompatible sizes. For each integer from 1 through 10,000, the parser also matched the equivalent decimal-comma quantity in litres or kilograms and rejected the adjacent value one millilitre or gram larger.

The full unit suite, replay and live simulation passed with three local dependency skips for CUDA/NVDEC and GStreamer. These checks use supplied text. They do not measure how often OCR reads the correct quantity.
