# Recipe: plastic ramp (manual exploded CAD + posed photos -> cage + subdivision model, hand-offs)
Status: proven. Proven on: Table A toy ramp 2026-09-24; TA left + centre ramps 2026-10-06; TB left ramp
2026-09-28; TB right ramp 2026-10-02 (formed sheet metal variant); Table D 2026-11-13 (no CAD, blockout only).
Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- A vacuum-formed plastic ramp (clear or coloured) with its riveted metal parts. With the variant below, a formed
  sheet-metal ramp or halfpipe.
- Not for wire ramps (`recipes/wireform.md`). The bake and VPX look of a CLEAR ramp is `recipes/clear-ramp-look.md`;
  the brushed-steel look is the kit `kits/brushed-steel-look/`.

## What it produces
- A standalone `.blend` containing:
  - the ramp (cage + live Subdivision → Solidify 0.08 in → Smooth by Angle, clear material);
  - riveted metal parts (entrance flap, lip plate), protector strips and placeholder plastics;
  - rivets and screws as domes.
- Preview renders, and renders from the posed photos' own cameras.
- Handoffs:
  - a JSON of the end that meets the next part (canvas in / Blender m / VPU);
  - a VPX change list for the table's ramp objects (report only).

## Inputs: collect first
- **Manual, exploded assembly page (vector PDF):** extract its strokes and a 1000-dpi render
  (`ta_bpr_sources.py prepare`). Also read the parts list: callouts for protectors, decals, plastics, fasteners.
- **Top views:**
  - The line-art playfield figure on the switch/lamp/driver pages is the CAD top view (TA: pages 16/20/25 = the table owner's
    BP3 baseline). It is the plan truth: use it from day one.
  - The colour assembly plan (~25 px/in) is good for registration only.
- **Posed owner photos** (recovered cameras), and a triangulated survey of fasteners (`ta_bpr_survey.py`).
- **The user's close-ups** from the brief's shot list (`protocol.md` section 1).
- **The VPX ramp objects:** a hint for the centreline's plan only. Their heights and widths are the table author's guess.

## Steps
1. **Fit the CAD camera** (`ta_bpr_cam.py`). The exploded drawing is an exact orthographic view: standard isometric
   (elevation −54.736°). The part's CAD frame can be rotated against the playfield (TA: azimuth 315° + 1.374°).
   - Take the scale from a known part in the same drawing (TA: spacer OD/ID → 176.5 px/in).
   - Fit azimuth, tx and ty, plus one free height per fastener group, to 6+ features spread over the WHOLE part.
     Include one datum of known height (TA: the floor's screws on the playfield, z 0.08).
   - Target residuals ≤ 0.05 in everywhere. A fit registered at one end was 0.3 in off at the other.
   - **Never anchor a CAD camera on the table's VPX objects** (light polygons, walls): a ramp fitted on VPX lamp
     windows sat 0.25-0.3 in off for four versions. Fit on the scan across the whole part, with the blueprint held out.
   - Height evidence at one end only (TB left ramp: the mouth)? Add "u-only" anchors: holes of a sibling part another
     thread already placed (its plan x, y is known, the drawing's horizontal pixel coordinate doesn't depend on z), then
     fit one free z for that group. (TB left ramp: all 8 anchors then ≤ 0.037 in.)
2. **Heights:** every drawing point is a 3-D ray.
   - Lift horizontal features at their height.
   - Concentric circles lifted at single heights give the radii and the floor, top and fillet heights to ~0.001 in.
   - Fasteners' fitted heights reveal shape. TA: two flap rivets 1.6 in apart along the channel sat at one height, so
     the entrance floor is a plane tilted across the channel, not level.
3. **Plan:** the centreline from the top view's wall lines (plus the VPX ramp's curve where the top view is
   ambiguous). Arcs come from concentric circles; straights are tangent to them.
