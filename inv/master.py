"""Master file and explicit, atomic profile changes. Runtime reads never write."""

from datetime import datetime, timezone
import fcntl
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

MASTER = Path("config.yaml")
TEMPLATE = Path("config.example.yaml")


def document(path=None):
    path = path if path is not None else (MASTER if MASTER.exists() else TEMPLATE)
    data = yaml.safe_load(Path(path).read_text())
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a YAML mapping")
    for section in ("user", "development"):
        options = data.get(section, {})
        if not isinstance(options, dict) or not isinstance(
            options.get("web", {}), dict
        ):
            raise ValueError(f"{section} and {section}.web must be mappings")
    if not isinstance(data.get("development", {}).get("triton", {}), dict):
        raise ValueError("development.triton must be a mapping")
    return data


def render(name):
    from inv.profiles import PROFILES

    if name not in PROFILES:
        raise ValueError("Unknown saved profile. Choose from " + ", ".join(PROFILES))
    content, count = re.subn(
        rb"(?m)^profile:[ \t]+general\b",
        b"profile: " + name.encode(),
        TEMPLATE.read_bytes(),
    )
    if count != 1:
        raise ValueError("Expected one default profile in config.example.yaml")
    return content


def select(name, backup=True):
    from inv.profiles import PROFILES, load
    from inv.backend import validate

    content = render(name)
    with MASTER.with_name(".config.yaml.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if MASTER.is_symlink():
            raise ValueError("Refusing to replace a symlinked master config")
        existing = MASTER.read_bytes() if MASTER.exists() else None
        result = dict(profile=name, changed=existing != content, backup=None)
        if existing == content:
            return result
        with NamedTemporaryFile(
            dir=MASTER.parent, prefix=".config.yaml.", delete=False
        ) as tmp:
            path = Path(tmp.name)
            try:
                tmp.write(content)
                tmp.flush()
                os.fsync(tmp.fileno())
                cfg = load(config=path)
                validate(cfg["settings"])
                if (
                    backup
                    and existing is not None
                    and not any(
                        existing in (render(key), Path(file).read_bytes())
                        for key, file in PROFILES.items()
                    )
                ):
                    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
                    dest = MASTER.with_name(stamp + "_config.yaml.bkp")
                    with dest.open("xb") as out:
                        os.fchmod(out.fileno(), 0o600)
                        out.write(existing)
                        out.flush()
                        os.fsync(out.fileno())
                    result["backup"] = str(dest)
                path.replace(MASTER)
            finally:
                path.unlink(missing_ok=True)
        return result


def web_options(path=None):
    data = document(path)
    user = data.get("user", {})
    dev = data.get("development", {})
    options = {}
    for prefix, section, keys in (
        ("", user, ("state", "storage", "gallery")),
        ("", dev, ("log_level",)),
        ("WEB_", user.get("web", {}), ("enabled", "host", "port")),
        ("DEV_WEB_", dev.get("web", {}), ("enabled", "port")),
        ("DEV_", dev, ("state", "videos", "queue_preview", "upload_mb")),
    ):
        for key in keys:
            env = "FROST_" + prefix + key.upper()
            if env in os.environ:
                options[env] = os.environ[env]
            elif key in section:
                value = section[key]
                if not isinstance(value, (str, int)) or value == "":
                    raise ValueError(f"Invalid value for {env}")
                options[env] = str(value)
    return options
