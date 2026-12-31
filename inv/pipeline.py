import time, traceback, shutil, json, fcntl
from pathlib import Path
from contextlib import closing, contextmanager
from inv import telemetry, monitor
from inv.log import DEBUG, DEV, RELEASE, log
from inv.runtime import Runtime
from inv.stream import Evidence, enabled, batches, interaction_frames
from inv.nodes.store import latest, db, history


def occupancy(items, clear):
    if not clear or (items and not any(t["count"] >= 2 for t in items)):
        return "uncertain"
    return "occupied" if items else "empty"


def analyze(cfg, root, job, files, final, runtime=None, evidence=None):
    settings = cfg["settings"]
    key = job.name
    work = job / "frames"
    work.mkdir(exist_ok=True)
    r = runtime or Runtime(cfg, root / "nodes")
    if evidence is None:
        r.begin(key)
    con = db(root)
    baseline = latest(con)
    baseline["inventory"] = [
        x for x in baseline["inventory"] if x["state"] != "removed"
    ]
    r.history = history(con)
    con.close()
    try:
        state = evidence or Evidence()
        sampled, selection = state.advance(r, files, work)
        frames = state.frames
        views = selection["views"]
        events = selection["events"]
        flow = settings.get("spatial_tracking") and settings.get("optical_flow", True)
        warm_motion = (
            flow
            and settings.get("follow_segments")
            and evidence is not None
            and "command" not in cfg.get("nodes", {}).get("motion", {})
        )
        if warm_motion and final and getattr(r, "prior_groups", None):
            # The last transition starts with the preceding stable group.
            # Prime the motion worker while recognition runs. Its cache checks
            # all source identities and boxes again for the authoritative call.
            r.call(
                "motion",
                items=r.prior_groups,
                frames=sampled.get("timeline") or frames,
                views=views,
                events=events,
            )
        if final and views and settings.get("follow_segments") and evidence is not None:
            telemetry.preview_image(views[-1])
        recognized, changed = state.recognize(r, selection, final)
        if not final and (not changed or (job / "closed").exists()):
            return
        items = r.call(
            "consolidate",
            items=recognized,
            views=views,
            inventory=baseline["inventory"],
        )["items"]
        if warm_motion and not final:
            r.prior_groups = items
        if flow:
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
            and any(
                t["state"] == "present" and not t.get("needs_review")
                for t in baseline["inventory"]
            )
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
        if (job / "server.json").exists() and not (clear and status != "uncertain"):
            snapshot["needs_review"] = True
        if any(
            item.get("needs_review") and item["state"] != "removed"
            for item in result["inventory"]
        ):
            snapshot["needs_review"] = True
        if clear and status != "uncertain" and any(
            item.get("review_reason") == "identity" and item.get("needs_review")
            for item in result["inventory"]
        ):
            snapshot["review_reason"] = "identity"
        if final:
            from inv.photos import retain

            retain(snapshot, baseline, views, evidence, cfg["camera"], settings, clear)
        r.call("store", snapshot=snapshot, session=key, final=final, root=str(root))
        log(
            DEV if final else DEBUG,
            f"Inventory {'final' if final else 'provisional'} session={key} status={status} views={len(views)} changes={len(result['changes'])}",
        )
        if final and snapshot.get("scene", {}).get("session") == key:
            previous = baseline.get("scene", {}).get("session")
            if previous and previous != key and Path(previous).name == previous:
                (evidence.parent / previous / "scene.jpg").unlink(missing_ok=True)
        if views and final:
            telemetry.preview(views[-1], result["inventory"], final=True)
        return snapshot
    finally:
        if runtime is None:
            r.close()
        if final or evidence is None:
            shutil.rmtree(work, ignore_errors=True)


def process(cfg, root, job, final, runtime=None, evidence=None):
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
        analyze(cfg, root, job, list(map(str, files)), final, runtime, evidence)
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
    with monitor.publisher(cfg), _runtime(cfg, root) as runtime:
        yield runtime


