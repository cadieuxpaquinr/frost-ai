"""Named presets and standalone local YAML files use the same configuration."""

import math
import os
import platform
from inv import master
from inv.recorders import segment_seconds

PROFILES = {
    "cheap": "profiles/cheap.yaml",
    "optimal": "profiles/optimal.yaml",
    "general": "inventory.yaml",
    "Legacy_00": "profiles/packaged.yaml",
    "fast": "profiles/fast.yaml",
    "triton": "profiles/triton.yaml",
}


def merge(base, overrides):
    result = dict(base)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            value = merge(result[key], value)
        result[key] = value
    return result


def read(path):
    data = master.document(path)
    if "azure" in data and data.get("profile") == "triton":
        data.pop("profile")
        data = merge(read(PROFILES["triton"]), data)
    user = data.pop("user", {})
    user.pop("web", None)
    if "gallery" in user:
        data.setdefault("settings", {})["gallery"] = user.pop("gallery")
    data.update(user)
    development = data.pop("development", {})
    if "log_level" in development:
        data["log_level"] = development["log_level"]
    if "trace_dir" in development:
        data["trace_dir"] = development["trace_dir"]
    if "triton" in development:
        data["service"] = development["triton"]
    # Resolve platform defaults before merging any user overrides.
    x64 = data.pop("x64_settings", None)
    if x64 is not None and platform.machine().lower() in ("x86_64", "amd64"):
        if not isinstance(x64, dict) or not isinstance(data.get("settings", {}), dict):
            raise ValueError("settings and x64_settings must be mappings")
        data["settings"] = merge(data.get("settings", {}), x64)
    return data


def recognition(c):
    for key, default in (
        ("incremental", True),
        ("low_memory", False),
        ("gpu_probes", False),
        ("follow_segments", False),
        ("parallel_crops", False),
        ("eager_crops", True),
        ("retain_photos", True),
        ("spatial_tracking", True),
        ("optical_flow", True),
        ("occlusion_tracking", True),
        ("reuse_recognition", True),
        ("inventory_barcode_first", True),
        ("catalog_cache", True),
        ("always_ocr", False),
    ):
        env = "FROST_" + key.upper()
        if env in os.environ:
            value = os.environ[env].strip().lower()
            if value not in ("true", "false", "1", "0"):
                raise ValueError(f"{env} must be true, false, 1 or 0")
            c[key] = value in ("true", "1")
        if type(c.setdefault(key, default)) is not bool:
            raise ValueError(f"{key} must be boolean")
    for key, default, low, high in (
        ("photo_overlap", 0.35, 0, 1),
        ("probe_hz", 12, 0.01, 240),
        ("motion_window", 0.2 if c.get("hands", True) else 0.45, 0.01, 2),
        ("occlusion_min", 0.8, 0.5, 1),
        ("occlusion_entry", 0.3, 0.1, 1),
        ("reid_similarity", 0.94, 0.5, 1),
        ("reuse_delta", 3.0, 0, 30),
        ("flow_min_motion", 0.08, 0.001, 1),
        ("confirmation_sessions", 2, 1, 100),
    ):
        env = "FROST_" + key.upper()
        if env in os.environ:
            c[key] = (int if key == "confirmation_sessions" else float)(os.environ[env])
        value = c.get(key, default)
        if type(value) not in (int, float) or not low <= value <= high:
            raise ValueError(f"{key} must be between {low} and {high}")
        if key == "confirmation_sessions" and type(value) is not int:
            raise ValueError("confirmation_sessions must be an integer")
    if "FROST_SAMPLE_SLOTS" in os.environ:
        c["sample_slots"] = int(os.environ["FROST_SAMPLE_SLOTS"])
    if (
        type(c.setdefault("sample_slots", 0)) is not int
        or not 0 <= c["sample_slots"] <= 4
    ):
        raise ValueError("sample_slots must be an integer from 0 to 4")
    if "FROST_OCR_GAP" in os.environ:
        c["ocr_gap"] = float(os.environ["FROST_OCR_GAP"])
    gap = c.get("ocr_gap", 0.08)
    if type(gap) not in (int, float) or not math.isfinite(gap) or gap < 0:
        raise ValueError("ocr_gap must be a finite nonnegative number")
    if "FROST_HISTORY_BONUS" in os.environ:
        c["history_bonus"] = float(os.environ["FROST_HISTORY_BONUS"])
    bonus = c.setdefault("history_bonus", 0.01)
    if type(bonus) not in (int, float) or not 0 <= bonus <= 0.03:
        raise ValueError("history_bonus must be between 0 and 0.03")
    if "FROST_CATALOG_TOP_K" in os.environ:
        c["catalog_top_k"] = int(os.environ["FROST_CATALOG_TOP_K"])
    k = c.setdefault("catalog_top_k", 5)
    if type(k) is not int or k < 2:
        raise ValueError("catalog_top_k must be an integer >= 2")


