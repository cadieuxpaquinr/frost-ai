"""Ordered, idempotent sealed Matroska uploads for one camera."""

import hashlib, json, os, re, time, uuid
from pathlib import Path
from inv.capture import write


def accept(server, key, index, digest, data):
    if (
        server.opts.input != "segments"
        or not re.fullmatch("[a-f0-9]{32}", key)
        or not 0 <= index < 10**7
    ):
        raise ValueError("Invalid segment session")
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Checksum mismatch")
    with server.uploading:
        manifest = server.root / ("upload-" + key + ".json")
        state = (
            json.loads(manifest.read_text()) if manifest.exists() else {"hashes": []}
        )
        hashes = state["hashes"]
        if index < len(hashes):
            if hashes[index] != digest:
                raise ValueError("Conflicting retry")
            return state["id"]
        if index != len(hashes) or (not data and not index):
            raise ValueError("Missing segment")
        if data:
            import av, io

            try:
                with av.open(io.BytesIO(data), format="matroska") as video:
                    if (
                        video.streams.video[0].codec_context.name
                        not in ("hevc", "h264")
                        or not next(video.decode(video=0)).width
                    ):
                        raise ValueError()
            except (IndexError, ValueError, StopIteration, av.FFmpegError) as e:
                raise ValueError("Invalid video") from e
        with server.guard:
            if "id" not in state:
                server.room()
                if server.live:
                    raise ValueError("Camera busy")
                job = server.new()
                state["id"] = job.name
                write(manifest, state)
            job = server.folder / state["id"]
            if (job / "done").exists() or (job / "closed").exists():
                if data:
                    raise ValueError("Closed")
                return job.name
            if data:
                path = job / f"{index:07}.mkv"
                if (
                    path.exists()
                    and hashlib.sha256(path.read_bytes()).hexdigest() != digest
                ):
                    raise ValueError("Conflicting recovery")
                tmp = path.with_suffix(".part")
                tmp.write_bytes(data)
                tmp.replace(path)
                hashes.append(digest)
                if not (job / "server.json").exists():
                    server.live = job
                    server.enqueue(job, "segments")
            else:
                (job / "closed").touch()
                server.live = None
            write(manifest, state)
            return job.name


def upload(folder, url):
    """The capture process atomically publishes numbered files and a closed marker."""
    import http.client
    from urllib.parse import urlsplit
    from inv.access import basic

    dest = urlsplit(url)
    if dest.scheme != "https" or not dest.hostname:
        raise ValueError("HTTPS required")
    key = folder / "upload.id"
    if not key.exists():
        key.write_text(uuid.uuid4().hex)
    for i in range(10**7):
        file = folder / f"{i:07}.mkv"
        while not file.exists() and not (folder / "closed").exists():
            time.sleep(0.2)
        data = file.read_bytes() if file.exists() else b""
        for attempt in range(8):
            con = http.client.HTTPSConnection(dest.hostname, dest.port, timeout=60)
            try:
                con.request(
                    "POST",
                    f"/api/segments/{key.read_text()}/{i}",
                    data,
                    {
                        "Authorization": basic(os.environ["FROST_EDGE_PASSWORD"]),
                        "X-SHA256": hashlib.sha256(data).hexdigest(),
                    },
                )
                r = con.getresponse()
                body = r.read()
                if r.status == 202:
                    break
                if r.status < 500 and r.status != 409:
                    raise ValueError((r.status, body[:120]))
                raise OSError(r.status)
            except (OSError, http.client.HTTPException):
                if attempt == 7:
                    raise
                time.sleep(min(30, 2**attempt))
            finally:
                con.close()
        if not data:
            return


if __name__ == "__main__":
    import sys

    upload(Path(sys.argv[1]), sys.argv[2])
