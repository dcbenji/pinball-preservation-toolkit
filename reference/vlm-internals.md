# VLM (vpx_lightmapper) internals: what the code does, what it costs

> **Legacy fork.** Line numbers (RB:/MB:/NB:/EX:/U: refs) and the add-on path below are the legacy 3.0.21 fork's, read 2026-10-05.
> The default add-on is now the native VLM build (`recipes/vlm-bake.md` "Toolchain"); the code paths here are still the best map of what
> VLM does, but re-grep before trusting a line number. The cost numbers below (TC 2k, 4070) are repeated with later runs in
> `recipes/vlm-bake/6-cost-model.md`; use that file for planning.

Source read of the INSTALLED addon (TC / TB / TA all use it), with real numbers from the TC 2k test bake. Written by
Written 2026-10-05. Read-only study: nothing in the addon, blends or recipes was changed.

- **Addon (legacy fork):** `~/Library/Application Support/Blender/5.2/scripts/addons/vpx_lightmapper/`, `bl_info` version 3.0.21
  (README calls itself "3.0.16, Blender 4.5-5.2": a 5.2 port with LDR/HDR nestmap separation, checkpoint/resume and
  a cross-platform CFB writer). The 18 `.py` files are byte-identical on the Mac and render-pc (md5, 2026-10-05). It is
  NOT upstream master; several behaviours below (HDR split, BM clamp, resume) are this fork's.
- **Citations:** `__init__` = `__init__.py`, `RB` = `vlm_render_baker.py`, `GB` = `vlm_group_baker.py`,
  `MB` = `vlm_meshes_baker.py`, `NB` = `vlm_nestmap_baker.py`, `NEST` = `vlm_nest.py`, `EX` = `vlm_export.py`,
  `U` = `vlm_utils.py`. Line numbers are the unpatched files.
- **Our runtime patches:** the patch list (legacy text patches 1-10, native switches) and why each exists live in
  `tools/vlm/vlm_patch.py` and `recipes/vlm-bake/3-bake-run.md` step 5 ("Switches (native) and patches (legacy)"). The four that
  explain numbers below: `denoise-name` (RB:1113, 5.2's File Output writes `<name>Image`), `area-aoi` (RB:70-74, AREA lights
  get the point-light radius x2: 10.9k pairs -> 4.9k), `object-log`, `light-link-iter` (RB:1049-1056 iterated
  `receiver_collection.all_objects` while linking into it).

## TC 2k test bake: the numbers used below (render-pc, RTX 4070, 2026-10-05)
- Settings: PF render height 2048 -> render 1183 x 2295; tex 2048; 256 spp, clamp 30; use_bake sheets x0.5 (136
  objects, 14.9 Mpx); 99 scenarios (World solid + 98 lightmaps: I 143 lights, F 12, GI 35 in `split` mode); 7 render
  groups from 223 object masks; `--shards 3` (2 pair workers + main).
- Groups step: 22 s object masks + 9 s group masks.
- Pairs (use_bake object x scenario): 4,879 baked EXRs (median 34 scenarios per object, max 96); workers logged 4,786
  performed + 8,381 skipped (no influence) in 7.78 worker-hours = **5.85 s per performed pair** with 2 workers
  running at once; a skipped pair ~0.1 s (least-squares over 132 object-done lines).
- **One pair, median of 499 (worker0.log Cycles timestamps): 2.55 s before Cycles starts + 1.34 s shader/image load
  + 1.16 s sampling + compositor denoise + EXR write + 0.19 s EEVEE influence render = 5.27 s.** Path tracing is at
  most ~20 % of a pair; the rest is per-call scene sync (GPU 0-10 % busy, P2).
- Group renders (main, after the workers): 7 batched Cycles renders, 06:10 -> 06:18:53, **~75-90 s each** for
  97/97/97/94/88/81/30 scenarios = 584 scenario renders (~0.9 s each). Then 8.5 min re-walking the 136 cached
  use_bake objects (06:18:53 -> 06:27:26) before the step could finish.
- Meshes 1 h 03 min; Nestmaps 19 min 16 s (18 nestmaps); Export 46 s; `- VLM.vpx` 550.8 MB.
- Result: 74 bake meshes -> 77 BM prims (3 split by nesting) with 509,202 tris; 455 LM prims with 1,338,584 tris
  (455 of 98 x 74 = 7,252 possible scenario x mesh pairs survived pruning). Base meshes: Parts 218,020 tris, Overlay
  82,821, TB_Bmob 57,828, Plywood 33,413, Toy2 30,480, PF 5,867. LM tris by mesh: Parts 534,700 over 83 LMs, Toy2
  218,569 over 27, Overlay 167,949 over 43, TB_Bmob 162,423 over 5 (one GI LM of Parts kept 128,285 of 218,020).
- LM HDR range: min 0.02, median 2.3, p90 76, max 461 -> 10 of the 14 lightmap nestmaps are EXR.

## 1. Pipeline end to end (Batch All, `__init__`:549-934)
- Five steps in fixed order, each optional: `groups -> render -> meshes -> nestmaps -> export` (`__init__`:891-897).
  The blend is saved after every step (`__init__`:925-929). A skipped step must already be "complete" (deps at
  `__init__`:829-834).
