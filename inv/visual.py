import cv2 as cv, numpy as np, json, torch
from pathlib import Path


def build(mode):
    import open_clip

    torch.set_grad_enabled(False)
    p = Path("weights/L")
    cfg = json.loads((p / "open_clip_config.json").read_text())
    cfg["model_cfg"].pop("custom_text", None)
    m = open_clip.CustomTextCLIP(**cfg["model_cfg"])
    open_clip.load_checkpoint(m, str(p / "open_clip_model.safetensors"))
    pre = open_clip.image_transform(
        cfg["model_cfg"]["vision_cfg"]["image_size"], False, **cfg["preprocess_cfg"]
    )
    dtype = torch.float16 if mode == "fp16" else torch.float32
    m = m.visual.eval().to("cuda", dtype)
    if mode == "int8":
        import bitsandbytes as bnb

        def convert(module):
            for n, l in module.named_children():
                if isinstance(l, torch.nn.Linear):
                    q = bnb.nn.Linear8bitLt(
                        l.in_features,
                        l.out_features,
                        bias=l.bias is not None,
                        has_fp16_weights=False,
                        threshold=6.0,
                    )
                    q.load_state_dict(l.state_dict())
                    setattr(module, n, q.cuda().eval())
                else:
                    convert(l)

        convert(m)
    from PIL import Image

    def encode(x):
        return (
            torch.nn.functional.normalize(
                m(pre(Image.fromarray(x[:, :, ::-1]))[None].to("cuda", dtype)).float()
            )[0]
            .cpu()
            .numpy()
        )

    return encode


def run(d, c):
    mode = c.get("precision", "fp16")
    p = Path(c.get("gallery", "fridge")) / ("L-" + mode + ".npz")
    data = np.load(p)
    codes = data["codes"].tolist()
    ref = data["gallery"]
    meta = (
        json.loads(str(data["metadata"]))
        if "metadata" in data
        else json.load(open("catalog.json"))
    )
    enc = None
    matches = []
    for tr, hits in zip(d["tracks"], d["codes"], strict=True):
        if len(hits) == 1 and hits[0] in codes:
            matches.append([dict(code=hits[0], score=None, meta=meta[hits[0]][:3])])
            continue
        if enc is None:
            enc = build(mode)
        vectors = []
        for v in tr["views"]:
            x = cv.imread(v["crop"])
            h, w = x.shape[:2]
            vectors.append(
                0.75 * enc(x)
                + 0.25 * enc(x[h // 10 : h - h // 10, w // 10 : w - w // 10])
            )
        scores = np.mean(vectors, axis=0) @ ref.T
        best = {}
        for j in np.argsort(-scores):
            code = codes[j]
            best.setdefault(
                code, dict(code=code, score=float(scores[j]), meta=meta[code][:3])
            )
            if len(best) == 5:
                break
        matches.append(list(best.values()))
    return dict(matches=matches)
