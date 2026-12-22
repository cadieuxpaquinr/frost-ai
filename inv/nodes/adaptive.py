"""Probe native luma before color conversion, JPEG writes or model inference."""

from collections import deque
from contextlib import ExitStack, closing, nullcontext
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
import cv2 as cv
import numpy as np

from inv import telemetry
from inv.nodes.decoder import Decoder
from inv.nodes.growing import open_segment


def download(frame):
    if frame.format.name == "cuda":
        return frame.reformat(format=frame.sw_format.name)
    return frame


def prepare(frame, backend, batch=None):
    # The GPU creates the small preview in the same pass as the quality
    # scores. End the decoder interval before that work, even though its
    # thumbnail only becomes available once the kernels have completed.
    started = time.monotonic() if telemetry.folder and backend.prober else None
    backend.scores = backend.prober.evaluate(frame, backend) if backend.prober else None
    backend.probe_start = started if backend.scores is not None else None
    if batch is not None and backend.probe_start is not None:
        batch["finished"] = started
    return frame if backend.scores is not None else download(frame)


def probes(files, hz, low_memory=False, backend=None):
    backend = backend or Decoder()
    offset = due = 0.0
    for file in files:
        if file is None:
            yield None, None  # Wait for the next segment without flushing the tail.
            continue

        with open_segment(file) as container:
            stream = container.streams.video[0]
            stream.codec_context.thread_count = 4 if low_memory else 6
            stream.codec_context.thread_type = "AUTO"
            period = 1 / float(stream.average_rate or 30)
            first = None
            image = None
            last = -1
            decoder = enumerate(backend.frames(file, container, stream))
            while True:
                with telemetry.decode_batch() as batch:
                    for index, image in decoder:
                        if batch is not None:
                            batch["frames"] += 1
                            batch["backend"] = backend.backend
                        if index == 0:
                            first = image.time
                        elapsed = (
                            image.time - first
                            if image.time is not None and first is not None
                            else index * period
                        )
                        t = offset + elapsed
                        if t + period / 2 >= due:
                            image = prepare(image, backend, batch)
                            if batch is not None:
                                batch["last"] = (
                                    backend.scores[0] if backend.scores else image
                                )
                            break
                    else:
                        break
                yield t, image
                last = t
                due = t + max(period, 1 / hz)
            if image is None:
                raise ValueError("No timed frames in " + str(file))
            offset = t + period
    # Never silently accept an earlier clear view if the door closes in motion.
    if t > last:
        yield t, prepare(image, backend)


