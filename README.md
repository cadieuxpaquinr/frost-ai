# Camera inventory pipeline

Track visible products across door sessions with one fixed camera. Replay a recording or use FFmpeg with an RTSP stream or Linux video device. Simulated door events control capture. During an open session the CLI can show provisional changes. After close it commits inventory changes in session order.

## Setup on WSL2

Use Python 3.12, uv, curl, FFmpeg and an NVIDIA GPU visible to WSL. Run commands from the repository root. The hands worker uses a separate MediaPipe environment.

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements/main.txt
uv venv --python 3.12 .hands
uv pip install --python .hands/bin/python -r requirements/hands.txt
./inventory hardware
```

The hardware command runs a CUDA matrix multiplication and reports the device and available ONNX providers. Run the [fixture tests](CONTRIBUTING.md) without downloading weights. For a real replay, review [third-party terms](THIRD_PARTY_NOTICES.md), then fetch the models and verify their SHA-256 checksums.

```sh
.venv/bin/python tools/assets.py
.venv/bin/python tools/assets.py --check
```

## First replay

Prepare a [local catalog](docs/operations.md#catalog) or use this small Canadian sample. Only cataloged products can receive exact SKU matches. For meaningful evaluation include the target SKUs and use independent test images.

```sh
.venv/bin/python tools/assets.py --only canada
./inventory catalog fetch --limit 10
./inventory catalog index --resume
./inventory replay /absolute/path/session.mp4 --simulate-door
./inventory list
./inventory list --pending
```

The default pipeline selects sharp stable frames, checks hands and arms, detects and segments items, and tracks them across views. It combines ZXing barcodes, Marqo L retrieval and OCR word matches. Missing items can leave active counts pending confirmation. See [operations](docs/operations.md) for live capture, recovery, retention and validation limits.

## Extending the pipeline

[Worker implementations](inv/nodes/) run as independent processes. The [supervisor](inv/runtime.py) uses ZeroMQ and versioned JSON. Run `./inventory contracts` for schemas. See the [protocol](docs/operations.md#worker-protocol) and [example replacement](tests/detector.py). Keep credentials in ignored `*.local.yaml` files and protect the private `state/` directory.

## License

The original source code in this repository, including the inventory pipeline, scripts and tests, is licensed under the [GNU Affero General Public License, version 3 only](LICENSE) (`AGPL-3.0-only`).

See [Third-party notices](THIRD_PARTY_NOTICES.md) for upstream licenses, model weights and data sources.