4. **Build ONE sweep** (`ta_bpr_v3.build`): stations along the centreline × a section profile (flange, top fillet,
   wall with draft, bottom fillet, floor, mirrored).
   - The floor height is a profile from the lifted floor lines (local regression, kept monotone).
   - Blend between regimes with C2 joins: entrance plane → channel → level U, using a quintic or smootherstep. Never a
     smoothstep or a cubic: their curvature jumps show up as waves.
   - Solve each point of the drawing's top-boundary chain exactly on the swept top surface, along its camera ray. Don't
     look heights up at the nearest station.
5. **Fair each side's top line as its own line** (`fair_line` / `faired_wall_fns`).
   - Least squares + a jerk penalty + bounds on the sign of the curvature: the slope may only increase where the part
     only steepens.
   - The wall height is then top minus the floor at the foot.
   - A top built as "floor + wall height" inherits every floor kink.
6. **Ends:** define every cut analytically so the cage's boundary can sit on it: the lip plane through the posts, a
   plane through each post for its own wall, the post cylinders. Blender booleans on open surfaces leave strips, and
   bisect re-indexes bmesh.
7. **Metal parts:** lift each outline from the drawing onto the part's own surface.
   - TA flap: lies on the tilted floor, flat on the foot, joggles down onto the playfield.
   - TA lip plate: flush on the floor, with its bend on the drawing's bend stroke.
   - Fasteners: domes at their fitted positions.
8. **Cage** (`ta_bpr_cage.py`): a structured quad grid.
   - Columns at section features. Walls get 3 spans so their middle stays straight; add a column wherever an outline
     corner or a step needs its own span.
   - Rows are square stations, refined wherever the limit-surface error exceeds the tolerance. At the mouth, rows
     follow the cut outline and ease into square stations.
   - A reflex (L-shaped) outline corner needs its three quads at ~90° each. 40/145/90° folded the surface.
   - Solve the cage vertices by linear least squares through your own Catmull-Clark operator (limit masks, sharp
     creases, corner vertices), plus a small smoothness term. Check the operator against Blender's evaluated mesh.
   - Creases: every boundary edge plus real bends. Vertex creases at outline corners.
   - Report: deviation both ways at viewport and render levels, the largest angle between neighbouring facets
     (catches folds), and Solidify offsets.
9. **Blender build** (`ta_bpr_build3.py`, headless, `--factory-startup`):
   - Modifiers: Subdivision first (limit surface, Keep Corners, creases on) → Solidify → Smooth by Angle (appended
     node group).
   - Materials, `UVMap`, preview renders including the cage wires, and photo-camera renders.
   - Save only the part's own file. Keep earlier versions in `_cache/vN/`.
10. **Handoffs** (`ta_bpr_handoff.py`, `ta_bpr_vpx_changes.py`): the exit-end JSON for the next part, and the VPX
    change list (heights, widths, drag-point z, wall heights) for the table's ramp objects. Regenerate after every
    change. Tell the receiving thread what moved in one line, and only when something did.
11. **Joint with the neighbour, in the FIRST build:** two parts from separate exploded drawings can disagree at their
    joint by ~0.3 in. Check the joint and both ball paths through it numerically with the ball. If refits on all evidence
    can't close it and the joint is hidden from every playfield / VR view (ray-test the recovered cameras), offer the user the
    hidden route: visual stays provisional, collision behaviour-tuned to the table's own mechanism (gate: made-it >= the
    table's own).

## Checks (protocol.md Modules: Core + Formed + Ball path, + these)
- Ball runs through the whole path (feeder, ramp, exit, covers): `recipes/ball-tests.md`. Required as soon as the floor and walls exist
  and after any change to the mouth, a flap, a cover or the exit.
- `ta_bpr_check3.py`: the model drawn into the CAD view, over both top views, and into the posed photos.
- The CAD-camera fit's fastener residuals.
- Plan outline vs the top-view line: expect ±0.05-0.07 in.
- Slope plot along both side tops, the floor centre and the wall feet. Run it before showing the user.
- Ball clearance under any cover or hood over a rising channel: floor-to-underside ≥ the ball diameter at every station,
  computed from the mesh before the first collision export (`gotchas/modelling.md` "Compute floor-to-underside clearance for every cover before exporting collision"). Photos side-on tell flat from formed.
