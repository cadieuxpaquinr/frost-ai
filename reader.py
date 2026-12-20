from pathlib import Path
import torch
from PIL import Image


def reader(name, use):
    import onnxruntime as ort

    ort.preload_dlls()
    from rapidocr import RapidOCR, ModelType, LangRec, OCRVersion

    original = name == "mobile736"
    if original:
        name = "mobile"
    params = {
        "Global.use_cls": False,
        "Det.limit_type": "max",
        "Det.limit_side_len": 640,
        "EngineConfig.onnxruntime.intra_op_num_threads": 2,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        "EngineConfig.onnxruntime.use_cuda": True,
        "EngineConfig.onnxruntime.cuda_ep_cfg.cudnn_conv_algo_search": "HEURISTIC"
        if original
        else "DEFAULT",
        "Rec.lang_type": LangRec.LATIN if name == "mobile" else LangRec.CH,
    }
    if original:
        for key in list(params):
            if key.startswith("Det.limit") or key.endswith("num_threads"):
                params.pop(key)
    for t in ["Rec", "Det"]:
        params[t + ".model_path"] = use(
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
                assert m.session.session.get_providers()[0] == "CUDAExecutionProvider"
        return " ".join(out.txts or [])

    return run
