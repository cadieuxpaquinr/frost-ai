"""Measure independent CPU clients of an already running local FROST server."""

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing as mp
import os
import subprocess
import time
import numpy as np
from inv.ocr_models import READERS
from inv.triton import settings, check, connect, infer

SHAPES = {
    "detect": (1, 3, 1333, 750),
    "visual": (1, 3, 256, 256),
    "ocr_det": (1, 3, 320, 320),
    "ocr_rec": (1, 3, 48, 320),
}


def run_client(cfg, role, number, count, gate):
    x = np.random.default_rng(number).random(SHAPES[role], dtype=np.float32)
    if role == "visual":
        x = x.astype(np.float16)
    ref = infer(cfg, role, x)
    gate.wait(timeout=120)
    times = []
    start = time.monotonic()
    for _ in range(count):
        t = time.monotonic()
        y = infer(cfg, role, x)
        times.append((time.monotonic() - t) * 1000)
        if not np.allclose(ref, y, rtol=0.005, atol=0.001):
            raise RuntimeError(f"{role} returned inconsistent outputs")
    return dict(pid=os.getpid(), start=start, end=time.monotonic(), ms=times)


def measure(cfg, role, pool, gate, clients, count):
    def stats():
        return connect(cfg).get_inference_statistics(cfg["models"][role])[
            "model_stats"
        ][0]

    before = stats()
    with subprocess.Popen(
        [
            "nvidia-smi",
            "--query-gpu=memory.used,utilization.gpu",
            "--format=csv,noheader,nounits",
            "-i",
            "0",
            "-lms",
            "100",
        ],
        stdout=subprocess.PIPE,
        text=True,
    ) as monitor:
        try:
            tasks = [
                pool.submit(run_client, cfg, role, i, count, gate)
                for i in range(clients)
            ]
            raw = [t.result() for t in tasks]
        finally:
            monitor.terminate()
            output = monitor.communicate(timeout=10)[0]
    after = stats()
    memory = [
        list(map(int, row.split(",")))
        for row in output.splitlines()
        if row.count(",") == 1
    ]
    elapsed = max(r["end"] for r in raw) - min(r["start"] for r in raw)
    ms = np.array([t for r in raw for t in r["ms"]])
    return dict(
        shape=SHAPES[role],
        clients=len({r["pid"] for r in raw}),
        requests=len(ms),
        model_inferences_with_warmup=int(after["inference_count"])
        - int(before["inference_count"]),
        executions_with_warmup=int(after["execution_count"])
        - int(before["execution_count"]),
        mean_ms=float(ms.mean()),
        p50_ms=float(np.percentile(ms, 50)),
        p95_ms=float(np.percentile(ms, 95)),
        p99_ms=float(np.percentile(ms, 99)),
        requests_per_sec=len(ms) / elapsed,
        peak_gpu_mib=max((m[0] for m in memory), default=None),
        peak_gpu_percent=max((m[1] for m in memory), default=None),
        raw=raw,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", type=int, default=4)
    parser.add_argument("--requests", type=int, default=5)
    parser.add_argument(
        "--reader",
        choices=sorted(READERS.keys() - {"server"}),
        help="Deployed Triton OCR reader (defaults to FROST_OCR_READER or mobile)",
    )
    args = parser.parse_args()
    if args.clients < 1 or args.requests < 1:
        parser.error("positive counts required")
    reader_name = args.reader or os.getenv("FROST_OCR_READER", "mobile")
    if reader_name not in READERS or reader_name == "server":
        parser.error("Select a deployed OCR reader with --reader")
    cfg = settings(reader_name)
    report = check(cfg)
    ctx = mp.get_context("spawn")
    with (
        ctx.Manager() as manager,
        ProcessPoolExecutor(max_workers=args.clients, mp_context=ctx) as pool,
    ):
        gate = manager.Barrier(args.clients)
        report["results"] = {
            k: measure(cfg, k, pool, gate, args.clients, args.requests) for k in SHAPES
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
