# Single-camera inventory prototype

Run commands from this project directory. Follow the [setup guide](../SETUP.md) first. Use a separate storage ID per camera setup. The default live device is /dev/video0, which was absent during testing. Set source in a private copy of inventory.yaml to an RTSP URL, V4L2 device, CSI sensor or local video file. Do not commit secrets.

```bash
cp inventory.yaml kitchen.local.yaml
./inventory replay /absolute/path/session.mp4 --simulate-door --config kitchen.local.yaml
./inventory list --config kitchen.local.yaml
./inventory list --pending --config kitchen.local.yaml
./inventory list --unknown --config kitchen.local.yaml
./inventory explain ITEM_ID --config kitchen.local.yaml
./inventory name ITEM_ID "Leftover pasta" --config kitchen.local.yaml
```

Replay treats one file as a complete open/close session. Use **one** running service per storage for live capture. In one terminal run the first command below, then issue the remaining commands from another.

```bash
./inventory start --config kitchen.local.yaml
./inventory door open --config kitchen.local.yaml
./inventory list --provisional --config kitchen.local.yaml
./inventory door close --config kitchen.local.yaml
./inventory nodes status --config kitchen.local.yaml
./inventory history --config kitchen.local.yaml
./inventory list --recently-removed --config kitchen.local.yaml
```

All inputs use an FFmpeg RTSP/TCP receiver. Keep loopback TCP available for replay, V4L2 and CSI. FROST copies the first video stream of whole H.264 and HEVC recordings at source pace. It drops unsupported HEVC Dolby Vision RPU metadata while preserving the base picture. RTSP loses the container display matrix, so the sampler rotates selected images and the receiver rotates the live inset. Custom samplers can read the counterclockwise rotation in degrees from `replay.json` beside the recording. Trimmed intervals, other codecs and non-quarter-turn rotations use software H.264 with rotation applied before publishing.

Direct replay keeps a single growing Matroska file to preserve references across open GOPs. The built-in fixed sampler and adaptive sampler with `follow_segments` enabled process the stream during playback. Adaptive sealed-only mode waits for the whole direct recording. Manually closing the door can intentionally end a simulated camera early. For complete direct replays, FROST checks received packet count against source frame count when the container supplies it.

The service saves compressed segments while open. Network inputs use stream copy, so select 4K60 at the source. V4L2 requests 3840×2160 at 60 Hz with NVENC. The recording boundary depends on camera startup and keyframes. The general and `Legacy_00` profiles sample about four frames per second. The same consumer follows network cameras, local camera publishers and prerecorded RTSP replays. Allow disk headroom for queued video and sampled JPEG frames.

### Incremental processing

- `user.capture.segment_seconds` (or `FROST_SEGMENT_SECONDS`) sets the segment target in whole seconds from 1 through 60. The default is 1. FFmpeg splits on keyframes. An external camera with a long GOP can delay the first inference. The sampler leaves the active file alone until another segment appears or capture validates the last one.
- The sampler decodes one batch ahead while recognition runs. It keeps its time base, motion history and sharpness candidates across boundaries. Each new retained frame goes through quality and interaction checks. The selector reevaluates the small frame metadata records. A Triton detector can prepare the opening crop while waiting for a second stable view. Single-view candidates do not confirm inventory.
- Unchanged groups reuse recognition evidence. Changed view sets replace their provisional results. Spatial reconciliation uses the accumulated observations and the last committed inventory. A stationary interval can keep its final view pending until motion or close. Short sessions may finish recording before a provisional update is ready.
- `settings.incremental: false` or `FROST_INCREMENTAL=false` waits until close and analyzes the recording in one pass. Replacements for sample, quality, select, hands, arms or pose automatically use that compatibility mode. The old `preview_seconds` setting no longer schedules repeated passes. Changing `settings.streaming` controls the Triton stage queues independently.
- The built-in sampler accepts an ordered segment cursor and final flag. A lost sampler rejects a nonzero cursor. Retry starts from the retained recording with fresh session state.

