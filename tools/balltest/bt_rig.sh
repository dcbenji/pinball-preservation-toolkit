#!/bin/bash
# bt_rig.sh - run ONE ball-test plan on the rig host (home-server / render-pc). Table-neutral successor of older_rig.sh / older_rig.sh.
#
#   bt_rig.sh --dir DIR --name NAME --variant V --plan .smoke|.full|.demo [--prefix BT] [--pref PREFPATH] [--max 300]
#
#   DIR      the part's folder on this host; holds NAME_V.vpx, NAME_V.vbs.<plan>, NAME_V.build.json; runs go to DIR/runs/
#   NAME     table base name (bt_build.py's "name")          V  the variant (TEST, TESTVIS, BASELINE, WATCH ...)
#   --prefix the sidecar's trial-line prefix (default BT)
#   --pref   PrefPath (default ~/.local/share/VPinballX-<basename DIR>; seeded from ~/.local/share/VPinballX-rigseed
#            when it has no VPinballX.ini)
#   --max    seconds allowed after "Startup done" (default 300)
# Usually called through bt_run.sh on the Mac (push, run, copy back). On render-pc run it under the rig lock:
#   ~/Games/VPX-pf-pbr/rig-lock.sh -w ./bt_rig.sh ...
#
# Discipline (unchanged from older_rig.sh, 2026-09-23):
#   * refuse if any VPX is running; only ever kill the pid THIS script started (never pkill)
#   * wipe DIR/cache: a cache from an interrupted run hangs the next load at 45 %
#   * rig build ~/Games/VPX-acctbase/VPinballX_GL, read only, cwd = its dir; md5 recorded before and after
#   * stock physics + the logging overlay: VPX_PHYSICS_MODEL=0 VPX_RIG_LOG VPX_RIG_SAMPLE_MS=1 VPX_GEOM_LOG
#   * take focus as soon as the window exists and keep taking it: VPX pauses without focus
#   * DONE = Script.Print 'DONE' in vpinball.log; the log is copied out because the next launch deletes it
#   * the sidecar's own per-trial CSVs go to DIR/fso, passed as -c1 (GetCustomParam(1)), so a table built for one host
#     runs on another
# Last line printed: RUN_DIR=<the run folder>. Exit: 0 done, 1 bad input, 2 a VPX was already running, 3 timeout / VPX exited.
set -u
PREFIX=BT; MAXS=300; PREF=""; TD=""; NAME=""; V=""; SFX=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) TD=$2; shift 2 ;;      --name) NAME=$2; shift 2 ;;   --variant) V=$2; shift 2 ;;
    --plan) SFX=$2; shift 2 ;;    --prefix) PREFIX=$2; shift 2 ;; --pref) PREF=$2; shift 2 ;;
    --max) MAXS=$2; shift 2 ;;    *) echo "unknown argument $1"; exit 1 ;;
  esac
done
[ -n "$TD" ] && [ -n "$NAME" ] && [ -n "$V" ] && [ -n "$SFX" ] || { sed -n 2,5p "$0"; exit 1; }
TD=$(cd "$TD" 2>/dev/null && pwd) || { echo "no folder $TD"; exit 1; }
case "$SFX" in .*) ;; *) SFX=".$SFX" ;; esac
export DISPLAY=${DISPLAY:-:0}
. ~/src/vpxfocus.sh
BIN=${BT_VPX_DIR:-$HOME/Games/VPX-acctbase}
SEED=$HOME/.local/share/VPinballX-rigseed
[ -n "$PREF" ] || PREF=$HOME/.local/share/VPinballX-$(basename "$TD")
TBL=${NAME}_$V
L="$PREF/vpinball.log"
OUT=$TD/runs/$(date +%Y%m%d-%H%M%S)_${V}${SFX}
CSV=$OUT/rig.csv; GEOM=$OUT/geom.csv; FSO=$TD/fso

# pgrep -f, not -x (-x misses names over 15 chars); the bracket keeps the pattern from matching this command line
vpx_running() { pgrep -a -f '[V]PinballX_(GL|BGFX)'; }
if [ -n "$(vpx_running)" ]; then
  echo "REFUSING: a VPX is already running: $(vpx_running | tr '\n' ' ')"; exit 2
fi
[ -x "$BIN/VPinballX_GL" ] || { echo "no rig build $BIN/VPinballX_GL"; exit 1; }
[ -f "$TD/$TBL.vpx" ] || { echo "no $TD/$TBL.vpx"; exit 1; }
[ -f "$TD/$TBL.vbs$SFX" ] || { echo "no $TD/$TBL.vbs$SFX"; exit 1; }
if [ ! -f "$PREF/VPinballX.ini" ]; then
  [ -f "$SEED/VPinballX.ini" ] || { echo "no ini in $PREF and no seed $SEED/VPinballX.ini (vpx-test-rig.md 'Prefs')"; exit 1; }
  mkdir -p "$PREF" && cp "$SEED/VPinballX.ini" "$PREF/VPinballX.ini" || exit 1
  echo "== new PrefPath $PREF seeded from $SEED"
