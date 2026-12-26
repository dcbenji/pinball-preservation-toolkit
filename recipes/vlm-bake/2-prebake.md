# VLM bake 2: pre-bake (unwrap, sheet sizes, masks, and the pre-bake gate)
Status: proven. Proven on: Table C (2026-10-04..06), Table E gate audit (2026-10-30, 2026-11-08). Index: `recipes/vlm-bake.md`.

## When
After scene setup (stage 1), before any rung of the ladder. Sections A-E are the method; section F is the gate that proves it was done.
Every bake and partial re-bake passes the gate with evidence, then the user gives the go.

## Inputs
- The main VLM blend with parts merged and the camera fitted (UV work is on the live file: under the save lock, backup first).
- A 1K dry run's log (island counts, sheet sizes) or `tools/vlm/vlm_bake_sizes.py` output, for gate 0.
- Per-table configs copied from the templates: `bake_sizes.example.json`, `uv_rules.example.json`, `keep_policy.example.json`.

## A. Unwrap policy (what becomes a use_bake object)
1. **Rule:** unwrap anything that would look wrong in 3D when the player's view moves a little from the bake camera. Always: every metal
   rail / wireform; every plastic (projection smears edges and small bevels); flippers; the rubbers nearest the camera; plastic posts in the
   top third of the table; clear ramps and clear parts. Projection stays for far, flat, low parts.
2. **One connected piece per part, never exploded islands.** Seams hidden underneath / behind, like a character-face unwrap: 1-3 islands
   per rigid part. Rails splay into one clean strip; a clear ramp unfolds into two shells (inside, outside). Island count drives nesting
   time, prepare time and LM size, and the same geometry is nested again once per light group. (gotchas/vlm-bake.md " Exploded UV islands")
3. **Every unwrap has a price.** A use_bake object exports its whole mesh with every backface, skips VLM's mesh optimiser, is copied into
   every lightmap that lights it, and adds its islands to each of those nest groups. Decimate heavy toys first. Print each object's cost
   (sheet Mpx, islands, shipped-tri estimate) and check it in gate 0.
4. **Hardware:** fasteners are the library low screw + normal map (`Screw #6-32 - with washer`, 212-244 tris, + `Screw Parts NM`); no
   high-poly or NoExp-bevel heads (DECIDED, the user 2026-11-08: identical at the cabinet eye, 3.1x the tris). OPEN (the user): whether small metal
   hardware (screws, nuts, washers, studs, rivets, metal posts) is unwrapped at all or left projected in `Parts` as TB did; numbers in
   `7-open-techniques.md`. Until decided: rule 1 plus gates 9-11.
5. **Final bakes: the playfield is UV-baked** as one use_bake object, not top-down projected (projection wastes render area; fine for test
   bakes). Its lightmaps are nested at the sheet resolution too, so the sheet size multiplies LM texture: pick it with the user
   (`6-cost-model.md` "Playfield sheet").
   - Top face keeps the canvas layout (`UVMap`: u = x / W, v = 1 − y / H). Hole and pocket walls are unwrapped and packed INTO the cut-out
     holes of the same map (unused texture space); walls that do not fit go in a strip beside the canvas area (widen the image). Only wall
     islands move.
   - Inserts baked onto the Playfield need a cap face in every pocket (gate 31) and see-through windows (gate 32).
