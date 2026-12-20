import torch, json, platform, psutil, subprocess, onnxruntime as ort
from pathlib import Path

torch.manual_seed(42)
x = torch.randn(1024, 1024, device="cuda")
y = x @ x
torch.cuda.synchronize()
assert y.is_cuda and torch.isfinite(y).all()
info = dict(
    kernel=platform.release(),
    python=platform.python_version(),
    cpu_count=psutil.cpu_count(),
    ram=psutil.virtual_memory().total,
    torch=torch.__version__,
    cuda=torch.version.cuda,
    device=torch.cuda.get_device_name(),
    capability=torch.cuda.get_device_capability(),
    free_total=torch.cuda.mem_get_info(),
    matmul=str(y.device),
    ort=ort.get_available_providers(),
    smi=subprocess.check_output(["nvidia-smi"], text=True),
)
Path("hardware.json").write_text(json.dumps(info, indent=2))
print(info["device"], info["cuda"], info["matmul"])
