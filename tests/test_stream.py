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
