# Part protocol: one brief, a self-critique loop, one review

Every modelled part on every table follows this, whatever its type.
- The user touches a part **twice**: the brief, and the final sheet.
- In between, the part's session builds, scores its own work against the references and fixes it.
- It asks the user only under the stop-and-ask rule (section 3, step 6).
- Machines: see SKILL.md "Machines". Models for subagents: use the stronger model for first-of-kind or judgement work. Neither is restated here.

Terms: **thread** = the one Claude session that owns a part, with its `CHECKPOINT.md`. **blender-ops** = the session that owns the
table's main VLM file (installs parts, renders, bakes); find it in the table's root checkpoint, WORKING SESSIONS. **provisional list** =
every estimated value in the hand-off JSON. **VPU** = VPX units, 47.06 per inch.

## 1. The brief (the thread drafts it into the part's CHECKPOINT.md; the user reads it once)

1. **The part in one line:** manual section + part number + edition, and what it does in play (ball path, toy, cover).
   Confirm it is the right physical part: match the manual section to a photo the user agrees is the part, and check the edition.
   Retailer shots of removed parts are often the Pro part.
2. **References:**
   - The manual pages (CAD views).
   - **A retailer product shot searched by part number, BEFORE the gallery sweep** (Stern's EU spare-parts store, Marco, Pinball Life:
     the loose part on white, near plan view). It is the census: every wire, rib, leg and foot, and what is welded to what.
     Marco blocks automated fetches: ask the user to save theirs.
   - The photo set: 25-40 photos, not a handful. Sweep by LOCATION as well as by the classifier's tags, look at every candidate
     (classifiers mix up left and right), and tag each by section, angle, edition and landmark count (4+ playfield landmarks = its
     camera can be recovered). A sweep's "that is a different part" needs two views before it is believed.
   - A finished sibling to copy from: another table's part, a look kit, a parts-library item.
3. **Close-up shot list for the user:** both ends, every attachment point and post, bent metal, anything not clear from two angles; name
   each photo wanted. Plus scans of any flat plastics or decals the part carries.
4. **Hardware list:** every rib, strap, rung, brace, foot, mount and free end, with its shape (V, U, J, eye, flat cut), what it
   attaches to, and the crop that shows it best. Shapes come from the crops, never from a generator's default.
5. **What the user already knows:** one paragraph in their words.
6. **Modules** (section 7) and **acceptance:** the modules' default limits, plus any override with its reason.
7. **Budget:** where each job runs and the API spend cap.
8. **Deliverables:** blend, collision (if the ball touches it), hand-off JSON with its provisional list, the critique sheet.

The user's one decision: "build it", or a correction to the brief.

### Before the first detail build (each of these cost 2-3 rebuilds when skipped)
- **Topology inspection by a fresh, read-only agent.** An agent that has built nothing answers from the full-resolution photos: how many
  pieces, where each starts and ends, what is welded to what, what the ball rides and what merely guards it. Output: a findings file
  with annotated crops, each claim marked seen-in-2+-views / 1-view / inferred. Repeat it for any sub-assembly the builder does not trust.
- **Photo-camera overlay before the first critique round.** For any part checked against posed photos, render the model from each photo's
  OWN camera and composite it over the photo (`TableA/blender/wireforms/ta_wire_common.py` / `ta_wire_cameras.py`, `blender_camera_params`).
  It was built last on the TA toy ramp and was the fastest check for both the user and Claude: make it part of the first build. [TA]
- **Anchor to the neighbours first.** Agree with each adjoining part's thread which side is the anchor at the joint (the one pinned by
  surveyed features wins) and build from that, not from your own photos of your end.
- **Settle the bake mesh before bake prep** (every part that gets baked): the polygon budget, built from the path data (rings by turn
  angle / chord sag), never by decimating; the dense model stays as the remodel source. The UV rule: long continuous strips, seams
  underneath or behind, cross cuts only where the sheet forces them. Check its shipped cost (x lightmap count) and island count against
  the VLM bake recipe's pre-bake budget gate.

## 2. Evidence rules

- **Ranking** (what wins a disagreement): exact CAD views in the manual > photos with recovered cameras > manual top-view line art >
  the VPX table's objects (the table author's guess) > photo tracing by eye. What the real machine's owner says overrides our blend:
  apply the difference and tell the user.
- **Heights and profiles: measure the table author's existing mesh first.** A placed VPX mesh gives exact heights in table coordinates;
  photos at unknown angles only rank them. Judge heights only in a camera-matched view, never by eye on an unmatched render.
  When the user roughs a fix into a file, ask them to save it and section their mesh; don't re-derive it from their screenshot.
