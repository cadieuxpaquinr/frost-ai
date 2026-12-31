"""Pod-local slot broker. A connection owns a reservation until the client closes."""

import json, os, socket, ssl, time, threading, ipaddress
from pathlib import Path
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import ThreadingTCPServer, StreamRequestHandler
from urllib.request import urlopen
from urllib.request import Request

ROLES = ("detect", "visual", "ocr")
ADDRESS = ("127.0.0.1", 18888)


@contextmanager
def slot(role, timeout, priority=1):
    with socket.create_connection(ADDRESS, timeout=timeout) as s:
        s.sendall(f"{role} {priority}\n".encode())
        with s.makefile("rb") as f:
            host = f.readline(128).strip().decode()
            if not host:
                raise TimeoutError("No ready " + role + " pod")
            yield str(ipaddress.IPv4Address(host)) + ":8000"


def request(cfg, role, fn):
    for attempt in range(2):
        try:
            with slot(role, cfg["timeout"], cfg.get("priority", 1)) as endpoint:
                return fn(endpoint)
        except (OSError, RuntimeError):
            if attempt:
                raise
            time.sleep(0.25)


def status():
    with urlopen("http://127.0.0.1:18889/", timeout=2) as f:
        return json.load(f)


class Pool:
    def __init__(self):
        self.cv = threading.Condition()
        self.ready = {k: set() for k in ROLES}
        self.busy = {}
        self.waiting = {k: [] for k in ROLES}
        self.done = dict.fromkeys(ROLES, 0)
        self.service = dict.fromkeys(ROLES, 0.0)
        self.since = self.sampled = time.monotonic()
        self.gpu = {}
        self.history = []
        self.cost = 0.0

    @contextmanager
    def reserve(self, k, p):
        with self.cv:
            q = self.waiting[k]
            ticket = (p, time.monotonic(), id(threading.current_thread()))
            q.append(ticket)
            try:
                if not self.cv.wait_for(
                    lambda: min(q) == ticket and self.ready[k] - self.busy.keys(), 25
                ):
                    raise TimeoutError(k)
                ip = min(self.ready[k] - self.busy.keys())
                start = time.monotonic()
                self.busy[ip] = (k, start)
            finally:
                q.remove(ticket)
                self.cv.notify_all()
        try:
            yield ip
        finally:
            with self.cv:
                del self.busy[ip]
                self.done[k] += 1
                self.service[k] = 0.8 * self.service[k] + 0.2 * (
                    time.monotonic() - start
                )
                self.cv.notify_all()

    def report(self, a):
        with self.cv:
            now = time.monotonic()
            rows = {}
            for k in ROLES:
                busy = [ip for ip, (role, _) in self.busy.items() if role == k]
                q = self.waiting[k]
                rows[k] = dict(
                    ready=sorted(self.ready[k]),
                    busy=busy,
                    queued=len(q),
                    oldest=max((now - t for _, t, _ in q), default=0),
                    rps=self.done[k] / max(0.001, now - self.since),
                )
            target = {k: a[k] for k in ROLES[:2]}
            for _ in range(a["gpu_limit"] - sum(target.values())):

                def score(k):
                    r = rows[k]
                    return (
                        (r["oldest"] + self.service[k] * len(self.waiting[k]) + 0.001)
                        / target[k]
                        if len(r["busy"]) + r["queued"] > target[k]
                        else 0
                    )

                k = max(target, key=score)
                if not score(k):
                    break
                target[k] += 1
            target["ocr"] = min(
                a["ocr_limit"], max(1, len(rows["ocr"]["busy"]) + rows["ocr"]["queued"])
            )
            if a.get("fixed"):
                target.update(
                    detect=a["detect"], visual=a["visual"], ocr=a["ocr_limit"]
                )
            rate = 1.0994 + 0.836 * sum(len(rows[k]["ready"]) for k in ROLES[:2])
            self.cost += rate * (now - self.sampled) / 3600
            self.sampled = now
            if not self.history or self.history[-1]["target"] != target:
                self.history = (self.history + [dict(time=time.time(), target=target)])[
                    -8:
                ]
            return dict(
                gpu=self.gpu,
                history=self.history,
                cost=round(self.cost, 4),
                profile=a["name"],
                roles=rows,
                target=target,
                cad_per_hour=round(
                    1.0994 + 0.836 * sum(len(rows[k]["ready"]) for k in ROLES[:2]), 4
                ),
            )


