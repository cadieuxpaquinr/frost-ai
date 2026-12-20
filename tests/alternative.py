import sys, zmq

sys.path.insert(0, ".")
from inv.runtime import spec, uid

s = zmq.Context().socket(zmq.REP)
s.bind(sys.argv[1])
while True:
    m = s.recv_json()
    if m.get("op"):
        s.send_json(spec("arms"))
    else:
        s.send_json(
            dict(
                m,
                parent=m["id"],
                id=uid(),
                schema="arms.output",
                payload={"activity": []},
            )
        )
