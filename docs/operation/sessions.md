---
type: guide
title: "Camera sessions and logging"
description: "Run replay and live sessions, inspect inventory and configure logs."
---

# Camera sessions and logging

Run commands from the repository root after [setup](../setup/install.md). Each camera angle needs a separate storage ID because tracking uses positions from earlier sessions.

## Replay a door session

Create a private configuration. The example uses `kitchen.local.yaml`. Keep credentials out of Git.

```shell
cp -n inventory.yaml kitchen.local.yaml
```

Replay updates the configured inventory. Before running it, set `storage` to an unused ID in the copy. Replace the video path with your file and `ITEM_ID` with a unit from the inventory. The last command changes that unit's name.

```shell
./inventory replay /absolute/path/session.mp4 --simulate-door --config kitchen.local.yaml
./inventory list --config kitchen.local.yaml
./inventory list --pending --config kitchen.local.yaml
./inventory list --unknown --config kitchen.local.yaml
./inventory explain ITEM_ID --config kitchen.local.yaml
./inventory name ITEM_ID "Leftover pasta" --config kitchen.local.yaml
```

## Capture a live session

Set `source` in the same configuration to an RTSP URL, V4L2 device, CSI sensor or video file. The default device is `/dev/video0`. Run one service per storage ID. Start it in one terminal and issue the door and inventory commands in another.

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

## Incremental processing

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

```shell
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
