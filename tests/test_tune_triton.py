import unittest

from tools.tune_triton import summarize


class TestSummary(unittest.TestCase):
    def test_pool_requests_and_prefer_fewer_slots_near_peak(self):
        def run(role, n, count, seconds):
            return dict(role=role, slots=n, requests=count, seconds=seconds)

        a, b = summarize(
            [
                run("visual", 8, 100, 1),
                run("visual", 2, 240, 3),
                run("visual", 2, 120, 1),
                run("visual", 4, 98, 1),
                run("detect", 1, 10, 1),
            ]
        )
        self.assertEqual(a["rates"][2], 90)
        self.assertEqual(a["recommended_slots"], 4)
        self.assertEqual(a["peak_slots"], 8)
        self.assertEqual(b["recommended_slots"], 1)
