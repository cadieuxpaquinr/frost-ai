import unittest
from itertools import permutations
from random import Random
from inv.association import assign


class Assignment(unittest.TestCase):
    def test_global_optimum_no_forced_match(self):
        rng = Random(42)
        for n, m in [(1, 0), (0, 1), (3, 4), (4, 2), (4, 4)]:
            for _ in range(10):
                w = [[rng.randint(-4, 9) for j in range(m)] for i in range(n)]
                pairs = assign(range(n), range(m), lambda i, j: w[i][j])
                self.assertTrue(all(w[i][j] > 0 for i, j in pairs))
                self.assertEqual(len({i for i, j in pairs}), len(pairs))
                self.assertEqual(len({j for i, j in pairs}), len(pairs))
                best = max(
                    sum(w[i][j] for i, j in enumerate(p) if j < m)
                    for p in permutations(range(m + n), n)
                )
                self.assertEqual(sum(w[i][j] for i, j in pairs), best)
