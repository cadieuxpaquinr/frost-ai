"""One storage owner, ordered analysis and independent live reception."""

from collections import deque
from contextlib import closing, ExitStack
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
import traceback
import uuid

from inv.capture import write
from inv.dashboard import validated_upload
from inv.log import log, DEV, RELEASE
from inv.nodes.store import db, commit
from inv.pipeline import consume, pending, session_runtime, lock
from inv.recorders import inspect_clip, settings
from inv.rtsp import record, receiver_command, cleanup
from inv.server_config import Options


class Conflict(Exception):
    pass


def read(path):
    return json.loads(path.read_text())


def recover(root, job):
    with closing(db(root)) as con:
        row = con.execute(
            "select final,data from sessions where id=?", (job.name,)
        ).fetchone()
        if not row:
            return "failed"
        data = json.loads(row[1])
        if not row[0]:
            data["needs_review"] = True
            commit(con, job.name, True, data)
        return "review" if data.get("needs_review") else "complete"


def listening(pid, port):
    # A TCP probe would consume the single-publisher FFmpeg listener.
    sockets = {
        f"socket:[{parts[9]}]"
        for row in Path("/proc/net/tcp").read_text().splitlines()[1:]
        if (parts := row.split())[3] == "0A" and parts[1].endswith(f":{port:04X}")
    }
    for fd in Path(f"/proc/{pid}/fd").glob("*"):
        try:
            if os.readlink(fd) in sockets:
                return True
        except FileNotFoundError:
            continue
    return False


