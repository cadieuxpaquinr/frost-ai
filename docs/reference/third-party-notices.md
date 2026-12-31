---
type: reference
title: "Third-party notices"
description: "Review licenses for code, dependencies, model weights and data."
---

# Third-party notices

The project's original source is licensed under [AGPL-3.0-only](../../LICENSE). Third-party materials retain their own terms. This inventory covers the source tree and principal external components. A binary, container or model bundle needs a separate review of the files it ships, including transitive dependencies.

## Materials in the repository

- [inv/nodes/blur.py](../../inv/nodes/blur.py) implements the frequency-assisted blur detector from [MagikaDocumentFromPixel](https://github.com/bradduy/MagikaDocumentFromPixel). See the [upstream MIT copyright and permission notice](../../LICENSES/MagikaDocumentFromPixel.txt).

## External software

The [main requirements](../../requirements/main.txt) and [hand tracking requirements](../../requirements/hands.txt) record packages installed separately.

| Component | Upstream licensing |
|---|---|
| [Ultralytics](https://www.ultralytics.com/license), ultralytics-platform and ultralytics-thop | AGPL-3.0 family under the open-source option. The pinned platform package specifies AGPL-3.0-only. |
| [PyTorch](https://github.com/pytorch/pytorch/blob/main/LICENSE), [TorchVision](https://github.com/pytorch/vision/blob/main/LICENSE) | BSD-3-Clause with additional component notices |
| [OpenCLIP](https://github.com/mlfoundations/open_clip), [ONNX Runtime](https://github.com/microsoft/onnxruntime), [bitsandbytes](https://github.com/bitsandbytes-foundation/bitsandbytes) | MIT |
| [Transformers](https://github.com/huggingface/transformers), [OpenCV](https://opencv.org/license/), [ZXing-C++](https://github.com/zxing-cpp/zxing-cpp), [MediaPipe](https://github.com/google-ai-edge/mediapipe), [RapidOCR](https://github.com/RapidAI/RapidOCR) | Apache-2.0 for the respective projects. Check bundled libraries separately. |
| [PyZMQ](https://github.com/zeromq/pyzmq), [NumPy](https://numpy.org/doc/stable/license.html) | BSD-3-Clause with separate terms for bundled libraries |
| [FFmpeg](https://ffmpeg.org/legal.html) | Build-dependent. The local executable reports GPL-2.0-or-later. |
| [NVIDIA CUDA](https://docs.nvidia.com/cuda/eula/index.html) and [cuDNN](https://docs.nvidia.com/deeplearning/cudnn/backend/latest/reference/eula.html) | NVIDIA license terms apply to the installed proprietary libraries. |

## Separately obtained model weights

Model weights are excluded from Git. Check the specific revision and its notices before redistributing a checkpoint.

- Apache-2.0 model cards include [Marqo L](https://huggingface.co/Marqo/marqo-ecommerce-embeddings-L), [Grounding DINO Tiny](https://huggingface.co/IDEA-Research/grounding-dino-tiny), [SAM 2.1 Small](https://huggingface.co/facebook/sam2.1-hiera-small).
- RapidOCR 3.10.1 identifies registered PP-OCRv5 and PP-OCRv6 models as Apache-2.0 and credits Baidu and the applicable PaddleOCR rights holders. See the package's `MODEL_LICENSES.md` for attribution and provenance.
- [MagikaDocumentFromPixel](https://huggingface.co/bradduy/MagikaDocumentFromPixel) lists MIT. See the [MediaPipe Hand Landmarker model documentation](https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker) for the separately downloaded task bundle.
- [YOLO11 pose](https://www.ultralytics.com/license) uses the AGPL-3.0 open-source terms.

## Data and images

Product information and reference images come from Open Food Facts contributors. The project uses the [Canada subset](https://huggingface.co/datasets/offCanada/openfoodfacts-canada) and downloads reference photos separately. See [Open Food Facts data terms](https://world.openfoodfacts.org/data) for the Open Database License (ODbL), Database Contents License and Creative Commons Attribution-ShareAlike image terms. Preserve applicable attribution and share-alike notices when sharing data or images. Private camera recordings, crops and local inventories are excluded from Git.
