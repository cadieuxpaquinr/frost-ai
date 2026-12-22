import unittest, tempfile, sys
from inv.runtime import Runtime, spec, check


class TestRuntime(unittest.TestCase):
    def test_original_visual_manifest_and_custom_dispatch(self):
        from inv.flow import parallel
        from inv.runtime import compatible

        original = spec("visual")
        original["input"]["properties"].pop("crops")
        original["input"]["properties"].pop("vectors")
        original["output"]["properties"].pop("vectors")
        self.assertTrue(compatible("visual", original))
        original["input"]["required"].remove("codes")
        self.assertFalse(compatible("visual", original))
        cfg = dict(settings=dict(triton={"queue_depth": 1}, parallel_crops=True),
                   nodes={"visual": {"command": ["custom"]}})
        self.assertFalse(parallel(cfg))

    def test_incompatible(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(ValueError):
                Runtime({"nodes": {"hands": {"contract": {"version": 2}}}}, t)

    def test_swap(self):
        with tempfile.TemporaryDirectory() as t:
            r = Runtime(
                dict(
                    camera="one",
                    storage="s",
                    nodes={
                        "arms": dict(command=[sys.executable, "tests/alternative.py"])
                    },
                ),
                t,
            )
            try:
                r.begin("s")
                for _ in range(2):
                    self.assertEqual(r.call("arms", frames=[]), {"activity": []})
            finally:
                r.close()

    def test_restart(self):
        with tempfile.TemporaryDirectory() as t:
            r = Runtime(
                dict(
                    camera="a",
                    storage="f",
                    nodes={
                        "arms": {
                            "command": [sys.executable, "tests/flaky.py", t + "/once"]
                        }
                    },
                ),
                t,
            )
            try:
                r.begin("a")
                self.assertEqual(r.call("arms", frames=[]), {"activity": []})
            finally:
                r.close()

    def test_warm_replacement_survives_sessions_and_restarts_on_exit(self):
        from pathlib import Path
        from inv.pipeline import session_runtime

        with tempfile.TemporaryDirectory() as t:
            cfg = dict(
                camera="a",
                storage="fridge",
                timeout=4,
                settings=dict(keep_warm=["detect"], preload=True),
                nodes=dict(detect=dict(command=[sys.executable, "tests/detector.py"])),
            )
            with session_runtime(cfg, Path(t)) as runtime:
                self.assertFalse(runtime.live)
                runtime.begin("one")
                self.assertEqual(runtime.call("detect", views=[]), {"objects": []})
                proc = runtime.live["detect"][0]
                runtime.begin("two")
                runtime.call("detect", views=[])
                self.assertIs(runtime.live["detect"][0], proc)
                proc.kill()
                proc.wait()
                runtime.begin("three")
                runtime.call("detect", views=[])
                replacement = runtime.live["detect"][0]
                self.assertNotEqual(proc.pid, replacement.pid)
            self.assertIsNotNone(replacement.poll())


class MemoryWorkers(unittest.TestCase):
    def test_worker_environment(self):
        import os
        from unittest.mock import patch

        for enabled, external in [(True, False), (True, True), (False, False)]:
            config = dict(settings=dict(low_memory=enabled))
            if external:
                config["nodes"] = dict(arms=dict(command=["custom"]))
            with tempfile.TemporaryDirectory() as folder, patch.dict(
                os.environ, {}, clear=True
            ), patch("inv.runtime.subprocess.Popen", side_effect=OSError) as spawn:
                runtime = Runtime(config, folder)
                try:
                    with self.assertRaises(OSError):
                        runtime.start("arms")
                    env = spawn.call_args.kwargs["env"]
                    self.assertEqual(
                        "MALLOC_MMAP_THRESHOLD_" in env, enabled and not external
                    )
                    self.assertNotIn("OPENCV_FOR_THREADS_NUM", env)
                finally:
                    runtime.close()


class PayloadValidation(unittest.TestCase):
    def test_nested_fields_and_original_errors(self):
        from inv.runtime import validator, stages
        from jsonschema import ValidationError

        for name in stages:
            for side in ("input", "output"):
                with self.assertRaises(ValidationError):
                    validator(name, side)({})
        validate = validator("select", "output")
        view = dict(path="a", time=0, width=12, height=10, group=0)
        data = dict(views=[view], events=[], clear=True)
        validate(data)
        view["width"] = True
        with self.assertRaises(ValidationError):
            validate(data)
