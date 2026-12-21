import unittest
from inv.nodes.select import run


class Selection(unittest.TestCase):
    def test_reach(self):
        fs = [dict(time=i, blur=0, sharp=1, light=100, delta=0) for i in range(5)]
        d = dict(frames=fs, activity=[dict(time=2, kind="hands")])
        self.assertEqual([v["group"] for v in run(d, {})["views"]], [0, 0, 1, 1])
        fs[-1]["blur"] = 1
        self.assertFalse(run(d, {})["clear"])

    def test_stationary_partial_boxes(self):
        frames = [
            dict(time=t, delta=0, blur=0.1, sharp=30, light=120) for t in range(6)
        ]
        activity = [dict(time=t, kind="partial") for t in range(6)]
        frames[2]["delta"] = 0.2
        out = run(
            dict(frames=frames, activity=activity), {"partial_requires_motion": True}
        )
        self.assertTrue(out["clear"])
        self.assertEqual(
            [e["time"] for e in out["events"] if e["kind"] == "partial"], [2]
        )
        activity.append(dict(time=5, kind="hands"))
        self.assertFalse(
            run(
                dict(frames=frames, activity=activity),
                {"partial_requires_motion": True},
            )["clear"]
        )

    def test_detail_can_rescue_still_label_but_not_blur_or_reach(self):
        import cv2, numpy as np
        from inv.nodes.quality import edge_detail

        x = np.full((600, 400, 3), 240, np.uint8)
        for y in range(50, 600, 60):
            cv2.putText(
                x, "PRODUCT", (10, y), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 4
            )
        for img, clear in [(x, True), (cv2.GaussianBlur(x, (19, 19), 4), False)]:
            edge, acutance = edge_detail(img)
            frames = [
                dict(
                    time=i,
                    delta=0,
                    blur=0.95,
                    light=125,
                    sharp=1,
                    edge=edge,
                    acutance=acutance,
                )
                for i in range(2)
            ]
            self.assertEqual(run(dict(frames=frames, activity=[]), {})["clear"], clear)
            self.assertFalse(
                run(dict(frames=frames, activity=[dict(time=1, kind="hands")]), {})[
                    "clear"
                ]
            )

    def test_motion_filter_is_lossless_and_respects_replacements(self):
        from inv.pipeline import interaction_frames

        frames = [dict(time=i) for i in range(5)]
        measured = [
            dict(f, delta=0.2 if f["time"] == 2 else 0.0, sharp=1, light=80, blur=0)
            for f in frames
        ]
        cfg = dict(settings=dict(partial_requires_motion=True))

        def result(selected):
            return run(
                dict(
                    frames=measured,
                    activity=[dict(x, kind="partial") for x in selected],
                ),
                cfg["settings"],
            )

        reduced = interaction_frames("arms", frames, measured, cfg)
        self.assertEqual(len(reduced), 1)
        self.assertEqual(result(reduced), result(frames))
        for k in ("hands", "pose"):
            self.assertEqual(interaction_frames(k, frames, measured, cfg), frames)
        for k in ("arms", "select"):
            cfg["nodes"] = {k: dict(command=["other"])}
            self.assertEqual(interaction_frames("arms", frames, measured, cfg), frames)
