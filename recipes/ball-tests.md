# Recipe: ball tests (a part's collision + the table -> logged VPX ball runs, a verdict, clips)
Status: proven. Proven on: Table A toy wireform + plastic ramp 2026-09-23..29, TB left / right ramps, wireforms and tower
tower 2026-09-28..10-07, TA ball lock 2026-10-06. Last verified: 2026-11-16 (rig repaired, smoke run passed, calibration pair told apart by `tools/balltest/selftest.py`).

**Rig and tools:** the shared harness is `tools/balltest/` (its `README.md` has the commands); the rig was repaired and proven
on 2026-11-16 (`the author's rig notes (not included)` "Rig state"). Ball tests run on home-server today: render-pc has no rig build.

## When to use
- Anything the ball touches: ramps, wireforms, guides, covers, toys and mechanisms. This is the one place for how a ball run is
  built, run, read and reported. Part recipes keep only what is specific to their part type.
- **Required:**
  - the first run as soon as rails / a floor exist, before the detail loop (it checks the MODEL: it found a 0.25 in start offset
    every photo check had passed);
  - after any refine that touches the ball path;
  - always for a toy that holds, moves or releases the ball. Until it is run the report says "geometry gates only, not ball-tested".
- Not for: table-wide physics tuning (flipper, nudge, material physics: the table's playability owner), or ROM behaviour of a
  mechanism (`recipes/toys-and-mechs.md` steps 1 and 5; its ROM-less harness in step 4 follows this recipe).

## What it produces
- Test tables built from a pristine extract of the table's NEWEST build, one sidecar script per trial plan.
- One run folder per run: `rig.csv` (every ball every 1 ms + every collision), `geom.csv` (collider dump), `vpinball.log`, the
  sidecar used, md5s of the binary and table.
- A summary (`summary.json` + one sheet per start) with the metrics below, and one ball's trajectory read by hand.
- For the user: a short side-by-side slow-motion clip, and on request a playable copy.
- For the hand-off: the limits passed / failed, the provisional items, the measured feeder exit conditions.

## Inputs: collect first
1. The table's newest build (ask the table's lead which), extracted once with `vpxtool` into a pristine folder that is never edited.
2. The part's collision OBJ(s) and its change list: every VPX object the part replaces, switches off, moves or re-materials.
3. The neighbours on the ball's path as REAL collision meshes from their own hand-offs: the feeder, the exit, every cover over
   the path. Build on the team's latest collision: tables carry invisible colliders the visible model lacks.
4. The model path (arc length s, floor / ball-centre height, rails) for the analyser, and the declared flight zones if the
   real ball flies anywhere (a jump, a drop end).
5. A real gameplay clip of the ball on the part, when one exists: the held-out check for speeds and timings.
6. Where the real shot comes from: which flipper or feed, its speed and heading.

## Steps
1. **Test tables** (`tools/balltest/bt_build.py --config <part>.balltest.json`). All from the pristine extract, each checked with
   `vpxtool verify`:
   - TEST: the new collision as invisible collidable primitives (`zCol_<Part>`), everything the change list switches off
     non-collidable. **Apply the WHOLE change list**, and list every table placeholder on the path: a leftover invisible wall
     has caused the very fault under test.
   - TESTVIS: TEST with the mesh drawn red. BASELINE: the unchanged table. WATCH: TESTVIS with the replaced visuals hidden (video).
   - Display-only parts go in as toy primitives (non-collidable, is_toy), never as VPX walls: a "non-collidable" wall still
     changed 33 of 84 outcomes.
   - `bt_rig.sh` passes the host's log dir to the sidecar (`-c1`). The old per-table builders bake it instead: build those with
     `--logdir ~/src/<folder>/fso`, or the sidecar aborts after one trial.
2. **Shot plan** (the config's `starts` and `plans`; the builder writes a sidecar `.vbs` that replaces the table script: no ROM; it creates a ball in a kicker, places it with a
   velocity and runs the plan from its own timer):
   - **Shoot from the playfield through the whole path:** feeder, part, exit, covers. A part that passes alone can chatter or
     launch at the hand-over.
   - **Speed sweep:** velocities are VPX units per 10 ms; a hard flipper shot is ~80 (~4.5 m/s). Sweep 40 / 60 / 80 at least, or
     a realistic band around the measured shot (e.g. 13 speeds 1.5-5 m/s). Include the slowest shot that still makes the feeder.
   - **Vary aim or position on every repeat** (0 / -1.5 / +1.5 deg, or lanes up to 0.45 in off the axis): VPX repeats a shot
     exactly, so identical repeats measure nothing.
   - Extra starts when useful: on the part's start, at rest on the part, a flipper-fired plan (ball on the flipper, a delay
     sweep) to calibrate the real shot.
   - Plans: `.smoke` (2 balls), `.full` (~28 trials, ~1 min), `.demo` (5 balls with gaps, for video).
   - End every trial by freeing the kickers, or a ball that rolls back into one captures every later trial.
   - A moving toy in the path gets a TEST-ONLY scripted stand-in, kept out of the hand-off.
   - The table's plunger can be far stronger than the real auto-launch (TB 118 vs ~86 in/s): start balls at the clip's speed,
     no spin, and note it for the physics owner.
