# Recipe: playfield hardware from the parts library (VPX stand-ins -> library posts, rubbers, screws, guides, flippers)
Status: proven. Proven on: Table A batch 1 2026-09-25; Table C 2026-09-28; Table B batches 1-5 2026-10-01;
Table E (screw + nut standard) 2026-10-29. Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- Replacing a table's VPX stand-in hardware with VR-close library parts: posts, pegs, spacers, rubbers, screws, nuts,
  washers, wire and flat lane guides, rollovers, flippers, and rebuilt small movables (gate wires, spinners, flaps).
- Not for plastics, ramps, wireforms, toys, GI or inserts (their own recipes), and not for the apron (look at the existing
  apron build first: `TableA/blender/apron_rails/`, script `ta_apron_build.py`; for another maker's apron the decal-draping rule is in
  `gotchas/modelling.md`).
- VPX physics is untouched: only visuals are replaced.

## What it produces
- An inventory: one row per part or identical group (place, evidence, what the main file has now, visibility, proposal =
  library part / hand-model / keep / skip, size source, confidence) + the few questions only the machine owner can
  answer, each with a marked photo crop.
- A standalone `<Table>-hardware.blend` per batch, built by script from the library (one datablock per part / length,
  linked duplicates), independently installable.
- An install script that merges it into the table's VLM file: parts into a hardware collection, movables into the
  originals' collections, each part's VLM **VPX Object** = the VPX names it replaces, originals moved to a
  replaced-originals reference collection.

## Inputs: collect first
1. The VPX table's gameitems (posts / pegs / rubbers / guides / triggers / flippers: position, height, curve).
2. The author's blueprint (post and screw positions) and the manual (rubber size chart, assembly drawings, parts lists).
3. Registered owner photos: what a part really is (star post vs metal post, colours).
4. The parts library `~/pinball/pinball-parts-main/`: Posts, Screws (normal-mapped threads), Lane Guides,
   Switches, Flippers, Miscellaneous. **TRAP: the local copy is a ~Dec-2022 snapshot** (11 of 13 blends differ from upstream
   `vbousquet/pinball-parts`; no `Kickers/` folder; the inserts lack the 1 in arrow, rollovers, plastic material and stipple). Compare file sizes
   with upstream before trusting it; replacing it is the user's call. Parts the library lacks: The user's own builds on
   home-server, `/data/MyFiles/Pinball/MODS/`.
5. Stacked-plastic spacer lengths from the owner, asked on day one: photos without scale can't give them.

## Rules (the user)
- Library parts are starting points: lengthen, resize or recolour one before modelling anything new. Hand-model only
  what the library lacks. Skip what the player can't see (behind toys, in pits, under ramps).
- **Materials come from the library part of the same kind** (`Metal - Steel` / `Chromium` / `Zinc`, `Lane - Plastic
  Clear/Blue`, `Plastic - Black Glossy`, `Rubber - Black`, ...); custom only when none fits, flagged "custom: no toolkit
  equivalent".
- **Screw + nut standard** (2026-10-29): every screw = library `Screw #6-32 - with washer` (one-piece flange, 140 verts),
  materials `Screw - Zinc with NM` / `Nylon with NM` + the shared `Screw Parts NM.png` normal map; swap `obj.data` on
  head-only screws (origins match). Every hollow nut gets a solid stud (not the library `Bake Thread` pieces). Script:
  `TableE/blender/hardware/_checks/fc1028/screws_flanged.py`. For VLM bakes: no high-poly / NoExp screw heads
  (`recipes/vlm-bake/2-prebake.md` A.4 "Hardware" and F, tris shipped).

## Steps
1. **Inventory** (read-only agent): per row the evidence, visibility, proposal and confidence. List only real unknowns as
   questions; mark the exact feature to measure ON a photo crop and ask in one plain sentence. The user's answers become data.
   Count the table's own screws first (often unlabeled primitives). Ring sizes: the manual's o-ring table against the VPX
   torus ODs. Done-check: skim for parts owned elsewhere (plastics, ramps, toys, GI, inserts) and hidden parts.
