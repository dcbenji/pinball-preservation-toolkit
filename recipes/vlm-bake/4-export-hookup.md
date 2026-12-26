# VLM bake 4: export, bake QA and VPX hookup
Status: proven. Proven on: Table C (2026-10-06, v0.0.4 2026-10-14), Table B (v0.009..v0.015), Table E (2026-11-08). Index: `recipes/vlm-bake.md`.

## When
After pass 2 of any rung, and for every re-export. Hookup scripting is written once per table and re-run on each new export.

## Inputs
- The finished bake copy + its `- Bakes` folder.
- A COPY of the current table build as the export target, at the exact path the bake signed (`table_file`); never the source or release table.
- The table's hide list, depth-mask config and hookup script block.

## Steps
1. **Prepare the export target** (before the bake signs it): `vpxtool extract -f <copy.vpx>` -> `tools/vlm/vpx_table_prep.py <extract>
   --hide-list <t>_hide_list.json` -> `vpxtool assemble` -> `verify`. It applies the hide list (items the bake replaces; colliders stay
   collidable), sets Light faders to none, clears `playfield_material` (else a pink / grey
   wash), and adds the VLM materials as new-format `MATR` via `vpx_vlm_mats.py` + `vlm_materials.json` (gotchas/vlm-export-hookup.md " VLM's
   auto-added"; otherwise every BM renders pink). After every export MATR count = MASI count. Also `[Player] ForceBloomOff = 1` in the
   table ini before anyone judges (gotchas/vlm-export-hookup.md "Pink/grey wash", "Bloom off").
2. **Export** runs at the end of pass 2, or alone: `tools/vlm/vlm_reexport.py` on the FINISHED bake copy (~1 min, applies the export fixes
   itself; `--depth-mask-config cfg.json` runs the Depth Mask step). Never re-copy the live blend over the bake copy: that loses
   `VLM.Result` (gotchas/vlm-export-hookup.md "After a bake, re-export from the FINISHED bake copy").
3. **Depth Mask:** `vpx_depthmask.py` with the table's config (stage 2 E) after EVERY export; `--check` reads back.
4. **Pose copies** (a part baked again at other angles): `vpx_pose_snap.py` after the export and Depth Mask pass, before `importvbs` /
   prune, so one pose's lightmap never z-fights another pose's BM.
5. **Bake QA.** Read the export itself (olefile over `GameStg/GameItem*`: NAME, LMAP, ADDB, light BULT / SHBM / TRMS), the extracted
   script and the bake log:
   - **Names <= 31 chars:** every `LM_` / `BM_` name the script arrays reference exists in the VPX (gotchas.md "VLM's script arrays cut").
     Short light-collection names (`I` / `F` / `GI`) and bake-part names within the budget (TB: 14 chars).
   - **Lightmaps vs lights:** every VPX light has a lightmap or belongs to a string whose synced light has one, and the script drives that
     synced light with its string. Every baked light is exported bulb-mode, bulb mesh hidden, transmission 0.
   - **HDR:** base pages WebP; lightmap pages EXR when any range > 1 (gotchas/vlm-bake.md "VLM keeps HDR").
   - **The render host had every file:** no `missing images / missing libraries`, `Unable to open`, `linked data-blocks are missing`
     (gotchas/vlm-bake.md "A linked library").
   - `vpxtool verify`; game-item counts by type against the source.
   - Harmless log noise: degenerate walls discarded, EEVEE "too many samplers" during group masks, a packed IBL that cannot re-pack,
     `Image file  does not exist` from a VPX material with Use Image 0.
6. **Hookup script.**
   - **Arrays:** VLM writes its arrays block into the EMBEDDED script (gotchas/vlm-export-hookup.md "VLM writes its arrays block into the EMBEDDED script"):
     move it into the sidecar `.vbs`, then re-embed. Patch every script reference to items the export removed (gotchas/vlm-export-hookup.md "VLM's export
     (`remove_all`)").
   - **Flip rule** for every VPX-imported movable (gotchas/vlm-export-hookup.md "VLM exports a VPX-IMPORTED primitive's mesh turned 180 deg"): the script
     overwrites every BM / LM transform once at init, then writes original-semantics values through helpers. Turntable parts orbit the disc
     centre on the table's own rotate formula.
   - **Fades:** LMs synced to a VPX Light fade with it (Faders = none). Flasher-synced LMs, missing lights and IntensityScale-driven lights
     get Opacity from the lamp level in the script (gotchas/vlm-export-hookup.md "VPX fades a lightmap only by the VPX *Light*"). LM Opacity above 100 works
     (x2 brightness without a re-bake).
   - **Halos:** baked lights come out in bulb mode with halos on: the script hides them (Flashers `.Height = -2800`, baked Lights
     `.Visible = False`; the lightmaps still sync). A light-linked fixed flasher keeps its light off a turntable.
   - **Page splits rename prims:** a group that overflows a page exports as `BM_<group>`, `BM_<group>_001..N` (LMs alike). Every step that
     matches a prim by name uses `^(BM|LM_.*)_<group>(_\d{3})?$`. Diff the build log's per-step counts (drops, hides, binds) against the
     previous build and fail when a count falls.
   - **Cab / VR hide groups (every table, every build):** side rails, lockdown bar, side blades and any cabinet back wall are each their
     OWN bake group, and every build ships an F12 option per group, "auto / show / hide", hiding the BM and all its LMs together; auto =
     hidden in cabinet and VR rendering modes, shown on desktop.
7. **Black lightmap chatter:** an additive LM passes the depth test only where its depth is bit-identical to its own BM's; lit and unlit
   shader pipelines differ by a few ULP on NVIDIA Vulkan and Metal (not on RADV, so home-server never shows it). Fix in the script, no
   re-bake: `tools/vlm/vbs/lmpull-fix.vbs` (every LM pulled toward an approximate eye, eps 1e-5 ~ 0.03 VPU, plus a patched `VLMXY`; paste
   the block, replace `VLMXY`, call `LMPullInit` before the script's ready flag). A fixed-direction Z lift makes it worse. Test = a copy
   with every LM hidden at start (no chatter -> it is the LMs). Evidence `TableC/blender/bake2k/CHATTER-1012.md`.
8. **REQUIRED Table Options: "Room Light" and "Ball Shadows"** (every VLM release, test builds too). Same names / ranges / defaults:
   - `Room Light` = `Table1.Option("Room Light", 0, 1, 0.01, 0.5, 1)`. VPX draws an unlit BM as 2 x material base x texture and VLM ships
     base 0x7f, so base 0..0xFE = 0..2x the baked world light while lightmaps keep theirs: `GetMaterial` / `UpdateMaterial` on
     `VLM.Bake.Solid / Active / Clear` (extra VLM materials scale from their own base, x 2 x lvl, capped 0xff), plus
     `Table1.EnvironmentEmissionScale = 2.0 * (0.4 + 1.2 * lvl)`, then toggle `DisableStaticPrerendering = True : False` (most BMs are
     static pre-rendered). It scales the BAKED world light only; it is not VPX's night setting. BM `.Color` can only darken: wrong tool.
   - `Ball Shadows` = `Table1.Option("Ball Shadows", 0, 1, 1, 1, 0, Array("Off", "On"))` -> `.Shadows` on the area GI lights.
     Ray-traced ball shadows (VPX 10.8): `Light.Shadows = 1` makes the ball shadow the lightmaps whose `light_map` is that light, so the GI
     must be baked split BY AREA with each group's light at a real bulb at bulb height (Fish Tales: 7 GI groups, shadows on 5, height 25).
     One light per merged string gives a blob or wrong-direction shadows. Retire old ball-shadow primitives when RT shadows are on.
   - Copy the block from TC v0.0.4 (`TCRoomLight` / `TCBallShadows` / `Table1_OptionEvent`) or TB
     (`TableB/table/release/v0.009-test2/tools/tb_t2_fixes.vbs`).
   - Check: both entries in the built table's F12 menu; Room Light at 0.15 / 0.85 visibly changes the room.
9. **Ball reflection (optional):** by default the ball reflects a stock image, not the baked table. Bake one: a Cycles equirect camera at
   ball-centre height, World + GI on, inserts / flashers / pose copies / REF off, film NOT transparent, near clip just past the ball
   radius; resample into VPX 10.8's equirect convention, divide by the table's `env_emission_scale`, EXR as `ball_image`,
   `ball_spherical_mapping` False. Put the cabinet / side blades in the scene or the room HDRI shows above the rails. Worked script with
   the axis convention and calibration: `TableC/blender/ballenv/tc_ballenv_render.py`.
10. **Test in VPX.** A timed in-script sequence on a test copy (xdotool keys into VPX are flaky): poses, lamp steps, isolation (hide all
    LMs / one group). For an artefact nobody can place, a bit-coded hide test: step k hides every item whose index has bit k set. Move only
    visuals in pose tests (gotchas/vpx-runtime.md "A VPX pose test that overrides a mech"). Compare frame time with the previous build.
    - Test copies: hard-link the `.vpx` under a new name and change only its sidecar `.vbs` (the sidecar overrides the embedded script).
      VPX keeps a ~440 MB cache per table NAME (`<table dir>/cache/<name>`) and remembers option values per name: delete both with the
      copy. Re-embed into the release copy only.
11. Then stage 5 (LM slim -> size pass -> load check).

## Re-nest without a re-bake
Fix the bake blend (e.g. whiten a colour layer), remove every `VLM.Result` object's `UVMap Nested` layer and the `_vlm_nesting_checkpoint*`
scene keys, run nestmaps, then `vlm_reexport.py` (gotchas/vlm-bake.md "[TC] Re-running VLM nestmaps"). Needs the copy's `- Bakes/Renders`.

## Isolated part fidelity test (when a look differs between Blender and VPX; ~15 min)
Bake ONE part under ONE lighting state, export it into a throwaway dark table, screenshot it in VPX and compare with a Cycles render from
the same camera. Tools `vpx_fidelity_table.py` (VPX host) + `vlm_part_fidelity.py` (Blender); each docstring has the full commands.
1. **Table** (5 s): `vpx_fidelity_table.py make --donor <current build>.vpx --out DIR/fid.vpx --eye X,Y,Z --at X,Y,Z --fov 26 --lights
   <lamps under test>`. Stripped from the real build, so tonemapper / exposure / VLM materials are the game's; camera written to
   `fid.pov.json`. Eye ~10-12 in from the part, 30-40° down; camera mode has no yaw.
2. **Build:** `blender -b <COPY of the VLM blend> --python vlm_part_fidelity.py -- build --parts A --scenario <s> --table DIR/fid.vpx --out
   FID.blend --world 0.5:0.05 --height 2048 --tex 2048 --spp 256 --sizes <bake_sizes.json> --live <live blend>`. Same sheet size and spp as
   the real bake.
3. **Render** (2 min at 4K): `render --pov DIR/fid.pov.json --out OUT` writes `all` / `base` / `lm` EXRs with AgX, Standard and
   `_vpxreinhard` PNGs.
4. **Bake** (~1-2 min): `bake`, step by step. A material change = a fresh `build` (renders are cached by file name).
5. **VPX** (~20 s per variant): `variant --vpx X.vpx [--tonemapper agx|filmic|neutral] [--state 0.5] [--lm-opacity 200] [--bm off|--lm
   off]`; `gamedata --set 'key=value'`; `grab --vpx X.vpx --out shot.png` (stops only its own PID).
6. **Read:** `compare shot.png OUT/blender_all_vpxreinhard.png [--center x,y]`. Mean |d| <= ~4 and silhouette mismatch < 1 % = VPX shows
   the radiance faithfully: fix the look in Blender, judged in the `_vpxreinhard` view. A real gap: toggle one hypothesis per variant
   (tonemapper, state / Opacity (brightness = state²), BM only / LM only) and check the export's `hdr_range` (> 1 = EXR page; BMs clamp at
   1.0).
- LM-only shows the LM's back faces (lightmaps draw unculled). A throwaway table has no ROM: log a lamp's in-game level separately.
- Cleanup: delete DIR, the blend copies and their `- Bakes` folders; keep the comparison sheets.

## Checks
- Step 5's QA list; MATR = MASI; `tools/vbs_lint.py` on the embedded script.
- F12 menu shows Room Light, Ball Shadows and one option per cab / VR group.
- Hookup step counts not lower than the previous build's.

## Traps
- The export target path is part of the bake's signature: edit it in place, never move it.
- `Sqr(level/255)` lamp scaling in the script does not block the size pass; a script that writes Opacity on an LM does (stage 5).
- Next-bake look rules from TC's hookup round: flasher bulbs incandescent white (~3200 K), colour only from the dome or plastic; more
  render samples for unwrapped flasher domes; side blades unwrapped, optionally in two looks behind a table option.
