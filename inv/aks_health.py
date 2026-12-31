"""Container startup and local control probes. No control secrets in the Pod spec."""

import json
import os
import ssl
import sys
import time
from urllib.request import Request, urlopen

from inv.access import basic, key


def probe(ready):
    context = None
    scheme = "http"
    if os.environ.get("FROST_SERVER_INPUT") == "segments":
        # The camera cert identifies the private LB, not the loopback address.
        # Trust only the leaf mounted into this pod.
        scheme = "https"
        context = ssl.create_default_context(cafile="/tls/tls.crt")
        context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        context.check_hostname = False
    req = Request(
        f"{scheme}://127.0.0.1:22332/api/health",
        headers={"Authorization": basic(key("control"))},
    )
    with urlopen(req, timeout=2, context=context) as response:
        healthy = json.load(response)["ready"]
    return healthy or not ready


def start():
    # The startup probe bounds this wait. Do not race initial GPU provisioning.
    while True:
        try:
            with urlopen("http://127.0.0.1:18889/ready", timeout=2):
                break
        except OSError:
            time.sleep(2)
    os.execl("./inventory", "./inventory", "--release")


if __name__ == "__main__":
    if sys.argv[1] == "start":
        start()
    try:
        sys.exit(0 if probe(sys.argv[1] == "ready") else 1)
    except (OSError, ValueError, KeyError):
        sys.exit(1)
