"""Linux notifications for trace writers, atomic camera updates and worker exits."""

import ctypes
import os
import selectors
import struct

libc = ctypes.CDLL(None, use_errno=True)
HEADER = struct.Struct("iIII")
MODIFY, CLOSE_WRITE, MOVED_FROM, MOVED_TO = 2, 8, 64, 128
CREATE, DELETE, DELETE_SELF, MOVE_SELF = 256, 512, 1024, 2048
OVERFLOW, IGNORED = 16384, 32768
MASK = (
    MODIFY
    | CLOSE_WRITE
    | MOVED_FROM
    | MOVED_TO
    | CREATE
    | DELETE
    | DELETE_SELF
    | MOVE_SELF
)


def checked(result):
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return result


class Notifications:
    """One blocking selector per development listener. No worker-side IPC."""

    def __init__(self):
        self.fd = checked(libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC))
        self.wake = os.eventfd(0, os.EFD_NONBLOCK | os.EFD_CLOEXEC)
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.fd, selectors.EVENT_READ)
        self.selector.register(self.wake, selectors.EVENT_READ)
        self.paths = {}
        self.processes = {}

    def subscribe(self, paths, pids):
        # Install parent watches before enumerating children. Callers then
        # read the current state, covering any writes before registration.
        for path in paths:
            if path in self.paths:
                continue
            try:
                self.paths[path] = checked(
                    libc.inotify_add_watch(self.fd, os.fsencode(path), MASK)
                )
            except FileNotFoundError:
                continue
        for path in self.paths.keys() - paths:
            wd = self.paths.pop(path)
            if wd not in self.paths.values():
                libc.inotify_rm_watch(self.fd, wd)
        for pid in self.processes.keys() - pids:
            fd = self.processes.pop(pid)
            self.selector.unregister(fd)
            os.close(fd)
        for pid in pids - self.processes.keys():
            try:
                fd = os.pidfd_open(pid)
            except ProcessLookupError:
                continue
            self.processes[pid] = fd
            self.selector.register(fd, selectors.EVENT_READ, pid)

    def notify(self):
        os.eventfd_write(self.wake, 1)

    def wait(self, timeout=None):
        events = set()
        for key, _ in self.selector.select(timeout):
            if key.fd == self.wake:
                os.eventfd_read(self.wake)
                events.add("signal")
            elif key.fd == self.fd:
                data = os.read(self.fd, 65536)
                pos = 0
                while pos < len(data):
                    wd, mask, _, size = HEADER.unpack_from(data, pos)
                    pos += HEADER.size
                    name = os.fsdecode(data[pos : pos + size].partition(b"\0")[0])
                    pos += size
                    if mask & OVERFLOW:
                        events.add("overflow")
                    if mask & IGNORED:
                        for path in list(self.paths):
                            if self.paths[path] == wd:
                                del self.paths[path]
                                events.add("sources")
                    elif mask & (DELETE_SELF | MOVE_SELF):
                        events.add("sources")
                    elif name == "events.jsonl" and mask & (MODIFY | MOVED_TO | DELETE):
                        events.add("trace")
                    elif (
                        name in ("camera.jpg", "closed", "events.jsonl")
                        and mask & CREATE
                    ):
                        events.add("sources")
                    elif name in ("camera.jpg", "closed") and mask & (
                        MOVED_TO | CLOSE_WRITE | DELETE | CREATE
                    ):
                        events.add("camera")
                    elif name in (
                        "latest",
                        "ready",
                        ".local-profiles",
                    ) or name.startswith(("live-", "session-")):
                        events.add("sources")
                    elif name.endswith(".yaml") and mask & (
                        MOVED_TO | CLOSE_WRITE | DELETE
                    ):
                        events.add("config")
            else:
                events.add(key.data)
        return events

    def close(self):
        self.selector.close()
        for fd in [self.fd, self.wake, *self.processes.values()]:
            os.close(fd)
