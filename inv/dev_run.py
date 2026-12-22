"""Run a private development replay in a fresh process, without evaluation labels."""

import json
import os
from pathlib import Path
import traceback

from inv import master, telemetry
from inv.capture import play
from inv.flow import concurrent_readers
from inv.log import DEV, configure, log
from inv.pipeline import lock, session_runtime
from inv.profiles import load
from inv.triton import check


def stages(c):
    slots = c.get("triton", {}).get("slots", {"detect": 1, "visual": 1})
    result = {
        "decode": 1,
        **({"probe": 1} if c.get("sampling") == "adaptive" else {}),
        "sample": (c.get("sample_slots") or 1)
        if c.get("sampling") == "adaptive"
        else 1,
        "hands": 1,
        "detect": slots["detect"],
        "barcode": 1,
        "visual": slots["visual"],
    }
    if not c.get("hands", True):
        del result["hands"]
    for name in ("pose", "arms"):
        if c.get(name, True):
            result[name] = 1
    if not c.get("triton"):
        result["ocr"] = 1
    elif c["ocr_backend"] == "cpu":
        result["ocr_cpu"] = c["ocr_workers"]
    else:
        result.update(
            crop=slots["ocr_det"] + slots["ocr_rec"],
            ocr_det=slots["ocr_det"],
            ocr_rec=slots["ocr_rec"],
        )
    return result


def inventory_file(value):
    import sqlite3
    from contextlib import closing

    path = Path(value).expanduser().resolve()
    if path.is_dir():
        path /= "inventory.sqlite"
    if not path.is_file() or path.name != "inventory.sqlite":
        raise ValueError(
            "Select an existing FROST inventory folder or inventory.sqlite"
        )
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
            source.execute("select id, final, stamp, data from sessions limit 1")
    except sqlite3.Error as exc:
        raise ValueError("Invalid FROST inventory") from exc
    return path


def copy_inventory(value, root):
    import sqlite3
    from contextlib import closing

    path = inventory_file(value)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(root / "inventory.sqlite")) as target:
            source.backup(target)


def run(folder):
    from inv.benchmarks import snapshot

    previous = folder / "restore.json"
    saved = json.loads(previous.read_text()) if previous.exists() else None
    cfg = saved["config"] if saved else load()
    configure(cfg["log_level"])
    c = cfg["settings"]
    dev = master.document().get("development", {})
    c["gallery"] = (
        c["gallery"]
        if saved
        else os.getenv("FROST_GALLERY")
        or dev.get("gallery", c.get("gallery", "state/fridge/index"))
    )
    seed = saved["seed"] if saved else dev.get("inventory")
    meta = snapshot(folder, cfg, seed, saved)
    cfg["_dev_preview"] = True
    jobs = json.loads((folder / "jobs.json").read_text())
    total = sum(map(len, jobs))
    telemetry.emit(
        "init",
        meta=meta,
        concurrent=concurrent_readers(cfg),
        lookups=True,
        stages=stages(c),
        total=total,
        reader=c["reader"],
    )
    if c.get("triton"):
        check(c["triton"])
    index = 0
    for i, group in enumerate(jobs):
        cfg.update(state=str(folder), storage=f"scenario-{i + 1}")
        root = folder / cfg["storage"]
        root.mkdir()
        if seed:
            copy_inventory(seed, root)
        with lock(root), session_runtime(cfg, root) as runtime:
            for source in group:
                index += 1
                log(DEV, f"Dashboard clip {index}/{total} scenario={i + 1}")
                telemetry.emit(
                    "clip", name=Path(source).name, index=index, scenario=i + 1
                )
                job, _ = play(root, source, cfg, runtime)
                recording = json.loads((job / "recording.json").read_text())
                telemetry.emit(
                    "complete",
                    session=job.name,
                    media=recording["replay"]["seconds"],
                    capture=recording["capture_seconds"],
                    direct=recording["replay"]["direct"],
                )


if __name__ == "__main__":
    from inv.privileges import harden

    harden()
    try:
        run(telemetry.folder)
    except Exception as exc:
        traceback.print_exc()
        telemetry.emit("error", message=f"{type(exc).__name__}: {str(exc)[:180]}")
        raise SystemExit(1)
    log(DEV, "Dashboard run complete")
    telemetry.emit("end")
