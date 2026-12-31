FROM python:3.12-slim-bookworm
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 libportaudio2 util-linux && rm -rf /var/lib/apt/lists/*
COPY requirements requirements
RUN pip install --no-cache-dir uv==0.9.18 && uv venv .venv && uv venv .hands && uv pip install --python .venv/bin/python --torch-backend cpu -r requirements/arm64-cpu.txt -r requirements/triton-http.txt && uv pip install --python .hands/bin/python -r requirements/hands.txt
RUN apt-get update && apt-get install -y --no-install-recommends libegl1 libgles2 && rm -rf /var/lib/apt/lists/*
COPY inv inv
COPY profiles profiles
COPY inventory inventory.yaml config.example.yaml pyproject.toml ./
COPY weights/interaction/hand_landmarker.task weights/interaction/
COPY weights/ocr/*small.onnx weights/ocr/
RUN mkdir -p state .local-profiles && chown 10001:10001 . state .local-profiles
ENV HOME=/app PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
ENTRYPOINT ["/app/inventory"]
