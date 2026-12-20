"""Offline timed door simulator. Keep supplied files intact."""

from pathlib import Path
import yaml, time, subprocess, tempfile
from inv.capture import create
from inv.pipeline import process, lock, pending
from inv.nodes.store import db, latest


def benchmark(cfg, root, path):
    guard = lock(root)
    if pending(root):
        raise ValueError("finish earlier jobs first")
    scenario = yaml.safe_load(Path(path).read_text())
    results = []
    for s in scenario["sessions"]:
        start = float(s["open"])
        duration = float(s["close"]) - start
        if start < 0 or duration <= 0:
            raise ValueError("invalid open/close interval")
        src = Path(s["source"]).resolve()
        if not src.is_file():
            raise FileNotFoundError(src)
        job = create(root, str(src), True)
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-ss",
                str(start),
                "-i",
                str(src),
                "-t",
                str(duration),
                "-an",
                "-c:v",
                "ffv1",
                str(job / "0000000.mkv"),
            ],
            check=True,
        )
        (job / "closed").touch()
        t = time.monotonic()
        process(cfg, root, job, True)
        con = db(root)
        data = latest(con)
        con.close()
        from collections import Counter

        actual = Counter(x["sku"] for x in data["inventory"] if x["state"] == "present")
        row = dict(
            session=job.name,
            status=data["status"],
            seconds=time.monotonic() - t,
            counts=actual,
        )
        if "expected" in s:
            expected = Counter(s["expected"])
            row.update(extra=actual - expected, missing=expected - actual)
        results.append(row)
    return results
