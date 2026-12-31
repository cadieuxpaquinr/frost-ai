---
type: guide
title: "ARM64 installation and verification"
description: "Prepare ARM64 CPU or Jetson hardware and verify capture."
---

# ARM64 installation and verification

Use 64-bit Ubuntu 24.04 and Python 3.12. On Jetson Orin install JetPack 7.2.x (L4T 39.2.x) with NVIDIA multimedia packages. Jetson CUDA and physical CSI remain experimental until verified on a board. CPU measurements on a server do not predict edge performance.

Install uv, then run these commands from the project root.

```shell
sudo apt-get install curl ffmpeg libportaudio2 libgl1 libglib2.0-0
./install.sh
./inventory hardware
```

The installer chooses `arm64-cpu` for generic ARM64 and `jetson` on Tegra. Use `./install.sh --profile arm64-cpu` to choose CPU installation on Orin. Use a separate checkout for a different profile. Each profile has its own lock under `requirements/`. The Jetson lock selects CUDA 13 wheels and replaces the generic torch and ONNX dependencies. Install through the script. Installing the project with pip afterward can replace the Jetson stack.

## Backends and indexes

The default settings use `device: auto`, `precision: auto`, and `allow_cpu_fallback: true`. Device options are auto, cpu and cuda. Precision applies to Marqo L. CPU uses FP32 and CUDA defaults to FP16. INT8 requires x86-64 CUDA. Other models retain their own precision. MediaPipe and barcode decoding use the CPU.

For an existing FP16 or INT8 installation, keep its index. Build a separate FP32 index from the same references to enable CPU retrieval when CUDA fails. Use the same storage and gallery paths in both configurations. In a private copy of the config set these two keys under settings, leaving the other keys intact.

```yaml
  device: cpu
  precision: fp32
```

```shell
./inventory catalog index --config cpu.local.yaml --folder gallery --resume
```

New FP32 indexes use `L-fp32.npz`. Rebuild all active precisions when the catalog changes. A missing index stops recognition. See [catalog preparation](../reference/recognition.md#catalog).

Worker CUDA failures produce warnings on stderr and in node logs. Inspect `state/STORAGE/nodes/metrics.jsonl` for backend and fallback reason per successful call. Skipped stages have no model timing guarantee. Disable fallback for strict validation. If CUDA fails, check the active profile, JetPack version and reported ONNX providers. A successful CUDA matrix operation alone cannot confirm OCR acceleration.

## CSI and capture modes

Install the JetPack camera drivers, nvidia-l4t-gstreamer and GStreamer tools with base, good, bad and ugly plugins. Verify the sensor is supported by Argus. Copy inventory.yaml to camera.local.yaml and change the top-level source and capture settings.

```yaml
source: csi://0
capture:
  backend: auto
  width: 3840
  height: 2160
  fps: 60
  encoder: auto
```

Choose a supported sensor mode. A 4K60 request can exceed the camera or encoder capacity. Argus uses nvarguscamerasrc and selects nvv4l2h264enc when the encoder device and plugin exist. Orin Nano uses software x264enc. Override the encoder explicitly if hardware detection misses a device. V4L2 uses FFmpeg with libx264 on ARM. CSI pipes H.264 through a streamable Matroska muxer into FFmpeg for loopback RTSP publishing. Remote RTSP uses stream copy. Whole H.264 and HEVC files use [direct RTSP replay](../operation/sessions.md) with rotation applied when sampling. The fallback encoder is independent of CSI. Follow [door controls](../operation/sessions.md) for live use.

Inspect recording.json in the job directory for the first segment's codec, dimensions and measured packet rate. Compare with the requested capture mode. See capture.log for startup failures or mode warnings. An unsupported mode can fail camera startup.

## Validate on Orin

Download weights, build the FP16 gallery and configure a CSI source first. This command records an eight-second camera sample, tests the models with generated images, and replays the sample against a temporary inventory. Temporary footage and test state are discarded. Output includes backend metrics, measured camera mode and sampled process-tree RSS, which may count shared pages more than once.

```shell
.venv/bin/python -m tools.validate_jetson --config camera.local.yaml
```

For CPU-only model checks use `.venv/bin/python -m tools.model_smoke`. GitHub Actions tests Linux x64 and ARM64 on native CPU runners, exercises GStreamer recording with a test pattern and resolves the CUDA and Jetson dependencies. It cannot verify the Jetson driver, Argus, hardware encoding or sustained camera performance.
