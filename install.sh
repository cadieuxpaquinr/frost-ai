#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
arch=$(uname -m)
[[ $(uname -s) == Linux ]] || { echo "Linux required" >&2; exit 1; }
profile=auto
if (( $# )); then
    [[ $# == 2 && $1 == --profile ]] || { echo "Usage: ./install.sh [--profile NAME]" >&2; exit 2; }
    profile=$2
fi
if [[ $profile == auto ]]; then
    profile=x86_64-cuda
    if [[ $arch == aarch64 ]]; then
        profile=arm64-cpu
        if [[ -e /etc/nv_tegra_release ]]; then profile=jetson; fi
    fi
fi
case "$arch/$profile" in
    x86_64/x86_64-cuda) lock=main ;;
    aarch64/arm64-cpu) lock=$profile ;;
    aarch64/jetson)
        grep -Eq 'R39 .*REVISION: 2([.,]|$)' /etc/nv_tegra_release &&
            grep -aq 'tegra234' /proc/device-tree/compatible ||
            { echo 'Expected Jetson Orin with JetPack 7.2.x' >&2; exit 1; }
        lock=jetson ;;
    *) echo "Incompatible profile $profile for $arch" >&2; exit 1 ;;
esac
for tool in uv curl ffmpeg ffprobe; do command -v "$tool" >/dev/null || { echo "Missing $tool" >&2; exit 1; }; done
for env in .venv .hands; do
    if [[ -e $env ]]; then
        "$env/bin/python" -c 'import sys,platform; assert sys.version_info[:2]==(3,12) and platform.machine()==sys.argv[1]' "$arch"
        if [[ $env == .venv ]]; then
            if [[ -e $env/.profile-frost ]]; then
                [[ $(cat "$env/.profile-frost") == "$profile" ]] || { echo 'Use a fresh checkout to change profiles' >&2; exit 1; }
            elif [[ $arch == aarch64 && -n $(uv pip freeze --python "$env/bin/python") ]]; then
                echo "Unmanaged ARM environment. Use a fresh checkout." >&2; exit 1
            fi
        fi
    fi
done
for env in .venv .hands; do
    [[ -e $env ]] || uv venv --python 3.12 "$env"
    if [[ $env == .venv ]]; then echo "$profile" > "$env/.profile-frost"; else lock=hands; fi
    uv pip install --python "$env/bin/python" --only-binary :all: -r "requirements/$lock.txt"
    uv pip check --python "$env/bin/python"
done
if [[ ! -e config.yaml ]]; then install -m 600 config.example.yaml config.yaml; fi
./inventory hardware