- **Resume = two separate mechanisms:**
  - Batch manifest `<blend> - Bakes/batch_manifest.json`: per step, a SHA-256 of the blend path, ~13 scene settings
    (`table_file, render_height, render_ratio, padding, tex_size, remove_backface, keep_pf_reflection_faces,
    denoise_prefilter, max_lighting, hdr_auto, hdr_custom_range, export_mode, export_prefix`), camera matrix, every
    VLM.Bake object's name / vertex coordinates / matrix / 7 vlm flags, and every light's energy, colour, matrix and
    its collection's light_mode (`__init__`:593-640). NOT hashed: materials, images, world, Cycles samples/bounces,
    `bake_width/height`, bake masks, light linking. It only decides whether a step may be SKIPPED.
  - Render caches are keyed **by file name only**: a group is skipped when every `<scenario> - Group N.exr` exists
    (RB:358-368); a pair when `<scenario> - Bake - <obj>.exr` and `... - Influence - <obj>.exr` exist (RB:1062).
    Object masks are re-rendered only if missing or the wrong size (GB:120-123, RB:824-827). Changing samples,
    materials, sheet size or the world does not invalidate anything: new Bakes folder or delete the EXRs.
- **Groups** (`GB.compute_render_groups`, GB:43-158): reads VLM.Bake, camera; writes `Object Masks/<obj>.png`
  (EEVEE, 1 sample, 1024 px high), `Mask - Group N (Padded LD).png` (1024 high) and `Mask - Group N.png` (render size,
  Cycles emission override, `render_group_masks`, GB:161-256); sets `vlmSettings.render_group` on each object.
- **Render** (`RB.render_all_groups`, RB:247-1227): writes `Renders/<scenario> - Group N.exr` (projected parts),
  `<scenario> - Bake - <obj>.exr` + `<scenario> - Influence - <obj>.exr` (use_bake), optionally
  `NormalMap/DiffuseColor - Bake - <obj>.exr`. Builds a temp scene that copies EVERY `scene.render` and
  `scene.cycles` property (RB:293-298), `film_transparent`, Raw view.
- **Meshes** (`MB.create_bake_meshes`, MB:70-504): deletes all of `VLM.Result` (MB:123-125) and rebuilds BM/LM
  objects from the renders; nothing is cached per object.
- **Nestmaps** (`NB.render_nestmaps`, NB:70-249 -> `NEST.nest`): writes `Export/Nestmap N.exr/.png/.webp`, sets
  `UVMap Nested` and `bake_nestmap` on every result. Durable checkpoint: **saves the .blend after every finished
  nestmap** (NEST:284-306, 466-477; 18 saves of a 400 MB blend on TC).
- **Export** (`EX.export_vpx`, EX:108-815): reads `table_file`, writes `//<table> - VLM.vpx` next to the blend.
- Logging: `run_with_logger` adds a RotatingFileHandler on `//vlm.log` (4 MB x 3, U:350-365); parallel processes
  (our shards) interleave in the same `vlm.log`. Read each process's stdout log instead.

## 2. Render groups (projected parts) and light scenarios
- **Who is projected:** every VLM.Bake object that is not `indirect_only` and not `use_bake` (GB:107). `bake_to`
  objects render together with their target and inherit its group (GB:116-120, 138-139).
- **Group forming (greedy first fit):** objects sorted by projected bounding-box area, largest first (GB:107-109);
  each object's 1024-px EEVEE mask is dilated by `ceil(1024*2/render_height)` px (GB:72, 125-129) and goes into the
  first group whose accumulated mask it does not overlap (GB:130-138). Group 0 = the biggest object (TC: 362
  objects incl. the Playfield and its `bake_to` helpers); a single object that overlaps every group gets its own group
  (TC group 7: 1 object, 30 scenarios, still ~1 min of render).
- **Render size** (`U.get_render_size`, U:303-334): `rh = render_height * render_ratio / v_size`, where `v_size` is
  the playfield's share of the frame height from the bake camera; `rw = rh * scene aspect`. So "PF Render Height" =
  pixels along the playfield, and the frame is larger. The log's "expected playfield render of 534x2048" multiplies
  the playfield's width share by `rw` instead of `rh`: the real TC 2k playfield is ~1036 x 2048 px (~51 px/in across,
  ~45 px/in along). Changing render height/ratio calls `update_render_size` and rewrites `scene.render.resolution`.
- **Light scenarios** (`U.get_lightings`, U:631-650), one per child of `VLM.Lights` not `hide_render`:
  - `solid` -> one non-lightmap scenario named after the collection (the base "BM" pass, world = collection world);
  - `group` -> one lightmap scenario for all lights in the collection (read recursively, `all_objects`);
  - `split` -> one lightmap per distinct SORTED set of `vpx_object` names; name = `<collection>-<alphabetically first
    vpx name>` (U:644-648). Two lights with the same set bake into one lightmap.
  - Sorted with world scenarios first (U:650). Lightmap passes use the collection's `world` (normally None = black).
