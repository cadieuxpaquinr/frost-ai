"""Separate credentials for each HTTP listener, outside editable YAML."""

import base64
import ipaddress
import os
import re
import secrets
import socket
import stat
from tempfile import NamedTemporaryFile

from inv import master


def key(role):
    directory = master.MASTER.parent / ".local-profiles"
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / (role + ".key")
    if not path.exists():
        # Publish only a complete secret, even during simultaneous startups.
        with NamedTemporaryFile(dir=directory) as tmp:
            tmp.write(secrets.token_urlsafe(24).encode())
            tmp.flush()
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                pass
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as f:
        info = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise ValueError(f"Expected private file owned by this user: {path}")
        value = f.read(257).strip()
        if not re.fullmatch(rb"[A-Za-z0-9_-]{24,256}", value):
            raise ValueError(f"Invalid credential file: {path}")
        return value.decode("ascii")


def basic(password):
    return "Basic " + base64.b64encode(("frost:" + password).encode()).decode()


def local(host):
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def authority(value, port):
    # FROST's Linux listeners are IPv4. Never resolve a request-supplied host.
    host, colon, number = value.lower().partition(":")
    if (number if colon else "80") != str(port):
        raise ValueError
    if host not in ("localhost", socket.gethostname().lower()):
        ipaddress.IPv4Address(host)
    return host


def require_local(options):
    value = options.get("FROST_WEB_REQUIRE_LOGIN", "false").lower()
    if value not in ("true", "1", "false", "0"):
        raise ValueError("FROST_WEB_REQUIRE_LOGIN must be a boolean")
    return value in ("1", "true")
