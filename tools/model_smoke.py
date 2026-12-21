"""Exercise real model workers on a generated scene, without personal imagery."""

import argparse, json, subprocess, tempfile, sys
from pathlib import Path
import cv2
import numpy as np
import yaml
from inv.runtime import Runtime


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    device = p.parse_args().device
    Path("state").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir="state") as folder:
        root = Path(folder).resolve()
        cfg = yaml.safe_load(Path("inventory.yaml").read_text())
        cfg.update(state=str(root), storage="smoke")
        cfg["settings"].update(
            device=device,
            allow_cpu_fallback=False,
            always_ocr=True,
            gallery=str(root / "index"),
        )
        config = root / "test.yaml"
        config.write_text(yaml.safe_dump(cfg))
        images = root / "refs"
        images.mkdir()
        meta = {}
        for i, name in enumerate(["MILK", "TEA"]):
            x = np.full((240, 320, 3), 225, np.uint8)
            cv2.rectangle(x, (55, 20), (265, 220), (50, 50, 50), 5)
            cv2.putText(x, name, (80, 140), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (0, 0, 0), 4)
            cv2.imwrite(str(images / f"{i}.jpg"), x)
            meta[str(i)] = ["Demo", name, "1L"]
        (images / "metadata.json").write_text(json.dumps(meta))
        subprocess.run(
            [
                "./inventory",
                "catalog",
                "index",
                "--config",
                str(config),
                "--folder",
                str(images),
            ],
            check=True,
        )
        frame = dict(path=str(images / "0.jpg"), time=0, width=320, height=240)
        view = dict(frame, group=0)
        region = dict(view, label="box", score=1.0, box=[55, 20, 265, 220])
        runtime = Runtime(cfg, root / "nodes")
        runtime.begin("smoke")
        try:
            for k in ["hands", "pose", "arms", "quality"]:
                runtime.call(k, frames=[frame])
            runtime.call("detect", views=[view])
            runtime.call("segment", objects=[region])
            crop = dict(region, crop=frame["path"], detail=1, fill=1)
            tracks = runtime.call("track", segments=[crop])["tracks"]
            codes = runtime.call("barcode", tracks=tracks)["codes"]
            matches = runtime.call("visual", tracks=tracks, codes=codes)["matches"]
            assert len(matches[0]) == 2 and np.isfinite(matches[0][0]["score"])
            out = runtime.call("ocr", tracks=tracks, matches=matches)
            assert len(out["texts"][0]) == 1
        except Exception:
            for log in (root / "nodes").glob("*.log"):
                print(log.name, log.read_text()[-1200:], file=sys.stderr)
            raise
        finally:
            runtime.close()
        print((root / "nodes" / "metrics.jsonl").read_text())


if __name__ == "__main__":
    main()