- **What one group render costs:** all scenarios that influence the group go into ONE Cycles render using light groups
  (`lightgroups`, one per scenario) + one compositor OIDN denoise node per light group with the render's real
  Denoising Normal/Albedo passes (RB:427-680). Batch size = 1024 scenarios unless `max_lighting` > 0, then
  `max_lighting * 4096 / render_height` (RB:274-277). The render region is the UNION of the batched scenarios' AOIs
  (RB:460-466, 550-557): with any GI light in the batch it is 100 % (all 7 TC batches were 100 %). So **a group costs
  one full-frame render (~75-90 s at 2.7 Mpx / 256 spp on the 4070) whatever the scenario count**, and AOI only saves
  a scenario's light-group pass and output file when it touches nothing in the group.
  - Not batchable (fall back to one render per scenario, RB:686-713): scenarios containing a non-LIGHT emitter
    (emissive mesh/curve, RB:436-438); a second world scenario in the same batch (RB:439-446).
  - Memory: one light-group pass per scenario at render size (TC 2k: ~43 MB each, x97). At 4K this grows 4x:
    set `max_lighting` (or check VRAM) before the final bake. Untested.
- **AOI (area of influence)** (`get_light_influence_radius`, RB:52-108; `get_light_influence`, RB:111-171):
  - POINT/SPOT: radius `sqrt(0.0254 * W * emission / 0.01)` metres around the light (RB:66-74), i.e. where
    irradiance falls under `lm_threshold` 0.01. TC: GI 0.3 W -> 0.87 m (34 in, the whole table); insert median
    0.02 W -> 0.23 m (9 in; x2 = 18 in for AREA with our patch); F median 0.08 W -> 0.45 m.
  - Emissive MESH/CURVE: a measured table by emission decade and object size (RB:75-106), only for emission < 1000.
  - AREA (stock), any light whose Strength input is linked, `enable_aoi` off, or emission >= 1000: `(None, None)` ->
    full frame (RB:57-58, 63-64, 108, 125-126).
  - The sphere is projected to an ellipse and intersected PER PIXEL with the group's padded 1024-px mask in pure
    Python (RB:146-171); no hit -> `None` -> scenario skipped for that group / object.
  - A 0 W light has radius 0 -> never rendered anywhere. **TC: `Flasherflash20` and `FlasherFlash20_1` are 0 W in the
    live file: no renders and no lightmaps in bake2k** (log "Skipped (no influence)" for every group and object).
  - The ellipse's vertical extent uses `camera.rotation_quaternion`, but Fit Camera sets `rotation_euler`
    (vlm_camera:44), so it offsets along world Y. Close enough for VLM's inclined top-down camera.
- **Scene composition per render:** a temp `Indirect` collection with `indirect_only` = every VLM.Bake object except
  `hide_from_others` ones (RB:311-340); the group's objects (and each one's `bake_mask`) are moved to `Render`
  (camera-visible) for that group (RB:370-377). Lights are linked per scenario. RGB-LED scenarios render white
  (`is_rgb_led`, RB:220-225, 471-475; `use_temperature` still tints).

## 3. use_bake (UV-unwrapped) path (RB:765-1188)
- Runs after ALL group renders, object by object, scenario by scenario (RB:793, 1037). Per object:
  - Duplicates the object and applies **every** `show_render` modifier, no NoExp test (RB:800-813). The meshes step
    stops at the first `NoExp` (MB:209), so a NoExp modifier on a use_bake part is baked but not exported.
  - Object mask: EEVEE, 1024 px high, cached in `Object Masks/<obj>.png`, dilated like the group masks (RB:816-838);
    used as the AOI mask.
  - Three float images created at `bake_width/height x render_ratio` (RB:840-849); max 8192 per side
    (`__init__`:289-290). `Fit Bake Size` (`__init__`:1423-1494) sets the sheet so its texel density matches the
    projected render density along the selected UV edges.
  - Normal + albedo bakes ONLY if `bake_normalmap` (RB:896-1032); cached EXRs reused.
- Per (object, scenario) pair:
  - Light linking: every light of the scenario's collection is scanned; the duplicate is linked into receiver /
    blocker collections the original belongs to (RB:1044-1066; our patch 4). The blocker branch indexes
    `receiver_collection` (RB:1057-1064, stock bug: crashes on a blocker without a receiver).
  - AOI vs the object mask (`setup_light_scenario`, RB:184-234); skipped pairs cost ~0.1 s.
  - `bpy.ops.object.bake(type='COMBINED', margin=padding)` with `view_from='ACTIVE_CAMERA'` (view-dependent shading
    from the bake camera) and Cycles denoising off (RB:1079-1086).
  - Denoise in a separate compositor scene: OIDN with the `Bake_Normal` / `Bake_Albedo` images as guides (RB:731-771,
    1088-1113). **With `bake_normalmap` off (all 136 TC objects) those guide images are blank**: OIDN runs with
    empty normal/albedo guides. Quality impact not tested.
  - Influence map: an EEVEE camera render of the duplicate with the fresh bake as emission, at full render size,
    EXR DWAA (RB:1116-1155). The meshes step prunes this object's lightmap faces with it.
