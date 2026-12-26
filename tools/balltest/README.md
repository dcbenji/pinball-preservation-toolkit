# tools/balltest: the shared ball-test harness

One table-neutral harness for `recipes/ball-tests.md` (the method, the limits, how to read a run). Everything a table or part
needs is an argument or a small JSON file kept beside the part; nothing here names a table. Rig setup on the user's machines:
`the author's rig notes (not included)`. Built 2026-11-16 from the Table A wireform and TB left-ramp harnesses (which still
work where they are; see "Per-table copies").

| Step (recipe) | Tool | Runs on |
|---|---|---|
| 1-2 test tables + shot plans | `bt_build.py --config <part>.balltest.json` (+ `bt_template.vbs`, `bt_geom.py`) | Mac |
| 3 run | `bt_run.sh` (push, run, copy back) -> `bt_rig.sh` on the host | Mac -> rig host |
| 4-6 validity, limits, one-ball read | `bt_analyse.py RUN --path <part>.path.json` | Mac |
| 9 clips | `bt_rec.sh` (host, window capture) + `bt_clips.py` (Mac) | render-pc / Mac |
| analyser check | `selftest.py` (the calibration pair in `reference/calibration/`) | Mac |

Python: `~/.venvs/ta-plastics/bin/python` (numpy, Pillow). vpxtool: `vpxtool` (v0.34; env `VPXTOOL`).

## The two per-part files
- **`<part>.balltest.json`** (builder config): source table (newest build, as `.vpx` or a pristine extract), output base name,
  trial-line prefix, the host folder, timer and kicker names, the WHOLE change list (`add` collision / visual / test-only OBJs with
  physics, `not_collidable`, `hide`, `set`), start points, and the plans (`full`, `smoke`, `demo`) as data. Schema: the docstring of
  `bt_build.py`. Examples: TB left ramp `TableB/blender/left_ramp/_handoff/vpxtest/bt/part.balltest.json`, Table A smoke
  `TableA/blender/wireforms/_team/collision/vpxtest/bt/ta_smoke.balltest.json`.
- **`<part>.path.json`** (analyser model path): `s`, `xy`, `floor` in inches, `half_width`, `flight_zones`, `handoff` (a point or the
  exit gate), `entry`. Schema: the docstring of `bt_analyse.py`. Export it from the part's own model (the surface the ball RIDES,
  flap included; a wire hand-off gives the ball CENTRE: set `"z_is": "centre"`). Example: `reference/calibration/tb-left-ramp.path.json`.
  A flight zone is a declaration: write in the file's `notes` who declared it and from which trial.

## A run, start to finish
```bash
PY=~/.venvs/ta-plastics/bin/python; BT=~/pinball/pinball-rebuild/tools/balltest
cd <part>/vpxtest/bt
$PY $BT/bt_build.py --config <part>.balltest.json --variants TEST,TESTVIS,BASELINE
$BT/bt_run.sh --host home-server --dir ~/src/<folder> --name <name> --prefix <P>  TESTVIS .smoke  TEST .full  BASELINE .full
$PY $BT/bt_analyse.py runs/<stamp>_TEST.full --path <part>.path.json --prefix <P> --baseline runs/<stamp>_BASELINE.full --sheet
$PY $BT/bt_analyse.py runs/<stamp>_TEST.full --path <part>.path.json --prefix <P> --read 4      # one ball by hand
```
- `bt_run.sh` refuses nothing itself; `bt_rig.sh` on the host refuses if any VPX is running, kills only its own PID, wipes the table
  folder's `cache`, seeds a missing PrefPath from `~/.local/share/VPinballX-rigseed`, passes the host's `fso` folder as `-c1` (so a
  table built for one host runs on another), and prints `RUN_DIR=...` last. Exit 0 done, 2 a VPX was running, 3 timeout / VPX exited.
- `bt_analyse.py` exit code: 0 every limit passed, 1 a limit failed, 2 the run is not valid (sample spacing over 1 ms, a trial without
  END, script errors, a wrong collider dump). It writes `summary.json` (+ `lift_sheet.png` with `--sheet`) into the run folder.
  The collider check reads the added / switched-off names from the run's `*.build.json`; add more with `--collidable` /
  `--not-collidable`. `--expect-miss 3,7` leaves trials that should not make it out of the reach limit.
- Without `--path` it runs only the validity checks and prints `RUN VALID` / `NOT VALID` (a rig smoke, or a part with no path file yet).
- Limits (defaults = protocol.md "Ball path"): reach >= 90 % within 2 VPU of the hand-off, lift <= 0.1 in, no vz jump over
  15 VPU per 10 ms at a collision on the part; flight zones are exempt from lift and vz. **A passed reach never passes alone.**

## Clips
`bt_rec.sh --dir <host folder> --name <name> --variant BASELINE|WATCH [--plan .demo]` on the rig host, then on the Mac
`bt_clips.py --baseline <rec dir> --test <rec dir> --out <dir> --crop x,y,w,h` (real time, 0.25x, side by side; H.264 yuv420p
faststart under 20 MB). Capture is WINDOW capture through `~/bin/vpxrec.sh` (gpu-screen-recorder): render-pc only. home-server has no
window-capture tool, so `bt_rec.sh` refuses there; never fall back to x11grab. `bt_rec.sh` has not been run live yet (2026-11-16):
the first real recording should start with `--check`.

## Selftest
`$PY selftest.py` runs the analyser on the TB left-ramp calibration pair and must print `SELFTEST PASS`: the BAD run fails on lift
while its reach passes, the GOOD run passes reach, lift and vz jump. Run it after any change to `bt_analyse.py`. Numbers:
`reference/calibration/README.md`.

## Per-table copies (still working, not to be extended)
Table A `TableA/blender/wireforms/_team/collision/vpxtest/` (`build_tables.py`, `older_rig.sh`, `analyse.py`, `make_clips.py`) and TB
`TableB/blender/*/_handoff/vpxtest/`. Their run folders have the same layout (`rig.csv`, `vpinball.log`, `geom.csv`), so
`bt_analyse.py` reads them once the part has a path file. New parts and new tables start here.
