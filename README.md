# FROST

**Food Recognition & Object Stock Tracking**

FROST uses a fixed camera to keep a local inventory of what's in your fridge. It watches for hands and arms, compares clear views of the shelves before and after a reach, and updates the count when the door closes.

You can replay a video or connect a live camera. Everything runs locally, with no paid APIs. The current prototype supports **one camera** and uses simulated door signals.

## What shows up in the inventory?

- **Packaged products** can match an exact catalog entry. FROST reads barcodes with ZXing, compares product images with Marqo L, and checks label text against likely matches when the visual evidence is ambiguous.
- **Loose food** can appear by category. An opaque container counts as one unknown item until you give it a name.
- **Missing items** can move to `recently_removed` after a reach. They leave the active count immediately. By default, two more clear sessions without the item confirm its removal.

A hidden item can look like a missing one. FROST favors leaving uncertain additions pending, and you can review them separately.

## Try it on WSL2

You'll need an NVIDIA GPU visible to WSL2, Python 3.12, uv, FFmpeg and curl. Run these commands from the root of the `frost-ai` repository. Hand tracking uses its own Python environment.

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements/main.txt
uv venv --python 3.12 .hands
uv pip install --python .hands/bin/python -r requirements/hands.txt
./inventory hardware
```

The hardware check runs a calculation on the GPU and reports the device and CUDA version. To try the inventory logic before downloading models, run `bash tests/replay.sh`. It simulates five sessions with a test product.

### Download the models

Review the [model and data licenses](THIRD_PARTY_NOTICES.md), then download the weights and check their file hashes.

```sh
.venv/bin/python tools/assets.py
.venv/bin/python tools/assets.py --check
```

### Build a catalog

For your own groceries, start with [reference photos and product names](docs/operations.md#catalog). FROST can only identify an exact product if it's in the catalog. Use separate photos for the catalog and the video you want to test.

For a quick trial, these commands create a separate demo inventory and fetch ten sample products from Open Food Facts Canada. The sample may have little overlap with your fridge.

```sh
sed 's/^storage: .*/storage: demo/' inventory.yaml > demo.local.yaml
.venv/bin/python tools/assets.py --only canada
./inventory catalog fetch --folder state/demo/gallery --limit 10 --config demo.local.yaml
./inventory catalog index --folder state/demo/gallery --resume --config demo.local.yaml
```

### Replay a door opening

Choose a clip that starts and ends with a clear view of the shelves. Replace the video path below. The first replay establishes a baseline from visible items. Later replays using the same storage ID update that inventory.

```sh
./inventory replay /absolute/path/session.mp4 --simulate-door --config demo.local.yaml
./inventory list --config demo.local.yaml
./inventory list --pending --config demo.local.yaml
./inventory list --recently-removed --config demo.local.yaml
```

## Use a live camera

FROST accepts an RTSP stream or a Linux video device. While the door is open, you can inspect provisional changes. After it closes, FROST processes the full recording and saves the final inventory. It discards successfully processed live recordings and keeps selected crops and event history. Replay files stay untouched.

Follow the [live camera guide](docs/operations.md) to configure a source and simulate door events. Keep camera credentials in an ignored `*.local.yaml` file and protect the private `state/` directory.

## Replace a model

Each [pipeline node](inv/nodes/) runs in its own process. A replacement can use any language that speaks the [ZeroMQ and JSON protocol](docs/operations.md#worker-protocol). Run `./inventory contracts` to see the inputs and outputs, or start with the [example detector](tests/detector.py).

## License

FROST is licensed under [GNU AGPL version 3 only](LICENSE). [Third-party terms](THIRD_PARTY_NOTICES.md) apply to dependencies, models and data.
