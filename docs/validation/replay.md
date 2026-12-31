---
type: runbook
title: "Replay and evaluation"
description: "Run repeatable scenarios and interpret validation results."
---

# Replay and evaluation

Use the [field validation plan](field.md) to evaluate real recordings. Check the [limits of SKU counting](../issues/frost-0004-inventory-evaluation.md) before interpreting results.

## Check the replay pipeline

Run `bash tests/replay.sh` from the repository root. The [fixture](../../tests/sim.yaml) substitutes detection and visual retrieval workers. The [script](../../tests/replay.sh) checks five snapshots in isolated storage. Expect an empty inventory, one `present` unit, two `recently_removed` snapshots and a final `removed` unit.

## Evaluate recordings

A benchmark updates the configured inventory. Use a separate storage ID per independent scenario so earlier observations cannot affect later tests. Keep linked door cycles in the same scenario.

1. Prepare `kitchen.local.yaml` with the desired model profile, an unused storage ID and an existing gallery index under `settings.gallery`.
2. Save the following example as `cases.local.yaml`. Replace the video and label paths with your files. FROST resolves paths from the current working directory.

```yaml
sessions:
  - source: videos/first.mov
    expected_photos: [labels/milk.jpg, labels/milk.jpg]
  - source: videos/second.mov
    open: 2
    close: 11
    expected_photos: []
```

Omit `open` and `close` to replay the entire clip. Both fields use seconds from the start of the file. Each reference photo must yield one distinct retail barcode. Repeat a photo path for multiple units. An empty list means zero expected packaged units.

Alternatively, use `expected` with quoted SKU codes and counts. Add `expected_unknown_units` and `expected_pending_units` to either label format when needed. Both default to zero. For example, a shelf with only one confirmed unknown uses `expected: {}` and `expected_unknown_units: 1`. Use nonnegative integer counts. The runner checks every session before capture.

Omit all label fields for an unlabeled session. The report then contains observed counts without a correctness verdict. The [evaluator](../../inv/evaluation.py) keeps labels separate from inference.

Run the benchmark after checking the inputs.

```shell
./inventory benchmark --config kitchen.local.yaml --scenario cases.local.yaml
```

## Interpret the report

The [scenario runner](../../inv/scenario.py) reports one row per session. Use `intervention_free_success` for unattended replay. The fixture requires this result at each close.

| Field | Meaning |
| --- | --- |
| `counts`, `matched`, `missing`, `extra` | Confirmed SKU counts and comparisons against the known labels. |
| `physical_units`, `expected_physical_units` | Confirmed units including unknowns. Pending and recently removed units do not contribute. |
| `unknown_units`, `unexpected_unknown_units`, `missing_unknown_units` | Observed unknowns and the surplus or deficit against the label. |
| `exact_inventory` | All SKU counts, unknown counts and pending counts match. A review can still be open. |
| `intervention_free_success` | Exact inventory with an empty or occupied close, no pending units, no session or unit review flag and no manual correction in the snapshot. |

Read `needs_review` and `manual_correction` separately. A saved manual identity or removal marks a corrected snapshot even if the edit occurred earlier. Use `recently_removed` and `possibly_occluded` to investigate discrepancies.

For consecutive labeled sessions, `transitions` compares net `additions` and `removals` with `expected_additions` and `expected_removals`. Each contains SKU `counts` and `unknown_units`. Starting from the smaller of the previous observed and labeled counts, `stale_retained` counts units still reported above the new label. `false_removals` counts units missing despite continued label support. A gap in labels breaks the comparison. Net counts cannot reveal a swap between identical SKUs or prove which physical unit moved.

### Timing fields

| Field | Meaning |
| --- | --- |
| `setup_seconds` | Worker setup, recorded on the first row only. |
| `door_seconds` | Simulated open interval. Close follows the requested endpoint or source duration, or publisher exit if earlier or duration is unknown. |
| `post_close_seconds` | Time from close through late publishing, validation, inventory processing, readback and comparison. The legacy field `seconds` has the same value. |
| `total_seconds` | Sum of the door interval and post-close processing. Setup is separate. |
| `capture_seconds` | Publishing and receiver validation. This can overlap post-close work. Compare it with `recording.replay.seconds` to spot slow playback. |

The packet rate in `recording.json` covers the first segment.

## Check an AKS recommendation offline

The [AKS calibration code](https://github.com/cadieuxpaquinr/frost-ai/blob/35df059cf0eb6fe75b9c60a0f2586bc4e5e204ee/inv/azure.py) compares outputs across allocations. Two configurations can repeat the same mistake. To check an exported recommendation, install the [dependencies](../setup/install.md#2-install) and run the following from the repository root. Replace `results/azure/cheap.json` with the exported profile JSON. Supply five independent labels in `cases.local.yaml` in export order, by scenario number and then finalized session ID. The export has no clip identifiers, so verify the order before scoring.

```shell
.venv/bin/python - <<'PYTHON'
import json
from pathlib import Path
import yaml
from inv.evaluation import calibration_scores

profile = json.loads(Path("results/azure/cheap.json").read_text())
cases = yaml.safe_load(Path("cases.local.yaml").read_text())
rows = calibration_scores(profile["outputs"], cases["sessions"])
for index, row in enumerate(rows, 1):
    print(index, row)
if any(not r["exact_inventory"] or r["needs_review"] or r["pending_units"] for r in rows):
    raise SystemExit("Inspect mismatches, pending units and review flags")
PYTHON
```

Expect five rows. Check the first mismatch against its independent label. The export lacks correction records and closing status, so this check omits `intervention_free_success`. It also skips transitions because clips can belong to different inventories. See [FROST-0004](../issues/frost-0004-inventory-evaluation.md) for the synthetic check.

## Validation record for v0.7.0

- 11 unit and contract tests passed, including a failing worker restarted once and an alternate worker implementation.
- `bash tests/replay.sh` passed the sequence empty, one present, recently removed, recently removed, removed. The fixture uses a generated video and deterministic detection and retrieval adapters.
- `bash tests/live.sh` passed simulated open, provisional count, close, final count and cleanup with a file paced by FFmpeg. This does not test a hardware source.
- A GPU replay used 38 frames at 3840×2160, 60 FPS generated from one static fridge photograph, with full-frame and tiled detection. Two stable frames gave 37 tracks and 38 retained views. Four tracks were assigned SKU candidates, seven were unknown units and 26 stayed pending. These are unverified outputs, not a labeled accuracy result. The heavily compressed smaller replay stayed uncertain.
- The INT8 visual adapter returned five candidates for an isolated track. Indexing two reference images twice produced two references on both runs. Full Canadian indexing has not been executed.
- The installed ONNX Runtime reported convolution fallback warnings. Real reach sequences, camera disconnects, sustained 4K60 throughput, and SKU reconciliation across changing real scenes require field validation.