- **Posed overlays through RECOVERED photo cameras that played no part in the fit**, from the first build. CAD composites
  are circular (the model is lifted through that same camera) and always look perfect.

## Traps
- Camera fit with a fixed azimuth, registered at one end: fit the azimuth on features spread over the whole part.
- Flanges built as separate skins: one sweep with the exact outline solve.
- Metal-part outlines traced from photos (0.1-0.5 in off): lift the drawing's outline with the fitted camera.
- A top built as "floor + wall height" inherits every floor kink: fair the top lines; run the slope plot.
- Smoothstep or cubic blends between regimes: curvature jumps show as waves; use a quintic.
- Parts placed from ambiguous photos (a protector first outside the wall, then above it): ask.
- Lamp windows under a decal: decal art registered to 2+ posed photos beats the manual's window strokes.
- Photo asks: check what occludes the joint first; a straight-down shot of a part under a deck shows nothing. Ask for
  deck height along the panel with a ball + ruler.

## Variants
- **Formed sheet metal (ramp, halfpipe, feeder).** Established on the TB right ramp and right halfpipe (2026-10-02); no
  separate recipe yet.
  - Same CAD camera and lifting (steps 1-3). An exact-isometric CAD page anchors the part on its foot holes; the feet
    may sit on UNLISTED pilot holes read off the scan (try every ordered triple).
  - Sheet parts are flat panels with bend lines: a cage with creased bends, or planar panels with bend radii. Solidify
    at the sheet gauge (TB right ramp 0.060 in, flap 0.025 in), plain offset on thin plates. Render-only edge bevels as
    `Bevel NoExp` at ~10 % of the gauge (0.006 in) + `Smooth by Angle NoExp`, after everything the export needs.
  - Collision: the wireform plane rules carry over (one-sided surfaces facing the ball, crease angles, no free edges
    near the path). A cover over the channel needs collision too (TB: without it, balls over 89 in/s fly out at the
    first bend).
  - Look: `kits/brushed-steel-look/` (README: UV convention 16 in per UV unit, U along travel, wall V = height above
    the floor top, walls smooth-shaded; `bs_apply_look.py` refuses wrong UVs; its gate before any tuning). **UV-layer
    exception to "one layer named UVMap":** on a VLM table the bake unwrap owns `UVMap`, so the grain lives on its own
    named layer passed as `--uv-layer NAME`; extra named layers are allowed as long as `UVMap` exists and is the active
    render layer.
  - Reference: `TableB/blender/right_ramp/` (`CHECKPOINT.md`, `NOTES.md`, `tb_rr_*.py`), `right_halfpipe/`
    (`STAGE1-5.md`). OPEN: a full recipe is warranted once a second table builds one.