6. Each use_bake object is a MESH with a layer named exactly `UVMap` (gotchas/vlm-bake.md "`use_bake` objects", "The use_bake render path cannot bake
   a CURVE"). An existing UVMap is kept when it is in 0..1 with overlap <= 1 %, anisotropy <= 2, density spread <= 1 stop.
7. **Render-only modifiers (`... NoExp`, LAST in the stack):** show in a projected part's bake and cost the export nothing. On use_bake
   parts the native build bakes the full stack and exports up to NoExp; the legacy fork bakes and exports every modifier (gotchas/vlm-bake.md
   "**Render-only modifiers for the bake**"). VLM applies modifiers to the exported mesh in stack order and STOPS at the first whose name contains `NoExp` (`vlm_meshes_baker.py` l.245-254), so everything after it is dropped from the export too: it must be LAST. Use it for small light-catching bevels (0.008 in, 2 segments, angle limit). A joined atlas loses the NoExp stack: re-add it on the joined object.

## B. UV tools
1. **Keep the texture mapping first.** Before re-unwrapping a textured part, copy its old `UVMap` to a preserved layer (`<T>Tex`), make it
   render-active and re-point the UV Map nodes (`vlm_common.stash_texture_uv`, `repoint_materials`; gotchas/vlm-bake.md "[TC] UV unwrap vs
   materials"). VLM bakes `UVMap` only; other layers stay for the material and are dropped from the export.
2. **Plan:** `vlm_uv_inventory.py` (read-only record per bake object) -> `vlm_uv_plan.py` with the table's `<t>_uv_rules.json` (the unwrap
   policy as ordered first-match classes) -> `uv_plan.json` + `UNWRAP-PLAN.md` (action per object, PROVISIONAL calls, open questions).
3. **Rails / wireforms:** `vlm_uv_rail.py --objects A,B --out <dir> --images`. One straight strip per wire, seam underneath, caps as discs.
   Look at its checker renders. Expect anisotropy 1.15-1.5; 2-4 % overlap is welded hook struts folding inside their own island.
4. **Plastics and solid parts:** `vlm_solid_unwrap.py --plan uv_plan.json [--dry | --save] [--check]`: best of nine seam strategies per
   component, one pack per object, `use_bake` ON. Flat plastics come out as 2 islands at anisotropy ~1.0.
5. **No fan slivers on flat plates:** `vlm_sliver_fix.py --survey`, then `--save` (gotchas/vlm-bake.md "Fan-triangulated flat plastic faces bleed in a bake"). It also opens island gaps to 2 x (padding + 1) px at the real sheet size.
6. **Check:** `vlm_uvcheck.py --plan uv_plan.json` (or `--all-use-bake`): `UVCHECK PASS` or every fail listed with an owner (gate 12).
7. **Movables:** VPX authors' atlases overlap, so check before switching `use_bake` on (gotchas/vlm-bake.md "Movables ship with `use_bake` OFF").
   Anything the script moves, hides or swaps goes into `Movables` (split, static rendering OFF) BEFORE the bake (gotchas/vlm-export-hookup.md
   "`use_static_rendering` is ON by default").
8. **Metal grain on its own UV layer** (`<T>Grain`), never on `UVMap` or an old VPX atlas layer; built per ramp, not per mesh component
   (gotchas/materials-render.md "A metal grain UV built per mesh COMPONENT"). Apply the steel kit with `--uv-layer` (`kits/brushed-steel-look/`).

## C. Sheet sizes
1. `vlm_bake_sizes.py -- --config <t>_bake_sizes.json --height <H> --tex <T>`: VLM's Fit Bake Size ratio per face (camera px per UV unit at
   the render height), area-weighted p95 per axis, x the first matching category's multiplier. Report first; the driver applies it on the
   bake COPY.
2. Multipliers: flipper-area plastics x1.5. Movables are undersized by the Home-pose projection (parts that turn toward the camera came
   out 0.07-0.17x their old sheets); the proposed x2.5 is OPEN, never baked.
3. **Ceiling at 4K:** no hardware or cabinet category above playfield density x1 without the user's sign-off. A sheet far larger than its UV
   cover costs bake time and RAM, not file bytes: fix the UV, not the multiplier.
4. **Do not shrink sheets for test bakes:** a pair costs ~5.7 s + 1.4 s per Mpx, so the per-call sync dominates, and small sheets hide the
   real look.
5. Every sheet <= the page size (`tex_size`) per side, or nesting splits the object into extra prims (gotchas/vlm-bake.md "Nesting splits").

## D. Bake masks (every clear part: plastics, ramps, domes, glass)
1. VLM has no automatic transparency handling. `vlmSettings.bake_mask` links ONE extra object into the scene only while its owner renders;
   it is never baked or exported. The mask is a holdout mesh just below the translucent layer, so the plastic's alpha does not include
   what is behind it.
2. **Build:** `tools/vlm/vlm_bakemask.py`, one mask per clear object: the owner's faces pointing away from the bake camera, offset ~0.01 in
   outward; material = holdout for refraction rays only (`Is Transmission Ray` x (1 − `Is Diffuse Ray`)), so a print's Translucent BSDF
   still passes GI from below. Keep masks in an excluded collection (VLM links them directly); never let one intersect anything.
3. **Open meshes** (VPX-imported sheets, two-layer plastics without rims) have no inside: use the farthest-layer mask (faces with no
   surface of their own behind them along the camera ray, pushed 0.01 in further) (gotchas/vlm-bake.md "Bake masks by back faces + recalc normals fail on OPEN meshes").
