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