2. **Probe the table file** (headless, read-only): the replaced originals at full precision, each placed plastic's
   evaluated underside / top, vertical ray hits at every part position. Heights come from the placed plastics, never
   guesses; a plastic moved later -> re-probe -> rebuild.
3. **Data** (plain Python -> `hw_batchN.json`): one record per instance: library asset, canvas xy, z base, rotation,
   target length + stretch cut, material overrides, target collection, VPX Object, originals to move, carriers.
   - Stretch shafts by moving the vertices above a mid cut plane (ends keep their shape); star posts: cut above the
     rubber groove. A post more than 0.3 in below its plastic gets a real spacer stack, never a stretch.
   - Rollover wires at the slot centres from the blueprint, not the VPX trigger centres (gotchas/scans-art.md "The VPX trigger ->
     rollover-slot offset").
   - Wire guides: re-point the library's curve ends to the VPX path ends. Metal ball guides: the VPX wall path traced as
     lines + tangent arcs, swept as a 0.048 in sheet, UV U along the path / V = z / 1.0625 for the library's ball-guide
     wear band.
4. **Build** (factory-startup Blender): append each library file once, make everything local, re-point images to real
   files (absolute), write packed textures out, strip non-finite vertices from library meshes, verify the saved file (no
   libraries, no bad image paths). gotchas/modelling.md "Parts-library (Blender 3.x) GN groups", gotchas/blender-headless.md "`me.materials.clear()` resets every face".
5. **Judge each family by a before / after close-up BEFORE installing:** an in-memory install + render in one process
   needs no scratch copy. "Same shape, different material" is often not better under the table's GI: drop rows that
   don't improve (TC dropped four).
6. **Install** by script (back the file up first; re-runnable: it removes its own tagged objects first).
   - Movables (flippers): copy the original's location / rotation / scale bit for bit and carry the new mesh in that
     local frame, pivot on the original's origin. Rest angle within 0.01 deg.
   - Recolour shared VPX rubbers through an OBJECT-linked material slot so the shared material stays untouched.
   - gotchas/vlm-bake.md "A remodelled part must carry the original's name(s) in its VPX Object field".
7. **The board keeps its wood under hardware:** any board opening a part's base stands over is trimmed (base footprint
   + 0.06 in; `recipes/playfield.md` cut policy).
8. **Check** on the REAL table file after the install (evaluated geometry, inches): post bases on the wood / their
   carrier (<= 0.005), tops on the plastic they carry (<= 0.01), fasteners flat (<= 0.01), rings concentric (<= 0.01),
   rollover centres = slot centres, flipper origins and rest angles = the originals', no replaced original left in
   `VLM.Bake`, GI bulbs clear of the new parts (BVH overlap). Then preview renders + close-ups; look at each one.

## Checks (protocol.md Modules: Core + Hardware, + these)
- Step 8's numbers.
- Mirror symmetry: derive mirror axes from the table's own pegs / flippers, never the canvas centre (TA's sling axis is
  9.996 in, the canvas centre 10.125 in: mirrored plastics sat 0.042 in off).
- Owner measurements can be attributed to the wrong plastic: confirm with a hole fit before moving a stack.

## Traps
- Heights guessed for stacked plastics: ask the owner on day one.
- A gate / bracket built from several faces with separate UV islands: the library steel's brushing changes direction per
  face and the part reads as two materials. One continuous UV strip along its length.

## Variants
- **Rebuilt movables (gate wires, spinners, flaps)** (the user 2026-10-02): the part goes in `Movables` with its origin ON the
  real pivot axis (the table script rotates the baked part about it), a non-overlapping `UVMap`, `use_bake` +
  `no_mesh_optimization` and its own bake size: the camera projection smears on a part that swings. Record the pivot
  (canvas in + VPU + axis) in the hand-off.
- **Batches:** one blend + `hw_batchN.json` per batch, objects tagged by batch, a ray-cast view picker and a local review
  page (approved unless flagged).
- **Gaps the library has:** flat stamped plates (inlane guide plates), printed side rails, bent guide strips: hand-model.

## Notes for the next table
- Effort on TA batch 1: inventory ~30 min, build ~1 h, install + fixes ~20 min (agent time).
- First-of-kind batches need the stronger model; later batches are routine (use the stronger model for first-of-kind or judgement work).
