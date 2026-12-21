"""Ordered, bounded handoffs between independent node processes."""

from collections import deque
from itertools import cycle, groupby, count
from dataclasses import dataclass

from inv import telemetry
from inv.runtime import Runtime, stages
from inv.slots import Slots


@dataclass
class Frame:
    segments: object
    branches: dict

    def wait(self):
        self.segments.result()
        for future in self.branches.values():
            future.result()


def parallel(cfg):
    c = cfg["settings"]
    return bool(
        c.get("triton")
        and c.get("streaming", True)
        and c.get("parallel_crops", False)
        and not any(
            "command" in cfg.get("nodes", {}).get(k, {})
            for k in ("track", "barcode", "visual", "ocr", "fusion")
        )
    )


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

    def crops(self, context, segments):
        """Run an independent, ordered crop batch as soon as one frame is ready."""

        def work():
            r = self.runtime
            r.session, r.correlation, _ = context
            r.parent, frame = segments.result()
            paths = [o["crop"] for o in frame["segments"]]
            if not paths:
                return {}
            args = {key: [] for key in stages[self.node][0].split()}
            response = r.call(self.node, crops=paths, **args)
            key = {"barcode": "codes", "visual": "vectors", "ocr": "texts"}[self.node]
            return dict(zip(paths, response[key], strict=True))

        return self.queue.submit(work)

    def rank(self, context, tracked, frames):
        def work():
            r = self.runtime
            r.session, r.correlation, _ = context
            r.parent, data = tracked.result()
            hits = gather(frames, "barcode")
            vectors = gather(frames, "visual")
            codes = [
                sorted({code for v in tr["views"] for code in hits[v["crop"]]})
                for tr in data["tracks"]
            ]
            selected = {
                v["crop"]: vectors[v["crop"]]
                for tr in data["tracks"]
                for v in tr["views"]
            }
            result = r.call(
                "visual", tracks=data["tracks"], codes=codes, vectors=selected
            )
            return r.parent, dict(data, codes=codes, matches=result["matches"])

        return self.queue.submit(work)

    def submit(
        self,
        context,
        dependencies=(),
        initial=None,
        ids=None,
        preview=None,
        readings=None,
    ):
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
            if readings is not None:
                texts = gather(readings, "ocr")
                data = dict(
                    data,
                    texts=[
                        [text for v in tr["views"] for text in texts[v["crop"]]]
                        if len(matches) > 1
                        else []
                        for tr, matches in zip(
                            data["tracks"], data["matches"], strict=True
                        )
                    ],
                )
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


def gather(frames, stage):
    return {p: v for f in frames for p, v in f.branches[stage].result().items()}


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
        self.detector = cycle(self.detectors)
        self.parallel = parallel(owner.cfg)
        self.early_ocr = (
            self.parallel
            and owner.cfg["settings"].get("always_ocr")
            and owner.cfg.get("nodes", {})
            .get("ocr", {})
            .get("settings", {})
            .get("always_ocr", True)
        )
        self.lanes = {
            k: Lane(owner, k, self.depth)
            for k in ("segment", "track", *self.downstream)
        }

    def close(self):
        for lane in [*self.detectors, *self.lanes.values()]:
            lane.close()

    def crop(self, context, view, cache):
        key = (view["group"], view.get("path"))
        if cache is not None and key in cache:
            return cache[key]
        detected = next(self.detector).submit(context, initial={"views": [view]})
        segments = self.lanes["segment"].submit(context, [detected])
        frame = Frame(segments, {})
        if self.parallel:
            for node in ("barcode", "visual", "ocr"):
                if node != "ocr" or self.early_ocr:
                    frame.branches[node] = self.lanes[node].crops(context, segments)
        if cache is not None:
            cache[key] = frame
        return frame

    def submit_group(self, context, views, cache, ids):
        for node in ("visual", "fusion"):
            self.lanes[node].runtime.history = self.owner.history
        frames = [self.crop(context, view, cache) for view in views]
        previous = self.lanes["track"].submit(
            context, [f.segments for f in frames], ids=ids
        )
        if self.parallel:
            previous = self.lanes["visual"].rank(context, previous, frames)
            if not self.early_ocr:
                previous = self.lanes["ocr"].submit(context, [previous])
            return self.lanes["fusion"].submit(
                context,
                [previous],
                preview=views[-1],
                readings=frames if self.early_ocr else None,
            )
        for k in self.downstream:
            previous = self.lanes[k].submit(context, [previous], preview=views[-1])
        return previous

    def run(self, views, cache=None, candidate=None):
        context = self.owner.session, self.owner.correlation, self.owner.parent
        ids = count()
        pending = deque()
        items = []

        def collect():
            self.owner.parent, result = pending.popleft().result()
            items.extend(result["items"])

        for _, group in groupby(views, key=lambda v: v["group"]):
            pending.append(self.submit_group(context, list(group), cache, ids))
            if len(pending) >= self.depth + 1:
                collect()
        early = self.crop(context, candidate, cache) if candidate else None
        while pending:
            collect()
        if early:
            early.wait()
        return items
