# Recipe: wire ramp / wireform (manual CAD + posed photos -> Blender model, VPX collision mesh, ball-run test)
Status: proven. Proven on: Table A toy loop 2026-09-24 (exploded CAD page); TB left wireform 2026-10-01 (no CAD
page, cage branch); TB right wire 2026-10-02; Table D 2026-11-13 (video only, centrelines). Chrome bake variants: OPEN
(not verified in this pass against the TB 4K bake). Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- Any welded wire ramp, habitrail or wire cage: rails, guards, ribs, straps, braces, legs, drop-through ends.
- Not for plastic or formed sheet-metal ramps (`recipes/plastic-ramp.md`), nor for wire stand-ins from the parts library
  (`recipes/hardware.md`).
- Wireforms are custom per table (the user 2026-09-24): reuse the construction vocabulary (how the maker builds ribs, joints,
  feet, end cuts, drop ends), never another table's shapes. Catalogue + close-up checklist:
  `the author's notes (not included)`.

## What it produces
- A standalone `.blend` rebuilt from scripts: rails swept along a banked path by a geometry-nodes rig; hardware as tube
  polylines with weld beads (straps, ribs, braces, legs with J / eye feet, toy mounts); posts, nuts, washers; one camera
  per posed photo; an optimised bake mesh with strip UVs.
- Checks: the model rendered from every posed photo's camera over the photo; CAD overlays (side + plan); region
  before / after sheets; a drop-end clearance check; measuring sheets (model + inch ticks drawn into each photo).
- VPX: a low-poly invisible collision mesh as separate OBJs by function + a plain-words README for the table author; a
  change list for the table's objects; a ball-run test with results and clips.
- Hand-off: a JSON of each end that meets a neighbour (canvas in / Blender m / VPU).

