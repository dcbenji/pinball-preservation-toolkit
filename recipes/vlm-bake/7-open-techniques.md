# VLM bake 7: open decisions and techniques not yet built
Status: list, each item with its state. Last verified: 2026-11-16. Index: `recipes/vlm-bake.md`.

## Open decisions (the user)
- **Unwrap small metal hardware, or leave it projected?** TB k4g kept screws, nuts, washers, studs, rivets and metal posts projected in
  `Parts` (BM.Parts 114 islands, 21.7k faces; 125 use_bake objects, 99 Mpx, 24 h, plays at 4K on 12 GB). TE k3d4k unwrapped it (394
  use_bake objects, ~404 Mpx, ~90k islands, 5.88 M shipped tris, ~46 h, 4K fails on 12 GB). Asked 2026-11-08, undecided. Until then:
  stage 2 A rule 1 + gates 9-11.
- **Movables sheet bump x2.5** (the Home-pose projection undersizes parts that turn toward the camera): proposed in
  `tools/vlm/bake_sizes.example.json`, never baked (TC 2K would go 23.1 -> 44.1 Mpx).

## Open builds (needed, not built)
- **Table-neutral bake driver + chain scripts.** Drafted 2026-11-16 (`tools/vlm/vlm_bake_driver.py`, `vlm_bake_chain.sh`, stage 3 steps 2-3);
  not yet proven by a bake. Still Table E only: the Mac-side box helper `te_box_remote.sh` (start / stop / merge), the shard merge +
  `pass1full`, cache-diff partial re-bakes, the HDR clamp and blank check. Still missing for the scene-setup scripts (IBL fix, GI, sort), which
  exist only as `ta_*` / `tb_*` copies, and for a generic export QA script (stage 4 step 5 is described, not scripted).
- **Brightness-class routing at nesting:** put HDR lights <= 10x on their own pages so those pages can convert to 8-bit in the size pass.
  Neither TB nor TE had it; TE's mixed pages (domes ~100x) made all its EXR pages unconvertible. The size-pass side is ready
  (`--script-k` / page-percentile code in `TableE/vpx-work/shots/hook14d_1110/raw/tools/vpx_size_pass_d.py`). Decide in gate 0 when the
  predicted EXR pages exceed ~21 at 4K.
- **First full chain bake with the fast placer**, and the LM groups / 4096 pages under it in Blender (BM subset at 2048 is proven).
  Box B and Box C tool mirrors still need `nestopt/` + `vlm_nest_fast.py`.
- **Patch-bake loop** (the user 2026-10-07): change one part / light -> delete only its cached `Bake - <light> - <obj>` results -> resume
  (minutes) -> incremental nestmaps (only pages holding changed parts) -> re-export + hookup into the latest build as `<build>-pN`.
  Target 15-30 min per fix. Not built; the missing piece is incremental meshes + nestmaps.
- **Packing small static parts:** join a group's static use_bake members into a few atlas objects on the bake copy so the per-object
  denoise + influence passes (~0.8 s per pair) run once per cluster (`reference/vlm-internals.md` §7, light-signature clustering).
  Batch-bake already takes most of the saving.

## Built, not yet baked (TC)
- **Turntable pose bakes + crossfade** (`TableC/blender/ladder/POSES-SPINNER.md`): baked light is frozen at the Home pose and turns with
  the disc. Bake the real rest angles from the ROM / script, not one per 90°. Route without patching VLM: `hide_from_others` pose COPIES of
  the unwrapped disc parts in their own split collection, each pose baked by a worker pass that removes the Home originals. Skip the
  scenarios of lamps riding the disc; give each copy a mask at its pose. Script: transforms to the drawn poses, LM Opacity = weight x lamp
  level, BM = nearest pose; then `vpx_pose_snap.py` (stage 4). Render-only check: gotchas/vlm-bake.md "Render-only test of one baked pose seen at another angle".
- **Two-sided spinner bake + fade:** bake both sides of the flag facing out (a copy turned 180° about the axle, baked in its own pass),
  swap by spin angle where the flag is EDGE-ON to the bake camera (not at 0°: the camera looks down).
- **UV-baked playfield with hole walls packed into the holes** (stage 2 A.5): `TableC/blender/scripts/tc_pf_merge_walls.py`; the side
  strip for walls that do not fit is not built.

## Other bake outputs (built, on demand)
- **No-bake release:** when the team wants the modelled parts before a bake, export each bake group joined per VPX material as plain
  primitives on a COPY of the extract, hide the placeholders, then release. Poly-check first (hardware and bevelled plastics are
  far too heavy unbaked); layers per kind (`ramp_vis` / `ramp_phys`). Scripts: `TableB/blender/scripts/tb_release_export.py` ->
  `tb_release_build.py`.
- **Collision-only integration table:** it still shows the OLD visuals, so plan the visuals in the same build: export every installed
  part's bake mesh as plain VPX primitives (names = the part's plain name, collider = `zCol_<Part>`), old visuals invisible +
  non-collidable (not deleted: triggers and lights reference them), heavy sheets decimated first. Check each visual's bounds against its
  collider in VPX units. Worked example: `TableA/table/v1.86/build/integrate_vis.py`.

## Closed since they were listed (do not re-open)
- "4K size + speed plan" (lossy WebP pages, HDR lightmaps as 8-bit WebP x Opacity): built as `vpx_size_pass.py` (stage 5).
- `overlay-zmask` runner patch: replaced by `vpx_depthmask.py` after every export (stage 4).
- Nesting retries taking hours: fast placer (stage 3 step 9).
- High-poly fastener heads: decided against (stage 2 A.4).
