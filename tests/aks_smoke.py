"""Run inside the CPU image with isolated networking and synthetic model responses."""

import json
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import numpy as np
from inv import aks, triton
from inv.profiles import load
from inv.runtime import Runtime
from pathlib import Path


class Model(BaseHTTPRequestHandler):
    def reply(self, data, body=None):
        head = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(head) + len(body or b"")))
        if body:
            self.send_header("Inference-Header-Content-Length", str(len(head)))
        self.end_headers()
        self.wfile.write(head + (body or b""))

    def do_GET(self):
        if self.path.endswith("ready"):
            return self.reply({})
        if self.path.endswith("config"):
            return self.reply(dict(instance_group=[dict(kind="KIND_GPU", count=1)]))
        detect = "ground" in self.path
        x, y = triton.LAYOUTS["detect" if detect else "visual"]
        self.reply(
            dict(
                inputs=[
                    dict(
                        name="INPUT__0", datatype="FP32" if detect else "FP16", shape=x
                    )
                ],
                outputs=[dict(name="OUTPUT__0", datatype="FP32", shape=y)],
            )
        )

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/ocr":
            return self.reply({"text": "milk"})
        if "ground" in self.path:
            y = np.zeros((1, 900, 18), dtype=np.float32)
            y[0, 0, :6] = [0.5, 0.5, 0.4, 0.4, 0, 0.95]
        else:
            y = np.ones((1, 1024), dtype=np.float32) / 32
        self.reply(
            dict(
                model_name=self.path.split("/")[3],
                outputs=[
                    dict(
                        name="OUTPUT__0",
                        datatype="FP32",
                        shape=y.shape,
                        parameters=dict(binary_data_size=y.nbytes),
                    )
                ],
            ),
            y.tobytes(),
        )


if __name__ == "__main__":
    import cv2

    aks.discover = lambda: {k: {f"127.0.0.{i}"} for i, k in enumerate(aks.ROLES, 2)}
    threading.Thread(target=aks.broker, daemon=True).start()
    threading.Thread(
        target=ThreadingHTTPServer(("", 8000), Model).serve_forever, daemon=True
    ).start()
    cfg = load()
    time.sleep(1)
    triton.check(cfg["settings"]["triton"])
    image = np.random.default_rng(0).integers(
        0, 256, size=(640, 360, 3), dtype=np.uint8
    )
    cv2.imwrite("state/test.jpg", image)
    runtime = Runtime(cfg, Path("state/nodes"))
    runtime.begin("test")
    try:
        items = runtime.recognize(
            [dict(path="state/test.jpg", width=360, height=640, time=0, group=0)]
        )
        assert items, items
    finally:
        runtime.close()
    server = subprocess.Popen([".venv/bin/python", "-m", "inv.aks_health", "start"])
    try:
        for _ in range(50):
            if Path("state/fridge/release.pid").exists():
                break
            if server.poll() is not None:
                raise RuntimeError("startup failed")
            time.sleep(0.2)
        for mode in ("live", "ready"):
            subprocess.run(
                [".venv/bin/python", "-m", "inv.aks_health", mode], check=True
            )
        subprocess.run([".venv/bin/python", "-m", "inv.idle", "check"], check=True)
        if Path("photos/custom/IMG_0883.mov").exists():
            from inv.azure import inside

            try:
                inside(1)
            finally:
                for log in Path("state/development").glob("*/run.log"):
                    print(log.read_text()[-2000:])
    finally:
        server.terminate()
        server.wait(timeout=20)
