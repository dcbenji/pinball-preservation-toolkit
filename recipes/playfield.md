# Recipe: playfield board (bare scan -> outline, holes, cut policy, live Geometry-Nodes board, into the VLM file)
Status: proven. Proven on: Table B 2026-09-24 (bare 600 dpi scan); Table A 2026-09-24 (no scan: VPX table +
manual + blueprint). Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- The wooden board itself: outline, every through-hole, which holes are cut, the plywood look, and its merge into the
  table's VLM file. The art on it when there is no scan: `recipes/playfield-art.md`. Inserts: `recipes/inserts.md`.
- Script names in the steps (`tb_pf_*`) are the reference implementation's; their constants are that table's.

## What it produces
- `outline.json` (the wood outline) and `holes.json` (every through-opening: class, fit, confidence, `cut` +
  `cut_reason`, `zone`, matched GI light / rollover), in scan px and inches. The source of truth for every mesh.
- The live blend `<Table>-playfield-live.blend`:
  - `PF · Outline` (one closed 2D Bézier); `PF · Holes cut` / `PF · Holes not cut` (one 2D Bézier per hole,
    `H228 · opening` …);
  - `PF_Playfield_Live`: an empty mesh + Geometry Nodes solid → rim Bevel → Smooth by Angle;
  - materials: the scan art on the top faces, Z-driven plywood on walls and bottom;
  - two UV maps on the top faces: `UVMap` (VPX canvas layout, active) and `ScanUV` (scan px).
- A true-scale SVG (1 unit = 1 in, a layer per hole class, a one-click `cut-shape` compound path).
- The scan at 300 dpi as the Blender texture (textures are capped at 16384 px on the GPU).
- Reports: the scale verdict, the scan ↔ canvas registration with every game item matched to its hole, the ply palette,
  check images in `_checks/`.
- Handoffs: the scan → canvas transform (for the insert work and the integration); a list of table-side mismatches for
  the VPX table's authors (report only).
- Optional: the static two-object mesh (TA structure, `tb_pf_build.py`), kept as a reference.

## Inputs: collect first
- A bare, unpopulated playfield scan at ~600 dpi of the whole board. A tight crop hides edges: the image border then
  stands in for them (flagged `hidden`).
- A tape measurement of the real board: width, centre length incl. tabs, each long edge to its notch (TB:
  `~/pinball/TableB/scans/playfield/playfield_measurements.png`). The file's DPI tag is not evidence
  (gotchas/scans-art.md "DPI tags lie").
- The VPX table (`vpxtool` extract): canvas size, playfield image, game items (flippers, bumpers, triggers, kickers,
  `GI_Layer` lights).
- The board's construction (pinballmakers.com, Construction): Stern = 17/32 in raw Mapletop, sanded to a finished ½ in
  with the inserts in; 7 plies (a hard-birch face ply each side + 5 inner).
- **The user's decisions, asked before the first build:** the cut policy (TB: their ⅔ rule, step 5; the shareable default is
  "cut all but pinholes"), snap diameters to nominal or keep them measured, model recessed routs or not.

## Steps
1. **Scale** (`tb_pf_outline.py` → `_cache/scale.json`). Sub-pixel dark-to-wood crossings on every 8th row / column of
   the left, right and top edges; widths along the board; line fits for straightness and bow. Compare px/in per axis
   with the tape. Independent checks: the round holes' x / y extent, later the registration's full-affine sx / sy.
   - Check: is one uniform px/in justified? TB: 600.2 (x) and 600.2 (y) against tape read to ±0.1–0.5 % → 600.0 both;
     round holes x/y median 1.000; edges rms ~2 px, max 7 px over 45 in (not warped). A PTGui stitch shows as
     0.01–0.02 in steps on straight edges: treat them as one edge.
2. **Outline** (`tb_pf_outline.py` → `outline.json`). Wood-vs-backing mask at 150 dpi, refined at 600 dpi in a band →
   contour → straight runs as total-least-squares lines (stitch jogs ≤ 0.02 in merged) → the long edges from step 1's
   sub-pixel fits → every corner a tangent fillet with its radius fitted to the scan (floor 0.05 in). Tabs, notches
   and the shooter slot belong to the outline.
   - Check: residual raw contour → fit (TB median 1.5 px, p95 5.3 px; the worst only where the wood hugs the image
     frame), the 600 dpi corner zooms, notch and tab positions against the tape.