3. **Run** on the rig (hosts and etiquette: SKILL.md "Machines"):
   `tools/balltest/bt_run.sh` pushes the tables and runs `bt_rig.sh` on the host, which:
   - refuses if any VPX is running; kills only the PID it started;
   - wipes `<tabledir>/cache` (a stale cache hangs the load at 45 %);
   - launches the rig build with its own PrefPath, stock physics and the logging overlay:
     `VPX_RIG_LOG=<csv> VPX_RIG_SAMPLE_MS=1 VPX_PHYSICS_MODEL=0 VPX_GEOM_LOG=<csv>`;
   - waits for "Startup done", takes focus and keeps taking it (VPX pauses without focus);
   - copies `vpinball.log` out (the next launch deletes it) and records the binary md5 before and after.
   Smoke first, then full. Copy the run folder back to the Mac.
4. **Check the run is valid before reading it:**
   - collider dump (`geom.csv`): the new primitive is collidable, every replaced object is not;
   - `t_ms` spacing stays at 1 ms (no physics overrun);
   - the output is new (a builder that aborts leaves the previous run in place);
   - 0 script errors in `vpinball.log`; every trial has a START and an END line.
5. **Analyse** (`tools/balltest/bt_analyse.py RUN --path <part>.path.json`: `rig.csv` cut into trials by the sidecar's START / END
   game-time lines; it also runs step 4's checks and exits 2 on an invalid run). Limits
   (protocol.md "Ball path"):
   - **Reach:** >= 90 % of shots that should make it reach the hand-off within 2 VPU. Give the hand-off as the exit GATE (the span
     the ball centre can cross), not the centre point: against a point a good TB run read 18/21.
   - **Lift** (ball bottom - model floor) along each trajectory <= 0.1 in, outside declared flight zones. The path file's floor is
     the surface the ball RIDES (flap included). A flight zone is a declaration: write who declared it and from which trial.
   - **No vz jump > 15 VPU per 10 ms** at any transition (flap lip, flap end, blends, hand-over).
   - **Timings within +-15 %** of the real clip, once one exists.
   - Also report: deviation from the model path, speed along s, where a miss leaves the part, exit speed and heading for
     the next part, energy lost per collider type (triangles = crease hits, lines = seams, points = vertices), and TEST vs
     BASELINE side by side.
6. **Read one ball.** Print one mid-speed trial's contacts and 25 ms samples with lift (`bt_analyse.py ... --read <trial>`) and look at the sheet. **The made-it count never passes alone:** flying balls have counted as made (18/27, 20/21),
   and a wrong-shaped part passed 21/21. When balls lift, find the FIRST contact that gives the ball upward speed: that
   edge is the defect (a 0.012 in proud plate edge sent fast balls 1 in airborne).
7. **Against the real clip:** track the ball by frame timestamps (screen recordings duplicate frames) and check the clock by
   gravity: a ball rolling from rest accelerates at ~(5/7) g sin(slope + 6.5 deg table tilt). VPX is pure rolling on your
   slopes, so a from-rest acceleration mismatch is a HEIGHT-PROFILE error, not friction.
8. **Fix, one change per run,** rebuild the tables, re-run the same plan. State which gate caught what. A ball run cannot see
   shape: never quote it at a shape question (protocol.md section 3 "The gate has to be able to see the defect").
9. **Clips for the user** (`tools/balltest/bt_rec.sh` on render-pc + `bt_clips.py`; window capture only, so not on home-server): record BASELINE and WATCH / SHOW `.demo` runs in the SAME
   sitting at the same display size; crop to the part; real time, 0.25x slow motion, and a side-by-side with burned-in labels;
   H.264, yuv420p, faststart, under 20 MB; send to the user. Grab one check frame and look at it before recording. Keep the host
   idle during a take.
10. **A playable copy for the user** = the same collision edits on the table's OWN script: build the PLAY variant (TEST's physics,
    replaced visuals hidden) or SHOW (PLAY + the part drawn as a visible non-collidable primitive) and hand over the `.vpx`
    ONLY. A sidecar `.vbs` left beside it would replace the script with the test rig's. Rebuilding on a newer release of the
    table: diff the physics objects between releases first.
