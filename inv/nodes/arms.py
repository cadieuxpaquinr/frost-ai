from inv.nodes.interaction import scan


def build(device):
    from transformers import AutoProcessor, AutoModelForZeroShotObjectDetection
    import torch
    from PIL import Image

    torch.set_grad_enabled(False)
    proc = AutoProcessor.from_pretrained("weights/ground")
    m = (
        AutoModelForZeroShotObjectDetection.from_pretrained("weights/ground")
        .eval()
        .to(device)
    )

    def run(x):
        inp = proc(
            images=Image.fromarray(x[:, :, ::-1]),
            text="human hand. forearm. human arm.",
            return_tensors="pt",
        ).to(device)
        r = proc.post_process_grounded_object_detection(
            m(**inp), inp.input_ids, threshold=0.3, target_sizes=[x.shape[:2]]
        )[0]
        return list(zip(r["text_labels"], r["scores"].tolist(), r["boxes"].tolist()))

    return run


def run(d, c):
    return scan(d, c, "partial", build(c["device"]))
