"""Probe local replay inputs before RTSP drops container display metadata."""

import json
import math
import subprocess
from pathlib import Path

LOCAL_INPUT = [
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    "mov,matroska,webm,avi,mp4,m4a,3gp,3g2,mj2",
]


def describe(source, start=0, duration=None):
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            *LOCAL_INPUT,
            "-select_streams",
            "v:0",
            "-read_intervals",
            "%+#2",
            "-show_entries",
            "packet=pts_time:stream=codec_name,duration,nb_frames:stream_side_data=rotation:format=duration",
            "-of",
            "json",
            str(Path(source).resolve()),
        ],
        capture_output=True,
        check=True,
        timeout=15,
    )
    data = json.loads(probe.stdout)
    if not data.get("streams"):
        raise ValueError("No video stream")
    stream = data["streams"][0]
    seconds = stream.get("duration") or data.get("format", {}).get("duration")
    length = float(seconds) - start if seconds else None
    if length is not None and (not math.isfinite(length) or length <= 0):
        raise ValueError("Replay starts outside video")
    if duration is not None:
        length = min(length, duration) if length else duration
    angle = (
        next(
            (
                side["rotation"]
                for side in stream.get("side_data_list", [])
                if "rotation" in side
            ),
            0,
        )
        % 360
    )
    codec = stream["codec_name"]
    direct = (
        codec in ("hevc", "h264")
        and not start
        and duration is None
        and angle in (0, 90, 180, 270)
    )
    stamps = [float(p["pts_time"]) for p in data.get("packets", []) if "pts_time" in p]
    offset = stamps[1] - stamps[0] if len(stamps) == 2 else None
    return dict(
        second_pts=offset
        if offset is not None and math.isfinite(offset) and offset > 0
        else None,
        codec=codec,
        direct=direct,
        rotation=angle if direct else 0,
        seconds=length,
        frames=stream.get("nb_frames"),
    )


def rotation(folder):
    path = Path(folder).parent / "replay.json"
    return json.loads(path.read_text())["rotation"] if path.is_file() else 0


def upright(image, angle):
    if not angle:
        return image
    import cv2 as cv

    return cv.rotate(
        image,
        {
            90: cv.ROTATE_90_COUNTERCLOCKWISE,
            180: cv.ROTATE_180,
            270: cv.ROTATE_90_CLOCKWISE,
        }[angle],
    )
