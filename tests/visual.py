import sys, zmq

sys.path.insert(0, ".")
from inv.runtime import uid, spec

s = zmq.Context().socket(zmq.REP)
s.bind(sys.argv[1])
while True:
    m = s.recv_json()
    if m.get("op"):
        s.send_json(spec("visual"))
        continue
    matches = [
        [dict(code="fixture", score=0.95, meta=["Example", "Box", ""])]
        for t in m["payload"]["tracks"]
    ]
    s.send_json(
        dict(
            m,
            parent=m["id"],
            id=uid(),
            producer="fixture",
            schema="visual.output",
            payload=dict(matches=matches),
        )
    )
