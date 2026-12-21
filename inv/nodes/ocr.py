from functools import lru_cache
import cv2
from pathlib import Path
import json


@lru_cache(maxsize=1)
def reader(name, device):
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
        "EngineConfig.onnxruntime.intra_op_num_threads": 2,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        "EngineConfig.onnxruntime.use_cuda": device == "cuda",
        "EngineConfig.onnxruntime.cuda_ep_cfg.cudnn_conv_algo_search": "DEFAULT",
        "Rec.lang_type": LangRec.LATIN if name == "mobile" else LangRec.CH,
    }
    for t in ["Rec", "Det"]:
        params[t + ".model_path"] = str(
            next(
                Path("weights/ocr").glob("*_" + t.lower() + "_" + name + ".onnx")
            ).resolve()
        )
        params[t + ".model_type"] = ModelType(name)
        params[t + ".ocr_version"] = OCRVersion.PPOCRV5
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


def run(d, c):

    out = [[] for _ in d["tracks"]]
    jobs = []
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
    if name not in ("server", "mobile"):
        raise ValueError("unsupported OCR")
    if c.get("triton"):
        from inv.triton_ocr import reader as remote_reader
        from inv.slots import stage

        model = remote_reader(json.dumps(c["triton"], sort_keys=True))
        dispatch = stage(c["triton"], "crop").map
    else:
        model = reader(name, c["device"])
        dispatch = map

    def read(job):
        return model(cv2.imread(job[1]))

    for (i, _), text in zip(jobs, dispatch(read, jobs), strict=True):
        out[i].append(text)
    return dict(texts=out)
