"""Run on an Orin with an attached CSI camera and a prepared local catalog."""

import argparse, json, os, subprocess, tempfile, threading, time
from pathlib import Path
import yaml, psutil
from inv.capture import record
from inv.backend import JETSON, ARM


def measured(cmd):
    with subprocess.Popen(cmd) as p:
        peak = 0
        while p.poll() is None:
            try:
                proc = psutil.Process(p.pid)
                peak = max(
                    peak,
                    sum(
                        child.memory_info().rss
                        for child in [proc, *proc.children(recursive=True)]
                    ),
                )
            except psutil.NoSuchProcess:
                pass
            time.sleep(0.25)
        print(json.dumps(dict(command=cmd, peak_sampled_tree_rss_bytes=peak)))
        if p.returncode:
            raise subprocess.CalledProcessError(p.returncode, cmd)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    cfg = yaml.safe_load(Path(args.config).read_text())
    if not ARM or not JETSON.exists() or not cfg["source"].startswith("csi://"):
        parser.error("Run on Jetson with a csi://N configuration")
    c = cfg["settings"]
    gallery = Path(
        c.get("gallery", Path(cfg["state"]) / cfg["storage"] / "index")
    ).resolve()
    if not (gallery / "L-fp16.npz").exists():
        parser.error("Build the FP16 catalog before validation")
    c.update(
        device="cuda", precision="fp16", allow_cpu_fallback=False, gallery=str(gallery)
    )
    Path("state").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir="state") as tmp:
        root = Path(tmp).resolve()
        cfg.update(state=str(root), storage="check")
        config = root / "validate.yaml"
        config.write_text(yaml.safe_dump(cfg))
        measured(["./inventory", "hardware", "--config", str(config)])
        measured([".venv/bin/python", "-m", "tools.model_smoke", "--device", "cuda"])
        timer = threading.Timer(8, (root / "close").touch)
        timer.start()
        try:
            record(root, cfg["source"], cfg.get("capture"))
        except Exception:
            if (root / "capture.log").exists():
                print((root / "capture.log").read_text())
            raise
        finally:
            timer.cancel()
        info = json.loads((root / "recording.json").read_text())
        print(json.dumps(info))
        req = info["requested"]
        if abs(info["fps"] - req["fps"]) > 0.05 * req["fps"] or any(
            info[k] != req[k] for k in ("width", "height")
        ):
            raise RuntimeError("Camera mode outside tolerance")
        concat = root / "segments.txt"
        concat.write_text(
            "".join(f"file {p.name}\n" for p in sorted(root.glob("*.mkv")))
        )
        clip = root / "test.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "concat",
                "-i",
                str(concat),
                "-c",
                "copy",
                str(clip),
            ],
            check=True,
        )
        measured(
            [
                "./inventory",
                "replay",
                str(clip),
                "--simulate-door",
                "--config",
                str(config),
            ]
        )
        print((root / "check/nodes/metrics.jsonl").read_text())


if __name__ == "__main__":
    main()
