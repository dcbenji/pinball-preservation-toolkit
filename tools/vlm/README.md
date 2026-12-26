# tools/vlm: VLM bake, export and size tools (index)

Method and order: `recipes/vlm-bake.md` (index) and its stage files `recipes/vlm-bake/1..7-*.md`. These copies are canonical; a table keeps
its own per-table driver and configs. Every tool takes the table as arguments or works on the blend Blender has open; each file's docstring
has its full flags. Blender-side modules import `vlm_common`, so put this folder on `sys.path`. The folder is flat on purpose: scripts
import each other by bare name and the bake boxes mirror it at a fixed path (`VLM_TOOLS`; `VLMX_TOOLS` in the TE driver).

## Add-on build these tools expect
- **Default: the native VLM build** (`BUILD` 38da619, branch `local/vlm-ours`, worktree `the author's notes (not included)`): upstream
  master (#42 + #43) + export PR #41 + our 6 bake-speed commits + a contributor's 0005 / 0007 / 0009 / 0010. Installed as the default add-on on
  render-pc (`~/.config/blender/5.2` and `5.3/scripts/addons/vpx_lightmapper`, with a `BUILD` file) and on the bake boxes
  (`~/blender-addons/vlm-native/`). Proven by full bakes: TB k4g 4K, TE k3d4k / k3e4k 4K.
- **Per-run variant:** `BLENDER_USER_SCRIPTS=~/blender-addons/<variant> blender -b ...` (e.g. `vlm-native-poptest`).
- **Legacy fork** (3.0.21 + text patches): `BLENDER_USER_SCRIPTS=~/blender-addons/vlm-legacy`. Use only for TC's `tc_*` patch copies,
  in-box `--shards`, `VP.CALIBRATE`, and resuming old caches. Rollback of the default: `cp -a ~/blender-addons/vlm-legacy/addons/vpx_lightmapper`
  over it.
- **On native, `vlm_patch.apply()` / `apply_post()` / `vlm_batchbake.install()` detect it (`VP.native()`) and set scene switches:**
  `vlm_area_aoi`, `vlm_insert_reach`, `vlm_insert_scenarios` (from `REACH["prefixes"]`), `vlm_influence_first`, `vlm_fast_lightmaps_np`,
  `vlm_batch_bake`, `vlm_batch_bake_max_mpx`; `REACH`, `INFL`, `AREA_SCALE` tuning is copied in; `vlm_gpu_denoise` and
  `vlm_fast_nest_prepare` default ON.
- **Not supported on native:** `BB.SHARD` / `FALLBACK_FILTER` (a sharded worker raises: one process per box), `VP.CALIBRATE` / `DEBUG_*`
  (raise), `REACH_STATS` / `INFL_STATS` (stay 0: read `vlm.log`), `BB.BATCH_MAX_MPX` set after `install()` (ignored).
- **Native behaves differently from legacy:** #42's light-linking rewrite; Moveable defaults ON + the static-transform apply;
  `clean_filename` cache names (old resume caches of renamed objects will not match); in batch-bake, objects reading Object Info Random or
  with local AO, bevel, SSS or a bake mask bake alone or through the per-object loop. Expect fewer joins than `BATCHBAKE.md` shows.
- **Defaults to know on native:** `vlm_gpu_denoise` and `vlm_fast_nest_prepare` are ON (turn off with `scene['vlm_gpu_denoise']` / `['vlm_fast_nest_prepare'] = False`); GPU denoise adds VRAM on top of the 10.5 GB group-render peak on a 12 GB card. a contributor's 0005 fixes the double-nest on re-running nestmaps (the "Re-running VLM nestmaps" trap, now legacy-only) and 0007 stops BM/LM duplicating when re-exporting into a build VPX has saved. Notice: `the author's notes (not included)`.

## Driver, chain, config (table-neutral since 2026-11-16; draft until a table bakes with it)
Method: `recipes/vlm-bake/3-bake-run.md` steps 2-3. A table writes a config and (if needed) a hooks module; it does not copy a driver.
- `vlm_bake_driver.py`: `blender -b --python vlm_bake_driver.py -- <config.json> <tag> [flags]`. Copy, switches, guards, pass 1 / pass 2,
  scoped micro runs, export, depth mask. Native build only (`--dry` / `--list` also on legacy). `bake_copy_fixes()` applies patches 11 + 12
  through `vlm_patch` (which composes its patches since 2026-11-16) and verifies the live code with `VP.modapply_live_check()`.
- `vlm_bake_chain.sh <config.json> <tag> print|pass1|pass1resume|pass2|chain`: box-side guards, locks, flag file, markers, the unattended chain.
- `vlm_bake_cfg.py` (plain Python): loads + checks the config; `check | layout | shell | env | flags | keep | steps`.
- `bake_config.example.json`, `bake_hooks.example.py`: the two per-table files, every key and hook explained.
- `vlm_hdr_audit.py` (Blender-side, no venv): blank + HOT check of the Renders between the passes; explicit scenario list (names, file or
  `--all`), `--fail-blank`, `--fail-hot`. `vlm_hdr_clamp.py` (numpy + OpenEXR): clamps hot pixels per an explicit scenario table
  (`--config` JSON, key `hdr_clamp`); writes the record pass 2 requires. Both exit 2 when a listed scenario has no file.
- `vlm_bake_selftest.py`: no Blender. Config, flags, the combined bake-copy fixes as text, the chain's `print` mode, and on Linux a smoke run
  of the watcher, memguard and ETA. Run it on the Mac after any edit here and on a box before a table's first run there.
- Rules for any other script that bakes: `vlm_patch.apply()` in every process that bakes; `apply_post()` in every process that meshes or
  exports; `vlm_nest_fast.apply(os.environ)` in every process that nests.
- Proven by bakes and still the reference for what is not ported (cache-diff, shard merge, retry cap, box remote):
  `TableE/blender/_master/te_vlm_bake.py` and its `te_rebake_*.sh` / `te_box_remote.sh`.

## Stage 1-2: scene checks, UVs, sizes, masks (Blender side unless noted)
- `bake_preflight.py`: pre-bake checks (empty slots on use_bake objects, broken group nodes, missing libraries / linked IDs, `UVMap`
  present + non-zero, non-finite verts, shape keys on a multi-object group member, optional keep-policy hook `--keep-module`). Called by the driver's guard block; standalone
  `blender -b X.blend --python bake_preflight.py -- [--keep-module ...]`.
- `vlm_common.py` (library): world matrix without the depsgraph, `gui_holds`, `backup_and_save`, `capture_state` /
  `assert_libraries_intact`, UV stats, `stash_texture_uv`, `repoint_materials`.
- `vlm_uv_inventory.py` (read-only): one record per bake object -> `inventory_raw.json`.
- `vlm_uv_plan.py` (plain Python) + `uv_rules.example.json`: inventory + the table's ordered unwrap rules -> `uv_plan.json` +
  `UNWRAP-PLAN.md`.
- `vlm_solid_unwrap.py`: executes the plan's solid / mover / keep-uv rows (best of nine seam strategies, one pack, `use_bake` ON).
  `--dry | --save`, `--check`.
- `vlm_uv_rail.py`: wire rail / wireform unwrap, one straight strip per wire, seam underneath, caps as discs (open tube ends count as
  virtual caps).
- `vlm_sliver_fix.py` + `vlm_sliver_lib.py`: re-triangulate fan-triangulated flat plates; open UV gaps to 2 x (padding + 1) px.
- `vlm_uvcheck.py` (read-only): structural + numeric UV checks at the REAL sheet size; `UVCHECK PASS|FAIL`.
- `vlm_uv_selftest.py`: synthetic-scene test of the four UV tools.
- `vlm_bake_sizes.py` + `bake_sizes.example.json`: real-size use_bake sheets x per-category multipliers.
- `vlm_bakemask.py`: bake masks (refraction-only holdout, farthest-layer mask for open meshes, `audit_mask`).
- `vlm_keep_policy.py` + `keep_policy.example.json`: keep-or-trim guard, rules-driven; a table adds a ~10-line shim exposing zero-arg
  `violations()` for the preflight hook. Test exact-name classes before the exclude-prefix list.
- `vlm_apply_table.py` + `vlm_apply_table_selftest.py`, `vlm_smooth_lib.py` (library): apply a materials decision table (toolkit
  materials, kit rows, `Bevel NoExp` last, park-to-REF); idempotent, `--restore` undoes. Conversion pathway.
- `vlm_run_order.py`: runs a table's ordered live-file steps twice in memory and fails on double writers or a non-fixpoint chain
  (`--check`, `--list`, `--report`, `--selftest`).
- `vlm_state_dump.py`: flat JSON of every object's state for before / after diffs.

## Stage 3: bake run
- `vlm_patch.py`: patches 1-12 (legacy text patches / native switches); `apply()`, `apply_post()`, `objslot_fix()`, `modapply_fix()` + `modapply_check()` (12,: modifier_apply context on the bake duplicate). What each does:
  `recipes/vlm-bake/3-bake-run.md` step 5.
- `vlm_batchbake.py`: scenario-major use_bake bake (one bake call per join group per scenario).
- `vlm_nest_fast.py` + `nestopt/` (`patch.py`, `placer.py`, `no_place.c`, `build.sh`, which builds `libno_place.*` for darwin-arm64 / linux-x86_64 /
  linux-arm64; `ffd.py` = experimental, not for production): the exact C nest placer. `VLMX_NEST_OPT` unset = placer, `off` = stock; any
  load / self-test failure = stock + a `placer OFF` line. Source and tests: `the author's notes (not included)`.
- `bake_watch.sh`: Mac-side watcher, run with Bash `run_in_background`:
  `bake_watch.sh bake@<box alias> '<copy log>' '<chain log>' 45 120`; exits on ENDED / STALLED / GONE / SSH.
- `te_box_watch.sh`, `te_box_memguard.sh`, `te_box_procs.sh` (sourced by both): on-box stall watcher + `memgpu.csv` logger and the memory
  guard, safe against a D-state Blender. `te_mac_boxcheck.sh <host> <tag> [every] [stale] [root on the box] [log glob]`: Mac-side hang check.
  `bake_eta.py` (+ `bake_eta_build.py`, Mac only, rebuilds the embedded model): bake ETA from the chain log; the model is one TE 4K run.
  **Table names come from env; unset = Table E** (`VLM_ROOT` / te_master, `TableE-VLM-*.log`, `te-*` jobs):
  `eval "$(python3 vlm_bake_cfg.py env <config.json> <tag>)"` sets `VLM_BAKE_ROOT`, `VLM_BAKE_LOG_GLOB`, `VLM_BAKE_LOG_NAME`, `VLM_BAKE_BAKES`,
  `VLM_BAKE_OURS`, `VLM_BAKE_PROC_RE`, `VLM_BAKE_JOB_PREFIX`; `vlm_bake_chain.sh` does this itself and starts the watcher + memguard. Each tool
  prints a `config:` line; a log glob that matches nothing is reported (`NOLOG`, ALERT, `NO SUCH LOG YET`), no longer silent. Live copies of
  the pre-parameter versions: `TableE/blender/_master/` and Table A's `scripts/ta_box_*`.
- `vlm_part_fidelity.py`: isolated part fidelity test, Blender side (`build`, `render`, `bake`, `tonemap`).

## Stage 4-5: export, hookup, size (plain Python 3 + vpxtool; render-pc venv `~/.venvs/vlm-tools`)
- `vpx_table_prep.py`: edit an extract of the export target (hide list, faders -> none, `playfield_material` cleared, VLM materials).
- `vpx_vlm_mats.py` + `vlm_materials.json`: the `VLM.Bake.*` materials as 10.8 `MATR` (otherwise every BM renders pink).
- `vlm_reexport.py` (Blender): re-export a finished bake copy with the export fixes; `--depth-mask-config` / `--depth-mask-on`.
- `vpx_depthmask.py`: Depth Mask ON for named prims as a 1-byte in-place edit; `--check`. Needs olefile.
- `vpx_origin_check.py`: on a vpxtool extract of the export, FAIL a BM / LM whose vertices are world space under a non-zero position
  (DOUBLED) or drawn off the table (OFFTABLE); LMs follow their BM. Stdlib.
- `vpx_pose_snap.py`: snap pose copies' BM + LMs to the Home part's vertices (no z-fight between poses). Needs numpy + scipy.
- `vpx_fidelity_table.py`: fidelity test, VPX side (`make`, `variant`, `gamedata`, `grab`, `compare`).
- `vbs/lmpull-fix.vbs`: script-only fix for black LM chatter; install steps in its header.
- `vpx_lm_slim.py`: LM slim on an extract (constant normal + weld). REQUIRED before the size pass.
- `vpx_size_pass.py`: page re-encode (BM q95, LDR LM q90, qualifying HDR pages -> 8-bit x Opacity). `--measure-only` first. Needs Pillow +
  OpenEXR.
- `vpx_size_extras.py`: strip audited unused images, small images -> WebP, EXR -> DWAA 100 (needs `exrmetrics`).
- `vpx_prune.py`: drop unused images / materials / sounds / hidden items. `--dry-run` first.

## Remote and locked runs (the Mac does not load table blends)
- `vlm_table.py`: reads a `<t>_table.json` (table, prefix, root, vpx_path, source_md5, ...); `check-source | load | blend-path`.
- `vlm_locked_run.sh [--wait] [--gpu] [--keep-remote] [--sync PATH] <table.json> <script.py> [-- args]`: runs a Blender script on render-pc
  against a mirrored copy of the live blend: lock `~/blender-render/.vlm_run.lock.d`, rsync + dependency rounds, RSS watchdog on its own
  PID, and if the script SAVED: library check, md5-verified copy home, backup, atomic replace of the live blend. `--allow-mac` = local Mac
  Blender under the Mac-wide lock `/tmp/.mac_blender.lock.d` (short modelling scripts only).
- `vlm_remote.py`, `vlm_remote_deps.py` (helpers of the above: sync plan, backup pruning, dependency lists), `vlm_remote_selftest.py`.
- `vlm_render.py` + `vlm_render_remote.sh`: remote Cycles check renders + captioned contact sheet (`--views`, `--lit|--unlit|--both`,
  `--apply`); AgX and `_vpxreinhard` PNGs. PROVISIONAL until a second table runs it.

## Not bake tools (kept here because scripts reference them)
- `dlss_viewport_orbit.py`, `dlss_viewport_shots.py`: DLSS viewport grabs for beauty shots (`recipes/beauty-renders.md`).

## Quirks
- Internal resume tags keep a `TC` prefix (`_TC_PATCHED`, `tc_batch_noinfluence-*.json`, `tc_inflfirst-*.json` in the Bakes folder):
  the resume caches are keyed on them. Do not rename.
