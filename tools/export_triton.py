"""Stage FROST models in a new directory. Never stop or change a running server."""

import argparse
from pathlib import Path
import shutil

PROMPT = "bottle. jar. can. carton. packaged food."


def configure(root, name, src):
    folder = root / name
    (folder / "1").mkdir(parents=True)
    onnx = name.startswith("frost_ocr")
    visual = name == "frost_marqo"
    if onnx:
        input_name, output_name = "x", "fetch_name_0"
        inputs = "-1,3,-1,-1"
        outputs = "-1,1,-1,-1" if name.endswith("det") else "-1,-1,504"
    else:
        input_name, output_name = "INPUT__0", "OUTPUT__0"
        inputs = "3,256,256" if visual else "1,3,1333,750"
        outputs = "1024" if visual else "1,900,18"
    config = f'''name: "{name}"
platform: "{"onnxruntime_onnx" if onnx else "pytorch_libtorch"}"
max_batch_size: {4 if visual else 0}
input [{{name: "{input_name}" data_type: TYPE_{"FP16" if visual else "FP32"} dims: [{inputs}]}}]
output [{{name: "{output_name}" data_type: TYPE_FP32 dims: [{outputs}]}}]
instance_group [{{kind: KIND_GPU count: 1 gpus: [0]}}]
'''
    if name == "frost_ground_fp16":
        # Let LibTorch optimize the fixed shape before the first real frame.
        config += """model_warmup [{
  name: "detector" batch_size: 1 count: 3
  inputs [{key: "INPUT__0" value: {
    data_type: TYPE_FP32 dims: [1,3,1333,750] zero_data: true
  }}]
}]
"""
    if visual:
        config += "dynamic_batching { max_queue_delay_microseconds: 1000 }\n"
    if onnx:
        config += (
            'parameters {key: "cudnn_conv_algo_search" value: {string_value: "2"}}\n'
        )
    (folder / "config.pbtxt").write_text(config)
    dest = folder / "1" / ("model.onnx" if onnx else "model.pt")
    if isinstance(src, Path):
        shutil.copyfile(src, dest)
    else:
        src.save(str(dest))


def ocr(root):
    import json
    import onnxruntime as ort

    for part in ("det", "rec"):
        configure(
            root,
            "frost_ocr_" + part,
            next(Path("weights/ocr").glob(f"*_{part}_mobile.onnx")),
        )

    version = root / "frost_ocr_rec" / "1"
    session = ort.InferenceSession(
        str(version / "model.onnx"), providers=["CPUExecutionProvider"]
    )
    alphabet = session.get_modelmeta().custom_metadata_map["character"].splitlines()
    (version / "characters.json").write_text(json.dumps(alphabet))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--include-ocr", action="store_true", help="Also stage PP-OCRv5 Mobile")
    p.add_argument("--ground-only", action="store_true", help="Skip Marqo export")
    p.add_argument("--ground-precision", choices=("fp16", "fp32"), default="fp16")
    args = p.parse_args()
    root = args.directory
    root.mkdir(parents=True, exist_ok=False)
    if args.include_ocr:
        ocr(root)
    import torch

    torch.set_num_threads(4)
    torch.manual_seed(42)
    with torch.no_grad():
        if not args.ground_only:
            export_visual(root)
        export_ground(root, args.ground_precision)


def export_visual(root):
    import torch
    import open_clip
    import json

    cfg = json.loads(Path("weights/L/open_clip_config.json").read_text())
    model_cfg = cfg["model_cfg"]
    model_cfg.pop("custom_text", None)
    clip = open_clip.CustomTextCLIP(**model_cfg)
    open_clip.load_checkpoint(clip, "weights/L/open_clip_model.safetensors")

    class Vision(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.model = clip.visual.eval().half()

        def forward(self, x):
            return torch.nn.functional.normalize(self.model(x).float(), dim=-1)

    model = Vision().eval()
    sample = torch.randn(1, 3, 256, 256, dtype=torch.float16)
    traced = torch.jit.trace(model, sample, check_trace=False)
    for n in (1, 2, 4):
        x = torch.randn(n, 3, 256, 256, dtype=torch.float16)
        torch.testing.assert_close(traced(x), model(x))
    configure(root, "frost_marqo", traced)


def export_ground(root, precision="fp16"):
    import torch
    from inv.nodes.detect import build

    # Transformers traces literal device arguments in this graph. CPU traces
    # cannot be remapped safely by LibTorch. Export for logical CUDA device 0.
    processor, detector = build("cuda:0")
    ids = processor.tokenizer(PROMPT, return_tensors="pt").input_ids
    if ids.shape != (1, 14):
        raise ValueError("Grounding DINO prompt token layout changed")

    class Ground(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.model = detector
            self.register_buffer("ids", ids)

        def forward(self, x):
            o = self.model(
                pixel_values=x,
                input_ids=self.ids,
                attention_mask=torch.ones_like(self.ids),
                token_type_ids=torch.zeros_like(self.ids),
            )
            return torch.cat(
                [o.pred_boxes, o.logits[:, :, : self.ids.size(1)].sigmoid()], dim=2
            ).float()

    model = Ground().eval().cuda()
    torch.manual_seed(42)
    x = torch.randn(1, 3, 1333, 750, device="cuda")
    if precision == "fp16":
        # Bake autocast decisions into the graph while retaining FP32 HTTP tensors.
        previous = torch._C._jit_set_autocast_mode(False)
        try:
            with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16, cache_enabled=False):
                reference = model(x)
                traced = torch.jit.trace(model, x, check_trace=False)
        finally:
            torch._C._jit_set_autocast_mode(previous)
        frozen = torch.jit.freeze(traced.eval())
        actual = frozen(x)
        # Low-confidence query order can change after freezing. Check active boxes.
        for prediction in (reference, actual):
            if not torch.isfinite(prediction).all():
                raise RuntimeError("Non-finite Grounding DINO prediction")
        active = reference[..., 4:].amax(-1) > 0.3
        torch.testing.assert_close(actual[active], reference[active], atol=0.01, rtol=0.01)
        configure(root, "frost_ground_fp16", frozen)
        return
    traced = torch.jit.trace(model, x, check_trace=False)
    y = torch.rand_like(x)
    torch.testing.assert_close(traced(y), model(y))
    configure(root, "frost_ground", traced)


if __name__ == "__main__":
    main()
