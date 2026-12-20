import unittest, tempfile, sys
from inv.runtime import Runtime, spec, check


class TestRuntime(unittest.TestCase):
    def test_incompatible(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(ValueError):
                Runtime({"nodes": {"hands": {"contract": {"version": 2}}}}, t)

    def test_swap(self):
        with tempfile.TemporaryDirectory() as t:
            r = Runtime(
                dict(
                    camera="one",
                    storage="s",
                    nodes={
                        "arms": dict(command=[sys.executable, "tests/alternative.py"])
                    },
                ),
                t,
            )
            try:
                r.begin("s")
                for _ in range(2):
                    self.assertEqual(r.call("arms", frames=[]), {"activity": []})
            finally:
                r.close()

    def test_restart(self):
        with tempfile.TemporaryDirectory() as t:
            r = Runtime(
                dict(
                    camera="a",
                    storage="f",
                    nodes={
                        "arms": {
                            "command": [sys.executable, "tests/flaky.py", t + "/once"]
                        }
                    },
                ),
                t,
            )
            try:
                r.begin("a")
                self.assertEqual(r.call("arms", frames=[]), {"activity": []})
            finally:
                r.close()
