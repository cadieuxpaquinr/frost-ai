import sys, cv2 as cv, json
from pathlib import Path

mode = sys.argv[1]
if mode == "hands":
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
elif mode == "pose":
    from ultralytics import YOLO

    m = YOLO("weights/interaction/yolo11s-pose.pt")

    def run(x):
        r = m.predict(x, device=0, verbose=False)[0]
        return r.keypoints.data[:, 5:11].cpu().tolist()
elif mode == "partial":
    from transformers import AutoProcessor, AutoModelForZeroShotObjectDetection
    import torch
    from PIL import Image

    torch.set_grad_enabled(False)
    proc = AutoProcessor.from_pretrained("weights/ground")
    m = (
        AutoModelForZeroShotObjectDetection.from_pretrained("weights/ground")
        .eval()
        .cuda()
    )

    def run(x):
        inp = proc(
            images=Image.fromarray(x[:, :, ::-1]),
            text="human hand. forearm. human arm.",
            return_tensors="pt",
        ).to("cuda")
        r = proc.post_process_grounded_object_detection(
            m(**inp), inp.input_ids, threshold=0.3, target_sizes=[x.shape[:2]]
        )[0]
        return list(zip(r["text_labels"], r["scores"].tolist(), r["boxes"].tolist()))
else:
    raise ValueError(mode)
for p in map(Path, sys.argv[2:]):
    cap = cv.VideoCapture(str(p))
    i = 0
    while True:
        ok, x = cap.read()
        if not ok:
            break
        print(
            json.dumps(dict(path=str(p), frame=i, mode=mode, detections=run(x))),
            flush=True,
        )
        i += 1
    cap.release()
