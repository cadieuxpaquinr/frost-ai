import cv2 as cv
from pathlib import Path


def run(data, cfg):
    frames = []
    offset = 0
    folder = Path(data["folder"])
    folder.mkdir(exist_ok=True, parents=True)
    if cfg.get("sampling") == "adaptive":
        from inv.nodes.adaptive import adaptive

        return adaptive(data["files"], folder, cfg)
    for file in data["files"]:
        cap = cv.VideoCapture(file)
        fps = cap.get(cv.CAP_PROP_FPS) or 30
        stride = max(1, round(fps / cfg.get("sample_hz", 4)))
        i = 0
        while cap.grab():
            if not i % stride:
                ok, x = cap.retrieve()
                if not ok:
                    raise ValueError("decode error")
                path = folder / f"{len(frames):06}.jpg"
                if not cv.imwrite(str(path), x, [cv.IMWRITE_JPEG_QUALITY, 96]):
                    raise IOError("frame write")
                frames.append(
                    dict(
                        path=str(path),
                        time=offset + i / fps,
                        width=x.shape[1],
                        height=x.shape[0],
                    )
                )
            i += 1
        cap.release()
        if not i:
            raise ValueError("no frames in " + file)
        offset += i / fps
    return dict(frames=frames)
