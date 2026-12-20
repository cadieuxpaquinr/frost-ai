# Single-camera inventory prototype

Run commands from this project directory. The existing WSL workspace contains both virtual environments and model caches. Use a separate storage ID per camera setup. The default live device is /dev/video0, which was absent during testing. Set source in a private copy of inventory.yaml to an RTSP URL, Linux device or FFmpeg-supported source. Do not commit secrets.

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

The service saves compressed segments while open. Network inputs use stream copy, so select 4K60 at the source. V4L2 requests 3840×2160 at 60 Hz with NVENC. The recording boundary depends on camera startup and keyframes. The service samples about four frames per second. A provisional pass requires a completed segment. It may not finish before a short session closes. Preview passes replay the available prefix, and final analysis reruns the whole session. This prioritizes reproducibility over throughput. Allow disk headroom for queued video and sampled JPEG frames.

Final snapshots are committed in time order. A failed session blocks later commits. Stop the service between sessions before running `./inventory retry`. For failed, unrecoverable captures use `./inventory skip EXACT_JOB_ID`. Skipping retains files for diagnosis. Check the job folder and node logs under state/STORAGE. Do not delete an active job. Successful live sessions remove temporary video. Source files supplied for replay are never removed. Crops and observations persist locally. Protect this directory as personal data.

## Decisions

Stable, adequately lit views establish an empty, occupied or uncertain baseline. An unclear final view suppresses changes. Tracking uses SAM 2.1 box-prompted segmentation on selected frames and geometric and appearance matching within stable intervals. This is sparse tracking. The classifier uses at most five views per track. The default path uses ZXing, Marqo L FP16, then PP-OCRv5 Server on low similarity or a close top-two margin. Mobile and mixed INT8 are configuration alternatives. Evidence scores are heuristics. No generative model participates.

Each confirmed instance contributes one unit. An unknown container can be named. Loose foods use detector categories. A reachable missing object or a disappearance with motion can enter recently_removed. It leaves the active count immediately. Two subsequent clear absences confirm removal. A matching item can restore an instance. A fully obstructed shelf, a mislabeled pack or a new camera position can still cause false changes. Clearance is judged at frame level.

## Catalog

The supplied fridge gallery has 369 product references. To build a separate offline index from local CODE.jpg or CODE-view.jpg images, use the following commands. Fetch is optional and downloads up to ten additional Canadian references per call by default.

```sh
./inventory catalog fetch --folder gallery --limit 10
./inventory catalog index --folder gallery --resume
```

Use the same --config for both commands. Set settings.gallery to state/STORAGE/index to activate the generated NPZ. Build each precision separately. Cached vectors are keyed by image content, code and precision. Clear the cache when changing encoder weights. Metadata comes from catalog.json and canada.parquet. Existing benchmark scripts have separate dependencies on their original galleries.

## Architecture decision 001 — independent processes

The supervisor invokes one worker at a time over local ZeroMQ IPC with UTF-8 JSON, version 1. The worker binds a REP socket on the last command-line argument. The supervisor connects a REQ socket and sends `{"op":"describe"}`. Reply with the matching manifest from `./inventory contracts`. For each request return a new envelope with output schema NODE.output, a new id, parent set to request id, the same session, camera, storage and correlation, producer, model, timestamp and validated payload. Errors return an object with an error string. Frame references are workspace-local paths valid for the processing pass. Coordinates are original image pixels in left, top, right, bottom order. Time within a video is in seconds. Envelope timestamps use Unix seconds.

Override nodes.NAME.command with an argv array. See tests/sim.yaml and tests/detector.py. The topology is fixed for this prototype. Use `./inventory invoke NAME payload.json` to exercise an isolated worker. Preflight checks replacement contracts. Worker exits and timeouts retry once. GPU processes release their models after each stage. Use `./inventory nodes restart NAME` during execution to interrupt a built-in worker and exercise recovery. The capture service, queue scheduler and CLI are control-plane processes and use local files and SQLite. No remote service is needed.

## Reproduction

Use Python 3.12, FFmpeg, the existing resolved.txt plus runtime.txt in .venv, and hands-requirements.txt plus pyzmq and jsonschema in .hands. The Git repository intentionally excludes personal data and weights. Restore the private gallery, Marqo, PP-OCRv5, Grounding DINO, blur and interaction weights described in the setup documentation. The additional SAM weights are facebook/sam2.1-hiera-small under weights/sam with config.json, processor_config.json, preprocessor_config.json and model.safetensors. The image adapter loads the image components of the video checkpoint. Verify upstream licenses before distributing weights.

Run `bash tests/replay.sh` for an isolated five-session deterministic test. The fixture replaces detection and visual retrieval and does not measure recognition accuracy. For real timed scenarios use `./inventory benchmark --scenario tests/scenario.yaml --config tests/sim.yaml` with source paths and times adjusted for the desired input. Use a real model config instead of tests/sim.yaml when evaluating real imagery. Expected SKU counts are optional and codes must be quoted. Scenario runs update their configured inventory.

## Validation record for v0.7.0

- 11 unit and contract tests passed, including a failing worker restarted once and an alternate worker implementation.
- `bash tests/replay.sh` passed the sequence empty, one present, recently removed, recently removed, removed. The fixture uses a generated video and deterministic detection and retrieval adapters.
- `bash tests/live.sh` passed simulated open, provisional count, close, final count and cleanup with a file paced by FFmpeg. This does not test a hardware source.
- A GPU replay used 38 frames at 3840×2160, 60 FPS generated from one static fridge photograph, with full-frame and tiled detection. Two stable frames gave 37 tracks and 38 retained views. Four tracks were assigned SKU candidates, seven were unknown units and 26 stayed pending. These are unverified outputs, not a labeled accuracy result. The heavily compressed smaller replay stayed uncertain.
- The INT8 visual adapter returned five candidates for an isolated track. Indexing two reference images twice produced two references on both runs. Full Canadian indexing has not been executed.
- The installed ONNX Runtime reported convolution fallback warnings. The system prioritizes correctness over latency. Real reach sequences, camera disconnects, sustained 4K60 throughput, and SKU reconciliation across changing real scenes require field validation. Reserve v1.0.0 for that milestone.
