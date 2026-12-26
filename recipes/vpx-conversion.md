# Recipe: an existing VPX table -> a VLM-baked version
Status: draft. All phases were run on one table; phases 0-13 and 15 on a second. Condensed for sharing: the table-side scripts are not
included, so where a step says "script it", write a small one for your table and give it a check that prints PASS or FAIL.

## When to use
- A playable `.vpx` goes in and a VLM-baked version comes out, with little new modelling: better playfield art, library hardware, new
  inserts, sharper plastics, then bake, export and hookup.
- Not for a new build from references (the part recipes + `protocol.md`), or a table that already has `BM_` / `LM_` primitives (a re-bake).
- **Permission first.** If the table is not yours, get its author's OK before starting. Keep their credits, and agree who releases it.

This recipe is the order of work and the checks a conversion adds. The bake method is in `recipes/vlm-bake.md` and its stage files.

## Collect first
- The `.vpx`, its author and version, and how the game runs (PinMAME ROM name or scripted rules).
- The machine manual. Its **lamp table** is the ground truth for which light is GI, insert or flasher.
- The best playfield art you may use, plastics scans, owner photos, and the pinball-parts library.
- The user's decisions: edition, bake size (2k / 4k), file-size ceiling, anything to rebuild.

## Guards (every phase)
1. **Library materials first;** a custom material only when none fits, with the reason written down.
2. **Judge looks in the VPX view,** never in a Blender render alone: VPX tone-maps differently.
3. **One GPU Blender process per machine.** 4. **No bake without the user's go,** per rung.
5. **A script that runs last must not undo earlier work.** Each live-file step declares the objects and properties it owns
   (`tools/vlm/vlm_run_order.py --check`).
6. **Install scripts never remove libraries.** Library count and linked IDs are unchanged after every save.
7. **Never edit the source `.vpx`.** Record its md5, re-check it each phase, and export only into a copy.
8. Never `pkill` / `killall`. Back up the live blend before every scripted save.

## Phases
A phase is done when its checks pass and the user's decisions are written down as data.

### Phase 0. Intake
Copy and fingerprint the table; `vpxtool extract` it. Inventory the items by type and layer, images with px/in on the playfield, lamp
handling, every property the script drives, and every `Table1.Option` default that shows or hides a part. Stop if it already has `BM_` / `LM_`.

### Phase 1. Classify every game item
Read visibility from the script's option defaults, not the saved file. Then give each item exactly one action, first match wins:
- PARK-PHYS: invisible or physics-only colliders. PARK-OFF: VR room, cabinet, backglass, ball shadows, pre-lit flasher overlays.
- TOOLKIT: posts, screws, rubbers, wires, spinners, targets, bulbs, domes -> library parts. KIT: inserts, sheet steel.
- REDRAW: printed plastics, decals or playfield art below the target px/in.
- KEEP-RETEX: a good mesh whose picture has light painted in. KEEP: clean mesh and material (the default).
- REBUILD: a mesh wrong in kind or broken. More than about three means this is a new build, not a conversion.

### Phase 2. The VLM file (`recipes/vlm-bake/1-scene-setup.md`)
Import with VLM and compare object counts per type with the item table. Fix the imported environment image. Sort into bake groups, movables
and lights by the item table's actions, not by name. Match every VPX light to the manual's lamp table, or mark it DUP / OFF. The user picks
the world and GI level. Render previews with GI + inserts; judge flashers one at a time.

### Phase 3. Playfield (`recipes/playfield.md`)
Aim for about 90 px/in for a projected 4k bake, about 150 for a UV-baked playfield. In order: a scan, the table's own image, an upscale,
a redraw. Stop if an upscale invents text. Take outline and holes from the VPX playfield mesh and the art's alpha. Checks: every hole item
lands on its hole within 0.06 in; outline within 0.03 in; plywood walls stay inside every cut.

### Phase 4. Inserts (`recipes/inserts.md`)
Survey, give every insert light a class and a library part, then windows, pockets and look. Check each insert's rotation against the art
before installing. Judge lit AND unlit from the bake camera; unlit inserts must not read dark.

