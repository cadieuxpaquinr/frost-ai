"""Offline timed door simulator. Keep supplied files intact."""

from pathlib import Path
import yaml, time, json
from inv.capture import replay
from inv.evaluation import compare, expected_counts
from inv.pipeline import process, lock, pending
from inv.nodes.store import db, latest


def benchmark(cfg, root, path):
    guard = lock(root)
    if pending(root):
        raise ValueError("finish earlier jobs first")
    scenario = yaml.safe_load(Path(path).read_text())
    results = []
    cases = [(s, expected_counts(s)) for s in scenario["sessions"]]
    for s, expected in cases:
        start = float(s.get("open", 0))
        duration = float(s["close"]) - start if "close" in s else None
        if start < 0 or (duration is not None and duration <= 0):
            raise ValueError("invalid open/close interval")
        src = Path(s["source"]).resolve()
        if not src.is_file():
            raise FileNotFoundError(src)
        t0 = time.monotonic()
        job = replay(root, src, cfg, start, duration)
        t = time.monotonic()
        process(cfg, root, job, True)
        con = db(root)
        data = latest(con)
        con.close()
        row = compare(data, expected)
        row.update(
            session=job.name,
            source=src.name,
            capture_seconds=t - t0,
            recording=json.loads((job / "recording.json").read_text()),
            seconds=time.monotonic() - t,
        )
        results.append(row)
    return results
