#!/bin/bash
# bt_run.sh - from the Mac: push built test tables to the rig host, run bt_rig.sh there for each (variant, plan) pair in
# order, copy each run folder back. Table-neutral successor of the older runner.sh.
#
#   bt_run.sh --host home-server|render-pc --dir REMOTE_DIR --name NAME [--prefix BT] [--local DIR] [--max S] V PLAN [V PLAN]...
#
#   bt_run.sh --host home-server --dir ~/src/partwire --name parttest --local bt  TESTVIS .smoke  TEST .full  BASELINE .full
#
#   --host   render-pc first when it is free, else home-server (SKILL.md "Machines"). On render-pc the run goes through the rig lock
#            (~/Games/VPX-pf-pbr/rig-lock.sh -w), which waits while the box is busy; no per-run asking on either host.
#   --dir    the part's folder on the host (one per part; created if missing). Absolute path.
#   --local  where bt_build.py wrote NAME_<V>.vpx / .vbs.* / .build.json (default: the current folder); runs come back
#            to <local>/runs/.
# Pushes NAME_<V>.vpx, .build.json and .vbs.* for every variant named (rsync skips unchanged files) plus bt_rig.sh itself.
# Then analyse:  ~/.venvs/ta-plastics/bin/python bt_analyse.py <local>/runs/<stamp>_<V><plan> --path <part>.path.json
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
H=""; R=""; NAME=""; PREFIX=BT; LOCAL=.; MAXS=""
while [ $# -gt 0 ]; do
  case "$1" in
    --host) H=$2; shift 2 ;;     --dir) R=$2; shift 2 ;;      --name) NAME=$2; shift 2 ;;
    --prefix) PREFIX=$2; shift 2 ;; --local) LOCAL=$2; shift 2 ;; --max) MAXS=$2; shift 2 ;;
    --*) echo "unknown argument $1"; exit 1 ;;
    *) break ;;
  esac
done
[ -n "$H" ] && [ -n "$R" ] && [ -n "$NAME" ] && [ $# -ge 2 ] && [ $(($# % 2)) -eq 0 ] || { sed -n 2,7p "$0"; exit 1; }
cd "$LOCAL" || exit 1
FILES=("$HERE/bt_rig.sh")
for V in $(for ((i = 1; i <= $#; i += 2)); do echo "${!i}"; done | sort -u); do
  for f in "${NAME}_$V.vpx" "${NAME}_$V.build.json" "${NAME}_$V".vbs.*; do
    [ -f "$f" ] || { echo "missing $LOCAL/$f (run bt_build.py first)"; exit 1; }
    FILES+=("$f")
  done
done
LOCK=""
[ "$H" = render-pc ] && LOCK="RIG_LOCK_HELD=1 ~/Games/VPX-pf-pbr/rig-lock.sh -w"
ssh "$H" "mkdir -p '$R'" || exit 1
echo "== push to $H:$R: ${FILES[*]##*/}"
rsync -t "${FILES[@]}" "$H:$R/" || exit 1
mkdir -p runs
rc=0
while [ $# -ge 2 ]; do
  V=$1; SFX=$2; shift 2
  out="runs/btrig_${V}_${SFX#.}_$(date +%Y%m%d-%H%M%S).out"
  echo "== $V$SFX on $H"
  ssh "$H" "cd '$R' && $LOCK ./bt_rig.sh --dir '$R' --name '$NAME' --variant '$V' --plan '$SFX' --prefix '$PREFIX' ${MAXS:+--max $MAXS}" | tee "$out"
  st=${PIPESTATUS[0]}
  run=$(grep -a '^RUN_DIR=' "$out" | tail -1 | cut -d= -f2-)
  if [ -n "$run" ]; then
    rsync -a "$H:$run" runs/ && echo "== copied back: $LOCAL/runs/$(basename "$run")"
  fi
  [ "$st" -eq 0 ] || { echo "== bt_rig.sh exit $st for $V$SFX: stopping"; rc=$st; break; }
done
exit $rc
