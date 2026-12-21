from inv.telemetry import serial
from functools import lru_cache
import cv2 as cv, torch
from torchvision.ops import nms
from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor


@lru_cache(maxsize=1)
def build(device):
    torch.set_grad_enabled(False)
    p = AutoProcessor.from_pretrained("weights/ground")
    m = (
        AutoModelForZeroShotObjectDetection.from_pretrained("weights/ground")
        .eval()
        .to(device)
    )
    return p, m


def run(d, c):
    if not d["views"]:
        return {"objects": []}
    p, m = build(c["device"])
    prompt = c.get(
        "prompt",
        "bottle. jar. carton. plastic tub. food package. can. box. bag. egg carton. container. apple. orange. banana. lettuce. vegetable. fruit.",
    )
    objects = []
    for f in d["views"]:
        x = cv.imread(f["path"])
        h, w = x.shape[:2]
        found = []
        tiles = [
            (a, b, round(w * 0.63), round(h * 0.63))
            for a in (0, int(w * 0.37))
            for b in (0, int(h * 0.37))
        ]
        for a, b, u, v in [(0, 0, w, h)] + (tiles if c.get("tiles", True) else []):
            inp = p(
                images=x[b : b + v, a : a + u, ::-1].copy(),
                text=prompt,
                return_tensors="pt",
            ).to(c["device"])
            pred = p.post_process_grounded_object_detection(
                serial("detect", x, lambda: m(**inp)),
                inp.input_ids,
                threshold=c.get("threshold", 0.23),
                target_sizes=[(v, u)],
            )[0]
            for box, score, label in zip(
                pred["boxes"].tolist(), pred["scores"].tolist(), pred["text_labels"]
            ):
                l, t, r, z = box
                box = [
                    max(0, int(l + a)),
                    max(0, int(t + b)),
                    min(w, int(r + a)),
                    min(h, int(z + b)),
                ]
                if box[2] - box[0] >= 14 and box[3] - box[1] >= 14:
                    found.append(dict(f, box=box, score=score, label=label))
        if found:
            for i in nms(
                torch.tensor([j["box"] for j in found], dtype=torch.float),
                torch.tensor([j["score"] for j in found]),
                0.52,
            ):
                objects.append(found[int(i)])
    return dict(objects=objects)
