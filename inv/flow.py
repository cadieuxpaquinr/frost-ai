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


def concurrent_readers(cfg):
    if not parallel(cfg):
        return ()
    if cfg["settings"].get("always_ocr") and cfg.get("nodes", {}).get("ocr", {}).get(
        "settings", {}
    ).get("always_ocr", True):
        return ("barcode", "visual", "ocr")
    return ("barcode", "visual")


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

    def crops(self, context, segments, first=None):
        """Run an independent, ordered crop batch as soon as one frame is ready."""

        def work():
            r = self.runtime
            r.session, r.correlation, _ = context
            r.parent, frame = segments.result()
            if "segments" in frame:
                done = {}
                paths = [o["crop"] for o in frame["segments"]]
            else:
                done = first.result() if first is not None else {}
                paths = [
                    v["crop"]
                    for tr in frame["tracks"]
                    for v in tr["views"]
                    if v["crop"] not in done
                ]
            if not paths:
                return done
            args = {key: [] for key in stages[self.node][0].split()}
            response = r.call(self.node, crops=paths, **args)
            key = {"barcode": "codes", "visual": "vectors", "ocr": "texts"}[self.node]
            return done | dict(zip(paths, response[key], strict=True))

        return self.queue.submit(work)

    def rank(self, context, tracked, branches):
        def work():
            r = self.runtime
            r.session, r.correlation, _ = context
            r.parent, data = tracked.result()
            hits = branches["barcode"].result()
            vectors = branches["visual"].result()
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
                texts = readings.result()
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
        self.readers = concurrent_readers(owner.cfg)
        self.early_ocr = "ocr" in self.readers
        self.eager = owner.cfg["settings"].get("eager_crops", True)
        self.lanes = {
            k: Lane(owner, k, self.depth)
            for k in ("segment", "track", *self.downstream)
        }

    def prepare(self):
        # The remote service already owns the GPU weights. Start only
        # built-in CPU clients while the first RTSP segment is being sealed.
        if "ocr" in self.owner.cfg["settings"].get("keep_warm", []):
            lane = self.lanes["ocr"]
            lane.queue.submit(lane.runtime.start, "ocr", True).result()

    def close(self):
        for lane in [*self.detectors, *self.lanes.values()]:
            lane.close()

    def crop(self, context, view, cache, early=True):
        key = (view["group"], view.get("path"))
        if cache is not None and key in cache:
            return cache[key]
        detected = next(self.detector).submit(context, initial={"views": [view]})
        segments = self.lanes["segment"].submit(context, [detected])
        frame = Frame(segments, {})
        if self.parallel and early and self.eager:
            for node in self.readers:
                frame.branches[node] = self.lanes[node].crops(context, segments)
        if cache is not None:
            cache[key] = frame
        return frame

    def submit_group(self, context, views, cache, ids):
        for node in ("visual", "fusion"):
            self.lanes[node].runtime.history = self.owner.history
        frames = [
            self.crop(context, view, cache, early=i == 0)
            for i, view in enumerate(views)
        ]
        previous = self.lanes["track"].submit(
            context, [f.segments for f in frames], ids=ids
        )
        if self.parallel:
            # Overlap work on the opening frame with detection of later views.
            # Once tracks are ranked, enqueue only the additional selected crops.
            branches = {
                node: self.lanes[node].crops(
                    context, previous, frames[0].branches.get(node)
                )
                for node in self.readers
            }
            previous = self.lanes["visual"].rank(context, previous, branches)
            if not self.early_ocr:
                previous = self.lanes["ocr"].submit(context, [previous])
            return self.lanes["fusion"].submit(
                context,
                [previous],
                preview=views[-1],
                readings=branches.get("ocr"),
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
