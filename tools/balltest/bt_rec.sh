#!/bin/bash
# bt_rec.sh --dir ~/src/<folder> --name <table base> --variant <V> [--prefix BT] [--pref <PrefPath>] [--plan .demo]
#           [--max 120] [--check]
# Record one ball-test demo run of <dir>/<name>_<V>.vpx with the plan sidecar <dir>/<name>_<V>.vbs<plan> as a WINDOW
# capture (render-pc ~/bin/vpxrec.sh = gpu-screen-recorder + NVENC, 60 fps CFR). Never ffmpeg x11grab (it drops ~1 frame in 3
# at 4K). Run it on the rig host. On render-pc wrap it in the rig lock: ~/Games/VPX-pf-pbr/rig-lock.sh -w <this command>.
# Same discipline as older_rig.sh / older_rig.sh: refuse if any VPX runs; binary ~/Games/VPX-acctbase/VPinballX_GL (read only, cwd
# its dir); stock physics; wipe <dir>/cache (a stale cache hangs the load at 45%); wait for "Startup done"; focus and keep
# refocusing (VPX pauses without focus); stop only the PIDs THIS script started; copy vpinball.log out.
# Output: <dir>/recordings/<stamp>_<V>[_check]/ : capture.mp4, check_frame.jpg (a frame OF the capture: crop from it),
#   vpinball.log, rig.csv, geom.csv.gz, times.txt (capture_start / capture_stop / startup_done wall clocks, tz_offset_s),
#   display.txt, sidecar_used.vbs, table/bin md5s, rec.log, stdout.txt, vpxrec.log.
# Timing: vpxrec.sh announces ("Recording in 5 seconds" + beeps, ~4 s) BEFORE its recorder starts, so capture starts
# ~4 s after "Startup done": the sidecar must not start its first trial earlier than ~8 s after startup (bt_clips warns).
# --check = record 3 s and grab one frame only. Look at check_frame.jpg before a real take.
set -u
DIRA=""; NAME=""; V=""; PREFIX=BT; PREF=""; PLAN=.demo; MAXS=120; MODE=rec
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIRA=$2; shift 2;; --name) NAME=$2; shift 2;; --variant) V=$2; shift 2;; --prefix) PREFIX=$2; shift 2;;
    --pref) PREF=$2; shift 2;; --plan) PLAN=$2; shift 2;; --max) MAXS=$2; shift 2;; --check) MODE=check; shift;;
    *) echo "unknown arg $1"; echo "usage: bt_rec.sh --dir D --name N --variant V [--prefix P] [--pref PREFPATH] [--plan .demo] [--max S] [--check]"; exit 1;;
  esac
done
[ -n "$DIRA" ] && [ -n "$NAME" ] && [ -n "$V" ] || { echo "usage: bt_rec.sh --dir D --name N --variant V [--prefix P] [--pref PREFPATH] [--plan .demo] [--max S] [--check]"; exit 1; }
export DISPLAY=:0
TD=$(cd "$DIRA" 2>/dev/null && pwd) || { echo "no dir $DIRA"; exit 1; }
BIN_DIR=$HOME/Games/VPX-acctbase
SEED=$HOME/.local/share/VPinballX-rigseed
[ -n "$PREF" ] || PREF=$HOME/.local/share/VPinballX-$(basename "$TD")-rec
TBL=${NAME}_$V
L="$PREF/vpinball.log"
STAMP=$(date +%Y%m%d-%H%M%S)
OUT=$TD/recordings/${STAMP}_$V
[ "$MODE" = check ] && OUT=${OUT}_check
VPID=""; REC=0

# window-capture tool or nothing (never fall back to x11grab)
if [ ! -x "$HOME/bin/vpxrec.sh" ] || ! { command -v gpu-screen-recorder >/dev/null 2>&1 || flatpak info com.dec05eba.gpu_screen_recorder >/dev/null 2>&1; }; then
  echo "no window-capture tool on this host: record on render-pc"; exit 3
