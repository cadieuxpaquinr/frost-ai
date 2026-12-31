from inv.telemetry import serial
from functools import lru_cache
import cv2
from inv.ocr_models import READERS, weights
import json


@lru_cache(maxsize=1)
def reader(name, device):
    return build(name, device)


def build(name, device, threads=2):
    if device == "cuda":
        import torch  # noqa: F401 - preload CUDA libraries before ONNX Runtime.
    import onnxruntime as ort

    if device == "cuda":
        if "CUDAExecutionProvider" not in ort.get_available_providers():
            raise RuntimeError("CUDAExecutionProvider unavailable")
        ort.preload_dlls()
    from rapidocr import RapidOCR, ModelType, LangRec, OCRVersion

    params = {
        "Global.use_cls": False,
        "Det.limit_type": "max",
        "Det.limit_side_len": 640,
        "EngineConfig.onnxruntime.intra_op_num_threads": threads,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        "EngineConfig.onnxruntime.use_cuda": device == "cuda",
        "EngineConfig.onnxruntime.cuda_ep_cfg.cudnn_conv_algo_search": "DEFAULT",
    }
    for stage, size, lang, v6, path in weights(name):
        if not path.is_file():
            raise FileNotFoundError(
                f"Missing {path}. Run python -m tools.assets --only ocr"
            )
        params[stage + ".model_path"] = str(path.resolve())
        params[stage + ".model_type"] = ModelType(size)
        params[stage + ".ocr_version"] = (
            OCRVersion.PPOCRV6 if v6 else OCRVersion.PPOCRV5
        )
        if stage == "Rec":
            params["Rec.lang_type"] = LangRec(lang)
    o = RapidOCR(params=params)
    o._load_det_model()
    o._load_rec_model()

    def run(x):
        out = o(x)
        for m in [o.text_det, o.text_rec]:
            if m:
                provider = m.session.session.get_providers()[0]
                expected = (
                    "CUDAExecutionProvider"
                    if device == "cuda"
                    else "CPUExecutionProvider"
                )
                if provider != expected:
                    raise RuntimeError(f"Expected {expected}, got {provider}")
        return " ".join(out.txts or [])

    return run


@lru_cache(maxsize=1)
def cpu_pool(name, workers, depth, threads=2):
    from threading import local
    from inv.slots import Slots

    state = local()
    pool = Slots("ocr_cpu", workers, depth)

    def read(image):
        if not hasattr(state, "engine"):
            state.engine = build(name, "cpu", threads)
        return state.engine(image)

    return read, pool.map


def run(d, c):

    out = [[] for _ in d["tracks"]]
    jobs = list(enumerate(d.get("crops", [])))
    if jobs:
        out = [[] for _ in jobs]
    for i, (tr, m) in enumerate(zip(d["tracks"], d["matches"], strict=True)):
        if len(m) > 1 and (
            m[0]["score"] - m[1]["score"] < c.get("ocr_gap", 0.08)
            or m[0]["score"] < 0.72
            or c.get("always_ocr")
        ):
            jobs.extend((i, v["crop"]) for v in tr["views"])
    if not jobs:
        return dict(texts=out)

    name = c.get("reader", "server")
    if name not in READERS:
        raise ValueError("unsupported OCR")
    if c.get("triton", {}).get("azure"):
        from inv.aks import read as remote
        from inv.slots import stage

        cfg = c["triton"]
        pool = stage(dict(cfg, slots={"ocr_cpu": c["ocr_workers"]}), "ocr_cpu")
        for (i, _), text in zip(
            jobs, pool.map(lambda j: remote(cfg, j[1]), jobs), strict=True
        ):
            out[i].append(text)
        return dict(texts=out)
    if c.get("triton") and c.get("ocr_backend") == "cpu":
        model, dispatch = cpu_pool(
            name, c["ocr_workers"], c["triton"]["queue_depth"], c.get("ocr_threads", 2)
        )
    elif c.get("triton"):
        from inv.triton_ocr import reader as remote_reader
        from inv.slots import stage

        model = remote_reader(json.dumps(c["triton"], sort_keys=True))
        dispatch = stage(c["triton"], "crop").map
    else:
        model = reader(name, c["device"])
        dispatch = map

    def read(job):
        image = cv2.imread(job[1])
        return model(image) if c.get("triton") else serial("ocr", image, model, image)

    for (i, _), text in zip(jobs, dispatch(read, jobs), strict=True):
        out[i].append(text)
    return dict(texts=out)