## Inputs: collect first (in this order)
1. **The retailer product shot by part number** (census + topology; `protocol.md` section 1).
2. **The manual.** Read it on day one.
   - Exploded wire-ramp page: the maker's CAD in a parallel projection, VECTOR. Export as SVG (`pdftocairo -svg -f N -l N`):
     a raster render clips parts the vector keeps.
   - Parts list: mount washer and nut, wire part numbers.
   - Playfield plan page: register it by control points (30+ insert shapes), never by an assumed scale or a page formula
     (TA's was stretched 8.7 % along the table). Raised wire needs a small perspective correction: say it is empirical.
3. **The user's close-ups, before the first build.** Ask by name for: the part out of the machine, top-down and side-on; both
   ends; **every free wire end** (where it stops, how it's cut); every rib, rung, strap and weld joint, including where a
   rib meets stacked wires; every leg and foot (what it clamps to); **both ends of every brace**; the drop-through end
   straight down with the ball in it; the entry plate. Posed forum photos are too soft for thin ribs.
4. **Posed owner photos** with recovered cameras (step 1) and **ruler shots** if an owner
   measured heights.
5. **A real gameplay clip** of the ball on the part (ask early): the best held-out check for speeds and the drop end.
6. **The VPX table's wire ramps:** a first guess for the PLAN only. Collidable `flat` / `two_wire` ramps are a flat floor +
   2D walls; `one_wire` ramps are drawn rails. Heights, post heights and part counts are the author's guesses (TA: plan
   right to ~0.1 in, heights ~1.5 in wrong, posts 0.5-0.7 in short).
7. **Scale for free:** the ball is 1-1/16 in in every photo. Take the wire gauge from the CAD (an orthographic drawing's
   tube silhouettes are exactly one diameter apart at any angle), not from chrome photos (edge pairs lock onto reflection
   bands). Stern defaults to confirm per part: 0.135 in (10 ga) wire, bottom rails 0.62 in apart (centres), 3/8 in posts.

## Steps
1. **Photo cameras.**
   - Mosaic registration -> homography -> pose. Refit locally in a window round the part (global poses are 0.3-0.4 in off
     at the ends). Views that disagree by ~0.3 in show pose error, not geometry: prefer the fit that agrees with most
     views and the rulers.
   - Check what a reference shows before posing it (a "top-down crop" may be the part lying loose on the playfield).
   - A web screenshot may be a crop of a photo you already posed: SIFT it against the posed photos first and reuse that
     camera. Screenshots and cropped forum photos have an off-centre principal point (elevated wire lands ~0.5 in off):
     fit f + principal point to known elevated geometry, then PAD the photo so the principal point is its centre.
   - Near-top-down frames: f is unobservable; use the view for plan only.
   - Done-check: posts and plastics drawn into each photo. A view calibrated on the model can't vote on the model.
2. **CAD cameras.**
   - Fit an orthographic camera to the exploded view (azimuth, elevation, roll, scale) on clear points spread over the
     WHOLE part (rail ends, feet, loop turns). Check the page isn't stretched (callout circles are round); take the roll
     from vertical legs; start from a hand-picked view family.
   - **Fit with fixed correspondences, never nearest-line chamfer** (chamfer aliases in a wire bundle and the camera
     absorbs the model's error). Track each model curve along its OWN tube from a few hand anchors: accept a candidate
     only within 20 deg of the curve, gate a few px, skip ambiguous spots; add tip features (hairpin extremes, U tips).
   - **Know what each drawing sees.** A side-ish exploded view is the height and bank witness; the plan page is the plan
     and spacing witness; neither sees the playfield level (rulers give absolute height). A view can't see along its own
     axis: tie each piece to a section plane, a rail it's welded to, or the plan before believing it.
   - Stern's symbols: a thick ellipse is a flat end face; a dome plus a thin tangent circle is a bend turning along the
     view axis, not an end.
   - Done-check: residuals (TA 0.39 px median over 1111 samples). If the model misfits the CAD, test camera and model
     separately. Where two CAD views disagree and the photos are flat, record it as open.
3. **Path and heights.**
   - **Plan = straight lines + tangent arcs only**, fitted to the CAD bundle (a raster plan draws each tube as two
     silhouette lines: use a multi-line template). VPX drag points are only the start. The first inches come from the
     NEIGHBOUR's exit hand-off, not from cluttered CAD there.
   - **Heights:** from the CAD side view + rulers + photos, as a level base + a cubic B-spline with one knot past each
     free end (knots that stop short pin the end to the wrong height). Not the VPX heights plus bumps.
   - Add a bending penalty and fair: where the evidence can't tell, the smoother curve wins (chrome shows every wobble).
     Never interpolate a height across a long gap with no evidence; a gentle monotone profile is the default.
   - Ruler shots: correct for parallax (ray through the rail pixel onto that rail's plan). Reading by eye overstates the
     height (TA: 4.5-4.9 in by eye, 4.02-4.73 corrected). Post heights the same way (rays through top and bottom pixels).
   - Flat fits drift with their start: refit from the last accepted answer, record which prior decided, snapshot fit
     files BEFORE a refit. Where a score is flat, a hand-measured scale-free ratio decides.
   - A later registered scan: fold it in as smooth corrections along s applied AFTER the bank / tilt; keep `s` as the
     label; then rerun the collision chain with the new path passed to EVERY script.
   - Done-check: ruler table within sigma, per-view edge distance, region sheets vs the previous version. Score the region
     in question per view: whole-ramp medians hide local disagreements, and sharp views outrank blurry ones.
4. **Section (bank and rail positions): solve it wire by wire.**
   - Nearest-edge scoring can't tell close wires apart (TA: it fitted a loop at 19-25 deg instead of ~60 deg).
   - Solve stations with explicit correspondence: read the wire crossings by hand on crops with NO model drawn; solve over
     EVERY wire -> rail assignment with a free pose shift per view; the winner must clearly beat the rest; physically
     impossible ones (a guard inside the ball) drop out. Mix a plan view with height-weighted views.
   - Physics (atan(v^2 / rg)) is a sanity check, not truth: a steep loop is a stacked-wire section at about the physics
     bank; open sections bank little.
   - Rig traps: twist mode `Z_UP` (MINIMUM drifts ~12 deg round a loop); the tilt sign flips with travel direction; never
     fade the bank while the rails spread apart (level first, then spread).
   - Done-check: a station table and the CAD side-view overlay.
5. **Topology: what each wire is, from the CAD and close-ups, never inferred.**
   - Ask of every wire: does the ball ride it, or does it guard / roof the ball? Wires too far apart to carry a ball, or
     welded under an arch, are guards. A wireform can include a cage nothing rides.
   - Guards run straight to a flat, bevelled cut end. A rung is a SEPARATE straight wire welded to the rails it crosses;
     a guard doesn't wrap into a rung. A survey's "one wire with a sharp knee" is suspect: check a close-up and the CAD.
   - A flat formed strap under the wires that is absent from the product photo is a TABLE bracket: list it for the
     table's blender-ops thread, do not model it as part of the wire.
6. **Hardware.** Start from the hardware list the user checked (`protocol.md` section 1) and build each item with the shape
   recorded there.
   - Straps and ribs are U / V bends with straight legs, small bend radii and weld beads at real joints only; never round
     hoops; placed where the drawing and photos put them, not at a fixed pitch.
   - Build a strap as a BELT round the rail sections: in its section plane, straight runs tangent to consecutive rails
     on their outside, bent round each at rail + strap radius; fit only its s to the drawing.
   - Braces hook the rails at their ends; they don't end loose. A rib where a loop starts may be a J strap round all the
     stacked wires.
   - Legs end in J-hooks, eyes, or open elongated hooks with a return prong, clamped under a post's nut + washer: model
     the nut and washer. VPX post heights are guesses: a foot's height on the CAD gives the real post top. "Two ribs close
     together" near a foot may be one hairpin whose cross runs lead to the foot.
   - Don't model a part no drawing or close-up shows. Check which shape an oblique photo can see before trusting a
     survey's labels.
   - When a part is reshaped, remove its old weld beads. Hardware lives with the object it belongs to (post washers and
     screws are not wireform hardware).
   - A swept tube needs a clean centreline: a joint that doubles back gives a zero tangent, NaN vertices and atlas-sized
     UV islands. Build joints tangent-continuous and assert no duplicate points.
   - Done-check: per-part CAD residual, plus per-item pairs (each list item's close-up crop next to the model from that
     photo's camera), gone through item by item before the user sees it.
7. **Drop-through end.** Drop ends differ per table: settle the type with the inspector before building (a product photo
   from above hides a lower ring under a hairpin).
   - Design from the ball first. Keyhole type: rails -> small fillet -> circle, so the clear opening = circle - wire; take
     the bulb / neck ratio from a straight-down close-up; keep the clear opening a hard bound in the fit and never relax
     it to follow a drawing (TA: >= 1.15 in; a 1.10 in bulb caught the ball).
   - Ring type (TB): supports end; a guide wire closes in a U hairpin above (the stop); a separate ~300 deg C-ring at
     support level is the opening (0.03-0.06 in per side). Small parts the cameras can't resolve: use scale-free ratios
     (ring diameter / rail spacing in two photos).
   - Done-check: the largest clear circle on the EVALUATED mesh beats the ball (1.0625 in). Calibrate the check on a known
     case first.
8. **Blender build** (headless `--factory-startup`).
   - Resample the path densely (1 mm) and place every rail vertex by Sample Curve in the banked frame. Never offset
     Bezier control points (the parts-library `Wire Ramps` rig lumps and tangles at high curvature).
   - Curve to Mesh: the radius goes in its **Scale** input (5.2 ignores the curve radius). Rail Start / End are fractions
     of the path's 3-D length, not the plan length (`gotchas/modelling.md` "Geometry Nodes Sample Curve (LENGTH) / Curve Length work on the curve's 3-D length").
   - **Every free wire end is a flat cut with a 45 deg chamfer, never a dome** (TA 0.015 in on 0.135 in wire, capped at
     0.45 r). Make it in the generators so every part gets it; check end rings on the evaluated mesh.
   - **Bake mesh:** rebuilt from the path: rings every 6 deg of turn or 0.002 in sag (15 deg on bends under r 0.4 in),
     10 sides rails / 8 hardware (TB: 19.8k tris from 179k, no visible faceting). Each tube unwrapped as one straight
     strip (U = arc length, V = circumference), seam on the underside, cross cuts at rib contacts and every 40 deg of
     turning or 1.5 in on bent struts, shelf-packed at ~170 px/in. Check with a checker render and a part-level test bake
     shown flat (emission) before any VLM bake. One UV layer named `UVMap`.
   - Bake prep runs WITH user prefs so VLM is registered. Keep a cache per version and one rebuild-chain script.
   - Done-check: look at every photo overlay. A report of green numbers without a look has been wrong before.
9. **Hand-offs and the VPX change list.**
   - The end JSON for the next part. A part riveted to the neighbour is the neighbour's: publish your side, adopt theirs.
   - Change list: heights, drag-point z, which VPX ramps go non-collidable, table walls that fight the real part. Ramps
     that share a drag point change together. Once the bake is in, VPX wire-ramp visuals go Visible off.
   - VPX wire-ramp facts (vpinball source): a `flat` / `two_wire` ramp is a flat floor 20 VPU wider than the wire spacing
     with 31 VPU walls; ball centre = floor + 25 VPU; floor height runs height_bottom -> height_top by length plus each
     point's Height Offset (Catmull-Rom). VPX ramps can't bank.
   - Where a VPX two_wire ramp already follows the real part (no banking, no drop-through), keep it. Build a mesh where
     the part banks, loops or drops through.
   - Install is a clash loop with the table's blender-ops thread (cabinet wall, plastics' undersides, post bases, board
     pockets): expect a few short rounds; send each fix as one md5 pair.
10. **VPX collision mesh: LOW-POLY BY DEFAULT** (the user 2026-10-01: more collision geometry usually means more problems,
    and the table's playability author has to be able to tweak it).
    - Build from flat planes, not round tubes. **Trough:** a V of two planes, each tangent to the resting ball where it
      touches a rail (keeps the rails' self-centring; a flat floor loses it). **Guards:** strips tangent to the ball, on
      the visual guides from s 0. **Drop end:** walls / a flat stop wall as its own primitive. **Entry:** the neighbour's
      plate from its hand-off.
    - Deliver separate OBJs by function (trough, guard_L, guard_R, entry, stop, drop ring) with stations only at the ends
      of straights, every 3 deg of plan turn, and where bank or slope changes (TB: 1,237 tris; ride, sit and landing the
      same as the dense mesh, arrival speed ~5 % lower).
    - VPX facts: triangles are one-sided (normals face the ball); every triangle edge becomes a HitLine3D and every
      vertex a HitPoint; a facet crease above ~5 mm/s normal speed is a full-friction collision. So: no edge or vertex on
      or along a contact line, no free edges near the ball path, flush hand-overs.
    - **The dense mesh is an A/B reference, not the deliverable** (contact bands, lengthwise lines <= 0.02 in apart on
      twisting planes, creases <= 0.3 deg on straights; 25-36k tris). Build it only to measure what the low-poly one
      costs; try an in-between only where low-poly costs something, and report what each step buys.
    - **Entry from the feeding part: design for the off-centre fast ball** (it leaves a plastic U riding the outer wall,
      TA 0.36 in off axis). Turn it sideways, never up: near-vertical lead-in walls continuing the feeder's walls,
      recessed into the guard planes over ~2-3 in; run the floor out to the walls; ease the drop off the feeder's floor
      over ~1.5 in. Check with LANES up to ~0.45 in off the axis with the neighbour's mesh loaded, not a centre profile.
    - **Drop-end feel:** an end stop as its own primitive with Overwrite physics (e ~0.12, friction 0.15); a flat end wall
      square to the axis (a round end ~0.04 in bigger than the ball runs it round like a hairpin); optionally a funnel
      plate under the opening with a hole of radius ball + ~0.9 VPU (the margin sets the sit: 0.6 VPU 294 ms, 0.9 201 ms,
      1.2 115 ms). VPX could not reproduce a ~0.2 s sit in a drop RING with any geometry tried (0.06-0.13 s): recommend a
      kicker (catch, short timer, kick down) to the table author; their gauge is a radius-25 kicker with the hole slightly
      bigger.
    - Done-check: the resting ball touches both planes to 0.005 in; the drop end drops the ball and the neck catches it;
      normals; gaps (ray test); entry lanes; no physics overrun.
11. **VPX ball-run test:** `recipes/ball-tests.md` (test tables with the whole change list, shot plan, the 1 ms log, limits,
    reading one ball, clips, the playable PLAY / SHOW copy). Wire-specific points on top of it:
    - Starts: on the feed and at the wire start, plus balls started at rest on the wire; the slowest shot that still makes
      the feeder. Measure the feeder's exit conditions with the old placeholder OFF.
    - Judge also: where the ball drops at the drop end and how long it sits; hops at each hand-over; energy lost per collider
      type (triangles = creases, lines = seams, points = vertices); a collision-vs-visual departure table in inches.
    - Before a run, check the arriving ball line against the middle rail of a three-rail arch: the middle rail must sit clear
      on the far side or the ball takes the wrong channel.
    - A wire hand-off's z is the ball CENTRE line; a VPX ramp's z is the floor: subtract 0.53 in (25 VPU).
    - Showing the part in VPX without a bake: the optimised mesh as a visible non-collidable primitive with a table metal
      material (the SHOW variant).

## Checks (protocol.md Modules: Core + Wire + Ball path, + these)
- Drop end: clear opening vs the ball on the evaluated mesh.
- Crossings: a ball on any ramp passing under the part vs the part's rails, on the evaluated mesh.
- Overlays: CAD side-view + plan per version, and region sheets vs the previous version.
- Measuring sheets: positions along s read off the photos; pixel picks in 2+ views triangulated. Ask for 3+ views where
  rails bundle; pair points across views only when sure they're the same feature, and check each in a third view.
- Collision: all mesh checks PASS. VPX: the limits in `recipes/ball-tests.md`, TEST >= BASELINE, the hand-over hop, the per-type loss split.
- Bake: one UV layer named `UVMap`, 0 overlapping texels, closed meshes.

## Traps
- VPX heights trusted (1.5 in off): rulers, photos and CAD first; VPX is a plan hint.
- Manual found late: its vector page settles loop, gauge, ribs, legs and mount in two rounds.
- Hardware from soft forum photos: ask for the close-up list before building.
- V ribs built as U's because the belt builder makes a U: compare rib by rib against close-ups.
- Rounded end caps, guards wrapped into rungs, braces ending loose: defaults are flat bevelled ends, separate rungs,
  hooked braces.
- A neighbour-owned part (lip plate) triangulated from weak picks: take a hand-off from the owning thread.
- Keep the fit's view list, the camera list and the rendered-overlay list in sync, or fitted views go unlooked-at.
- Every rebuild rewrites the check and cache folders: subagents reading them copy their sources first.

## Variants
- **No exploded CAD page** (product shot + the manual's raster plan + posed photos + ruler photos). What changes in the steps:
  - Step 2 (CAD cameras) is skipped. The plan comes from the raster plan page, re-registered on 30+ insert shapes (0.004 in median; the
    page's own scale formula was 0.05 in off). The first inches come from the NEIGHBOUR's exit, not from the cluttered plan there.
  - Fit the plan as straights + tangent arcs to the raster bundle with a multi-line template (the raster draws each tube as TWO silhouette
    lines): one build gave 5 straights + 4 arcs at 0.002 in median.
  - Heights come only from the posed photos and ruler photos cast by ray onto the plan curtain (see Inputs 4); a ruler standing in front of the
    wire reads 0.1-0.25 in high by eye.
  - Step 4 (section solve) has no CAD overlay done-check: hold some posed photos and the rulers out of the fit and check against them.
  - Topology still comes first from the retailer product shot by part number plus the fresh-agent inspection (`protocol.md` section 1 "Before
    the first detail build"). Worked example: the TB left wireform folder (Reference implementation).
- **Video only, no CAD, no owner photos** (centrelines only): trace each bundle in a solved near-top-down view, vote the
  height along each plan ray over the sharp frames of a solved walkaround (colour mask of the wire), DP-smooth along the
  run; hidden runs get a plan guess + joint lateral / height vote clamped inside the cabinet. Error estimate =
  left-frames-only vs right-frames-only profile. Expect 0.24-0.34 in on open runs, 0.8-1.0 in where bundles stack. Gold
  wires on dark art mask easily; black wires don't. `TableD/blender/wires/scripts/gpheights.py`, `wplane.py`.
- **Formed sheet feeder under the wire:** `recipes/plastic-ramp.md` "Variant: formed sheet metal". The wire's rails rest
  on the feeder's flange; the feeder is the anchor.
- **Chrome wire in a VLM bake** (OPEN: which variant shipped in the TB 4K bake is not recorded; look at that build before relying on this). A = projected, no UV,
  chrome material: stretches down the sides and freezes reflections. B = unwrapped chrome (`use_bake` +
  `no_mesh_optimization`). C = B's mesh with a satin proxy (metallic 1, roughness 0.45) so lightmaps record arriving
  light, plus a VPX metal `vpx_material` and `use_static_rendering = False` so VPX draws realtime metal. Keep path and
  helper objects out of `VLM.Bake`.

## Notes for the next table
- Realistic target: three rounds (CAD + close-ups first build, detail corrections, polish) and one VPX run plus one
  after collision changes. TA took ~12 rounds; about half were avoidable (Traps).
- One wireform per session. Copy the `ta_wire_*` / `tb_lw_*` scripts as a template; they hold one table's geometry.
