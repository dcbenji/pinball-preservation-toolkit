# Brushed steel + ball-contact wear look kit (v2, 2026-10-03)

**The approved brushed-stainless look with the ball-guide wear mark, as data you copy, not a description you rebuild.** The owner approved it on the
Table B right ramp (2026-10-02: "that looks great, we need to save that process as our ball guide + brushed metal preset so we don't have to go
through the process again"). **The kit is the source of truth for the look:** the owner's future changes go into the kit (below), then get re-applied.

Why it exists: the TB right ramp took four material rounds (seams, an invisible band, washed-out satin, a band too wide, too pale). The lessons are in
`look.json` (per parameter: what it does and what goes wrong) and `refs/` (approved frames + one failure frame per lesson).

## When to use it
- Stainless sheet ramps, ball guides, metal habitrail floors and walls: anything flat or formed sheet steel the ball rides on or against.
- NOT chrome wire (the wireform's `LW chrome`), not hardware (screws, posts: the parts library's metals).

## What's in it
- `brushed-steel-look.blend`: the two finished materials `Kit Stainless brushed` (the sheet) and `Kit Stainless brushed wear` (the walls' channel side: the
  same node tree + the ball-contact mark), fake user ON, procedural (no images, no libraries). Two template objects showing the usage:
  `KIT_floor_strip` (UV U along the travel, 16 in per UV unit) and `KIT_wall_strip` (stands on it; Solidify with material_offset 1 + rim 1 so the
  channel-side faces carry the wear material; UV V = height above the floor top; custom property `rr_wear_cut` = 0.0).
- `look.json`: every parameter with its approved value, unit, what it does, what goes wrong when it is off; the UV convention + tolerances; the judging
  setup (HDRI, pinned exposure, frames); provenance.
- `bs_materials.py`: the node-tree builder (a copy of TB's `tb_rr_materials.py`, same parameter names and values, table-agnostic material names).
  `bs_build_kit.py` rebuilds the blend from it (and asserts `look.json` agrees).
- `bs_apply_look.py`: applies the look to a table's parts, **after checking their UVs** (below).
- `bs_grain.py` (G21, 2026-10-10; table-agnostic port of TC's `tc_steel1_lib` grain_layout / ball_side + the kit-check driver): builds the kit-convention grain UV layer per MESH COMPONENT (one object / ramp / guide = one group: U along the ball's travel on decks, along the foot line on walls, V = height above the floor top, 16 in per unit), `kit_checks` runs the kit's own `check_uv` per face class, `ball_side` picks the wear faces, `pick_kind` guide / ramp. Used by `tools/vlm/vlm_apply_table.py` (Table F `TFGrain` on 8 parts); TC keeps its own `tc_steel1_lib.py`.
- `bs_compare.py`: `gate` (side-by-side render) and `diff-materials` (node-tree diff against a table's own copy).
- `bs_selftest.py`: opens the kit blend, checks the materials / the template wall's evaluated mesh, runs the apply script on scratch objects and checks
  that it REFUSES five kinds of wrong object (17 checks).
- `refs/` + `refs/README.md`: owner photos, approved renders, two failure frames.

## Applying it to a part (3 steps)
1. Lay out the UVs the kit's way (preconditions below). The kit does NOT generate UVs: for a layout see TB's `tb_rr_model.wall_panel` (walls) and
   `floor_uv` (floor) under `TableB/blender/right_ramp/`.
2. Look first, no `--save` (everything is in memory and reported; a refusal changes nothing):
   `Blender -b <part.blend> --python bs_apply_look.py -- --wall Ramp_WallRight,Ramp_WallLeft --floor Ramp_Floor --channel-ref Ramp_Floor --cut Ramp_WallLeft=0.45`
   then the same with `--save` (backup to `_backups/` next to the blend). Options in the script's docstring: `--plain` / `--coll NAME:ROLE`, `--travel x,y,z`,
   `--gauge`, `--update` (older kit_version), `--replace OLDMATERIAL` (remap a table's earlier brushed steel onto the kit's).
   It appends the materials only if missing, by exact name (never `.001`), assigns the slots (wall: slot 0 wear on the channel-side faces, slot 1 plain;
   Solidify offset -1, material_offset 1, rim 1), smooth-shades the wall faces and sets `rr_wear_cut` per wall.
3. **THE GATE (before any tuning):** `~/.venvs/ta-plastics/bin/python bs_compare.py gate --target <part.blend> --objects <a wall + floor> [--aim x,y,z] [--camera CAM] --out gate.jpg`
   renders the kit's template channel and the target's patch under the same HDRI and the same pinned exposure and writes one JPEG; look at it (and show the owner).
   Tune only after that, per table, in the table's own docs.

## UV and shading preconditions (checked by `bs_apply_look.py`; it refuses, it does not guess)
- UV layer named `UVMap` (the material reads that name), **or the layer you name with `--uv-layer NAME`** (all three scripts); **16 in per UV unit** in U and V (+-10 %).
- **On a VLM table use `--uv-layer`** (added 2026-10-06): VLM bakes into `UVMap`, so the bake unwrap must not be the grain. Keep the
  kit-convention grain on its own layer (TC: `TCGrain`; never an old VPX atlas layer such as TC's `TCTex`, U along the travel on 0 % of its decks),
  then `bs_apply_look.py ... --uv-layer TCGrain` / `bs_upgrade_table.py ... --uv-layer TCGrain` / `bs_compare.py gate ... --uv-layer TCGrain`.
  The checks then measure that layer, and `ensure_materials` points the kit materials' UV Map + Tangent nodes at it (`retarget_uv`, stored as the
  material property `kit_uv_layer`). One layer name per table: the two materials are shared by every steel part. VLM's batch-bake rewrite leaves
  explicitly named UV / Tangent nodes alone. `bs_compare.py gate` also takes `BS_BLENDER=blender` (the Blender to call) and `BS_PRELUDE=<script>` (run first, e.g. a path-remap prelude) to run on render-pc.
- U = inches along the ball's travel / 16, within 10 deg (area-weighted median; `--travel` for parts the automatic direction cannot read).
  On a wall the check is that U runs along the foot line (V vertical fixes the rest).
- **Wall V = inches above the floor TOP at that station / 16**, increasing upward (dP/dV within 10 deg of world up; the wall's foot at V about 0; a mouth tab that hangs below
  the floor has negative V). The wear line is placed by V (ball centre 0.531 in).
- Wall normals point INTO the channel (`--channel-ref <floor>` checks it): Solidify offset -1 thickens away from the channel, and the original faces are the wear ones.
- **Wall faces smooth-shaded** (the script does it). Flat wall segments + the anisotropic tangent = a panel seam at every segment (`refs/FAIL_rr_v3_channel_up_hdri.jpg`).
- Floor and walls get the same steel; only the wall's channel side carries the wear.

## Parameters most likely to be touched per table (all in `look.json` / `bs_materials.py`)
- `ROUGHNESS` (v2 0.21; the biggest single knob: 0.12 = mirror, 0.36 = dull satin), `BASE_COLOR` (v2 0.55; v1 0.45 went brown-dark once shinier), `GRAIN_FINE` (v2 strokes ~0.55 in), `GRAIN_BUMP` (v2 0.30: at roughness ~0.2 the strokes vanish without it).
- `SHEET_ANGLE_DEG` / `SHEET_TONE` (v2 5 deg / 6 %): every object is its own sheet, so a separate part (a flap) does not read as welded to its neighbour.
- Wear: `WEAR_LINE_WIDTH` (0.03 in: a thin line, never a wide band), `WEAR_LINE_TINT` (0.50), `SCUFF_SHARE` (sparse by design).
- **Per wall weight: the object's custom property `rr_wear_cut`** (0 = full .. 1 = none). TB: the run curves left, so right wall + outer U 0.0, left 0.45, hairpin 0.60.
  Give the wall the ball presses full wear and the others less.
- Do not change `Anisotropic Rotation` 0.25 (the tangent is turned 90 deg on purpose), and do not let the wear band keep its anisotropy (`WEAR_ANISO_KEEP`).

## Judging (so the gate means something)
Machine-shop HDRI (`look.json` judge.hdri), camera rays see black, Cycles 192 spp, caustics off, clamp indirect 30, bounces 16, Standard view transform,
**exposure pinned: macro EV -1.0, ramp distance EV -2.3.** A render script that auto-keys exposure hides colour changes (it did in v3b / v3c: the owner saw
"not dark enough" while the renders looked alike). The gate runs on a tiny patch with Cycles on this Mac and refuses on battery power. Full frames (whole ramp,
bake camera) go to render-pc (SKILL.md Norms): run the Blender half there, `blender -b part.blend --python bs_compare.py -- render-target OUT --objects A,B --camera CAM --ev -2.3 --no-macro`
(not yet run from this kit; the Mac gate is the tested path).

## Changing the look (the owner's changes and additions go here)
1. Try the change on a table first (a test set, as usual) and get the owner's pick. Judge it at ramp distance and in macro, at the pinned exposures.
2. Put it in the kit: the value in `bs_materials.py` AND `look.json` (`bs_build_kit.py` refuses to build if they disagree); a new look element = node-tree code in
   `bs_materials.py` plus a `look.json` entry. Bump `KIT_VERSION` (bs_materials.py) and `look.json` `version`; add a line to the changelog below.
3. `Blender -b --factory-startup --python bs_build_kit.py` (the old blend is kept in `_backups/`), then `Blender -b brushed-steel-look.blend --python bs_selftest.py`.
4. Re-render `refs/` for any frame that changed; re-run the gate on a table.
5. Re-apply to the tables that should follow: `bs_apply_look.py ... --update` (re-appends the materials whose `kit_version` is older).

## Known limits
- The wear line shows less under flat neutral light (the strokes and the line are specular effects).
- An upward-facing floor takes the HDRI's tint (TB: the floor reads tan against silver walls under the warm machine-shop HDRI; they match under a neutral dome). That is the
  lighting: floor and walls are one material.
- Scuffs are sparse by design (about a dozen faint nicks per inch on a full-weight wall; the left wall about half); they do not show in a macro frame at every spot.
- A macro test strip does not predict how the grain reads at ramp distance (judge at both).
- TB's U / hairpin walls are still 7.5 / 15 deg polygons (smooth-shaded; more segments would move the surface about 0.004 in, which needed the owner's go).
- **VLM bake: OPEN.** The kit has since gone through VLM bakes (TC with `--uv-layer TCGrain` from 2026-10-06; the TB right ramp in the TB 4K bake,
  2026-10-29), but no baked-vs-approved side-by-side is recorded here. The look is procedural with no screen-space nodes and no world dependence, so it is
  expected to bake like any Principled metal. Until a comparison is recorded, check the first bake of a new table against `refs/`.
- The apply script handles single-material sheet parts (a floor: one material, a wall: wear + plain); the travel direction is read automatically only on strips a few inches wide.

## Where it came from
Table B right ramp, 2026-10-02 (`TableB/blender/right_ramp/`: `tb_rr_materials.py`, `Table B-right-ramp.blend`,
`CHECKPOINT.md` entries dated 10-02 "materials pass" and rounds 2, 3, 4, test sheets `_checks/materials_v1/`, renders `_checks/render_v3/out/`). The wear look was ported from the
parts library's `Metal - Aluminium Ball Guide` (hardware batch 4, as used on the table's ball guides); the thin line + scuffs replaced its broad band after the owner's
photo b16. Node trees identical to the part's at kit build (`bs_compare.py diff-materials`: 0 differences over 121 nodes, 158 links, 510 input values).

## Changelog
`CHANGELOG.md` beside this file.
