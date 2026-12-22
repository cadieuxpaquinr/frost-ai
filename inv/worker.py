import os, sys, traceback, time, zmq, importlib
from inv.backend import execute, ACCELERATED, used_model
from inv.runtime import check, spec, uid


def preload(name, settings):
    if name in ("consolidate", "motion", "spatial", "reconcile", "store"):
        importlib.import_module("inv.nodes." + name)
        return
    if name == "hands":
        from inv.nodes.hands import build

        build()
        return
    if settings.get("triton"):
        # Import the CPU runtime ahead of the first crop. Each OCR slot still
        # creates its own engine on its owning thread.
        if name == "ocr" and settings["ocr_backend"] == "cpu":
            import rapidocr
        return
    module = importlib.import_module("inv.nodes." + name)

    def load(c):
        if name == "detect":
            module.build(c["device"])
        elif name == "visual":
            module.build(c["precision"], c["device"])
        elif name == "ocr":
            module.reader(c.get("reader", "server"), c["device"])

    execute(name, settings, load)


k, endpoint = sys.argv[1:]
s = zmq.Context.instance().socket(zmq.REP)
s.bind(endpoint)
parent = os.getppid()
while os.getppid() == parent:
    if not s.poll(1000):
        continue
    m = s.recv_json()
    try:
        if m.get("op") == "describe":
            s.send_json(spec(k))
            if "prepare" in m:
                # No second REP reply. A real call can retry a failed warm-up.
                try:
                    preload(k, m["prepare"])
                except Exception:
                    traceback.print_exc()
            continue
        check(m, k, "input")
        module = "inv.nodes." + k
        if k == "detect" and m["config"].get("triton"):
            module = "inv.triton_detect"
        fn = getattr(importlib.import_module(module), "run")
        if k in ACCELERATED:
            r, backend, reason = execute(
                k, m["config"], lambda cfg: fn(m["payload"], cfg)
            )
            if not used_model(k, m["payload"], m["config"], r):
                backend = "skipped"
        else:
            r = fn(m["payload"], m["config"])
            backend, reason = r.get("decoder", "cpu") if k == "sample" else "cpu", None
        ans = dict(
            m,
            id=uid(),
            producer=k,
            parent=m["id"],
            schema=k + ".output",
            payload=r,
            backend=backend,
            fallback=reason,
            timestamp=time.time(),
        )
        check(ans, k, "output")
        s.send_json(ans)
    except Exception as e:
        traceback.print_exc()
        s.send_json({"error": str(e)})
