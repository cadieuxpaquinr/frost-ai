# FROST

**Food Recognition & Object Stock Tracking**

FROST uses a fixed camera to keep a local inventory of what's in your fridge. It watches for hands and arms, compares clear views of the shelves before and after a reach, and updates the count when the door closes.

You can replay a video or connect a live camera. Everything runs locally, with no paid APIs. The current prototype supports **one camera** and uses simulated door signals.

## What shows up in the inventory?

- **Packaged products** can match an exact catalog entry. FROST reads barcodes with ZXing, compares product images with Marqo L, and checks label text against likely matches when the visual evidence is ambiguous.
- **Loose food** can appear by category. An opaque container counts as one unknown item until you give it a name.
- **Possibly hidden products** appear under `possibly_occluded` when other packages cover most of their last known position. These clues do not add units to inventory.
- **Missing items** can move to `recently_removed` after a reach. They leave the active count immediately. By default, two more clear sessions without the item confirm its removal.

A hidden item can look like a missing one. FROST favors leaving uncertain additions pending, and you can review them separately.

## Install on Linux or WSL2

| Machine | Default inference | Installer profile |
|---|---|---|
| x86-64 Linux or WSL2 with NVIDIA | CUDA for detection and Marqo, CPU for PP-OCRv6 Small | `x86_64-cuda` |
| ARM64 Linux (Ubuntu 24.04) | CPU, Marqo L FP32 | `arm64-cpu` |
| Jetson Orin with JetPack 7.2.x | CUDA preferred, Marqo L FP16 | `jetson` (experimental) |

Install uv, FFmpeg and curl. On Ubuntu, install `libportaudio2` for MediaPipe. Run the installer from the repository root. It selects the profile, creates two Python 3.12 environments and runs a device check.

```sh
./install.sh
```

Use `./inventory hardware` to repeat the check. On Jetson, read the [camera setup and hardware validation guide](docs/arm64.md) before connecting a CSI camera. CUDA failures produce warnings and trigger CPU retries by default. For visual retrieval on CPU, build an FP32 catalog as described in the guide.

To try the inventory logic before downloading models, run `bash tests/replay.sh`. It simulates five sessions with a test product.

### Download the models

Review the [model and data licenses](THIRD_PARTY_NOTICES.md), then download the weights and check their file hashes.

```sh
.venv/bin/python tools/assets.py
.venv/bin/python tools/assets.py --check
```

### Build a catalog

