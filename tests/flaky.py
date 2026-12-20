"""Fail on the first processing request to exercise supervisor recovery."""

import sys, zmq
from pathlib import Path

sys.path.insert(0, ".")
from inv.runtime import uid, spec

s = zmq.Context().socket(zmq.REP)
s.bind(sys.argv[-1])
while True:
    m = s.recv_json()
    if m.get("op"):
        s.send_json(spec("arms"))
        continue
    if not Path(sys.argv[1]).exists():
        Path(sys.argv[1]).touch()
        sys.exit(1)
    s.send_json(
        dict(
            m, parent=m["id"], id=uid(), schema="arms.output", payload=dict(activity=[])
        )
    )
