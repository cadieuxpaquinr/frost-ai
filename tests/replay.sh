#!/bin/bash
set -eu
mkdir -p state
tmp=$(mktemp -d state/scenario.XXXXXX)
sed "s|state: state|state: $tmp|;s|state/source.mp4|$tmp/source.mp4|" tests/sim.yaml > "$tmp/config.yaml"
sed "s|state/source.mp4|$tmp/source.mp4|g" tests/scenario.yaml > "$tmp/scenario.yaml"
ffmpeg -v error -f lavfi -i 'color=gray:size=160x120:rate=8:duration=25' -vf "drawbox=x=20:y=20:w=80:h=80:color=white:t=fill:enable='between(t,1,6)'" -c:v libx264 -g 8 "$tmp/source.mp4"
./inventory benchmark --config "$tmp/config.yaml" --scenario "$tmp/scenario.yaml" > "$tmp/report.json"
.venv/bin/python - "$tmp" <<'PY'
import sys,json,sqlite3
root=sys.argv[1]
r=json.load(open(root+'/report.json'))
assert len(r)==5 and all(row['exact_inventory'] and row['intervention_free_success'] for row in r),r
assert r[1]['transitions']['additions']['counts']=={'fixture':1},r
assert r[2]['transitions']['removals']['counts']=={'fixture':1},r
for row in r:
    assert row["seconds"] == row["post_close_seconds"] >= 0
    assert abs(row["total_seconds"] - row["door_seconds"] - row["post_close_seconds"]) < 1e-6
    assert row["capture_seconds"] >= row["recording"]["door_seconds"]
    assert abs(row["door_seconds"] - row["recording"]["replay"]["seconds"]) < 0.1
assert all(row["recording"]["transport"]=="rtsp/tcp" for row in r)
from pathlib import Path
assert Path(root+"/source.mp4").is_file()
assert not list(Path(root).rglob("*.mkv"))
db=sqlite3.connect(root+'/fixture/inventory.sqlite')
states=[[i['state'] for i in json.loads(d)['inventory']] for d, in db.execute('select data from sessions order by id')]
assert states==[[],['present'],['recently_removed'],['recently_removed'],['removed']],states
print(root,states)
PY
