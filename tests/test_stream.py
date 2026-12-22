from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from inv.stream import Evidence, enabled
from inv.pipeline import consume


class StreamTests(TestCase):
    def test_append_and_replace(self):
        r = Mock(cfg={"settings": {"triton": True}})
        r.recognize.side_effect = lambda views, **kw: [
            dict(group=v["group"], path=v["path"]) for v in views
        ]
        state = Evidence()
        views = [dict(group=0, path="one"), dict(group=0, path="two")]
        state.recognize(r, dict(views=views), False)
        views.append(dict(group=1, path="three"))
        state.recognize(r, dict(views=views), False)
        self.assertEqual(r.recognize.call_args.args[0], [views[2]])
        views[2] = dict(group=1, path="four")
        items, _ = state.recognize(r, dict(views=views), True)
        self.assertEqual([v["path"] for v in items], ["one", "two", "four"])
        self.assertEqual([v["id"] for v in items], [0, 1, 2])

    def test_only_sealed_segments_and_one_final(self):
        with TemporaryDirectory() as d:
            job = Path(d)
            for i in range(2):
                (job / f"{i}.mkv").touch()
            (job / "job.json").write_text('{"live":true}')
            seen = []

            def sample(k, files, final, **kwargs):
                seen.append(([Path(f).name for f in files], final))
                (job / "closed").touch()
                return {"frames": []}

            with (
                patch("inv.stream.Runtime.call", side_effect=sample),
                patch("inv.pipeline.analyze"),
            ):
                consume({"settings": {}}, job, job, Mock())
            self.assertEqual(seen, [(["0.mkv"], False), (["1.mkv"], True)])
            self.assertTrue((job / "done").exists())
            self.assertFalse(list(job.glob("*.mkv")))

    def test_failed_capture_cannot_commit(self):
        with TemporaryDirectory() as d:
            job = Path(d)
            (job / "failed").touch()
            with self.assertRaises(RuntimeError):
                consume({"settings": {}}, job, job, Mock())
            self.assertFalse((job / "done").exists())

    def test_whole_session_compatibility(self):
        self.assertFalse(enabled({"settings": {"incremental": False}}))
        self.assertFalse(
            enabled({"settings": {}, "nodes": {"sample": {"command": ["custom"]}}})
        )

    def test_sampler_runs_ahead_of_downstream_work(self):
        from inv.stream import batches
        from threading import Event

        with TemporaryDirectory() as d:
            job = Path(d)
            for i in range(2):
                (job / f"{i}.mkv").touch()
            ready = Event()

            def sample(k, files, cursor, **opts):
                if cursor == 1:
                    ready.set()
                return cursor

            with patch("inv.stream.Runtime.call", side_effect=sample):
                stream = batches({"settings": {}}, job, job)
                try:
                    self.assertEqual(next(stream), (False, 0))
                    (job / "closed").touch()
                    self.assertTrue(ready.wait(3))
                    self.assertEqual(next(stream), (True, 1))
                finally:
                    stream.close()

    def test_continuous_selection_advances_while_first_publish_waits(self):
        from threading import Event
        from inv.pipeline import continuous
        from inv.runtime import Runtime

        ready = Event()
        order = []
        cfg = {"settings": {"triton": {"queue_depth": 1}}}

        def schedule(r, report, folder, final):
            if final:
                ready.set()
            return report

        def publish(*args):
            self.assertTrue(ready.wait(3))
            order.append(args[-1])

        with (
            TemporaryDirectory() as d,
            patch("inv.stream.Continuous.schedule", side_effect=schedule),
            patch("inv.pipeline.analyze", side_effect=publish),
            patch("inv.pipeline.process", side_effect=publish),
        ):
            root = Path(d)
            runtime = Runtime(cfg, root)
            runtime.begin("a")
            try:
                continuous(cfg, root, root, runtime, [(False, 1), (True, 2)])
                self.assertEqual(order, [1, 2])
            finally:
                runtime.close()

    def test_failed_pending_evidence_blocks_final_commit(self):
        from inv.pipeline import continuous
        from inv.runtime import Runtime

        cfg = {"settings": {"triton": {"queue_depth": 1}}}
        with (
            TemporaryDirectory() as d,
            patch("inv.stream.Continuous.schedule"),
            patch("inv.pipeline.analyze", side_effect=ValueError("failed branch")),
            patch("inv.pipeline.process") as commit,
        ):
            root = Path(d)
            runtime = Runtime(cfg, root)
            runtime.begin("a")
            try:
                with self.assertRaisesRegex(ValueError, "failed branch"):
                    continuous(cfg, root, root, runtime, [(False, 1), (True, 2)])
                commit.assert_not_called()
            finally:
                runtime.close()

    def test_prepare_writer_respects_disabled_and_external_nodes(self):
        from inv.pipeline import prepare_writer

        writer = Mock()
        writer.cfg = {
            "settings": {"spatial_tracking": True, "optical_flow": False},
            "nodes": {"store": {"command": ["external"]}},
        }
        prepare_writer(writer)
        self.assertEqual(
            [call.args[0] for call in writer.start.call_args_list],
            ["consolidate", "reconcile", "spatial"],
        )

    def test_follow_preserves_completion_for_last_frame_cache(self):
        from inv.stream import batches

        cfg = {"settings": {"sampling": "adaptive", "follow_segments": True}}
        with TemporaryDirectory() as d:
            root = Path(d)
            (root / "0000000.mkv").touch()
            frame = {"path": "closing.jpg", "time": 1}
            with patch(
                "inv.stream.Runtime.call",
                return_value=dict(frames=[frame], complete=True),
            ):
                ((final, report),) = list(batches(cfg, root, root))
            self.assertTrue(final)
            r = Mock(cfg=cfg)
            responses = {
                "quality": {"frames": [frame]},
                "hands": {"activity": []},
                "select": {},
            }
            cfg["settings"].update(arms=False, pose=False)
            r.call.side_effect = lambda k, **kw: responses[k]
            state = Evidence()
            state.report = report
            state.advance(r, None, root)
            r.call.assert_any_call("hands", frames=[frame], cache_last=True)
