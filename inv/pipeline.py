import time, traceback, shutil, json, fcntl
from pathlib import Path
from contextlib import contextmanager
from inv import telemetry
from inv.runtime import Runtime, stages
from inv.nodes.store import latest, db, history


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


def occupancy(items, clear):
    if not clear or (items and not any(t["count"] >= 2 for t in items)):
        return "uncertain"
    return "occupied" if items else "empty"


def analyze(cfg, root, job, files, final, runtime=None):
    settings = cfg["settings"]
    key = job.name
    work = job / "frames"
    work.mkdir(exist_ok=True)
    r = runtime or Runtime(cfg, root / "nodes")
    r.begin(key)
    con = db(root)
    baseline = latest(con)
    r.history = history(con)
    con.close()
    try:
        sampled = r.call("sample", files=files, folder=str(work))
        frames = sampled["frames"]
        measured = r.call("quality", frames=frames)["frames"]
        activity = []
        for k in ("hands", "arms", "pose"):
            if settings.get(k, True):
                selected = interaction_frames(k, frames, measured, cfg)
                if selected:
                    activity.extend(r.call(k, frames=selected)["activity"])
        frames = measured
        selection = r.call("select", frames=frames, activity=activity)
        views = selection["views"]
        events = selection["events"]
        if views:
            telemetry.preview(views[0], [])
        if settings.get("triton") and settings.get("streaming", True):
            data = dict(items=r.recognize(views))
        else:
            objects = r.call("detect", views=views)
            tracks = r.call("track", **r.call("segment", **objects))
            data = dict(tracks)
            for node in ("barcode", "visual", "ocr", "fusion"):
                data.update(
                    r.call(node, **{k: data[k] for k in stages[node][0].split()})
                )
        items = r.call(
            "consolidate",
            items=data["items"],
            views=views,
            inventory=baseline["inventory"],
        )["items"]
        if settings.get("spatial_tracking") and settings.get("optical_flow", True):
            items = r.call(
                "motion",
                items=items,
                frames=sampled.get("timeline") or frames,
                views=views,
                events=events,
            )["items"]
        last = views[-1]["group"] if views else -1
        before = [x for x in items if x["group"] == 0]
        after = [x for x in items if x["group"] == last]
        clear = selection["clear"]
        opening = bool(views and (views[0]["time"] == 0 or views[0].get("opening")))
        opening_status = occupancy(before, opening)
        status = occupancy(after, clear)
        if (
            status == "empty"
            and any(t["state"] == "present" for t in baseline["inventory"])
            and not events
        ):
            status = "uncertain"
        if not before or not opening:
            before = baseline["inventory"]
        evidence = root / "evidence" / key
        evidence.mkdir(exist_ok=True, parents=True)
        for tr in items:
            for v in tr["views"]:
                src = Path(v["crop"])
                dest = evidence / src.name
                shutil.copyfile(src, dest)
                v["crop"] = str(dest)
        if settings.get("spatial_tracking"):
            spatial = r.call(
                "spatial",
                items=items,
                inventory=baseline["inventory"],
                views=views,
                events=events,
                camera=cfg["camera"],
                session=key,
            )
            items, after = spatial["items"], spatial["after"]
        for tr in items + after + before:
            for v in tr.get("views", []):
                v.pop("path", None)
        result = r.call(
            "reconcile",
            inventory=baseline["inventory"],
            before=before,
            after=after,
            events=events,
            clear=clear and status != "uncertain",
            session=key,
        )
        snapshot = dict(
            result,
            status=status,
            opening_status=opening_status,
            session=key,
            events=events,
            frame_count=len(frames),
            probe_count=sampled.get("probes", len(frames)),
            rejected_count=sampled.get("rejected", 0),
            views=[v["time"] for v in views],
            closing_group=last,
            observations=items,
        )
        r.call("store", snapshot=snapshot, session=key, final=final, root=str(root))
        if views:
            telemetry.preview(views[-1], result["inventory"], final=True)
        return snapshot
    finally:
        if runtime is None:
            r.close()
        shutil.rmtree(work, ignore_errors=True)


def process(cfg, root, job, final, runtime=None):
    meta = json.loads((job / "job.json").read_text())
    con = db(root)
    done = con.execute(
        "select 1 from sessions where id=? and final=1", (job.name,)
    ).fetchone()
    con.close()
    # Legacy retries may still point directly at a source file. Normalize it
    # before sampling and only ever remove segments owned by this job.
    if not meta["live"] and not done:
        from inv.rtsp import record
        from inv.capture import write

        record(job, meta["source"], cfg.get("capture"))
        meta["live"] = True
        write(job / "job.json", meta)
    files = sorted(job.glob("*.mkv"))
    if not final:
        files = files[:-1]
    if not files and not done:
        raise RuntimeError("no usable recordings")
    if not done:
        analyze(cfg, root, job, list(map(str, files)), final, runtime)
    if final:
        if meta["live"]:
            for f in files:
                f.unlink()
        (job / "failed").unlink(missing_ok=True)
        (job / "done").touch()


def lock(root):
    f = (root / "analyzer.lock").open("w")
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return f


def pending(root):
    return sorted(
        p.parent
        for p in root.glob("queue/*/job.json")
        if not (p.parent / "done").exists()
    )


@contextmanager
def session_runtime(cfg, root):
    runtime = Runtime(cfg, root / "nodes") if cfg["settings"].get("keep_warm") else None
    try:
        if runtime and cfg["settings"].get("preload", False):
            for k in dict.fromkeys(cfg["settings"]["keep_warm"]):
                if "command" not in cfg.get("nodes", {}).get(k, {}):
                    runtime.start(k, prepare=True)
        yield runtime
    finally:
        if runtime:
            runtime.close()


def queue(cfg, root, stop):
    with session_runtime(cfg, root) as runtime:
        _queue(cfg, root, stop, runtime)


def _queue(cfg, root, stop, runtime):
    seen = {}
    while not stop.is_set():
        jobs = pending(root)
        if jobs:
            j = jobs[0]
            n = len(list(j.glob("*.mkv")))
            final = (j / "closed").exists()
            if not (j / "failed").exists() and (
                final
                or n > 1
                and seen.get(j) != (n)
                and n
                >= seen.get(j, -100)
                + max(1, cfg["settings"].get("preview_seconds", 10) // 2)
            ):
                try:
                    process(cfg, root, j, final, runtime)
                    if final:
                        seen.pop(j, None)
                    else:
                        seen[j] = n
                except Exception:
                    (j / "error.log").write_text(traceback.format_exc())
                    if final:
                        (j / "failed").touch()
                    else:
                        seen[j] = n
        time.sleep(0.3)
