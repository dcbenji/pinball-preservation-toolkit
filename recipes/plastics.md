# Recipe: flat plastics (flatbed scans -> outline, textured solid, placed on the table)
Status: proven. Proven on: Table B 2026-09-26 (63 plastics, automatic cut-out + review gallery); Table A
2026-09-23 (Photoshop-mask fallback) and 2026-10-13 (placement fixes); Table C 2026-10-10 (no scan, atlas redraw).
Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- Flat printed or clear plastics that lie on posts over the playfield. Default route: automatic cut-out from raw scans
  + a flag-only review gallery for the user; no hand-made masks.
- Plastics that stand up on a bracket: trace them here, then `recipes/standing-sign.md`. Plastics on posts over a ramp
  are part of the ramp's assembly: scan them with the ramp sheet and build them here.
- Script names in the steps (`tb_*`, `ta_*`) are the reference implementation's; constants sit at the top of each.

## What it produces
- Per plastic in `plastics/parts/`: `<name>_outline.svg` (for Illustrator), `<name>_texture.png` (RGBA, cropped; colour
  bled past the outline), `<name>.json` (outline + holes in scan px, sizes, fit kind per outline point, hole candidates,
  white regions). Names = the printed part number (`TB-51`); `-NNb` = a second copy; `U-<what>` = no printed number.
- `<Table>-plastics.blend` (the part file): one explicit solid per plastic at real size (thickness is a parameter: TB
  0.075 in, TA 1/8 in); top face at local z = 0, origin at the body's lower-left; `UVMap` = scan pixel positions, so
  the art registers by construction. Materials by face (`tb_plastic_mats.py`):
  - top = clear acrylic that refracts for camera / glossy rays but passes SHADOW and DIFFUSE rays straight (Light Path
    → Transparent). The VLM bake runs with caustics off; a refract-only top leaves the print unlit (black plastics);
  - underside = the print: ink over the white flood coat. Seen from above it is the scanned colour, diffuse + 25 %
    translucent (GI from below glows through the art); seen from below it is white, diffuse 0.85 + translucent,
    tinted by the art (spreads the GI under the plastic). Clear areas are acrylic;
  - wall = routed edge (acrylic, roughness 0.12).
  Each material has a Cycles output (physical: this is what bakes) and an EEVEE output (simple alpha preview).
  Modifiers: Bevel (TB 0.02 in, TA 0.033 in; Offset, 5 segments, weights outline 1.0 / holes 0.18, clamp OFF, Loop
  Slide OFF) + Smooth by Angle 30° with Ignore Sharpness. One collection per scan sheet, preview grid layout.
- A review page and per-marker contact sheets (steps 4-5), and a handoff JSON for blender-ops (step 7).

## Inputs: collect first
- **Flatbed scans:** 600 dpi, 8-bit RGB TIFF. Top face on the glass, printed back against the white lid. Plastics must
  not overlap; their shadows may touch. Never write to the scans: cache arrays elsewhere.
- **DPI sanity:** sheet pixels ÷ dpi should equal the scanner bed (TB 5103 × 7020 px at 600 = 8.50 × 11.70 in). If so,
  no tape measurement is needed (the user, 2026-09-26). The remaining risk, a < 1 % stretch along the scan axis, is checked
  at placement: hole spacing on the longest plastics must land on the posts.
- **IDs:** the manual's parts list (plastics = one part family, the printed number is its suffix) and any old
  inventory of the same set.
- **Placement:** the table's blueprint or playfield reference, and the VPX table's stand-in walls that the plastics
  replace.
- **The user's calls, asked up front:** the white rule (is white fenced in by art printed white or clear?), and which plastics
  have a white stroke the scan can't show.

## Steps
1. **Find the plastics** (`tb_segment.py [sheet ...]`): barrier = |DoG σ 0.8/4| > 3.5 with a 5 px disc seal; the
   plastics are everything the sheet border can't reach through it.
   - First remove the lid's paper seam, a full-width line across most sheets.
   - A disc opening (r 12 px) drops dust strings.
   - Plastics come out separate even where their shadows touch, and clear plastics are found by their edge ring alone.
   - Check: the per-sheet overview (`_checks/segment/`). Every plastic is found, and none are merged.
