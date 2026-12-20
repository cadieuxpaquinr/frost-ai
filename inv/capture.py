"""Live recording runs independently of the serial analysis queue."""

import subprocess, time, json, uuid, os, signal, sys
from pathlib import Path


def write(path, data):
    tmp = path.with_suffix(".tmp" + uuid.uuid4().hex)
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def create(root, source, live=False):
    key = f"{time.time_ns()}-{uuid.uuid4().hex[:8]}"
    job = root / "queue" / key
    job.mkdir(parents=True)
    write(job / "job.json", dict(source=source, live=live, opened=time.time()))
    return job


def record(job, source):
    usb = source.startswith("/dev/video")
    opts = (
        ["-f", "v4l2", "-video_size", "3840x2160", "-framerate", "60"]
        if usb
        else ["-rtsp_transport", "tcp"]
        if source.startswith("rtsp://")
        else ["-re"]
        if Path(source).is_file()
        else []
    )
    codec = ["-c:v", "h264_nvenc", "-g", "60"] if usb else ["-c:v", "copy"]
    with (job / "capture.log").open("w") as log:
        p = subprocess.Popen(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                *opts,
                "-i",
                source,
                "-map",
                "0:v:0",
                *codec,
                "-f",
                "segment",
                "-segment_time",
                "2",
                "-reset_timestamps",
                "1",
                str(job / "%07d.mkv"),
            ],
            stdin=subprocess.PIPE,
            stderr=log,
        )
        try:
            while (
                p.poll() == None and not (job / "close").exists() and os.getppid() != 1
            ):
                time.sleep(0.1)
            if p.poll() == None:
                p.stdin.write(b"q\n")
                p.stdin.flush()
            if p.wait(timeout=12) or not (job / "close").exists():
                raise RuntimeError("capture interrupted")
            (job / "closed").touch()
        finally:
            if p.poll() == None:
                p.kill()
                p.wait()


def serve(cfg, root):
    import threading
    from inv.pipeline import queue, lock, pending

    guard = lock(root)
    for old in pending(root):
        if not (old / "closed").exists():
            (old / "failed").touch()
    stop = threading.Event()
    shutdown = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: shutdown.set())

    thread = threading.Thread(target=queue, args=(cfg, root, stop))
    thread.start()
    active = None
    while thread.is_alive() and not shutdown.is_set():
        if active and active[1].poll() != None:
            job, p = active
            if p.returncode:
                (job / "failed").touch()
            active = None
            (root / "active.json").unlink(missing_ok=True)
        for e in sorted(root.glob("*.door")):
            if e.read_text() == "open" and not active:
                job = create(root, cfg["source"], True)
                active = (
                    job,
                    subprocess.Popen(
                        [sys.executable, "-m", "inv.capture", str(job)],
                        start_new_session=True,
                    ),
                )
                write(root / "active.json", job.name)
            elif e.read_text() == "close" and active:
                (active[0] / "close").touch()
                active[1].wait()
                if active[1].returncode:
                    (active[0] / "failed").touch()
                active = None
                (root / "active.json").unlink(missing_ok=True)
            e.unlink()
        time.sleep(0.1)
    stop.set()
    if active:
        (active[0] / "close").touch()
        if active[1].wait():
            (active[0] / "failed").touch()
        (root / "active.json").unlink(missing_ok=True)
    thread.join()


if __name__ == "__main__":
    job = Path(sys.argv[1])
    record(job, json.loads((job / "job.json").read_text())["source"])
