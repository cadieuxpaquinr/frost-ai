"""The sampler must remain usable without a CUDA driver or NVRTC."""

import os

from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

import av
import numpy as np

from inv.nodes.adaptive import measure, prepare, sample_steps
from inv.nodes.decoder import Decoder
from inv.nodes.gpu_probe import Prober


def surface():
    return SimpleNamespace(
        format=SimpleNamespace(name="cuda"),
        sw_format=SimpleNamespace(name="nv12"),
        width=2160,
        height=3840,
    )


class GpuProbeTests(unittest.TestCase):
    def test_ineligible_formats_do_not_initialize_cuda(self):
        prober = Prober()
        decoder = Decoder()
        with patch("inv.nodes.gpu_probe.Quality") as kernel:
            self.assertIsNone(prober.evaluate(av.VideoFrame(64, 64), decoder))
            frame = surface()
            frame.width = 1080
            self.assertIsNone(prober.evaluate(frame, decoder))
            frame = surface()
            frame.sw_format.name = "yuv444p"
            self.assertIsNone(prober.evaluate(frame, decoder))
            kernel.assert_not_called()

    def test_kernel_failure_falls_back_once_and_clears_scores(self):
        decoder = Decoder("nvdec")
        decoder.prober = Prober()
        decoder.scores = object()
        with (
            patch(
                "inv.nodes.gpu_probe.Quality", side_effect=OSError("no driver")
            ) as kernel,
            patch("inv.nodes.adaptive.download", return_value="host"),
        ):
            for _ in range(2):
                self.assertEqual(prepare(surface(), decoder), "host")
                self.assertIsNone(decoder.scores)
            kernel.assert_called_once()

    def test_rebuild_after_decoder_replacement(self):
        decoder = Decoder("nvdec")
        prober = Prober()
        with patch("inv.nodes.gpu_probe.Quality") as kernel:
            kernel.return_value.owner = decoder.context
            for _ in range(2):
                prober.evaluate(surface(), decoder)
            self.assertEqual(kernel.call_count, 1)
            decoder.context = object()
            prober.evaluate(surface(), decoder)
            kernel.return_value.close.assert_called_once()
            self.assertEqual(kernel.call_count, 2)

    def test_selection_downloads_only_winners(self):
        rng = np.random.default_rng(10)
        sharp = rng.integers(32, 224, (128, 160), dtype=np.uint8)
        clip = [sharp] * 12 + [np.zeros_like(sharp)]
        frames = [av.VideoFrame.from_ndarray(x, format="gray") for x in clip]
        cfg = {"spatial_tracking": True}
        decoder = Decoder("nvdec")

        def stream(*args):
            for i, x in enumerate(clip):
                small, edge, detail, _, _ = measure(frames[i], cfg)
                decoder.scores = (x, small, edge, detail)
                yield i / 12, frames[i]

        with (
            tempfile.TemporaryDirectory() as folder,
            patch("inv.nodes.adaptive.probes", stream),
            patch("inv.nodes.adaptive.download", side_effect=lambda x: x) as download,
        ):
            result = next(sample_steps([], Path(folder), cfg, decoder))
            self.assertEqual(result["probes"], len(clip))
            self.assertEqual(result["rejected"], 1)
            self.assertTrue(result["frames"][-1]["unclear_end"])
            self.assertEqual(download.call_count, len(result["frames"]))
            self.assertLess(download.call_count, len(clip))
            self.assertEqual(len(result["timeline"]), len(clip))

    def test_gpu_timing_starts_after_decode_and_includes_kernel_work(self):
        from inv import telemetry
        from inv.dashboard import Timeline
        from unittest.mock import Mock

        decoder = Decoder("nvdec")
        decoder.prober = Mock()
        gray = np.ones((32, 32), dtype=np.uint8)
        decoder.prober.evaluate.return_value = (gray, gray, 0, 0)
        frame = surface()
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(telemetry, "folder", Path(d)),
        ):
            telemetry.emit(
                "init", stages={"decode": 1, "probe": 1}, reader="cpu", total=1
            )
            with telemetry.decode_batch() as batch:
                batch["frames"] = 1
                prepare(frame, decoder, batch)
                batch["last"] = gray
            measure(frame, {}, scores=decoder.scores, started=decoder.probe_start)
            timeline = Timeline(Path(d))
            probe = timeline.status(2, True)["stages"]["probe"]
            self.assertEqual(probe["slots"][0]["backend"], "cuda")
            decode, check = timeline.trace.spans
            self.assertEqual(decode["end"], check["start"])
            self.assertGreater(check["end"], check["start"])

    @unittest.skipUnless(
        os.getenv("FROST_TEST_NVDEC") == "1", "requires CUDA and NVDEC"
    )
    def test_native_nvdec_against_opencv(self):
        import subprocess
        from contextlib import closing
        import cv2 as cv
        from inv.nodes.adaptive import download

        decoder = Decoder("nvdec")
        with tempfile.TemporaryDirectory() as d, closing(Prober()) as gpu:
            for geometry in ("3840x2160", "2160x3840"):
                source = str(Path(d) / (geometry + ".mkv"))
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        f"testsrc2=size={geometry}:rate=30",
                        "-frames:v",
                        "4",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "ultrafast",
                        source,
                    ],
                    check=True,
                )
                with av.open(source) as container:
                    frames = 0
                    for frame in decoder.hardware(
                        container, container.streams.video[0]
                    ):
                        frames += 1
                        resized, small, edge, detail = gpu.evaluate(frame, decoder)
                        cpu = download(frame)
                        y = cpu.to_ndarray(format="nv12")[: frame.height]
                        expected = cv.resize(
                            y, None, fx=1 / 6, fy=1 / 6, interpolation=cv.INTER_AREA
                        )
                        reference = measure(cpu, {})
                        self.assertTrue(np.array_equal(resized, expected))
                        self.assertTrue(np.array_equal(small, reference[0]))
                        np.testing.assert_allclose(
                            [edge, detail], reference[1:3], rtol=1e-5
                        )
                        self.assertEqual(
                            measure(frame, {}, scores=(resized, small, edge, detail))[
                                -1
                            ],
                            reference[-1],
                        )
                    self.assertEqual(frames, 4)

    @unittest.skipUnless(
        os.getenv("FROST_TEST_NVDEC") == "1", "requires CUDA and NVDEC"
    )
    def test_rotated_ten_bit_probe_matches_high_byte(self):
        import subprocess
        from contextlib import closing
        import cv2 as cv

        decoder = Decoder("nvdec")
        decoder.rotation = 270
        with tempfile.TemporaryDirectory() as d, closing(Prober()) as gpu:
            source = str(Path(d) / "phone.mkv")
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=3840x2160:rate=60",
                    "-frames:v",
                    "2",
                    "-pix_fmt",
                    "yuv420p10le",
                    "-c:v",
                    "libx265",
                    "-preset",
                    "ultrafast",
                    "-x265-params",
                    "pools=2:log-level=error",
                    source,
                ],
                check=True,
            )
            with av.open(source) as container:
                frames = 0
                for frame in decoder.hardware(container, container.streams.video[0]):
                    frames += 1
                    self.assertEqual(frame.sw_format.name, "p010le")
                    a, small, edge, detail = gpu.evaluate(frame, decoder)
                    plane = frame.reformat(format="p010le").planes[0]
                    y = np.frombuffer(
                        plane, np.uint8, count=frame.height * plane.line_size
                    ).reshape(frame.height, plane.line_size)[:, 1 : frame.width * 2 : 2]
                    np.testing.assert_array_equal(
                        a, cv.resize(y, (640, 360), interpolation=cv.INTER_AREA)
                    )
                    np.testing.assert_array_equal(small, cv.resize(y, (120, 200)))
                    motion = measure(
                        frame, {}, scores=(a, small, edge, detail), angle=270
                    )[0]
                    np.testing.assert_array_equal(
                        motion, cv.rotate(small, cv.ROTATE_90_CLOCKWISE)
                    )
                self.assertEqual(frames, 2)
