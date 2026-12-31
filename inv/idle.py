"""Independent in-cluster backstop for abandoned file benchmark sessions."""

import fcntl, json, os, time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from inv.access import basic, key


def inactive():
    with (Path("state/development") / "runner.lock").open("a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        req = Request(
            "http://127.0.0.1:22332/api/status",
            headers={"Authorization": basic(key("control"))},
        )
        with urlopen(req, timeout=5) as r:
            s = json.load(r)
        return (
            s["mode"] == "file"
            and s["ready"]
            and not any(
                s.get(k) for k in ("active", "capturing", "queued", "uploading")
            )
        )


def stop():
    form = urlencode(
        dict(
            client_id=os.environ["AZURE_CLIENT_ID"],
            scope="https://management.azure.com/.default",
            grant_type="client_credentials",
            client_assertion_type="urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            client_assertion=Path(os.environ["AZURE_FEDERATED_TOKEN_FILE"]).read_text(),
        )
    ).encode()
    with urlopen(
        "https://login.microsoftonline.com/"
        + os.environ["AZURE_TENANT_ID"]
        + "/oauth2/v2.0/token",
        form,
        timeout=15,
    ) as f:
        token = json.load(f)["access_token"]
    url = (
        "https://management.azure.com"
        + os.environ["FROST_IDLE_CLUSTER"]
        + "/stop?api-version=2025-04-01"
    )
    if inactive():
        with urlopen(
            Request(url, data=b"", headers={"Authorization": "Bearer " + token}),
            timeout=30,
        ):
            pass


def watch(service, minutes):
    last = time.monotonic()
    while not service.stop.wait(15):
        try:
            if not inactive() or service.uploading.locked():
                last = time.monotonic()
            elif time.monotonic() - last >= minutes * 60:
                stop()
                last = time.monotonic()
        except Exception as exc:
            print("Idle shutdown check failed:", type(exc).__name__, flush=True)


if __name__ == "__main__":
    if not inactive():
        raise SystemExit("Cluster is busy or serving live capture")
