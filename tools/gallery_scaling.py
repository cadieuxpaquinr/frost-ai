"""Compare exact distinct-SKU selectors without loading a model."""

import argparse
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import numpy as np


def distinct(order, codes, k):
    first = {}
    for i in order:
        first.setdefault(codes[i], i)
        if len(first) == k:
            break
    return list(first.values())


def full(scores, codes, k):
    return distinct(np.argsort(-scores), codes, k)


def partial(scores, codes, k):
    # Include the first excluded score to detect ties across the partition.
    width = max(16, 2 * k)
    if width >= len(scores) or not np.isfinite(scores).all():
        return full(scores, codes, k)
    negative = -scores
    while width < len(scores):
        prefix = np.argpartition(negative, width)[: width + 1]
        order = prefix[np.argsort(negative[prefix])]
        ranked = negative[order]
        if np.any(ranked[:-1] == ranked[1:]):
            # Only a full sort reproduces the worker's unstable tie order.
            break
        found = distinct(order[:-1], codes, k)
        if len(found) == k:
            return found
        width *= 2
    return distinct(np.argsort(negative), codes, k)


def measure(gallery, codes, queries, k=5):
    ratios = {}
    for stage in ("selection", "scoring_and_selection"):
        samples = {full: [], partial: []}
        for i, query in enumerate(queries):
            scores = query @ gallery.T
            expected = full(scores, codes, k)
            # Alternate first mover and warm both methods on the first query.
            for method in (full, partial) if i % 2 else (partial, full):
                start = perf_counter_ns()
                result = method(
                    scores if stage == "selection" else query @ gallery.T, codes, k
                )
                elapsed = perf_counter_ns() - start
                if result != expected:
                    raise AssertionError(f"{method.__name__} disagrees on query {i}")
                if i:
                    samples[method].append(elapsed)
        ratios[stage] = median(samples[full]) / median(samples[partial])
    return {
        "photos": len(codes),
        "skus": len(set(codes)),
        "matrix_bytes": gallery.nbytes,
        "queries": len(queries) - 1,
        "speedup": ratios,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path)
    args = parser.parse_args()
    rng = np.random.default_rng(14)
    queries = rng.standard_normal((42, 1024), dtype=np.float32)
    queries /= np.linalg.norm(queries, axis=1, keepdims=True)
    if args.index:
        with np.load(args.index, allow_pickle=False) as bank:
            refs = bank["gallery"]
            codes = bank["codes"].tolist()
            if (
                refs.dtype != np.float32
                or refs.shape != (len(codes), 1024)
                or not codes
            ):
                parser.error("expected one 1024-dimensional FP32 row per code")
            selected = refs[np.arange(len(queries)) % len(refs)]
            print(json.dumps({"source": "index", **measure(refs, codes, selected)}))
    for size in (1000, 10000, 100000):
        refs = rng.standard_normal((size, 1024), dtype=np.float32)
        refs /= np.sqrt(np.einsum("ij,ij->i", refs, refs))[:, None]
        codes = [str(i // 4) for i in range(size)]
        print(json.dumps({"source": "synthetic", **measure(refs, codes, queries)}))


if __name__ == "__main__":
    main()
