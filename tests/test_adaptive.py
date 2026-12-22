import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import av
import cv2 as cv
import numpy as np

from inv.nodes.sample import run as sample
from inv.nodes.quality import run as quality
from inv.nodes.select import run as select


class Adaptive(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)
        self.sharp = np.random.default_rng(19).integers(
            32, 224, (128, 160), dtype=np.uint8
        )
        self.blurred = cv.GaussianBlur(self.sharp, (21, 21), 5)
        self.cfg = dict(sampling="adaptive", magika=False)

    def process(self, images):
        stream = [
            (i / 12, av.VideoFrame.from_ndarray(x, format="gray"))
            for i, x in enumerate(images)
        ]
        with patch("inv.nodes.adaptive.probes", return_value=stream):
            report = sample(dict(files=["test"], folder=self.dir.name), self.cfg)
        frames = quality(report, self.cfg)["frames"]
        return report, select(dict(frames=frames, activity=[]), self.cfg)

    def test_probe_dashboard(self):
        from inv import telemetry
        from inv.dashboard import Timeline
        from inv.dev_run import stages
        from inv.profiles import load

        cfg = load("triton")["settings"]
        rows = stages(cfg)
        self.assertEqual(list(rows)[:4], ["decode", "probe", "sample", "hands"])
        self.assertNotIn("probe", stages(dict(cfg, sampling="fixed")))
        with patch.object(telemetry, "folder", self.path):
            telemetry.emit("init", stages=rows, total=1, reader="cpu")
            report, _ = self.process([self.sharp, self.blurred, self.sharp * 0])
        row = Timeline(self.path).status(4, True)["stages"]["probe"]
        self.assertEqual(report["rejected"], 2)
        self.assertEqual(row["verdicts"], {"pass": 1, "blur": 1, "light": 1})
        self.assertEqual(row["count"], report["probes"])
        self.assertEqual(row["waiting"], 0)
        slot = row["slots"][0]
        self.assertFalse(slot["busy"])
        self.assertEqual(slot["verdict"], "light")
        self.assertTrue((self.path / (slot["image"] + ".jpg")).is_file())

    def test_decode_and_sample_telemetry(self):
        from inv import telemetry
        from inv.dashboard import Timeline
        from inv.dev_run import stages

        source = self.path / "clip.avi"
        writer = cv.VideoWriter(
            str(source), cv.VideoWriter_fourcc(*"MJPG"), 30, (160, 128)
        )
        for _ in range(31):
            writer.write(cv.cvtColor(self.sharp, cv.COLOR_GRAY2BGR))
        writer.release()
        for mode in ("fixed", "adaptive"):
            cfg = dict(self.cfg, sampling=mode)
            folder = self.path / mode
            folder.mkdir()
            data = dict(files=[str(source)], folder=str(folder))
            expected = sample(data, cfg)
            with patch.object(telemetry, "folder", folder):
                telemetry.emit("init", stages=stages(cfg), total=1, reader="cpu")
                self.assertEqual(sample(data, cfg), expected)
            timeline = Timeline(folder)
            rows = timeline.status(4, True)["stages"]
            self.assertEqual(rows["decode"]["frames"], 31)
            self.assertEqual(rows["sample"]["count"], len(expected["frames"]))
            for stage in ("decode", "sample"):
                row = rows[stage]
                self.assertGreater(row["work_ms"], 0)
                self.assertFalse(row["slots"][0]["busy"])
                spans = [r for r in timeline.trace.spans if r["stage"] == stage]
                self.assertEqual(len(spans), row["count"])
                self.assertTrue(
                    (folder / (row["slots"][0]["image"] + ".jpg")).is_file()
                )
                self.assertTrue(all(r["end"] >= r["start"] for r in spans))
            spans = timeline.trace.spans
            self.assertTrue(
                all(a["end"] <= b["start"] for a, b in zip(spans, spans[1:]))
            )

    def test_no_decoder_fallback_in_strict_mode(self):
        from inv.nodes.decoder import Decoder

        decoder = Decoder("nvdec")
        with patch.object(decoder, "hardware", side_effect=RuntimeError("unavailable")):
            with self.assertRaisesRegex(RuntimeError, "NVDEC required"):
                list(decoder.frames(None, None, None))

    def test_decoder_fallback_preserves_frame_order(self):
        from types import SimpleNamespace
        from inv.nodes.decoder import Decoder

        src = self.path / "clip.avi"
        writer = cv.VideoWriter(
            str(src), cv.VideoWriter_fourcc(*"MJPG"), 12, (160, 128)
        )
        for j in range(6):
            writer.write(np.full((128, 160, 3), j * 30, np.uint8))
        writer.release()

        def interrupted(*args):
            yield SimpleNamespace(format=SimpleNamespace(name="cuda"), pts=0)
            raise RuntimeError("device lost")

        decoder = Decoder("auto")
        with (
            av.open(str(src)) as source,
            patch.object(decoder, "hardware", interrupted),
        ):
            result = list(decoder.frames(str(src), source, source.streams.video[0]))
        self.assertEqual([x.pts for x in result], list(range(6)))
        self.assertEqual(decoder.backend, "cpu")
        self.assertEqual(decoder.fallback, "device lost")

    def test_blurry_frames_never_written(self):
        report, result = self.process([self.blurred] * 10)
        self.assertEqual(report["rejected"], 10)
        self.assertEqual(list(self.path.iterdir()), [])
        self.assertFalse(result["clear"])

    def test_motion_and_blurred_tail(self):
        report, result = self.process(
            [self.sharp] * 12
            + [self.blurred] * 4
            + [255 - self.sharp] * 12
            + [self.blurred]
        )
        self.assertEqual(report["rejected"], 5)
        self.assertEqual({v["group"] for v in result["views"]}, {0, 1})
        self.assertFalse(result["clear"])
        self.assertTrue(any(e["kind"] == "motion" for e in result["events"]))

    def test_prefers_sharper_opening_frame(self):
        mild = cv.GaussianBlur(self.sharp, (3, 3), 0.55)
        self.cfg["stable_delta"] = 1
        report, result = self.process([mild] + [self.sharp] * 24)
        self.assertEqual(report["rejected"], 0)
        self.assertEqual(result["views"][0]["time"], 1 / 12)
        self.assertTrue(result["views"][0]["opening"])
        self.assertTrue(result["clear"])

    def test_segments_and_short_reach_between_4hz_samples(self):
        files = []
        for i in range(2):
            file = str(self.path / f"{i}.avi")
            writer = cv.VideoWriter(
                file, cv.VideoWriter_fourcc(*"MJPG"), 60, (160, 128)
            )
            for j in range(60):
                x = 255 - self.sharp if i == 0 and 34 <= j <= 39 else self.sharp
                writer.write(cv.cvtColor(x, cv.COLOR_GRAY2BGR))
            writer.release()
            files.append(file)
        report = sample(dict(files=files, folder=self.dir.name), self.cfg)
        self.assertLess(len(report["frames"]), 10)
        frames = quality(report, self.cfg)["frames"]
        result = select(dict(frames=frames, activity=[]), self.cfg)
        self.assertTrue(result["clear"])
        self.assertTrue(any(e["kind"] == "motion" for e in result["events"]))
        times = [v["time"] for v in frames]
        self.assertEqual(times, sorted(set(times)))
        self.assertGreater(times[-1], 1.7)

    def test_segmented_sampling_matches_batch(self):
        import copy

        files = []
        for i in range(3):
            file = str(self.path / f"s{i}.avi")
            writer = cv.VideoWriter(
                file, cv.VideoWriter_fourcc(*"MJPG"), 30, (160, 128)
            )
            for j in range(31):
                image = 255 - self.sharp if i == 1 and j > 12 else self.sharp
                writer.write(cv.cvtColor(image, cv.COLOR_GRAY2BGR))
            writer.release()
            files.append(file)
        for mode in ("fixed", "adaptive"):
            cfg = dict(self.cfg, sampling=mode, spatial_tracking=True)
            expected = sample(dict(files=files, folder=self.dir.name), cfg)
            if mode == "adaptive":
                actual = sample(
                    dict(files=files, folder=self.dir.name), dict(cfg, low_memory=True)
                )
                self.assertEqual(actual, expected)
            previous = []
            for i, file in enumerate(files):
                report = sample(
                    dict(files=[file], folder=self.dir.name, cursor=i, final=i == 2),
                    cfg,
                )
                self.assertEqual(report["frames"][: len(previous)], previous)
                previous = copy.deepcopy(report["frames"])
                self.assertTrue(previous)
            self.assertEqual(report, expected)

    def test_parallel_saves_preserve_order_and_finish_before_return(self):
        import threading
        from inv import telemetry
        from inv.dashboard import Timeline
        from inv.dev_run import stages

        self.cfg.update(sample_slots=2, stable_delta=1)
        barrier = threading.Barrier(2, timeout=5)
        saved = cv.imwrite

        def write(name, *args):
            if Path(name).name in ("000000.jpg", "000001.jpg"):
                barrier.wait()
            return saved(name, *args)

        with (
            patch.object(telemetry, "folder", self.path),
            patch("inv.nodes.adaptive.cv.imwrite", side_effect=write),
        ):
            telemetry.emit("init", stages=stages(self.cfg), total=1, reader="cpu")
            report, _ = self.process([self.sharp] * 13)
        frames = report["frames"]
        self.assertGreaterEqual(len(frames), 2)
        self.assertTrue(all(Path(f["path"]).is_file() for f in frames))
        times = [f["time"] for f in frames]
        self.assertEqual(times, sorted(times))
        status = Timeline(self.path).status(2, True)["stages"]["sample"]
        self.assertEqual(len(status["slots"]), 2)
        self.assertTrue(all(s and not s["busy"] for s in status["slots"]))
        self.assertEqual(status["count"], len(frames))

    def test_background_write_errors_propagate(self):
        self.cfg.update(sample_slots=1)
        with patch("inv.nodes.adaptive.cv.imwrite", return_value=False):
            with self.assertRaisesRegex(IOError, "frame write"):
                self.process([self.sharp] * 5)
