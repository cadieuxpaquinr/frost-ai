from functools import lru_cache
import cv2 as cv, numpy as np, json
from pathlib import Path


@lru_cache(maxsize=1)
def build(mode, device="cuda"):
    import open_clip
    import torch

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
    m = m.visual.eval().to(device, dtype)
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
                m(pre(Image.fromarray(x[:, :, ::-1]))[None].to(device, dtype)).float()
            )[0]
            .cpu()
            .numpy()
        )

    return encode


def remote_encoder(config):
    from inv.triton import infer
    from PIL import Image

    def encode(x):
        rgb = Image.fromarray(x[:, :, ::-1]).resize(
            (256, 256), Image.Resampling.BICUBIC
        )
        a = (np.asarray(rgb, dtype=np.float32) / 255 - 0.5) / 0.5
        batch = a.transpose(2, 0, 1)[None].astype(np.float16)
        result = infer(config, "visual", batch)
        if result.shape != (1, 1024):
            raise ValueError("Unexpected Marqo embedding shape")
        return result[0]

    return encode


def load_catalog(path):
    with np.load(path) as data:
        codes = data["codes"].tolist()
        meta = json.loads(str(data["metadata"]))
        return codes, data["gallery"], {code: meta[code] for code in codes}


@lru_cache(maxsize=1)
def cached_catalog(path, version):
    return load_catalog(path)


def catalog(c):
    mode = c.get("precision", "fp16")
    p = Path(c["gallery"]) / ("L-" + mode + ".npz")
    if not p.exists():
        raise FileNotFoundError(
            f"Missing {p}. Run catalog index with {mode} precision."
        )
    if not c.get("catalog_cache", True):
        return load_catalog(p)
    stat = p.stat()
    return cached_catalog(
        p.resolve(), (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size)
    )


def run(d, c):
    if not d["tracks"] and not d["codes"]:
        return {"matches": []}
    mode = c.get("precision", "fp16")
    codes, ref, meta = catalog(c)
    pairs = list(zip(d["tracks"], d["codes"], strict=True))

    def known(hits):
        return len(hits) == 1 and hits[0] in meta

    def images():
        for tr, hits in pairs:
            if not known(hits):
                for view in tr["views"]:
                    x = cv.imread(view["crop"])
                    h, w = x.shape[:2]
                    yield x
                    yield x[h // 10 : h - h // 10, w // 10 : w - w // 10]

    def encoded():
        if c.get("triton"):
            from inv.slots import stage

            cfg = c["triton"]
            yield from stage(cfg, "visual").map(remote_encoder(cfg), images())
        else:
            enc = build(mode, c.get("device", "cuda"))
            yield from map(enc, images())

    embeddings = encoded()
    matches = []
    for tr, hits in pairs:
        if known(hits):
            matches.append([dict(code=hits[0], score=None, meta=meta[hits[0]][:3])])
            continue
        vectors = [
            0.75 * next(embeddings) + 0.25 * next(embeddings) for _ in tr["views"]
        ]
        scores = np.mean(vectors, axis=0) @ ref.T
        best = {}
        for j in np.argsort(-scores):
            code = codes[j]
            best.setdefault(
                code, dict(code=code, score=float(scores[j]), meta=meta[code][:3])
            )
            if len(best) == c.get("catalog_top_k", 5):
                break
        matches.append(list(best.values()))
    return dict(matches=matches)
