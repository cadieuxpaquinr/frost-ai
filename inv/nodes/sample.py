from collections import deque
from functools import lru_cache
import cv2 as cv
from pathlib import Path

from inv import telemetry
from inv.replay_media import rotation, upright


def run(data, cfg):
    folder = Path(data["folder"])
    folder.mkdir(exist_ok=True, parents=True)
    if "cursor" not in data:
        return next(steps(data["files"], folder, cfg))
    # One ordered session per sampler worker. Reject lost state on worker restart.
    if data["cursor"] == 0:
        session.cache_clear()
    state = session(folder)
    if state["cursor"] != data["cursor"]:
        raise ValueError("Sampler cursor mismatch")
    if data.get("follow"):
        from inv.nodes.growing import Segments

        if not state["iterator"]:
            state["iterator"] = steps(Segments(Path(data["files"][0])), folder, cfg)
        report = next(state["iterator"])
        state["cursor"] += 1
        if report["complete"]:
            session.cache_clear()
        return report
    if not state["iterator"]:
        state["iterator"] = steps(state["source"], folder, cfg)
    state["files"].extend(data["files"])
    if not data["final"]:
        state["files"].append(None)
    result = next(state["iterator"])
    state["cursor"] += len(data["files"])
    if data["final"]:
        session.cache_clear()
    return result


@lru_cache(maxsize=1)
def session(folder):
    files = deque()

    def incoming():
        while files:
            yield files.popleft()

    return dict(cursor=0, files=files, iterator=None, source=incoming())


def steps(files, folder, cfg):
    if cfg.get("sampling") == "adaptive":
        from inv.nodes.adaptive import steps as adaptive_steps

        yield from adaptive_steps(files, folder, cfg)
        return
    if getattr(files, "following", False):
        yield from growing_fixed(files, folder, cfg)
        return
    angle = rotation(folder)
    frames = []
    offset = 0
    for file in files:
        if file is None:
            yield dict(frames=frames)
            continue
        cap = cv.VideoCapture(file)
        fps = cap.get(cv.CAP_PROP_FPS) or 30
        stride = max(1, round(fps / cfg.get("sample_hz", 4)))
        i = 0
        try:
            while True:
                with telemetry.decode_batch() as batch:
                    while cap.grab():
                        i += 1
                        if batch is not None:
                            batch["frames"] += 1
                        if (i - 1) % stride == 0:
                            ok, x = cap.retrieve()
                            if not ok:
                                raise ValueError("decode error")
                            x = upright(x, angle)
                            if batch is not None:
                                batch["last"] = x
                            break
                    else:
                        break
                path = folder / f"{len(frames):06}.jpg"
                if not telemetry.serial(
                    "sample", x, cv.imwrite, str(path), x, [cv.IMWRITE_JPEG_QUALITY, 96]
                ):
                    raise IOError("frame write")
                frames.append(
                    dict(
                        path=str(path),
                        time=offset + (i - 1) / fps,
                        width=x.shape[1],
                        height=x.shape[0],
                    )
                )
        finally:
            cap.release()
        if not i:
            raise ValueError("no frames in " + file)
        offset += i / fps
    yield dict(frames=frames)


def growing_fixed(files, folder, cfg):
    """Publish fixed-rate views before a stream-copied replay has sealed."""
    from inv.nodes.adaptive import probes
    from inv.nodes.decoder import Decoder

    angle = rotation(folder)
    decoder = Decoder()
    decoder.rotation = angle
    frames = []
    checkpoint = 1
    for t, frame in probes(
        files, cfg.get("sample_hz", 4), cfg.get("low_memory", False), decoder
    ):
        if frame is None:
            continue
        image = upright(frame.to_ndarray(format="bgr24"), angle)
        path = folder / f"{len(frames):06}.jpg"
        if not telemetry.serial(
            "sample", image, cv.imwrite, str(path), image, [cv.IMWRITE_JPEG_QUALITY, 96]
        ):
            raise IOError("frame write")
        frames.append(
            dict(path=str(path), time=t, width=image.shape[1], height=image.shape[0])
        )
        if t >= checkpoint:
            checkpoint = int(t) + 1
            yield dict(frames=frames, complete=False)
    yield dict(frames=frames, complete=True)
