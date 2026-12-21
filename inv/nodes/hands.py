from functools import lru_cache
import cv2 as cv
from inv.nodes.interaction import scan


@lru_cache(maxsize=1)
def build():
    import mediapipe as mp

    vision = mp.tasks.vision
    m = vision.HandLandmarker.create_from_options(
        vision.HandLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(
                model_asset_path="weights/interaction/hand_landmarker.task"
            ),
            num_hands=4,
        )
    )

    def run(x):
        pred = m.detect(
            mp.Image(
                image_format=mp.ImageFormat.SRGB, data=cv.cvtColor(x, cv.COLOR_BGR2RGB)
            )
        )
        return [
            [[p.x * x.shape[1], p.y * x.shape[0]] for p in hand]
            for hand in pred.hand_landmarks
        ]

    return run


def run(d, c):
    return scan(d, c, "hands", build())
