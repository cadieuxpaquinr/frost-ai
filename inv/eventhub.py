"""One producer of latest-state snapshots shared by all dev GUI clients."""

import threading
import time
from pathlib import Path

import yaml

from inv.dashboard import Timeline, Updates
from inv.notifications import Notifications


class EventHub:
    def __init__(self, dashboard, console=None):
        self.dashboard = dashboard
        self.console = console
        self.server = None
        self.watch = Notifications()
        self.changed = threading.Condition()
        self.revision = 0
        self.closed = False
        self.snapshots = {}
        self.cameras = {}
        self.expiries = {}
        self.exited = set()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        if console:
            self.health = threading.Thread(target=self.check_health, daemon=True)
            self.health.start()

    def check_health(self):
        # Triton has no readiness event stream. Never make the trace reader
        # or a viewer wait on a network health check.
        while not self.closed:
            refresh = self.console.changed.is_set() or self.server is None
            self.console.changed.clear()
            try:
                status = (
                    self.console.status()
                    if refresh
                    else dict(self.server, triton=self.console.triton_status())
                )
                if getattr(self.console, "azure", None) is not None:
                    status["azure"] = self.console.azure
            except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as exc:
                from inv.log import RELEASE, log

                log(RELEASE, f"Dashboard health check failed: {exc}")
            else:
                with self.changed:
                    if status != self.server:
                        self.server = status
                        if self.snapshots:
                            self.revision += 1
                            self.changed.notify_all()
            self.console.changed.wait(2)

    def close(self):
        with self.changed:
            self.closed = True
            self.changed.notify_all()
        self.watch.notify()
        self.thread.join()
        if self.console:
            self.console.changed.set()
            self.health.join()
        self.watch.close()

    def subscribe(self):
        d = self.dashboard
        paths = {d.root, Path.cwd(), Path.cwd() / ".local-profiles"}
        pids = set()
        if d.proc and d.proc.poll() is None:
            pids.add(d.proc.pid)
        if d.timeline:
            paths.add(d.timeline.folder)
        # Register each level before enumerating the next, including sessions
        # created while attaching to a long-lived CLI publisher.
        self.watch.subscribe(paths | set(self.watch.paths), set(self.watch.processes))
        publishers = set(d.root.glob("live-*"))
        paths.update(publishers)
        self.watch.subscribe(paths | set(self.watch.paths), set(self.watch.processes))
        for folder in publishers:
            paths.update(folder.glob("session-*"))
        self.watch.subscribe(paths | set(self.watch.paths), set(self.watch.processes))
        self.exited.intersection_update(publishers)
        for key, timeline in list(d.sources().items()):
            if timeline.folder.parent in self.exited:
                del d.live[key]
            else:
                pids.add(int(timeline.folder.parent.name.split("-")[1]))
        for folder in paths.copy():
            if (
                folder.name.startswith("session-")
                or d.timeline
                and folder == d.timeline.folder
            ):
                for name in ("camera.jpg", "draining", "closed", "events.jsonl"):
                    link = folder / name
                    if link.is_symlink():
                        paths.add(link.resolve().parent)
        self.watch.subscribe(paths, pids)

    def recover(self):
        # Kernel queue overflow can hide a directory replacement as well
        # as individual writes. Rebuild subscriptions and replay durable data.
        with self.dashboard.lock:
            self.watch.subscribe(set(), set())
            self.cameras.clear()
            self.dashboard.live.clear()
            if self.dashboard.timeline:
                self.dashboard.timeline = Timeline(self.dashboard.timeline.folder)
            if self.console:
                self.console.changed.set()

    def collect(self, topology):
        d = self.dashboard
        with d.lock:
            if topology:
                self.subscribe()
            snapshots = {"dev": d.replay_status()}
            names = {}
            for key, t in list(d.live.items()):
                try:
                    status = t.status(d.limit, True)
                    closed = t.close_marker()
                    if closed.exists():
                        status.update(
                            phase="Draining",
                            post_close=max(0, time.time() - closed.stat().st_mtime),
                        )
                    snapshots[key] = status
                    names[key] = status.get("name", key)
                except FileNotFoundError:
                    continue
            self.expiries.clear()
            for key, s in snapshots.items():
                s["_stamp"] = time.monotonic()
                timeline = d.timeline if key == "dev" else d.live[key]
                if timeline:
                    s["trace_revision"] = str(timeline.offset)
                    if s["running"]:
                        for name in s["stages"]:
                            self.expiries[s["run"], name] = tuple(
                                sorted(t + 1 for t in timeline.stages[name].recent)
                            )
                camera = self.cameras.setdefault(key, Updates())
                s.update(sources=names, camera=camera.camera(d.camera(s)))
            for key in self.cameras.keys() - snapshots.keys():
                del self.cameras[key]
            snapshots["auto"] = snapshots[next(iter(names), "dev")]
            return snapshots

    def publish(self, snapshots):
        with self.changed:
            self.snapshots = snapshots
            self.revision += 1
            self.changed.notify_all()

    def wait(self, revision, source, timeout=5):
        with self.changed:
            self.changed.wait_for(
                lambda: self.closed or self.revision != revision, timeout
            )
            if self.closed:
                raise ConnectionAbortedError
            if self.revision == revision:
                return revision, None
            status = self.snapshots.get(source, self.snapshots["dev"]).copy()
            age = time.monotonic() - status.pop("_stamp")
            if status["running"]:
                status["elapsed"] += age
                if status["phase"] == "Draining":
                    status["post_close"] += age
            if self.server:
                status["server"] = self.server
            return self.revision, status

    def run(self):
        try:
            self._run()
        finally:
            with self.changed:
                self.closed = True
                self.changed.notify_all()

    def _run(self):
        events = {"sources"}
        deadline = None
        while not self.closed:
            if events:
                if "overflow" in events:
                    self.recover()
                if "config" in events and self.console:
                    self.console.changed.set()
                topology = bool(
                    events & {"sources", "overflow", "config"}
                    or any(isinstance(v, int) for v in events)
                )
                for pid in events:
                    if isinstance(pid, int):
                        self.exited.update(self.dashboard.root.glob(f"live-{pid}-*"))
                snapshots = self.collect(topology)
                self.publish(snapshots)
            else:
                # A request aged out of the one-second rate window. Only
                # update in-memory counters, without checking any files.
                snapshots = {}
                for key, status in self.snapshots.items():
                    stages = {}
                    for name, row in status["stages"].items():
                        k = status.get("run"), name
                        recent = tuple(
                            t for t in self.expiries.get(k, ()) if t > time.monotonic()
                        )
                        self.expiries[k] = recent
                        stages[name] = dict(row, actual=len(recent))
                    snapshots[key] = dict(status, stages=stages)
                self.publish(snapshots)
            deadline = min(
                (times[0] for times in self.expiries.values() if times), default=None
            )
            while not self.closed:
                events = self.watch.wait(
                    None if deadline is None else max(0, deadline - time.monotonic())
                )
                if events or deadline is not None and time.monotonic() >= deadline:
                    break