4. **Build from the FINAL camera:** Fit Camera first; rebuild after any install (gotchas/vlm-bake.md "Bake masks are built from the bake CAMERA").
5. **Audit every owner** with `audit_mask` (rays from the bake camera through the clear faces): pass = cover >= 0.95, in front <= 0.05, no
   spike vertices. Test with a VLM-style pass (owner visible, others indirect-only, film transparent) without / with the mask. Watch the
   first masked bake: gotchas/vlm-bake.md "Bake masks hold out the refraction".
6. **Clear ramps:** material + probe settings in `recipes/clear-ramp-look.md`. Refraction split: the strongly bent areas (floor-to-wall
   bevel, end caps, flanges) become their own primitive with a higher refraction thickness than the planar part; both halves share one
   bake mask. Reference values: planar thickness 10 / bias -2000, edges thickness 25 / bias -2100 (Police Force); 5 / 50 (Fish Tales).
   Edge rule = faces on small smoothly curved regions. In Blender: original = planar half, linked duplicate = edge half, a last GN modifier
   keeps one half (`TableB/blender/prebake/tb_prebake_ramp_split.py`).

## E. Depth Mask plan
VLM exports the non-opaque collection's BM with Depth Mask OFF, and VPX then drops back-face culling: use_bake plastics show their
undersides and the lightmaps behind them (gotchas/vlm-export-hookup.md "VLM writes Depth Mask OFF"). Write the table's depth-mask config now (ON for printed
translucent BMs, OFF for probe glass); `vpx_depthmask.py` applies it after every export (stage 4). Pruning the Overlay's camera-backfacing
faces is an optional extra.

## F. The pre-bake gate (before ANY bake or partial re-bake; each line with evidence, not memory)
**Gate 0, budget.** Numbers from the 1K / 2K dry run or `vlm_bake_sizes.py`, written on the go sheet before the user's go. Any line over its
limit is fixed in the master, or the user signs it off knowing the cost. Evidence for the limits: `6-cost-model.md`.
- **use_bake sheets** (sum at the final height): <= ~150 Mpx at 4K.
- **Tris shipped** = Σ object BM tris x (1 + Σ over its LMs of the lit share): table BM <= ~0.7 M, BM + LM <= ~4.2 M; flag any object
  over 100k shipped.
- **Islands:** <= 1500 per nest group; <= ~40k for the table (BM + all LMs).
- **Fill:** every nest group's texel px <= 0.85 x one page. Over that: split the group into page-sized bake groups, or cut density /
  object count (re-unwrapping alone does not fix it).
- **Pages + VRAM:** predicted 4K pages <= ~32, of which <= ~21 EXR (EXR pages = HDR LM px / 0.85 page). Over: cut HDR scenarios or build
  the brightness-class routing first.
- **File:** predicted <= ~450 MB after LM slim + size pass.
- **RAM:** use_bake sheets over ~150 Mpx need the batch cap `vlm_batch_bake_max_mpx`: 60 on a 31 GB box, 30 on 24 GB (gotchas/vlm-bake.md "[TE
  2026-11-08] Batch-bake RAM").
- **Time:** from `6-cost-model.md`; state the expected pass 1 and pass 2 hours.

**Gates 1-32.**
1. `bake_preflight.py` PASS; zero `.00N` copies of library materials / node groups / images; every library path resolves on the render host.
2. `VLM.Bake` flat; every `bake_to` target exists; every LM / BM name <= 31 chars after the rename map.
3. World set in the scene AND `VLM.Lights/World`; `VPX.Env.*` off; every non-default `scene.cycles` property printed (incl. adaptive) and
   the kit values saved in the file.
4. Fit Camera last (helpers / cabinet parked), then masks; nothing outside the frame.
5. Every scenario maps to an existing VPX Light / Flasher; none blank or named after an object; 0 W lights listed; every added lamp
   ray-tested from its own position.
6. Each VLM pass rendered alone at the bake camera: World-only, each GI group, one solo per insert rule class and per flasher; the
   World-only pass judged for black / unlit windows.
7. Unlit look: every insert / cell reads as coloured plastic in the World-only pass (no window below ~10 % of its plastic colour).
8. Clear parts: VLM-style composite (mask on, others holdout) for ramps, glass, pegs, lenses; one probe and a distinct bias per layer;
   planar / edge split planned. **The probe belongs to the GROUP: every member refracts.** List every member of every probe group with a
   should-refract yes / no. Frosted or milky parts go in an opaque group; small clear pegs, posts, spacers, bulbs, film caps and thin panes
   in a plain-alpha group (probe `''`); flat clear sheets on the art get thickness <= 1.5 and never share a ramp's prim.
