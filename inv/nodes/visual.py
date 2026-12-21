import base64
from functools import lru_cache
import cv2 as cv, numpy as np, json
from pathlib import Path
from inv import telemetry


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


@lru_cache(maxsize=1)
def recent(pass_id, mode):
    return []


def stationary(track, candidates, threshold):
    from inv.nodes.track import iou

    if track["count"] < 2:
        return None
    hits = []
    for prior, vector in candidates:
        if prior["group"] + 1 != track["group"] or prior["label"] != track["label"]:
            continue
        if iou(prior["box"], track["box"]) < 0.95:
            continue
        if np.abs(np.asarray(prior["sig"]) - track["sig"]).mean() <= threshold:
            hits.append(vector)
    return hits[0] if len(hits) == 1 else None


def encode_crops(paths, c):
    def images():
        for path in paths:
            x = cv.imread(path)
            h, w = x.shape[:2]
            yield x
            yield x[h // 10 : h - h // 10, w // 10 : w - w // 10]

    if c.get("triton"):
        from inv.slots import stage

        cfg = c["triton"]
        encoded = stage(cfg, "visual").map(remote_encoder(cfg), images())
    else:
        enc = build(c.get("precision", "fp16"), c.get("device", "cuda"))
        encoded = (telemetry.serial("visual", x, enc, x) for x in images())
    for full in encoded:
        yield 0.75 * full + 0.25 * next(encoded)


def run(d, c):
    if "crops" in d:
        return dict(
            matches=[],
            vectors=[
                base64.b64encode(x.astype("<f4").tobytes()).decode("ascii")
                for x in encode_crops(d["crops"], c)
            ],
        )
    if not d["tracks"] and not d["codes"]:
        return {"matches": []}
    mode = c.get("precision", "fp16")
    pairs = list(zip(d["tracks"], d["codes"], strict=True))

    prior = c.get("sku_history", {}) if c.get("inventory_barcode_first", True) else {}
    bank = None
    matches = []
    todo = []
    for i, (track, hits) in enumerate(pairs):
        if len(hits) == 1:
            code = hits[0]
            info = prior.get(code)
            if not info:
                if bank is None:
                    bank = catalog(c)
                info = bank[2].get(code)
                telemetry.lookup("catalog", hits=int(bool(info)))
            if info:
                hit = dict(code=code, score=None, meta=info[:3])
                if telemetry.folder:
                    hit["source"] = "Inventory history" if prior.get(code) else "Catalog"
                matches.append([hit])
                continue
        matches.append(None)
        todo.append((i, track))
    if not todo:
        return dict(matches=matches)
    codes, ref, meta = bank or catalog(c)

    previous = []
    reuse = c.get("tracking_pass") and c.get("reuse_recognition", True)
    if reuse:
        previous = recent(c["tracking_pass"], mode)
    cached = {
        i: stationary(tr, previous, c.get("reuse_delta", 3.0))
        for i, tr in todo
        if previous and not pairs[i][1]
    }
    previous.clear()

    def missing():
        for i, tr in todo:
            if cached.get(i) is None:
                yield from (v["crop"] for v in tr["views"])

    supplied = d.get("vectors", {})
    vectors = encode_crops((p for p in missing() if p not in supplied), c)
    for i, tr in todo:
        vector = cached.get(i)
        if vector is None:
            vector = np.mean(
                [
                    np.frombuffer(
                        base64.b64decode(supplied[v["crop"]], validate=True),
                        dtype="<f4",
                    )
                    if v["crop"] in supplied
                    else next(vectors)
                    for v in tr["views"]
                ],
                axis=0,
            )
        scores = vector @ ref.T
        telemetry.lookup("vector")
        best = {}
        for j in np.argsort(-scores):
            code = codes[j]
            best.setdefault(
                code, dict(code=code, score=float(scores[j]), meta=meta[code][:3])
            )
            if len(best) == c.get("catalog_top_k", 5):
                break
        matches[i] = list(best.values())
        if cached.get(i) is not None:
            matches[i][0]["reused_embedding"] = True
        elif (
            reuse
            and not pairs[i][1]
            and tr["count"] >= 2
            and len(best) > 1
            and matches[i][0]["score"] >= 0.72
            and matches[i][0]["score"] - matches[i][1]["score"] >= 0.12
        ):
            previous.append((tr, vector))
        if c.get("spatial_tracking"):
            # Store one compact appearance descriptor per track, independent of SKU.
            scale = max(1e-8, float(np.max(np.abs(vector))))
            matches[i][0]["appearance"] = (
                np.rint(vector * (127 / scale)).astype(np.int8).tolist()
            )
    return dict(matches=matches)
