import threading
import unittest
from inv.slots import Slots


class SlotTest(unittest.TestCase):
    def test_backpressure_and_order(self):
        gate = threading.Event()
        both = threading.Barrier(3)
        entered = threading.Event()

        def work(i):
            if i < 2:
                both.wait(timeout=3)
                gate.wait(timeout=3)
            return i

        def push(pool):
            f = pool.submit(work, 3)
            entered.set()
            self.assertEqual(f.result(), 3)

        with Slots("check", 2, 1) as pool:
            head = [pool.submit(work, i) for i in range(3)]
            both.wait(timeout=3)
            t = threading.Thread(target=push, args=(pool,))
            t.start()
            self.assertFalse(entered.wait(0.05))
            gate.set()
            t.join(3)
            self.assertTrue(entered.is_set())
            self.assertEqual([f.result() for f in head], [0, 1, 2])
            self.assertEqual(list(pool.map(work, range(5, 15))), list(range(5, 15)))

    def test_error_does_not_leak_permits(self):
        with Slots("test", 1, 1) as pool:
            with self.assertRaises(ZeroDivisionError):
                list(pool.map(lambda x: 1 / x, [0, 1, 2]))
            self.assertEqual(list(pool.map(int, range(4))), list(range(4)))

    def test_config(self):
        import os
        from unittest.mock import patch
        from inv.triton import concurrency

        with patch.dict(
            os.environ, FROST_TRITON_VISUAL_SLOTS="3", FROST_TRITON_QUEUE_DEPTH="7"
        ):
            cfg = concurrency(dict(slots=dict(visual=1, detect=2)))
            self.assertEqual(
                cfg["slots"], dict(visual=3, detect=2, ocr_det=1, ocr_rec=1)
            )
            self.assertEqual(cfg["queue_depth"], 7)
        for v in ({"detect": 0}, {"ocr": 2}, {"ocr_det": 1.3}, {"visual": True}):
            with self.assertRaises(ValueError):
                concurrency({"slots": v})
