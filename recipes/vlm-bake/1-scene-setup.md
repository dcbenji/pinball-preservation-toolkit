# VLM bake 1: scene setup (VPX table -> the table's main VLM blend, previewed and dry-run)
Status: proven. Proven on: Table A steps 1-9 (2026-09-24), Table B steps 10-12 (2026-09-24..27). Index: `recipes/vlm-bake.md`.

## When
Once per table, before any part is merged; steps 4, 10 and 12 repeat after every part install.

## Inputs: collect first
- The VPX table, `vpxtool`-extracted: gameitems JSON, images, `script.vbs`, `gamedata.json` (its `image` is the playfield picture).
- The manual's **lamp table** (GI strings vs feature vs flash, board + LED per lamp), switch table and coil table: the only ground truth for
  what each VPX light and trigger is.
- The pinball-parts library (`~/pinball/pinball-parts-main/`) and each part thread's standalone blend + hand-off JSON.
- `olefile` + `Pillow` in the Blender Python that runs the add-on.
- **The user's decisions, asked on day one:** the world / HDRI and its level, the GI bulb type and colour (2700 K preview vs white bake + a VPX
  tint), the preview views, 2K or 4K target, cabinet groups to model.

## Steps
1. **Headless import** (gotchas/vlm-bake.md "Headless import recipe"): delete the default objects -> `addon_utils.enable("vpx_lightmapper")` ->
   `save_as` -> `bpy.ops.vlm.new_from_vpx_operator(filepath=...)` -> save.
   - Start from VLM's own import, never an empty scene or someone's working file: the importer builds the collections, the playfield, the
     lights and keeps each object's VPX identity so the export links back.
   - Fix the packed IBL at once (gotchas/vlm-bake.md "Import **mangles the packed IBL**"): reload the `.hdr` from the extract as Linear Rec.709 and
     re-pack.
   - Done when: object counts per VPX item type match the extract; a quick render is not blown white.
2. **Sort and classify.** Sub-collections by VPX part group / layer under `VLM.Bake/Parts`, `Overlay`, `Movables`; a `<TABLE>.Reference` tree
   (`REF · Physics`, `REF · Switches & kickers`, `REF · Off`, `REF · Replaced originals`, `REF · GI stack duplicates`); a status tag on
   every object.
   - VLM makes bake MESHES only from the direct objects of each child of `VLM.Bake`: flatten the sort before a bake (gotchas.md "Light
     collections are read recursively"). It finds objects scene-wide by `vpx_object`.
   - Headless, objects in unticked collections have a zero `matrix_world` (gotchas/blender-headless.md "Objects in unticked/excluded collections"): walk
     `matrix_basis` + parents. The user keeps collections unticked: never infer "absent" from `matrix_world`.
   - The table author's physics objects never bake, visible or not (`zCol_*`, physics walls, sling / rubber stand-ins): park them in the
     Reference tree. VPX keeps them for collision.
   - Done when: nothing physics-only is left in `VLM.Bake`; every object has a status.
3. **Check every light against the lamp table before any GI work** (gotchas/inserts-lights.md "VLM files every VPX light by the table's own layers"). Feature
   lamps filed under GI get moved to the insert / feature collections now.
   - Done when: the GI collection = the manual's GI positions only, one light per physical bulb.
4. **Merge part files by script, never by hand.** Append from the part's standalone blend, remove same-named objects first (re-runnable),
   write the replaced VPX names into the part's **VPX Object** field (`;`-joined), turn its import-mesh / import-transform off, move the
   originals to `REF · Replaced originals` (gotchas/vlm-bake.md "A remodelled part must carry the original's name(s)"). Full install checklist: "Part
   install" below.
   - Done when: evaluated geometry sits at its target (hole centres against the playfield art) and a render shows it.
5. **Playfield board** (`recipes/playfield.md` step 9): export the live board's evaluated mesh with modifiers in render state (gotchas/blender-headless.md
   "`bpy.data.meshes.new_from_object`"), swap it in as the `Playfield` object's mesh, import-mesh off, `UVMap` active; keep VLM's flat quad
   with a fake user.
   - Done when: bounds = the board, the vertex count includes the bevel, both materials present, `UVMap` active.
6. **GI.** A library bulb per GI position with the light parented on the filament centre; VPX's stacked / surface-glow duplicates ->
   `REF · GI stack duplicates`; bulbs pushed clear of slings and metal and seated on the wood; then ONE shared light datablock so one Power
   drives every bulb. One lightmap per GI string (gotchas/vlm-export-hookup.md "A lightmap syncs to ONE VPX light").
   - VPX's per-lamp strengths mean nothing in Blender, and the parts library calibrates ~20x lower (gotchas/inserts-lights.md "Parts-library preview lights are
     calibrated ~20× dimmer"). The user picks the power by eye in a Rendered GUI session or from a power test sheet (GI off / three powers / white).
   - The filament material skips shadow rays, so the light is not boxed in by its own coil.
   - Colour: RGB lamps bake once as white (`is_rgb_led`, "White Bake") and VPX tints them live. For a GI colour option in the table script,
     set `use_temperature` off before the bake; 2700 K is a preview choice.
   - A blockout's solid stand-ins (sling bodies, apron) enclose real bulbs: list them and leave those bulbs at the VPX XY.
   - For ray-traced ball shadows the GI must be split BY AREA, each group's light at a real bulb at bulb height (stage 4).
   - Done when: no bulb intersects a mesh (exact triangle overlap test); every GI light shares the datablock (`users` = GI count).