Final snapshots are committed in time order. A failed session blocks later commits and its provisional snapshot is withdrawn. Network socket operations time out after ten seconds. Stop the service between sessions before running `./inventory retry`. For failed, unrecoverable captures use `./inventory skip EXACT_JOB_ID`. Skipping retains files for diagnosis. Check the job folder and node logs under state/STORAGE. Do not delete an active job. Successful live and replay sessions remove temporary video. Source files supplied for replay are never removed. Crops and observations persist locally. Protect this directory as personal data.

## Logging

Set `development.log_level` in `config.yaml` and restart running services. The setting applies to the CLI, live capture, inference workers and both web apps.

| Level | FROST diagnostics |
| --- | --- |
| `debug` | All messages, including HTTP polling, segment cursors, view selection, worker lifetimes, request IDs, backend timings and Triton tensor shapes |
| `dev` (default) | Session progress, inventory summaries, worker retries, web startup, HTTP writes and errors |
| `release` | Failures and important warnings such as CUDA fallback or a camera mode mismatch |

The CLI flag takes priority over `FROST_LOG_LEVEL`, then YAML. A command-line override also applies to child processes. These examples leave the file unchanged.

```sh
./inventory start --log-level debug 2>session.log
FROST_LOG_LEVEL=release .venv/bin/python -m inv.web
```

Diagnostics go to stderr. CLI results stay on stdout. Dashboard replay logs go to the run’s `run.log`, and worker output goes to `nodes/<node>.log`. Levels do not disable metrics, dashboard events, error files or third-party diagnostics.

In Python, use the same levels for individual messages. Avoid logging raw camera URLs, images, credentials or request bodies.

```python
from inv.log import DEBUG, DEV, RELEASE, log

log(DEBUG, "Received a complete segment")
log(DEV, "Starting replay")
log(RELEASE, "Capture failed")
```

## Processing profiles

The master file is `config.yaml` at the repository root. The installer preserves an existing file. The fallback and preset template is [config.example.yaml](../config.example.yaml). Both the local file and its backups are ignored by Git.

Only `./inventory profile NAME` replaces the master. It accepts a registered name and validates the replacement before installing it atomically. A byte-for-byte match with a generated preset or registered source YAML skips the backup. A comment-only edit counts as a change. Modified files are saved as `YYYYMMDDTHHMMSS.ffffffZ_config.yaml.bkp` in UTC. Restore one by copying it over `config.yaml`. Use `./inventory profile NAME --no-backup-profile` to discard edits intentionally.

For ordinary CLI runs, a named `--profile` takes priority over `FROST_PROFILE`, then the master’s `profile`. The master’s explicit overrides still apply. An explicit `--config` or standalone profile path supplies a separate configuration for that invocation. Individual exported options override matching YAML fields. None of these temporary choices writes to disk as configuration.

The web process reads `user.web` and `development.web` on startup. Development runs select the Triton preset with shared pipeline overrides. For their catalog, `FROST_GALLERY` wins over `development.gallery`, then the shared gallery. Leave `development.trace_dir` commented unless you intend to retain CLI images and event logs. Dashboard jobs choose their own trace directory.

`./inventory profiles` lists processing presets. These are independent of the hardware profile passed to install.sh. Run the installer again after upgrading to install PyAV for adaptive decoding.

```sh
./inventory replay clip.mov --profile fast
./inventory start --profile Legacy_00
./inventory benchmark --profile fast --config site.local.yaml --scenario cases.local.yaml
./inventory start --config custom.local.yaml
```

Use an unused storage ID when comparing presets. Set `settings.gallery` to the same index in each test. The CLI accepts a full unregistered YAML path via either option. For a partial file, specify the base with `--profile` or a top-level `profile` key in the file. Choose one location. Mappings merge recursively and explicit settings, lists and commands replace inherited values. Passing an entire old configuration as overrides can replace most of a preset. Relative paths resolve from the repository root.

