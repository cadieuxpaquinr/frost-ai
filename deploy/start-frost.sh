#!/usr/bin/env bash
set -euo pipefail
# Use the same YAML and environment precedence as the inventory client.
project=$(dirname "$(realpath "$0")")/..
cd "$project"
detect=$(.venv/bin/python -c 'from inv.triton import settings; print(settings()["models"]["detect"])')
[[ "$detect" != frost_marqo ]] || { echo "Detector must differ from Marqo" >&2; exit 1; }
cd "$HOME/nvidia"
mkdir -p run
exec 9>run/control.lock
flock 9
if [[ -f run/server.pid ]]; then
    read -r pid birth <run/server.pid
    if [[ /proc/$pid/exe -ef native/server/bin/tritonserver ]]; then
        echo "Already running as PID $pid" >&2
        exit 1
    fi
fi
if ss -Hltn 'sport = :18000' | grep -q .; then echo "Port 18000 in use" >&2; exit 1; fi
root=$PWD/native
server=$root/server
lib=$root/libs/usr
paths="/usr/lib/wsl/lib:$server/lib64:$server/backends/pytorch:$lib/local/cuda-13.2/targets/x86_64-linux/lib:$lib/lib/x86_64-linux-gnu:$lib/lib/x86_64-linux-gnu/nvshmem/13:$lib/lib/x86_64-linux-gnu/libcusparseLt/13:$lib/lib"
repo=$PWD/run/frost-models-$detect
mkdir -p "$repo"
for name in "$detect" frost_marqo; do
    model=$PWD/models/$name
    [[ -f "$model/config.pbtxt" && -f "$model/1/model.pt" ]] || {
        echo "Missing FROST model in $model" >&2
        exit 1
    }
    if [[ ! "$repo/$name" -ef "$model" ]]; then
        ln -sT "$model" "$repo/$name"
    fi
done
if [[ -n $(find "$repo" -mindepth 1 -maxdepth 1 ! -name "$detect" ! -name frost_marqo -print -quit) ]]; then
    echo "Unexpected entries in $repo" >&2
    exit 1
fi
trace=()
if [[ ${TRACE:-0} == 1 ]]; then trace=(--trace-config triton,file="$PWD/run/trace.json" --trace-config level=TIMESTAMPS --trace-config rate=1); fi
setsid env -u LD_PRELOAD -u PYTHONPATH MALLOC_ARENA_MAX=2 MALLOC_MMAP_THRESHOLD_=262144 LD_LIBRARY_PATH="$paths" CUDA_VISIBLE_DEVICES=0 \
  "$server/bin/tritonserver" "${trace[@]}" --model-repository="$(realpath "$repo")" \
  --backend-directory="$server/backends" --repoagent-directory="$server/repoagents" \
  --cache-directory="$server/caches" --http-address=127.0.0.1 --http-port=18000 \
  --pinned-memory-pool-byte-size=16777216 --cuda-memory-pool-byte-size=0:16777216 --allow-grpc=false --allow-metrics=false --exit-timeout-secs=5 \
  9>&- </dev/null >run/server.log 2>&1 &
pid=$!
echo "$pid $(awk '{print $22}' /proc/$pid/stat)" >run/server.pid
for i in {1..300}; do
    kill -0 "$pid" 2>/dev/null || break
    if curl --noproxy '*' -fs --max-time 1 http://127.0.0.1:18000/v2/health/ready; then
        echo "Triton ready at http://127.0.0.1:18000 (PID $pid)"
        exit 0
    fi
    sleep .2
done
tail -30 run/server.log >&2
kill -TERM "$pid" 2>/dev/null || true
exit 1