7. **World** (the user's call). Set it as the scene world AND as the `VLM.Lights/World` collection's world: the base pass uses the collection's
   (gotchas/vlm-bake.md "The bake's base (solid) pass"). Turn VLM's two `VPX.Env.L1/L2` World lights off (gotchas/vlm-bake.md "VLM's two World lights"). Leave
   `film_transparent` as VLM set it. The user's rule: bake the world a little bright, so the Room Light option's default can sit below 50 %.
8. **Preview renders:** one script, same views and lighting every time: bake / overlay / movable collections on, inserts + flashers +
   reference off, background shown, GI at the saved power. Whole-table renders run on render-pc, not the Mac.
   - Done when: every image was looked at; nothing blown out; the art reads in its real colours.
9. **Cycles settings.** VLM copies EVERY scene Cycles setting into its bake scene (gotchas.md "VLM copies EVERY"): save the values the part
   looks were judged with (e.g. bounces 16, caustics off). Clamp Indirect 30, not the default 10 (gotchas/inserts-lights.md "Clamp Indirect (Blender default
   10)").
10. **Fit Camera**, and again after every install (gotchas/vlm-bake.md "Fit Camera is a snapshot"): `vlm_camera.fit_camera`, inclination 15°, layback 0,
    with the `bake_to` helpers and any cabinet parked for the call (gotchas/vlm-bake.md "Fit Camera fits every MESH"). Until then VLM's `VPX Camera` is a
    top-down placeholder (gotchas/vlm-bake.md "A freshly imported VLM blend's "VPX Camera""). Judge every look from the fitted camera, in large crops.
11. **First dry run** = the 1K rung of the ladder (stage 3) on a COPY, on render-pc, with the user's go: 1024 px render height / 1024 pages / 512 spp
    is ~16 min on an RTX 4070 for a TB-sized table. Before it: `VLM.Bake` flat, world in both places, Fit Camera.
    - Check the export with `vpxtool verify` and game-item counts by type against the source table. If `vpxtool extract` fails on a VLM
      export (gotchas/vlm-export-hookup.md "vpxtool can't extract a VLM export"), `extractvbs` / `importvbs` still work; the stage 5 tools need a vpxtool
      version that extracts it (TE's builds extract fine).
    - To judge lamps without a ROM, swap in a lamps-only test script with `vpxtool importvbs` (all on / inserts only / GI only / all off /
      chase on the Start key; e.g. `TableB/blender/scripts/tb_vlm_lighttest.vbs`).
    - Read the island counts per nest group from the log's `Nesting prepared (N islands ...)` lines: they feed gate 0 (stage 2).
12. **Bake QA** on that export: stage 4 "Bake QA".

## Part install (a thread's hand-off into the main file)
One re-runnable install script per part, written from the previous part's script:
1. Check the part blend's md5 against the hand-off JSON; refuse while the GUI holds the main file.
2. Drop the previous install's objects / materials (tagged), append every object, link them DIRECTLY into one group collection under
   `VLM.Bake` (name short enough that every LM / BM name is <= 31, stage 2 gate 2; 14 on TB; a translucent collection for clear plastic); park helpers a modifier needs (boolean cutters) in `REF · Off`.
3. Put the replaced VPX names in the main object's VPX Object field; originals to `REF · Replaced originals`.
4. Re-point shared materials by plain name onto the table's copies (never `.00N`); images relative; check libraries resolve.
5. PASS / WARN / FAIL checks: evaluated triangle counts, bounds, hole-vs-screw fit, a clash sweep (movables swept through their range).
6. Dry-run first, then save (backup before `--save`), then Fit Camera, fold numbered materials, rebuild bake masks.
7. Bake and read a World render of the new group.
8. Swap the hand-off's collision into the SOURCE table with its own script (backups, `verify`, re-extract check), then re-export.
- Hand-off errors the dry run finds (a light inside an opaque LED, standoffs duplicating installed posts) go back to the part thread.
- Run `tools/vlm/bake_preflight.py` after any script that appends or links data.

## Checks
- After every scripted save: a headless listing of what changed (counts, energies, collections), then a render.
- Before trusting a comparison: print the render visibility of the helpers the look depends on (gotchas/blender-headless.md "Builder helpers can switch helper
  objects back on").
- Every merged part names what it replaces in VPX Object, and the originals are out of `VLM.Bake`.

## Traps
- Back up the main file to `_backups/` before every scripted save, name the backup after the change, and tell the user to Revert: they keep the
  file open in the GUI, and a save from a stale window overwrites the script's work.
- The VPX table's colours and part types are the author's guesses: check against the manual's parts lists and photos.
- Never launch VPX on render-pc's shared display unasked; never touch another project's `~/Games/VPX-*` or `~/src/vpinball`.
- Do not bake the VPX insert images: in VLM every insert is a Cycles emitter in its own light group, so its glow onto neighbours is baked.

## Notes for the next table
- Order that avoids rework: import -> IBL fix -> sort -> lamp-table check -> the user's world + GI decisions -> parts in by script -> previews ->
  Clamp -> Fit Camera -> dry run.
- Rounds this stage cost before the order was fixed: GI built without the lamp table (six feature lamps got GI bulbs); GI left at VPX
  strengths; previews on VLM's dark IBL with a transparent background; a board export that evaluated the viewport state and lost its bevel.
- Hardware: VR-close parts from the library (threaded screws with baked normal maps), hand-model only what the library lacks, skip what the
  player cannot see. Resize or recolour a library part before modelling a new one. Fastener standard: stage 2.