- **What a pair costs (TC median, 5.27 s):** 2.55 s Blender-side before Cycles logs anything (depsgraph + Cycles
  scene sync of the whole temp scene: ~700 bake objects indirect + lights) + 1.34 s shader compile / image load (every
  Cycles warning about the 70-closure material and the missing `VPX.Tex` image repeats per pair) + 1.16 s sampling +
  denoise + write + 0.19 s influence. P2's probe: `t = 5.7 s + 1.4 s per Mpx of sheet`. Each `object.bake` call
  re-syncs the scene: **scene weight, not samples, is the bill.**
- The main process re-walks every use_bake object even when workers cached all pairs (duplicate, modifiers, masks,
  AOI per scenario): 8.5 min on TC.

## 4. Meshes step (MB:70-504)
- **Bake targets:** one per direct child collection of `VLM.Bake`, from that child's DIRECT objects (MB:161-162;
  grandchildren are rendered but never exported). `bake_mode` `split` -> one target per object, named after it;
  `group` -> all objects joined into one target named after the collection (MB:163-178, 371-380). `bake_to` objects
  are replaced by their target (projected only).
- **Per object, before the join:** convert to mesh; apply modifiers up to the first `NoExp` (MB:207-215); one
  `Default` material per render group or per use_bake object (MB:237-240); UVs: projected parts get a fresh camera
  projection `UVMap`; use_bake keeps only `UVMap` (all other layers removed, missing -> object silently discarded,
  MB:242-249); both get `UVMap Projected` (camera) for pruning.
- **Optimisation, projected parts only** (`optimize_mesh = not use_bake and not no_mesh_optimization`, MB:204):
  merge by distance 0.001 x scale, limited dissolve 1 deg, delete loose (MB:256-267); LOD decimate when the biggest
  face is under `(16 * render_h / 4096)^2` px (TC: 80 px^2; screws 105 -> ~50 faces, bulbs 858 -> ~450) (MB:113-115,
  271-291); **backface removal** of faces pointing away from the camera (`remove_backface` 0 = remove all backfaces;
  MB:301-332).
- **All parts, including use_bake:** triangulate; split edges longer than 0.1 of the projected frame, up to 8 rounds
  (MB:335-367). So use_bake parts keep their full density AND every backface, plus extra cuts on long edges.
- **Join + pivot:** the group is joined (MB:371-380); origin = the `is_movable` ("Use as pivot") object's matrix if
  any, else the single object's matrix, else the bounding-box centre (MB:388-396); mesh moved into that frame.
  Faces sorted by distance to the camera (front-to-back opaque, back-to-front translucent, MB:399-403). A white
  vertex colour layer is added for seam fading (MB:406-407).
- **BM objects:** one per solid scenario: `BM.<target>` (or `BM.<target>.<scenario>` with several solid
  scenarios), HDR range = max of that scenario's global influence map (MB:146-157, 415-433).
- **Lightmap pruning, per lightmap scenario x bake target** (MB:449-489):
  - Prune map = `min(256, render_h)` high (TC: 131 x 256, ~9 x 9 render pixels per prune pixel) (MB:116-119).
  - Visibility map: each target's triangles rasterised in camera UV (no depth test: hidden faces count too)
    (MB:514-585).
  - Influence map: every `<scenario> - *.exr` (group renders + `Influence - <obj>`, not `Bake -`) max-filtered down on
    the GPU; R = luminance, G = max channel (MB:588-696).
  - A face is kept if any prune pixel it covers has global max > **0.01** (`get_lm_threshold`, U:294-300) AND its own
    render id's luminance > 0.01 (MB:719-728); the 1-ring of neighbour faces is kept too, with vertex colour 0 so the
    nestmap fades the seam (MB:735-745).
  - **HDR range** of the LM = max of the scenario's GLOBAL max-channel under the target's covered pixels (MB:722-723),
    not the LM's own brightness. LM dropped if no faces or range <= 2 x 0.01 (MB:477).
  - `LM.<scenario>.<target>`, `bake_sync_light` = the scenario's light names (MB:456-489).
- Movables vs groups: a `split` collection gives one BM + one LM per lit scenario PER OBJECT (each its own prim and
  pivot); a `group` collection gives one BM + at most one LM per scenario for all its objects together.