fi
[ -f "$HOME/src/vpxfocus.sh" ] || { echo "no ~/src/vpxfocus.sh"; exit 1; }
. "$HOME/src/vpxfocus.sh"
vpx_running() { pgrep -a -f '[V]PinballX_(GL|BGFX)'; }
if [ -n "$(vpx_running)" ]; then echo "REFUSING: a VPX is already running: $(vpx_running | tr '\n' ' ')"; exit 2; fi
[ -f "$TD/$TBL.vpx" ] || { echo "no $TD/$TBL.vpx"; exit 1; }
[ -f "$TD/$TBL.vbs$PLAN" ] || { echo "no $TD/$TBL.vbs$PLAN"; exit 1; }
if [ ! -f "$PREF/VPinballX.ini" ]; then
  [ -f "$SEED/VPinballX.ini" ] || { echo "no $PREF/VPinballX.ini and no seed $SEED/VPinballX.ini"; exit 1; }
  mkdir -p "$PREF" && cp "$SEED/VPinballX.ini" "$PREF/VPinballX.ini" || exit 1
  echo "copied the seed ini $SEED/VPinballX.ini into $PREF"
fi
mkdir -p "$OUT" || exit 1
if [ "$(hostname)" = render-pc ] && [ -z "${RIG_LOCK_HELD:-}" ]; then
  echo "NOTE: on render-pc run this inside the rig lock: ~/Games/VPX-pf-pbr/rig-lock.sh -w <command> (RIG_LOCK_HELD is unset)"
fi

log() { echo "$(date +%H:%M:%S.%3N) $*" | tee -a "$OUT/rec.log"; }
clocks() { echo "$1 wall=$(date +%s.%N)" >> "$OUT/times.txt"; }
stop_rec() {   # vpxrec.sh stop finalises the file and prints its path on line 1
  [ "$REC" = 1 ] || return 0
  REC=0; clocks capture_stop
  "$HOME/bin/vpxrec.sh" stop > "$OUT/vpxrec_stop.txt" 2>&1
  MP4=$(head -1 "$OUT/vpxrec_stop.txt")
  if [ -f "$MP4" ]; then cp "$MP4" "$OUT/capture.mp4" && log "capture: $MP4 -> $OUT/capture.mp4"; else log "NO CAPTURE FILE: $(cat "$OUT/vpxrec_stop.txt")"; fi
}
stop_vpx() {
  [ -n "$VPID" ] || return 0
  if kill -0 "$VPID" 2>/dev/null; then
    kill "$VPID"
    for i in $(seq 1 25); do sleep 1; kill -0 "$VPID" 2>/dev/null || break; done
    kill -0 "$VPID" 2>/dev/null && { log "vpx pid $VPID ignored TERM: KILL"; kill -9 "$VPID"; }
  fi
  log "vpx pid $VPID stopped"; VPID=""
}
trap 'log "interrupted: stopping our capture / VPX"; stop_rec; stop_vpx; exit 130' INT TERM HUP

