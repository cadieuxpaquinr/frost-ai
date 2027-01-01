---
type: plan
title: "Performance and hardware checks"
description: "Evaluate gallery retrieval, compute cost, video throughput and model contributions."
---

# Performance and hardware checks

Establish the [field baseline](field.md) first. Compare equivalent outputs across [local Triton](../setup/triton.md), [ARM64](../setup/arm64.md) and the [Azure branch](audit.md).

## FROST-0014

**Measure gallery scaling**

[Visual retrieval](../../inv/nodes/visual.py) scores every reference and fully sorts before selecting distinct SKUs. The inspected `L-fp16.npz` gallery held 1,024-dimensional FP32 vectors. [Indexing](../../inv/index.py) requires reference images. Report photo coverage separately from metadata coverage.

- Compare exact partial selection with full sorting at realistic sizes. Preserve top-k distinct SKUs with multiple photos per SKU, ties and small galleries. Consider compressed storage or approximate search only after measuring memory, retrieval recall and end-to-end accuracy.

At `51014a9`, the local index contained 369 reference photos for 369 distinct codes. Each row occupies 4,096 bytes before metadata. The [worker](../../inv/nodes/visual.py) ranks photos by descending score and keeps the first photo for each code. Selecting five photos can return fewer than five products. NumPy's default sort can reorder tied rows, so sorting a subset can change the output even when its score cutoff is correct.

### Acceptance criteria

Compare full sorting with exact partial selection on the local index and seeded FP32 galleries through 100,000 photos. Check ordered photo indices against the full sort for every query, including duplicate codes, cutoff ties and undersized galleries. Report matrix bytes and relative median costs for selection alone and for scoring plus selection. Keep the experiment separate from production ranking pending a labeled field baseline.

## FROST-0015

**Profile resource use and cost**

Profile per-stage throughput, queues, peak VRAM, sustained RAM, storage and energy. Compare local inference, Triton and AKS at equivalent outputs. Use real-time replay for post-close latency and accelerated replay for throughput and cost. Include startup, idle and scale-down in actual per-suite billing.

## FROST-0016

**Validate 4K60 capture and Jetson execution**

Verify sustained 4K60 capture, decode and sampled recognition separately on target hardware. Test Jetson GPU execution directly. Measure each model's contribution before adding TensorRT, training a specialized detector or removing stages.
