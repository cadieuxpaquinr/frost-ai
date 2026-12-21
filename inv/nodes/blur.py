import torch, cv2 as cv, numpy as np, torchvision as tv

from PIL import Image


def build(device):
    torch.set_grad_enabled(False)
    torch.set_num_threads(4)
    d = torch.load("weights/blur/best.pt", weights_only=True, map_location=device)
    m = tv.models.mobilenet_v3_large(num_classes=2)
    m.features[0][0] = torch.nn.Conv2d(4, 16, 3, 2, 1, bias=False)
    m.load_state_dict({k[9:]: v for k, v in d.items() if k.startswith("backbone.")})
    m.to(device).eval()

    def prob(x):
        im = Image.fromarray(cv.cvtColor(x, cv.COLOR_BGR2RGB))
        scores = []
        for size in (256, 320, 384, 448, 512):
            rgb = tv.transforms.functional.to_tensor(
                im.resize((size, size), Image.Resampling.BILINEAR)
            )[None].to(device)
            norm = (rgb - d["freq_aux.mean"]) / d["freq_aux.std"]
            gray = (rgb * d["freq_aux.rgb2gray"]).sum(1, keepdim=True)
            edge = torch.nn.functional.conv2d(
                gray, d["freq_aux.kernel"], padding=1
            ).abs()
            extra = (edge - edge.mean()) / edge.std().clamp(min=1e-6)
            scores.append(m(torch.cat((norm, extra), 1)).softmax(1)[0, 1])
        return float(torch.stack(scores).mean())

    return prob