11. **Report and clean up:** limits passed / failed, the one-ball read, what is provisional, feeder exit conditions measured
    with the old placeholder OFF. Delete superseded test tables on both machines (~150 MB each); keep runs and recordings,
    and copy any run a document cites back to the Mac.

## Checks (protocol.md Modules: Ball path, + these)
- Step 4's validity list on every run.
- TEST >= BASELINE on reach, and no new launch, hop or stall anywhere on the path.
- Entry lanes to +-0.45 in off the axis with the feeder's mesh loaded (a +-0.1 in check passed while every off-centre ball
  launched).
- Collision triangle count reported on every regen (coarse first: tens to a few hundred triangles).
- After a refine: the same plan as the last accepted run, compared trial by trial.

## Calibration pair (checks the analyser, not the part)
- A known-bad and a known-good run the analyser must tell apart live INSIDE the skill, so a machine rebuild cannot lose them:
  `reference/calibration/` (its `README.md` lists them). Today: TB left ramp v1 mouth (every ball airborne up the entry leg,
  ball z max 225 VPU) vs v1c (max 162 VPU), same plan.
- Before trusting a new or changed analyser: run it on both; it must fail the bad one on lift, not on the made-it count.
  `tools/balltest/selftest.py` does this for `bt_analyse.py` (numbers: `reference/calibration/README.md`).
- A new part type (wire, toy) adds its own pair the first time a real defect is caught: keep the failing run, the fixed run
  of the same plan, compress to `run.tar.gz` (rig.csv, geom.csv, vpinball.log, sidecar, build json), add one README line.

## Traps
- Identical repeats, or a sweep of 25-45 units: both read as findings and are not.
- A test table that only adds the new mesh. A collider dump nobody opened.
- VPX bakes every collider at load: a script-moved primitive's collision does not follow it (toys: `gotchas/vpx-runtime.md`).
- A wire hand-off's z is the ball CENTRE; a VPX ramp's z is the FLOOR: subtract 0.53 in (25 VPU).
- Focus loss pauses VPX mid-run; a second VPX on the display ruins both runs: check first, every launch.
- Run folders and log dirs under `/tmp` vanish mid-run: one folder per part in `~/src/` on the rig host.
- The rig host's clock (home-server = UTC) differs from the Mac's: run-folder stamps are the host's.
- Shared traps: `gotchas.md` core ("A made-it count is not evidence", "A VPX A/B test table has to apply the WHOLE change
  list") and `gotchas/vpx-runtime.md`.

## Variants
- **Toy / mechanism harness (no ROM):** the sidecar feeds N balls and fires the coil with the ROM's measured pulse; gates are
  capture rate, exactly one switch closure per ball, 0 escapes, hold drift over 120 s, release 100 %, 0 stuck from the ROM's
  exact rest positions (`recipes/toys-and-mechs.md` step 4).
- **Flipper-fired calibration:** when the real shot's speed and heading are unknown, fire from the table's own flipper over a
  delay sweep and read where good hits arrive (the table's custom flipper code is NOT active under a sidecar).

## Notes for the next table
- The harness is table-neutral since 2026-11-16: write the part's `.balltest.json` (source build, change list, timer and kicker
  names, starts, plans) and `.path.json` (the model path, flight zones, exit gate) and run the four commands in `tools/balltest/README.md`.
- Not yet in the shared harness (still only in the per-part copies): the flipper-fired plan (`build_tables.py --plan flipper`,
  `part_test_template_flip.vbs`), the toy / mechanism harness (`recipes/toys-and-mechs.md` step 4), Table A's `system_stats.py` /
  `feed_stats.py`, automatic crop from the path's bounds in the clips. Pull each in when a second part needs it.
- Table A has no path file in the new format (`toy.json` is the old harness's own format), and v1.87 already carries
  the wireform changes: the next Table A ball test builds its config from the part's change list against the then-newest build.
- TB: `table/extracted` already contains the left-ramp `zCol_` primitives, so a BASELINE built from it is not the pre-change table.
- `bt_rec.sh` has not recorded a real run yet, and render-pc needs the rig build copied over before it can run ball tests
  (`vpx-test-rig.md` "Hosts").
