"""Share the last decoded JPEG across local readers until session cleanup."""

from pathlib import Path
import cv2
import numpy as np


def sidecar(path):
    stat = Path(path).stat()
    return f"{path}.{stat.st_ino}.{stat.st_mtime_ns}.bgr"


def cache(path, image):
    # The hands node is the only writer, before detection is dispatched.
    # Keep the JPEG as the source of truth for external nodes and retention.
    if image is None or image.nbytes > 32 * 1024 * 1024:
        return
    try:
        target = Path(sidecar(path))
        with target.open("xb") as stream:
            stream.write(memoryview(image))
    except OSError:
        return


def read(path, width, height):
    try:
        name = sidecar(path)
        if Path(name).stat().st_size == width * height * 3:
            return np.memmap(name, dtype=np.uint8, mode="r", shape=(height, width, 3))
    except (OSError, ValueError):
        pass
    return cv2.imread(path)
