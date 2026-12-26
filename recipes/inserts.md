# Recipe: inserts (playfield scan or art -> pockets, faces, bodies, LEDs, lit VLM look)
Status: proven. Proven on: Table B 2026-09-24 (69 inserts, from a scan); Table A 2026-09-30 (no scan, redrawn art);
Table E 2026-10-30 (merge into a texture-baked board). Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- Every table's inserts: masks, pockets, the art face over each insert, the plastic body, LEDs, spread lights, the VLM merge.
- **The LOOK is not built from this recipe.** It is the kit `kits/inserts-look/` (README there): copy its materials and
  templates, apply its rules with `ins_apply_look.py`, pass its gate before any iteration. Steps 1-6 and 9-10 here are
  table work; steps 7-8 are what the kit carries. The user's look changes go INTO the kit, never into one table.

## What it produces
- In the live playfield blend:
  - a pocket per insert through the wood only (curves in an insert-pockets collection, an input of the board's GN tree);
    the art face stays continuous over it (a coplanar patch re-covers each pocket, no rim bevel there);
  - one object per insert, `INS <lamp> · <name>`, top 0.005 in under the art: the parts-library plastic, a closed body
    (frosted) or a real-pyramid mesh (stippled);
  - the kit's shared material `INS plastic (shared)` with per-object tint and class props;
  - per insert: an LED area light shaped to its window, a spread light and its shadow-only shade;
  - the art material with a clean FACE patch per insert (colour, light share, clear or frosted-body window) + a film tint;
  - scene Clamp Indirect 30.
- Textures: scan masks (footprint / clear / glow at 600 + 300 dpi, a canvas-space translucency map) and the faces at 1200 dpi.
- Records: `inserts.json` (lamp, name, class, colour, footprint, library match, confidence), face records, font fits.
- The user's edit kit: per insert a 600 dpi crop + footprint mask, and upload JPGs for image-model redraws.
- Check sheets per round, an audit and a verify record. Hand-off: step 10 (the VLM merge).

## Inputs: collect first
1. The bare 600 dpi scan and its registration to the VPX canvas (`recipes/playfield.md` steps 1 and 4). No scan: the
   redrawn art plus the table's insert cut-out map (Variants).
2. The VPX table's insert and flasher lights (position, polygon, colour, name) and the ROM lamp names. One insert per
   light on the wood. Skip lights off the wood, over cut mech openings, on bumpers, and edition-only inserts the scan
   lacks (TB: 95 lights -> 69 inserts).
3. The manual's lamp table. Modern Stern inserts sit over white SMD LEDs on boards flush under the wood (gotchas/inserts-lights.md "Modern Stern
   inserts sit over WHITE SMD LEDs"). The manual gives no insert shapes or part numbers: shapes come from the
   scan or the insert map. Check the VPX light list against the lamp table (gotchas/inserts-lights.md "VLM files every VPX light by the
   table's own layers").
4. The parts library `~/pinball/pinball-parts-main/Inserts/Inserts.blend` (plastic slot only; its insert
   RIGS are not used: the kit replaces them with real pockets, an art patch, a camera-invisible diffuser and a black box). The local copy is a ~Dec-2022 snapshot (no 1 in arrow, rollovers, plastic material or stipple): see `recipes/hardware.md` Inputs 4.
5. **The user's photos of lit and unlit inserts, one per class** (clear, frosted, stippled, multi-colour, flasher), and the
   owner's notes. Ask before the first look round. Notes override the survey; a "frosted" call must cite evidence
   (unlit clear reads dark, unlit frosted reads cream-white).
6. The VLM bake camera: run VLM's Fit Camera on the table's VLM blend in memory (gotchas/vlm-bake.md "A freshly imported VLM blend's
   "VPX Camera" is a top-down placeholder"). Every look judgement uses it.
7. Fonts: installed ones + OFL files, rendered locally. The user makes image-model
   redraws themself from crops you hand them.

## Steps
1. **Masks from the scan** (survey sheet, then masks -> `inserts.json` + textures).
   - Per light: find the black ring printed round it. WINDOW = the ring's holes. FOOTPRINT = window + ring shrunk
     0.02 in (the ring hides the insert edge; rounds then land on standard sizes within ~2 %).
   - CLEAR = bare plastic (smooth k-means clusters: acrylic has no print grain; GrabCut refine). GLOW = light through the
     print (bare 1, white ink ~0.7, neutral dark ink 0). Class = clear / frosted / printed / stippled, confirmed by eye
     on the survey sheet. Colour = the bare plastic's scan colour, sRGB -> linear. Cross-polarized scan: divide each
     linear channel by the scan's own white ink first, then max-normalise, or warm plastics read yellower.
   - These masks are a first pass: footprints, pockets, classes and colours stay, but per-pixel CLEAR / GLOW is ragged
     inside dark windows (print grain, flare, an unprinted band along the ring) and lights up as chatter. Step 5
     replaces every window.
   - Where the ring merges with dark art at every radius: footprint = hull of the bare plastic + the ring offset
     measured on clean inserts (TB 0.09 in).
   - Done-check: mask zoom sheets (scan | clear | glow | overlay); the translucency map over the table's playfield
     image; rounds on standard diameters.
2. **Library part per insert.** Insert bodies are standard library parts; only the art windows are custom (the user
   2026-09-25: custom inserts are "very rare, if ever").
   - Pick by the real insert's shape and size (photos, notes, scan). Uniform scale only (<= 5 %), IoU >= 0.90 against a
     scan footprint, never distort; a round takes the library round of its standard diameter at scale 1.
   - Table-author insert maps and AI-redrawn art read 8-13 % SMALL against real parts: take the standard size that
     covers the window (usually the next size up); a +-5 % match rule against those sources rejects the right parts.
     Never derive bodies from an author's insert map (TA phase 1: 61 custom smooth bodies = flat light boxes).
   - Custom solids only where the library has no size. A missing shape: look in the user's other builds first (ask the user; e.g.
     the FunHouse head-and-shaft starburst arrow, 0.79 x 1.54 in, extracted to `TableA/blender/playfield/parts/FH_arrow_small.blend`).
   - Done-check: a match sheet (traced red, library green).
3. **Pockets, inserts, preview lamps.**
   - Pocket = insert outline + 0.004 in, cut through the wood only (its walls are real plies, seen through clear plastic).
   - Insert top **0.005 in** under the art (at 0.001 in the plastic bled through the art and intersected in the viewport).
   - A preview point lamp per insert (0.03 W x area in in^2: the power reference, replaced by LEDs later); a
     camera-invisible diffuser under each insert (gotchas/inserts-lights.md "Inserts: a smooth refracting insert never "sees" a point
     lamp"); a black box under the board so the HDRI can't light inserts from below.
   - The art material over the inserts: light share t = min(glow x Glow max, 1 - Y(art)) x (1 - clear); print =
     Mix(reflective Principled with base / (1 - t), Translucent(ink hue), t): energy-conserving, daylight colour
     unchanged. Bare plastic (clear) = a thin-wall glass clear coat, transparent to shadow rays. Glow is 0 outside the
     footprints, so no light passes the wood. `Glow max (edit me)`: 0.9 on a thin-ink scan table (TB), 0.45 on a
     thick-ink window-only table (TA).
   - Done-check: verify script: 0 poke-through, gap median ~0.004 in, tops below the art, no pocket overlapping a pocket
     or a cut hole; a pocket drag re-evaluates in ~50 ms.
4. **Shared material + spread lights: from the kit** (`ins_apply_look.py`; rules and numbers in the kit's `look.json`).
   - What a spread light is, so you can check it: a spot pointing down above the insert centre (height 0.9 x r_eq,
     clamped 0.2-0.6 in; r_eq = radius of a disc of the insert's area), cone edge at 3 x r_eq, blend 0.8, camera and
     glossy off, colour = the insert's hue at saturation 0.95, energy 0.6 x its lamp, plus a shadow-only shade 10 % of
     the way down shaped as the pocket so the spill stays off the insert's own face (gotchas/inserts-lights.md "A light above an insert
     lights the insert's own printed face"). VLM props: the lamp's `vpx_object`, `vpx_subpart = "Spread"`.
   - Flashers keep a bigger spill (TB 3x). Window-only tables: `--no-spread`, unless the user wants the halo (TA final look
     2026-09-30: window-only PLUS spreads, every LED and spread x1.5).
   - Any script that rebuilds the shared material wipes every later layer: re-run steps 5-7 after it (gotchas/blender-headless.md "Material
     rebuild order").
   - Done-check: renders with / without the spread: the face unchanged (+-0.5 of 255), a halo just outside the ring
     fading out by ~1 in.
5. **A clean face for every insert, before any look work.** A face = a clean window + ink shapes + the scan's colours,
   drawn at 1200 dpi into the art material as a patch: an RGBA colour image and a glow image (R light share, G coverage,
   B = CLEAR on clear inserts or the body window on frosted ones). Do ALL inserts before the first look round.
   - **Window:** the light-passing interior of the printed ring, found on the plastic's chroma signal (flare-proof),
     fitted as the printed shape: rounded polygon, circle, a per-family template, or the smoothed outline for non-convex
     windows. Reject a fit whose area is > 15 % off or that is > 3 px (p90) worse than the raw contour. gotchas/scans-art.md "Tracing
     a clear insert window from a scan", "Measuring print edges on a scan".
   - **Ink shapes, best source first:**
     1. A FONT for lettering: per word x / y scale, shear, rotation, tracking; glyphs placed from the scan's measured
        gaps; letter height held at the scan's, weight as a 1 px round-join stroke; keyline = the measured offset (TB
        0.022-0.027 in). Score candidates on the GIVEAWAY glyphs, not the word. Accept after a look: IoU 0.81-0.90 with
        ~2 px chamfer is good, 0.77-0.79 marginal. Stern lettering: try Montserrat Black first (stretched 9-17 %
        vertically on TB); condensed lettering (TA): Saira Condensed, Anton, Barlow Condensed Bold, Avenir Next
        Condensed Heavy, Sofia Sans Extra Condensed scored 0.82-0.95. No font has the glyphs: use source 3. Don't
        reproduce ink spread. gotchas/scans-art.md "Font matching on playfield text".
     2. A registered image-model REDRAW for drawings: ECC on the ART inside the window, not the frame; only its SHAPES
        are used, colours stay from the scan, and the scan's pixels stay in a 0.02 in band along the window edge. Hand
        the user the crop as a JPG padded to the model's output aspect (1:1, 2:3 or 3:2). gotchas/scans-art.md "Image-model redraws of
        printed art".
     3. A scan trace: potrace at 4x + a Schneider refit with corners (`TableA/blender/scripts/ta_bezier_fit.py`;
        gotchas/scans-art.md "Tracing printed text from a scan").
     A face the user paints beats all three.
   - **Text or pictures over a clear window = vector shapes, never a colour-keyed overlay** (keys keep fringe and
     chatter). Fit corner-preserving outlines at the true edge on a clean 2K source, rasterise at 1200 dpi antialiased,
     make the white stroke an exact offset of the letters, and key nothing within ~0.05 in of the text and the window rim.
   - **Colours** = scan medians per ink class (white ink scans grey: keep it). **Light share:** plastic 1, white ink
     0.7, black 0; red ink 1 on frosted prints; black letters on clear plastic 0.01 (0.02 and up turned them red or
     gold under AgX).
   - **Multi-colour prints:** the coloured ink is a see-through FILM (clear 0.5); the art's film tint colours it by the
     print, `mix(white, print, clamp(2 x (1 - clear)))`.
   - **No print** (plain or smoky plastic): the window only.
   - **Thin white letters that must glow evenly:** a CLEAR window over a closed frosted body, not a translucent print
     (the art shader caps light through near-white ink at 1 - Y ~ 5-15 %).
   - **Translucent-style insert** (the whole printed shape glows, no clear window): the art face stays continuous; a
     mask in the insert's shape sets a light share; the body is a closed frosted body that must not show through; LED
     power roughly x2.
   - Apply one node chain per patch, made unique: many patches overflow the Cycles SVM stack and the art renders BLACK in
     Cycles only (gotchas/materials-render.md "Cycles SVM stack (255 floats per shader)"). TB runs 57 patches.
   - Done-check: per-insert face sheet + 12 edge zooms (the window starts on the ring's speckle all round), font-fit and
     letter sheets (scan | trace | font), redraw registration sheet (ECC cc 0.93-0.99 on TB), the SVM check, lit + unlit
     close-ups.
6. **The body under each window, by class.**
   - Clear: the library starburst as it is (open, cup-shaped meshes are fine: gotchas/inserts-lights.md "Library insert meshes can be open and cup-shaped"). Rough caps, noise bumps, closed solids and deeper spokes all made the window dark or glinty (gotchas/inserts-lights.md "A
     clear starburst over a bare LED looks dark").
   - Frosted: a CLOSED 0.25 in body cut from the pocket, one random-walk SSS material (radius 0.3 in, roughness 0.4,
     warm depth tint 0.35) with a 0.5 diffuse skin, under a TRANSPARENT print window in the art (face channel B). An open
     library starburst left under a frosted window shows its grooves as spokes. gotchas/inserts-lights.md "Frosted insert "depth"", "SSS
     radius vs body thickness", "A clear-ish SSS body over a dark pocket looks dark grey when UNLIT".
   - Stippled: REAL pyramid geometry, never a normal map: square pyramids at the pitch measured on the scan by
     autocorrelation (TB 0.062 in), 50 deg facets, raised, on every cell that clears the outline by 0.012 in, a flat frame
     elsewhere; closed, flat-shaded; roughness 0.05, skin 0.05; lit through a full pad (step 7). A normal map only tilts
     the shading of a flat face: no facet-to-facet bounces, it reads flat.
   - Mesh swaps: keep library source meshes with a fake user and re-assign the insert's material after a swap (gotchas/blender-headless.md
     "Rebuilding objects from a SOURCE mesh", "Builder step order can silently undo a mesh swap").
   - Done-check on the SAVED file: body mesh names, 0 boundary edges on closed bodies, a material on every insert; an
     unlit close-up after any material change (coloured plastic, not the dark pocket).
7. **One LED per window, shaped by rule: the kit does this** (`look.json` `led_rules`; power per window area per rule).
   What every LED must satisfy, for the audit:
   - Scene Clamp Indirect 30 first, and in the VLM blend too (gotchas/inserts-lights.md "Clamp Indirect (Blender default 10) caps
     everything seen THROUGH glass/plastic").
   - An upward area light at LED depth (0.425 in under the art for a board flush under a 1/2 in playfield), CENTRED on
     the window's light-passing centroid, aligned with the window's axis, fitted inside the pocket (>= 0.03 in
     clearance); Multiple Importance Sampling ON; the straight-ray prop on the insert so keylines stay lit (gotchas/inserts-lights.md "An object transparent to SHADOW rays but opaque/refracting to BSDF rays between a surface and a light breaks MIS").
   - Shape follows the window class (round disk, edge-aligned square, rect pushed toward a bullet's tip, one rect per
     bolt segment, a full diffuser pad under stippled pyramids, a small disk right under a frosted body). A hard rect
     LED shows its outline through facets; flashers and big clear windows take a soft window-sized LED under a full
     diffuser (gotchas/inserts-lights.md "A soft-edged LED without a mesh light").
   - Base energy is stored on the emitter so a re-run never compounds.
   - Done-check: the audit (shape-aware LED-in-pocket clearance; per insert: parts, energy, beam, MIS, diffuser,
     straight; a material on every insert; one emitter and one spread per insert; clamp 30).
8. **Tune on a test set with the user, then turn their picks into kit rules** (kit README "Changing the look").
   - Target (the user, 2026-09-24): evenly lit but not washed out; "crystalline"; a subtle central hotspot; no visible LED
     edge or dot; crisp lettering; coloured plastic when unlit; on stippled rects a soft glow over maximum sparkle.
   - A test set of ~8, one per shape class plus the odd ones. Nothing table-wide until the user has picked on it. Flashers
     are tested on their own (a flasher on the round rule clipped 53 % close-up).
   - Sheets per insert: "live | 2-4 variants | pick", rows lit close-up / lit bake camera / unlit, at MATCHED
     brightness: trim power by k x (target / measured)^2.2 and re-measure once, never linearly (gotchas/inserts-lights.md "Matching an
     insert's brightness by LED power under AgX").
   - Metrics (display-linear Y, window pixels only): evenness = dimmest third / brightest; hotspot = middle third /
     outer (target ~1.2-1.4); detail = high-pass std / mean; core (~0.85-0.9) and clip %.
   - Judge from the bake camera (15 deg tilt, perspective), not a 58 deg close-up and not top-down (gotchas/inserts-lights.md "Baked insert
     hotspots are frozen at the bake camera's view"). AgX fades bright saturated colour and VLM keeps HDR, so VPX's
     tonemapper has the last word (gotchas/inserts-lights.md "Lit insert colour in Blender's AgX"; gotchas/vlm-bake.md "VLM keeps HDR"). Measure colour inside
     the window only (gotchas/materials-render.md "Colour-matching a render to a photo").
   - Variants are applied in memory and never saved; 128-256 spp is enough to compare.
   - Show the user the variant sheet before a live build, even when a pick meets their stated rule.
   - When the user flags one insert, fix every insert with the same cause.
   - Once a look is approved, check a later tweak with a couple of sample renders, not the whole table.
   - The user's hand edits in a GUI session (moved LEDs, typed powers) are DATA: recover them by diffing every light property
     against the kit result, store them in a table-side idempotent post-apply step that keeps the kit's base value and
     never compounds, so a kit re-apply never loses them (TA `ta_ins_post_boost.py` + `ta_ins_boost.json`).
   - Done-check: The user's pick per insert, written back as a rule (shape, size, offset, beam, diffuser, k), not a one-off.
9. **Roll out in a fixed, documented order** (build -> spread/material -> frosted faces -> clear faces -> LEDs -> audit
   + verify -> SVM check -> renders; write the order in the table README).
   - Work on the live blend; every saving step backs it up first (no scratch copies). Never save a blend the user has open
     (check from a script file: `pgrep -f Blender` in an inline shell command matches the shell itself).
   - A one-insert build can re-link the shared material for every insert: always run the steps after it, then the audit.
   - Done-check: audit "problems: none", verify clean, SVM check (no SVM message, frame not black), a whole-table before
     / after from the bake camera + a per-insert grid.
10. **Into the table's VLM file** (with the board: `recipes/playfield.md` step 9; VLM behaviour in
    `reference/vlm-internals.md`; gotchas/vlm-bake.md "VLM renders every bake object in a "render group"").
    - Carry everything the approved look renders with, and nothing else: insert plastics, diffusers / pads, spread
      lights and shades, LED emitters, LED-board patches, the black box. Freeze every driver at its value, clear parents
      keeping world transforms. Names stay (Object Info Random hashes them).
    - Inserts + helpers go under `VLM.Bake/Playfield` with `bake_to = Playfield` (`indirect_only` would hide them from
      camera rays behind the art's window).
    - LED emitters and spreads go into their lamp's own split collection with `vpx_object` = the VPX TABLE's light name
      (not the ROM names), `vpx_subpart` `LED` / `Spread`, import flags off, `is_rgb_led` like the lamp. One lightmap
      per VPX light.
    - VLM's own point lamp for each of those lights moves to a hidden reference collection (with three objects on one
      `vpx_object`, a VLM Update skips the name).
    - Powers stay as tuned: a lightmap is its scenario rendered alone, so absolute LED power against the world is the
      look. Record the world strengths the look was judged under.
    - Save the render settings the look was approved with in the VLM file (gotchas.md "VLM copies EVERY `scene.cycles`
      property"): Clamp Indirect 30, caustics off, bounces 16 / 16 / 16.
    - A pure-coloured VPX lamp can't be tinted into another hue by the plastic: tune the Blender LED colour for the look
      and report the VPX light colour to the table's authors.
    - **Texture-baked (use_bake) Playfield**: a Transparent window bakes to alpha and everything under
      it is lost; a decal above the surface bakes to nothing. At the merge: windows = Refraction BSDF IOR 1.0 for camera
      rays with Transparent kept for shadow rays; text layer just BELOW the art top; lids on every pocket; micro-bake the
      window region and check lit / unlit before the full bake (`recipes/vlm-bake/2-prebake.md` F, the pre-bake gate). The kit's Transparent windows +
      text layer 0.01 mm above the art are for a PROJECTED board. Unlit level is a separate look call (World strength).
    - Done-check in the first dry-run bake: MIS and the straight-ray path survive (sparkle + lit keylines), facets
      converged at VLM's samples, no fireflies at clamp 30, AREA-light scenarios render full-frame (gotchas/vlm-bake.md "VLM's area-of-influence (AOI) estimate").

## Checks (protocol.md Modules + these)
- After every saving step: the audit and the verify script; after any face change, the SVM check.
- Read the SAVED file, not the step's log line (gotchas/blender-headless.md "Builder helpers can switch helper objects back on").
- Unlit close-ups whenever a material changes; lit close-up + bake camera for every look change; brightness matched
  before comparing variants; colour measured inside the window only.
- A whole-table before / after from the bake camera for every rollout: spill, flashers, neighbours.
- The kit gate (table crops beside the approved `refs/`) before any iteration.

## Traps
- Look work before clean faces: chatter gets fixed insert by insert over many rounds. Do step 5 for every insert first.
- Looks tuned under Clamp Indirect 10 or from a close-up: set clamp 30 and fit the bake camera before round 1.
- Colour and brightness tuned to the AgX preview: window-only colour, the ^2.2 trim.
- Normal-mapped stipple: two wasted rounds; use real pyramids.
- LED-board models, per-insert pad variation, random or aimed LED offsets: invisible under the diffuser or leave dark
  thirds. Start from the per-shape rules.
- Rebuilding the look from prose instead of the kit: TA drifted for four rounds.
- Builder bugs show only in renders (a diffuser left on, a mesh swap undone, a one-insert build that dropped every
  insert's material hooks): the audit must read the saved file, be shape-aware and check materials.
- Caustic / dispersion looks: Cycles caustics are too slow to bake and dispersion only shows exaggerated
  (`kits/inserts-look/exploration/REPORT.md`; gotchas/materials-render.md "Cycles has no Dispersion input", gotchas/inserts-lights.md "Real caustics on inserts are not worth baking").

## Variants
- **No scan, redrawn art (TA).** Footprints from the table's insert cut-out map; overlay the map on the art before any
  mask work (the map can miss the real art by ~1 in). Run the black-ring search on the ART around each lens and apply the
  map -> art offset only when it improves overlap. Every glow mask from the art, clipped to the lens. An image model
  paints insert plastic as a flat light colour: make light neutral plastic frosted. gotchas/scans-art.md "AI-generated playfield art".
- **Window-only tables** (thick opaque ink round every window; no insert-shaped glow through the art, no seams): pocket
  = the map's full outline fitted to the art; window = clean vector; overlays as own layers; opaque ink 0, overlap
  shine-through 0.05, `Glow max` 0.45.
- **Crisper insert art without a scan:** masks don't need it (300 dpi art vs a 4K source: IoU 0.984). For print detail,
  a per-insert image-model "rephotograph" of a square crop with 0.5 in context registers to <= 0.0005 in; skip plain
  windows. `TableA/blender/playfield/rephoto/ta_ins_rephoto.py`.
- **Lamps that light together share a tint** (e.g. arrows that light with a neighbouring group take that group's tint).

## Notes for the next table
- Realistic effort: about six look rounds (faces + first lit renders; test set on the kit's rules; rollout; class
  exceptions; colour against the user's photos; polish). TB took ~22, half avoidable (Traps).
- Rebuild the per-class lamp lists from the new `inserts.json` and the survey sheet; keep the rules.
- Shared-module candidates when a second table needs them: the window fitter, the font fitter, the redraw
  registration, the audit.
