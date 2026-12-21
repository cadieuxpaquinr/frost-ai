from pathlib import Path
import json, tempfile, threading, unittest
from unittest.mock import patch
import numpy as np
from inv.nodes.visual import run


class Visual(unittest.TestCase):
    def test_concurrent_pairs_and_barcode_bypass(self):
        gate = threading.Barrier(2)

        def enc(img):
            gate.wait(timeout=3)
            return np.eye(2)[img[0, 0, 0]]

        with tempfile.TemporaryDirectory() as t:
            np.savez(
                Path(t) / "L-fp16.npz",
                codes=["a", "b"],
                gallery=np.eye(2),
                metadata=json.dumps({"a": ["a"], "b": ["b"]}),
            )
            data = dict(
                tracks=[dict(views=[dict(crop=k)]) for k in ["0", "skip", "1"]],
                codes=[[], ["b"], []],
            )
            cfg = dict(gallery=t, triton=dict(slots=dict(visual=2), queue_depth=1))
            with (
                patch("inv.nodes.visual.remote_encoder", return_value=enc),
                patch(
                    "inv.nodes.visual.cv.imread",
                    side_effect=lambda k: np.full((20, 20, 3), int(k)),
                ),
            ):
                matches = run(data, cfg)["matches"]
            self.assertEqual([m[0]["code"] for m in matches], ["a", "b", "b"])
            self.assertIsNone(matches[1][0]["score"])

    def test_cache_reload_and_bypass(self):
        from inv.nodes.visual import catalog

        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / "L-fp16.npz"

            def replace(code):
                tmp = path.with_name("new.npz")
                np.savez(
                    tmp,
                    codes=[code],
                    gallery=np.eye(1),
                    metadata=json.dumps({code: [code]}),
                )
                tmp.replace(path)

            replace("a")
            cfg = dict(gallery=t)
            bank = catalog(cfg)
            self.assertIs(catalog(cfg), bank)
            self.assertIsNot(catalog(dict(cfg, catalog_cache=False)), bank)
            replace("b")
            self.assertEqual(catalog(cfg)[0], ["b"])
            path.unlink()
            with self.assertRaises(FileNotFoundError):
                catalog(cfg)

    def test_history_barcode_precedes_gallery(self):
        cfg = dict(sku_history={"a": ["brand", "product", "100 g"]})
        data = dict(tracks=[{}], codes=[["a"]])
        with patch(
            "inv.nodes.visual.catalog",
            return_value=([], None, {"a": ["other"], "b": ["new"]}),
        ) as load:
            self.assertEqual(run(data, cfg)["matches"][0][0]["meta"][0], "brand")
            load.assert_not_called()
            self.assertEqual(
                run(data, dict(cfg, inventory_barcode_first=False))["matches"][0][0][
                    "meta"
                ][0],
                "other",
            )
            data["codes"] = [["b"]]
            self.assertEqual(run(data, cfg)["matches"][0][0]["meta"][0], "new")

    def test_mixed_batch_keeps_distinct_global_candidates(self):
        # Two references for "a" should only consume one shortlist position.
        bank = (
            ["a", "a", "b", "c"],
            np.array([[1.0], [0.95], [0.9], [0.8]]),
            {k: [k, "", ""] for k in "abc"},
        )
        cfg = dict(
            sku_history={"old": ["old", "", ""]},
            catalog_top_k=2,
            precision="fp32",
            device="cpu",
            gallery="unused",
        )
        data = dict(
            tracks=[dict(views=[dict(crop="image")]) for _ in range(4)],
            codes=[["old"], [], ["old", "a"], ["c"]],
        )
        with (
            patch("inv.nodes.visual.catalog", return_value=bank) as load,
            patch("inv.nodes.visual.build", return_value=lambda im: np.ones(1)),
            patch(
                "inv.nodes.visual.cv.imread", return_value=np.zeros((20, 20, 3))
            ) as read,
        ):
            matches = run(data, cfg)["matches"]
        load.assert_called_once()
        self.assertEqual(read.call_count, 2)
        self.assertEqual(
            [[m["code"] for m in row] for row in matches],
            [["old"], ["a", "b"], ["a", "b"], ["c"]],
        )

    def test_stationary_one_interval_reuse_and_refresh(self):
        from inv.nodes.visual import recent

        recent.cache_clear()
        cfg = dict(spatial_tracking=True, tracking_pass="one", device="cpu")
        bank = (["a", "b"], np.eye(2), {"a": ["A"], "b": ["B"]})

        def step(group):
            tr = dict(
                views=[dict(crop="image")],
                label="jar",
                box=[0, 0, 20, 20],
                sig=[1, 2],
                count=2,
                group=group,
            )
            return run(dict(tracks=[tr], codes=[[]]), cfg)["matches"][0][0]

        with (
            patch("inv.nodes.visual.catalog", return_value=bank),
            patch(
                "inv.nodes.visual.build", return_value=lambda im: np.array([1.0, 0.0])
            ),
            patch(
                "inv.nodes.visual.cv.imread", return_value=np.zeros((20, 20, 3))
            ) as read,
        ):
            step(0)
            self.assertTrue(step(1)["reused_embedding"])
            self.assertNotIn("reused_embedding", step(2))
            cfg["tracking_pass"] = "two"
            self.assertNotIn("reused_embedding", step(3))
            self.assertEqual(read.call_count, 3)