- **Ruler photos get a camera, never a reading by eye.** Recover the camera from the playfield art plus the rule's ticks as off-plane
  control points, then cast each feature's pixel onto its plan curtain. A rule standing in front of the part reads 0.1-0.25 in high by eye.
- **No measurements? Use an internal scale bar** (the normal case). Two features on the part whose 3D separation is already known give
  px/in directly, with no camera refit and no assumed plane (0.014 in agreement with a CAD drawing on first use). Do NOT back-project a
  traced outline onto one assumed plane: an isometric displaces every off-plane point and returns a plausible wrong size. An outline
  that spans a bend is lifted onto a real surface or scaled by a bar.
- **Verify against a held-out source.** A dimension taken from one manual page is checked against a photo, the owner's ruler or a
  sibling part, never against that page again. The worst case is circular: a lift iterated against a surface taken from the thing
  being corrected.
- **One change per measurement.** Change one thing, re-measure, record which change moved the number. A fix that does not move the
  number is information: say so instead of stacking another.
- **Occluded geometry comes from the part's own symmetry.** Most ramp hardware is mirror-symmetric about its centreline: mirror the
  traced visible half in the MODEL frame about the centreline plane, after the lift. Mirroring in page space needs a guessed axis and
  returns a plausible wrong shape. Record which half was traced and which mirrored.
- **Retrieval is a step.** A 5,000-photo gallery is not evidence until someone opens the photos of THIS piece and names them.

## 3. The loop (the thread runs it alone)

1. **Build** from the script (parameters only; fold any hand edit back into a parameter).
2. **Critique sheet:** the fixed views of every module the part uses, the same views every round.
3. **Score** each view 1-10 against its reference, one line of reason each. 10 = indistinguishable; 8 = differences only a measurement
   would settle; 5 = a visible wrong shape; 2 = wrong part or broken physics. Open every render and pair yourself: a whole-part overlay
   hides small shapes.
4. **Fix** the 3 worst (view, where, what, which parameter), rebuild, re-score. One line per round in the checkpoint.
5. **Done gate:** every view >= 8 and every acceptance line passes. Then:
   - **Independent review:** an agent that did not build the part scores the sheet, re-derives two or three key claims from the photos,
     and counts ribs / legs / feet in the product photo against the model. A reviewer score under 8 sends the part back to step 4 and
     counts toward the 3-round cap.
   - **Re-review after every shape-changing round.** Silhouettes agreeing within pose error is not form: builder, reviewer and lead
     scored 7-8 on outlines the owner scored 5-6. Reviewers are told the owner's past ratings and report problems first; the lead opens
     the full-resolution photo|model pairs and 50 % blends before sending anything.
   - **One unscoped difference hunt before the final sheet:** a fresh agent with NO ask list compares the render to each fitted photo
     (50 % blend, outline overlay, flicker) and lists every difference. A reviewer given an ask list scores the asks and misses the rest.
     Angle and size advice must say whether it is apparent (in the photo) or 3D.
   - **When cameras come from playfield art,** pose error of 0.1-0.4 in at part height caps most posed views at 7. The gate is then:
     the independent reviewer finds nothing wrong in kind, residuals sit inside the stated pose error, and the sheet says plainly that
     the views are at 7. The builder's own scores do not count for this.
   - **The owner's eye overrules the judge's metric.** If a higher-scoring version looks worse to the user, revert by eye and tell the judges
     to weigh their stated preferences.
   - Then ONE sheet to the user: scores, the remaining worst items, the provisional list.
6. **Stop and ask the user** only when a fix needs a fact the evidence does not have, or after 3 rounds with no score gain. One question,
   one picture, a red circle.

### The gate has to be able to see the defect
- Ball runs, cage checks, closure and gap tolerances cannot see shape. A part passed 21/21 ball runs while being the wrong part.
- Every sub-part gets **one shape gate**: its render beside a NAMED reference photo, same angle, before it is called done.
- State which gate caught what. Never quote a behaviour pass at a shape question, or a closure number at a 3D-position question.

## 4. Running the loop with agents

- **Brief builders to loop to the gate,** not to stop after one round. Exception: an early side-by-side proof of a new method.
- **A fresh builder per stage,** started from the checkpoint and the path/parameter files, not one agent resumed all night (one builder
  resumed 17 times grew from 350k to 850k tokens of context). Stages: path + rails -> topology inspection -> hardware -> collision ->
  bake prep -> renders / sheet. The thread's main session keeps the judgement and reads only reports and a few images.
- **The builder opens its own images.** "Every file exists" is not a check. Every report says what was seen in each image and lists
  what was NOT opened.
- **Run the first ball test as soon as rails exist.** It checks the model as well as the physics (it found a 0.25 in start offset every
  photo check had passed).
