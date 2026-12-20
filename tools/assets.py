"""Fetch and verify pipeline assets relative to the working directory."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile


def valid(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def download(path, url, digest):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        part = Path(tmp.name)
    try:
        subprocess.run(
            [
                "curl",
                "-fsSL",
                "--retry",
                "3",
                "--connect-timeout",
                "20",
                url,
                "-o",
                str(part),
            ],
            check=True,
        )
        if not valid(part, digest):
            raise ValueError(f"Checksum mismatch for {path}")
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


def main():
    assets = json.loads(Path(__file__).with_suffix(".json").read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Only check local files")
    parser.add_argument(
        "--only",
        choices=sorted({p.split("/")[1] for p in assets if "/" in p} | {"canada"}),
    )
    args = parser.parse_args()
    missing = []
    for name, entry in assets.items():
        path = Path(name)
        group = path.parts[1] if len(path.parts) > 1 else "canada"
        if (args.only and group != args.only) or (group == "canada" and not args.only):
            continue
        if not valid(path, entry["sha256"]):
            if args.check:
                missing.append(name)
                continue
            download(path, entry["url"], entry["sha256"])
        print("verified", path)
    if missing:
        raise SystemExit("Missing or invalid files\n" + "\n".join(missing))


if __name__ == "__main__":
    main()
