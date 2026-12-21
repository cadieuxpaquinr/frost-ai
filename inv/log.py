"""FROST diagnostics go to stderr. Child processes inherit the selected level."""

from datetime import datetime, timezone
import os
import sys

EXPORTED_LEVEL = os.getenv("FROST_LOG_LEVEL")
DEBUG = "debug"
DEV = "dev"
RELEASE = "release"
LEVELS = (DEBUG, DEV, RELEASE)


def normalize(value):
    if isinstance(value, str) and value.strip().lower() in LEVELS:
        return value.strip().lower()
    raise ValueError("log level must be debug, dev or release")


def configure(configured=DEV, override=None):
    level = normalize(
        override if override is not None else os.getenv("FROST_LOG_LEVEL", configured)
    )
    os.environ["FROST_LOG_LEVEL"] = level
    return level


def log(level, message):
    level = normalize(level)
    if LEVELS.index(level) < LEVELS.index(normalize(os.getenv("FROST_LOG_LEVEL", DEV))):
        return
    stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    line = str(message).replace("\r", "\\r").replace("\n", "\\n")
    sys.stderr.write(f"{stamp} [{level.upper()}] [{os.getpid()}] {line}\n")
    sys.stderr.flush()
