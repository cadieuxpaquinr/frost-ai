---
type: reference
title: "Inventory recognition"
description: "Build the visual catalog and understand tracking and inventory decisions."
---

# Inventory recognition

See the [issue records](../issues/index.md) for identity and package evidence regression cases.

## Decisions

Stable, adequately lit views establish an empty, occupied or uncertain baseline. An unclear final view suppresses changes. Tracking uses SAM 2.1 box-prompted segmentation on selected frames and geometric and appearance matching within stable intervals. This is sparse tracking. The classifier uses at most five views per track. The default path uses ZXing, Marqo L FP16, then PP-OCRv5 Server on low similarity or a close top-two margin. Mobile and mixed INT8 are configuration alternatives. Evidence scores are heuristics. No generative model participates.

[Fusion](../../inv/nodes/fusion.py) compares catalog and OCR quantities in grams or millilitres. A decimal comma and a decimal point have the same meaning. For example, `0,75 kg` matches `750 g`. The size bonus also requires a matching brand and product word. A different size in the same dimension blocks visual acceptance if no size matches. A mass and a volume cannot corroborate or contradict each other. The evidence retains the original text.

Each confirmed instance contributes one unit. An unknown container can be named. Loose foods use detector categories. A reachable missing object or a disappearance with motion can enter recently_removed. It leaves the active count immediately. Two subsequent clear absences confirm removal. A matching item can restore an instance. A fully obstructed shelf, a mislabeled pack or a new camera position can still cause false changes. Clearance is judged at frame level.

The packaged profile samples four frames per second and selects up to three per stable interval. Partial arm detections require motion. The consolidation node suppresses nested detections of the same SKU, checks partial matches between consecutive intervals and looks for stationary texture outside blocking boxes in two closing views. This assumes a fixed camera. Opening occupancy is reported separately from closing status. For a clear occupied close, `possibly_occluded` lists earlier repeated SKU matches absent from the active or pending inventory whose last box is at least 85% covered by the union of confirmed closing boxes. This geometric clue cannot establish continued presence or count hidden duplicates. It never restores stock.

## Catalog

For a private catalog, put JPEG references in `gallery/` using `CODE.jpg` or `CODE-view.jpg`. Use a distinct view suffix for each photograph. Supply `gallery/metadata.json` with string codes and three strings per item in brand, name and quantity order. Use an empty string for any missing field. Keep leading zeros.

```json
{"0012345678901": ["Example", "Lait entier", "1 L"]}
```

For Canadian products, download the optional metadata and fetch a small batch of reference photos. Local metadata overrides the Canadian record for the same code. The fetcher skips existing files.

```bash
.venv/bin/python tools/assets.py --only canada
./inventory catalog fetch --folder gallery --limit 10
```

Build the index after adding references. Images without matching metadata are skipped.

```bash
./inventory catalog index --folder gallery --resume
```

Use the same `--config` for indexing and recognition. By default the index lives in `state/STORAGE/index`. Set `settings.gallery` to share an index between storage IDs. Build each precision separately. Cached vectors are keyed by image content, code and precision. Clear `features.db` when changing encoder weights. A limited index replaces the active index, so use a separate storage ID for trials.

### Recognition settings

These environment variables apply to all profiles and override the corresponding shared YAML settings. Restart running services after changing the environment. Explicit per-node settings override shared settings.

| Environment variable | Default | Effect |
|---|---|---|
| `FROST_GALLERY` | Storage index | Directory containing the precision-specific NPZ archive |
| `FROST_INVENTORY_BARCODE_FIRST` | true | Use stored metadata for a single confirmed barcode before catalog lookup |
| `FROST_CATALOG_CACHE` | true | Keep one gallery per visual worker until the file changes or the worker exits |
| `FROST_CATALOG_TOP_K` | 5 | Distinct global visual candidates available to OCR and fusion, minimum 2 |
| `FROST_HISTORY_BONUS` | 0.01 | Add 0 through 0.03 to ranking for a prior SKU with OCR name support and no size conflict. Zero disables the bonus |
| `FROST_ALWAYS_OCR` | true except general | Run OCR for every multi-candidate track. Standalone YAML defaults to false |
| `FROST_OCR_GAP` | 0.08 | In conditional mode, run OCR if the top two scores differ by less than this nonnegative value or the top score is below 0.72 |

Booleans accept true, false, 1 and 0. Each storage builds its SQLite `sku_history` table once from finalized snapshots and updates it on final commit. Only units marked present contribute. Removals retain prior metadata. Disable barcode reuse to prefer corrected catalog metadata. Turning off both history controls stops recognition from using history but preserves the index for later use.

