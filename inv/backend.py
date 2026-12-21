"""Resolve model backends inside the worker that owns the device."""

import platform
from inv.log import RELEASE, log
from pathlib import Path

JETSON = Path("/etc/nv_tegra_release")
ARM = platform.machine() == "aarch64"
ACCELERATED = {"quality", "arms", "pose", "detect", "segment", "visual", "ocr"}


def validate(c):
    if c.get("device", "auto") not in ("auto", "cpu", "cuda"):
        raise ValueError("device must be auto, cpu or cuda")
    if c.get("precision", "auto") not in ("auto", "fp16", "fp32", "int8"):
        raise ValueError("invalid precision")
    if not isinstance(c.get("allow_cpu_fallback", True), bool):
        raise ValueError("allow_cpu_fallback must be boolean")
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
    if name == "ocr" and c.get("ocr_backend") == "cpu":
        return fn(dict(c, device="cpu", precision="fp32")), "cpu", None
    if c.get("triton"):
        # Client processes never attempt local CUDA, even after a server failure.
        remote = name in ("detect", "visual", "ocr", "catalog")
        if not remote and name not in ("quality", "segment"):
            raise ValueError(f"Unsupported Triton node {name}")
        return (
            fn(dict(c, device="cpu", precision="fp16")),
            ("triton" if remote else "cpu"),
            None,
        )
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
    log(
        RELEASE,
        f"WARNING: {name} CUDA failed. Falling back to CPU FP32. {reason}",
    )
    import gc

    gc.collect()
    return attempt("cpu"), "cpu", reason


def used_model(name, payload, cfg, result):
    """Avoid attributing skipped or barcode-only stages to the GPU."""
    if name == "ocr":
        return any(result["texts"])
    if name == "visual":
        if "vectors" in result:
            return bool(result["vectors"])
        if "vectors" in payload:
            return False
        return any(
            m and m[0]["score"] is not None and not m[0].get("reused_embedding")
            for m in result["matches"]
        )
    if name == "segment":
        return cfg.get("segmentation", True) and bool(payload["objects"])
    if name == "quality":
        return cfg.get("magika", True) and bool(payload["frames"])
    if name == "detect":
        return bool(payload["views"])
    return True
