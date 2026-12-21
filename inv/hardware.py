import json, platform, psutil, subprocess, shutil
import torch
import onnxruntime as ort
from inv.backend import JETSON, execute
from pathlib import Path


def probe(c):
    x = torch.randn(256, 256, device=c["device"])
    y = x @ x
    if y.is_cuda:
        torch.cuda.synchronize()
    if not torch.isfinite(y).all():
        raise RuntimeError("nonfinite matrix result")
    return str(y.device)


def report(c):
    matmul, device, reason = execute("hardware", c, probe)
    gpu = device == "cuda"
    model = Path("/proc/device-tree/model")
    providers = ort.get_available_providers()
    plugins = [
        "nvarguscamerasrc",
        "nvvidconv",
        "nvv4l2h264enc",
        "x264enc",
        "matroskamux",
        "matroskamux",
        "h264parse",
    ]

    def available(plugin):
        return (
            bool(shutil.which("gst-inspect-1.0"))
            and subprocess.run(
                ["gst-inspect-1.0", plugin], capture_output=True
            ).returncode
            == 0
        )

    def output(*args):
        if shutil.which(args[0]):
            return subprocess.run(args, capture_output=True, text=True).stdout.strip()

    print(
        json.dumps(
            dict(
                kernel=platform.release(),
                architecture=platform.machine(),
                python=platform.python_version(),
                ram=psutil.virtual_memory().total,
                cpu_count=psutil.cpu_count(),
                model=model.read_text().strip("\0") if model.exists() else None,
                l4t=JETSON.read_text().splitlines()[0] if JETSON.exists() else None,
                jetpack=output("dpkg-query", "-W", "nvidia-jetpack") or None,
                torch=torch.__version__,
                cuda=torch.version.cuda,
                matmul=matmul,
                device=torch.cuda.get_device_name() if gpu else "cpu",
                fallback=reason,
                capability=torch.cuda.get_device_capability() if gpu else None,
                free_total=torch.cuda.mem_get_info() if gpu else None,
                precision="fp32"
                if not gpu
                else (
                    "fp16" if c.get("precision", "auto") == "auto" else c["precision"]
                ),
                ort=providers,
                ocr_preferred="CUDAExecutionProvider"
                if c.get("ocr_backend") != "cpu"
                and gpu
                and "CUDAExecutionProvider" in providers
                else "CPUExecutionProvider",
                smi=output("nvidia-smi") if gpu else None,
                gstreamer=[p for p in plugins if available(p)],
                encoders=[
                    line.split()[1]
                    for line in (output("ffmpeg", "-encoders") or "").splitlines()
                    if "264" in line and len(line.split()) > 1
                ],
            ),
            indent=2,
        )
    )
