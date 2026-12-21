"""One RTSP/TCP receiver per door session. Local producers publish on loopback."""

import os, signal, socket, subprocess, time
from contextlib import ExitStack
from pathlib import Path
from inv.log import DEBUG, DEV, log
from inv.recorders import command, settings, inspect_clip


def endpoint():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"rtsp://127.0.0.1:{s.getsockname()[1]}/inventory"


def wait_listen(receiver, url):
    # Probing with a connection would consume FFmpeg's single RTSP session.
    port = int(url.split(":")[-1].split("/")[0])
    deadline = time.monotonic() + 10
    while receiver.poll() is None and time.monotonic() < deadline:
        if any(
            row.split()[1] == f"0100007F:{port:04X}" and row.split()[3] == "0A"
            for row in Path("/proc/net/tcp").read_text().splitlines()[1:]
        ):
            return
        time.sleep(0.02)
    raise RuntimeError("RTSP listener did not start. See capture.log")


def receiver_command(url, job, local, segment_seconds=1):
    options = (
        ["-rtsp_flags", "listen", "-listen_timeout", "30"]
        if local
        else ["-timeout", "10000000"]
    )
    return [
        "ffmpeg",
        "-v",
        "error",
        *options,
        "-rtsp_transport",
        "tcp",
        "-i",
        url,
        "-map",
        "0:v:0",
        "-c:v",
        "copy",
        # Some RTSP encoders with B-frames omit the first presentation
        # timestamp. Matroska refuses that packet and aborts the entire session.
        "-bsf:v",
        r"setts=pts=if(eq(PTS\,NOPTS)\,0\,PTS)",
        "-f",
        "segment",
        "-segment_time",
        str(segment_seconds),
        "-reset_timestamps",
        "1",
        str(job / "%07d.mkv"),
    ]


def file_publisher(source, url, start, duration, *, low_memory=False):
    # Decode before publishing so phone display matrices survive the RTP boundary.
    clip = ["-t", str(duration)] if duration is not None else []
    return [
        "ffmpeg",
        "-v",
        "error",
        "-xerror",
        # Bound the number of full-resolution 10-bit input frames in flight.
        # Leave encoder settings alone so replay uses the same H.264 slices.
        *(["-threads", "6", "-filter_threads", "4"] if low_memory else []),
        "-re",
        "-ss",
        str(start),
        *(
            [
                "-protocol_whitelist",
                "file",
                "-format_whitelist",
                "mov,matroska,webm,avi,mp4,m4a,3gp,3g2,mj2",
            ]
            if os.getenv("FROST_TRACE_DIR") or Path(source).name == "source.video"
            else []
        ),
        "-i",
        source,
        *clip,
        "-map",
        "0:v:0",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-tune",
        "zerolatency",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "16",
        "-force_key_frames",
        "expr:gte(t,n_forced*1)",
        "-f",
        "rtsp",
        "-rtsp_transport",
        "tcp",
        url,
    ]


def cleanup(p):
    if p.poll() is None:
        p.kill()
    p.wait()
    if p.stdin:
        p.stdin.close()


def record(job, source, capture=None, synthetic=False, *, start=0, duration=None):
    source = str(source)
    file = Path(source).is_file()
    local = not source.startswith("rtsp://")
    if local and not (file or source.startswith(("csi://", "/dev/video"))):
        raise ValueError("Expected an RTSP URL, file, V4L2 device or CSI sensor")
    # A replay may reuse a CSI or NVENC camera config. Its publisher always
    # uses the file codec, independent of live sensor and encoder settings.
    options = capture or {}
    if file:
        options = {"segment_seconds": options.get("segment_seconds", 1)}
    c = settings(source, options)
    url = endpoint() if local else source
    gst = c["backend"] == "argus"
    with (job / "capture.log").open("w") as output, ExitStack() as stack:

        def spawn(cmd, stdin=subprocess.PIPE, stdout=output):
            p = subprocess.Popen(cmd, stdout=stdout, stdin=stdin, stderr=output)
            stack.callback(cleanup, p)
            return p

        log(
            DEBUG,
            f"RTSP receiver session={job.name} local={local} segment_seconds={c['segment_seconds']}",
        )
        receiver = spawn(receiver_command(url, job, local, c["segment_seconds"]))
        if local:
            wait_listen(receiver, url)
            cmd = (
                file_publisher(
                    source,
                    url,
                    start,
                    duration,
                    low_memory=(capture or {}).get("low_memory", False),
                )
                if file
                else command(source, c, job, synthetic, url=url)
            )
            if gst:
                producer = spawn(cmd, stdout=subprocess.PIPE)
                bridge = spawn(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-f",
                        "matroska",
                        "-i",
                        "pipe:0",
                        "-map",
                        "0:v:0",
                        "-c",
                        "copy",
                        "-f",
                        "rtsp",
                        "-rtsp_transport",
                        "tcp",
                        url,
                    ],
                    stdin=producer.stdout,
                )
                producer.stdout.close()
            else:
                producer = spawn(cmd)
        else:
            producer = receiver
        while producer.poll() is None and not (job / "close").exists():
            if os.getppid() == 1 and (job / "managed").exists():
                raise RuntimeError("capture service exited")
            if local and receiver.poll() is not None:
                break
            time.sleep(0.05)
        if producer.poll() is None and (job / "close").exists():
            if gst:
                producer.send_signal(signal.SIGINT)
            else:
                producer.stdin.write(b"q\n")
                producer.stdin.flush()
        if (
            producer.wait(timeout=15)
            or (gst and bridge.wait(timeout=15))
            or receiver.wait(timeout=15)
        ):
            raise RuntimeError("RTSP recording failed. See capture.log")
        if not (job / "close").exists():
            if not file:
                raise RuntimeError("camera disconnected before close")
            (job / "close").touch()
        inspect_clip(job, c, gst or source.startswith("/dev/video"))
        (job / "closed").touch()
        log(DEV, f"Capture complete session={job.name}")
