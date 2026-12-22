"""Apply Linux process restrictions before launching threads or subprocesses."""

import ctypes
import os
from pathlib import Path


def check_identity(status):
    uids, gids = os.getresuid(), os.getresgid()
    if (
        0 in uids
        or 0 in gids
        or 0 in os.getgroups()
        or len(set(uids)) != 1
        or len(set(gids)) != 1
    ):
        raise SystemExit("Run FROST as an unprivileged user without sudo or set-ID.")
    fields = dict(line.split(":", 1) for line in status.splitlines() if ":" in line)
    for name in ("CapInh", "CapPrm", "CapEff", "CapAmb"):
        if int(fields.get(name, "1"), 16):
            raise SystemExit("FROST requires a process without Linux capabilities.")


def harden():
    os.umask(0o077)
    check_identity(Path("/proc/self/status").read_text())
    # PR_SET_NO_NEW_PRIVS is inherited across fork and exec.
    prctl = ctypes.CDLL(None).prctl
    if prctl(38, 1, 0, 0, 0) != 0 or prctl(39, 0, 0, 0, 0) != 1:
        raise SystemExit("Cannot enforce Linux no_new_privs. Refusing to start.")