3. **Holes** (`tb_pf_holes.py` → `holes.json`). Candidates = dark, smooth components in the scanner backing's warm
   brown with a bare-wood ring round most of the rim (Stern leaves the wood unprinted round every rout; printed rings
   and letters sit on ink). Refine each at 600 dpi: the edge is the 50 % contour between the backing and the local
   surround (30 % / 70 % give the rim's softness). Fit a circle, a stadium slot, or traced Béziers (TA plastics method:
   min radius 0.05 in, potrace, `ta_bezier_fit`, long straight runs snapped to lines). Class pilot (< 0.10 in) /
   round / slot / opening.
   - Printed art that passes the tests goes into `EXCLUDE` boxes in the script; counterbored holes are refit to their
     dark core. Never hand-edit `holes.json`: the next run overwrites it.
   - Blind pilot holes (light bottom) and recessed routs (grooves, pads, counterbores) are not through: not listed.
   - Candidate tests besides the wood ring: the colour is the backing's (TB G/R ≈ 0.5–0.65; printed black ink is
     neutral, see-through inserts are coloured); not ring-shaped (printed rings, insert borders), not a thin band,
     round if tiny; at 600 dpi the interior is backing-dark and backing-coloured. Circle fits are robust (T-nut prong
     marks poke out of the rim). Where a routed wall / round-over ring shows inside an opening, the ring is the local
     surround, so the edge follows the inner black area, not the ring's outer edge on the top (TB H228: 0.05–0.08 in
     further in).
   - Check: `_checks/residual_150dpi.jpg` (TB holes: rms median 1.1 px), the zoom sheets, the rejected-candidates
     sheet, every low-confidence hole by eye. TB: 237 holes (196 high / 38 medium / 3 low confidence).
4. **Register scan ↔ VPX canvas** (`tb_pf_register.py`, report only). SIFT on the scan resampled to the table image's
   scale against the table's playfield image; RANSAC similarity and full affine; residuals binned along the board;
   every game item mapped into the scan and matched to its hole.
   - Check: TB 8683 inliers, scale 0.99997 canvas in per scan in, rotation −0.013°, residual median 0.010 in (a smooth
     ±0.02 in wave = a different stitch of the same scans); flipper shafts on the ½ in shaft holes within 0.012 in.
     List what disagrees (TB: a star trigger off the board, a shooter-lane trigger with no slot) for the table's
     authors; don't edit the VPX data.
