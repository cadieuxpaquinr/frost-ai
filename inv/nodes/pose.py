from inv.nodes.interaction import scan


def build(device):
    from ultralytics import YOLO

    m = YOLO("weights/interaction/yolo11s-pose.pt")

    def run(x):
        r = m.predict(x, device=0 if device == "cuda" else "cpu", verbose=False)[0]
        return r.keypoints.data[:, 5:11].cpu().tolist()

    return run


def run(d, c):
    return scan(d, c, "pose", build(c["device"]))
