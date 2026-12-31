"""Supervisor and language-neutral REQ/REP wire protocol."""

import time, json, sys, os, subprocess, tempfile, uuid
from pathlib import Path
from functools import lru_cache
import zmq, jsonschema
from inv import telemetry

types = {
    "snapshot": "object",
    "root": "string",
    "camera": "string",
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
    "spatial": ("items inventory views events camera session", "items after"),
    "motion": ("items frames views events", "items"),
    "consolidate": ("items views inventory", "items"),
    "reconcile": ("inventory before after events clear", "inventory changes"),
}


from inv.log import DEBUG, DEV, RELEASE, log
from inv.contracts import contract


def spec(k):
    a, b = stages[k]
    return dict(
        node=k,
        version=1,
        input=contract(k, "input", a, types),
        output=contract(k, "output", b, types),
    )


def compatible(k, manifest):
    expected = spec(k)
    if manifest == expected:
        return True
    # The original v1 workers only consume tracks. The supervisor sends
    # them the original payloads, so their exact manifests remain valid.
    if k not in ("visual", "barcode", "ocr"):
        return False
    expected["input"]["properties"].pop("crops")
    if k == "visual":
        expected["input"]["properties"].pop("vectors")
        expected["output"]["properties"].pop("vectors")
    return manifest == expected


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


_envelope = jsonschema.Draft202012Validator(envelope)


@lru_cache
def validator(k, side):
    schema = spec(k)[side]
    standard = jsonschema.Draft202012Validator(schema)
    # Compile only our fixed payload contracts. Never compile manifests
    # supplied by a worker. Older isolated environments can still run.
    try:
        import fastjsonschema
    except ImportError:
        return standard.validate
    compiled = fastjsonschema.compile(schema, use_default=False)

    def validate(payload):
        try:
            compiled(payload)
        except fastjsonschema.JsonSchemaException:
            # Preserve the standard diagnostics and exception type.
            standard.validate(payload)

    return validate


def check(msg, k, side):
    _envelope.validate(msg)
    if msg["schema"] != k + "." + side:
        raise ValueError("incompatible schema")
    validator(k, side)(msg["payload"])


def uid():
    return uuid.uuid4().hex