- Cost (unmeasured split of TC's 63 min): per scenario it rebuilds the influence map from every EXR of that scenario
  (up to 7 groups + 136 influence EXRs) and, for each of the 74 targets, copies the whole base mesh, flat-shades it,
  enters edit mode and runs the Python prune loop (MB:449-489, 699-746). Parts (218k tris) is copied 98 times.
  Fewer/lighter targets = a faster step.

## 5. Nestmaps (NB:70-249, NEST)
- Six separate nesting groups, never mixed: LDR bake meshes, LDR lightmaps, HDR lightmaps, and the same three with
  normal maps (NB:106-143, 218-223). LM with range > 1.0 -> HDR group (NB:137).
- **BM HDR is clamped to 1.0** (NB:150-153, 192-196): base bakes are never darkened in this fork, so BM values above
  1.0 clip in the 8-bit WebP. `hdr_auto` off sets EVERY object's range to the custom value (NB:121-126): <= 1.0 sends
  all LMs to WebP (clipped at 1.0 since LMs are never rescaled, NEST:798-801).
- **Island** = faces connected in `UVMap` (camera UV for projected, the unwrap for use_bake), overlapping islands
  merged (NEST:986-992). Size is measured in SOURCE pixels: the render size for projected parts, the bake sheet for
  use_bake (NEST:1004-1037). **So texture pixels come from render height (projected) and sheet sizes (use_bake);
  `tex_size` is only the page size.**
- An island bigger than the page in either direction splits the OBJECT into two result objects (NEST:1040-1088): more
  prims (TC: 3 extra BMs from the 4096-wide rail sheets on 2048 pages).
- Packing: page budget `pack_threshold = 0.85 x tex^2` (NEST:155); blocks sorted by pixel count, the largest spread
  over `n_min_pages = total / threshold`, then filled with the smallest (NEST:199, 227-236); bottom-left discrete
  placement with 4 orientations (NEST:1203-1268); on overflow the offending objects are dropped and the threshold
  lowered 1 % per retry (NEST:308-365). Padding = scene `padding` + 1 px each side (NEST:157), with a 2-px border fade
  and padding fill from the island's own interior (NEST:587-646).
- Page size cropped to used width/height, rounded UP to a multiple of 64 (mip levels; NEST:1188-1199, 1279-1297).
- Output: EXR (16-bit DWAA) + PNG + lossless WebP per page (NEST:864-925). LDR PNG is written through Standard (sRGB)
  view; HDR PNG linear. Values clamped to 1000 (NEST:645).
- Count = sum over the six groups of ceil(group pixels / (0.85 x page)) + overflow pages. TC 2k: 4 BM pages, 4 LDR
  LM pages, 10 HDR LM pages, all 2048 high, 704-2048 wide, 80-91 % filled; LMs are 14 of 18 pages.
- Time: TC prepare 8 min (an offscreen render of every island at full source size + Python span scans), nest 10.5
  min (Python placement), page render 24 s, plus a .blend save per page.

## 6. Export (EX:108-815)
- Reads `table_file`, writes `//<table> - VLM.vpx`. The source table's items are copied with edits:
  - Items in layers `VLM.<prefix>Visuals` / `VLM.<prefix>Lightmaps` (a previous export) are dropped (EX:290).
  - Baked objects (any VLM.Bake object's `vpx_object`) get their visibility fields set False (EX:284-285);
    `remove` / `remove_all` also DELETE baked items that are not colliders (EX:291-293). `remove_all` also deletes
    images used only by removed items (EX:518).
  - Baked lights (any `vpx_object` in VLM.Lights): bulb mode on (`BULT`), bulb mesh hidden (`SHBM`), transmission 0
    (`TRMS`) (EX:262-276). Baked flashers are pushed to height -2800 (EX:278-282).
  - A source `playfield_mesh` outside the VLM layers is hidden and keeps the physics; otherwise VLM adds an invisible,
    collidable `playfield_mesh` quad with the table's friction/elasticity (EX:283-288, 323-344).
- **Each result -> one Primitive** (EX:346-499):
  - Name `export_name` = prefix + name with `.`, space, `-` -> `_` (EX:35-37), e.g. `LM_I_lBat1_Parts`.
  - Position: `VPOS = (x, -y, z) / scale`; rotation `RotX, RotY, -RotZ` in degrees (or the ObjRot fields when the
    pivot has `use_obj_pos`) (EX:366-395); vertices `(x, -y, z)`, normals `(nx, -ny, nz)`, `v -> 1 - v`, triangle
    winding reversed (EX:441-446). This is the "exported rotation flip".
  - Image `VLM.<prefix>Nestmap<N>` (+ `- NM` if it has a normal map) (EX:396-397).
  - Material: lightmaps none; opaque collection `VLM.Bake.Solid`; translucent `VLM.Bake.Active`; or the collection's
    `vpx_material` (EX:400-408). The exporter adds `VLM.Bake.Solid`, `VLM.Bake.Active` and `VLM.Lightmap` to the
    table if missing (EX:701-772) but ONLY in the legacy MATE chunk, which VPX 10.8 drops when the table has MATR chunks (= dummy pink material): put them in the SOURCE table in the new format (gotchas.md); `VLM.Lightmap` is never assigned.
  - Lighting off (`DILI` 255, `DILB` 1), toy (not collidable), no hit events (EX:412-425).
  - **Static rendering** (`STRE`) only for non-lightmap parts of an opaque collection with `use_static_rendering`
    (EX:423).
  - **Depth bias:** opaque collections 0 regardless of the setting; translucent BM = collection depth bias;
    translucent LM = depth bias - 1 (EX:476-481). Depth write off for lightmaps, translucent parts and the playfield
    collider (EX:489). `ADDB` (additive) = lightmap (EX:484).
  - Layer `VLM.<prefix>Lightmaps` / `VLM.<prefix>Visuals` (EX:491); `LMAP` = the synced VPX light (EX:492-494).
  - Reflection probe for BMs; refraction probe only for translucent BMs (EX:495-498).
- **Sync light** (`get_vpx_sync_light`, EX:58-67): the FIRST listed `vpx_object` of the scenario's FIRST light (in
  collection order). The scenario NAME uses the alphabetically first VPX name (U:647): name and synced light can differ.
- **Nestmap images:** driven by the files in `Export/` plus object assignments (EX:529-578); EXR when any LM on that
  page has range > 1, else WebP; `ALTV` 1.0.
- **Script:** only arrays, between `' VLM <prefix> Arrays - Start/End` (replaced on re-export, appended otherwise,
  EX:673-697): `BP_<part>` per bake part (split -> per pivot object), `BL_<scenario>` per scenario, `BG_Bakemap`,
  `BG_Lightmap`, `BG_All` (EX:84-105). No fading helpers, no room brightness: lightmap fading is VPX's own via `LMAP`
  (VPX side, not in this source). Array entries are cut to 31 characters (EX:40-45) but the NAME is written in full
  (EX:399): any name over 31 breaks the arrays.
- Rewrites `GameData` counts, materials and script (EX:647-772) and the MAC hash (EX:801). Version bumped to 1080 if older (EX:642-646).

## 7. Knobs, ranked by impact, and the cost model

### Cost model (TC-calibrated, 4070)
- **Groups:** `T ~ N_groups x t_full_render(render px, spp)`; ~75-90 s per group at 2.7 Mpx / 256 spp; ~linear in
  pixels and samples. Independent of scenario count and object count.
- **use_bake pairs:** `T ~ sum over objects of [ pairs(obj) x (~3.9 s sync + ~1.2 s sampling/denoise at 256 spp +
  1.4 s/Mpx sheet) + 0.1 s x skipped ] / effective workers` (2 workers on render-pc: 3.3 s/pair effective; RAM ~6.5 GB
  per process caps it at 3 processes on 32 GB). `pairs(obj)` = scenarios whose AOI ellipse touches the object's camera
  mask.
- **Meshes:** ~ `N_scenarios x N_targets x (copy + prune of the target)`; TC 98 x 74 -> 63 min.
- **Nestmaps:** ~ total island pixels (Python), + one blend save per page.
- **Play time:** draw calls ~ BM prims + LM prims whose light is on; tris = BM tris + sum of kept LM faces; texture
  = sum of island pixels (+ padding), EXR for every LM page with range > 1.

### Ranked knobs
1. **use_bake on/off per object** (bake time, quality). Each use_bake object adds `pairs x ~5.3 s`; projected parts
   add nothing beyond their group (TC: 4,786 pairs = 7.8 worker-h vs 8.5 min for all 7 groups x 97 scenarios).
2. **Number of use_bake objects in GROUP collections** (bake time only). A `group` collection is joined into one mesh
   in the meshes step anyway (MB:371-380), so joining its use_bake members into fewer objects BEFORE the bake changes
   nothing in the export (same faces, same one BM and <= 1 LM per scenario, same per-face pruning via the joined
   object's influence render) but bakes each scenario once per cluster instead of once per member. The joined
   object's AOI = union of its members' (mask-based, exact). TC from the real bake EXRs, greedy merging by shared
   scenarios (light signature):
   - Parts, 61 objects: 2,184 pairs (~3.6 h single process) -> 8 clusters 174 pairs (~0.45 h), 1 object 97 pairs.
   - Overlay, 22 objects: 803 pairs (~1.3 h) -> 8 clusters 262 pairs (~0.45 h).
   - Requirements: same collection; UVs repacked into one sheet with each member's texel density kept (place each
     member's sheet as a rectangle in an atlas, `u' = (x0 + u*bw)/W`); <= 8192 per side; one `bake_mask` per object
     (join the members' masks); same `hide_from_others` and light-link membership; modifiers applied (NoExp kept last).
     Do it on the bake COPY, not the live file. Split (Movables/Slings) objects cannot be joined (each is its own prim).
3. **Scene weight per sync** (bake time): every pair re-syncs all VLM.Bake objects (+ `indirect_only`) and reloads every
   image/shader. Heavy meshes, 70-closure materials, 100+ images, toys far from everything all cost on every pair.
   `hide_from_others` removes an object from everybody's scene (also its shadows/bounce).
4. **Render height** (bake time, texture, quality): group render time ~ px; projected island px ~ height^2; LOD and
   prune scale with it. Final 4K: ~4x group time (~5-6 min/group), ~4x projected texture; light-group memory needs
   checking (`max_lighting`).
5. **Sheet sizes (use_bake)** (texture more than time): +1.4 s/Mpx per pair, but every LM of that object stores its lit
   UV area at sheet resolution. A high-res UV-baked playfield multiplies lightmap texture: PF LM texture ~
   `sum over scenarios (lit share x sheet px)`; TC 2k PF LMs kept 3.3 % of PF faces on average (82 LMs) -> at a
   20 Mpx sheet (FT density) ~55 Mpx of LM pages vs ~23 Mpx projected at 4K, before the GI LMs (which keep most of
   the PF). Coarse PF faces keep whole big triangles: subdividing the PF mesh tightens LM islands (more tris).
6. **Light scenario count** (meshes time, draw calls, texture): each scenario = one more LM per target it touches and
   one more prune pass per target. Group-mode collections cap LMs at one per scenario.
7. **Split vs group collections** (draw calls, meshes time): split = one BM + up to N_scenarios LMs per object.
8. **Samples / denoise** (quality, small time on use_bake): sampling is ~1.2 s of a 5.3 s pair, so 512 spp ~ +20 % pair
   time; group renders scale ~linearly. OIDN prefilter `ACCURATE` everywhere; use_bake guides blank unless
   `bake_normalmap` (which also exports normal-map pages and sets NRMA: not a free switch). Whether Cycles honours
   adaptive sampling in `object.bake` is not verified here.
9. **tex_size** (draw calls, VRAM): bigger pages = fewer pages and no island splits; keep every sheet dimension <=
   tex_size or the object splits into extra prims.
10. **Heavy use_bake meshes** (play-time tris): no LOD, no backface removal on use_bake; every LM of the object copies
    its lit faces (TC: TB_Bmob 57.8k tris -> 162k LM tris over 5 LMs; Toy2 30.5k -> 219k over 27 LMs). Decimate
    toys before the bake (`NoExp` keeps a dense look-only stack out of the export).
11. **Shard balancing** (wall clock): our LPT split by `pairs x (5.7 + 1.4 Mpx)` ignores the cache on resume (a worker
    idled after P3); the main process waits on the workers while the GPU is ~idle (the 8.5 min of group renders could
    overlap the CPU-bound workers) and then re-walks all use_bake objects (8.5 min).
12. **Padding** (texture): +1 px per side per island on top of the setting (2 -> 3 px).

### Light-signature clustering (how to pick clusters)
- Signature = the set of scenarios that reach an object (from a previous bake's `* - Bake - <obj>.exr` names, or
  computed with `get_light_influence` against the object masks, which is what VLM does).
- Merge the pair of clusters with the largest `|A| + |B| - |A u B|` gain, within one collection, while the cluster's
  sheet stays <= 8192 per side and <= tex_size per island; stop when the gain is small. Spatial neighbours usually
  share signatures already.

## 8. Things in the code that bite
These are traps; they live in the gotchas, not here: `gotchas/vlm-bake.md` (0 W lights never bake; render caches keyed by file name;
BM values > 1.0 clip; LM HDR range from the scenario's global maximum; use_bake parts export full density + backfaces;
group-render memory vs `max_lighting`) and `gotchas.md` core (cache keys). Shared `vlm.log` across processes: read the per-process
log (`recipes/vlm-bake/3-bake-run.md` step 12).

## 9. More source-read detail (moved here from the part recipes and gotchas, 2026-11-16)

### use_bake and meshes step, extra detail
- use_bake objects skip merge-by-distance, limited dissolve, LOD decimation and backface removal (MB l.204); they are still triangulated, and
  edges longer than 0.1 of the projected frame are split up to 8 rounds (l.335-367). `vpx_material` and `reflection_probe` are per
  collection; lightmaps stay additive (`vlm_export.py` l.402 / 495).
- The meshes step spends its time copying the bake mesh + `shade_flat` + an EDIT round trip for EVERY (scenario, target) pair before the
  prune drops ~96 % (TC: 14,647 pairs, 565 kept). Patch 10 `meshes-numpy` decides first: 2 h 21 -> 18.6 min, same LMs; the remainder is
  `build_influence_map` (~8.6 s per scenario). Stock quirk it keeps: `shade_flat()` under `temp_override(selected_objects=[copy])` flattens
  the view layer's SELECTION, so each LM is flattened one pair late and the last kept LM stays smooth.
- Sheet-size effect: TC 2k 4096-wide rail sheets on 2048 pages gave 3 extra BMs; real-size sheets split `BM_Parts` into 12.
- Reach: `vlm_nestmap_baker.py` l.137, l.150-153 and `vlm_export.py` l.545-547 decide EXR vs 8-bit pages (TC 2k: LM ranges median 2.3,
  p90 76, max 461; 10 of 14 LM pages EXR).

### The playfield (evidence for `recipes/playfield.md` step 9)
Read on TB 2026-09-22 (same checkout as the clone `~/pinball/vpx_lightmapper/addons/vpx_lightmapper`, c92bb8c).
- **Import.** `vlm_import.py:425-455` reads the canvas (`left / top / right / bottom`), the playfield image and material. `:1587-1590`: a
  Primitive literally named `playfield_mesh` is transformed to world and becomes the playfield mesh (its own UVs); without one,
  `:1876-1882` builds the 4-vert quad `VPX.Mesh.Playfield` over the canvas with a fresh UV layer (u = x / W, v = 1 - y / H). `:1884`
  `update_object(context, 'Playfield', ...)`: identity = `obj.vlmSettings.vpx_object == 'Playfield'` (`vlm_utils.py:419-428`), not the
  name. `:1885` sets the location (0, 0, -0.01 VPU) unconditionally (ignores the Transform import toggle).
- `:1888-1906` copies the material to `VPX.Playfield` and adds the `TranslucencyMap` image node (its alpha -> `VPX.Mat` input 14,
  Translucent); `:1908-1932` renders that map top-down, orthographic, over the canvas from the insert cups: canvas space, and the node has
  no UV input, so it samples the mesh's default UV. `:1954-1959` puts the Playfield in `VLM.Bake/Playfield` on first import; `:2009-2010`
  stores the canvas size in inches (render size, camera, collider).
- **Re-import.** `vlm_import.py:199-219`: if the existing `Playfield` has `import_mesh` (UI "Mesh", default on, `__init__.py:275`), its mesh
  data is replaced by the imported quad (materials copied over). With several objects carrying `vpx_object = 'Playfield'` only the first
  found is updated.
- **Bake.** The name "Playfield" means nothing at bake time. `vlm_meshes_baker.py:161-176`: every child collection of `VLM.Bake` is one
  target; `group` mode merges its objects into one mesh named after the collection. `:202-208` applies the modifiers unless one is named
  `NoExp`; `:224-236` swaps in the bake material; `:240-250`: a camera-render object (`use_bake` off, the default) loses every UV layer to
  the camera projection, so its own UVs matter only while Cycles renders. `:109-112, 258-265`: remove-doubles at 0.001 VPU (5.4e-7 m:
  can't touch a 1/32 in bevel), limited dissolve 1 deg; `:301-327` deletes faces facing away from the bake camera (most far-side hole
  walls leave the export). `vlm_occlusion.py:93`: opaque `group` collections are occluders.
- **Export.** `vlm_export.py:209-215, 284-288`: a table `playfield_mesh` primitive stays, forced invisible (TVIS false), and remains the
  physics floor; no collider is added. `:318-337`: without one, a flat 2-triangle quad over the whole canvas is written (`:399`) as
  primitive `playfield_mesh`: TVIS false (`:410`), HTEV / CLDR true (`:412, :420`), the table's ELAS / ELFA / FRCT / PFSC (`:338-348,
  :414-417`), OVPH true (`:429`). A remodelled board leaves VLM only as a visual bake part (named after its bake collection, CLDR false,
  TVIS true, `VLM.Bake.Solid`, `:399-406`).
- **Routes.** Replace the Playfield's mesh data: keeps `vpx_object`, the collection, the material slot and the -0.01 VPU location (build at
  z = 0, else a harmless 0.0002 in double offset; import-mesh off; canvas UV active). A separate object in `VLM.Bake/Playfield`
  (`vpx_object` empty): untouched by a re-import, but merged with the quad at bake time, so the quad must leave the bake (hide_render or
  move it out) or two coplanar surfaces bake together. A separate object in `VLM.Bake/Parts`: bakes into the Parts mesh (keeps a procedural
  ply, costs nestmap space).
- The board must carry the canvas UV layout (u = x / canvas width, v = 1 - y / canvas height) as its default / active-render UV: the
  `VPX.Playfield` image (it spans the canvas) and the `TranslucencyMap` both sample it. Scan art samples its own UV through an explicit UV
  Map node (TB `ScanUV`).

### Insert lights (evidence for `recipes/inserts.md` step 10; read on TB 2026-09-23)
- `vlm_utils.py:631-652` `get_lightings`: each child collection of `VLM.Lights` is one or more scenarios. In `split` mode (`:644-648`)
  lights are grouped by `tuple(sorted(set(vpx_object.split(';'))))`: every light with the same `vpx_object` set in the same collection
  renders into ONE lightmap; the same light in another collection makes a second lightmap (synced to the same VPX light, a second draw).
  `group` mode = the whole collection is one lightmap.
- `vlm_meshes_baker.py:488`: a lightmap's `bake_sync_light` = the scenario's light names; `vlm_export.py:58-66` maps them back to their
  `vpx_object`, the VPX light that switches the lightmap, so both lights switch with it.
- `vlm_render_baker.py:52-74`: area of influence = sqrt(0.0254 x power / threshold) per light, and a scenario renders the union;
  `:436-437`: emitter MESHES can't use the batched light-group pass (slower).
- RGB: `vlm_utils.py:611-629` `is_rgb_led` takes the FIRST light's flag; `vlm_render_baker.py:220-224, 471-475` force every light in an RGB
  scenario to white while baking (VPX tints the lightmap): flag an extra light like its lamp.
- Re-import: `vlm_import.py:163-177` `get_update`: once more than one object carries a `vpx_object` (an insert cup + its light already do),
  that name is "not updated", and `:955` keeps all of them. `:199-219` `update_object` + `vlm_utils.py:419-428` `get_vpx_item` look the lamp
  up by `vpx_object` AND `vpx_subpart == ''`; the first match is renamed to the VPX name and gets its data / position replaced
  (`:977-984`), so a second light with subpart `''` can be taken for the lamp (hence `vpx_subpart = "Spread"`). `:1992-1995`: objects with
  a `vpx_object` that is not re-created move to the hidden collection.
- `vlm_render_baker.py:338-341`: the bake renders a temp scene holding ONLY the `VLM.Bake` objects (as indirect-only) plus the scenario's
  lights: anything else in the file is absent from the bake.
