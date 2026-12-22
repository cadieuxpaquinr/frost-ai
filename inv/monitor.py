"""Transient telemetry for external FROST sessions, including warm workers."""

from contextlib import contextmanager
import os
import fcntl
from pathlib import Path
from tempfile import TemporaryDirectory

from inv import telemetry


@contextmanager
def publisher(cfg):
    """Give long-lived workers one stable path across successive door sessions."""
    root = cfg.get("_monitor")
    if not root:
        yield
        return
    base = Path(root).resolve()
    base.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=base, prefix=f"live-{os.getpid()}-") as tmp:
        link = Path(tmp) / "current"
        cfg["_live_path"] = str(link)
        original = telemetry.folder
        if not original:
            telemetry.folder = link
            os.environ["FROST_TRACE_DIR"] = str(link)
        try:
            yield
        finally:
            cfg.pop("_live_path", None)
            if not original:
                telemetry.folder = None
                os.environ.pop("FROST_TRACE_DIR", None)


@contextmanager
def session(cfg, job):
    if not cfg.get("_live_path") or not telemetry.folder:
        yield
        return
    from inv.dev_run import stages
    from inv.flow import concurrent_readers

    c = cfg["settings"]
    link = Path(cfg["_live_path"])
    with TemporaryDirectory(dir=link.parent, prefix="session-") as tmp:
        link.symlink_to(tmp)
        offset = 0
        if telemetry.folder != link:
            # Keep explicit traces intact and skip earlier sessions when attaching.
            events = telemetry.folder.resolve() / "events.jsonl"
            offset = events.stat().st_size if events.exists() else 0
            (Path(tmp) / "events.jsonl").symlink_to(events)
            (Path(tmp) / "images").symlink_to(events.parent)
        try:
            telemetry.emit(
                "init",
                concurrent=concurrent_readers(cfg),
                stages=stages(c),
                reader=c["reader"],
                total=1,
                lookups=True,
            )
            telemetry.emit("clip", name=cfg["storage"], scenario=1, index=1)
            (Path(tmp) / "camera.jpg").symlink_to((job / "camera.jpg").resolve())
            for name in ("draining", "closed"):
                (Path(tmp) / name).symlink_to((job / name).resolve())
            (Path(tmp) / "offset").write_text(str(offset))
            (Path(tmp) / "ready").touch()
            yield
        finally:
            link.unlink(missing_ok=True)


def active(root):
    for marker in root.glob("live-*/session-*/ready"):
        try:
            pid = int(marker.parent.parent.name.split("-")[1])
            if Path(f"/proc/{pid}").exists():
                yield marker.parent
        except (IndexError, ValueError):
            continue


def listening(base):
    try:
        with (base / "dashboard.lock").open("r") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False
