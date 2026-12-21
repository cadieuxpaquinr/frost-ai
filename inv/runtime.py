"""Supervisor and language-neutral REQ/REP wire protocol."""

import time, json, sys, os, subprocess, tempfile, uuid, traceback
from pathlib import Path
import zmq, jsonschema

types = {
    "snapshot": "object",
    "root": "string",
    "session": "string",
    "final": "boolean",
    "folder": "string",
    "files": "array",
    "frames": "array",
    "activity": "array",
    "views": "array",
    "objects": "array",
    "segments": "array",
    "tracks": "array",
    "codes": "array",
    "matches": "array",
    "texts": "array",
    "items": "array",
    "before": "array",
    "after": "array",
    "inventory": "array",
    "changes": "array",
    "clear": "boolean",
    "events": "array",
}
stages = {
    "store": ("snapshot root session final", "changes"),
    "sample": ("files folder", "frames"),
    "hands": ("frames", "activity"),
    "arms": ("frames", "activity"),
    "pose": ("frames", "activity"),
    "quality": ("frames", "frames"),
    "select": ("frames activity", "views events clear"),
    "detect": ("views", "objects"),
    "segment": ("objects", "segments"),
    "track": ("segments", "tracks"),
    "barcode": ("tracks", "codes"),
    "visual": ("tracks codes", "matches"),
    "ocr": ("tracks matches", "texts"),
    "fusion": ("tracks matches codes texts", "items"),
    "consolidate": ("items views inventory", "items"),
    "reconcile": ("inventory before after events clear", "inventory changes"),
}


from inv.contracts import contract


def spec(k):
    a, b = stages[k]
    return dict(
        node=k,
        version=1,
        input=contract(k, "input", a, types),
        output=contract(k, "output", b, types),
    )


fields = "id session storage camera correlation parent producer model".split()
envelope = dict(
    type="object",
    required=fields + ["version", "timestamp", "payload", "schema"],
    properties={
        **{k: {"type": "string"} for k in fields},
        "version": {"const": 1},
        "timestamp": {"type": "number"},
        "schema": {"type": "string"},
        "payload": {"type": "object"},
    },
)


def check(msg, k, side):
    jsonschema.validate(msg, envelope)
    if msg["schema"] != k + "." + side:
        raise ValueError("incompatible schema")
    jsonschema.validate(msg["payload"], spec(k)[side])


def uid():
    return uuid.uuid4().hex


class Runtime:
    def __init__(self, cfg, root):
        self.cfg = cfg
        self.root = Path(root)
        self.root.mkdir(exist_ok=True, parents=True)
        self.live = {}
        self.context = zmq.Context.instance()
        for k, n in cfg.get("nodes", {}).items():
            if n.get("contract", spec(k)) != spec(k):
                raise ValueError("incompatible node " + k)

        self.tmp = tempfile.TemporaryDirectory()

    def preflight(self):
        for k, n in self.cfg.get("nodes", {}).items():
            if "command" in n:
                try:
                    self.start(k)
                finally:
                    self.stop(k)

    def stop(self, k):
        if k in self.live:
            p, s = self.live.pop(k)
            s.close(0)
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            (self.root / (k + ".pid")).unlink(missing_ok=True)

    def close(self):
        for k in list(self.live):
            self.stop(k)
        self.tmp.cleanup()

    def start(self, k, prepare=False):
        n = self.cfg.get("nodes", {}).get(k, {})
        endpoint = "ipc://" + self.tmp.name + "/" + uid()
        cmd = n.get(
            "command",
            [
                ".hands/bin/python" if k == "hands" else sys.executable,
                "-m",
                "inv.worker",
                k,
            ],
        )
        env = {**os.environ, "OMP_NUM_THREADS": "4", "HF_HUB_OFFLINE": "1"}
        if self.cfg.get("settings", {}).get("triton"):
            env["CUDA_VISIBLE_DEVICES"] = ""
        with (self.root / (k + ".log")).open("a") as log:
            p = subprocess.Popen(
                [*cmd, endpoint],
                stdout=log,
                stderr=log,
                env=env,
            )
        s = self.context.socket(zmq.REQ)
        s.connect(endpoint)
        self.live[k] = (p, s)
        (self.root / (k + ".pid")).write_text(str(p.pid))
        handshake = {"op": "describe"}
        if prepare and "command" not in n:
            handshake["prepare"] = {**self.cfg["settings"], **n.get("settings", {})}
        if self.request(k, handshake) != spec(k):
            raise ValueError("bad node manifest " + k)

    def request(self, k, m):
        p, s = self.live[k]
        s.send_json(m)
        end = time.monotonic() + self.cfg.get("timeout", 900)
        while not s.poll(250):
            if p.poll() != None or time.monotonic() > end:
                raise RuntimeError("unavailable " + k)
        reply = s.recv_json()
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return reply

    def begin(self, session):
        self.session = session
        self.parent = ""
        self.correlation = uid()

    def call(self, k, **data):
        n = self.cfg.get("nodes", {}).get(k, {})
        msg = dict(
            id=uid(),
            version=1,
            schema=k + ".input",
            session=self.session,
            storage=self.cfg["storage"],
            camera=self.cfg["camera"],
            timestamp=time.time(),
            correlation=self.correlation,
            parent=self.parent,
            producer="supervisor",
            model=n.get("model", k + "-1"),
            payload=data,
            config={**self.cfg.get("settings", {}), **n.get("settings", {})},
        )
        check(msg, k, "input")
        gpu = k in (
            "quality",
            "detect",
            "arms",
            "pose",
            "segment",
            "visual",
            "ocr",
        ) or n.get("gpu")
        for attempt in range(2):
            try:
                if k not in self.live:
                    self.start(k)
                start = time.monotonic()
                ans = self.request(k, msg)
                check(ans, k, "output")
                if ans["parent"] != msg["id"] or any(
                    ans[f] != msg[f]
                    for f in ("camera", "session", "storage", "correlation")
                ):
                    raise ValueError("unrelated response")
                self.parent = ans["id"]
                if ans.get("fallback"):
                    print(
                        f"WARNING: {k} switched to CPU after CUDA failure: {ans['fallback']}",
                        file=sys.stderr,
                        flush=True,
                    )
                with (self.root / "metrics.jsonl").open("a") as f:
                    print(
                        json.dumps(
                            dict(
                                node=k,
                                session=self.session,
                                seconds=time.monotonic() - start,
                                attempt=attempt,
                                backend=ans.get("backend"),
                                fallback=ans.get("fallback"),
                            )
                        ),
                        file=f,
                    )
                return ans["payload"]
            except Exception:
                self.stop(k)
                if attempt:
                    raise
            finally:
                if gpu and k not in self.cfg.get("settings", {}).get("keep_warm", []):
                    self.stop(k)
