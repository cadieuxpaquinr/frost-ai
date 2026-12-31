---
type: runbook
title: "Native Triton on Linux x64"
description: "Deploy local Triton models and tune inference concurrency."
---

# Native Triton on Linux x64

The [Triton profile](../../profiles/triton.yaml) runs Grounding DINO Tiny with FP16 autocast and Marqo L in FP16 on a shared NVIDIA Triton server. Local clients send binary arrays over HTTP. Triton manages model weights and the CUDA runtime for inference.

On x64, FROST runs PP-OCRv6 Small on the CPU by default. Install the weights with `.venv/bin/python -m tools.assets --only ocr`. See [OCR settings](#choose-an-ocr-reader) for worker counts and overrides.

FROST also handles adaptive sampling, motion and hand detection, tracking, barcode scanning, image transforms, text decoding and inventory reconciliation locally.

## Use an existing installation

After upgrading, run `./install.sh` from the repository root to install the x64 dependencies. You manage the native server separately from the inventory CLI. The [WSL launcher](../../deploy/start-frost.sh) binds the server to loopback.

Check readiness and list the loaded models before starting a second server. A healthy server returns HTTP success for the first request. Check the second response for the selected detector and `frost_marqo`.

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18000/v2/health/ready
curl --noproxy '*' -fsS -X POST http://127.0.0.1:18000/v2/repository/index
```

On the native WSL installation, run `./deploy/start-frost.sh` from the project root when the service is stopped. For a single CLI invocation use `./inventory hardware --profile triton`. For a whole shell session, copy the example once, edit the local environment file and load it.

```bash
cp -n triton.env.example frost.local.env
source frost.local.env
./inventory hardware
./inventory replay /absolute/path/door.mov
./inventory list
```

Use `./inventory start` for the live service. Restart the FROST process after changing its environment. An explicit CLI profile or config file takes precedence over `FROST_PROFILE`. For a partial file pass `--profile triton --config site.local.yaml` or include `profile: triton` in the file.

| Environment variable | Default or purpose |
|---|---|
| FROST_PROFILE | Set to `triton` to opt in |
| FROST_TRITON_URL | `http://127.0.0.1:18000`. Loopback only |
| FROST_TRITON_TIMEOUT | 30 seconds for connection and network operations |
| FROST_TRITON_DETECT | `frost_ground_fp16` by default, `frost_ground` for FP32 |
| FROST_TRITON_VISUAL | `frost_marqo` |
| FROST_TRITON_OCR_DET | `frost_ocr_det` |
| FROST_TRITON_OCR_REC | `frost_ocr_rec` |
| FROST_TRITON_CHARACTERS | UTF-8 JSON alphabet from the recognition model, under `~/nvidia/models/<recognizer>/1/characters.json` |
| FROST_SOURCE, FROST_CAMERA | Optional live source and camera ID |
| FROST_STATE, FROST_STORAGE | Optional state directory and inventory ID |
| FROST_GALLERY | Optional directory containing the Marqo `L-fp16.npz` index |

The site variables override the corresponding fields on this profile only. Keep separate test storage IDs and point them at the same gallery. The catalog index command uses the shared vision model. Rebuild the index with fresh cache and storage when changing embedding weights. An alternative model must implement the same input, output, preprocessing and label semantics. Preflight checks readiness, tensor contracts, GPU placement and the OCR alphabet file. Inference failures propagate to the job queue without a local GPU fallback.

## Limit client and server memory

The x64 `triton` profile enables balanced client memory settings by default. Set `FROST_LOW_MEMORY=false` or `settings.low_memory: false` to disable the client limits.

- File replay uses six FFmpeg decoder threads and four filter threads to bound full-resolution buffers. Live RTSP input skips this publisher.
- Adaptive sampling with software decoding uses four decoder threads. With [NVDEC](../operation/profiles.md#adaptive-video-decoding), the built-in sampler opens a separate CUDA context for video decoding. Inference weights stay on Triton. Built-in workers on glibc default to a 2 MiB mmap threshold so large temporary allocations can be returned to the OS. An explicit `MALLOC_MMAP_THRESHOLD_` takes precedence. Custom node commands keep their own allocator settings.
- Resolution, frame selection rules, model precision and inference slots stay unchanged. Measure wall time and compare final SKU quantities on the target device.

The [WSL launcher](../../deploy/start-frost.sh) links only the selected detector and `frost_marqo` from `~/nvidia/models` into `~/nvidia/run/frost-models-<detector>`. It preserves the original model repository. The following values apply to the native Triton process only, independently of the FROST switch.

| Server setting | Default value |
|---|---|
| `--pinned-memory-pool-byte-size` | `16777216` |
| `--cuda-memory-pool-byte-size` | `0:16777216` |
| `MALLOC_ARENA_MAX` | `2` |
| `MALLOC_MMAP_THRESHOLD_` | `262144` |

The script expects the native x64 CUDA 13.2 layout under `~/nvidia/native` and uses the installation’s PID file, lock and log. Coordinate restarts with other clients. Once idle, use `~/nvidia/stop.sh`, then run `./deploy/start-frost.sh` in tmux. Use `~/nvidia/start.sh` after stopping the service to restore the full repository if other applications require it. The probe and GPU OCR models are unavailable on the minimal server. For other installations, configure the same two models, memory limits and loopback binding in your own launcher.

For sizing, sample the process tree and server together using proportional set size (PSS). On a discrete GPU, measure device memory above the idle level without Triton at the same timestamps. Take the peak of the combined samples. On a unified-memory device measure actual system memory pressure directly to avoid counting shared pages twice.

## Switch detector precision

Both graphs accept FP32 images and return FP32 predictions. The default graph uses FP16 internally for eligible operations. Triton runs three warm-up requests before reporting readiness so the first inventory frame uses the optimized graph. Keep `settings.precision` on `auto` for Triton.

If upgrading an FP32 installation, stage only the new detector on an idle GPU. Use a fresh export directory and keep the existing FP32 model for rollback.

```bash
.venv/bin/python -m tools.export_triton --ground-only state/dino-export
cp -aT --no-clobber state/dino-export/frost_ground_fp16 ~/nvidia/models/frost_ground_fp16
```

The master file and the launcher default to `frost_ground_fp16`. To use FP32, put this setting under the existing `development` section of `config.yaml`.

```yaml
development:
  triton:
    detect: frost_ground
```

Alternatively, export `FROST_TRITON_DETECT=frost_ground` in both the launcher's and the client's environment. Remove the override to restore FP16. To generate the FP32 graph from scratch, pass `--ground-precision fp32` to the exporter.

Run the launcher from the FROST checkout or symlink it there so it can read the project configuration with the project virtual environment. After coordinating with clients, restart minimal Triton in tmux and restart FROST. Confirm the detector name with `./inventory hardware --profile triton`. A server already hosting both models only needs a client restart.

## Model contracts

| Role | Native backend | Contract |
|---|---|---|
| Grounding DINO | LibTorch | FP32 input 1×3×1333×750, output 1×900×18 with four normalized box coordinates and 14 token probabilities |
| Marqo L | LibTorch | FP16 input N×3×256×256, FP32 normalized N×1024 embeddings, batch limit 4 |
| PP-OCRv5 Mobile detection | ONNX Runtime | Dynamic FP32 image tensor, one probability map per image |
| PP-OCRv5 Latin recognition | ONNX Runtime | Dynamic FP32 text lines, 504 classes per position |

The detector uses the packaged prompt and a fixed portrait canvas. Other aspect ratios are padded and mapped back to original coordinates. Check accuracy again for wide cameras. The export targets logical CUDA device 0. CPU tracing of this detector can bake CPU operations into the graph. Marqo is traced on CPU in half precision. OCR uses the existing ONNX assets. The [native ONNX backend's cuDNN setting](https://github.com/triton-inference-server/onnxruntime_backend/blob/r26.05/src/onnxruntime.cc#L762-L793) is set to 2 for changing text sizes. This improved post-close times on variable-sized fridge crops. Fixed-size synthetic OCR requests were slower with this setting, so benchmark workloads that reuse one shape separately.

## Stage a fresh deployment

Only server operators need this step. Download and verify the assets first. Check free VRAM with `nvidia-smi`. Run the exporter on an idle GPU in the project's Python environment. It loads source weights for comparison and requires a new output directory.

```bash
.venv/bin/python -m tools.export_triton state/triton-export
```

The default export contains two vision models. Add `--include-ocr` only for an installation that also serves PP-OCRv5 Mobile. Review the exported directories and the [model licenses](../reference/third-party-notices.md). Copy only new model directories into the operator's model repository. Preserve existing models, configuration and version directories. The native launcher loads the repository at startup. Coordinate any restart with other clients. For this installation use its own stop and start scripts in tmux. Do not add its dependency paths to the application's environment.

Each FROST model has one instance on GPU 0. Independent clients use the same instance. Marqo can combine concurrent requests. If adding instances of a stateless LibTorch model, enable `ENABLE_WEIGHT_SHARING` and measure the change. A single instance needs no inter-instance sharing switch.

## Validate

```bash
./inventory hardware --profile triton
.venv/bin/python -m tools.benchmark_triton --clients 4 --requests 10 >state/triton-results.json
```

The benchmark and slot sweep follow the Triton profile. Use `--reader` only to include an explicitly deployed GPU reader. The benchmark starts independent processes and warms each model once per process. Timed requests include HTTP transmission and CPU client conversion. It checks repeated output consistency and collects latency percentiles, throughput, server counter changes and sampled whole-GPU memory. Run without other clients for isolated counters. Compare a labeled scenario with `fast` using a separate inventory. The benchmark alone cannot establish product accuracy.

## Concurrent inference

The x64 Triton profile reads RTSP segments as FFmpeg writes them. Set `FROST_FOLLOW_SEGMENTS=false` to wait for sealed segments. The sampler, quality checks, hand analysis and stable-view selection feed the detector queue. Each detector slot owns a CPU client. Tracking links detections in timestamp order across the views of a stable interval.

ZXing, Marqo and unconditional OCR have independent queues. With eager processing, all three can start on the first frame while DINO detects products in later views. Tracking decides which additional crops to process. By default, the three readers start together on the tracker's selected crops. This reduces duplicate work when several views look alike.

Barcode matches still take precedence. Marqo embeds full and inset crops concurrently. Only selected views contribute to ranking and fusion. When `always_ocr` is false, OCR waits for the shortlist to decide which products need text. A single writer publishes provisional snapshots in order. Finalization waits for outstanding results, and a failed branch prevents a final commit. The dev GUI shows client requests, which can overlap while Triton schedules GPU execution.

Set `FROST_PARALLEL_CROPS=false` to restore the previous sequential recognition path. Replacing tracking, barcode, visual, OCR or fusion with a custom command also uses the original track-based path.

| Environment override | YAML under settings | Default |
|---|---|---:|
| FROST_PARALLEL_CROPS | parallel_crops | true |
| FROST_EAGER_CROPS | eager_crops | false |
| FROST_TRITON_DETECT_SLOTS | slots.detect | 2 |
| FROST_TRITON_VISUAL_SLOTS | slots.visual | 8 |
| FROST_TRITON_OCR_DET_SLOTS | slots.ocr_det | 3 |
| FROST_TRITON_OCR_REC_SLOTS | slots.ocr_rec | 2 |
| FROST_TRITON_QUEUE_DEPTH | queue_depth | 8 |

Slots limit simultaneous client requests per pipeline. Each queue also admits up to the configured number of waiting jobs. Full queues block producers and preserve selected frames. Slot counts and queue depth must be positive integers. A server with one instance may serialize requests or batch them. Higher client concurrency can increase latency and memory use.

Replacement nodes must support per-frame detection and cropping, then per-interval recognition with independent tracks. For nodes requiring an entire session in one message, set both `settings.streaming` and `settings.incremental` to `false`. Set all four slot counts to one as well to serialize model calls. Local profiles also consume closed segments incrementally.

### Repeat the slot sweep

Use a quiet server and representative JPEG frames and product crops with readable text. Run from the repository root with the site environment loaded.

```bash
.venv/bin/python -m tools.tune_triton --frames /path/to/frames --crops /path/to/crops \
  --slots 1 2 3 4 6 8 --rounds 2 > state/slots.jsonl
```

Use `--roles visual` to isolate Marqo, for example. Each sweep warms up, then alternates ascending and descending slot counts across rounds. Requests reuse preprocessed tensors. Compare total requests divided by total seconds at each count and check p95 latency. Execution counters include other clients. Verify choices with complete RTSP scenarios because decoding, selection, image preparation and competing models affect the result. Node metrics include monotonic start times and durations, which overlap and cannot be summed for elapsed time.

For an offline summary, run `.venv/bin/python -m tools.tune_triton --summarize state/slots.jsonl`. Pass multiple files to pool comparable sweeps on the same server. The summary reports the fastest tested count and recommends the smallest count within 2.5% of its throughput. If throughput is still rising at the largest count, extend the sweep before deciding.

## Choose an OCR reader

The Triton profile keeps detection and Marqo on the server. Select the OCR reader and backend independently, then restart the FROST process. Switching between already deployed readers requires no Triton restart.

| `FROST_OCR_READER` | Detector | Recognizer | Supported OCR backends |
|---|---|---|---|
| `mobile` | PP-OCRv5 Mobile | PP-OCRv5 Latin Mobile | triton, cpu |
| `server` | PP-OCRv5 Server | PP-OCRv5 Server | cpu |
| `v6-tiny` | PP-OCRv6 Tiny | PP-OCRv6 Tiny | triton, cpu |
| `v6-small` (x64 default) | PP-OCRv6 Small | PP-OCRv6 Small | triton, cpu |
| `v6-medium` | PP-OCRv6 Medium | PP-OCRv6 Medium | triton, cpu |
| `v6-tiny-latin` | PP-OCRv6 Tiny | PP-OCRv5 Latin Mobile | triton, cpu |

For example, run the small reader on a server with its models installed.

```bash
export FROST_OCR_READER=v6-small
export FROST_OCR_BACKEND=triton
./inventory hardware --profile triton
```

To free up GPU compute for detection and Marqo, use local CPU OCR.

```bash
.venv/bin/python -m tools.assets --only ocr
export FROST_OCR_READER=v6-tiny
export FROST_OCR_BACKEND=cpu
export FROST_OCR_WORKERS=4
export FROST_OCR_THREADS=3
./inventory hardware --profile triton
```

Equivalent YAML keys under `settings` are `reader`, `ocr_backend`, `ocr_workers` and `ocr_threads`. The [x64 Triton profile](../../profiles/triton.yaml) defaults to four CPU OCR workers with three ONNX Runtime threads per worker. Reduce concurrency if the CPU is saturated or memory is limited. Explicit environment values take priority. With no backend specified, `mobile` uses Triton and alternative readers use CPU. A failed Triton request propagates to the job queue. CPU OCR has one private engine per worker and uses the same bounded queue depth. Its worker count replaces both OCR request limits. Idle weights can stay resident on the server when using CPU OCR. On x64 the local general and fast presets also use CPU OCR by default.

### Deploy PP-OCRv6 on the native server

Use a separate export environment or install the optional exporter dependencies into the project virtual environment. Only the operator needs ONNX graph tooling.

```bash
uv pip install --python .venv/bin/python -r requirements/ocr-export.txt
.venv/bin/python -m tools.assets --only ocr
.venv/bin/python -m tools.export_ocr state/v6-export --sizes tiny small medium
```

Choose only the sizes you need. Each size adds two directories named `frost_ocr_v6_<size>_det` and `frost_ocr_v6_<size>_rec`. The hybrid uses the Tiny detector and the existing `frost_ocr_rec`. Check available VRAM, review the staged files and follow the coordinated restart procedure above. Keep each recognizer's generated `characters.json` alongside its ONNX file. Environment overrides for Tiny are `FROST_TRITON_OCR_V6_TINY_DET`, `FROST_TRITON_OCR_V6_TINY_REC` and `FROST_TRITON_OCR_V6_TINY_CHARACTERS`. Substitute `SMALL` or `MEDIUM` for the other sizes. Existing mobile overrides stay independent.

V6 recognition accepts FP32 N×3×48×W text lines. The exporter runs the greedy character selection on the server and verifies the compact FP32 N×T×2 output against the original ONNX model at two batch shapes. Each pair holds a character index and confidence. This avoids sending thousands of vocabulary scores per position. CPU clients still decode CTC. Each deployed model has one GPU instance. The [ONNX backend memory arena](https://github.com/triton-inference-server/onnxruntime_backend/blob/r26.05/README.md#cuda) grows by the requested amount to limit retained memory across the different readers.

Both Triton benchmark commands accept `--reader v6-small` or another deployed reader. They contact the server directly and use `FROST_OCR_READER` when the flag is omitted. Use a scenario replay for local CPU OCR.

### Background text

`FROST_BACKGROUND_MIN_TEXT` overrides `settings.background_min_text` (6 on x64, 2 on ARM64 for this profile). It controls how many characters one OCR view must supply to keep an otherwise weak, unidentified detection from being discarded as background. The check applies only to unknown categories without a SKU or barcode when both detector and retrieval scores are low. A larger minimum can filter out punctuation from fixtures. It can also suppress legitimate items with short labels. Check both empty openings and occupied shelves when tuning.
