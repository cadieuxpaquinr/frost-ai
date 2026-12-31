---
type: runbook
title: "Replay and evaluation"
description: "Run repeatable scenarios and interpret validation results."
---

# Replay and evaluation

Use the [field validation plan](field.md) to evaluate real recordings. Check the [limits of SKU counting](../issues/frost-0004-inventory-evaluation.md) before interpreting results.

Run `bash tests/replay.sh` for an isolated five-session deterministic test. The fixture replaces detection and visual retrieval and does not measure recognition accuracy. For real timed scenarios use `./inventory benchmark --scenario tests/scenario.yaml --config tests/sim.yaml` with source paths and times adjusted for the desired input. Use a real model config instead of tests/sim.yaml when evaluating real imagery. Expected SKU counts are optional and codes must be quoted. Scenario runs update their configured inventory.

To test a sequence of door cycles, start with an unused storage ID and set `settings.gallery` to an existing index. Keep each independent scenario in its own storage. Run `./inventory benchmark --config kitchen.local.yaml --scenario cases.local.yaml`. Paths are relative to the current working directory.

```yaml
sessions:
  - source: videos/first.mov
    expected_photos: [labels/milk.jpg, labels/milk.jpg]
  - source: videos/second.mov
    open: 2
    close: 11
    expected_photos: []
```

Omit times to use the entire clip. Times are seconds from the beginning. Each photo must decode to one distinct retail barcode. Repeat a path for multiple units. An empty list means zero expected packaged units. Omit expectations for unlabeled sessions. Reference barcodes are only used for evaluation. The report compares active units at close and separates missing, extra, recently removed and potentially hidden SKUs. The measured packet rate in `recording.json` covers the first segment. `door_seconds` measures the simulated open interval. Post-close begins at the source duration or requested close, or at publisher exit when playback ends sooner or duration is unavailable. `post_close_seconds` (also reported as `seconds`) includes any late publishing, validation, inventory work, readback and comparison. Add it to `door_seconds` for `total_seconds`. Setup is separate. `capture_seconds` measures actual publishing and receiver validation and can overlap post-close. Compare it with `recording.replay.seconds` to spot slow playback.

## Validation record for v0.7.0

- 11 unit and contract tests passed, including a failing worker restarted once and an alternate worker implementation.
- `bash tests/replay.sh` passed the sequence empty, one present, recently removed, recently removed, removed. The fixture uses a generated video and deterministic detection and retrieval adapters.
- `bash tests/live.sh` passed simulated open, provisional count, close, final count and cleanup with a file paced by FFmpeg. This does not test a hardware source.
- A GPU replay used 38 frames at 3840×2160, 60 FPS generated from one static fridge photograph, with full-frame and tiled detection. Two stable frames gave 37 tracks and 38 retained views. Four tracks were assigned SKU candidates, seven were unknown units and 26 stayed pending. These are unverified outputs, not a labeled accuracy result. The heavily compressed smaller replay stayed uncertain.
- The INT8 visual adapter returned five candidates for an isolated track. Indexing two reference images twice produced two references on both runs. Full Canadian indexing has not been executed.
- The installed ONNX Runtime reported convolution fallback warnings. The system prioritizes correctness over latency. Real reach sequences, camera disconnects, sustained 4K60 throughput, and SKU reconciliation across changing real scenes require field validation.
