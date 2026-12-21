"""Request spans and object evidence for the development console."""

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import uuid


def describe(item, thumbnail):
    evidence = item.get("evidence", {})
    return dict(
        track=item.get("object_id", item.get("id")),
        state=item.get("state"),
        confidence=item.get("confidence"),
        visibility=item.get("visibility"),
        reason=evidence.get("corroboration"),
        gap=evidence.get("gap"),
        barcode=evidence.get("barcode", []),
        text=evidence.get("text", []),
        candidates=[
            {
                key: row[key]
                for key in (
                    "code",
                    "score",
                    "meta",
                    "words",
                    "bonus",
                    "history_bonus",
                    "conflict",
                    "size_match",
                    "reused_embedding",
                    "source",
                )
                if key in row
            }
            for row in evidence.get("candidates", [])
        ],
        views=[
            dict(at=v.get("time"), score=v.get("score"), image=thumbnail(v.get("crop")))
            for v in item.get("views", [])
        ],
    )


def retained(folder, scenario, session, boxes, images):
    """Older recordings have evidence only in the finalized session."""
    root = folder / f"scenario-{int(scenario)}"
    db = root / "inventory.sqlite"
    if not db.is_file():
        return []
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as con:
        row = con.execute(
            "select data from sessions where final=1 and id=?", (session,)
        ).fetchone()
    if not row:
        return []

    def register(value):
        if not value:
            return
        path = Path(value).resolve()
        if (
            path.suffix == ".jpg"
            and path.is_relative_to((root / "evidence").resolve())
            and path.is_file()
        ):
            key = uuid.uuid4().hex
            images[key] = path
            return key

    items = json.loads(row[0])["inventory"]
    return [
        next(
            (
                describe(x, register)
                for x in items
                if x.get("bbox") == box["box"] and x.get("sku") == box.get("sku")
            ),
            {},
        )
        for box in boxes
    ]


class Trace:
    def __init__(self):
        self.pending = {}
        self.spans = []
        self.markers = []
        self.details = {}
        self.sessions = {}
        self.images = {}

    def stage(self, e, start):
        key = e["id"]
        when = round((e["time"] - start) * 1000, 3)
        event = e["event"]
        if event == "queue":
            self.pending[key] = dict(stage=e["stage"], image=e["image"], queued=when)
        elif event == "start" and key in self.pending:
            self.pending[key].update(slot=e["slot"], start=when)
        else:
            job = self.pending.pop(key, None)
            if job and "start" in job and event != "cancel":
                if e.get("image"):
                    job["image"] = e["image"]
                if "frames" in e:
                    job["frames"] = e["frames"]
                self.spans.append(dict(job, end=when, result=e.get("verdict", event)))

    def page(self, offset, limit=None):
        end = len(self.spans)
        if limit is not None:
            end = min(end, offset + limit)
            if end < len(self.spans):
                # Only the last page needs the live overlays.
                return dict(spans=self.spans[offset:end], offset=end, more=True)
        return dict(
            spans=self.spans[offset:],
            pending=[job.copy() for job in self.pending.values()],
            markers=self.markers.copy(),
            offset=len(self.spans),
        )

    def inspect(self, folder, image):
        if image not in self.details and image in self.sessions:
            self.details[image] = retained(folder, *self.sessions[image], self.images)
        return self.details.get(image, [])
