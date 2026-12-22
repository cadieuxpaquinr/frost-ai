"""Run quality kernels in NVDEC's own CUDA context without importing torch."""

import ctypes as c
from contextlib import contextmanager
from functools import cache
from importlib.resources import files

import numpy as np

Ptr = c.c_void_p


def check(fn, *args):
    code = fn(*args)
    if code:
        raise RuntimeError(f"{fn.__name__} failed ({code})")


@cache
def compile_ptx():
    lib = c.CDLL(str(files("nvidia.cuda_nvrtc") / "lib" / "libnvrtc.so.12"))
    source = (files("inv.nodes") / "probe.cu").read_bytes()
    program = Ptr()
    check(lib.nvrtcCreateProgram, c.byref(program), source, b"probe.cu", 0, None, None)
    try:
        options = (c.c_char_p * 1)(b"--gpu-architecture=compute_75")
        check(lib.nvrtcCompileProgram, program, 1, options)
        size = c.c_size_t()
        check(lib.nvrtcGetPTXSize, program, c.byref(size))
        blob = c.create_string_buffer(size.value)
        check(lib.nvrtcGetPTX, program, blob)
        return blob
    finally:
        lib.nvrtcDestroyProgram(c.byref(program))


class Quality:
    def __init__(self, frame, owner):
        self.owner = owner  # Keep the FFmpeg decoder context alive until close.
        self.driver = api = c.CDLL("libcuda.so.1")
        self.context = Ptr()
        check(
            api.cuPointerGetAttribute,
            c.byref(self.context),
            1,
            Ptr(frame.planes[0].buffer_ptr),
        )
        self.module = Ptr()
        self.buffer = Ptr()
        self.resize = Ptr()
        self.moments = Ptr()
        self.width, self.height = frame.width, frame.height
        self.scale = max(frame.width, frame.height) // 640
        self.w, self.h = frame.width // self.scale, frame.height // self.scale
        self.count = self.w * self.h
        self.blocks = (self.count + 255) // 256
        self.size = self.count + 24000
        self.host = np.empty(self.size + self.blocks * 8 * 6 * 4, np.uint8)
        try:
            with self.current():
                check(api.cuModuleLoadData, c.byref(self.module), compile_ptx())
                check(
                    api.cuModuleGetFunction,
                    c.byref(self.resize),
                    self.module,
                    b"resize_luma",
                )
                check(
                    api.cuModuleGetFunction,
                    c.byref(self.moments),
                    self.module,
                    b"moments",
                )
                check(
                    api.cuMemAlloc_v2,
                    c.byref(self.buffer),
                    c.c_size_t(self.host.nbytes),
                )
        except Exception:
            self.close()
            raise

    @contextmanager
    def current(self):
        check(self.driver.cuCtxPushCurrent_v2, self.context)
        try:
            yield
        finally:
            check(self.driver.cuCtxPopCurrent_v2, c.byref(Ptr()))

    def close(self):
        with self.current():
            if self.buffer:
                self.driver.cuMemFree_v2(self.buffer)
                self.buffer = Ptr()
            if self.module:
                self.driver.cuModuleUnload(self.module)
                self.module = Ptr()

    def launch(self, fn, *args):
        params = (Ptr * len(args))(*(c.addressof(x) for x in args))
        check(
            self.driver.cuLaunchKernel,
            fn,
            self.blocks,
            1,
            1,
            256,
            1,
            1,
            0,
            None,
            params,
            None,
        )

    def read(self, frame, portrait):
        step = 2 if frame.sw_format.name == "p010le" else 1
        motion_w = 120 if portrait else 200
        plane = frame.planes[0]
        if (frame.width, frame.height) != (self.width, self.height) or (
            plane.line_size < self.width * step
            or plane.buffer_size < plane.line_size * self.height
            or not plane.buffer_ptr
        ):
            raise RuntimeError("NVDEC luma layout changed")
        with self.current():
            self.launch(
                self.resize,
                Ptr(plane.buffer_ptr + step - 1),
                c.c_int(plane.line_size),
                c.c_int(self.width),
                c.c_int(self.height),
                c.c_int(self.scale),
                c.c_int(step),
                c.c_int(motion_w),
                self.buffer,
            )
            self.launch(
                self.moments,
                self.buffer,
                c.c_int(self.w),
                c.c_int(self.h),
                Ptr(self.buffer.value + self.size),
            )
            check(
                self.driver.cuMemcpyDtoH_v2,
                Ptr(self.host.ctypes.data),
                self.buffer,
                c.c_size_t(self.host.nbytes),
            )
        a = self.host[: self.count].reshape(self.h, self.w)
        small = self.host[self.count : self.size].reshape(-1, motion_w).copy()
        stats = (
            self.host[self.size :]
            .view(np.int32)
            .reshape(-1, 6)
            .sum(axis=0, dtype=np.int64)
            / self.count
        )
        edge, dx, dy = stats[3:] - stats[:3] ** 2
        return a, small, float(edge), float(edge / (dx + dy + 1))


class Prober:
    def __init__(self):
        self.kernel = None
        self.failed = False

    def close(self):
        if self.kernel:
            kernel, self.kernel = self.kernel, None
            kernel.close()

    def evaluate(self, frame, decoder):
        from inv.log import log, DEV, RELEASE

        if (
            self.failed
            or frame.format.name != "cuda"
            or frame.sw_format.name not in ("nv12", "p010le")
            or (frame.width, frame.height) not in ((2160, 3840), (3840, 2160))
        ):
            return None
        try:
            if self.kernel is None or self.kernel.owner is not decoder.context:
                self.close()
                self.kernel = Quality(frame, decoder.context)
                log(DEV, "CUDA quality probes active on NVDEC surfaces")
            return self.kernel.read(frame, decoder.rotation % 180 != 0)
        except (OSError, RuntimeError, ImportError, AttributeError) as exc:
            self.failed = True
            log(RELEASE, f"WARNING: falling back to CPU quality checks: {exc}")
            return None