The supervisor passes matching barcode metadata in the visual worker’s `config.sku_history` and matching candidate codes in the fusion worker’s `config.prior_skus`. Fusion records each candidate’s `history_bonus` separately from its original visual score and OCR bonus. The bonus can help meet the acceptance margin but cannot independently promote confidence to high.

### Spatial tracking

The optional `motion` worker uses forward and backward Lucas-Kanade flow on grayscale probes between stable groups. It records normalized displacements, corner counts and hand or arm overlap. Adaptive probes include frames rejected for recognition and are deleted with the job’s temporary frame directory. Fixed sampling uses the sampled frames. The `spatial` worker consumes observations after consolidation. Both use the normal worker protocol and can be replaced with `nodes.NAME.command`. Use `./inventory contracts` for required fields.

The supervisor stores the spatial worker’s annotated observations separately from its closing scene. Only the closing scene goes to final reconciliation. The persistent per-unit `id` equals `object_id` for tracked units. The normalized `bbox` contains left, top, right and bottom as fractions of the image. Historical snapshots retain previous boxes, crop paths, OCR, barcodes and optional compact appearance descriptors. A camera must stay fixed across sessions. Start a fresh storage ID if you move it.

`./inventory scene` lists non-removed units, including pending and recently removed units. Filter on `state` for active inventory. `visibility` is visible, partially_occluded, occluded or unobserved. `visible_fraction` is a rectangular coverage estimate. Blocker IDs appear in `occluded_by`. Use `./inventory explain ID` for the full record. A hidden item keeps its last observed box and session. A released location without a matching object can lead to recently_removed. A single camera cannot prove what happened behind an obstruction. No first-run inference is possible for a unit never observed.

A session records the transition to `removed`. The next session excludes that unit from its starting inventory, even when the closing view is unclear. Pending and recently removed units remain eligible for reconciliation. For an older ID, `./inventory explain ID` searches finalized snapshots newest first and applies identity corrections and manual removals. Existing snapshots remain intact. See [FROST-0002](../issues/frost-0002-snapshot-growth.md) for the storage checks.

#### When an unknown can inherit a SKU

For a visible unknown with at least two sightings, FROST compares the observation with each eligible prior unit. A conflicting barcode or a quantity conflict for that SKU blocks automatic restoration. A usable appearance descriptor must meet `settings.reid_similarity`. An orthogonal descriptor contradicts the match. Missing, empty, zero-norm or different-length descriptors leave the identity unresolved.

Tracking uses motion-adjusted overlap. Reconciliation respects a distinct spatial ID. Without a spatial assignment, restoration also requires box intersection over union of at least `0.60` and mean color signature difference of at most `30`. Disabling tracking can increase unresolved sightings because the visual worker can omit appearance descriptors.

If a replacement conflicts with a unit seen at opening, motion or a reach can move the prior unit to `recently_removed`. If the prior unit remains present at the same location, the replacement stays pending with `needs_review` and `review_reason` set to `identity`. The prior unit keeps its trusted appearance. Later corroboration can resolve the pending review. See [FROST-0001](../issues/frost-0001-sku-restoration.md) for the regression cases.

#### Tracking settings

| Variable | Default | Purpose |
|---|---:|---|
| `FROST_SPATIAL_TRACKING` | true | Enable persistent association and depth |
| `FROST_OPTICAL_FLOW` | true | Follow features through intervening motion |
| `FROST_PROBE_HZ` | 12 | Adaptive probe rate in Hz |
| `FROST_FLOW_MIN_MOTION` | 0.08 | Minimum displacement along either normalized axis |
| `FROST_OCCLUSION_TRACKING` | true | Allow inferred hidden units in the closing scene |
| `FROST_OCCLUSION_ENTRY` | 0.30 | Minimum overlap for an intermediate loss supported by movement and interaction or an existing occlusion |
| `FROST_OCCLUSION_MIN` | 0.80 | Minimum final area covered by confirmed foreground boxes |
| `FROST_REID_SIMILARITY` | 0.94 | Minimum appearance cosine for restoring an unknown overlapping track |
| `FROST_REUSE_RECOGNITION` | true | Reuse strong stationary embeddings on the next streamed group only. Catalog search and OCR policy still apply |
| `FROST_REUSE_DELTA` | 3 | Maximum mean 6×6 color fingerprint difference for reuse |
| `FROST_CONFIRMATION_SESSIONS` | 2 | Subsequent clear misses needed to finalize a removal |

The Hungarian assignment considers SKU, predicted box overlap and appearance. Different known SKUs cannot match. For indistinguishable units, individual identity through a complete obstruction remains uncertain. Depth is relative and may change on each observation. For debugging, turn off recognition reuse independently of tracking.
