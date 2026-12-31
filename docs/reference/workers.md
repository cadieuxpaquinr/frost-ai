---
type: reference
title: "Worker protocol"
description: "Replace a worker and check its ZeroMQ message contract."
---

# Worker protocol

See the [test worker](../../tests/detector.py) and its [configuration](../../tests/sim.yaml) for a minimal replacement.

The supervisor sends UTF-8 JSON version 1 over local ZeroMQ IPC. Each worker handles one request at a time. Independent workers run concurrently, and each REQ socket stays on its owning thread. The worker binds a REP socket on the last command-line argument. The supervisor connects a REQ socket and sends `{"op":"describe"}`. Reply with the matching manifest from `./inventory contracts`. For each request return a new envelope with output schema NODE.output, a new id, parent set to request id, the same session, camera, storage and correlation, producer, model, timestamp and validated payload. Errors return an object with an error string. Frame references are workspace-local paths valid for the processing pass. Coordinates are original image pixels in left, top, right, bottom order. Time within a video is in seconds. Envelope timestamps use Unix seconds.

Triton crop requests use the optional `crops` array of local paths. The supervisor leaves the normal track inputs empty for these requests. Barcode and OCR return one `codes` or `texts` list per path, in order. The visual node returns empty `matches` and one `vectors` entry per crop, encoded as base64 little-endian FP32. Its subsequent ranking request includes the selected vectors keyed by crop path alongside the tracks and decoded codes. This keeps history and catalog lookup after barcode resolution. The original version 1 manifests remain supported for track-based workers.

Override nodes.NAME.command with an argv array. See tests/sim.yaml and tests/detector.py. The topology is fixed for this prototype. Use `./inventory invoke NAME payload.json` to exercise an isolated worker. Preflight checks replacement contracts. Worker exits and timeouts retry once. GPU workers release their models after each stage unless configured to stay warm. Use `./inventory nodes restart NAME` during execution to interrupt a built-in worker and exercise recovery. The capture service, queue scheduler and CLI are control-plane processes and use local files and SQLite. No remote service is needed.