5. **Cut policy as data** (`tb_pf_cutpolicy.py`). Named constants at the top; per hole `zone`, `cut`, `cut_reason`,
   `gi_light`, `rollover`. GI holes = round holes (or openings) within 0.40 in of a `GI_Layer` light; rollover slots =
   wire / star triggers inside or within 0.30 in of a slot, both through step 4's registration.
   - TB (the user's ⅔ rule): in the lower third (by hole centre) cut everything but pinholes; in the upper two thirds cut
     non-round openings, rounds ≥ 0.5 in, every GI hole and rollover slot, and leave small screw / post holes →
     102 cut / 135 uncut. Default for other tables and the shareable skill: cut all but pinholes.
   - Always run `tb_pf_holes.py` then `tb_pf_cutpolicy.py`, in that order.
   - Check: `_checks/cutpolicy_full_150dpi.jpg` (green cut, magenta × uncut, the zone line); every GI-size hole has a
     light and every rollover slot a trigger, or a reason (TB 27/28, 7/10).
6. **Ply colour from the scan** (`tb_pf_plysample.py` → `ply_palette.json`). Patches of routed, unprinted wood (pocket
   floors, the shooter-groove floor, the routed wall ring inside a big opening), trimmed to 2–98 % luminance: face =
   per-channel median, dark = mean of the darkest 15 %; glue = dark with HSV value × 0.45, saturation × 1.15; sRGB →
   linear with the exact curve.
   - The palette is the median over the patches (TB: eight patches, the table in the TB README).
   - Check: `tb_pf_plycheck.py` (scan crops beside renders of two hole walls). TB renders ~⅓ darker than the scan
     everywhere (the HDRI level, not the albedo), hue and saturation within a few %.
7. **Live Geometry-Nodes board** (`tb_pf_live.py`: a fresh file each run, the previous one backed up first).
   - Curves: the outline as one closed 2D Bézier (VECTOR handles on straight runs so each stays one edge, ALIGNED on
     the fillet arcs); one 2D Bézier per hole in `PF · Holes cut` or `PF · Holes not cut`. Moving a curve between the
     two collections toggles its cut.
   - GN "PF Live Solid": outline + Realize(Collection Info `PF · Holes cut`) → Set Spline Resolution (8) → Fill Curve
     as **N-gons** (even-odd: every hole subtracts) → drop to −Thickness → Extrude up by Thickness (top = the extruded
     faces, walls = the sides) → optional bottom cap. Materials by face. Stored on the top faces: `UVMap` (the canvas
     layout through the registration, created FIRST so it is the active UV VLM reads), `ScanUV` (exact scan px, used
     by the art), `pf_thickness`, and `bevel_weight_edge` = 1 on the top rim.
   - After GN: Bevel 1/32 in × 3 segments, limited by weight, clamp overlap OFF, loop slide OFF, **viewport off /
     render on** (a drag re-evaluates in ~40 ms, ~1.3 s with it on); then Smooth by Angle 30°, Ignore Sharpness.
   - Thickness 0.5 in (finished board), 7 plies. The ply shader reads object-space Z (v = 1 + z / pf_thickness), grain
     from object x / y, colours from step 6; Value nodes Plies / Ply brightness / Ply saturation (edit me).
   - Ply shader detail: the face plies (top, bottom) take the face colour; each inner ply drifts 0–70 % toward the
     dark colour by per-ply white noise; TA's warm / cool alternation, stretched grain, mottling, drip band and glue
     bump are kept. One material (`tb_pf_plywood.mat_plywood_z`) serves the live and the static build.
   - The inserts recipe later adds an `Insert Pockets` input to this node tree.
   - Traps: gotchas/blender-headless.md "Blender 5.2 Geometry-Nodes modifier inputs"; gotchas/modelling.md "Bevel hitting the cap's interior triangulation makes shards" (a Triangles fill threw stray verts up to 0.97 in), "Bevel: turn clamp overlap OFF", "Geometry Nodes Fill Curve is even-odd"; gotchas/materials-render.md "Plywood ply bands driven by".
   - Check (evaluated, bevel on): 0 edges with > 2 faces, 0 loose, 0 zero-area, open edges only on the bottom rim; dims
     = the outline (TB 20.252 × 45.015 × 0.500 in); every bevel vert within 1/32 in × √2 of a GN vert; both UVs against
     an independent evaluation (TB ScanUV ≤ 0.09 scan px, UVMap ≤ 0.02 canvas px); a known hole on its VPX item (TB
     left flipper shaft 0.002 in off); Apply (turn the bevel's viewport toggle on first) keeps `UVMap` active + render,
     `ScanUV`, both materials and the attributes.
8. **SVG and renders** (`tb_pf_export.py`; renders from `tb_pf_live.py`). Renders: top-down ortho, the bottom tabs, the
   shooter notch, the flipper openings, a lobed opening, a soft-rim slot, the lower third.
   - Check: look at every render yourself; the SVG opens at true scale.
9. **Into the table's VLM file** (`TableB/blender/scripts/tb_pf_to_vlm.py`). Source-verified VLM behaviour
   (file:line references in `reference/vlm-internals.md`; gotchas/vlm-bake.md "Playfield: found by `vpx_object`, not name"):
   - VLM finds the playfield by `vlmSettings.vpx_object == 'Playfield'`, not by name, and always sets its location to
     z = −0.01 VPU: build a replacement mesh at z = 0.
   - A re-import replaces the Playfield's mesh data with the canvas quad unless its import-mesh ("Mesh") toggle is off.
   - The translucency map is rendered in canvas space and sampled through the mesh's active UV: `UVMap` (the canvas
     layout) must be active.
   - The export collider is always the table's own `playfield_mesh` primitive or a flat full-canvas quad: holes in our
     mesh never reach VPX physics; the board leaves VLM as a visual bake part only.
   - Each child collection of `VLM.Bake` is one bake target: an extra object in `VLM.Bake/Playfield` merges into the
     playfield bake (the original quad must then leave it); camera-projected objects lose their own UVs on export.
   - TB's route (the user, 2026-09-24): replace the Playfield object's mesh data with the board's TOP faces (import-mesh
     off, canvas UV active, VLM's quad kept with a fake user); the plywood faces (walls, bottom, rim round-over, hole
     and pocket walls) as their own opaque bake part `VLM.Bake/Playfield Plywood`. Split the evaluated board by
     material. The ply shader reads OBJECT-space coordinates: leave the plywood mesh in the part file's frame and put
     the frame change on the object, or the grain moves; the top (UV-mapped art) takes the transform in its mesh, since
     VLM owns the Playfield object's location. A board built in the scan frame moves by the registration made rigid
     (TB: rotation −0.013°, the 0.99997 scale dropped; the same matrix `tb_ins_emitter.bake_camera()` inverts).
   - The pocket walls (plywood faces on the insert pocket curves, 2 201 faces on TB) go to their own helper object
     with `bake_to = Playfield`, not into the plywood bake part: they sit under the art's pocket patches, and in the
     part the first dry run baked them plus a lightmap per insert (`LM.Inserts-lNN.Playfield Plywood`) for nothing.
   - Check (TB): the saved file against a manifest written by the export (counts, transforms, energies, collections,
     VLM settings); each insert's centre against its VPX light (median 0.021 in, max 0.086 in); a VLM Update in memory
     (`verify --reimport`: mesh, lights and helpers unchanged); renders of the merged objects alone vs the part file from
     the bake camera (`playfield/tb_vlm_render.py` + `tb_vlm_compare.py`). The translucency map is unused on TB (the
     board carries its own art and real inserts).
   - Simpler route (TA, `TableA/blender/scripts/ta_pf_to_main.py`): export the live board's evaluated mesh (modifiers
     in render state, gotchas/blender-headless.md "`bpy.data.meshes.new_from_object`") to a small blend, then swap it in as the `Playfield`
     object's mesh (import-mesh off, `UVMap` active, VLM's quad kept with a fake user). Re-run after a board edit; the
     art stays an external image, so art edits need no re-run.
   - Final bakes UV-bake the playfield instead of projecting it: `recipes/vlm-bake/2-prebake.md` A "Unwrap policy" (A.5).