- **No CAD at all: blockout from a sparse SfM cloud** (Table D). Per band of 0.025 x table width along the ramp, the
  95th-percentile height of cloud points inside the footprint = the wall or cover TOP (the median mixes floor, walls and
  posts). On a covered ramp, floor = cover top - (ball + cover + margin); assert the clearance in the param file. Edge
  picks back-projected at a known deck height in 2 solved views place outlines to ~0.01 x table width; check in a third
  view that played no part (a held-out overhead showed a 0.2-deck-width offset the other two hid).

  - **Remodel, don't optimise.** Remeshers keep the bad source surface (58k tris, wobbly rims, fragmented masks). A swept cage gives ~7.7k tris, clean quads, and masks / UVs from construction. A ramp is a profile (flange, bends, floor) swept along the floor's plan-view centreline.
  - **Build FORWARD from what is written down, not from the dirty mesh.** VPX tables usually keep the author's template Ramp objects (often invisible, non-collidable) under each plastic ramp: path, heights, widths. Flupper's ramp tutorial is the construction recipe (VPX floor ribbon, vertical walls, flat lip ~20 VPU, Bevel 12 VPU, Solidify 6 VPU, Subsurf 3, hand flares). Use the source mesh only for hand details and visual checks. (Extracting everything from the mesh cost two days.)
    - Check the template first: its HEIGHTS are not the plastic's (16-40 mm off on Table F): keep the path, measure floor / walls / lip per slice from the plastic. A table's Ramp objects may not be the plastic's path at all (Table E ran 86 mm above a plate): then follow the channel from its entrance (floor band = between the nearest > 45° rises; entries are banked).
    - Primitives can be unit meshes scaled by `size`: bake position + size before measuring.
  - **Generator shape:** params JSON (plan spine, stations of floor / bank / per-side wall + bend + flange numbers, 3D outline) -> cage. Fit the cage to its own exact design surface so parameter edits stay accurate. Author the spine (a few plan control points) for any ramp with a tight turn or an apron; medial-axis spines dive into floor corners and slice obliquely.
  - **Profiles change along the length** (flat apron, a wall that rises, a flange that appears, a one-sided banked turn): classify each side of each station (no wall / wall / wall + flange) and collapse the missing knots. The lip is continuous by design. Banked turns tilt the floor 20-30°: measure bend angles relative to the floor.
  - **A tight turn is a SECTOR around one centre:** fit the centre on the outer wall, path midway between inner wall (or centre) and outer wall, rings radial. Stall only real crossings (0.02 mm), or a wall near the centre collapses.
  - **Flanges, tabs, plates and aprons: fill as ONE region** (outline minus the channel footprint) with constrained Delaunay (`mathutils.geometry.delaunay_2d_cdt`), root chains as constraints, Steiner points every ~10 mm. Flanges are flat plates: crease every flange edge so Subdivision splits them linearly (smoothing folds faces and Solidify then twists rims, 3 mm at a tab). Ear clipping and per-side polygons fold near tabs or swallow the channel. A plan-view fill cannot make a vertical wall: a cap that drops to the floor needs its own feature (sweep the end ring's profile round a tangent arc).
  - **Subdivision shrink: compensate per ring, not by least-squares on the whole cage** (that couples rings and gives washboard ripples). Move only each bend's mid knot: P_m = (6 T_m - P_a - P_b) / 4.
  - **Solidify:** leave Even Offset off (spikes up to 67 mm at tiny / degenerate faces); bend / corner radii under the sheet thickness fold the inner skin.
  - **Poly budget:** decimate the shipped sheet by whole profile loops / columns within a mm tolerance (RDP), never by angle (angle dissolve slanted walls 6 mm). Split an RDP interval at a profile change instead of keeping all of it (3,604 -> 8,235 tris otherwise). Give non-ring vertices a ring id far outside the range so subdivision-interpolated ids don't join a distant loop.
  - **Bend mask from construction covers the whole bend arc** (~25 % of the area); a ray / curvature painter gives ~15 %. The user decides which width the shader wants.
  - **Features that fit no cross-section template** (a notch cut diagonally through a wall foot): per-ramp params edits, not more generator rules.
  - **If you must read an outline off the source mesh, expect:** T-junction pinches (degree-4 verts), 0.4 mm chamfer strips that run out and back (drop excursions whose ends are < 1 mm apart), hairline spikes, sub-mm gaps between top-skin islands (join ends < 1 mm apart), coincident opposite boundary edges along wall feet, and walls modelled twice at entrances (~1.5 mm apart: extend the nearest good section instead). A skin split that leaks onto the bottom skin makes the outline run back 3 mm lower: detect double runs and fall back to the plan union.
  - **Checks per ramp:** zero folded faces, closed solid, a deviation heatmap, close-ups of every tab and both end cuts. Expect one or two new source quirks per ramp.

## Notes for the next table
- Realistic target: three rounds (first build, close-up details, polish). TA took ~8; half were avoidable (Traps).
- Mouth details (posts, flare, where the plastic ends) only show in the user's close-ups: ask in the brief.