class Server:
    def __init__(self, cfg, root):
        self.cfg = cfg
        self.root = root
        self.opts = Options.read(cfg)
        self.folder = root / "queue"
        self.folder.mkdir(exist_ok=True)
        self.stop = threading.Event()
        self.status_changed = threading.Event()
        self.guard = threading.RLock()
        self.waiting = deque()
        self.active = None
        self.live = None
        self.listener = None
        self.last = None
        self.uploading = threading.Lock()
        self.threads = []
        self.digests = {}
        self.capture = cfg.get("capture", {})
        if self.opts.input == "pull":
            if not cfg["source"].startswith(("rtsp://", "/dev/video", "csi://")):
                raise ValueError("pull requires a camera source")
            self.capture = settings(cfg["source"], self.capture)
        db(root).close()

    def result(self, job):
        return read(job / "server.json")

    def update(self, job, **fields):
        row = self.result(job) if (job / "server.json").exists() else dict(id=job.name)
        row.update(fields)
        write(job / "server.json", row)
        return row

    def status(self):
        with self.guard:
            return dict(
                mode=self.opts.input,
                uploading=self.uploading.locked(),
                ready=not self.stop.is_set()
                and (self.opts.input != "push" or bool(self.live or self.listener)),
                active=self.active.name if self.active else None,
                capturing=self.live.name if self.live else None,
                queued=[j.name for j in self.waiting],
                last=self.last,
            )

    def lookup(self, key):
        if not re.fullmatch(r"[0-9]+-[0-9a-f]{8}", key):
            raise FileNotFoundError
        with self.guard:
            job = self.folder / key
            result = self.result(job)
            result["position"] = (
                self.waiting.index(job) + 1 if job in self.waiting else 0
            )
            return result

    def room(self):
        if self.stop.is_set() or len(self.waiting) >= self.opts.queue_depth:
            raise Conflict("Session queue unavailable")

    def new(self):
        job = self.folder / f"{time.time_ns()}-{uuid.uuid4().hex[:8]}"
        job.mkdir()
        return job

    def enqueue(self, job, mode, **extra):
        row = self.update(job, mode=mode, state="queued", **extra)
        write(job / "job.json", dict(live=True, source=mode, opened=time.time()))
        self.waiting.append(job)
        return row

    def upload(self, name, size, stream):
        if self.opts.input != "file" or not self.uploading.acquire(False):
            raise Conflict("File input unavailable")
        try:
            with self.guard:
                self.room()
            with validated_upload(
                self.root, self.opts.upload_mb * 1024**2, name, size, stream
            ) as (tmp, target):
                with tmp.open("rb") as src:
                    digest = hashlib.file_digest(src, "sha256").hexdigest()
                with self.guard:
                    self.room()
                    if digest in self.digests:
                        previous = self.lookup(self.digests[digest])
                        if previous["state"] != "failed":
                            return previous
                    job = self.new()
                    tmp.replace(job / "source.video")
                    row = self.enqueue(job, "file", digest=digest)
                    self.digests[digest] = job.name
                    return row
        finally:
            self.uploading.release()

    def door(self, action):
        with self.guard:
            if self.opts.input != "pull":
                raise Conflict("Door events require pull mode")
            if action == "close" and self.live:
                (self.live / "close").touch()
                return self.result(self.live)
            if action != "open" or self.live:
                raise Conflict("Door already in that state")
            self.room()
            self.live = self.new()
            row = self.enqueue(self.live, "pull")
            self.spawn(self.pull, self.live)
            return row

    def pull(self, job):
        try:
            record(
                job,
                self.cfg["source"],
                self.capture,
                camera=bool(self.cfg.get("_monitor")),
            )
        except Exception:
            (job / "failed").touch()
            log(RELEASE, f"Camera failed session={job.name}")
        finally:
            with self.guard:
                self.live = None

    def push(self):
        o = self.opts
        url = f"rtsp://{o.push_host}:{o.push_port}{o.push_path}"
        while not self.stop.is_set():
            if len(self.waiting) >= o.queue_depth:
                self.stop.wait(0.1)
                continue
            job = self.new()
            cmd = receiver_command(
                url,
                job,
                True,
                self.capture.get("segment_seconds", 1),
                follow=self.capture.get("follow_segments", False),
                camera=bool(self.cfg.get("_monitor")),
            )
            cmd[cmd.index("-listen_timeout") + 1] = "-1"
            accepted = False
            with (job / "capture.log").open("w") as output:
                proc = subprocess.Popen(
                    cmd, stdin=subprocess.PIPE, stdout=output, stderr=output
                )
                try:
                    while True:
                        done = proc.poll() is not None
                        if not done and not self.listener and not accepted:
                            if listening(proc.pid, o.push_port):
                                self.listener = proc
                                self.status_changed.set()
                        if not accepted and any(job.glob("*.mkv")):
                            with self.guard:
                                self.live = job
                                self.status_changed.set()
                                self.enqueue(job, "push")
                                accepted = True
                        if done:
                            break
                        if self.stop.wait(0.05):
                            if accepted:
                                proc.stdin.write(b"q\n")
                                proc.stdin.flush()
                                proc.wait(timeout=10)
                            break
                    if accepted:
                        if proc.poll() != 0:
                            raise RuntimeError("RTSP receiver failed")
                        inspect_clip(job, self.capture, False)
                        (job / "closed").touch()
                except Exception:
                    if accepted:
                        (job / "failed").touch()
                finally:
                    cleanup(proc)
                    (job / "camera.jpg").unlink(missing_ok=True)
                    self.listener = None
                    with self.guard:
                        self.live = None
                    self.status_changed.set()
            if not accepted:
                shutil.rmtree(job)
                if not self.stop.is_set():
                    log(RELEASE, "RTSP listener exited before receiving video")
                    self.stop.wait(1)

    def restore(self):
        for path in sorted(self.folder.glob("*/server.json")):
            job = path.parent
            row = read(path)
            if row.get("digest"):
                self.digests[row["digest"]] = job.name
            if row["state"] in ("complete", "review", "failed"):
                self.last = row
                self.cleanup(job, row["state"])
            else:
                if row["mode"] == "segments" and not (job / "closed").exists():
                    self.live = job
                    (job / "failed").unlink(missing_ok=True)
                self.waiting.append(job)
        if any(job not in self.waiting for job in pending(self.root)):
            raise ValueError(
                "Resolve earlier standalone jobs before starting release mode"
            )

    def cleanup(self, job, state):
        (job / "done").touch()
        if state in ("complete", "review"):
            (job / "source.video").unlink(missing_ok=True)
            for f in job.glob("*.mkv"):
                f.unlink()

    def process(self, job, runtime):
        row = self.result(job)
        file = row["mode"] == "file"
        reason = None
        for attempt in range(self.opts.retries + 1):
            try:
                self.update(job, state="processing", attempt=attempt + 1)
                with closing(db(self.root)) as con:
                    if con.execute(
                        "select 1 from sessions where id=? and final=1", (job.name,)
                    ).fetchone():
                        break
                if file and not (job / "closed").exists():
                    for path in job.glob("*.mkv"):
                        path.unlink()
                    for flag in ("failed", "close", "draining"):
                        (job / flag).unlink(missing_ok=True)

                    def publish():
                        try:
                            record(
                                job,
                                job / "source.video",
                                self.capture,
                                camera=bool(self.cfg.get("_monitor")),
                            )
                        except Exception:
                            (job / "failed").touch()
                            raise

                    with ThreadPoolExecutor(1) as pool:
                        future = pool.submit(publish)
                        consume(self.cfg, self.root, job, runtime)
                        future.result()
                else:
                    if self.live != job and not (job / "closed").exists():
                        raise RuntimeError("Interrupted capture")
                    if (job / "closed").exists():
                        (job / "failed").unlink(missing_ok=True)
                    consume(self.cfg, self.root, job, runtime)
                reason = None
                break
            except Exception as exc:
                reason = type(exc).__name__
                (job / "error.log").write_text(traceback.format_exc())
                log(
                    RELEASE,
                    f"Session {job.name} attempt={attempt + 1} failed ({reason})",
                )
                if self.stop.is_set() and row["mode"] == "segments":
                    return
                while self.live == job:
                    time.sleep(0.05)
        state = recover(self.root, job)
        self.last = self.update(job, state=state, error=reason)
        self.cleanup(job, state)

    def analyze(self):
        with session_runtime(self.cfg, self.root) as runtime:
            while not self.stop.is_set():
                with self.guard:
                    job = self.waiting.popleft() if self.waiting else None
                    self.active = job
                if job:
                    self.process(job, runtime)
                else:
                    self.stop.wait(0.05)

    def spawn(self, fn, *args):
        def run():
            try:
                fn(*args)
            except Exception:
                traceback.print_exc()
                self.crashed = True
                self.stop.set()

        with self.guard:
            self.threads = [t for t in self.threads if t.is_alive()]
            t = threading.Thread(target=run)
            self.threads.append(t)
            t.start()

    restarting = False

    def request_restart(self):
        self.restarting = True
        self.stop.set()

    def run(self, options):
        from inv.web import serve_release

        with lock(self.root):
            self.restore()
            self.crashed = False
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: self.stop.set())
            with serve_release(self, options), ExitStack() as stack:
                if self.opts.input == "push":
                    with socket.socket() as probe:
                        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                        probe.bind((self.opts.push_host, self.opts.push_port))
                pid = self.root / "release.pid"
                pid.write_text(str(os.getpid()))
                stack.callback(pid.unlink, missing_ok=True)
                self.spawn(self.analyze)
                if os.getenv("FROST_IDLE_CLUSTER") and self.opts.input == "file":
                    from inv.idle import watch

                    self.spawn(watch, self, self.cfg["azure"]["idle_minutes"] or 30)
                if self.opts.input == "push":
                    self.spawn(self.push)
                self.stop.wait()
                with self.guard:
                    if self.live and self.opts.input == "pull":
                        (self.live / "close").touch()
                    if self.live and self.opts.input == "segments":
                        (self.live / "failed").touch()
                        self.live = None
                for t in self.threads:
                    t.join()
            if self.crashed:
                raise RuntimeError("Server worker stopped")
        if self.restarting:
            from inv.admin import reexec

            reexec()


