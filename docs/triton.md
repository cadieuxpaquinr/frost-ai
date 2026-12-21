# Native Triton on Linux x64

FROST's `triton` profile uses the fast sampler and local CPU clients. One shared NVIDIA Triton server runs four GPU models. Motion, hands, tracking, ZXing, image transforms, text decoding and inventory reconciliation stay in the clients. The HTTP client sends binary arrays. Model weights, CUDA libraries and the server lifecycle stay outside the pipeline.

## Use an existing installation

Install the x64 dependencies with `./install.sh` after upgrading. Check the native service before starting it. On this WSL setup the management instructions are in `~/nvidia/README.md`. The launcher binds to loopback. FROST never starts, stops or redeploys the server.

```bash
curl --noproxy '*' -fsS http://127.0.0.1:18000/v2/health/ready
curl --noproxy '*' -fsS -X POST http://127.0.0.1:18000/v2/repository/index
```

If the service is stopped, start it with `~/nvidia/start.sh`. For a single CLI invocation use `./inventory hardware --profile triton`. For a whole shell session, copy the example once, edit the local environment file and load it.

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
| FROST_TRITON_DETECT | `frost_ground` |
| FROST_TRITON_VISUAL | `frost_marqo` |
| FROST_TRITON_OCR_DET | `frost_ocr_det` |
| FROST_TRITON_OCR_REC | `frost_ocr_rec` |
| FROST_TRITON_CHARACTERS | UTF-8 JSON alphabet from the recognition model, under `~/nvidia/models/<recognizer>/1/characters.json` |
| FROST_SOURCE, FROST_CAMERA | Optional live source and camera ID |
| FROST_STATE, FROST_STORAGE | Optional state directory and inventory ID |
| FROST_GALLERY | Optional directory containing the Marqo `L-fp16.npz` index |

The site variables override the corresponding fields on this profile only. Keep separate test storage IDs and point them at the same gallery. The catalog index command uses the shared vision model. Rebuild the index with fresh cache and storage when changing embedding weights. An alternative model must implement the same input, output, preprocessing and label semantics. Preflight checks readiness, tensor contracts, GPU placement and the OCR alphabet file. Inference failures propagate to the job queue without a local GPU fallback.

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

Review the four directories and the [model licenses](../THIRD_PARTY_NOTICES.md). Copy only new model directories into the operator's model repository. Preserve existing models, configuration and version directories. The native launcher loads the repository at startup. Coordinate any restart with other clients. For this installation use its own stop and start scripts in tmux. Do not add its dependency paths to the application's environment.

Each FROST model has one instance on GPU 0. Independent clients use the same instance. Marqo can combine concurrent requests. If adding instances of a stateless LibTorch model, enable `ENABLE_WEIGHT_SHARING` and measure the change. A single instance needs no inter-instance sharing switch.

## Validate

```bash
./inventory hardware --profile triton
.venv/bin/python -m tools.benchmark_triton --clients 4 --requests 10 >state/triton-results.json
```

The benchmark starts independent processes and warms each model once per process. Timed requests include HTTP transmission and CPU client conversion. It checks repeated output consistency and collects latency percentiles, throughput, server counter changes and sampled whole-GPU memory. Run without other clients for isolated counters. Compare a labeled scenario with `fast` using a separate inventory. The benchmark alone cannot establish product accuracy.
