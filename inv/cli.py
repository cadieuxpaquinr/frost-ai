import argparse, json, yaml, os, time, signal
from pathlib import Path
from inv.log import DEBUG, DEV, LEVELS, configure, log
from inv.profiles import load, PROFILES
from inv.capture import play, write, serve
from inv.nodes.store import db, latest
from inv.visibility import possibly_occluded
from inv.runtime import Runtime, stages, spec, envelope
from inv.pipeline import process, lock, pending, session_runtime


def show(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main():
    import sys

    if sys.argv[1:2] == ["azure"]:
        from inv.azure import cli

        return cli()
    os.umask(0o077)
    p = argparse.ArgumentParser(
        prog="./inventory",
        description="FROST — Food Recognition & Object Stock Tracking",
    )
    p.add_argument(
        "command",
        nargs="?",
        choices="submit status hardware start door replay history list scene name explain nodes catalog retry skip contracts invoke benchmark profiles profile".split(),
    )
    p.add_argument("args", nargs="*")
    p.add_argument(
        "--profile",
        help="general, Legacy_00, fast, cheap, optimal, triton or a standalone YAML path",
    )
    p.add_argument(
        "--config", help="standalone YAML or overrides for the selected profile"
    )
    for flag in (
        "simulate-door",
        "recently-removed",
        "provisional",
        "resume",
        "unknown",
        "pending",
    ):
        p.add_argument("--" + flag, action="store_true")
    p.add_argument(
        "--log-level",
        type=str.lower,
        choices=LEVELS,
        help="Override FROST_LOG_LEVEL for this command",
    )
    p.add_argument("--scenario")
    p.add_argument("--folder", default="gallery")
    p.add_argument("--limit", type=int)
    p.add_argument(
        "--no-backup-profile",
        action="store_true",
        help="Replace a modified master without a backup (profile command only)",
    )
    p.add_argument(
        "--release", action="store_true", help="Run the persistent inventory server"
    )
    o = p.parse_args()
    if o.release:
        if o.command:
            p.error("--release is a standalone mode")
        o.command = "start"
    elif not o.command:
        p.error("Expected a command or --release")
    if o.no_backup_profile and o.command != "profile":
        p.error("--no-backup-profile requires the profile command")
    if o.command == "profile":
        from inv.master import select

        if len(o.args) != 1 or o.config or o.profile:
            p.error("use ./inventory profile NAME [--no-backup-profile]")
        try:
            return show(select(o.args[0], backup=not o.no_backup_profile))
        except (ValueError, OSError, yaml.YAMLError) as exc:
            p.error(str(exc))
    if o.command == "profiles":
        return show(PROFILES)
    try:
        cfg = load(o.profile, o.config, release=o.release)
        level = configure(cfg["log_level"], o.log_level)
        log(DEBUG, f"Command {o.command} log_level={level}")
    except (ValueError, OSError, yaml.YAMLError) as exc:
        p.error(str(exc))
    root = Path(cfg["state"]).resolve() / cfg["storage"]
    if o.command in ("submit", "status") or (
        o.command == "door" and (root / "release.pid").exists()
    ):
        from inv.release import client

        try:
            return show(client(cfg, o.command, o.args, o.config))
        except (OSError, ValueError) as exc:
            p.error(str(exc))
    if cfg.get("trace_dir") and "FROST_TRACE_DIR" not in os.environ:
        from inv import telemetry

        telemetry.folder = Path(cfg["trace_dir"])
        telemetry.folder.mkdir(parents=True, exist_ok=True)
        os.environ["FROST_TRACE_DIR"] = str(telemetry.folder)
    if o.command in ("start", "replay", "retry", "benchmark"):
        from inv.master import web_options

        options = web_options(o.config)
        if options.get("FROST_DEV_WEB_ENABLED", "true").lower() in ("true", "1"):
            base = Path(options.get("FROST_DEV_STATE", "state/development"))
            from inv.monitor import listening

            if o.command == "start" or listening(base):
                cfg["_monitor"] = str(base)
    a = o.args
    k = o.command
    if "cameras" in cfg or not isinstance(cfg["camera"], str):
        p.error("single camera only")
    c = cfg["settings"]
    from inv.backend import validate, execute

    validate(c)
    log(
        DEBUG,
        f"Pipeline inference={c.get('inference', 'local')} sampling={c.get('sampling', 'fixed')} incremental={c['incremental']}",
    )
    if k in ("start", "benchmark", "replay", "retry", "catalog"):
        log(DEV, f"Starting {k}")
    if c.get("triton") and (
        k in ("hardware", "start", "benchmark", "replay", "retry")
        or (k == "catalog" and a == ["index"])
    ):
        from inv.triton import check as check_service

        try:
            status = check_service(c["triton"])
        except Exception as exc:
            p.error(f"Triton preflight failed at {c['triton']['endpoint']} ({exc})")
        if k == "hardware":
            return show(status)
    if k == "hardware":
        from inv.hardware import report

        return report(c)
    root = Path(cfg["state"]).resolve() / cfg["storage"]
    c.setdefault("gallery", str(root / "index"))
    root.mkdir(parents=True, exist_ok=True)
    runtime = Runtime(cfg, root / "preflight")
    try:
        if k in ("start", "benchmark", "replay", "retry"):
            runtime.preflight()
    finally:
        runtime.close()
    if o.release:
        from inv.release import Server
        from inv.master import web_options

        try:
            return Server(cfg, root).run(web_options(o.config))
        except (ValueError, OSError) as exc:
            p.error(str(exc))
    con = db(root)
    if k == "benchmark":
        from inv.scenario import benchmark

        if not o.scenario:
            p.error("--scenario required")
        return show(benchmark(cfg, root, o.scenario))
    if k == "contracts":
        return show(dict(envelope=envelope, nodes=[spec(n) for n in stages]))
    if k == "invoke":
        r = Runtime(cfg, root / "invoke")
        r.begin("test")
        try:
            show(r.call(a[0], **json.loads(Path(a[1]).read_text())))
        finally:
            r.close()
    elif k == "start":
        serve(cfg, root)
    elif k == "door":
        if a not in (["open"], ["close"]):
            p.error("expected open or close")
        f = root / f"{time.time_ns()}.tmp"
        f.write_text(a[0])
        f.rename(f.with_suffix(".door"))
        log(DEV, f"Queued door {a[0]}")
    elif k == "skip":
        guard = lock(root)
        jobs = pending(root)
        if not jobs or a != [jobs[0].name]:
            p.error("provide exact oldest queued ID")
        j = jobs[0]
        if not (j / "failed").exists():
            p.error("only failed jobs can be skipped")
        with con:
            con.execute("delete from sessions where id=? and final=0", (j.name,))
        (j / "skipped").touch()
        (j / "done").touch()
    elif k in ("replay", "retry"):
        guard = lock(root)
        with session_runtime(cfg, root) as runtime:
            if k == "replay":
                if pending(root):
                    p.error("resolve earlier queued sessions first")
                source = Path(a[0]).resolve()
                if not source.is_file():
                    p.error("missing video")
                play(root, source, cfg, runtime)
            else:
                if not pending(root):
                    p.error("no pending job")
                j = pending(root)[0]
                if not (j / "closed").exists():
                    p.error("recording incomplete")
                try:
                    from inv.monitor import session

                    with session(cfg, j):
                        process(cfg, root, j, True, runtime)
                except Exception:
                    (j / "failed").touch()
                    raise
        x = latest(con)
        show({k: x.get(k) for k in ("session", "opening_status", "status", "changes")})
    elif k == "history":
        show(
            [
                dict(
                    session=s,
                    final=f,
                    status=json.loads(d)["status"],
                    opening_status=json.loads(d).get("opening_status"),
                    changes=json.loads(d)["changes"],
                )
                for s, f, d in con.execute(
                    "select id,final,data from sessions order by id"
                )
            ]
        )
    elif k == "name":
        with con:
            con.execute("insert or replace into names values(?,?)", (a[0], a[1]))
    elif k in ("list", "scene", "explain"):
        x = latest(con, o.provisional, root)
        names = dict(con.execute("select id,name from names"))
        if k == "explain":
            return show(next((v for v in x["inventory"] if v["id"] == a[0]), None))
        state = (
            "recently_removed"
            if o.recently_removed
            else "unknown_present"
            if o.unknown
            else "present"
        )
        if o.pending:
            state = "pending_addition"
        from collections import Counter

        def display(v):
            candidates = v.get("evidence", {}).get("candidates", [])
            return names.get(
                v["id"],
                next(
                    (
                        " ".join(str(s) for s in r["meta"] if s)
                        for r in candidates
                        if r["code"] == v["sku"]
                    ),
                    " ".join(str(s) for s in (v.get("sku_meta") or []) if s)
                    or v["category"],
                ),
            )

        if k == "scene":
            fields = (
                "id",
                "sku",
                "state",
                "camera",
                "bbox",
                "z",
                "visibility",
                "visible_fraction",
                "occluded_by",
                "last_seen_session",
                "confidence",
            )
            return show(
                dict(
                    session=x.get("session"),
                    status=x["status"],
                    objects=[
                        dict(name=display(v), **{f: v.get(f) for f in fields})
                        for v in x["inventory"]
                        if v["state"] != "removed"
                    ],
                )
            )

        show(
            dict(
                status=x["status"],
                possibly_occluded=possibly_occluded(x),
                counts=dict(
                    Counter(
                        v.get("sku") or display(v)
                        for v in x["inventory"]
                        if v["state"] == state
                    )
                ),
                items=[
                    dict(
                        id=v["id"],
                        sku=v["sku"],
                        name=display(v),
                        confidence=v["confidence"],
                        visibility=v.get("visibility"),
                    )
                    for v in x["inventory"]
                    if v["state"] == state
                ],
            )
        )
    elif k == "nodes":
        ids = {f.stem: int(f.read_text()) for f in (root / "nodes").glob("*.pid")}
        if a and a[0] == "restart":
            pid = ids[a[1]]
            if b"inv.worker" not in Path(f"/proc/{pid}/cmdline").read_bytes():
                p.error("not a built-in worker")
            os.kill(pid, signal.SIGTERM)
        else:
            show(dict(workers=ids, pending=[j.name for j in pending(root)]))
    elif k == "catalog":
        from inv.index import index

        if a == ["fetch"]:
            from inv.references import fetch

            return show({"downloaded": fetch(o.folder, o.limit or 10)})
        if a != ["index"]:
            p.error("catalog index or catalog fetch required")
        execute(
            "catalog",
            c,
            lambda cfg: index(
                Path(cfg["gallery"]),
                cfg["precision"],
                o.folder,
                o.limit,
                device=cfg["device"],
                triton=cfg.get("triton"),
            ),
        )


if __name__ == "__main__":
    from inv.privileges import harden

    harden()
    main()
