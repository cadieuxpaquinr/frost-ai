"""Compare completed dashboard runs. Never derive expected labels from predictions."""

from collections import Counter
from contextlib import closing
import json
import os
import platform
import re
import sqlite3
import subprocess

from inv.dashboard import Timeline


def snapshot(folder, cfg, seed, previous=None):
    from inv.console import profiles

    info = profiles()
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    settings = cfg["settings"]
    meta = dict(
        commit=commit,
        profile=info["override"] or info["profile"],
        platform=platform.machine(),
        backend=settings.get("inference", "local"),
        models=settings.get("triton", {}).get("models", {}),
        precision=settings.get("precision", "auto"),
        decoder=settings.get("decoder", "cpu"),
        gpu_probes=settings.get("gpu_probes", False),
        sample_slots=settings.get("sample_slots", 0),
        seeded=bool(seed),
    )
    if previous:
        meta["profile"] = previous["meta"]["profile"]
    with (folder / "snapshot.json").open("x") as out:
        os.fchmod(out.fileno(), 0o600)
        json.dump(dict(config=cfg, seed=seed, meta=meta), out)
    return meta


def directory(root, run):
    if isinstance(run, str) and re.fullmatch("[a-f0-9]{32}", run):
        path = root / run
        if path.is_dir() and not path.is_symlink():
            return path
    raise ValueError("Unknown development run")


def inventory(folder, scenario, session):
    path = folder / f"scenario-{int(scenario)}" / "inventory.sqlite"
    if not path.is_file():
        return None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as con:
        row = con.execute(
            "select data from sessions where final=1 and id=?", (session,)
        ).fetchone()
    if row:
        return [
            i["sku"]
            for i in json.loads(row[0])["inventory"]
            if i["state"] == "present" and i.get("sku")
        ]


def dataset(clips):
    return json.dumps(
        [[c["scenario"], c["name"]] for c in clips], separators=(",", ":")
    )


def summary(folder):
    events = folder / "events.jsonl"
    clips = []
    meta = {}
    timeline = Timeline(folder)
    with events.open() as f:
        for line in f:
            event = json.loads(line)
            timeline.apply(event)
            kind = event["event"]
            if kind == "init":
                meta = event.get("meta", {})
            elif kind == "clip":
                opened = event["time"]
                closed = None
            elif kind == "phase" and event["name"] == "Draining":
                closed = event["time"]
            elif kind == "complete":
                end = event["time"]
                name = timeline.info["name"]
                scenario = timeline.info["scenario"]
                clips.append(
                    dict(
                        name=name,
                        scenario=scenario,
                        elapsed=end - opened,
                        media=event.get("media"),
                        capture=event.get("capture"),
                        direct=event.get("direct"),
                        post=end - closed if closed is not None else None,
                        skus=inventory(folder, scenario, event["session"]),
                    )
                )
    if not timeline.end or timeline.info["phase"] != "Complete" or not clips:
        return None
    return dict(
        run=folder.name,
        stamp=events.stat().st_mtime,
        meta=meta,
        elapsed=timeline.end - timeline.start,
        post=timeline.post_close,
        clips=clips,
        reader=timeline.info["reader"],
        stages={
            k: dict(
                count=s.count,
                slots=len(s.slots),
                p95=s.status(timeline.end, 0, False)["p95_ms"],
            )
            for k, s in timeline.stages.items()
        },
    )


def labels(root):
    path = root / "expected.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save_labels(root, run, expected):
    record = summary(directory(root, run))
    if (
        not record
        or not isinstance(expected, list)
        or len(expected) != len(record["clips"])
        or any(
            row is not None
            and (
                not isinstance(row, list)
                or any(
                    not isinstance(s, str) or not re.fullmatch("[0-9]{6,18}", s)
                    for s in row
                )
            )
            for row in expected
        )
    ):
        raise ValueError("Use numeric SKUs, one list per recording")
    truth = labels(root)
    truth[dataset(record["clips"])] = expected
    path = root / "expected.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(truth))
    tmp.replace(path)
    return {"saved": True}


def score(record, truth):
    clips = record["clips"]
    expected = truth.get(dataset(clips), [None] * len(clips))
    matched = extra = missing = graded = 0
    for clip, row in zip(clips, expected, strict=True):
        clip["expected"] = row
        if row is None or clip["skus"] is None:
            continue
        a, b = Counter(clip["skus"]), Counter(row)
        clip["extra"] = list((a - b).elements())
        clip["missing"] = list((b - a).elements())
        matched += sum((a & b).values())
        extra += len(clip["extra"])
        missing += len(clip["missing"])
        graded += 1

    def ratio(a, b):
        return a / b if b else None

    record.update(
        graded=graded,
        matched=matched,
        extra=extra,
        missing=missing,
        precision=ratio(matched, matched + extra),
        recall=ratio(matched, matched + missing),
        f1=ratio(2 * matched, 2 * matched + extra + missing),
    )
    return record


def history(root):
    truth = labels(root)
    runs = []
    for folder in root.iterdir():
        if folder.is_symlink() or not re.fullmatch("[0-9a-f]{32}", folder.name):
            continue
        try:
            row = summary(folder)
            if row:
                runs.append(score(row, truth))
        except (OSError, ValueError, KeyError, sqlite3.Error):
            continue
    return sorted(runs, key=lambda r: r["stamp"], reverse=True)
