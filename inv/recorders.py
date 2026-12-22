"""Camera command builders and recording diagnostics."""

import json, subprocess, shutil, re
from pathlib import Path
from inv.log import RELEASE, log
from inv.backend import ARM


def plugin(name):
    return (
        bool(shutil.which("gst-inspect-1.0"))
        and subprocess.run(["gst-inspect-1.0", name], capture_output=True).returncode
        == 0
    )


def segment_seconds(c):
    interval = c.get("segment_seconds", 1)
    if type(interval) is not int or not 1 <= interval <= 60:
        raise ValueError("segment_seconds must be an integer between 1 and 60")
    return interval


def settings(source, c):
    kind = c.get("backend", "auto")
    csi = source.startswith("csi://")
    if kind == "auto":
        kind = "argus" if csi else "ffmpeg"
    if kind not in ("argus", "ffmpeg") or (kind == "argus") != csi:
        raise ValueError(
            "Use backend argus with csi://N or ffmpeg with file, RTSP or V4L2"
        )
    if csi and not re.fullmatch("csi://[0-9]+", source):
        raise ValueError("Expected csi://N with integer sensor ID")
    w, h, f = (
        c.get(key, d) for key, d in zip(("width", "height", "fps"), (3840, 2160, 60))
    )
    if any(type(n) != int or n <= 0 for n in (w, h, f)):
        raise ValueError("Camera dimensions and fps must be positive integers")
    encoder = c.get("encoder", "auto")
    if encoder == "auto":
        if csi:
            encoder = (
                "nvv4l2h264enc"
                if Path("/dev/nvhost-msenc").exists() and plugin("nvv4l2h264enc")
                else "x264enc"
            )
        elif source.startswith("/dev/video"):
            encoder = (
                "libx264" if ARM or not shutil.which("nvidia-smi") else "h264_nvenc"
            )
        else:
            encoder = "copy" if source.startswith("rtsp://") else "libx264"
    allowed = (
        ("nvv4l2h264enc", "x264enc")
        if csi
        else ("libx264", "h264_nvenc")
        if source.startswith("/dev/video")
        else ("copy",)
        if source.startswith("rtsp://")
        else ("libx264",)
    )
    if encoder not in allowed:
        raise ValueError(f"Invalid encoder. Choose from {allowed}")
    return dict(
        backend=kind,
        width=w,
        height=h,
        fps=f,
        encoder=encoder,
        segment_seconds=segment_seconds(c),
        **({"follow_segments": True} if c.get("follow_segments") else {}),
    )


def command(source, c, job, synthetic=False, *, url):
    w, h, f, enc = (c[k] for k in ("width", "height", "fps", "encoder"))

    if c["backend"] == "argus":
        gst = ["gst-launch-1.0", "-e", "-q"]
        caps = f"width={w},height={h},framerate={f}/1"
        if synthetic:
            gst += [
                "videotestsrc",
                "is-live=true",
                "!",
                f"video/x-raw,format=I420,{caps}",
                "!",
            ]
        else:
            gst += [
                "nvarguscamerasrc",
                "sensor-id=" + source[6:],
                "!",
                f"video/x-raw(memory:NVMM),format=NV12,{caps}",
                "!",
            ]
        if enc == "x264enc":
            if not synthetic:
                gst += ["nvvidconv", "!", "video/x-raw,format=I420", "!"]
            gst += [
                enc,
                "speed-preset=ultrafast",
                "tune=zerolatency",
                f"key-int-max={f}",
                "bitrate=20000",
            ]
        else:
            gst += [
                enc,
                f"iframeinterval={f}",
                f"idrinterval={f}",
                "bitrate=20000000",
                "insert-sps-pps=true",
            ]
        return gst + [
            "!",
            "h264parse",
            "!",
            "matroskamux",
            "streamable=true",
            "!",
            "fdsink",
            "fd=1",
        ]
    opts = []
    if source.startswith("/dev/video"):
        opts = ["-f", "v4l2", "-video_size", f"{w}x{h}", "-framerate", str(f)]
    elif source.startswith("rtsp://"):
        opts = ["-rtsp_transport", "tcp"]
    elif Path(source).is_file():
        opts = ["-re"]
    codec = ["-c:v", enc]
    if enc != "copy":
        codec += ["-g", str(f)]
    if enc == "libx264":
        codec += ["-preset", "ultrafast"]
    return [
        "ffmpeg",
        "-loglevel",
        "error",
        *opts,
        "-i",
        source,
        "-map",
        "0:v:0",
        *codec,
        "-f",
        "rtsp",
        "-rtsp_transport",
        "tcp",
        url,
    ]


def inspect_clip(job, c, check_mode):
    files = sorted(job.glob("*.mkv"))
    if not files:
        raise RuntimeError("No recorded segments")
    result = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-count_packets",
                "-show_entries",
                "stream=codec_name,width,height,avg_frame_rate,nb_read_packets:format=duration",
                "-of",
                "json",
                str(files[0]),
            ]
        )
    )
    stream = result["streams"][0]
    duration = float(result["format"].get("duration", 0))
    fps = int(stream.get("nb_read_packets", 0)) / duration if duration else 0
    measured = dict(stream, transport="rtsp/tcp", fps=fps, requested=c)
    (job / "recording.json").write_text(json.dumps(measured, indent=2))
    if check_mode and (
        any(stream[k] != c[k] for k in ("width", "height"))
        or abs(fps - c["fps"]) > c["fps"] * 0.05
    ):
        warning = f"WARNING: recorded camera mode differs from request {measured}"
        log(RELEASE, warning)
        with (job / "capture.log").open("a") as output:
            print(warning, file=output)
    return measured