- **Scripts that run on another host get one dry path that exercises the real code** (tiny size, few samples). Self-tests write to
  their own folder.
- **Show renders:** no depth of field at part scale, cameras fitted to each subject's projected bounds, world image for light and
  reflections with black to camera rays, exposure probed on the frame that matters.
- **Handing a batch to a cheaper model is optional, never the default.** It pays only for big batches of similar, machine-checkable
  items or a brief that will be reused; judgement-heavy jobs stay with the strong model.
  - The strong model decides first: look at the evidence for EACH item and write the brief as a decision table (item -> action +
    coordinates + tolerance). No "decide" or "if it looks like". Uncertain items stay out of the batch.
  - Stop clause: "if the photo/file doesn't match what is written here, stop and report that item; do not improvise."
  - The agent runs its own acceptance: a programmatic diff proving only the listed items changed, a crop per changed item, pass/fail counts.
  - Brief hard rules: read-only except its output folder; never overwrite a live file; never pkill / killall.
  - Inspect before using: diff it yourself, view the images, check against a source the brief did not use. Apply the result to the live
    file with your own script, backup first.

## 5. Sub-parts get the protocol too

Everything INSIDE the briefed part (flap, hood, protector, exit plate, brackets) is where builds go wrong: a flap built from a generic
rectangle helper survived five rebuilds because nothing asked what shape it was.
- **Sub-part register in the part's CHECKPOINT.md, before any is modelled.** One row per named sub-part (anything with a part number or
  a separate piece of material): what it is, its part number, the 2-3 specific references that define its shape (photo file names,
  manual page + stroke ids), and how its outline is obtained: `traced` / `from sibling` / `PROVISIONAL - no evidence`. No row, no build.
  "No reference shows it" is a valid row and becomes a close-up request.
- **Generic shape helpers are stand-ins.** A named part still wearing a helper's shape at hand-off is a defect; until traced it is on
  the provisional list.
- **Trace before you sweep.** If the manual is vector and draws the part, trace its outline first. A parametric sweep written first
  looks finished and nobody goes back.

## 6. Refine and close

### Refine pass ("refine X" / "more detail on X" / "focus on X", or `/refine X`)
For a part already built and approved, when the user wants one area improved.
1. **Scope = X only.** Find the part's files and which objects make up X; everything else stays byte-for-byte. Say in one line what X
   was taken to mean. If X belongs to another live thread, message its holder first.
2. **If the user said what is wrong, that is the brief.** If not, look first and tell them in one line what you found (or ask one question
   with a picture and a red circle).
3. **Register row** for X: its 2-3 best reference photos by name, plus any photo the user just gave. A retailer shot and the user's close-ups
   outrank the gallery.
4. **Topology inspection** of X when the question is what X IS; skip it when the ask is purely finish. Then a **feature table before
   any build**: every feature the photos show (edges, bends, thickness, corners, holes, fasteners, what touches what), each marked
   match / mismatch against a render of the CURRENT model from the photo's angle. Fix all mismatches in one pass. Moulded features
   (notches, pockets, screw seats) are recesses with soft drafted edges, not boolean through-cuts.
5. **Rebuild only X** from parameters, one change per measurement; rerun every check that can see X. If X touches the ball path, or the
   part holds, moves or releases the ball, the ball runs are NOT optional: until they are run the report says "geometry gates only, not
   ball-tested".
6. **Show ONE crop-versus-model pair** of X (before / after / photo) with what is still provisional. Update the hand-off (new md5s)
   and tell blender-ops if an installed object changed.

### Closing a part (make it cold-start ready; the session cannot be resumed weeks later)
- **Checkpoint = a cold-start page, not a log:** what the part is, status, where every file is, which inputs a human edits, key numbers,
  what is open / provisional / not built, who owns what. Move the running log to `CHECKPOINT-archive.md`. Update the part's row in the
  table's root checkpoint.
- **One rebuild command** (`<part>_rebuild_all.sh` + `REBUILD.txt`) that runs the whole chain from the frozen inputs, and a
  from-scratch proof: rebuild from an empty blend and compare object by object with the installed one.
- **The hand-off carries everything the installer needed to be told:** bake properties on the objects themselves, material names that
  match the library's, NoExp modifiers after everything the export needs, the provisional list.
- **Approved looks go into a kit** (`kits/`) before the session closes.
- **Stop what the session started** (servers by exact PID); say which viewing copies and staging folders remain.
- Later changes: a NEW part session or `/refine`. Blender-ops only re-appends and renders; it does not edit part geometry.

## 7. Modules (views + default limits; every part uses Core)

