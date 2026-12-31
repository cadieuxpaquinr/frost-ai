---
type: reference
title: "Worker protocol"
description: "Replace a worker and check its ZeroMQ message contract."
---

# Worker protocol

The [supervisor](../../inv/runtime.py) exchanges version 1 JSON messages with local workers over ZeroMQ. Each worker handles one request at a time. Independent workers can run concurrently. Each request socket stays on its owning thread.

## Replace a worker

Set `nodes.NAME.command` to an argument array. Replace `NAME` with the existing node name. The [fixture configuration](../../tests/sim.yaml) registers a [replacement detector](../../tests/detector.py). A replacement keeps the existing pipeline topology.

1. Bind a ZeroMQ `REP` socket to the endpoint passed as the last command-line argument. The supervisor connects with a `REQ` socket.
2. On `{"op":"describe"}`, return the matching manifest from `./inventory contracts`. The supervisor checks compatibility before sending work.
3. For a work request, return a UTF-8 JSON envelope with a new `id`. Set `parent` to the request ID and `schema` to `NAME.output`. Preserve `session`, `camera`, `storage` and `correlation` so the supervisor can associate the reply with the request.
4. Include `version`, `producer`, `model`, `timestamp` and a `payload` matching the [node contract](../../inv/contracts.py). On failure, return an object with an `error` string.

Frame paths remain valid for the processing pass. Boxes use original image pixels in left, top, right, bottom order. Video times are offsets in seconds. Envelope timestamps use Unix seconds.

## Process Triton crops

A crop request supplies local paths in `crops` and leaves the usual track inputs empty. Return one entry per crop in input order.

| Worker | Output |
| --- | --- |
| Barcode | `codes` lists the decoded barcodes per crop. |
| OCR | `texts` lists the recognized text per crop. |
| Visual | `matches` is empty. Each `vectors` entry encodes little-endian FP32 values as base64. |

The subsequent visual ranking request supplies selected vectors keyed by crop path, tracks and decoded codes. This lets the visual worker check barcode history before searching the gallery. Track-based workers can still use their original version 1 manifests.

## Check recovery

Use `./inventory invoke NAME payload.json` to exercise an isolated worker with a matching input file. During an isolated test session, use `./inventory nodes restart NAME` to interrupt a built-in worker. On exit or timeout, the supervisor retries once. Check the [worker logs](../operation/sessions.md#logging) for the retry and result.

GPU workers release their models after each stage unless [configured to stay warm](../operation/profiles.md#model-lifetime). The capture service, scheduler and CLI use local files and SQLite.
