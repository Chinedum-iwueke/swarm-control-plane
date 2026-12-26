#!/usr/bin/env bash
set -euo pipefail
stage="$HOME/mc005"
root="$HOME/Library/Application Support/Hermes Mission Control"
base="$root/venv/lib/python3.9/site-packages/hermes_mission_control"
label="gui/$(id -u)/com.invariance.hermes-mission-control"
cd "$base"
shasum -a 256 -c "$stage/base"
test ! -e live_projection.py
test ! -e "$stage/backup"
mkdir -m700 "$stage/backup"
for f in $(awk '{print $2}' "$stage/base");do
 mkdir -p "$stage/backup/$(dirname "$f")"
 cp -p "$f" "$stage/backup/$f"
done
test ! -e "$root/mission-control.env.pre-mc005"
cp -p "$root/mission-control.env" "$root/mission-control.env.pre-mc005"
restore(){
  trap - ERR
  cp -R "$stage/backup/." "$base/"
  cp -p "$root/mission-control.env.pre-mc005" "$root/mission-control.env"
  launchctl kickstart -k "$label"
}
trap restore ERR
for f in $(awk '{print $2}' "$stage/release");do
 cp "$stage/$f" "$f.new"
 mv "$f.new" "$f"
done
shasum -a 256 -c "$stage/release"
printf '\nHERMES_VM2_PROJECTION=true\n' >> "$root/mission-control.env"
"$root/venv/bin/python" -c "from hermes_mission_control.app import create_app;from hermes_mission_control.config import MissionControlSettings;assert 'vm2_projection' in MissionControlSettings.model_fields"
launchctl kickstart -k "$label"
sleep 3
"$root/venv/bin/python" - <<'PY'
import json,urllib.request as u,time
base='http://127.0.0.1:8790/api/'
for _ in range(12):
 try:
  with u.urlopen(base+'dashboard',timeout=12) as response:
   b=response.read()
  v=json.loads(b)
  assert v['projection_host']=='VM2' and v['mission_control']['display_name']=='Mac'
  version=v['projection_version']
  with u.urlopen(base+'dashboard?since='+version,timeout=12) as response:
   patch=response.read()
  assert json.loads(patch)['patch_base']==version
  print("VM2 full bytes",len(b),"incremental",len(patch),"revision",version)
  break
 except Exception as exc:
  print(type(exc).__name__); time.sleep(2)
else:raise SystemExit(1)
PY
trap - ERR
