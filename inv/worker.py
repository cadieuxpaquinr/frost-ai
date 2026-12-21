import sys, traceback, time, zmq, importlib
from inv.backend import execute, ACCELERATED, used_model
from inv.runtime import check, spec, uid

k, endpoint = sys.argv[1:]
s = zmq.Context.instance().socket(zmq.REP)
s.bind(endpoint)
while True:
    m = s.recv_json()
    try:
        if m.get("op") == "describe":
            s.send_json(spec(k))
            continue
        check(m, k, "input")
        fn = getattr(importlib.import_module("inv.nodes." + k), "run")
        if k in ACCELERATED:
            r, backend, reason = execute(
                k, m["config"], lambda cfg: fn(m["payload"], cfg)
            )
            if not used_model(k, m["payload"], m["config"], r):
                backend = "skipped"
        else:
            r = fn(m["payload"], m["config"])
            backend, reason = "cpu", None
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
