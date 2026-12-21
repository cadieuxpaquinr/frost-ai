"""Ordered, bounded handoffs between independent node processes."""

from collections import deque
from itertools import cycle, groupby, count

from inv import telemetry
from inv.runtime import Runtime, stages
from inv.slots import Slots


class Lane:
    """Keep the REQ socket on its owning thread for the entire session."""

    def __init__(self, owner, node, depth, suffix=""):
        self.runtime = Runtime(owner.cfg, owner.root, suffix)
        self.queue = Slots(node + suffix, 1, depth)
        self.node = node

    def close(self):
        try:
            self.queue.submit(self.runtime.close).result()
        finally:
            self.queue.close()

    def submit(self, context, dependencies=(), initial=None, ids=None, preview=None):
        def work():
            r = self.runtime
            r.session, r.correlation, r.parent = context
            data = initial or {}
            if self.node == "track":
                data["segments"] = []
                for dep in dependencies:
                    r.parent, frame = dep.result()
                    data["segments"].extend(frame["segments"])
            elif dependencies:
                r.parent, data = dependencies[0].result()
            payload = {k: data[k] for k in stages[self.node][0].split()}
            output = r.call(self.node, **payload)
            if self.node == "fusion" and preview:
                telemetry.preview(preview, output["items"])
            if self.node == "track":
                for track in output["tracks"]:
                    track["id"] = next(ids)
            if self.node in ("barcode", "visual", "ocr"):
                output = {**data, **output}
            return r.parent, output

        monitor = None
        if telemetry.folder and self.node == "detect":
            monitor = (
                "detect",
                initial["views"][0]["path"],
                int(self.runtime.suffix[1:]),
            )
        return self.queue.submit(work, monitor=monitor)


class Flow:
    downstream = ("barcode", "visual", "ocr", "fusion")

    def __init__(self, owner):
        self.owner = owner
        cfg = owner.cfg["settings"]["triton"]
        self.depth = cfg["queue_depth"]
        self.detectors = [
            Lane(owner, "detect", self.depth, f"-{i}")
            for i in range(cfg["slots"]["detect"])
        ]
        self.lanes = {
            k: Lane(owner, k, self.depth)
            for k in ("segment", "track", *self.downstream)
        }

    def close(self):
        for lane in [*self.detectors, *self.lanes.values()]:
            lane.close()

    def run(self, views, cache=None, candidate=None):
        context = self.owner.session, self.owner.correlation, self.owner.parent
        for node in ("visual", "fusion"):
            self.lanes[node].runtime.history = self.owner.history
        detectors = cycle(self.detectors)
        ids = count()
        pending = deque()
        items = []

        def crop(view):
            key = (view["group"], view.get("path"))
            if cache is not None and key in cache:
                return cache[key]
            detected = next(detectors).submit(context, initial={"views": [view]})
            result = self.lanes["segment"].submit(context, [detected])
            if cache is not None:
                cache[key] = result
            return result

        def collect():
            self.owner.parent, result = pending.popleft().result()
            items.extend(result["items"])

        # Tracks only link views in the same stable interval. Wait for that
        # interval in timestamp order while detection advances into the next.
        for _, group in groupby(views, key=lambda v: v["group"]):
            crops = []
            for view in group:
                crops.append(crop(view))
            previous = self.lanes["track"].submit(context, crops, ids=ids)
            for k in self.downstream:
                previous = self.lanes[k].submit(context, [previous], preview=view)
            pending.append(previous)
            if len(pending) >= self.depth + 1:
                collect()
        # The first view is fixed before the stable interval ends. Only detect
        # and crop it here. Recognition still requires independent confirmation.
        early = crop(candidate) if candidate else None
        while pending:
            collect()
        if early:
            early.result()
        return items