def discover():
    root = Path("/var/run/secrets/kubernetes.io/serviceaccount")
    ns = (root / "namespace").read_text().strip()
    url = f"https://kubernetes.default.svc/apis/discovery.k8s.io/v1/namespaces/{ns}/endpointslices"
    req = Request(
        url, headers={"Authorization": "Bearer " + (root / "token").read_text().strip()}
    )
    ready = {k: set() for k in ROLES}
    with urlopen(
        req, context=ssl.create_default_context(cafile=str(root / "ca.crt")), timeout=4
    ) as f:
        for item in json.load(f)["items"]:
            name = item["metadata"]["labels"].get("kubernetes.io/service-name", "")
            role = name.removeprefix("frost-")
            if (
                name != "frost-" + role
                or role not in ready
                or item["addressType"] != "IPv4"
            ):
                continue
            for e in item["endpoints"]:
                c = e["conditions"]
                if c.get("ready") and not c.get("terminating"):
                    ready[role].update(e["addresses"])
    return ready


def sample_gpu(pool):
    while True:
        data = {}
        for ip in pool.ready["detect"] | pool.ready["visual"]:
            try:
                with urlopen(f"http://{ip}:8002/metrics", timeout=1) as f:
                    for line in f.read().decode().splitlines():
                        if line.startswith("nv_gpu_utilization{"):
                            data[ip] = round(float(line.split()[1]) * 100)
            except (OSError, ValueError, IndexError):
                pass
        pool.gpu = data
        time.sleep(4)


def broker():
    from inv.profiles import load

    a = load()["azure"]
    a.update(json.loads(os.getenv("FROST_CAPACITY", "{}")))
    pool = Pool()

    threading.Thread(target=sample_gpu, args=(pool,), daemon=True).start()

    class Lease(StreamRequestHandler):
        def handle(self):
            self.connection.settimeout(90)
            k, p = self.rfile.readline(64).decode().split()
            with pool.reserve(k, int(p)) as ip:
                self.wfile.write((ip + "\n").encode())
                self.rfile.read(1)

    class Metrics(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path in ("/ready","/live"):
                with pool.cv:
                    healthy = self.path == "/live" or all(pool.ready.values())
                self.send_response(200 if healthy else 503)
                self.end_headers()
                return
            data = json.dumps(pool.report(a)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

    ThreadingTCPServer.allow_reuse_address = True
    for srv in (
        ThreadingTCPServer(ADDRESS, Lease),
        ThreadingHTTPServer(("", 18889), Metrics),
    ):
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    while True:
        try:
            ready = discover()
        except Exception as e:
            print("Endpoint discovery failed", e, flush=True)
            ready = {k: set() for k in ROLES}
        with pool.cv:
            pool.ready = ready
            pool.cv.notify_all()
        time.sleep(2)


def read(cfg, path):
    data = Path(path).read_bytes()

    def call(host):
        with urlopen("http://" + host + "/ocr", data, timeout=cfg["timeout"]) as f:
            return json.load(f)["text"]

    return request(cfg, "ocr", call)


def ocr():
    import cv2, numpy as np
    from inv.nodes.ocr import build

    engine = build("v6-small", "cpu", int(os.getenv("OCR_THREADS", "3")))
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            if self.path != "/ocr" or not 0 < n <= 32 * 1024**2:
                return self.send_error(400)
            x = cv2.imdecode(np.frombuffer(self.rfile.read(n), dtype=np.uint8), 1)
            if x is None:
                return self.send_error(400)
            with lock:
                data = json.dumps(dict(text=engine(x))).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(data)

    ThreadingHTTPServer(("", 8000), Handler).serve_forever()


if __name__ == "__main__":
    import sys

    {"broker": broker, "ocr": ocr}[sys.argv[1]]()