def measure(frame, cfg, thumbnail=None, scores=None, started=None):
    if scores is not None:
        a, small, edge, detail = scores
    else:
        if frame.format.name in ("yuv420p", "yuvj420p", "nv12", "gray"):
            plane = frame.planes[0]
            y = np.frombuffer(plane, np.uint8, count=frame.height * plane.line_size)
            y = y.reshape(frame.height, plane.line_size)[:, : frame.width]
        else:
            y = frame.to_ndarray(format="gray")
        scale = min(1, 640 / max(y.shape))
        a = cv.resize(y, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
    if thumbnail is not None:
        if not cv.imwrite(str(thumbnail), cv.resize(a, (216, 384))):
            raise IOError(thumbnail)
    request = (
        telemetry.Request("probe", a, started=started) if telemetry.folder else None
    )
    with request or nullcontext():
        if scores is None:
            edge = float(cv.Laplacian(a, cv.CV_32F).var())
            gradient = sum(
                float(cv.Sobel(a, cv.CV_32F, i, 1 - i).var()) for i in (0, 1)
            )
            detail = edge / (gradient + 1)
            small = cv.resize(y, (200, 120))
        light = float(small.mean())
        verdict = "pass"
        if not 15 < light < 245:
            verdict = "light"
        elif edge < cfg.get("min_edge", 80) or detail < cfg.get("min_detail", 0.035):
            verdict = "blur"
        if request:
            request.fields["verdict"] = verdict
            request.fields["backend"] = "cuda" if scores is not None else "cpu"
    return small, edge, detail, light, verdict


def adaptive(files, folder, cfg):
    return next(steps(files, folder, cfg))


def steps(files, folder, cfg):
    backend = Decoder(cfg.get("decoder", "cpu"))
    if cfg.get("gpu_probes") and backend.mode != "cpu":
        from inv.nodes.gpu_probe import Prober

        backend.prober = Prober()
    with ExitStack() as stack:
        if backend.prober:
            stack.enter_context(closing(backend.prober))
        workers = cfg.get("sample_slots", 0)
        writers = (
            stack.enter_context(
                ThreadPoolExecutor(workers, thread_name_prefix="sample")
            )
            if workers
            else None
        )
        yield from sample_steps(files, folder, cfg, backend, writers)


def sample_steps(files, folder, cfg, backend, writers=None):
    limit = cfg.get("stable_delta", 0.025)
    hz = cfg.get("probe_hz", 12)
    frames = []
    timeline = []
    history = deque()
    tail = deque()
    first = middle = motion = None
    count = rejected = 0
    emitted = False
    gap = False
    missing_motion = None
    cv.setNumThreads(2)

    pending = deque()

    def drain(limit=0):
        while len(pending) > limit:
            pending.popleft().result()

    def write(frame, path):
        started = (
            time.monotonic()
            if telemetry.folder and frame.format.name == "cuda"
            else None
        )
        frame = download(frame)
        request = (
            telemetry.Request(
                "sample",
                telemetry.thumbnail(frame),
                slot=None if writers else 0,
                started=started,
            )
            if telemetry.folder
            else nullcontext()
        )
        with request:
            if frame.format.name == "nv12":
                # Match the planar CPU conversion before JPEG encoding.
                frame = frame.reformat(format="yuv420p")
            image = frame.to_ndarray(format="bgr24")
            if not cv.imwrite(str(path), image, [cv.IMWRITE_JPEG_QUALITY, 96]):
                raise IOError("frame write")

    speculative = None

    def save(sample, opening=False, predict=False):
        nonlocal gap, missing_motion
        t, frame, delta, edge, detail, light = sample
        path = Path(folder) / f"{len(frames):06}.jpg"
        if predict:
            path = Path(folder) / f"candidate-{count}.jpg"
        if not predict and speculative and speculative["time"] == t:
            frames.append(speculative)
            return
        if writers:
            drain(cfg["sample_slots"] - 1)
            pending.append(writers.submit(write, frame, path))
        else:
            write(frame, path)
        frames.append(
            dict(
                path=str(path),
                time=t,
                width=frame.width,
                height=frame.height,
                probe_delta=delta,
                probe_edge=edge,
                probe_detail=detail,
                probe_light=light,
                opening=opening,
                gap_before=gap,
                missed_motion=missing_motion,
            )
        )
        if predict:
            return frames.pop()
        gap = False
        missing_motion = None

    def flush():
        nonlocal first, middle, motion, emitted, speculative
        if motion is not None:
            save(motion)
        if first is not None:
            if not emitted:
                save(first, opening=begin == 0)
            emitted = False
            # Avoid turning adjacent probes into independent confirmations.
            end = max(
                (s for s in tail if s[0] - first[0] >= 0.22),
                key=lambda s: s[4],
                default=None,
            )
            if end is not None:
                if middle and end[0] - middle[0] >= 0.49:
                    save(middle)
                save(end)
        tail.clear()
        first = middle = motion = speculative = None

    following = getattr(files, "following", False)
    for t, image in probes(files, hz, cfg.get("low_memory", False), backend):
        # Prepare the current middle winner while the stable run continues.
        # Never add a prediction to the selection until flush confirms it.
        predict = (
            following
            and cfg.get("parallel_crops")
            and emitted
            and middle is not None
            and tail[-1][0] - middle[0] >= 0.32
            and (not speculative or speculative["time"] != middle[0])
        )
        if (
            image is None
            or predict
            or (
                following
                and first is not None
                and not emitted
                and tail[-1][0] - begin >= 0.15
            )
        ):
            # Once the opening sharpness window has passed its winner is fixed.
            if first is not None and not emitted and tail[-1][0] - begin >= 0.15:
                save(first, opening=begin == 0)
                emitted = True
            if predict:
                speculative = save(middle, predict=True)
            drain()
            yield dict(
                **({"forecast": speculative} if speculative else {}),
                **({"complete": False} if following else {}),
                frames=frames,
                probes=count,
                rejected=rejected,
                timeline=timeline,
                **({"decoder": backend.backend} if backend.mode != "cpu" else {}),
            )
            if image is None:
                continue
        count += 1
        thumbnail = None
        if cfg.get("spatial_tracking") and cfg.get("optical_flow", True):
            thumbnail = folder / f"probe-{count}.jpg"
            timeline.append(
                dict(
                    time=t, path=str(thumbnail), width=image.width, height=image.height
                )
            )
        small, edge, detail, light, verdict = measure(
            image, cfg, thumbnail, backend.scores, backend.probe_start
        )
        while len(history) > 1 and t - history[1][0] >= 0.24:
            history.popleft()
        delta = max(
            (float(cv.absdiff(small, prev).mean()) / 219 for _, prev in history),
            default=0,
        )
        history.append((t, small))
        if verdict != "pass":
            flush()
            gap = True
            rejected += 1
            if delta > limit:
                missing_motion = t
            continue
        sample = t, image, delta, edge, detail, light
        if delta > limit:
            if first is not None or (motion is not None and t - burst >= 0.45):
                flush()
            if motion is None:
                burst = t
            if motion is None or detail > motion[4]:
                motion = sample
            continue
        if motion is not None:
            flush()
        if first is None:
            begin = t
            first = sample
        elif t - begin < 0.15 and detail > first[4]:
            first = sample
        tail.append(sample)
        while t - tail[0][0] > 0.18:
            prior = tail.popleft()
            if prior[0] - first[0] >= 0.49 and (not middle or prior[4] > middle[4]):
                middle = prior
    flush()
    drain()
    if frames and gap:
        frames[-1]["unclear_end"] = True
    yield dict(
        **({"complete": True} if following else {}),
        frames=frames,
        probes=count,
        rejected=rejected,
        timeline=timeline,
        **({"decoder": backend.backend} if backend.mode != "cpu" else {}),
    )
