#!/bin/bash
set -eu
mkdir -p state
tmp=$(mktemp -d state/live.XXXXXX)
sed "s|state: state|state: $tmp|;s|state/source.mp4|$tmp/source.mp4|" tests/sim.yaml > "$tmp/config.yaml"
ffmpeg -v error -f lavfi -i 'color=gray:size=160x120:rate=8:duration=60' -vf "drawbox=x=20:y=20:w=80:h=80:color=white:t=fill" -c:v libx264 -g 8 "$tmp/source.mp4"
inventory_cli(){ ./inventory "$@" --config "$tmp/config.yaml"; }
./inventory start --config "$tmp/config.yaml" >"$tmp/live.log" 2>&1 &
srv=$!
trap 'kill "$srv" 2>/dev/null || true' EXIT
inventory_cli door open
for i in {1..35};do
 if inventory_cli list --provisional | grep -q fixture; then break;fi
 sleep 1
done
inventory_cli list --provisional |grep fixture
inventory_cli door close
for i in {1..35};do
 if test -f "$tmp"/fixture/queue/*/done; then break;fi
 sleep 1
done
inventory_cli list |grep fixture
test -f "$tmp"/fixture/queue/*/done
test -f "$tmp/source.mp4"
test -z "$(find "$tmp" -name '*.mkv')"
kill "$srv"; wait "$srv";trap - EXIT
