"""Release server settings shared by the supervisor and CLI clients."""

from dataclasses import dataclass
import os
import re


@dataclass(frozen=True)
class Options:
    input: str = "file"
    control_host: str = "127.0.0.1"
    control_port: int = 22332
    push_host: str = "127.0.0.1"
    push_port: int = 8554
    push_path: str = "/inventory"
    queue_depth: int = 8
    retries: int = 1
    upload_mb: int = 1024

    @classmethod
    def read(cls, cfg):
        data = cfg.get("server", {})
        if not isinstance(data, dict) or any(
            not isinstance(data.get(key, {}), dict) for key in ("push", "control")
        ):
            raise ValueError("server, server.push and server.control must be mappings")
        values = {}
        for key, default in vars(cls()).items():
            section, _, field = key.partition("_")
            raw = (
                data.get(section, {}).get(field, default)
                if section in ("control", "push")
                else data.get(key, default)
            )
            env = "FROST_SERVER_" + key.upper()
            if env in os.environ:
                raw = type(default)(os.environ[env])
            if type(raw) is not type(default) or raw == "":
                raise ValueError(f"Invalid {env}")
            values[key] = raw
        o = cls(**values)
        if o.input not in ("file", "pull", "push", "segments"):
            raise ValueError("Expected file, pull, push or segments")
        if not all(1 <= p <= 65535 for p in (o.control_port, o.push_port)):
            raise ValueError("Invalid server port")
        if not re.fullmatch(r"/[a-zA-Z0-9_/-]+", o.push_path) or not re.fullmatch(
            r"[a-zA-Z0-9.-]+", o.push_host
        ):
            raise ValueError("Invalid RTSP host or path")
        if min(o.queue_depth, o.upload_mb) < 1 or o.retries < 0:
            raise ValueError("Invalid queue depth, upload limit or retries")
        return o
