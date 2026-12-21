# FROST

FROST tracks what’s in your fridge with one fixed camera. When you reach in, it compares the shelves before and after. It updates your inventory when the door closes.

Everything runs locally. Live cameras and video replays share the same RTSP pipeline, so recognition can start during recording. Door signals are simulated.

## Inventory

Two identical milk cartons count as two items. Take one out and the other stays on the list.

- **Packaged goods** can match an exact product in your catalog using barcodes, packaging photos and label text.
- **Loose food** can appear by category. You can give an opaque container a name like “Leftover soup”.
- **Hidden items** keep their last known position. If FROST thinks you took something out, it moves it to `recently_removed` and checks again next time.

## Install

On Linux or WSL2, install `uv`, `curl` and FFmpeg. On Ubuntu, add `libportaudio2`. The installer selects a profile for x64 with NVIDIA, [ARM64 or Jetson Orin](docs/arm64.md).

```sh
./install.sh
bash tests/replay.sh
```

The test runs five simulated door openings with a stand-in product. You can try it before downloading any weights.

## Your first video

Add [product photos and names](docs/operations.md#catalog) to `gallery/`. Use photos taken separately from your test video. Then download the models, build the index and replay the clip.

```sh
.venv/bin/python tools/assets.py
./inventory catalog index --folder gallery --resume
./inventory replay /path/to/fridge.mp4 --simulate-door
./inventory list
```

Start and end the clip with a clear view of the shelves. The first run establishes your inventory. Later runs update it.

## Live camera

Set `user.source` in `config.yaml` to an RTSP URL, a Linux video device or a Jetson CSI camera. Run `./inventory start` in one terminal and send door events from another.

```sh
./inventory door open
./inventory list --provisional
./inventory door close
```

## Web apps

Run `.venv/bin/python -m inv.web` and open either app.

- [Inventory](http://127.0.0.1:22330/) lets you review items and remove individual units.
- [Dashboard](http://127.0.0.1:22331/) shows live boxes, queues and inference rates. Replays use [Triton](docs/triton.md) and a separate inventory.

Both apps use HTTP without authentication. Keep them on a trusted network. See [phone access and web settings](docs/web.md).

## Configuration

Edit `config.yaml` for lasting changes. The [template](config.example.yaml) lists the options. Use `--profile fast` or export `FROST_*` variables for temporary overrides.

[Profiles](docs/operations.md#processing-profiles) · [Tracking](docs/operations.md#spatial-tracking) · [Replacing a node](docs/operations.md#worker-protocol)

## License

[AGPL-3.0-only](LICENSE) · [Third-party licenses](THIRD_PARTY_NOTICES.md)