def client(cfg, command, args, config=None):
    from http.client import HTTPConnection
    from inv import access, master
    from urllib.parse import quote

    o = Options.read(cfg)
    headers = {}
    if not access.local(o.control_host) or access.require_local(
        master.web_options(config)
    ):
        headers["Authorization"] = access.basic(access.key("control"))
    conn = HTTPConnection(
        o.control_host if o.control_host != "0.0.0.0" else "127.0.0.1",
        o.control_port,
        timeout=120,
    )
    try:
        if command == "submit" and len(args) == 1:
            path = Path(args[0])
            with path.open("rb") as src:
                conn.request(
                    "POST",
                    "/api/upload",
                    src,
                    {
                        **headers,
                        "X-Frost-Filename": quote(path.name),
                        "Content-Length": str(path.stat().st_size),
                        "Content-Type": "application/octet-stream",
                    },
                )
        elif command == "door" and args in (["open"], ["close"]):
            conn.request(
                "POST",
                "/api/door/" + args[0],
                b"{}",
                {**headers, "Content-Type": "application/json"},
            )
        elif command == "status" and len(args) <= 1:
            conn.request(
                "GET",
                "/api/sessions/" + quote(args[0], safe="") if args else "/api/status",
                headers=headers,
            )
        else:
            raise ValueError("Expected submit FILE, status [ID] or door open|close")
        response = conn.getresponse()
        if response.status == 401:
            raise ValueError(
                "Control login required. Check the configuration and control.key."
            )
        data = json.load(response)
        if response.status >= 400:
            raise ValueError(data.get("error", "Request failed"))
        return data
    finally:
        conn.close()
