---
type: plan
title: "Performance and hardware checks"
description: "Evaluate gallery retrieval, compute cost, video throughput and model contributions."
---

# Performance and hardware checks

Establish the [field baseline](field.md) before changing production ranking or comparing recognition quality. Compare equivalent outputs across [local Triton](../setup/triton.md), [ARM64](../setup/arm64.md) and the [Azure branch](audit.md).

## FROST-0014

**Measure gallery scaling**

[Visual retrieval](../../inv/nodes/visual.py) scores every reference and fully sorts before selecting distinct SKUs. The inspected `L-fp16.npz` gallery held 1,024-dimensional FP32 vectors. [Indexing](../../inv/index.py) requires reference images. Count only codes with indexed photos when reporting visual coverage.


At `51014a9`, the local index contained 369 reference photos for 369 distinct codes. Each row occupies 4,096 bytes before metadata. The [worker](../../inv/nodes/visual.py) ranks photos by descending score and keeps the first photo for each code. Selecting five photos can return fewer than five products. NumPy's default sort can reorder tied rows, so sorting a subset can change the output even when its score cutoff is correct.

### Acceptance criteria

Compare full sorting with exact partial selection on the local index and seeded FP32 galleries through 100,000 photos. Check ordered photo indices against the full sort for every query, including duplicate codes, cutoff ties and undersized galleries. Report matrix bytes and relative median costs for selection alone and for scoring plus selection. Keep the experiment separate from production ranking pending a labeled field baseline.

### Repeat the comparison

From the checkout after [setup](../setup/install.md), run the [benchmark](../../tools/gallery_scaling.py). Allow at least 410 MB for the largest matrix plus process and scratch space. Omit `--index` and its path to run only the synthetic cases.

```shell
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python -m tools.gallery_scaling --index state/fridge/index/L-fp16.npz
```

Expect one JSON object per gallery. A mismatch raises an assertion identifying the query. Use the [selection tests](../../tests/test_gallery_scaling.py) to check the worker baseline and edge cases. The experiment starts with 16 candidates for five distinct codes, doubles the search width when photos repeat and falls back to the full sort on ties in the prefix or across its boundary.

### Results

At `8a5bac5` on Linux x64 with a Ryzen 7 3700X and NumPy 2.2.6, both methods returned identical ordered reference indices. The local queries used rows of the index. Synthetic queries and references used normalized random vectors with seed 14 and four references per SKU. Each run alternated method order, discarded one warm-up and measured 41 queries per gallery. The table gives the median across three runs of full-sort median cost divided by partial-selection median cost. Values above 1 favor partial selection.

| Photos | Distinct SKUs | Matrix MB | Selection | Scoring and selection |
| ---: | ---: | ---: | ---: | ---: |
| 369 | 369 | 1.51 | 0.50× | 0.78× |
| 1,000 | 250 | 4.10 | 0.90× | 0.97× |
| 10,000 | 2,500 | 40.96 | 2.00× | 1.06× |
| 100,000 | 25,000 | 409.60 | 6.55× | 1.12× |

Keep full sorting in the worker. Partial selection took about twice as long for selection on the current index. At 100,000 photos it accelerated selection by 6.55×, but both methods still scored every reference. The combined speedup fell to 1.12×. This measurement excludes model execution, metadata lookup and inventory processing. It establishes ranking equivalence on the tested inputs. Recognition quality still needs independent labels.

The unit suite, replay and live simulation passed. Two NVDEC probes and a GStreamer check skipped locally. Neither decoder participates in the CPU ranking comparison.

## FROST-0015

**Profile resource use and cost**

Profile per-stage throughput, queues, peak VRAM, sustained RAM, storage and energy. Compare local inference, Triton and AKS at equivalent outputs. Use real-time replay for post-close latency and accelerated replay for throughput and cost. Include startup, idle and scale-down in actual per-suite billing.

## FROST-0016

**Validate 4K60 capture and Jetson execution**

Verify sustained 4K60 capture, decode and sampled recognition separately on target hardware. Test Jetson GPU execution directly. Measure each model's contribution before adding TensorRT, training a specialized detector or removing stages.
