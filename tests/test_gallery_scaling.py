import base64
import unittest
from unittest.mock import patch

import numpy as np

from inv.nodes import visual
from tools.gallery_scaling import full, measure, partial


class Selection(unittest.TestCase):
    def test_reference_matches_worker(self):
        scores = np.arange(128, dtype=np.float32)
        scores[-8:] = 128
        codes = [str(i // 3) for i in range(len(scores))]
        meta = {code: [code, "name", "size"] for code in codes}
        vector = base64.b64encode(np.array([1], dtype="<f4").tobytes()).decode()
        data = {
            "tracks": [{"views": [{"crop": "x"}], "count": 1}],
            "codes": [[]],
            "vectors": {"x": vector},
        }
        with patch.object(
            visual, "catalog", return_value=(codes, scores[:, None], meta)
        ):
            result = visual.run(data, {"catalog_top_k": 5})
        rows = full(scores, codes, 5)
        self.assertEqual(
            result["matches"][0],
            [
                {"code": codes[i], "score": float(scores[i]), "meta": meta[codes[i]]}
                for i in rows
            ],
        )
        self.assertEqual(partial(scores, codes, 5), rows)

    def test_duplicate_leaders_and_boundary_ties(self):
        scores = -np.arange(128, dtype=np.float32)
        codes = ["same"] * 61 + list(range(67))
        self.assertEqual(partial(scores, codes, 5), [0, 61, 62, 63, 64])
        scores[63:71] = scores[63]
        self.assertEqual(partial(scores, codes, 5), full(scores, codes, 5))
        self.assertEqual(partial(scores, ["same"] * 128, 5), [0])

    def test_random_and_small_inputs(self):
        rng = np.random.default_rng(14)
        for size in (0, 1, 5, 16, 17, 32, 100, 1000):
            codes = rng.integers(0, 20, size).tolist()
            for _ in range(20):
                scores = rng.standard_normal(size, dtype=np.float32)
                for k in (1, 5, 21):
                    for values in (scores, scores.round()):
                        self.assertEqual(
                            partial(values, codes, k), full(values, codes, k)
                        )

    def test_report_counts_references_separately(self):
        refs = np.eye(25, dtype=np.float32)
        report = measure(refs, [i // 5 for i in range(25)], refs[:4])
        self.assertEqual(
            (
                report["photos"],
                report["skus"],
                report["matrix_bytes"],
                report["queries"],
            ),
            (25, 5, 2500, 3),
        )
        self.assertEqual(set(report["speedup"]), {"selection", "scoring_and_selection"})
