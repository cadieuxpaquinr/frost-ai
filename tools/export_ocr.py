"""Stage compact PP-OCRv6 Triton models in a fresh repository directory."""

import argparse
import json
from pathlib import Path
import shutil

from inv.ocr_models import weights


def compact(src, dst):
    import onnx
    import numpy as np
    import onnxruntime as ort
    from onnx import helper, TensorProto

    m = onnx.load(src)
    if [(v.domain, v.version) for v in m.opset_import] != [("", 11)]:
        raise ValueError("Expected PP-OCRv6 ONNX opset 11")
    scores = m.graph.output.pop().name
    # Keep CTC greedy decoding identical to numpy.argmax/max on the client.
    # All vocabulary indices are exactly representable as float32 integers.
    m.graph.node.extend(
        [
            helper.make_node("ArgMax", [scores], ["token64"], axis=2, keepdims=1),
            helper.make_node("Cast", ["token64"], ["token"], to=TensorProto.FLOAT),
            helper.make_node(
                "ReduceMax", [scores], ["confidence"], axes=[2], keepdims=1
            ),
            helper.make_node("Concat", ["token", "confidence"], ["ctc"], axis=2),
        ]
    )
    m.graph.output.append(
        helper.make_tensor_value_info("ctc", TensorProto.FLOAT, ["batch", "steps", 2])
    )
    onnx.checker.check_model(m)
    onnx.save(m, dst)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2

    def load(path):
        return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])

    original, packed = load(src), load(dst)
    alphabet = original.get_modelmeta().custom_metadata_map["character"].splitlines()
    rng = np.random.default_rng(42)
    for n, w in [(1, 160), (3, 320)]:
        x = {"x": rng.uniform(-1, 1, (n, 3, 48, w)).astype(np.float32)}
        y = original.run(None, x)[0]
        if y.shape[-1] != len(alphabet) + 2:
            raise ValueError("Unexpected vocabulary")
        z = packed.run(None, x)[0]
        np.testing.assert_array_equal(z[..., 0], y.argmax(-1))
        np.testing.assert_allclose(z[..., 1], y.max(-1), rtol=1e-5, atol=1e-6)
    dst.with_name("characters.json").write_text(json.dumps(alphabet))


def stage(root, size):
    for part, _, _, _, src in weights("v6-" + size):
        rec = part == "Rec"
        name = f"frost_ocr_v6_{size}_{part.lower()}"
        directory = root / name
        version = directory / "1"
        version.mkdir(parents=True)
        dst = version / "model.onnx"
        if rec:
            compact(src, dst)
        else:
            shutil.copyfile(src, dst)
        config = f'''name: "{name}"
platform: "onnxruntime_onnx"
max_batch_size: 0
input [{{name: "x" data_type: TYPE_FP32 dims: [-1,3,{"48" if rec else "-1"},-1]}}]
output [{{name: "{"ctc" if rec else "fetch_name_0"}" data_type: TYPE_FP32 dims: [{"-1,-1,2" if rec else "-1,1,-1,-1"}]}}]
instance_group [{{kind: KIND_GPU count: 1 gpus: [0]}}]
parameters {{key: "cudnn_conv_algo_search" value: {{string_value: "2"}}}}
parameters {{key: "arena_extend_strategy" value: {{string_value: "1"}}}}
'''
        (directory / "config.pbtxt").write_text(config)
        print("verified", name, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    sizes = ["tiny", "small", "medium"]
    p.add_argument("--sizes", choices=sizes, nargs="+", default=sizes)
    args = p.parse_args()
    args.directory.mkdir(parents=True, exist_ok=False)
    for size in args.sizes:
        stage(args.directory, size)


if __name__ == "__main__":
    main()