## Checks (protocol.md Modules: Core, + these)
- The scale verdict with its numbers: tape per axis, round-hole aspect, the registration's affine.
- Residual maps for the outline and every hole; the cut-policy sheet; `_checks/register_items_over_scan.jpg`.
- Evaluated topology, dims, UV spot checks and the Apply round-trip (step 7); drag timing with the bevel viewport off.
- The ply colour sheet.

## Traps
- Board spec: 17/32 in is the RAW ply; the finished board is 1/2 in with 7 plies. Read the construction before the
  first build.
- Build the live board directly; the static two-object build is only a reference.
- A Triangles fill under the bevel throws shards: fill as N-gons.
- A wall-normal test by centroid fails on concave openings: use point-in-polygon.
- Printed art that passes the automatic hole tests only shows on the check sheets: expect `EXCLUDE` boxes and
  counterbore refits.

## Variants and rules for the next table
- No bare scan (TA): build the board from the VPX table + manual + blueprint as TA's live board does; steps 5, 7
  and 9 are the same, and TA reuses TB's `ply_palette.json` (Stern ply).
- Stern hole rules, from TB's scan matched to its VPX items (use them when there is no scan; TA `ta_pf_live_data.py`
  does): flipper shaft hole ⌀0.504–0.506 in at the VPX flipper centre (≤ 0.01 in); rollover slot 1.69–1.70 ×
  0.183–0.187 in along the lane; GI hole ⌀0.57–0.59 in, none for a lamp within 0.40 in of a mech opening; round standup
  targets sit over ~1.1 × 1.1 in openings 0.2–0.5 in behind the target. Data-step guards: a hole must lie wholly inside
  the outline (gotchas/modelling.md "Geometry Nodes Fill Curve is even-odd"); cut holes may not overlap.
- Take each rollover slot from the table's own scan or blueprint, never an offset from the VPX trigger (gotchas/scans-art.md "The VPX
  trigger → rollover-slot offset is table-author specific"). TA: template-match the blueprint's drawn rollover (one
  clean drawing as the template; a partial template for a slot half under a ramp drawing; undrawn slots = trigger +
  the median offset): `TableA/blender/playfield/ta_pf_rollover_bp3.py`.
- Redrawn (not scanned) art: give the artist full-canvas transparent overlays of the holes / inserts to move the
  painted parts in Photoshop (`ta_pf_rollover_bp3.py --overlay`, `ta_pf_inserts_overlay.py`; gotchas/scans-art.md "Photoshop places
  a layer at its physical size"), then re-run the slot check on the new art (TA: all 13 within 0.025 in).
- TB's board sits in the scan frame, so the integration still needs the scan → canvas similarity (0.01 in median).
  Once the registration is done, building straight in the canvas frame (SKILL.md frames, as TA's live board) saves
  that step.
- The constants are TB's (scan path and size, `EXCLUDE` boxes, `LOWER_FRACTION`, match radii): copy the scripts and
  change them. Full-size scans need `Image.MAX_IMAGE_PIXELS = None` (gotchas/scans-art.md "Pillow needs").
- Still open on TB, so ask early next time: snap diameters to nominal (the 50 % contours read ~1 % under), model the
  recessed routs, a wider round-over on the big trough opening, the integration route.
