"""Offline timed door simulator. Keep supplied files intact."""

from pathlib import Path
import math, yaml, time, json
from inv.capture import replay
from inv.evaluation import compare, expected_counts
from inv.pipeline import process, lock, pending, session_runtime
from inv.nodes.store import db, latest


def benchmark(cfg, root, path):
    with lock(root):
        return _benchmark(cfg, root, path)


def _benchmark(cfg, root, path):
    if pending(root):
        raise ValueError("finish earlier jobs first")
    scenario = yaml.safe_load(Path(path).read_text())
    # Fail before mutating inventory if a later case has an invalid fixture.
    cases = []
    for s in scenario["sessions"]:
        start = float(s.get("open", 0))
        duration = float(s["close"]) - start if "close" in s else None
        if (
            not math.isfinite(start)
            or start < 0
            or (duration is not None and (not math.isfinite(duration) or duration <= 0))
        ):
            raise ValueError("invalid open/close interval")
        src = Path(s["source"]).resolve()
        if not src.is_file():
            raise FileNotFoundError(src)
        cases.append((src, start, duration, expected_counts(s)))
    start = time.monotonic()
    with session_runtime(cfg, root) as runtime:
        setup = time.monotonic() - start
        results = _run(cfg, root, cases, runtime)
        if results:
            results[0]["setup_seconds"] = setup
        return results


def _run(cfg, root, cases, runtime):
    results = []
    for src, start, duration, expected in cases:
        t0 = time.monotonic()
        job = replay(root, src, cfg, start, duration)
        t = time.monotonic()
        try:
            process(cfg, root, job, True, runtime)
        except Exception:
            (job / "failed").touch()
            raise
        con = db(root)
        data = latest(con)
        con.close()
        row = compare(data, expected)
        row.update(
            probes=data.get("probe_count"),
            rejected=data.get("rejected_count"),
            retained=data.get("frame_count"),
            selected=len(data.get("views", [])),
            session=job.name,
            source=src.name,
            capture_seconds=t - t0,
            recording=json.loads((job / "recording.json").read_text()),
            seconds=time.monotonic() - t,
        )
        results.append(row)
    return results
