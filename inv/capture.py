"""Live recording runs independently of the serial analysis queue."""

import subprocess, time, json, uuid, os, signal, sys
from pathlib import Path
from inv.log import DEV, RELEASE, log
from inv.recorders import settings, plugin
from inv.rtsp import record


def write(path, data):
    tmp = path.with_suffix(".tmp" + uuid.uuid4().hex)
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def create(root, source, live=False, capture=None):
    key = f"{time.time_ns()}-{uuid.uuid4().hex[:8]}"
    job = root / "queue" / key
    job.mkdir(parents=True)
    log(DEV, f"Capture starting session={key}")
    write(
        job / "job.json",
        dict(source=source, live=live, capture=capture, opened=time.time()),
    )
    return job


def replay(
    root, source, cfg, start=0, duration=None, *, job=None, opened=None, on_close=None
):
    job = job or create(root, str(source), True, cfg.get("capture"))
    try:
        record(
            job,
            str(source),
            cfg.get("capture"),
            opened=opened,
            on_close=on_close,
            start=start,
            duration=duration,
            camera=bool(cfg.get("_monitor") or cfg.get("_dev_preview")),
        )
    except BaseException:
        log(RELEASE, f"Capture failed session={job.name}. Check capture.log")
        (job / "failed").touch()
        raise
    return job


def play(root, source, cfg, runtime, start=0, duration=None):
    """Publish a file while consuming it through the live analysis path."""
    from concurrent.futures import ThreadPoolExecutor
    from inv.pipeline import consume
    from inv import telemetry

    opened = time.monotonic()
    job = create(root, str(source), True, cfg.get("capture"))

    if cfg.get("_dev_preview") and telemetry.folder:
        link = telemetry.folder / "camera.jpg"
        link.unlink(missing_ok=True)
        link.symlink_to((job / "camera.jpg").resolve())

    def publish():
        def draining(when):
            nonlocal closed
            closed = when
            if not cfg.get("_monitor"):
                telemetry.emit("phase", name="Draining", timestamp=when)

        closed = None
        replay(
            root,
            source,
            cfg,
            start,
            duration,
            job=job,
            opened=opened,
            on_close=draining,
        )
        return closed

    with ThreadPoolExecutor(max_workers=1) as pool:
        producer = pool.submit(publish)
        try:
            consume(cfg, root, job, runtime)
        except BaseException:
            (job / "failed").touch()
            producer.result()
            raise
        return job, producer.result()


def serve(cfg, root):
    import threading
    from inv.pipeline import queue, lock, pending

    capture = settings(cfg["source"], cfg.get("capture", {}))
    if capture["backend"] == "argus":
        for name in [
            "nvarguscamerasrc",
            "h264parse",
            "matroskamux",
            capture["encoder"],
        ] + (["nvvidconv"] if capture["encoder"] == "x264enc" else []):
            if not plugin(name):
                raise RuntimeError("Missing GStreamer plugin " + name)
    guard = lock(root)
    (root / "release.pid").unlink(missing_ok=True)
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
    log(DEV, "Waiting for door events")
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
                (job / "managed").touch()
                active = (
                    job,
                    subprocess.Popen(
                        [
                            sys.executable,
                            "-m",
                            "inv.capture",
                            str(job),
                            *(["--camera"] if cfg.get("_monitor") else []),
                        ],
                        start_new_session=True,
                    ),
                )
                write(root / "active.json", job.name)
            elif e.read_text() == "close" and active:
                log(DEV, f"Door closed session={active[0].name}")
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
    log(DEV, "Capture service stopped")


if __name__ == "__main__":
    from inv.privileges import harden

    harden()
    job = Path(sys.argv[1])
    meta = json.loads((job / "job.json").read_text())
    record(job, meta["source"], meta.get("capture"), camera="--camera" in sys.argv)