fi
mkdir -p "$OUT" || exit 1
md5sum "$BIN/VPinballX_GL" > "$OUT/bin_md5_before.txt"
rm -f "$L"
rm -rf "$TD/cache"
rm -rf "$FSO"; mkdir -p "$FSO"
cp "$TD/$TBL.vbs$SFX" "$TD/$TBL.vbs" || exit 1
cp "$TD/$TBL.vbs" "$OUT/sidecar_used.vbs"
cp "$TD/$TBL.build.json" "$OUT/" 2>/dev/null
md5sum "$TD/$TBL.vpx" "$TD/$TBL.vbs" > "$OUT/table_md5.txt"
cd "$BIN" || exit 1

VPX_PHYSICS_MODEL=0 VPX_RIG_LOG="$CSV" VPX_RIG_SAMPLE_MS=1 VPX_GEOM_LOG="$GEOM" \
  setsid nohup ./VPinballX_GL -PrefPath "$PREF" -c1 "$FSO" -play "$TD/$TBL.vpx" \
  >"$OUT/stdout.txt" 2>&1 </dev/null &
PID=$!
echo "$PID" > "$OUT/vpx.pid"
sleep 0.5
echo "== $(date +%H:%M:%S) $(hostname) launched pid $PID [$(ps -o comm= -p "$PID")] $TBL$SFX -> $OUT"

for i in $(seq 1 90); do
  sleep 1
  kill -0 "$PID" 2>/dev/null || break
  [ -n "$(vpxwin_id)" ] && { vpxfocus; echo "  window after ${i}s: id $(vpxwin_id)"; break; }
done
started=0
for i in $(seq 1 180); do
  sleep 1
  kill -0 "$PID" 2>/dev/null || break
  vpxfocus
  grep -q "Startup done" "$L" 2>/dev/null && { started=1; break; }
done
echo "  $(date +%H:%M:%S) startup done: $started"
echo "  $(grep -a -o "$PREFIX INIT.*" "$L" 2>/dev/null | head -1)"

T0=$SECONDS; status=""; lastn=-1; k=0
while :; do
  if grep -a -q "Script.Print 'DONE'" "$L" 2>/dev/null; then status=done; break; fi
  kill -0 "$PID" 2>/dev/null || { status=vpx_exited; break; }
  (( SECONDS - T0 > MAXS )) && { status=timeout; break; }
  n=$(grep -a -c "$PREFIX END" "$L" 2>/dev/null)
  if [ "$n" != "$lastn" ]; then
    echo "  $(date +%H:%M:%S) trials ended: $n  rig rows: $(wc -l < "$CSV" 2>/dev/null)  last: $(grep -a -o "$PREFIX END.*" "$L" | tail -1 | tr -d "'")"
    lastn=$n
  fi
  k=$((k + 1))
  [ $((k % 5)) -eq 0 ] && vpxfocus
  sleep 1
done
sleep 1
kill "$PID" 2>/dev/null
for i in $(seq 1 25); do sleep 1; kill -0 "$PID" 2>/dev/null || break; done
kill -0 "$PID" 2>/dev/null && { echo "  pid $PID ignored TERM, KILL"; kill -9 "$PID" 2>/dev/null; }
sleep 1
cp "$L" "$OUT/vpinball.log" 2>/dev/null
cp -r "$FSO" "$OUT/fso" 2>/dev/null
md5sum "$BIN/VPinballX_GL" > "$OUT/bin_md5_after.txt"
LOG="$OUT/vpinball.log"
echo "== $(date +%H:%M:%S) status=$status  elapsed=$((SECONDS - T0))s after startup"
echo "== bin md5 before $(cut -c1-8 "$OUT/bin_md5_before.txt")  after $(cut -c1-8 "$OUT/bin_md5_after.txt")"
echo "== $PREFIX lines: START $(grep -a -c "$PREFIX START" "$LOG")  END $(grep -a -c "$PREFIX END" "$LOG")  PAUSED $(grep -a -c "$PREFIX PAUSED" "$LOG")  ERROR $(grep -a -c "$PREFIX ERROR" "$LOG")"
echo "== script errors: $(grep -a -c 'OnScriptError' "$LOG")  focus lost: $(grep -a -c -i 'lost focus' "$LOG")"
grep -a -o "$PREFIX DONE.*" "$LOG" | sed 's/^/     /'
echo "== rig csv: rows $(wc -l < "$CSV" 2>/dev/null) size $(du -h "$CSV" 2>/dev/null | cut -f1)   geom: rows $(wc -l < "$GEOM" 2>/dev/null)   fso files: $(ls "$FSO" 2>/dev/null | wc -l)"
if [ -n "$(vpx_running)" ]; then
  echo "== WARNING: a VPX is running: $(vpx_running | tr '\n' ' ')"
else
  echo "== no VPX running"
fi
echo "RUN_DIR=$OUT"
[ "$status" = done ] || exit 3
