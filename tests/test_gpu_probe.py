"""The sampler must remain usable without a CUDA driver or NVRTC."""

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
            frame.sw_format.name = "p010le"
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