def load(profile=None, config=None, *, release=False):
    if config is not None:
        custom = read(config)
        declared = custom.pop("profile", None)
        if declared is not None and profile is not None:
            raise ValueError("Choose a profile in YAML or with --profile, not both")
        name = profile if profile is not None else declared
    else:
        name = profile if profile is not None else os.getenv("FROST_PROFILE")
        if name is not None and name not in PROFILES:
            # A temporary standalone profile owns its paths and settings.
            return load(config=name, release=release)
        custom = read(None)
        declared = custom.pop("profile", None)
        name = name if name is not None else declared
    if name is None:
        cfg = custom
    else:
        if not isinstance(name, str) or not name:
            raise ValueError("Expected a profile name or YAML path")
        cfg = merge(read(PROFILES.get(name, name)), custom)
    cfg.setdefault("log_level", "release" if release else "dev")
    for field in ("storage", "state", "source", "camera"):
        cfg[field] = os.getenv("FROST_" + field.upper(), cfg.get(field))
        if not isinstance(cfg[field], str) or not cfg[field]:
            raise ValueError(f"Expected a nonempty {field} string")
    if "FROST_SEGMENT_SECONDS" in os.environ:
        cfg.setdefault("capture", {})["segment_seconds"] = int(
            os.environ["FROST_SEGMENT_SECONDS"]
        )
    segment_seconds(cfg.get("capture", {}))
    service = cfg.pop("service", {})
    c = cfg.get("settings")
    if not isinstance(c, dict) or not isinstance(cfg.get("nodes", {}), dict):
        raise ValueError("settings and nodes must be mappings")
    if c.get("sampling", "fixed") not in ("adaptive", "fixed"):
        raise ValueError("sampling must be adaptive or fixed")
    c["decoder"] = os.getenv("FROST_DECODER", c.get("decoder", "cpu"))
    if c["decoder"] not in ("auto", "cpu", "nvdec"):
        raise ValueError("decoder must be auto, cpu or nvdec")
    if c["decoder"] == "nvdec" and c.get("sampling") != "adaptive":
        raise ValueError("NVDEC requires adaptive sampling")
    for key in ("probe_hz", "sample_hz"):
        value = c.get(key, 4)
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{key} must be a positive finite number")
    for key in ("min_detail", "min_edge", "stable_delta"):
        value = c.get(key, 0)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{key} must be a nonnegative finite number")
    if not isinstance(c.get("preload", False), bool):
        raise ValueError("preload must be boolean")
    warm = c.get("keep_warm", [])
    if not isinstance(warm, list) or any(
        k not in ("detect", "ocr", "visual") for k in warm
    ):
        raise ValueError("keep_warm must be a list of detect, visual or ocr")
    if c.get("inference", "local") not in ("local", "triton"):
        raise ValueError("inference must be local or triton")
    from inv.ocr_models import configure

    configure(c)
    recognition(c)
    if c["follow_segments"]:
        cfg.setdefault("capture", {})["follow_segments"] = True
    if c["low_memory"]:
        cfg.setdefault("capture", {})["low_memory"] = True
    if "FROST_BACKGROUND_MIN_TEXT" in os.environ:
        c["background_min_text"] = int(os.environ["FROST_BACKGROUND_MIN_TEXT"])
    minimum = c.get("background_min_text", 1)
    if type(minimum) is not int or minimum < 0:
        raise ValueError("background_min_text must be a nonnegative integer")
    if c.get("inference") == "triton":
        from inv.triton import settings, concurrency

        if type(c.get("streaming", True)) is not bool:
            raise ValueError("streaming must be boolean")

        if c.get("preload") or any(
            c.get(k, True) for k in ("arms", "pose", "segmentation", "magika")
        ):
            raise ValueError(
                "Triton profile requires local GPU stages and preloading disabled"
            )
        if c.get("precision", "auto") != "auto":
            raise ValueError("Triton uses automatic precision")
        c["triton"] = dict(
            settings(
                c["reader"] if c["ocr_backend"] == "triton" else "mobile", service
            ),
            **concurrency(c),
        )
        if c["ocr_backend"] == "cpu":
            c["triton"]["cpu_reader"] = c["reader"]
    if "azure" in cfg:
        a = cfg["azure"]
        if (
            not isinstance(a, dict)
            or a.get("name") not in ("cheap", "optimal")
            or any(
                type(a.get(k)) is not int or a[k] < 1
                for k in ("detect", "visual", "gpu_limit", "ocr_limit")
            )
            or a["detect"] + a["visual"] > a["gpu_limit"]
            or not c.get("triton")
            or c["ocr_backend"] != "cpu"
            or c["reader"] != "v6-small"
            or not all(c[k] for k in ("parallel_crops", "always_ocr", "streaming"))
        ):
            raise ValueError("Invalid Azure profile")
        c["triton"]["azure"] = a
        c["decoder"], c["gpu_probes"] = "cpu", False
    mode = os.getenv("FROST_REPLAY_MODE", "realtime")
    if mode not in ("realtime", "accelerated"):
        raise ValueError("Expected realtime or accelerated replay")
    if mode == "accelerated":
        cfg.setdefault("capture", {})["accelerated"] = True
    if os.getenv("FROST_GALLERY"):
        c["gallery"] = os.environ["FROST_GALLERY"]
    return cfg
