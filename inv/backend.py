"""Resolve model backends inside the worker that owns the device."""

import platform
import sys
from pathlib import Path

JETSON = Path("/etc/nv_tegra_release")
ARM = platform.machine() == "aarch64"
ACCELERATED = {"quality", "arms", "pose", "detect", "segment", "visual", "ocr"}


def validate(c):
    if c.get("device", "auto") not in ("auto", "cpu", "cuda"):
        raise ValueError("device must be auto, cpu or cuda")
    if c.get("precision", "auto") not in ("auto", "fp16", "fp32", "int8"):
        raise ValueError("invalid precision")
    if ARM and c.get("precision") == "int8":
        raise ValueError("INT8 requires x86-64 CUDA")
    if c.get("device") == "cpu" and c.get("precision", "auto") not in ("auto", "fp32"):
        raise ValueError("CPU requires auto or fp32 precision")


def preferred(c):
    validate(c)
    requested = c.get("device", "auto")
    if requested != "auto":
        return requested
    profile = Path(".venv/.profile-frost")
    if ARM:
        if profile.exists():
            return "cuda" if profile.read_text().strip() == "jetson" else "cpu"
        return "cuda" if JETSON.exists() else "cpu"
    return "cuda"


def execute(name, c, fn):
    device = preferred(c)

    def attempt(device):
        precision = c.get("precision", "auto")
        if device == "cpu":
            precision = "fp32"
        elif precision == "auto":
            precision = "fp16"
        return fn(dict(c, device=device, precision=precision))

    try:
        return attempt(device), device, None
    except Exception as exc:
        reason = str(exc)
        if (
            device != "cuda"
            or not c.get("allow_cpu_fallback", True)
            or not any(
                word in reason.lower()
                for word in (
                    "cuda",
                    "cudnn",
                    "cublas",
                    "nvidia driver",
                    "gpu unavailable",
                    "no kernel image",
                    "cufft",
                    "device=0",
                )
            )
        ):
            raise
    print(
        f"WARNING: {name} CUDA failed. Falling back to CPU FP32. {reason}",
        file=sys.stderr,
        flush=True,
    )
    import gc

    gc.collect()
    return attempt("cpu"), "cpu", reason
