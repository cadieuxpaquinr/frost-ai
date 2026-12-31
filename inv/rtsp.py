"""One RTSP/TCP receiver per door session. Local producers publish on loopback."""

import json
from functools import lru_cache
import os, signal, socket, subprocess, time
from contextlib import ExitStack
from pathlib import Path
from inv.replay_media import LOCAL_INPUT, describe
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


SCALE_INSET = "scale=288:288:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=fast_bilinear"


def camera_output(path, duration=None, keyframes=False, rotation=0):
    """Keep one tiny JPEG. Reuse decoded publisher frames where available."""
    # Reordered RTSP timestamps can regress. Give only the JPEG encoder
    # monotonic timestamps, leaving recorded packets untouched.
    orient = {
        0: "",
        90: "transpose=cclock",
        180: "hflip,vflip",
        270: "transpose=clock",
    }[rotation]
    stream = (
        [
            "-map",
            "0:v:0",
            "-vf",
            "setpts=N/TB," + SCALE_INSET + ("," + orient if orient else ""),
        ]
        if keyframes
        else ["-map", "[thumb]"]
    )
    return [
        *(["-t", str(duration)] if duration is not None else []),
        *stream,
        "-fps_mode",
        "passthrough",
        "-c:v",
        "mjpeg",
        "-threads",
        "1",
        "-q:v",
        "6",
        "-f",
        "image2",
        "-update",
        "1",
        "-atomic_writing",
        "1",
        str(path),
    ]


def preview_publisher(cmd, job, duration):
    # Split after FFmpeg applies the input display matrix so that we only
    # rotate each high-resolution phone frame once.
    i = cmd.index("-map")
    cmd[i : i + 2] = [
        "-filter_complex_threads",
        "4",
        "-filter_complex",
        f"[0:v:0]split=2[main][inset];[inset]fps=5,{SCALE_INSET}[thumb]",
        "-map",
        "[main]",
    ]
    cmd.extend(camera_output(job / "camera.jpg", duration))


def receiver_command(
    url,
    job,
    local,
    segment_seconds=1,
    *,
    camera=False,
    follow=False,
    rotation=0,
    continuous=False,
    second_pts=None,
):
    options = (
        ["-rtsp_flags", "listen", "-listen_timeout", "30"]
        if local
        else ["-timeout", "10000000"]
    )
    # A phone's open GOPs can reference frames in the previous GOP.
    # Keep one decoder context for the entire copy, even across keyframes.
    timestamps = r"setts=pts=if(eq(PTS\,NOPTS)\,0\,PTS)"
    if continuous and second_pts is not None:
        # RTP may omit the first PTS. Rebase the next packet from source
        # metadata, then preserve every subsequent (possibly negative) delta.
        timestamps = (
            r"setts=pts=if(eq(N\,0)\,0\,"
            rf"if(eq(N\,1)\,round({second_pts:.9f}/TB)\,PREV_OUTPTS+PTS-PREV_INPTS))"
        )
    if continuous:
        output = [
            "-f",
            "matroska",
            "-cluster_time_limit",
            "50",
            "-flush_packets",
            "1",
            str(job / "0000000.mkv"),
        ]
    else:
        output = [
            "-f",
            "segment",
            *(
                ["-segment_format_options", "cluster_time_limit=50:flush_packets=1"]
                if follow
                else []
            ),
            "-segment_time",
            str(segment_seconds),
            "-reset_timestamps",
            "1",
            str(job / "%07d.mkv"),
        ]
    return [
        "ffmpeg",
        "-v",
        "error",
        *options,
        *(["-copyts"] if continuous else []),
        # Packet copy remains the recording path. Limit the preview decoder to
        # keyframes when there is no local FFmpeg publisher with decoded video.
        *(
            ["-threads", "1", "-skip_frame", "nokey", "-filter_threads", "1"]
            if camera
            else []
        ),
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
        timestamps,
        *output,
        *(
            camera_output(job / "camera.jpg", keyframes=True, rotation=rotation)
            if camera
            else []
        ),
    ]


@lru_cache(maxsize=1)
def supports_initial_burst():
    # Debian Bookworm's FFmpeg supports -re but predates the burst option.
    help_text = subprocess.check_output(
        ["ffmpeg", "-hide_banner", "-h", "full"], stderr=subprocess.STDOUT
    )
    return b"-readrate_initial_burst" in help_text


