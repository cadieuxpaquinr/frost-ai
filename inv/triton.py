"""Local and broker-directed binary HTTP transport. No local inference or driver imports."""

import math
import os
import re
from threading import local
from pathlib import Path
from urllib.parse import urlsplit
from inv.log import DEBUG, log

MODELS = dict(
    detect="frost_ground_fp16",
    visual="frost_marqo",
    ocr_det="frost_ocr_det",
    ocr_rec="frost_ocr_rec",
)


def concurrency(c):
    slots = c.get("slots", {})
    if not isinstance(slots, dict) or set(slots) - MODELS.keys():
        raise ValueError("Expected Triton slots for detect, visual, ocr_det or ocr_rec")

    def value(key, default):
        env = "FROST_TRITON_" + key.upper()
        v = os.getenv(env)
        n = int(v) if v is not None else default
        if type(n) is not int or n < 1:
            raise ValueError(f"{key} must be a positive integer")
        return n

    return {
        "slots": {k: value(k + "_slots", slots.get(k, 1)) for k in MODELS},
        "queue_depth": value("queue_depth", c.get("queue_depth", 8)),
    }


def benchmark_config(reader=None):
    from inv.profiles import load

    if reader:
        return settings(reader)
    return load("triton")["settings"]["triton"]


def settings(reader="mobile", service=None):
    if service is None:
        from inv.master import document

        service = document().get("development", {}).get("triton", {})

    def option(env, default):
        key = env.removeprefix("FROST_TRITON_").lower()
        return os.environ.get(env, service.get(key, default))

    url = urlsplit(option("FROST_TRITON_URL", "http://127.0.0.1:18000"))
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
    timeout = float(option("FROST_TRITON_TIMEOUT", "30"))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Invalid FROST_TRITON_TIMEOUT")
    models = {k: option("FROST_TRITON_" + k.upper(), v) for k, v in MODELS.items()}
    from inv.ocr_models import READERS

    det, rec = READERS[reader]
    for part, size in (("det", det), ("rec", rec)):
        if size != "mobile":
            key = f"frost_ocr_v6_{size}_{part}"
            models["ocr_" + part] = option(
                key.upper().replace("FROST_", "FROST_TRITON_"), key
            )
    if any(not re.fullmatch(r"[A-Za-z0-9_-]+", name) for name in models.values()):
        raise ValueError("Invalid Triton model name")
    chars = Path(
        option(
            "FROST_TRITON_CHARACTERS"
            if rec == "mobile"
            else f"FROST_TRITON_OCR_V6_{rec.upper()}_CHARACTERS",
            f"~/nvidia/models/{models['ocr_rec']}/1/characters.json",
        )
    ).expanduser()
    return dict(
        reader=reader,
        compact_ctc=rec != "mobile",
        endpoint=f"127.0.0.1:{url.port}",
        timeout=timeout,
        models=models,
        characters=str(chars),
    )


_clients = local()


def client(endpoint, timeout):
    from tritonclient.http import InferenceServerClient

    # HTTP clients and their gevent hubs must stay on the creating thread.
    key = (endpoint, timeout)
    if getattr(_clients, "key", None) != key:
        if hasattr(_clients, "http"):
            _clients.http.close()
        _clients.http = InferenceServerClient(
            endpoint, connection_timeout=timeout, network_timeout=timeout
        )
        _clients.key = key
    return _clients.http


def connect(cfg):
    if not re.fullmatch(r"127\.0\.0\.1:[0-9]+", cfg["endpoint"]):
        raise ValueError("Triton must use the loopback interface")
    return client(cfg["endpoint"], cfg["timeout"])


LAYOUTS = {
    "detect": ([1, 3, 1333, 750], [1, 900, 18]),
    "visual": ([-1, 3, 256, 256], [-1, 1024]),
    "ocr_det": ([-1, 3, -1, -1], [-1, 1, -1, -1]),
    "ocr_rec": ([-1, 3, -1, -1], [-1, -1, 504]),
}


