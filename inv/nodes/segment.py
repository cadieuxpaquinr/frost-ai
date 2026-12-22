import cv2 as cv, numpy as np, itertools
from pathlib import Path
from inv import frame_cache


def run(d, c):
    out = []
    use = c.get("segmentation", True)
    if use and d["objects"]:
        import torch
        from transformers import Sam2Processor, Sam2Model

        torch.set_grad_enabled(False)
        proc = Sam2Processor.from_pretrained("weights/sam")
        model = Sam2Model.from_pretrained("weights/sam").to(c["device"]).eval()
    for path, group in itertools.groupby(d["objects"], lambda x: x["path"]):
        group = list(group)
        x = frame_cache.read(group[0]["path"], group[0]["width"], group[0]["height"])
        h, w = x.shape[:2]
        if use:
            inputs = proc(
                images=x[:, :, ::-1].copy(),
                input_boxes=[[o["box"] for o in group]],
                return_tensors="pt",
            ).to(c["device"])
            masks = model(**inputs, multimask_output=False).pred_masks.cpu()
        for i, o in enumerate(group):
            a, b, u, v = o["box"]
            crop = x[b:v, a:u]
            area = 1.0
            if use:
                mask = (
                    proc.post_process_masks(masks[:, i : i + 1], [[h, w]])[0]
                    .reshape(h, w)
                    .numpy()
                )
                roi = mask[b:v, a:u]
                area = float(roi.mean())
                if area < 0.08:
                    continue
                if area > 0.3:
                    l, t, r, z = cv.boundingRect(roi.astype("uint8"))
                    a, b, u, v = a + l, b + t, a + l + r, b + t + z
                    crop = x[b:v, a:u]
            dest = str(Path(path).with_suffix("")) + f"-{i}.jpg"
            if not cv.imwrite(dest, crop):
                raise IOError(dest)
            out.append(
                dict(
                    o,
                    crop=dest,
                    box=[a, b, u, v],
                    fill=area,
                    detail=float(
                        cv.Laplacian(
                            cv.cvtColor(crop, cv.COLOR_BGR2GRAY), cv.CV_64F
                        ).var()
                    ),
                )
            )
    return dict(segments=out)
