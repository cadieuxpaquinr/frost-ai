"""Loopback-only binary HTTP transport. No local inference or driver imports."""

import math
import os
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

MODELS = dict(
    detect="frost_ground",
    visual="frost_marqo",
    ocr_det="frost_ocr_det",
    ocr_rec="frost_ocr_rec",
)


def settings():
    url = urlsplit(os.getenv("FROST_TRITON_URL", "http://127.0.0.1:18000"))
    if (
        url.scheme != "http"
        or url.hostname not in ("127.0.0.1", "localhost")
        or url.username is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or not url.port
    ):
        raise ValueError("FROST_TRITON_URL must be a loopback HTTP origin with a port")
    timeout = float(os.getenv("FROST_TRITON_TIMEOUT", "30"))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Invalid FROST_TRITON_TIMEOUT")
    models = {k: os.getenv("FROST_TRITON_" + k.upper(), v) for k, v in MODELS.items()}
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in models.values()):
        raise ValueError("Invalid Triton model name")
    chars = Path(
        os.getenv(
            "FROST_TRITON_CHARACTERS",
            f"~/nvidia/models/{models['ocr_rec']}/1/characters.json",
        )
    ).expanduser()
    return dict(
        endpoint=f"127.0.0.1:{url.port}",
        timeout=timeout,
        models=models,
        characters=str(chars),
    )


@lru_cache(maxsize=1)
def client(endpoint, timeout):
    from tritonclient.http import InferenceServerClient

    return InferenceServerClient(
        endpoint, connection_timeout=timeout, network_timeout=timeout
    )


def connect(cfg):
    return client(cfg["endpoint"], cfg["timeout"])


def check(cfg):
    c = connect(cfg)
    if not c.is_server_ready():
        raise RuntimeError("Triton is not ready")
    result = {}
    for key, name in cfg["models"].items():
        if not c.is_model_ready(name):
            raise RuntimeError(f"Triton model {name} is unavailable")
        model = c.get_model_config(name)
        groups = model.get("instance_group", [])
        if not groups or any(g["kind"] != "KIND_GPU" for g in groups):
            raise RuntimeError(f"{name} requires GPU instances")
        result[key] = dict(
            name=name,
            backend=model["backend"],
            instances=sum(g["count"] for g in groups),
        )
    if not Path(cfg["characters"]).is_file():
        raise FileNotFoundError(cfg["characters"])
    return dict(
        endpoint=cfg["endpoint"],
        server=c.get_server_metadata()["version"],
        models=result,
    )


def infer(cfg, role, array):
    import numpy as np
    from tritonclient.http import InferInput, InferRequestedOutput
    from tritonclient.utils import np_to_triton_dtype

    ocr = role.startswith("ocr_")
    name = cfg["models"][role]
    key = "fetch_name_0" if ocr else "OUTPUT__0"
    inp = InferInput(
        "x" if ocr else "INPUT__0", array.shape, np_to_triton_dtype(array.dtype)
    )
    inp.set_data_from_numpy(np.ascontiguousarray(array), binary_data=True)
    response = connect(cfg).infer(
        name, [inp], outputs=[InferRequestedOutput(key, binary_data=True)]
    )
    result = response.as_numpy(key)
    if result is None or not np.isfinite(result).all():
        raise ValueError(f"Missing or non-finite output from {name}")
    return result