def check_layout(role, metadata, compact=False):
    ocr = role.startswith("ocr_")
    packed = compact and role == "ocr_rec"
    for field, name, dtype, shape in (
        (
            "inputs",
            "x" if ocr else "INPUT__0",
            "FP16" if role == "visual" else "FP32",
            [-1, 3, 48, -1] if packed else LAYOUTS[role][0],
        ),
        (
            "outputs",
            "ctc" if packed else "fetch_name_0" if ocr else "OUTPUT__0",
            "FP32",
            [-1, -1, 2] if packed else LAYOUTS[role][1],
        ),
    ):
        tensors = metadata[field]
        if len(tensors) != 1 or (
            tensors[0]["name"],
            tensors[0]["datatype"],
            tensors[0]["shape"],
        ) != (name, dtype, shape):
            raise ValueError(
                f"Incompatible {role} {field}. Expected {name} {dtype} {shape}"
            )


def check(cfg):
    if cfg.get("azure"):
        from inv.aks import request, status

        if not status()["roles"]["ocr"]["ready"]:
            raise RuntimeError("OCR unavailable")
        result = {}
        for role in ("detect", "visual"):

            def check_one(host):
                c = client(host, cfg["timeout"])
                name = cfg["models"][role]
                if not c.is_model_ready(name):
                    raise RuntimeError(name)
                check_layout(role, c.get_model_metadata(name))
                groups = c.get_model_config(name)["instance_group"]
                if (
                    len(groups) != 1
                    or groups[0]["kind"] != "KIND_GPU"
                    or groups[0]["count"] != 1
                ):
                    raise RuntimeError("One GPU instance per pod required")
                return name

            result[role] = request(cfg, role, check_one)
        return dict(server="AKS", models=result, capacity=status())
    c = connect(cfg)
    if not c.is_server_ready():
        raise RuntimeError("Triton is not ready")
    result = {}
    cpu_reader = cfg.get("cpu_reader")
    for key, name in cfg["models"].items():
        if cpu_reader and key.startswith("ocr_"):
            continue
        if not c.is_model_ready(name):
            hint = (
                " Deploy the FP16 graph or select the previous FP32 model "
                "with FROST_TRITON_DETECT=frost_ground."
                if name == "frost_ground_fp16"
                else ""
            )
            raise RuntimeError(f"Triton model {name} is unavailable.{hint}")
        check_layout(key, c.get_model_metadata(name), cfg.get("compact_ctc", False))
        model = c.get_model_config(name)
        groups = model.get("instance_group", [])
        if not groups or any(g["kind"] != "KIND_GPU" for g in groups):
            raise RuntimeError(f"{name} requires GPU instances")
        result[key] = dict(
            name=name,
            backend=model["backend"],
            instances=sum(g["count"] for g in groups),
        )
    if cpu_reader:
        from inv.ocr_models import weights

        for *_, path in weights(cpu_reader):
            if not path.is_file():
                raise FileNotFoundError(
                    f"Missing {path}. Run python -m tools.assets --only ocr"
                )
        result["ocr"] = dict(name=cpu_reader, backend="cpu")
    elif not Path(cfg["characters"]).is_file():
        raise FileNotFoundError(cfg["characters"])
    elif cfg.get("compact_ctc"):
        import json

        alphabet = json.loads(Path(cfg["characters"]).read_text())
        expected = 6904 if cfg["reader"] == "v6-tiny" else 18708
        if not isinstance(alphabet, list) or len(alphabet) != expected:
            raise ValueError("Incompatible PP-OCRv6 alphabet")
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
    if role == "ocr_rec" and cfg.get("compact_ctc"):
        key = "ctc"
    inp = InferInput(
        "x" if ocr else "INPUT__0", array.shape, np_to_triton_dtype(array.dtype)
    )
    inp.set_data_from_numpy(np.ascontiguousarray(array), binary_data=True)
    log(DEBUG, f"Triton request model={name} shape={array.shape} dtype={array.dtype}")

    def send(c):
        return c.infer(
            name, [inp], outputs=[InferRequestedOutput(key, binary_data=True)]
        )

    if cfg.get("azure"):
        from inv.aks import request
        from tritonclient.utils import InferenceServerException

        def issue(host):
            try:
                return send(client(host, cfg["timeout"]))
            except InferenceServerException as exc:
                raise RuntimeError(str(exc)) from exc

        response = request(cfg, role, issue)
    else:
        response = send(connect(cfg))
    result = response.as_numpy(key)
    if result is None or not np.isfinite(result).all():
        raise ValueError(f"Missing or non-finite output from {name}")
    log(DEBUG, f"Triton response model={name} shape={result.shape}")
    return result