def file_publisher(
    source, url, start, duration, *, low_memory=False, direct_codec=None
):
    if direct_codec:
        # Dolby Vision RPU metadata (NAL type 62) is unsupported by FFmpeg RTP.
        # Leave all HEVC picture data and the HDR base layer intact.
        return [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-re",
            "-readrate_initial_burst",
            "0.001",
            *LOCAL_INPUT,
            "-i",
            str(Path(source).resolve()),
            "-map",
            "0:v:0",
            "-c:v",
            "copy",
            *(
                ["-bsf:v", "filter_units=remove_types=62"]
                if direct_codec == "hevc"
                else []
            ),
            "-f",
            "rtsp",
            "-rtsp_transport",
            "tcp",
            url,
        ]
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
        "-readrate_initial_burst",
        "0.001",
        "-ss",
        str(start),
        *LOCAL_INPUT,
        "-i",
        str(Path(source).resolve()),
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


def record(
    job,
    source,
    capture=None,
    synthetic=False,
    *,
    start=0,
    duration=None,
    camera=False,
    opened=None,
    on_close=None,
):
    opened = time.monotonic() if opened is None else opened
    source = str(source)
    file = Path(source).is_file()
    local = not source.startswith("rtsp://")
    if local and not (file or source.startswith(("csi://", "/dev/video"))):
        raise ValueError("Expected an RTSP URL, file, V4L2 device or CSI sensor")
    # A replay may reuse a CSI or NVENC camera config. Its publisher always
    # uses the file codec, independent of live sensor and encoder settings.
    options = capture or {}
    media = describe(source, start, duration) if file else None
    direct = file and media["direct"]
    deadline = opened + media["seconds"] if file and media["seconds"] else None
    closed_at = None

    def signal_close(when):
        nonlocal closed_at
        closed_at = when
        # This is independent of the stop command and of the sealed recording.
        marker = job / "draining"
        marker.touch()
        stamp = time.time() - (time.monotonic() - when)
        os.utime(marker, (stamp, stamp))
        if on_close:
            on_close(when)

    if file:
        (job / "replay.json").write_text(json.dumps(media))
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
        if camera:
            stack.callback((job / "camera.jpg").unlink, missing_ok=True)
        receiver = spawn(
            receiver_command(
                url,
                job,
                local,
                c["segment_seconds"],
                continuous=direct,
                second_pts=media["second_pts"] if direct else None,
                camera=camera and (not local or gst or direct),
                rotation=media["rotation"] if direct else 0,
                follow=(capture or {}).get("follow_segments", False),
            )
        )
        if local:
            wait_listen(receiver, url)
            cmd = (
                file_publisher(
                    source,
                    url,
                    start,
                    duration,
                    low_memory=(capture or {}).get("low_memory", False),
                    direct_codec=media["codec"] if direct else None,
                )
                if file
                else command(source, c, job, synthetic, url=url)
            )
            if file and (capture or {}).get("accelerated"):
                i = cmd.index("-re")
                del cmd[i : i + 3]
            elif file and not supports_initial_burst():
                i = cmd.index("-readrate_initial_burst")
                del cmd[i : i + 2]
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
                if camera and not direct:
                    preview_publisher(cmd, job, duration)
                producer = spawn(cmd)
        else:
            producer = receiver
        while producer.poll() is None and not (job / "close").exists():
            if (
                deadline is not None
                and closed_at is None
                and time.monotonic() >= deadline
            ):
                signal_close(deadline)
            if os.getppid() == 1 and (job / "managed").exists():
                raise RuntimeError("capture service exited")
            if local and receiver.poll() is not None:
                break
            time.sleep(0.05)
        if closed_at is None:
            now = time.monotonic()
            # Never delay shutdown on an untrusted or incorrect container duration.
            signal_close(min(deadline, now) if deadline is not None else now)
        interrupted = (job / "close").exists()
        if producer.poll() is None and interrupted:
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
        info = inspect_clip(job, c, gst or source.startswith("/dev/video"))
        if file:
            info.update(
                replay=media,
                interrupted=interrupted,
                capture_seconds=time.monotonic() - opened,
                door_seconds=closed_at - opened,
            )
            (job / "recording.json").write_text(json.dumps(info, indent=2))
            if (
                direct
                and not interrupted
                and media["frames"]
                and int(media["frames"]) != int(info["nb_read_packets"])
            ):
                raise RuntimeError(
                    "RTSP replay packet count differs from source frame count"
                )
        (job / "closed").touch()
        log(DEV, f"Capture complete session={job.name}")
