#!/bin/bash
# Run with local gallery and optional real footage. No cloud resources required.
set -euo pipefail
docker build -f deploy/azure/Dockerfile -t frost-local:check .
args=()
if [[ ${FROST_TEST_VIDEOS:-0} == 1 ]]; then
  args+=(-v "$PWD/photos/custom:/app/photos/custom:ro")
fi
docker run --rm --network none --cap-drop ALL \
  -v "$PWD/tests/aks_smoke.py:/app/smoke.py:ro" \
  -v "$PWD/state/fridge/index:/app/gallery:ro" \
  "${args[@]}" -e FROST_GALLERY=/app/gallery \
  -e FROST_PROFILE="${FROST_PROFILE:-cheap}" \
  -e FROST_REPLAY_MODE="${FROST_REPLAY_MODE:-accelerated}" \
  --entrypoint .venv/bin/python frost-local:check smoke.py