z=$(date +%z); off=$(( 10#${z:1:2} * 3600 + 10#${z:3:2} * 60 )); [ "${z:0:1}" = - ] && off=-$off
echo "tz_offset_s=$off" > "$OUT/times.txt"
xdpyinfo 2>/dev/null | grep dimensions > "$OUT/display.txt"
log "== bt_rec $TBL$PLAN $MODE -> $OUT ($(cat "$OUT/display.txt"))"
md5sum "$BIN_DIR/VPinballX_GL" > "$OUT/bin_md5_before.txt"
rm -f "$L"
rm -rf "$TD/cache"
cp "$TD/$TBL.vbs$PLAN" "$TD/$TBL.vbs" || exit 1
cp "$TD/$TBL.vbs" "$OUT/sidecar_used.vbs"
cp "$TD/$TBL.build.json" "$OUT/" 2>/dev/null
md5sum "$TD/$TBL.vpx" "$TD/$TBL.vbs" > "$OUT/table_md5.txt"
cd "$BIN_DIR" || exit 1

ENVV=(VPX_PHYSICS_MODEL=0)
[ "$MODE" = rec ] && ENVV+=(VPX_RIG_LOG="$OUT/rig.csv" VPX_RIG_SAMPLE_MS=1 VPX_GEOM_LOG="$OUT/geom.csv")
env "${ENVV[@]}" setsid nohup ./VPinballX_GL -PrefPath "$PREF" -play "$TD/$TBL.vpx" >"$OUT/stdout.txt" 2>&1 </dev/null &
VPID=$!
echo "$VPID" > "$OUT/vpx.pid"
sleep 0.5
log "launched vpx pid $VPID [$(ps -o comm= -p "$VPID")]"

for i in $(seq 1 90); do
  sleep 1
  kill -0 "$VPID" 2>/dev/null || break
  [ -n "$(vpxwin_id)" ] && { vpxfocus; log "window after ${i}s: id $(vpxwin_id)"; break; }
done
started=0
for i in $(seq 1 900); do            # 0.2 s polls
  sleep 0.2
  kill -0 "$VPID" 2>/dev/null || break
  [ $((i % 5)) -eq 0 ] && vpxfocus
  grep -a -q "Startup done" "$L" 2>/dev/null && { started=1; break; }
done
clocks startup_done
log "startup done: $started   $(grep -a -m1 'Startup done' "$L" 2>/dev/null | cut -c1-120)"
[ "$started" = 1 ] || { log "no startup: stopping"; stop_vpx; exit 1; }

vpxfocus
act=$(xdotool getactivewindow 2>/dev/null); apid=$(xdotool getwindowpid "$act" 2>/dev/null)
log "active window $act pid ${apid:-?}; vpx pid $VPID; vpx window $(vpxwin_id): $(xdotool getwindowgeometry "$(vpxwin_id)" 2>/dev/null | tr '\n' ' ')"
[ "${apid:-}" = "$VPID" ] || log "WARNING: the active window is not VPX's"

"$HOME/bin/vpxrec.sh" start "bt_${V}_$STAMP" > "$OUT/vpxrec.log" 2>&1
clocks capture_start                  # vpxrec returns right after launching the recorder; its first frame lags this slightly
grep -q '^recording ->' "$OUT/vpxrec.log" || { log "vpxrec start failed: $(cat "$OUT/vpxrec.log")"; stop_vpx; exit 1; }
REC=1
log "$(head -1 "$OUT/vpxrec.log")"

status=""
if [ "$MODE" = check ]; then
  sleep 3; vpxfocus; status=check
else
  T0=$SECONDS; lastn=-1; k=0
  while :; do
    if grep -a -q "Script.Print 'DONE'" "$L" 2>/dev/null; then status=done; break; fi
    kill -0 "$VPID" 2>/dev/null || { status=vpx_exited; break; }
    [ -f "$HOME/.cache/vpxrec.state" ] || { status=recorder_exited; break; }
    (( SECONDS - T0 > MAXS )) && { status=timeout; break; }
    n=$(grep -a -c "$PREFIX END" "$L" 2>/dev/null)
    if [ "$n" != "$lastn" ]; then
      log "trials ended: $n   last: $(grep -a -o "$PREFIX END.*" "$L" | tail -1 | tr -d "'")"
      lastn=$n
    fi
    k=$((k + 1))
    [ $((k % 5)) -eq 0 ] && vpxfocus
    sleep 1
  done
  sleep 1.5                          # the last ball's landing is already in (END = landed + 300 ms)
fi
stop_rec
stop_vpx
trap - INT TERM HUP
sleep 1
cp "$L" "$OUT/vpinball.log" 2>/dev/null
[ -f "$OUT/geom.csv" ] && gzip -f "$OUT/geom.csv"
md5sum "$BIN_DIR/VPinballX_GL" > "$OUT/bin_md5_after.txt"
if [ -f "$OUT/capture.mp4" ]; then   # a frame of the capture itself (what bt_clips crops)
  ffmpeg -hide_banner -loglevel error -nostdin -y -ss 1.5 -i "$OUT/capture.mp4" -frames:v 1 -q:v 2 "$OUT/check_frame.jpg" \
    || ffmpeg -hide_banner -loglevel error -nostdin -y -i "$OUT/capture.mp4" -frames:v 1 -q:v 2 "$OUT/check_frame.jpg"
  log "check frame: $OUT/check_frame.jpg"
fi
log "== status=$status"
log "== bin md5 before $(cut -c1-8 "$OUT/bin_md5_before.txt")  after $(cut -c1-8 "$OUT/bin_md5_after.txt")"
log "== $PREFIX lines: START $(grep -a -c "$PREFIX START" "$OUT/vpinball.log")  END $(grep -a -c "$PREFIX END" "$OUT/vpinball.log")  script errors $(grep -a -c 'OnScriptError' "$OUT/vpinball.log")"
log "== capture: $(ffprobe -v error -show_entries format=duration,size:stream=codec_name,width,height,avg_frame_rate,nb_frames -of compact=p=0:nk=0 "$OUT/capture.mp4" 2>&1 | tr '\n' ' ')"
[ -n "$(vpx_running)" ] && log "== WARNING: still running: $(vpx_running | tr '\n' ' ')" || log "== no VPX running"