### Adaptive video decoding

The x64 Triton profile defaults to `settings.decoder: auto`. Other profiles and ARM64 default to `cpu`. Reinstall the x64 dependencies after upgrading to get PyAV 19.1.0. You can change the decoder in the dev GUI, in YAML or temporarily with `FROST_DECODER`.

- `auto` tries NVIDIA NVDEC for adaptive sampling. If hardware decoding fails, the sampler warns, resumes on CPU at the same frame and stays on CPU for the session.
- `nvdec` requires adaptive sampling and CUDA video surfaces. Use this for GPU validation. A hardware decoding failure stops the run.
- `cpu` avoids the sampler's GPU memory allocation. Fixed sampling always uses OpenCV on CPU.

Both live and replayed RTSP segments use this setting. The sampler only downloads full frames for probes and the closing check unless GPU quality checks are active. This setting leaves file replay publishing and the camera preview unchanged. Check the Decoding row during a run to confirm which backend processed the latest batch.

### Processing open recordings

The x64 Triton profile enables `settings.follow_segments` for adaptive sampling. FFmpeg writes short Matroska clusters for both local replay and live RTSP. The sampler reads available clusters while FFmpeg records. A temporary end of file makes it wait for more bytes. A new segment or a successful capture check seals the previous file. The inventory writer requires successful capture before finalizing.

The sampler can send the detector a likely middle view before a stable interval ends. If a sharper frame wins or a hand interrupts the interval, only views selected by the normal quality and activity checks can enter tracking. Expect additional sampling and detection requests in the dev GUI. Decoder elapsed time can include waiting for incoming packets.

The hands worker can share one decoded closing frame with other local workers through a read-only mapping. The temporary file is capped at 32 MiB and removed with session frames. The original JPEG remains available to custom nodes. Set `FROST_FOLLOW_SEGMENTS=false` to read sealed segments only and disable these early middle views and the closing frame cache. For adaptive sampling, `FROST_MOTION_WINDOW` sets the time window for retaining sharp motion frames. It defaults to 0.2 seconds with hands enabled and 0.45 otherwise.

### GPU quality checks and sampling slots

On x64 Triton, `settings.gpu_probes` defaults to true. With NVDEC and 3840×2160 or 2160×3840 NV12 or P010, the sampler uses the decoder’s CUDA context to resize luma, calculate Laplacian and Sobel statistics, and build the motion signature. The CPU applies thresholds, compares signatures and picks winners in timestamp order. Only selected frames and speculative candidates need a full frame download. Other formats use OpenCV. If CUDA quality initialization fails, the sampler logs a warning and uses OpenCV for the session. Set `FROST_GPU_PROBES=false` to keep NVDEC and use CPU quality checks.

The x64 CUDA environment includes the NVRTC compiler. No system toolkit changes are required. To check the installed decoder and CUDA kernels against OpenCV on synthetic 4K landscape and portrait video, run `FROST_TEST_NVDEC=1 PYTHONPATH=tests .venv/bin/python -m unittest test_gpu_probe`.

Use `settings.sample_slots` or `FROST_SAMPLE_SLOTS` to control adaptive frame saving. The x64 Triton profile uses two workers by default. Other profiles write inline by default (zero). Values from one to four bound the number of background workers downloading selected frames, converting color and writing JPEGs. More workers can increase memory use. Each segment waits for its outstanding writes before publishing paths. An error in any writer fails the batch.

### Adaptive sampling

The fast profile decodes every video packet and probes brightness at approximately `probe_hz` using frame timestamps. It also examines the final frame. The sampler measures Laplacian variance and the ratio of edge strength to gradient energy at up to 640 pixels on the longer side. It discards underexposed, overexposed and soft probes before full-resolution color conversion or JPEG output. `min_edge` and `min_detail` are minimum scores. Increase them to reject more blur. They are camera-dependent heuristics. A textureless shelf may fail both checks. A rejected final probe prevents committing changes based on earlier clear views.