For your own groceries, start with [reference photos and product names](docs/operations.md#catalog). New SKUs need a catalog entry. Once FROST confirms a product, it can recognize its barcode again from that storage’s history. Use separate photos for the catalog and the video you want to test.

For a quick trial, these commands create a separate demo inventory and fetch ten sample products from Open Food Facts Canada. The sample may have little overlap with your fridge.

```sh
sed 's/^storage: .*/storage: demo/' inventory.yaml > demo.local.yaml
.venv/bin/python tools/assets.py --only canada
./inventory catalog fetch --folder state/demo/gallery --limit 10 --config demo.local.yaml
./inventory catalog index --folder state/demo/gallery --resume --config demo.local.yaml
```

### Tracking products behind other products

FROST assigns a separate ID to each unit. With a fixed camera, it can keep a product in inventory when another product moves in front of it. Use `./inventory scene` with your usual profile or config to see the last known box, visibility and blockers. Add `--provisional` for a preview while the door is open.

A higher `z` means closer to the camera where boxes overlap. Two products on opposite sides of a shelf can both be at layer zero. The box is the last observed position. A hidden product may have moved without being seen. FROST checks again when the obstruction clears.

Set `FROST_SPATIAL_TRACKING=false` to disable spatial tracking. See [tracking settings](docs/operations.md#spatial-tracking) for individual controls.

### Recognizing returning products

FROST checks a single readable barcode against this storage’s confirmed products first, including items you’ve already used up. If it misses, FROST checks the catalog. For visual matches, FROST searches the full catalog and keeps the five best distinct SKUs available for label comparison. A familiar product gets a small ranking boost only when OCR matches a word in its name and the package size doesn’t conflict.

The visual worker caches the catalog in RAM and picks up a rebuilt index on its next lookup. To disable history while keeping this cache, export both settings before starting FROST.

```bash
export FROST_INVENTORY_BARCODE_FIRST=false
export FROST_HISTORY_BONUS=0
```

See [recognition settings](docs/operations.md#recognition-settings) for all environment variables and defaults.

### Configure FROST

Edit `config.yaml` in the project root. The installer creates it from [the commented template](config.example.yaml) on first setup. Existing installations can run `cp -n config.example.yaml config.yaml`. FROST reads the template when the local file is absent.

- **user** controls inventory storage, camera, gallery and the inventory web app.
- **development** controls the dashboard, video library, isolated runs and Triton endpoints.
- **settings** overrides individual pipeline defaults. Uncomment the section and only the keys you need.

Exported `FROST_*` variables override YAML for the current process without editing the file. Restart running services to apply changes.

### Choose a processing profile

```sh
./inventory profile fast                     # replace config.yaml with the fast preset
./inventory list --profile triton            # use triton once
./inventory profile general --no-backup-profile  # discard local edits
```

**Switching with `./inventory profile NAME` resets the entire master file**, including web and camera settings. FROST first saves local edits beside it in a timestamped `*_config.yaml.bkp` file. Unchanged saved presets need no backup. To keep your edits while switching defaults, change just the `profile` line in YAML.

Use `./inventory profiles` to list the presets. For packaged goods, try **fast** first. It checks for blur before saving frames and keeps models loaded between door cycles.

On x64, **general**, **fast** and **triton** use PP-OCRv6 Small on CPU. Weak, unidentified boxes need at least six characters in one OCR view to survive background filtering. Existing installations can fetch the new weights with `.venv/bin/python -m tools.assets --only ocr`. Jetson and the original **Legacy_00** preset retain their previous settings.

| Profile | When to use it | What it does |
|---|---|---|
| [fast](profiles/fast.yaml) | Frequent door cycles | Checks motion and sharpness about 12 times per second, keeps clear views, uses hands and motion, box crops and OCR |
| [triton](profiles/triton.yaml) | Several pipelines sharing one local RTX GPU | Sends detection and Marqo to the native Triton server and runs OCR locally by default |
| [Legacy_00](profiles/packaged.yaml) | Compare with the original packaged pipeline | Samples at 4 Hz and uses learned blur scoring, arm and pose models, SAM segmentation and server OCR |
| [general](inventory.yaml) | Loose foods, leftovers and packages | Uses the original mixed-food configuration. This remains the default. |

If the [local Triton server](docs/triton.md) already has the FROST models, run `./inventory hardware --profile triton` to check them. To use it for every command in your shell, copy [the environment template](triton.env.example) to `frost.local.env`, edit the values and run `source frost.local.env`. The template lets you tune simultaneous requests for each model and the number of waiting jobs. You can also [choose an OCR reader](docs/triton.md#choose-an-ocr-reader) and run it on the CPU while keeping product detection and visual matching on the GPU.

To use the fast profile with the demo catalog, save the following as `fast-demo.local.yaml`.

```yaml
profile: fast
storage: demo
settings:
  probe_hz: 12
```

Use `--config fast-demo.local.yaml` on the commands below. A complete YAML file also works without registration. For a named preset alone, use `--profile fast`. See [profile settings](docs/operations.md#processing-profiles) for overrides and memory use.

### Replay a door opening

FROST sends each file through a local RTSP stream so replays use the same receiver as a live camera. FFmpeg applies phone rotation before streaming. You do not need a separate RTSP server. The dashboard, CLI replays and benchmarks all use the live analysis path. Inference can start after the first complete segment. Short clips or long gaps between keyframes can delay it until close.

Choose a clip that starts and ends with a clear view of the shelves. Replace the video path below. The first replay establishes a baseline from visible items. Later replays using the same storage ID update that inventory.

```sh
./inventory replay /absolute/path/session.mp4 --simulate-door --config demo.local.yaml
./inventory list --config demo.local.yaml
./inventory list --pending --config demo.local.yaml
./inventory list --recently-removed --config demo.local.yaml
```

## Use a live camera

FROST accepts an RTSP stream, a Linux video device or a Jetson CSI camera. While the door is open, you can inspect provisional changes. FROST analyzes completed video segments while recording continues. When the door closes, it finishes pending work and reconciles the inventory using evidence from the whole session. It discards successfully processed live recordings and keeps selected crops and event history. Replay files stay untouched.

Follow the [live camera guide](docs/operations.md) to configure a source and simulate door events. Keep camera credentials in an ignored `*.local.yaml` file and protect the private `state/` directory.

## Replace a model

Each [pipeline node](inv/nodes/) runs in its own process. A replacement can use any language that speaks the [ZeroMQ and JSON protocol](docs/operations.md#worker-protocol). Run `./inventory contracts` to see the inputs and outputs, or start with the [example detector](tests/detector.py).

## License

FROST is licensed under [GNU AGPL version 3 only](LICENSE). [Third-party terms](THIRD_PARTY_NOTICES.md) apply to dependencies, models and data.

## Open the web app

Run `.venv/bin/python -m inv.web` from the project root. Open [Home](http://127.0.0.1:22330/) and tap **Inventory** to see confirmed units, including manually named containers. Tap the red × on a row and confirm **Remove** to remove that unit. Other units of the same product stay in inventory. The app refreshes automatically.

Open the [development dashboard](http://127.0.0.1:22331/) to run videos through the Triton profile. Start Triton and set `development.gallery` to your FP16 index or export `FROST_GALLERY`. Development replays use fresh storage separate from the end-user inventory.

- **Run full pipeline** replays IMG_0883.mov and IMG_0884.mov separately, then IMG_0885.mov through IMG_0887.mov as one linked inventory.
- **Run video** starts a new inventory from the selected recording. **Upload video** adds a MOV, MP4, MKV or WebM file to the development library.
- **Latest view** follows the latest analyzed image. Numbered boxes correspond to SKU labels beside the image. Amber dashed boxes show inferred occlusions. Pick a completed clip to inspect its final scene. Tap an image to enlarge it.

Each inference row shows every configured slot and a limited preview of waiting inputs. Bright tiles are active, dim tiles retain the last input. Live throughput counts completed requests in the preceding second. Each stage’s mean excludes seconds with zero completed requests. CPU OCR counts complete crop jobs. The GPU OCR backend exposes separate crop, text detection and text recognition queues.

| Environment variable | Default | Purpose |
|---|---|---|
| `FROST_WEB_ENABLED` | true | Inventory GUI |
| `FROST_WEB_PORT` | 22330 | Inventory port |
| `FROST_DEV_WEB_ENABLED` | true | Development GUI |
| `FROST_DEV_WEB_PORT` | 22331 | Development port |
| `FROST_DEV_QUEUE_PREVIEW` | 4 | Number of waiting thumbnails per stage. Zero shows counts only |
| `FROST_DEV_UPLOAD_MB` | 1024 | Per-file upload limit in MiB |
| `FROST_DEV_VIDEOS` | photos/custom | Local source video directory |
| `FROST_DEV_STATE` | state/development | Development uploads, snapshots, event logs and images |
| `FROST_WEB_HOST` | 127.0.0.1 | Bind address for both listeners |
| `FROST_STATE` | state | State directory |
| `FROST_STORAGE` | fridge | Storage ID under that directory |

Set either switch to `false` to disable that listener. Restart the web process after changing settings. Match the state directory and storage ID to your pipeline. Set the listeners under `user.web` and `development.web` in `config.yaml`. The table lists the corresponding temporary overrides.

For phone access on native Linux, set `FROST_WEB_HOST` to the computer’s private LAN address. With WSL2 NAT, keep the loopback default and forward each enabled port from the Windows LAN address to Windows localhost. Update forwarding and firewall rules if the ports or LAN address change. **Use only on a trusted network.** The app uses HTTP without authentication. Anyone with access to the inventory port can view and remove items. Anyone with access to the development port can upload recordings, view images and run GPU jobs. Uploaded videos and development run directories remain on disk until you remove them.
