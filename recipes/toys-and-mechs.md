# Recipe: toys and mechanisms (evidence -> moving model, VPX behaviour, ROM-tested hand-off)
Status: proven once end to end. Proven on: Table A ball lock (a tipping toy that locks 3 balls) 2026-10-06; Table D
lock_toy lock 2026-11-13 (video only, lock behaviour provisional). Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- Any toy or mechanism the ball interacts with or that moves under a coil / motor: ball locks, tipping or rotating toys,
  diverters, moving figures, captive mechanisms.
- Not for static sculpted figures (protocol.md Sculpted module is enough) or library hardware (`recipes/hardware.md`).
- A rebuilt gate, spinner or flap that only needs its pivot: `recipes/hardware.md` "Rebuilt movables".

## What it produces
- A script-built model from one `dims.json` every builder reads; the moving part as ONE Movables object, origin on the
  pivot pin, +X = pin axis.
- A VPX script patch (verified to apply to the team's latest), collision + invisible helpers with reasons, test tables
  (install default + a no-neighbour variant that works on the plain table).
- A hand-off JSON: pivot / axis / motion range / switches / provisional list; install notes for the table's blender-ops
  thread; a merge recipe for newer team releases.

## Inputs: collect first (as parallel read-only agents, then one fresh topology inspector)
1. Manual sections + the VPX objects + the table script + the ROM's behaviour for this mech.
2. Photo sweep + retailer search by part number.
3. Photogrammetry of an owner's out-of-machine photo set if one exists (Apple Object Capture on the Mac: ~5 min per
   detail level, poses exported).
4. Geometry of the neighbours + a scan crop of the footprint.
5. Gameplay video + rulesheet: what the toy does and when.
6. The user's design calls for behaviour that evidence can't settle (how the ball leaves, how fast it moves, what may be
   faked with invisible helpers). Ask before modelling.

## Steps
1. **Baseline the ROM first** (stock table + stock ROM, Debug.Print logging + test keys for ball placement): the coil
   pulse profile, how the ROM counts the mech's switches, when it releases, what ball search does to it. This defines
   what the script must survive (e.g. a kick + hold pulse; locks counted on one switch's closures; the mech firing empty
   at boot and in ball search). Done-check: a written baseline with timings.
2. **Register** the photogrammetry to the playfield scan: two independent scale routes must agree; level the moving
   part about its measured pivot. Output one `dims.json`. Done-check: the two scales agree; neighbours overlay.
3. **Model** script-built from dims. Shape gates against the owner's close-ups; independent review; a clash sweep of
   the moving part against every static over the FULL motion. Done-check: 0 clashes; protocol gates >= 8.
4. **VPX behaviour without the ROM** (the ball-test rig, `recipes/ball-tests.md`, with a toy sidecar: feed N balls, fire the coil like the ROM, log every switch
   closure and ball path). Gates: lock / capture rate, exactly 1 switch closure per ball, 0 escapes, hold drift over
   120 s, release 100 %, 0 stuck in a repeat test from the ROM's exact rest positions, the whole path with the feeding
   part's collision loaded.
5. **ROM tests after every physics change:** boot, service switch / coil tests, >= 6 real cycles in play (e.g.
   multiballs), per-ball end positions 3 s after release, a close-camera clip for the user.
6. **Hand-off** (the list under "What it produces").

## Checks (protocol.md Modules: Core + Sculpted / toys + Moving parts + Ball path, + these)
- The no-touch rule for moving toys beside rails (protocol.md Moving parts) over the full motion.
- Step 4's gates and step 5's ROM list, re-run after any collision or script change.
- Everything not directly evidenced is on the provisional list in the hand-off.
- Sculpted toys: a `<photo>_photo_pose` render view per fitted photo (compare at the photo's own pose + camera), and every
  stage re-renders EVERY pose (open, closed, catch): a closed-pose fix once shipped paper-thin ribbons in the open views
  nobody looked at.

## Traps
- Building before the ROM baseline: the script then fails at boot or in ball search, where the mech fires with no ball.
- One scale route for photogrammetry: require two that agree.
- A closed toy hides the ball's path inside: model it as a hidden channel + touching balls, mark it PROVISIONAL.
- Shared traps: gotchas (toys / mechanisms entries).

## Variants
- **No ROM, no manual, video only:** find the mech's events in a gameplay stream (scan on-screen banners every 5 s plus
  a 10 fps light-level / motion scan of the whole stream, then 20-60 fps crops round each event). Only directly seen
  motion is evidence (e.g. a ball leaving on a calibrated overhead view); entry and stacking inside stay PROVISIONAL.
  `TableD/blender/lock_toy/LOCK.md`.
- **Photo-projected detail normal map for a sculpted toy** (the user approved it on the TB sculpted toy 2026-10-06 after a
  feasibility agent advised against it: build a TRIAL sheet and let the user judge before ruling it out on paper). Project
  each owner photo through its fitted camera onto the UVs, band-pass the luminance at fine scale (0.025-0.2 in), mask
  patches of another material per photo, soften very dark / bright marks (glints), prefer the
  most head-on-lit photo per region, blend onto the scan map; no zeroing at UV seams. VLM bakes it into base + lightmaps
  (`bake_normalmap` OFF). Script: `TableB/blender/toy/_build/b7b_photo_normal.py`.

## Notes for the next table
- OPEN: only one mechanism has run end to end; expect this recipe to change on the second.
- Figures and static toys (TA figure, TB toys) have per-table folders but no shared method beyond protocol.md.
