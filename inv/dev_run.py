"""Run a private development replay in a fresh process, without evaluation labels."""

import json
import os
from pathlib import Path
import traceback

from inv import master, telemetry
from inv.capture import play
from inv.log import DEV, configure, log
from inv.pipeline import lock, session_runtime
from inv.profiles import load
from inv.triton import check


def stages(c):
    slots = c["triton"]["slots"]
    result = {
        **({"probe": 1} if c.get("sampling") == "adaptive" else {}),
        "hands": 1,
        "detect": slots["detect"],
        "barcode": 1,
        "visual": slots["visual"],
    }
    if not c.get("hands", True):
        del result["hands"]
    if c["ocr_backend"] == "cpu":
        result["ocr_cpu"] = c["ocr_workers"]
    else:
        result.update(
            crop=slots["ocr_det"] + slots["ocr_rec"],
            ocr_det=slots["ocr_det"],
            ocr_rec=slots["ocr_rec"],
        )
    return result


def run(folder):
    cfg = load("triton")
    configure(cfg["log_level"])
    c = cfg["settings"]
    dev = master.document().get("development", {})
    c["gallery"] = os.getenv("FROST_GALLERY") or dev.get(
        "gallery", c.get("gallery", "state/fridge/index")
    )
    jobs = json.loads((folder / "jobs.json").read_text())
    total = sum(map(len, jobs))
    telemetry.emit(
        "init", lookups=True, stages=stages(c), total=total, reader=c["reader"]
    )
    check(c["triton"])
    index = 0
    for i, group in enumerate(jobs):
        cfg.update(state=str(folder), storage=f"scenario-{i + 1}")
        root = folder / cfg["storage"]
        root.mkdir()
        with lock(root), session_runtime(cfg, root) as runtime:
            for source in group:
                index += 1
                log(DEV, f"Dashboard clip {index}/{total} scenario={i + 1}")
                telemetry.emit(
                    "clip", name=Path(source).name, index=index, scenario=i + 1
                )
                job, _ = play(root, source, cfg, runtime)
                telemetry.emit("complete", session=job.name)


if __name__ == "__main__":
    try:
        run(telemetry.folder)
    except Exception as exc:
        traceback.print_exc()
        telemetry.emit("error", message=f"{type(exc).__name__}: {str(exc)[:180]}")
        raise SystemExit(1)
    log(DEV, "Dashboard run complete")
    telemetry.emit("end")
