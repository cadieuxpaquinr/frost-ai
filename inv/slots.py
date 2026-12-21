"""Bounded FIFO admission for independent inference requests."""

from collections import deque
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore, Lock

_creation = Lock()


class Slots:
    def __init__(self, name, workers, depth):
        if (
            type(workers) is not int
            or workers < 1
            or type(depth) is not int
            or depth < 1
        ):
            raise ValueError("slots and queue depth must be positive integers")
        self.capacity = workers + depth
        self.free = BoundedSemaphore(self.capacity)
        self.pool = ThreadPoolExecutor(workers, thread_name_prefix=name)

    def submit(self, fn, *args):
        self.free.acquire()
        try:
            future = self.pool.submit(fn, *args)
        except BaseException:
            self.free.release()
            raise
        future.add_done_callback(lambda _: self.free.release())
        return future

    def map(self, fn, jobs):
        """Limit both pending work and completed results awaiting an earlier item."""
        pending = deque()
        try:
            for job in jobs:
                pending.append(self.submit(fn, job))
                if len(pending) == self.capacity:
                    yield pending.popleft().result()
            while pending:
                yield pending.popleft().result()
        finally:
            for future in pending:
                future.cancel()

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def stage(config, role):
    """One persistent pool per role in a worker with a fixed configuration."""
    sizes = config.get("slots", {})
    workers = (
        sizes.get("ocr_det", 1) + sizes.get("ocr_rec", 1)
        if role == "crop"
        else sizes.get(role, 1)
    )
    with _creation:
        return _pool(role, workers, config.get("queue_depth", 8))


@lru_cache(maxsize=8)
def _pool(role, workers, depth):
    return Slots(role, workers, depth)