- **Core (any modelled object):**
  - Each posed photo's own-camera render composited over the photo (landmarks <= 0.05 in).
  - Overlays into the manual's CAD view (<= 0.03 in at fit anchors) and over the top view.
  - A crop/model pair for each hardware-list item and detail (post, screw, rib, tab, decal edge).
  - The look: a render beside a real photo under similar light.
  - Brushed-metal grain runs the way the photos show, carried by the main `UVMap` (U along the grain; kit `brushed-steel-look`). The user has
    flagged sideways grain on every table: check it before the first render goes to them.
  - Mesh hygiene: no folds or spikes (a pleat reads ~180 deg between neighbouring facet normals), Solidify offset = thickness, evaluated
    bounds (never modifier settings), `UVMap` present, each object in the collection it belongs to.
  - Deviation vs the previous version and vs the target, both directions, in inches.
- **Formed surfaces (plastic / metal ramps, halfpipes, guides):**
  - dz/ds along every edge line (floor edges, wall tops, flange edges): no jumps or waves. Every slope change is a listed bend with its
    evidence or a C2 blend whose peak slope is justified. Distance checks do not catch waves.
  - Clearance under every cover >= ball 1.0625 in + 0.05 in wherever the ball passes.
- **Wire (wireforms, rails):** rail fairness; entry lanes to +-0.45 in off the axis with the feeder loaded; nothing the ball meets head-on.
- **Ball path (any part the ball touches):** whole-path VPX sweep: the feeder, the part, the exit neighbour and every cover over it, each
  as the neighbouring thread's collision mesh; playfield shots at a speed sweep with aims varied (runs are deterministic).
  - >= 90 % reach the hand-off within 2 VPU.
  - Lift (ball bottom - model surface) along each trajectory <= 0.1 in, except declared flight zones. The made-it count never passes alone.
  - No vz jump > 15 VPU per 10 ms at any transition (flap lip, flap end, blends, hand-over).
  - Timings within +-15 % of a real gameplay clip once one exists.
  - Method: `recipes/ball-tests.md`.
- **Sculpted / toys (figures, heads, buildings):** silhouette against >= 3 posed photos from different sides; proportions from known
  sizes (ball, posts, holes); poly budget for the bake; a simple collision proxy only where the ball can hit it. Compare at the photo's
  own pose + camera (a rest pose 4 degrees off made a correct shape read wrong for a whole stage). Method: `recipes/toys-and-mechs.md`.
- **Moving parts (flaps, diverters, drop targets, gates, moving toys):** pivot / axis from CAD or photos; range of motion; VPX movable
  name within the bake-part budget. Every stage re-renders every pose.
  - **No-touch rule for moving toys beside rails:** no geometry of the moving part may intersect or touch a fixed VISIBLE ramp or
    wireform anywhere in its used motion. Sweep every pose step (<= 1 deg yaw, <= 2 deg tilt, jaw 5 deg); clearance >= 0.01 in,
    < 0.005 in = touching. Flexible cables may be hit; post plates and neighbouring plastics are reported only. A pose that delivers the
    ball but breaks this FAILS: clamp the envelope.
- **Hardware (posts, screws, brackets, optos, spacers):** matches a parts-library or catalogue part; seated on its hole (<= 0.03 in);
  height stack from the manual or a close-up; lives in the object / collection it belongs to.
- **Parts in bulk (flat plastics, inserts, playfield art):** a review gallery is the critique sheet. A small LOCAL web tool (nothing
  uploaded), one card per part with the source beside the result (lit + unlit crops from the bake camera); everything is approved unless
  the user flags it with a note or a dragged box (`review.json`: status, note, normalised markers). One contact-sheet tile per marker; fix
  shared causes before per-part overrides; show it once, when every part exists.

## 8. Calibration set (checks the critic, not the part)

A critic that passes a known-bad case is broken. Score these before trusting the loop on a module:
- BAD: TB left ramp v1: the mouth profile (`TableB/blender/left_ramp/_checks/v1/mouth_profile_v1_vs_v1c.png`) and the run
  `reference/calibration/tb-left-ramp-BAD_20260928-174138_TEST.full` (every ball airborne up the entry leg, "20/21 made it"). Also: a
  ramp side line from a B-spline fit (slope waves); a wireform run with a placeholder wall still collidable; wireform ribs built as U's
  where the photos show V's.
- GOOD: TB left ramp v1c: the same image and the run `reference/calibration/tb-left-ramp-GOOD_20260929-004826_TEST.full`; the approved
  TA toy ramp and wireform.
- The two runs were recovered from home-server on 2026-11-16 and now live in the skill so a machine rebuild cannot lose them.

## Original tables
With no real machine to match, the evidence ranking becomes: how it plays > the user's approved drawings and decision register > concept
art. Where a check asks for a manual page or an owner photo, use the approved drawing. Real parts (posts, wire, standard inserts) are still
checked against real parts.
