"""Read append-only Matroska clusters without treating a short read as EOF."""

from contextlib import contextmanager
import time
import av


class Segment:
    def __init__(self, path):
        self.path = path
        self.next = path.with_name(f"{int(path.stem) + 1:07}.mkv")
        self.closed = path.parent / "closed"
        self.failed = path.parent / "failed"
        self.cancelled = path.parent / "cancel-sampler"

    def sealed(self):
        if self.cancelled.exists() or self.failed.exists():
            raise RuntimeError("Sampler interrupted during RTSP capture")
        return self.closed.exists() or self.next.exists()


class Segments:
    following = True

    def __init__(self, first):
        self.first = first

    def __iter__(self):
        segment = Segment(self.first)
        while True:
            yield segment
            while not segment.sealed():
                time.sleep(0.01)
            if not segment.next.exists():
                return
            yield None
            segment = Segment(segment.next)


class Reader:
    # PyAV treats a seekable file's current size as final. Expose only read.
    def __init__(self, handle, segment):
        self.handle = handle
        self.segment = segment

    def read(self, size):
        while True:
            data = self.handle.read(size)
            if data:
                return data
            if self.segment.sealed():
                # The producer can append its last bytes between read and seal.
                return self.handle.read(size)
            time.sleep(0.01)


@contextmanager
def open_segment(file):
    if isinstance(file, Segment):
        with file.path.open("rb") as handle:
            options = {"probesize": "32768", "analyzeduration": "1"}
            with av.open(
                Reader(handle, file), format="matroska", options=options
            ) as source:
                yield source
    else:
        with av.open(file) as source:
            yield source
