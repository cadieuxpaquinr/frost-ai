"""Live recording runs independently of the serial analysis queue."""

import subprocess, time, json, uuid, os, signal, sys
from pathlib import Path
from inv.recorders import settings, command, inspect_clip, plugin


def write(path, data):
    tmp = path.with_suffix(".tmp" + uuid.uuid4().hex)
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def create(root, source, live=False, capture=None):
    key = f"{time.time_ns()}-{uuid.uuid4().hex[:8]}"
    job = root / "queue" / key
    job.mkdir(parents=True)
    write(
        job / "job.json",
        dict(source=source, live=live, capture=capture, opened=time.time()),
    )
    return job


def record(job, source, capture=None, synthetic=False):
    c = settings(source, capture or {})
    gst = c["backend"] == "argus"
    with (job / "capture.log").open("w") as log:
        p = subprocess.Popen(
            command(source, c, job, synthetic),
            stdout=log,
            stdin=subprocess.PIPE,
            stderr=log,
        )
        try:
            while (
                p.poll() == None and not (job / "close").exists() and os.getppid() != 1
            ):
                time.sleep(0.1)
            if p.poll() == None:
                if gst:
                    p.send_signal(signal.SIGINT)
                else:
                    p.stdin.write(b"q\n")
                    p.stdin.flush()
            if p.wait(timeout=12) or not (job / "close").exists():
                raise RuntimeError("capture interrupted")
            inspect_clip(job, c, gst or source.startswith("/dev/video"))
            (job / "closed").touch()
        finally:
            if p.poll() == None:
                p.kill()
                p.wait()


def serve(cfg, root):
    import threading
    from inv.pipeline import queue, lock, pending

    capture = settings(cfg["source"], cfg.get("capture", {}))
    if capture["backend"] == "argus":
        for name in [
            "nvarguscamerasrc",
            "h264parse",
            "splitmuxsink",
            "matroskamux",
            capture["encoder"],
        ] + (["nvvidconv"] if capture["encoder"] == "x264enc" else []):
            if not plugin(name):
                raise RuntimeError("Missing GStreamer plugin " + name)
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
                job = create(root, cfg["source"], True, capture)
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
    meta = json.loads((job / "job.json").read_text())
    record(job, meta["source"], meta.get("capture"))