class Runtime:
    def __init__(self, cfg, root, suffix=""):
        self.suffix = suffix
        self.flow = None
        self.history = {}
        self.cfg = cfg
        self.root = Path(root)
        self.root.mkdir(exist_ok=True, parents=True)
        self.live = {}
        self.context = zmq.Context.instance()
        for k, n in cfg.get("nodes", {}).items():
            if not compatible(k, n.get("contract", spec(k))):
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
            log(DEBUG, f"Stopping worker {k}{self.suffix} pid={p.pid}")
            s.close(0)
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(3)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            (self.root / (k + self.suffix + ".pid")).unlink(missing_ok=True)

    def recognize(self, views, **options):
        from inv.flow import make_flow

        if self.flow is None:
            self.flow = make_flow(self)
        try:
            return self.flow.run(views, **options)
        except BaseException:
            self.flow.close()
            self.flow = None
            raise

    def close(self):
        if self.flow:
            self.flow.close()
            self.flow = None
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
        if self.cfg.get("settings", {}).get("low_memory") and "command" not in n:
            # Each worker repeatedly allocates and releases large frame buffers.
            # Let glibc return those pages instead of growing per-thread heaps.
            env.setdefault("MALLOC_MMAP_THRESHOLD_", "2097152")
        if self.cfg.get("settings", {}).get("parallel_crops") and "command" not in n:
            # Concurrent tools each process only one frame or a few crops.
            # Geometry checks run after recognition and can use the freed cores.
            geometry = k == "consolidate" and self.cfg["settings"].get("follow_segments")
            env.setdefault("OPENCV_FOR_THREADS_NUM", "5" if geometry else "2")
            env.setdefault("OPENBLAS_NUM_THREADS", "1")
        settings = self.cfg.get("settings", {})
        gpu_decode = (
            k == "sample"
            and "command" not in n
            and settings.get("decoder", "cpu") != "cpu"
        )
        if settings.get("triton") and not gpu_decode:
            env["CUDA_VISIBLE_DEVICES"] = ""
        with (self.root / (k + ".log")).open("a") as output:
            p = subprocess.Popen(
                [*cmd, endpoint],
                stdout=output,
                stderr=output,
                env=env,
            )
        log(DEBUG, f"Started worker {k}{self.suffix} pid={p.pid}")
        s = self.context.socket(zmq.REQ)
        s.connect(endpoint)
        self.live[k] = (p, s)
        (self.root / (k + self.suffix + ".pid")).write_text(str(p.pid))
        handshake = {"op": "describe"}
        if prepare and "command" not in n:
            handshake["prepare"] = {**self.cfg["settings"], **n.get("settings", {})}
        if not compatible(k, self.request(k, handshake)):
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
        self.history = {}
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
        # Supply only relevant history to replaceable workers, never a DB handle.
        config = msg["config"]
        if k == "visual" and config.get("spatial_tracking"):
            config["tracking_pass"] = self.correlation
        if k == "visual" and config.get("inventory_barcode_first", True):
            config["sku_history"] = {
                hits[0]: self.history[hits[0]]
                for hits in data["codes"]
                if len(hits) == 1 and self.history.get(hits[0])
            }
            if telemetry.folder:
                keys = [hits[0] for hits in data["codes"] if len(hits) == 1]
                telemetry.lookup(
                    "barcode",
                    len(keys),
                    sum(key in config["sku_history"] for key in keys),
                )
        if k == "fusion" and config.get("history_bonus", 0.01):
            config["prior_skus"] = sorted(
                {
                    m["code"]
                    for matches in data["matches"]
                    for m in matches
                    if m["code"] in self.history
                }
            )
            if telemetry.folder:
                keys = [m["code"] for matches in data["matches"] for m in matches]
                telemetry.lookup(
                    "candidate", len(keys), sum(key in self.history for key in keys)
                )
        gpu = (
            (k == "quality" and (config.get("magika", True) or "command" in n))
            or k
            in (
                "detect",
                "arms",
                "pose",
                "visual",
                "ocr",
            )
            or (k == "segment" and not self.cfg["settings"].get("triton"))
            or n.get("gpu")
        )
        for attempt in range(2):
            try:
                if k not in self.live:
                    self.start(k)
                log(
                    DEBUG,
                    f"Request session={self.session} node={k}{self.suffix} id={msg['id']} attempt={attempt + 1}",
                )
                start = time.monotonic()
                ans = self.request(k, msg)
                check(ans, k, "output")
                if ans["parent"] != msg["id"] or any(
                    ans[f] != msg[f]
                    for f in ("camera", "session", "storage", "correlation")
                ):
                    raise ValueError("unrelated response")
                self.parent = ans["id"]
                elapsed = time.monotonic() - start
                log(
                    DEBUG,
                    f"Response id={msg['id']} backend={ans.get('backend')} elapsed_ms={elapsed * 1000:.2f}",
                )
                if ans.get("fallback"):
                    log(
                        RELEASE,
                        f"WARNING: {k} switched to CPU after CUDA failure: {ans['fallback']}",
                    )
                with (self.root / "metrics.jsonl").open("a") as f:
                    print(
                        json.dumps(
                            dict(
                                node=k,
                                session=self.session,
                                started=start,
                                seconds=elapsed,
                                attempt=attempt,
                                backend=ans.get("backend"),
                                fallback=ans.get("fallback"),
                            )
                        ),
                        file=f,
                    )
                return ans["payload"]
            except Exception as exc:
                log(
                    RELEASE if attempt else DEV,
                    f"Worker {k}{self.suffix} {type(exc).__name__} session={self.session} {'failed' if attempt else 'retrying'}",
                )
                self.stop(k)
                if attempt:
                    raise
            finally:
                if gpu and k not in self.cfg.get("settings", {}).get("keep_warm", []):
                    self.stop(k)