### Phase 5. Plastics and decals (`recipes/plastics.md`)
Skip the redraw when the art is already sharp enough. Otherwise flatten each piece from its atlas, use a scan if there is one, or redraw
faithfully: same layout, no invented text, no colour drift. Keep the original art switchable. If new plastics are thinner, reseat the posts.

### Phase 6. Hardware (`recipes/hardware.md`)
Swap in library parts from an inventory. Checks: bases on wood within 0.005 in, tops under their plastic within 0.01 in, flipper origins and
rest angles equal the originals, no replaced original left in the bake, no non-finite vertices.

### Phase 7. Materials and run order
Map every remaining object to a library material of the same physical kind and apply it from one table (`tools/vlm/vlm_apply_table.py`).
**Pictures with light painted in are lit twice after a bake:** de-light them or drop them. Re-unwrap movables whose atlases overlap.
- **7.5 Run order.** List every live-file step in order with what it owns, eight or fewer. Run the chain twice: the second pass changes nothing.

### Phase 8. Keep or trim
Never decimate hardware a player can see. Keep hole walls, insert pockets, wires, thin plastics and bevelled edges
(`tools/vlm/vlm_keep_policy.py`). Trim only coplanar faces, hidden backs, and small parts never seen up close.

### Phase 9. Moving parts
List everything the script moves, hides or swaps, and put it in the movables collection BEFORE any bake. **One bake group per independently
moving part;** joined movers export as one mesh. Bake a second pose for flippers and sling arms.

### Phase 10. Unwrap and bake prep (`recipes/vlm-bake/2-prebake.md`)
- **10.1-10.2** Stash texture UVs first, then unwrap and check (`vlm_uv_plan.py`, `vlm_uv_rail.py`, `vlm_uvcheck.py`).
- **10.3-10.5** Sheet sizes; fit the camera after the LAST install; bake masks for every clear part.
- **10.6 Hide list.** List every old visual that a baked part replaces, not just the parked ones: old insert prims, visible playfield
  copies, hole and decal prims, rubbers, bulbs, walls in front of baked walls. Names stay at 31 characters or fewer.
- **10.7** Estimate the bake hours for the user's go.

### Phases 11-12. Preflight and bake ladder (`recipes/vlm-bake/3-bake-run.md`)
Run `bake_preflight.py`, then micro (~5 min, one of each kind of part) -> 1k -> 2k -> 4k, with a go for each. After every rung look for
parts that baked black: that raises no error.

### Phases 13-14. Export and pose snap (`recipes/vlm-bake/4-export-hookup.md`)
Export into the copy; `vpxtool verify`; check depth masks and that every name the script arrays use exists. With pose copies, run
`vpx_pose_snap.py` before the script is embedded.

### Phase 15. Hookup
The table's own script keeps running, but the export removed or hid items it still drives. Diff item names between source and export, find
every script reference to a missing one (`Dim`, `Table1_Init`, `Eval` strings, lamp callbacks, option events), and stub or re-bind each.
The table will not load until all are handled. Apply it as one script that asserts every anchor. Run `tools/vbs_lint.py`, then load the real
table: Windows and Wine accept different VBScript.

### Phases 16-17. Size, prune, verify (`recipes/vlm-bake/5-size-release.md`)
Slim lightmaps, compress, then prune LAST. Read the removed list before the real run. Check that nothing drawn or played is gone, the
embedded script equals the sidecar, and the source md5 is unchanged.

### Phase 18. QC in VPX
Play it: attract, coin, start, plunge, drain. Sweep every mover, step the lamps, and look from a low and an off-centre view. Old walls and
insert prims drawn over baked parts look like bake defects: they are misses in the hide list. Collect all notes into ONE re-bake.

### Phase 19. Release
Only with the author's agreement. Credit the original authors and list what changed. Then delete superseded builds, keeping the last bake's
blend and its `- Bakes` folder for re-exports.