@contextmanager
def _runtime(cfg, root):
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


def prepare_writer(writer):
    """Start built-in CPU nodes on the thread that owns their sockets."""
    settings = writer.cfg["settings"]
    nodes = ["consolidate", "reconcile", "store"]
    if settings.get("spatial_tracking"):
        nodes.append("spatial")
        if settings.get("optical_flow", True):
            nodes.append("motion")
    for name in nodes:
        spec = writer.cfg.get("nodes", {}).get(name, {})
        if "command" not in spec and not spec.get("gpu"):
            writer.start(name, prepare=True)


def continuous(cfg, root, job, r, stream):
    """One producer, one ordered commit lane. Never share worker sockets."""
    from collections import deque
    from inv.slots import Slots
    from inv.stream import Continuous
    from inv.flow import Flow

    with closing(db(root)) as con:
        r.history = history(con)
    state = Continuous()
    writer = Runtime(cfg, root / "nodes")
    writer.begin(job.name)
    writer.correlation = r.correlation
    depth = cfg["settings"]["triton"]["queue_depth"]
    pending = deque()

    def publish(snapshot, final):
        if final:
            process(cfg, root, job, True, writer, snapshot)
        else:
            analyze(cfg, root, job, None, False, writer, snapshot)

    try:
        if cfg["settings"].get("parallel_crops"):
            if cfg["settings"].get("hands", True) and "hands" not in r.live:
                r.start("hands", prepare=True)
            if r.flow is None:
                r.flow = Flow(r)
                r.flow.prepare()
        with Slots("publish", 1, depth) as queue:
            try:
                if cfg["settings"].get("parallel_crops"):
                    pending.append(queue.submit(prepare_writer, writer))
                for final, report in stream:
                    while pending and (
                        pending[0].done() or len(pending) >= queue.capacity
                    ):
                        pending.popleft().result()
                    snapshot = state.schedule(r, report, job / "frames", final)
                    # A previous failure must prevent the final transaction.
                    if final:
                        while pending:
                            pending.popleft().result()
                    pending.append(queue.submit(publish, snapshot, final))
                while pending:
                    pending.popleft().result()
            finally:
                for f in pending:
                    f.cancel()
                queue.submit(writer.close).result()
    except BaseException:
        if r.flow:
            r.flow.close()
            r.flow = None
        raise


def consume(cfg, root, job, runtime=None):
    with monitor.session(cfg, job):
        return _consume(cfg, root, job, runtime)


def _consume(cfg, root, job, runtime=None):
    """Follow a single producer, draining its last segment only after validation."""
    state = Evidence() if enabled(cfg) else None
    log(DEV, f"Processing session={job.name} incremental={state is not None}")
    r = runtime or Runtime(cfg, root / "nodes")
    try:
        if state is None or (job / "closed").exists():
            while not (job / "failed").exists():
                if (job / "closed").exists():
                    process(cfg, root, job, True, r)
                    return
                time.sleep(0.05)
            raise RuntimeError("RTSP capture failed")
        r.begin(job.name)
        from inv.flow import parallel

        with closing(batches(cfg, root, job)) as stream:
            if parallel(cfg):
                continuous(cfg, root, job, r, stream)
                return
            for final, state.report in stream:
                if final:
                    process(cfg, root, job, True, r, state)
                else:
                    analyze(cfg, root, job, None, False, r, state)
    finally:
        if runtime is None:
            r.close()
        shutil.rmtree(job / "frames", ignore_errors=True)


def _queue(cfg, root, stop, runtime):
    while not stop.is_set():
        jobs = pending(root)
        if jobs and not (jobs[0] / "failed").exists():
            j = jobs[0]
            try:
                consume(cfg, root, j, runtime)
            except Exception:
                log(RELEASE, f"Processing failed session={j.name}. Check error.log")
                (j / "error.log").write_text(traceback.format_exc())
                (j / "failed").touch()
        else:
            stop.wait(0.1)
