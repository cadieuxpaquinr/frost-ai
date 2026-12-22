"""Settings shared by the development editor and the master YAML loader."""

from hashlib import sha256
import os
import re
import yaml

from inv import master
from inv.log import EXPORTED_LEVEL
from inv.dev_run import inventory_file
from inv.profiles import read, PROFILES
from inv.server_config import Options


def flatten(data, prefix=""):
    for key, value in data.items():
        path = prefix + key
        if isinstance(value, dict) and path not in ("nodes", "x64_settings"):
            yield from flatten(value, path + ".")
        else:
            yield path, value


def schema():
    # Include commented optional fields without treating example values as defaults.
    lines = []
    for line in master.TEMPLATE.read_text().splitlines():
        line = re.sub(r"^( *)# (?= *\w+:)", r"\1", line)
        lines.append(line)
    return dict(flatten(yaml.safe_load("\n".join(lines))))


def web_fields():
    # Limit the editor to tuning. New server, command and path options stay local.
    allowed = {
        "timeout",
        "development.log_level",
        "development.queue_preview",
        "development.upload_mb",
        "development.triton.timeout",
        "user.server.queue_depth",
        "user.server.retries",
        "user.server.upload_mb",
        "user.web.port",
        "development.web.port",
        "user.web.enabled",
        "development.web.enabled",
    }
    return {
        key: value
        for key, value in schema().items()
        if key.startswith(("settings.", "user.capture.")) or key in allowed
    }


def protected(data):
    # Check saved profiles and YAML aliases too. Inventory changes go through
    # inventory_file() and validate() separately.
    editable = web_fields().keys() | {
        "saved_profile",
        "user.web.inventory",
        "development.inventory",
        "user.state",
        "user.storage",
    }
    if data.get("profile") in PROFILES:
        editable.add("profile")
    return {k: v for k, v in flatten(data) if k not in editable}


def content():
    return (master.MASTER if master.MASTER.exists() else master.TEMPLATE).read_bytes()


def profiles():
    raw = content()
    names = master.saved()
    base = yaml.safe_load(raw).get("profile", "general")
    name = next((k for k, p in names.items() if p and p.read_bytes() == raw), base)
    return dict(
        profile=name,
        profiles=list(names),
        override=os.getenv("FROST_PROFILE"),
        revision=sha256(raw).hexdigest(),
    )


def settings():
    info = profiles()
    data = master.document()
    base = data.get("profile")
    inherited = read(PROFILES.get(base, base)) if base else {}
    defaults = dict(flatten(master.document(master.TEMPLATE)))
    defaults.update(flatten({"settings": inherited.get("settings", {})}))
    for key, value in vars(Options()).items():
        prefix, _, suffix = key.partition("_")
        name = prefix + "." + suffix if prefix in ("control", "push") else key
        defaults["user.server." + name] = value
    fields = web_fields()
    return dict(
        info,
        fields=fields,
        values={k: v for k, v in flatten(data) if k in fields},
        defaults={k: v for k, v in defaults.items() if k in fields},
        exports=sorted(
            k
            for k in os.environ
            if k.startswith("FROST_")
            and (k != "FROST_LOG_LEVEL" or EXPORTED_LEVEL is not None)
        ),
    )


def validate(path, cfg):
    from inv.web import listeners
    from inv.log import normalize
    from inv.recorders import settings as camera

    options = master.web_options(path)
    ports = listeners(options)
    if options.get("FROST_WEB_INVENTORY"):
        inventory_file(options["FROST_WEB_INVENTORY"])
    server = Options.read(cfg)
    if server.control_port in ports:
        raise ValueError("Control and web ports must be distinct")
    normalize(cfg["log_level"])
    camera(cfg["source"], cfg.get("capture", {}))
    dev = master.document(path).get("development", {})
    if dev.get("inventory"):
        inventory_file(dev["inventory"])
    if dev.get("queue_preview", 4) < 0 or dev.get("upload_mb", 1024) < 1:
        raise ValueError("Invalid queue preview or upload limit")


def edit(payload, standalone=False):
    raw = content()
    if payload.get("revision") != sha256(raw).hexdigest():
        raise ValueError("Configuration changed. Reload before saving.")
    original = protected(yaml.safe_load(raw))

    def check(content):
        if protected(yaml.safe_load(content)) != original:
            raise ValueError(
                "This changes host-only settings. Apply it locally with ./inventory profile NAME."
            )
        return content

    if "select" in payload:
        name = payload["select"]
        return master.install(
            name, check(master.render(name)), expected=raw, check=validate
        )
    data = yaml.safe_load(raw)
    fields = web_fields()
    changes = payload.get("changes", {})
    if not isinstance(changes, dict):
        raise ValueError("Expected a settings mapping")
    for path, value in changes.items():
        if path not in fields:
            raise ValueError("Unknown setting " + path)
        example = fields[path]
        if value is not None:
            if type(example) is float or path.endswith(
                ("_hz", ".timeout", ".view_delta", ".reuse_delta")
            ):
                ok = type(value) in (int, float)
            else:
                ok = type(value) is type(example)
            if not ok or value == "":
                raise ValueError("Invalid value for " + path)
        parts = path.split(".")
        target = data
        for key in parts[:-1]:
            target = target.setdefault(key, {})
        if value is None:
            target.pop(parts[-1], None)
        else:
            target[parts[-1]] = value
    if payload.get("inventory"):
        folder = inventory_file(payload["inventory"]).parent
        if payload.get("target") == "user":
            user = data.setdefault("user", {})
            if standalone:
                if os.getenv("FROST_WEB_INVENTORY"):
                    raise ValueError(
                        "Unset FROST_WEB_INVENTORY before changing the GUI database."
                    )
                user.setdefault("web", {})["inventory"] = str(folder)
            else:
                if os.getenv("FROST_STATE") or os.getenv("FROST_STORAGE"):
                    raise ValueError(
                        "Unset FROST_STATE and FROST_STORAGE before changing the release database."
                    )
                user.update(state=str(folder.parent), storage=folder.name)
        elif payload.get("target") == "development":
            data.setdefault("development", {})["inventory"] = str(folder)
        else:
            raise ValueError("Choose an inventory destination")
    snapshot = payload.get("snapshot")
    if snapshot is not None and (not isinstance(snapshot, str) or not snapshot):
        raise ValueError("Enter a profile name")
    if snapshot:
        data["saved_profile"] = snapshot
    else:
        data.pop("saved_profile", None)
    updated = yaml.safe_dump(data, sort_keys=False, allow_unicode=True).encode()
    return master.install(
        data.get("profile"),
        check(updated),
        snapshot=snapshot,
        expected=raw,
        check=validate,
    )