2. **Read the part numbers by eye** (OCR is too noisy).
   - Give a read-only subagent one crop per plastic, with tick marks in sheet px, plus a full-res crop helper.
   - It matches each number against the parts list and the old inventory → `plastics_ids.json` + `IDS.md`.
   - Spot-check everything it calls unnumbered (it missed a plain "-63").
   - The names go into `plastics.json`, which also holds every per-plastic override.
3. **Cut out each plastic** (`tb_plastic_from_scan.py parts <sheet>[:<id>] ...`; 63 plastics take ~4 min with 5 sheets
   in parallel via `xargs -P 5`). Check sheet per plastic: `_checks/parts/<name>_check.jpg`.
   1. **Holes.**
      - The test is the crescent. The lid inside a hole sits a plastic's thickness above the glass, so every real hole
        shows a dark crescent on its +y rim (-12…-22 levels); white-print and clear islands read -3…+3. Use -5 for
        cut-outs over 0.4 in.
      - Fit a circle, or a slot only if it fits 30 % better, to the ring's dark line with the +y rim left out. The true
        edge is that line + 5 px.
      - For holes in busy ink, or holes with a spacer or sleeve in them, use a `hole_at` point: the circle is fitted to
        the outermost dark ring around the point.
   2. **Edge** (`tb_edge.py`). Walk the normals of a smoothed boundary (normals from a heavier smoothing, so a
      finger's sides read as the edge they belong to). Measure every profile against the lid's own trend (the lid
      darkens 1-1.5 levels/px toward the sheet borders), not a fixed lid level.
      - **Edges facing up the sheet** (inward n_y > 0.6): the lamp shadow is a 20-35 px ramp from the lid down to
        ~40-90. The edge is the first real rise after the ramp (the ring's highlight, or bright plastic), at the
        half-way crossing.
      - **Up-left / up-right** (n_y 0.25-0.6): a rise only at the shadow's foot. A rise further in is ink.
      - **Side and bottom edges:** the half-way crossing of the short descent from the lid.
      - **Clear plastic brighter than the lid:** the first rise above both the lid and its trend.
      - **Cap:** no rule may put the edge more than 6 px outside the first SHARP feature (fine DoG σ 0.6/3 > 9; then
        the steepest point after it). Outside a plastic there is only lid and soft shadow.
      - **Offsets:** a per-plastic model a + W·max(0, n_y), plus the residual, median-filtered (31, then 15) and
        lightly smoothed. Never smooth the raw offsets across corners.
      - Paint the lid's paper seam out of the profile image first: where it meets an edge, the finder follows it.
   3. **Outline** (`tb_outline_fit.py`).
      - Smooth, but not across corners (turns over 35°).
      - Split into runs (Douglas-Peucker, 8 px). A run of 0.3 in or more becomes a robust line, or an arc. The rule is
        "fewest points, straights + tangent arcs" (SKILL.md "Traced outlines"); a run stays free-form ONLY where it
        deviates more than 12 px from both a line and an arc, and the user's `straight_at` / `bridge_at` markers override it.
      - Nearly collinear lines merge across short runs: nubs, steps, chips.
      - Where two lines meet, a fillet (min 0.025 in) goes in only if the trace follows it within 10 px. Otherwise the
        trace stays: a notch, a divot or a concave curve.
      - The user's markers become overrides: `bridge_at` [x, y, r_in] (a Hermite bridge across a chip, nub or divot;
        default r 0.06 in), `straight_at` (the whole side through the point becomes one line, fitted to its OUTER half:
        the trace's faults on such sides are dips into the plastic), `outer_at` [x, y, r_in] (low-contrast edges
        where every rule found an inner feature: trust the segmentation boundary there).
      - Then: minimum radius 0.025 in (disc open/close), a faithful trace (potrace -O 0.2, Bézier fit within 0.004 in),
        vertices by curvature.
   4. **Classes.**
      - White-looking pixels are near-neutral and bright, or yellowed grime.
      - They grow into neutral grey (the lid's shadow inside clear plastic) only where no sharp edge is crossed. Grey
        print stays ink.
      - A white area that reaches the outer edge is clear; one fenced in by art is printed white (the user's rule, TB).
      - Small white islands next to clear (glyph counters) are clear. Dark specks under 60 px inside clear are dust.
      - Overrides: `clear_at` / `white_at`; `white_rule: "clear"` (every big white area clear); `white_stroke` (width
        + `"enclosed"`) for a white stroke round art inside clear areas, which the scan can't show (TB -16's cage
        bars).
   5. **Texture.**
      - Un-mix the local clear colour from mixed boundary pixels, taking the ink reference 4 px in.
      - Keep pale ink inside clear areas: pixels whose colour leaves the clear colour sideways in hue, not toward
        yellow grime.
      - Repaint the edge ring from just inside: clear stays clear to the edge, and art that reaches the ring bleeds to
        the edge.
      - Edge clone: the outer pixels of art take their colour from 2 px in.
      - Bleed colour outward past the outline.
4. **Review gallery for the user** (a local page the user marks up; nothing uploaded).
   - Whole-set questions at the top (the white rule, measurements).
   - One card per plastic: the scan with the fitted outline coloured by fit kind (straight / arc / corner / as traced)
     and the holes, next to the cut-out over a checkerboard; ID doubts in orange.
   - The user taps OK / Needs fix and drops typed markers (should be straight, real shape keep, chip ignore, clear, white,
     ink, hole, not a hole, other + note). Everything saves to `review.json`; the last 20 versions are kept.
   - Flag-only on purpose: approving every edge would have been ~500 clicks.
5. **Work the review.**
   - `tb_marker_sheet.py <tag>` renders every marker as a contact sheet: the crop, the reviewed outline in grey, the
     current one in colour, and the user's note. Read all of them and find the shared causes first (TB: 2/3 of 67 notes
     were one cause, the shadow).
   - Fix the method, re-run everything, and re-render the sheets until every marker reads right. Only then add
     per-plastic overrides (`bridge_at`, `hole_at`, `not_hole_at`, `clear_at` / `white_at`).
   - After each fix round, check the plastics the user already OK'd too: `tb_change_sheet.py <tag> <previous parts dir> ok`
     tiles the places that moved most. A fix for one edge type broke OK'd edges twice in TB's round 3.
   - Carry the round forward in `review.json`: changed or flagged plastics go back to "to review", with the user's earlier
     notes shown grey and a "Changed:" line.
6. **Build the part file.** Back it up first. `Blender -b --python tb_plastic_build.py -- parts
   <Table>-plastics.blend [--thickness 0.075] [--bevel 0.02]`.
   - Verify the SAVED file (`tb_verify_blend.py`: count, `UVMap`, 3 materials, textures on disk, thickness).
   - Cycles preview on render-pc (`tb_plastics_render_remote.sh`); look at it.
   - The user keeps the file open: tell them to File → Revert.
7. **Hand off to blender-ops:** `handoff_blender_ops.json` (object names, part numbers, sizes, hole centres in inches
   from the object origin, flags, open questions for the user, rebuild command) plus a one-line message.
8. **Place on the table** (in the table's VLM file, done by the table's blender-ops thread; `ta_plastic_locate.py`,
   `ta_plastics_place.py`).
   1. A rough centroid per new plastic (inches from the canvas top-left) in `_placement/priors.json`.
   2. Candidate poses matched against a canvas-scale blueprint / playfield reference of THIS table (a required input;
      the locate script takes a rotation window and a no-mirror switch, since priors alone don't fix an orientation).
   3. Look at each candidate sheet and copy the chosen pose (rot_deg, t_in, underside_in) into `placements.json`.
   4. Run the place script on the table VLM file.
   - Plastics missing from the blueprint (stacked or clear ones): match their hole spacing to the holes of the plastic below.
   - Mirror copies (e.g. a left sling from the scanned right one): `{"mirror_of": "<key>", "name": "..."}`, reflected
     about the TABLE's own axis derived from its pegs / flippers, never the canvas centre (`recipes/hardware.md` Checks).
   - When a plastic covers one of the table's stand-in walls, list it in `"replaces": [...]`: the script writes those
     names into the plastic's VPX Object field (the export hides them in VPX) and moves the originals to the
     replaced-originals collection.
   - Scale check: the holes on the longest plastics land on the posts.
   - **Under or beside a toy, or in a clutter of line work, the blueprint chamfer match is not evidence** (all poses
     score alike). Use an owner top-down frame: orientation from the printed label / art, position from the nearest
     cut-outs measured in the frame. An overhead stitch is for IDENTIFYING a plastic only: raised plastics sit displaced
     toward the table top by parallax.
   - **A plastic that must be flush with its neighbour and also sit on its hardware:** compare the plan-view outline gap
     with the hardware foot's actual hole centre (the ring of vertices of the foot's slot, not a cluster centre). The
     plastic's slots only give +-(length - screw dia) / 2; a larger mismatch is the hardware's error, or the slot must move.
   - **Moving a slot / hole in the part data** (needs the user's OK): shift `centre_px` + `ring_px` in the part JSON (table
     delta rotated back by the placement's R^T x dpi) AND patch the texture: its alpha is 0 inside every hole, so the OLD
     hole would render as a clear window. Fill it with a patch copied from a nearby area (shift >= 150 px, min edge error;
     TELEA inpaint smears radially) and rebuild. UVs are a planar projection, so the art stays registered.
   - **The user's hand-aligned plastics win:** read the saved main file's object matrices back into `placements.json` before
     any re-run of the place script, which re-poses everything in the file.

## Checks (protocol.md Modules: Core, + these)
- The segmentation overview per sheet (all found, none merged) before anything else.
- Per-plastic check sheets; then the review gallery; after every fix round, the marker contact sheets.
- No jumps in the fitted polyline (> 40 px between samples): catches smoothing and padding bugs.
- Before showing the user, look at a 1:1 crop of an UP-facing edge, a down-facing one and a side one on a dark plastic and
  a clear one.
- The saved part file (`tb_verify_blend.py`) and its Cycles render (the EEVEE preview can't show the print through the
  clear top). Test looks under the BAKE's settings (caustics off, Clamp Indirect 30): a fresh scene has caustics on
  and hides the black-plastic trap. `tb_plastics_vlmtest.py` swaps materials in memory inside the table's VLM file
  and renders a region (never saves).
- Placement candidates against the blueprint; hole positions against the posts and screws in the posed photos.

## Traps
- Profile an UP-facing edge on dark ink before settling the edge rule: the lamp shadow above up-facing edges looks like
  a slow ramp and fooled the first rule (2/3 of 67 review notes on TB were this one cause).
- Show the gallery of ALL plastics as soon as every sheet is cut out: single check sheets hide systematic faults.
- Fix the method before adding per-plastic overrides; after each fix round, re-check the plastics already OK'd.
- A refract-only clear top leaves the print unlit in the bake (black plastics): the top must pass shadow and diffuse rays.
- Never infer lettering from sources under 50 px/in: verify against an owner close-up (a product shot misread one letter).
- Shared traps: `gotchas/scans-art.md` (sections "Scan basics and measurement", "Placing art, decals and photo mosaics") (lamp shadow, white ink vs clear, DoG shoulder, DPI sanity, the ID agent missing
  numbers), `gotchas/modelling.md` (smoothing across corners, fillets bridging notches, the convolve padding bug, Bevel clamp and
  Loop Slide, boundary edges, N-gon fill, `materials.clear()`, Solidify sign), `gotchas/materials-render.md` (printed white scans as light grey).

## Variants
### Fallback: two Photoshop files per sheet (a scan the automatic cut-out can't read)
Both files are full canvas, the same size and dpi as the scan, saved beside
it. Do not crop, resize or rotate.
- **`<sheet>_alpha.png`: the texture.** Blend If → This Layer: white slider to ~235, then Option-drag its left half to
  ~180, on the scan. Keep the original scan as a layer underneath, with a mask revealing it wherever WHITE ART touches
  a clear area (Blend If eats white ink too: that is how the white stroke round the -35 man got lost). Leave the soft
  fringe alone.
- **`<sheet>_shapemask.png`: the shapes.** A flat **magenta** silhouette per plastic, **black** blobs for mounting holes
  (replaced by perfect circles/slots), optional **cyan** scribble = white art next to clear that the halo peel must not
  touch. The rest transparent, or exported opaque over the scan (read by colour). Plastics must not touch.
- **Fully printed plastics** need no Photoshop alpha: knock out the scanner white from the raw TIFF (min RGB > 195 and
  saturation < 40 → alpha 0).
- Then `ta_plastic_from_alpha.py <sheet>_alpha.png plastics/parts` (outline: 0.05 in minimum radius → smoothed →
  fewest Béziers; holes as circles/slots; texture: bevel line erased within 0.04 in, lid un-mixed, art bled 0.05 in to
  the outline, 6 px edge clone; `TA_HALO_PEEL=1` turns the halo peel back on), then `ta_plastic_build.py` and step 8.
  Re-run both after ANY edit to either PNG.

### No scan: AI redraw of the VPX table's plastic atlas
Ask the user which image model to use now (TC used Nano prop 2.1, Pro only as an escalation). `TableC/blender/plastics/remaining/`, `redraw/scope_redraw.py`:
- **Runs:** 2 rolls, the user's "Rephotograph" prompt.
- **Pick and fix:** take the FAITHFUL roll and fix colour drift by a targeted recolour.
- **Align back:** ECC-align onto the source frame and apply the original alpha (`scope_align.py`), so mesh and UVs never change. Keep the VPX art as a switchable original.
- **The user edits in Photoshop:** hand them an aligned layer stack (full-size textures, same frame, plus the raw model outputs as paint sources and their reference photos). Map their file back with ECC and apply our alpha.
- **Lettering and printed text:** verify against an owner CLOSE-UP photo before generating. A 700 px product shot was misread one letter. Never infer letters from < 50 px/in sources.
- **Fine repeating patterns** (halftone dots, diamond mesh): the model washes them out (gotchas). Use a reference photo or the user's paint, and keep any procedural fill subtle and checked against a photo side by side.
- **Model-painted holes or screws** inside our opaque outline: inpaint them (real hardware covers screw sites).

### Decals and panels on a white bed (cut-out rules that differ from plastics)
- **Pale-film silver decals:** a bed-relative threshold (T = 12) lands ON the white film margin (margin dev ~11-12, print
  >= 17), so the cut zig-zags through the white, and a ~12 px segmentation opening eats acute tips (loss = r /
  sin(half-angle)). Threshold the print above the margin (~15-18), drop thin cut-line shadow strips with a small
  opening, then grow back only compact pieces that stick out of that core (tips); keep sigma <= 6 and the minimum corner
  radius. Test on 1:1 stretched-contrast crops of tips and of a long edge. [TC]
- **Rounded-rectangle panel decals and plastics: don't edge-search them** (the search snaps onto the backing flap and
  drop shadow). Mask the art (min channel well under the ~233 backing paper), orientation from `cv2.minAreaRect`, fit
  each side as the median of the boundary over its middle 60 %, inset ~3 px (pale film rim), cut ONE fillet radius on all
  four corners from the area the mask misses there (median of four). [TC]

### AI clean-up of scanned art before cutting out (set up, never run)
`TableA/blender/plastics/redraw/README.md`. Mesh, holes and UVs don't change; keep printed white as scanned.
No uploads without the owner's OK.

## Notes for the next table
- Scan the way TB was scanned: top face on the glass, 600 dpi, spaced out. The shadow model assumes one lamp direction;
  check it on the first sheet.
- Effort on TB: about 10 h for 63 plastics over 5 review rounds, starting from a test set of 8.
