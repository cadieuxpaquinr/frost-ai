"""Sweep one Triton endpoint at a time using representative image tensors."""

import argparse
import json
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import cv2
import numpy as np

from inv.slots import Slots
from inv.ocr_models import READERS
from inv.triton import benchmark_config, MODELS, check, infer, connect


def tensors(cfg, frames, crops, roles):
    from inv.triton_detect import preprocess
    from inv.triton_ocr import reader
    from inv.nodes.visual import remote_encoder

    result = dict(detect=[], visual=[], ocr_det=[], ocr_rec=[])
    for path in sorted(frames.glob("*.jpg"))[:12] if "detect" in roles else []:
        result["detect"].append(preprocess(cv2.imread(str(path)))[0])

    # Capture the exact tensors produced by the shipping preprocessing paths.
    def collect(config, role, array):
        if len(result[role]) < 32:
            result[role].append(array)
        return infer(config, role, array)

    with patch("inv.triton.infer", collect), patch("inv.triton_ocr.infer", collect):
        visual = remote_encoder(cfg)
        if set(roles) & {"ocr_det", "ocr_rec"}:
            ocr = reader(json.dumps(cfg, sort_keys=True))
        for path in sorted(crops.rglob("*.jpg"))[:32]:
            x = cv2.imread(str(path))
            if "visual" in roles:
                visual(x)
            if set(roles) & {"ocr_det", "ocr_rec"}:
                ocr(x)
    if not all(result[k] for k in roles):
        raise ValueError("Supply frames and product crops containing readable labels")
    return result


def sweep(cfg, role, inputs, workers, requests, depth):
    def stats():
        return connect(cfg).get_inference_statistics(cfg["models"][role])[
            "model_stats"
        ][0]

    def request(i):
        start = perf_counter()
        response = infer(cfg, role, inputs[i % len(inputs)])
        return (perf_counter() - start) * 1000, float(response.max())

    with Slots(role, workers, depth) as queue:
        list(queue.map(request, range(workers)))
        before = stats()
        started = perf_counter()
        timings = list(queue.map(request, range(requests)))
        duration = perf_counter() - started
        after = stats()
    latencies = [t for t, _ in timings]
    return dict(
        role=role,
        slots=workers,
        requests=requests,
        seconds=duration,
        rps=requests / duration,
        p50_ms=float(np.median(latencies)),
        p95_ms=float(np.percentile(latencies, 95)),
        executions=int(after["execution_count"]) - int(before["execution_count"]),
        latencies_ms=latencies,
    )


def summarize(rows, tolerance=0.025):
    """Choose the smallest count close to the highest pooled throughput."""
    grouped = {}
    for row in rows:
        runs = grouped.setdefault(row["role"], {}).setdefault(row["slots"], [])
        runs.append(row)
    for role, counts in grouped.items():
        rates = {
            n: sum(r["requests"] for r in runs) / sum(r["seconds"] for r in runs)
            for n, runs in counts.items()
        }
        peak = max(sorted(rates), key=rates.get)
        chosen = min(n for n in rates if rates[n] >= rates[peak] * (1 - tolerance))
        yield dict(
            role=role,
            peak_slots=peak,
            peak_rps=rates[peak],
            recommended_slots=chosen,
            recommended_rps=rates[chosen],
            rates=rates,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--summarize", type=Path, nargs="+", help="Read saved JSONL sweeps offline"
    )
    parser.add_argument("--frames", type=Path)
    parser.add_argument("--crops", type=Path)
    parser.add_argument("--slots", type=int, nargs="+", default=[1, 2, 3, 4, 6, 8])
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument(
        "--roles", nargs="+", choices=list(MODELS)
    )
    parser.add_argument(
        "--reader",
        choices=sorted(READERS.keys() - {"server"}),
        help="Explicit GPU OCR reader (otherwise follow the Triton profile)",
    )
    args = parser.parse_args()
    if args.summarize:

        def records():
            for path in args.summarize:
                with path.open() as f:
                    yield from map(json.loads, f)

        print(json.dumps(list(summarize(records())), indent=2))
        return
    if not args.frames or not args.crops:
        parser.error("sweeps require --frames and --crops")
    if min(args.slots) < 1 or args.rounds < 1:
        parser.error("slot counts and rounds must be positive")
    cfg = benchmark_config(args.reader)
    available = check(cfg)["models"]
    if args.roles is None:
        args.roles = [role for role in MODELS if role in available]
    elif set(args.roles) - available.keys():
        parser.error("GPU OCR roles require a deployed --reader")
    data = tensors(cfg, args.frames, args.crops, args.roles)
    for role in args.roles:
        inputs = data[role]
        for i in range(args.rounds):
            for n in args.slots if i % 2 == 0 else args.slots[::-1]:
                row = sweep(
                    cfg, role, inputs, n, max(len(inputs), max(args.slots) * 2), 8
                )
                print(json.dumps(dict(row, round=i + 1)), flush=True)


if __name__ == "__main__":
    main()