The sampler compares small brightness images across approximately 250 ms. During motion it retains a sharp representative per roughly 450 ms for hand checks. During stable intervals it ranks opening, middle and closing candidates by edge detail. Two views must be separated by at least 220 ms for confirmation. Only selected stable frames contribute detections to the inventory. A barcode visible exclusively during motion can still be missed. The original timestamps remain on retained frames. A dropped interval splits adjacent groups. Benchmark rows report probes, rejections for quality or light, retained frames, and selected detection views.

Fast uses motion and hands, OCR and unsegmented product boxes. On x64, the loader applies each file's `x64_settings` over its `settings` before merging user overrides. The general, fast and triton profiles default to CPU PP-OCRv6 Small and `background_min_text: 6`. For local general and fast profiles, use `FROST_OCR_BACKEND=auto` to follow the main device setting. To use adaptive sampling with the `Legacy_00` profile's learned blur classifier and full set of models, set `profile: Legacy_00` and override `settings.sampling` with `adaptive`. The learned blur check runs on the retained frames. Use `sampling: fixed` and `sample_hz` for periodic sampling.

### Model lifetime

Fast preloads the detector, Marqo and OCR in their own processes. Loading can overlap recording. A live service or a single multi-session benchmark keeps workers warm across door cycles. Separate replay commands start cold. The benchmark reports setup, capture and post-close analysis separately. Setup covers worker handshakes. Model initialization can continue during capture or the first request. Compare total elapsed time as well as post-close latency.

Set `settings.keep_warm: []` to release GPU workers after each stage on memory-constrained devices. Set `settings.preload: false` for lazy initialization. A custom worker keeps its existing message contract and is never sent a model preload request.

## Decisions

Stable, adequately lit views establish an empty, occupied or uncertain baseline. An unclear final view suppresses changes. Tracking uses SAM 2.1 box-prompted segmentation on selected frames and geometric and appearance matching within stable intervals. This is sparse tracking. The classifier uses at most five views per track. The default path uses ZXing, Marqo L FP16, then PP-OCRv5 Server on low similarity or a close top-two margin. Mobile and mixed INT8 are configuration alternatives. Evidence scores are heuristics. No generative model participates.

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

## Worker protocol

The supervisor sends UTF-8 JSON version 1 over local ZeroMQ IPC. Each worker handles one request at a time. Independent workers run concurrently, and each REQ socket stays on its owning thread. The worker binds a REP socket on the last command-line argument. The supervisor connects a REQ socket and sends `{"op":"describe"}`. Reply with the matching manifest from `./inventory contracts`. For each request return a new envelope with output schema NODE.output, a new id, parent set to request id, the same session, camera, storage and correlation, producer, model, timestamp and validated payload. Errors return an object with an error string. Frame references are workspace-local paths valid for the processing pass. Coordinates are original image pixels in left, top, right, bottom order. Time within a video is in seconds. Envelope timestamps use Unix seconds.

Triton crop requests use the optional `crops` array of local paths. The supervisor leaves the normal track inputs empty for these requests. Barcode and OCR return one `codes` or `texts` list per path, in order. The visual node returns empty `matches` and one `vectors` entry per crop, encoded as base64 little-endian FP32. Its subsequent ranking request includes the selected vectors keyed by crop path alongside the tracks and decoded codes. This keeps history and catalog lookup after barcode resolution. The original version 1 manifests remain supported for track-based workers.

Override nodes.NAME.command with an argv array. See tests/sim.yaml and tests/detector.py. The topology is fixed for this prototype. Use `./inventory invoke NAME payload.json` to exercise an isolated worker. Preflight checks replacement contracts. Worker exits and timeouts retry once. GPU workers release their models after each stage unless configured to stay warm. Use `./inventory nodes restart NAME` during execution to interrupt a built-in worker and exercise recovery. The capture service, queue scheduler and CLI are control-plane processes and use local files and SQLite. No remote service is needed.

## Reproduction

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
