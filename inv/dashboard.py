"""Linux development runs and their read-only request timeline."""

from contextlib import contextmanager
import fcntl
import base64
from bisect import insort
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from urllib.parse import unquote
from inv.inspection import Trace

EXTENSIONS = {".mov", ".mp4", ".mkv", ".webm"}


def video_header(suffix, header):
    if len(header) != 8:
        return False
    if suffix in (".mkv", ".webm"):
        return header.startswith(b"\x1a\x45\xdf\xa3")  # EBML
    # Older QuickTime files can start with a movie or media atom instead of ftyp.
    return header[4:] == b"ftyp" or (
        suffix == ".mov" and header[4:] in (b"moov", b"mdat", b"wide", b"free")
    )


@contextmanager
def validated_upload(uploads, cap, name, size, stream):
    name = unquote(name)
    if (
        not re.fullmatch(r"[\w -][\w .()-]{0,145}", name)
        or Path(name).suffix.lower() not in EXTENSIONS
    ):
        raise ValueError("Use a MOV, MP4, MKV or WebM filename.")
    if not 0 < size <= cap:
        raise ValueError(f"Upload limit is {cap // 1024**2} MB.")
    target = uploads / name
    header = stream.read(min(size, 8))
    if not video_header(target.suffix.lower(), header):
        raise ValueError("Video header does not match the selected file type.")
    tmp = uploads / (uuid.uuid4().hex + ".part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as out:
            size -= out.write(header)
            while size:
                data = stream.read(min(size, 1024 * 1024))
                if not data:
                    raise ValueError("Incomplete upload.")
                size -= out.write(data)
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "mov,matroska,webm,mp4,m4a,3gp,3g2,mj2",
                "-select_streams",
                "V:0",  # exclude attached pictures and cover art
                "-show_entries",
                "stream=codec_type",
                "-of",
                "csv=p=0",
                str(tmp),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
        if result.returncode or b"video" not in result.stdout:
            raise ValueError("No readable video stream found.")
        yield tmp, target
    finally:
        tmp.unlink(missing_ok=True)


class Stage:
    def __init__(self, size, start=0):
        self.start = start
        self.active_seconds = set()
        self.slots = [None] * size
        self.queue = {}
        self.recent = deque()
        self.count = 0
        self.failures = 0
        self.verdicts = {}
        self.started = {}
        self.latencies = []
        self.frames = 0
        self.work_ms = 0.0
        self.latest_ms = None

    def apply(self, e):
        key = e["id"]
        if e["event"] == "queue":
            self.queue[key] = e["image"]
        elif e["event"] == "start":
            self.started[key] = e.get("time")
            image = self.queue.pop(key)
            # Keep the last decoded output visible until the next batch is ready.
            previous = self.slots[e["slot"]]
            if e.get("stage") == "decode" and previous:
                image = previous["image"]
            self.slots[e["slot"]] = dict(id=key, image=image, busy=True)
            if previous and "backend" in previous:
                self.slots[e["slot"]]["backend"] = previous["backend"]
        elif e["event"] == "cancel":
            self.queue.pop(key, None)
            self.started.pop(key, None)
            for slot in self.slots:
                if slot and slot["id"] == key:
                    slot["busy"] = False
        else:
            for slot in self.slots:
                if slot and slot["id"] == key:
                    slot["busy"] = False
                    if e.get("backend"):
                        slot["backend"] = e["backend"]
                    if e.get("image"):
                        slot["image"] = e["image"]
                    if "verdict" in e:
                        slot["verdict"] = e["verdict"]
            start = self.started.pop(key, None)
            if e["event"] == "finish":
                self.frames += e.get("frames", 1)
                if start is not None:
                    self.latest_ms = (e["time"] - start) * 1000
                    self.work_ms += self.latest_ms
                    insort(self.latencies, self.latest_ms)
                if "verdict" in e:
                    result = e["verdict"]
                    self.verdicts[result] = self.verdicts.get(result, 0) + 1
                self.count += 1
                self.active_seconds.add(int(e["time"] - self.start))
                self.recent.append(e["time"])
            else:
                self.failures += 1

    def status(self, now, limit, running):
        while self.recent and self.recent[0] < now - 1:
            self.recent.popleft()
        return dict(
            slots=[dict(slot) if slot else None for slot in self.slots],
            waiting=len(self.queue),
            queue=list(self.queue.values())[:limit],
            actual=len(self.recent) if running else 0,
            mean=round(self.count / max(1, len(self.active_seconds)), 2),
            p95_ms=round(self.latencies[-1 - len(self.latencies) // 20], 2)
            if self.latencies
            else None,
            count=self.count,
            frames=self.frames,
            work_ms=round(self.work_ms, 2),
            latest_ms=round(self.latest_ms, 2) if self.latest_ms is not None else None,
            mean_ms=round(self.work_ms / len(self.latencies), 2)
            if self.latencies
            else None,
            failures=self.failures,
            verdicts=self.verdicts.copy(),
        )


class Timeline:
    def __init__(self, folder):
        self.folder = folder
        self.trace = Trace()
        self.identity = None
        self.generation = time.monotonic_ns()
        try:
            self.offset = int((folder / "offset").read_text())
        except FileNotFoundError:
            self.offset = 0
        self.stages = {}
        self.info = dict(phase="Starting", clips=[], index=0)
        self.start = self.end = None
        self.seconds = {}
        self.closed = None
        self.post_close = 0
        self.counts = {
            key: dict(count=0, hits=0)
            for key in ("barcode", "candidate", "catalog", "vector")
        }

    def graph(self, elapsed):
        # Cover the entire run in at most 40 equal-width bins.
        duration = max(int(elapsed), max(self.seconds, default=0)) + 1
        width = (duration + 39) // 40
        bins = [[0, 0] for _ in range((duration + width - 1) // width)]
        for second, counts in self.seconds.items():
            for i, value in enumerate(counts):
                bins[second // width][i] += value
        return dict(totals=self.counts, width=width, bins=bins)

    def close_marker(self):
        draining = self.folder / "draining"
        return draining if draining.exists() else self.folder / "closed"

    def apply(self, e):
        kind = e["event"]
        if kind in ("clip", "phase", "complete") and self.start is not None:
            self.trace.markers.append(
                dict(kind=kind, name=e.get("name"), at=(e["time"] - self.start) * 1000)
            )
        if "stage" in e:
            self.trace.stage(e, self.start)
            if e["stage"] not in self.stages:
                self.stages[e["stage"]] = Stage(1, self.start)
            stage = self.stages[e["stage"]]
            while len(stage.slots) <= e.get("slot", 0):
                stage.slots.append(None)
            stage.apply(e)
        elif kind == "init":
            self.start = e["time"]
            self.lookup_enabled = e.get("lookups", False)
            self.info.update(
                total=e["total"], reader=e["reader"], concurrent=e.get("concurrent")
            )
            self.stages = {k: Stage(n, self.start) for k, n in e["stages"].items()}
        elif kind == "lookup":
            key = e["kind"]
            self.counts[key]["count"] += e["count"]
            self.counts[key]["hits"] += e["hits"]
            second = max(0, int(e["time"] - self.start))
            self.seconds.setdefault(second, [0, 0])[
                int(key in ("catalog", "vector"))
            ] += e["count"]
        elif kind == "clip":
            self.info.update(
                phase="Recording",
                name=e["name"],
                index=e["index"],
                scenario=e["scenario"],
            )
        elif kind == "phase":
            self.info["phase"] = e["name"]
            if e["name"] == "Draining":
                self.closed = e["time"]
        elif kind == "preview":
            preview = dict(e, name=self.info["name"])
            if "details" in preview:
                self.trace.details[e["image"]] = preview.pop("details")
            self.info["preview"] = preview
        elif kind == "complete":
            if self.closed is not None:
                self.post_close += e["time"] - self.closed
                self.closed = None
            preview = self.info.get("preview")
            if preview and preview["name"] == self.info["name"] and preview["final"]:
                self.info["clips"].append(preview)
                if "session" in e:
                    self.trace.sessions[preview["image"]] = (
                        self.info["scenario"],
                        e["session"],
                        preview["boxes"],
                    )
        elif kind in ("error", "end"):
            self.end = e["time"]
            self.info.update(
                phase="Failed" if kind == "error" else "Complete",
                error=e.get("message"),
            )

    def status(self, limit, running):
        path = self.folder / "events.jsonl"
        if path.is_file():
            with path.open("rb") as f:
                stat = os.fstat(f.fileno())
                if self.identity is not None and (
                    self.identity != stat.st_ino or stat.st_size < self.offset
                ):
                    self.__init__(self.folder)
                self.identity = stat.st_ino
                f.seek(self.offset)
                for line in f:
                    if not line.endswith(b"\n"):
                        break
                    self.apply(json.loads(line))
                    self.offset += len(line)
        if self.end is None and not running:
            self.info.update(
                phase="Interrupted",
                error="Worker exited. Check the development run log.",
            )
        now = time.monotonic()
        elapsed = (self.end or now) - self.start if self.start else 0
        if not running:
            for stage in self.stages.values():
                stage.queue.clear()
                for slot in stage.slots:
                    if slot:
                        slot["busy"] = False
        return dict(
            self.info,
            run=self.folder.name,
            generation=str(self.generation),
            running=running,
            elapsed=max(0, elapsed),
            post_close=self.post_close
            + (
                max(0, (self.end or now) - self.closed)
                if self.closed is not None and (self.end or running)
                else 0
            ),
            lookups=self.graph(elapsed)
            if getattr(self, "lookup_enabled", False)
            else None,
            stages={
                name: s.status(now, limit, running) for name, s in self.stages.items()
            },
        )


class Dashboard:
    def __init__(self, root, options=None):
        if options is None:
            from inv.master import web_options

            options = web_options()
        self.root = root.resolve()
        self.library = Path(options.get("FROST_DEV_VIDEOS", "photos/custom")).resolve()
        self.uploads = self.root / "uploads"
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.limit = max(0, int(options.get("FROST_DEV_QUEUE_PREVIEW", "4")))
        self.cap = int(options.get("FROST_DEV_UPLOAD_MB", "1024")) * 1024**2
        self.lock = threading.RLock()
        self.uploading = threading.Lock()
        self.refresh_idle()
        self.live = {}
        self.timeline = None
        self.proc = None
        self.gate = self.root / "runner.lock"
        self.pointer = self.root / "latest"
        if self.pointer.exists():
            self.timeline = Timeline(self.root / self.pointer.read_text())

    def refresh_idle(self):
        self.idle = {}
        self.idle_readers = ()
        try:
            from inv.dev_run import stages
            from inv.flow import concurrent_readers
            from inv.profiles import load

            cfg = load()
            self.idle_readers = concurrent_readers(cfg)
            self.idle = {
                k: Stage(n).status(0, self.limit, False)
                for k, n in stages(cfg["settings"]).items()
            }
        except (ImportError, ValueError, FileNotFoundError):
            # The standalone web command also works without the model environment.
            pass

    def videos(self):
        return {
            p.name: p
            for folder in (self.library, self.uploads)
            for p in sorted(folder.iterdir() if folder.is_dir() else [])
            if p.suffix.lower() in EXTENSIONS and p.is_file() and not p.is_symlink()
        }

    def upload(self, name, size, stream):
        if not self.uploading.acquire(False):
            raise BlockingIOError("Upload in progress")
        try:
            return self._store_upload(name, size, stream)
        finally:
            self.uploading.release()

    def _store_upload(self, name, size, stream):
        with validated_upload(self.uploads, self.cap, name, size, stream) as (
            tmp,
            target,
        ):
            with self.lock:
                if target.name in self.videos() or os.path.lexists(target):
                    target = target.with_name(
                        target.stem + "-" + uuid.uuid4().hex[:6] + target.suffix
                    )
                # Atomic publication without overwriting a concurrent upload.
                os.link(tmp, target)
            return target.name

    def start(self, video, restore=None):
        if restore:
            from inv.benchmarks import directory

            source = directory(self.root, restore)
            if not (source / "snapshot.json").is_file():
                raise ValueError("No saved settings for this run")
            groups = [
                [Path(v).name for v in g]
                for g in json.loads((source / "jobs.json").read_text())
            ]
        elif video is None:
            # Two independent starts followed by three linked door sessions.
            groups = [
                ["IMG_0883.mov"],
                ["IMG_0884.mov"],
                ["IMG_0885.mov", "IMG_0886.mov", "IMG_0887.mov"],
            ]
        else:
            groups = [[video]]
        with self.lock, self.gate.open("a") as guard:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            videos = self.videos()
            try:
                jobs = [[str(videos[name]) for name in group] for group in groups]
            except KeyError as exc:
                raise ValueError("Video not found: " + str(exc)) from exc
            folder = self.root / uuid.uuid4().hex
            folder.mkdir()
            if restore:
                import shutil

                shutil.copy(source / "snapshot.json", folder / "restore.json")
            (folder / "jobs.json").write_text(json.dumps(jobs))
            with (folder / "run.log").open("w") as log:
                self.proc = subprocess.Popen(
                    [sys.executable, "-m", "inv.dev_run"],
                    env=dict(os.environ, FROST_TRACE_DIR=str(folder)),
                    pass_fds=(guard.fileno(),),
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            self.timeline = Timeline(folder)
            self.pointer.write_text(folder.name)

    def sources(self):
        from inv.monitor import active

        self.live = {
            p.name: self.live.get(p.name) or Timeline(p) for p in active(self.root)
        }
        return self.live

    def status(self, source="auto"):
        with self.lock:
            sources = self.sources()
            names = {}
            selected = None
            for key, timeline in sources.items():
                try:
                    status = timeline.status(self.limit, True)
                    closed = timeline.close_marker()
                    if closed.exists():
                        status.update(
                            phase="Draining",
                            post_close=max(0, time.time() - closed.stat().st_mtime),
                        )
                    names[key] = status.get("name", key)
                    if source == key or (source == "auto" and selected is None):
                        selected = status
                except FileNotFoundError:
                    continue  # session completed during poll
        return dict(selected or self.replay_status(), sources=names)

    def replay_status(self):
        with self.lock, self.gate.open("a") as guard:
            if self.proc:
                self.proc.poll()
            if not self.timeline:
                return dict(
                    phase="Ready",
                    running=False,
                    elapsed=0,
                    stages=self.idle,
                    clips=[],
                    concurrent=self.idle_readers,
                )
            try:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
                running = False
            except BlockingIOError:
                running = True
            return self.timeline.status(self.limit, running)

    def trace_data(self, run, offset=0, image=None, generation=None):
        with self.lock:
            for timeline in (self.timeline, *self.live.values()):
                if timeline and timeline.folder.name == run:
                    if image:
                        return timeline.trace.inspect(timeline.folder, image)
                    if generation is not None:
                        if str(timeline.generation) != generation:
                            return None
                        return timeline.trace.page(offset, limit=512)
                    return timeline.trace.page(offset)

    def camera(self, status):
        if status.get("running") and status.get("phase") == "Recording":
            run = status["run"]
            timeline = self.live.get(run) or self.timeline
            if timeline and timeline.folder.name == run:
                return timeline.folder / "camera.jpg"

    def image(self, key):
        if re.fullmatch("[a-f0-9]{32}", key):
            for timeline in (self.timeline, *self.live.values()):
                if timeline:
                    try:
                        if key in timeline.trace.images:
                            return timeline.trace.images[key].read_bytes()
                        folder = timeline.folder
                        if (folder / "images").is_symlink():
                            folder = folder / "images"
                        return (folder / (key + ".jpg")).read_bytes()
                    except FileNotFoundError:
                        continue


class Updates:
    """Per-viewer deltas. Snapshot JSON because stages mutate slot dictionaries in place."""

    def __init__(self):
        self.previous = {}
        self.offset = 0
        self.next_clock = 0
        self.run = None
        self.camera_stamp = None
        self.camera_data = None

    def camera(self, path):
        try:
            if path:
                stamp = path.stat().st_mtime_ns
                if stamp != self.camera_stamp:
                    raw = path.read_bytes()
                    if raw.startswith(b"\xff\xd8") and len(raw) < 150000:
                        self.camera_data = base64.b64encode(raw).decode("ascii")
                        self.camera_stamp = stamp
                return self.camera_data
        except OSError:
            pass
        self.camera_data = self.camera_stamp = None

    def thumbnails(self, stages, read):
        # Carry small JPEGs in the same packet as their slot assignment. Limit
        # retained IDs and fall back to the image route for large inputs.
        images = {}
        for row in stages.values():
            for key in [*(s.get("image") for s in row["slots"] if s), *row["queue"]]:
                if not key or key in self.sent:
                    continue
                self.sent[key] = True
                if len(self.sent) > 256:
                    self.sent.pop(next(iter(self.sent)))
                raw = read(key)
                if raw and len(raw) <= 16384:
                    images[key] = base64.b64encode(raw).decode("ascii")
        return images

    def encode(self, status, read=None, trace=None):
        run = status.get("run")
        reset = (
            not self.previous
            or self.run != run
            or (
                "generation" in status
                and self.previous.get("generation") != json.dumps(status["generation"])
            )
        )
        self.run = run
        fields = {}
        for key, value in status.items():
            if key == "stages":
                for stage, row in value.items():
                    fields["stage." + stage] = json.dumps(row, separators=(",", ":"))
            else:
                fields[key] = json.dumps(value, separators=(",", ":"))
        changes = [
            json.dumps(key) + ":" + value
            for key, value in fields.items()
            if reset or self.previous.get(key) != value
        ]
        if reset:
            self.sent = {}
        if read and any(field.startswith('"stage.') for field in changes):
            images = self.thumbnails(status["stages"], read)
            if images:
                changes.append('"images":' + json.dumps(images))
        if trace and run:
            if reset:
                self.offset = 0
            if (
                reset
                or fields.get("trace_revision") != self.previous.get("trace_revision")
                or (not status["running"] and self.previous.get("running") == "true")
            ):
                page = trace(run, self.offset)
                if page is not None:
                    self.offset = page["offset"]
                    changes.append(
                        '"timeline":' + json.dumps(page, separators=(",", ":"))
                    )
        if reset:
            changes.append('"reset":true')
        # Check for new inputs more frequently than the elapsed time display.
        # Never delay a slot, camera or phase change for a clock tick.
        if changes and status.get("running"):
            now = time.monotonic()
            if now < self.next_clock and all(
                field.startswith(('"elapsed":', '"post_close":')) for field in changes
            ):
                return None
            self.next_clock = now + 0.1
        self.previous = fields
        if changes:
            return ("data: {" + ",".join(changes) + "}\n\n").encode()
