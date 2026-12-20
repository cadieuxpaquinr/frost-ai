"""Test-only contrast detector in an isolated process with no model weights."""

import sys, cv2, zmq

sys.path.insert(0, ".")
from inv.runtime import uid, spec

s = zmq.Context().socket(zmq.REP)
s.bind(sys.argv[1])
while True:
    m = s.recv_json()
    if m.get("op"):
        s.send_json(spec("detect"))
        continue
    objects = []
    for v in m["payload"]["views"]:
        x = cv2.imread(v["path"], 0)
        if x.max() > 220:
            objects.append(
                dict(v, label="container", score=0.95, box=[20, 20, 100, 100])
            )
    s.send_json(
        dict(
            m,
            parent=m["id"],
            id=uid(),
            producer="contrast",
            schema="detect.output",
            payload=dict(objects=objects),
        )
    )
