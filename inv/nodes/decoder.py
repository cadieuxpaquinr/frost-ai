"""Session-scoped decoding for adaptive sampling of RTSP segments."""

import av
from av.codec.hwaccel import HWAccel

from inv.log import DEV, RELEASE, log


class Decoder:
    def __init__(self, mode="cpu"):
        self.mode = mode
        self.rotation = 0
        self.context = self.signature = None
        self.backend = "cpu"
        self.fallback = None
        self.prober = self.scores = self.probe_start = None

    def hardware(self, source, stream):
        if not hasattr(HWAccel, "is_hw_owned"):
            raise RuntimeError("NVDEC requires the updated x64 PyAV dependency")
        codec = stream.codec_context
        signature = codec.name, codec.width, codec.height, codec.extradata
        if self.context is None or signature != self.signature:
            self.context = None
            context = av.CodecContext.create(
                codec.name,
                "r",
                hwaccel=HWAccel(
                    "cuda", allow_software_fallback=False, is_hw_owned=True
                ),
            )
            if not context.is_hwaccel:
                raise RuntimeError(f"No NVDEC support for {codec.name}")
            context.width, context.height = codec.width, codec.height
            context.extradata = codec.extradata
            self.context, self.signature = context, signature
        else:
            # The CPU path opens each independently muxed segment from scratch.
            # Keep the CUDA context but discard references and reset EOF.
            self.context.flush_buffers()
        for packet in source.demux(stream):
            yield from self.context.decode(packet)

    def frames(self, path, source, stream):
        if self.mode == "cpu" or self.fallback:
            yield from source.decode(stream)
            return
        emitted = 0
        try:
            for frame in self.hardware(source, stream):
                if frame.format.name != "cuda":
                    raise RuntimeError("Expected a CUDA surface")
                if self.backend != "nvdec":
                    log(
                        DEV,
                        f"NVDEC active: {stream.codec_context.name} -> {frame.format.name}",
                    )
                    self.backend = "nvdec"
                emitted += 1
                yield frame
            if not emitted:
                raise RuntimeError("NVDEC returned no frames")
        except (
            av.FFmpegError,
            RuntimeError,
            NotImplementedError,
            ValueError,
            OSError,
        ) as exc:
            self.context = None
            if self.mode == "nvdec":
                raise RuntimeError(f"NVDEC required but failed: {exc}") from exc
            self.fallback = str(exc) or type(exc).__name__
            self.backend = "cpu"
            log(
                RELEASE,
                f"WARNING: NVDEC failed, using CPU for this session: {self.fallback}",
            )
            # Restart only this segment and skip the already delivered prefix.
            from inv.nodes.growing import open_segment

            with open_segment(path) as retry:
                cpu = retry.streams.video[0]
                cpu.codec_context.thread_count = stream.codec_context.thread_count
                cpu.codec_context.thread_type = stream.codec_context.thread_type
                for index, frame in enumerate(retry.decode(cpu)):
                    if index >= emitted:
                        yield frame
