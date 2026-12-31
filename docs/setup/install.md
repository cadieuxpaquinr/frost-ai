---
type: guide
title: "Set up FROST"
description: "Install dependencies, prepare the catalog and run a first replay."
---

# Set up FROST

Start with the replay test. It uses a generated video and a stand-in product, so you can check the full inventory cycle before downloading models or connecting a camera.

## 1. Check the machine

Run these commands in a Linux terminal. On Windows, use Ubuntu inside WSL2.

```shell
uname -m
df -h .
```

| Platform | Installer profile | What to check |
|---|---|---|
| x64 Linux or WSL2 with NVIDIA | `x86_64-cuda` | Run `nvidia-smi` in the same terminal and confirm it lists your GPU. |
| ARM64 Linux | `arm64-cpu` | Use 64-bit Ubuntu 24.04 and an FP32 catalog. |
| Jetson Orin | `jetson` | Check JetPack 7.2.x and the [Jetson prerequisites](arm64.md). CUDA and CSI support are experimental. |

Allow room for model weights, the product catalog and temporary recordings. If FROST is already installed, keep the existing checkout and inspect `config.yaml` before changing anything. Use a fresh checkout if you need a different installer profile.

Run FROST as a regular Linux user. Startup rejects root, mismatched real, effective or saved user or group IDs and Linux capabilities. The CLI uses `setpriv` from `util-linux`. For a network deployment, use a [dedicated service account](../operation/server.md#dedicated-service-account) without administrative privileges.

## 2. Install

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and the system packages. These commands install the Ubuntu packages and check that uv is available.

```shell
sudo apt-get update
sudo apt-get install -y git curl util-linux ffmpeg libportaudio2 libgl1 libglib2.0-0
uv --version
```

Skip the clone step if you already have the repository.

```shell
git clone https://github.com/cadieuxpaquinr/frost-ai.git
cd frost-ai
```

Run all remaining commands from the repository root. The installer detects the platform, creates two Python 3.12 environments, creates `config.yaml` if missing and checks the hardware.

```shell
./install.sh
bash tests/replay.sh
```

The test uses temporary storage. Look for five inventory snapshots ending in `removed`. This verifies replay, tracking and inventory changes with test workers. You still need a real product and recording to check recognition.

To repeat the hardware check, run `./inventory hardware`. On a local CUDA setup, look for `cuda` in `matmul`. If you see `cpu` instead, check `fallback`. OCR normally runs on CPU on x64.

## 3. Choose a profile

Edit the top-level `profile` line in `config.yaml`. Keep `general` if you’re unsure.

| Profile | Use it for |
|---|---|
| `general` | Packaged food, loose items and containers |
| `fast` | Packaged goods and frequent door openings |
| `triton` | Balanced x64 clients with CPU OCR and a [minimal two-model Triton server](triton.md) |
| `Legacy_00` | Comparisons with the original packaged-food pipeline |

The [template](../../config.example.yaml) separates camera and inventory options under `user` from dashboard and Triton options under `development`. Uncomment individual `settings` to override the preset.

Use `--profile fast` for one command. Exported `FROST_*` variables override YAML until you unset them or close the shell. Restart running services after changes. For [logging](../operation/sessions.md#logging), set `development.log_level` to `debug`, `dev` (default) or `release`.

**`./inventory profile NAME` replaces the entire configuration**, including camera and web settings. It backs up modified files first. See [profile backups and overrides](../operation/profiles.md#processing-profiles).

## 4. Download the models

Review the [model and data licenses](../reference/third-party-notices.md), then download the weights and verify their hashes.

```shell
.venv/bin/python tools/assets.py
.venv/bin/python tools/assets.py --check
```

If verification fails, rerun the download command. It skips files that already match their expected hashes.

## 5. Build a catalog

**Already tracking a fridge?** Choose an unused `user.storage` before indexing and replaying, or [use a separate config](../operation/profiles.md#processing-profiles). A replay updates the selected inventory.

For a first test, pick a product you have on hand. Take a clear photo of its front, separate from your test video. Use its barcode as the filename and keep any leading zeros.

```shell
mkdir -p gallery
```

For example, pair `gallery/0012345678901.jpg` with this entry in `gallery/metadata.json`. Replace the example code, brand, product name and quantity with yours. Add to the existing JSON object if you already have one.

```json
{
  "0012345678901": ["Example", "Lait entier", "1 L"]
}
```

You can also [fetch Canadian product photos](../reference/recognition.md#catalog). A random sample may have little overlap with your fridge.

```shell
./inventory catalog index --folder gallery --resume
```

Check that the index contains your product. FROST skips photos without matching metadata. The default index is `state/fridge/index`. Reuse the same storage ID and precision for recognition. Indexing a smaller gallery can replace an existing index.

## 6. Test a video

Record one door opening with a fixed camera. Start with a clear view of the shelf, add the product and move your hand away before ending the clip. Replace the example path with your recording.

```shell
./inventory replay /path/to/fridge.mp4 --simulate-door
./inventory list
./inventory list --pending
```

Replay uses a local RTSP stream and leaves the source file intact. The first run establishes the inventory. Later runs update it.

If the item is missing, check the final view for blur or obstructions. Run `./inventory scene` to inspect the detected boxes and `./inventory explain ITEM_ID` to review an item’s evidence.

## 7. Connect a camera

Skip this step for video-only use. Set `user.source` in `config.yaml` to an RTSP URL, a Linux video device such as `/dev/video0`, or a [Jetson CSI sensor](arm64.md) such as `csi://0`. Keep camera credentials private.

Run one service per storage ID. Start it in one terminal.

```shell
./inventory start
```

In a second terminal, simulate the door opening. Move an item, check the provisional inventory, then close the door.

```shell
./inventory door open
./inventory list --provisional
./inventory door close
./inventory history
./inventory list
```

Processing begins as complete segments arrive. Short sessions may close before a preview is ready. Finalization runs asynchronously, so check history again if the latest session is missing. See [capture and recovery](../operation/sessions.md#incremental-processing) for failed jobs.

## 8. Open the web apps

Run the web server in a separate terminal and leave it running.

```shell
.venv/bin/python -m inv.web
```

- Open [Inventory](http://127.0.0.1:22330/) to review confirmed items. Removing an item here changes your inventory.
- Open [Dashboard](http://127.0.0.1:22331/) for isolated video tests. Replays require [Triton](triton.md) and an FP16 index. Set `development.gallery` to that index, or set `development.web.enabled` to `false` if you only want Inventory.

Both apps default to localhost over HTTP. Sign in as `frost`. After the first request, read the password from `.local-profiles/web.key` for inventory or `.local-profiles/dev-web.key` for development. Leave `FROST_WEB_REQUIRE_LOGIN=true` enabled when forwarding ports. The dev GUI requires the key in `.local-profiles/admin.key` for server settings and restarts. See [phone access and web settings](../operation/web.md) before exposing either port. Keep `state/` private. It contains inventory history, selected images and any dashboard uploads.

## 9. Run a persistent server

After building your catalog, stop any standalone camera or web process using the same storage or ports. Start FROST in one terminal.

```shell
./inventory --release
```

In another terminal, submit a recording of one door cycle. This updates your actual inventory.

```shell
./inventory submit /path/to/video.mov
./inventory status
./inventory list
```

The server also runs the enabled web apps. See [Server operation](../operation/server.md) for camera input, RTSP publishing, door signals, recovery and optional systemd setup.