9. The unwrap action of EVERY bake object printed by class, with its cost (sheet Mpx, islands, shipped tris); no silent catch-all for
   rollovers, screws / nuts / rivets, rims, labels, cards, rubbers, flippers.
10. Keep policy has a class for every thin / small part family (wires, rollovers, screws, rivets, studs); the LOD decimation list contains
    none of them.
11. Texel-density table (px/in per group, projected groups included) against the playfield; a group below playfield density needs a signed
    exception; hardware and cabinet respect the x1 ceiling.
12. `vlm_uvcheck` real fails = 0 (overlap <= 1 %, anisotropy <= 2, island gap >= 2 x (padding + 1) px at the real sheet), or each listed
    with owner and visible risk.
13. Normals ray-tested on every bake mesh (inside-out / inverted custom normals), pits, scoops and hardware included.
14. Object-linked material slots listed for every per-object-loop part; `vlm_patch.objslot_fix()` applied (patch 11, TE driver flag
    `--objslot-fix on`) or the slots relinked; blank-image check on the micro's bake EXRs.
15. Movables: `static_rendering` OFF; pivot / rotation verified against the original; 2-axis rotation list with an owner per hookup fix.
16. Flippers: an Up copy per flipper (`hide_from_others`), flippers hidden from the playfield bake; `vpx_pose_snap.py` in the post-export
    list.
17. Depth Mask config names diffed against the export's BM list.
18. Source table: MATR count = MASI count, `playfield_material` cleared, faders set, hide list verified, one vpxtool version for extract
    and assemble, untouched meshes byte-identical.
19. Every lit / glow look judged in the VPX Reinhard view (`_vpxreinhard`), saturated colours also in Standard; AgX alone is not a gate.
20. HDR report: per-scenario `hdr_range` and the object that sets it; emitters' own meshes `indirect_only`; the clamp rule decided.
21. Pair-skip switches (insert-reach, influence-first) calibrated on this table, or OFF.
22. The micro rung holds one of each class: playfield + insert + a lit cell, a clear part with mask, a per-object-loop part with an
    object-linked slot, a rollover / screw, a flipper with Up copy, a decal on a carrier, a projected part with a stray colour layer, a
    Flasher scenario, a light-linked light; baked alpha and texels inspected for each.
23. Isolated part fidelity test (stage 4) for the riskiest looks (unlit insert, clear ramp, bright dome) through VPX's tonemapper.
24. Hookup preconditions listed and scripted: Room Light, Ball Shadows, `lmpull-fix`, baked Light halos / Flasher height,
    `Sqr(level/255)`; the embedded VBS passes `tools/vbs_lint.py` (no `GetMaterial` arithmetic).
25. Prep fixpoint: `vlm_run_order.py --check` PASS, or the re-bake is defined as an in-place patch of the finished copy (never a
    regenerate).
26. Partial re-bake plan written: objects / scenarios, EXRs to delete (`Bake` / `Influence` / `Group`), same `table_file` path, HDR clamp
    re-applied to the new EXRs, expected meshes + nestmaps time.
27. Size / poly report planned: tris per BM / LM and page MB after the micro; decimation list.
28. GPU idle, exactly one GPU Blender, MemAvailable >= 14 GB, disk >= 8 GB, bake watcher armed.
29. Independent fresh reviewer (read-only) on the gate evidence; fix loop until nothing is wrong in kind.
30. The user signs off the look sheet and gives the go; per-rung scratch deleted after the result is recorded.
31. **Every `bake_to = Playfield` object lands on a Playfield face:** ray-cast straight down from the centre of every insert / helper and
    require a hit on the Playfield mesh itself (a cap face in its pocket), not a hole. A board with open pockets silently drops the insert
    renders at the mesh step. On the micro, check `BM_Playfield` has faces under a sampled insert.
32. **Insert windows on a use_bake Playfield must be see-through to a TEXTURE bake:** print the camera-ray shader of every window in the
    art material. Transparent BSDF is a FAIL (bakes to alpha ~0.04 and hides the bodies); it must be Refraction IOR 1.0 / thin-wall glass
    (Is Shadow Ray -> Transparent stays), with TXT / decal layers below the art top. Then a small window-region Cycles bake (World-only and
    lamp-only): alpha 1.0 in the windows, the unlit window showing the coloured body, the lit window filled with body colour.

## Traps
- A gate line that restates a gotcha is a check, not the explanation: the gotcha line has the cause and fix.
- "Lids exist" is not evidence for gates 31-32; the bake test is.
- Every table with clear parts needs section D planned with the plastics work, not after the dry run.
