"""Session-local evidence from sealed segments or a growing RTSP recording."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from itertools import groupby
from inv.log import DEBUG, log
from inv.runtime import Runtime, stages
from inv import telemetry


def interaction_frames(node, frames, measured, cfg):
    # Only the built-in selector promises to discard stationary partial hits.
    # Replacement nodes still receive the full frame stream.
    nodes = cfg.get("nodes", {})
    if node != "arms" or any("command" in nodes.get(k, {}) for k in ("arms", "select")):
        return frames
    settings = {**cfg["settings"], **nodes.get("select", {}).get("settings", {})}
    if not settings.get("partial_requires_motion", False):
        return frames
    moving = {
        f["time"] for f in measured if f["delta"] > settings.get("stable_delta", 0.025)
    }
    return [f for f in frames if f["time"] in moving]


def enabled(cfg):
    # A replacement sampler or temporal front end may need the entire clip.
    return cfg["settings"].get("incremental", True) and not any(
        "command" in cfg.get("nodes", {}).get(k, {})
        for k in ("sample", "quality", "select", "hands", "arms", "pose")
    )


def batches(cfg, root, job):
    """Decode one batch ahead. The sampler socket stays on its own thread."""
    cancel = Event()
    sampler = Runtime(cfg, root / "nodes")
    sampler.begin(job.name)

    settings = cfg["settings"]
    follow = (
        settings.get("follow_segments")
        and settings.get("sampling") == "adaptive"
        and cfg.get("nodes", {})
        .get("sample", {})
        .get("settings", {})
        .get("sampling", "adaptive")
        == "adaptive"
    )
    abort = job / "cancel-sampler"
    if follow:
        abort.unlink(missing_ok=True)

    fixed = (
        cfg.get("nodes", {})
        .get("sample", {})
        .get("settings", {})
        .get("sampling", settings.get("sampling", "fixed"))
        == "fixed"
    )

    def read(cursor):
        nonlocal follow
        while not cancel.is_set():
            if (job / "failed").exists():
                raise RuntimeError("RTSP capture failed")
            final = (job / "closed").exists()
            files = sorted(job.glob("*.mkv"))
            # Direct replay has one growing file. A sealed-file reader would
            # wait until door close before returning even its first sample.
            if files and fixed and not follow and (job / "replay.json").is_file():
                import json

                follow = json.loads((job / "replay.json").read_text())["direct"]
                if follow:
                    abort.unlink(missing_ok=True)
            if follow and files:
                report = sampler.call(
                    "sample",
                    files=[str(files[0])],
                    folder=str(job / "frames"),
                    cursor=cursor,
                    follow=True,
                )
                return cursor + 1, report["complete"], report
            if not final:
                files = files[:-1]
            if len(files) > cursor:
                log(
                    DEBUG,
                    f"Sampling session={job.name} cursor={cursor} segments={len(files) - cursor} final={final}",
                )
                report = sampler.call(
                    "sample",
                    files=list(map(str, files[cursor:])),
                    folder=str(job / "frames"),
                    cursor=cursor,
                    final=final,
                )
                return len(files), final, report
            if final:
                raise RuntimeError("No final segment")
            cancel.wait(0.05)

    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            future = pool.submit(read, 0)
            while True:
                cursor, final, report = future.result()
                if not final:
                    future = pool.submit(read, cursor)
                yield final, report
                if final:
                    return
        finally:
            cancel.set()
            if follow:
                abort.touch()
            pool.submit(sampler.close).result()
            if follow:
                abort.unlink(missing_ok=True)


class Evidence:
    def __init__(self):
        self.report = None
        self.frames = []
        self.activity = []
        self.groups = {}
        self.crops = {}

    def advance(self, r, files, folder):
        sampled = (
            self.report
            if self.report is not None
            else r.call("sample", files=files, folder=str(folder))
        )
        frames = sampled["frames"][len(self.frames) :]
        if frames:
            previous = {}
            if self.frames and "probe_delta" not in frames[0]:
                previous["previous"] = self.frames[-1]["path"]
            measured = r.call("quality", frames=frames, **previous)["frames"]
            for k in ("hands", "arms", "pose"):
                if r.cfg["settings"].get(k, True):
                    selected = interaction_frames(k, frames, measured, r.cfg)
                    if selected:
                        options = {}
                        if k == "hands" and sampled.get("complete") and enabled(r.cfg):
                            options["cache_last"] = True
                        self.activity.extend(
                            r.call(k, frames=selected, **options)["activity"]
                        )
            self.frames.extend(measured)
        if self.frames and sampled["frames"][-1].get("unclear_end"):
            self.frames[-1]["unclear_end"] = True
        selection = r.call("select", frames=self.frames, activity=self.activity)
        return sampled, selection

    def recognize(self, r, selection, final):
        c = r.cfg["settings"]
        groups = [
            list(g) for _, g in groupby(selection["views"], key=lambda v: v["group"])
        ]
        keys = [tuple((v["group"], v["path"]) for v in g) for g in groups]
        fresh = [v for key, g in zip(keys, groups) if key not in self.groups for v in g]
        candidate = selection.get("candidate") if not final else None
        log(
            DEBUG,
            f"Selection groups={len(groups)} new_views={len(fresh)} cached_groups={sum(key in self.groups for key in keys)}",
        )
        if fresh and not self.groups:
            telemetry.preview(fresh[0], [])
        if c.get("triton") and c.get("streaming", True):
            items = r.recognize(fresh, cache=self.crops, candidate=candidate)
        elif fresh:
            # Cache per-view crops when fixed sampling extends an open group.
            missing = [v for v in fresh if (v["group"], v["path"]) not in self.crops]
            if missing:
                objects = r.call("detect", views=missing)
                segments = r.call("segment", **objects)["segments"]
                for v in missing:
                    self.crops[v["group"], v["path"]] = []
                for x in segments:
                    self.crops[x["group"], x["path"]].append(x)
            data = r.call(
                "track",
                segments=[x for v in fresh for x in self.crops[v["group"], v["path"]]],
            )
            for node in ("barcode", "visual", "ocr", "fusion"):
                data.update(
                    r.call(node, **{k: data[k] for k in stages[node][0].split()})
                )
            items = data["items"]
        else:
            items = []
        # Empty results are evidence too. Never append a provisional version
        # of a growing group to its replacement.
        self.groups = {
            key: self.groups[key]
            if key in self.groups
            else [x for x in items if x["group"] == key[0][0]]
            for key in keys
        }
        active = {pair for key in keys for pair in key}
        if candidate:
            active.add((candidate["group"], candidate["path"]))
        self.crops = {key: value for key, value in self.crops.items() if key in active}
        results = [x for group in self.groups.values() for x in group]
        return [dict(item, id=i) for i, item in enumerate(results)], bool(fresh)


class Pending:
    """A stable selection and its ordered results, independent of later selections."""

    def __init__(self, report, frames, selection, groups, changed, candidate):
        self.report = report
        self.frames = frames
        self.selection = selection
        self.groups = groups
        self.changed = changed
        self.candidate = candidate

    def advance(self, r, files, folder):
        return self.report, self.selection

    def recognize(self, r, selection, final):
        items = []
        for future in self.groups:
            r.parent, result = future.result()
            items.extend(result["items"])
        if self.candidate:
            self.candidate.wait()
        return [dict(item, id=i) for i, item in enumerate(items)], self.changed


class Continuous(Evidence):
    """Advance the temporal front end without waiting for recognition or storage."""

    def schedule(self, r, report, folder, final):
        from itertools import count
        from inv.flow import make_flow

        self.report = report
        _, selection = self.advance(r, None, folder)
        if r.flow is None:
            r.flow = make_flow(r)
        r.flow.closing = final
        context = r.session, r.correlation, r.parent
        pending = {}
        active = set()
        changed = False
        ids = count()
        for _, views in groupby(selection["views"], key=lambda v: v["group"]):
            views = list(views)
            key = tuple((v["group"], v["path"]) for v in views)
            active.update(key)
            if key in self.groups:
                pending[key] = self.groups[key]
            else:
                if not pending and not self.groups:
                    telemetry.preview(views[0], [])
                changed = True
                pending[key] = r.flow.submit_group(context, views, self.crops, ids)
        early = None
        candidate = selection.get("candidate") if not final else None
        if candidate:
            active.add((candidate["group"], candidate["path"]))
            early = r.flow.crop(context, candidate, self.crops)
            forecast = report.get("forecast")
            if (
                forecast
                and (not r.cfg["settings"]["triton"].get("azure") or r.flow.eager)
                and forecast["time"] > candidate["time"]
            ):
                view = r.call("quality", frames=[forecast])["frames"][0]
                view["group"] = candidate["group"]
                active.add((view["group"], view["path"]))
                r.flow.crop(context, view, self.crops, early=False)
        if r.cfg["settings"]["triton"].get("azure"):
            # Only confirmed groups gate publication. Retire stale predictions.
            early = None
            for key, frame in self.crops.items():
                if key not in active and frame.speculative:
                    frame.obsolete = True
        self.groups = pending
        self.crops = {k: f for k, f in self.crops.items() if k in active}
        return Pending(
            report,
            list(self.frames),
            selection,
            tuple(pending.values()),
            changed,
            early,
        )
