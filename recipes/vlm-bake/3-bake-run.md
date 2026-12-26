# VLM bake 3: the bake run (ladder, driver, pass 1, pass 2, watching, resume)
Status: proven. Proven on: Table C 2K (2026-10-06), Table B 4K (2026-10-29), Table E 4K chain (2026-11-10). Index: `recipes/vlm-bake.md`.
The table-neutral driver and chain of steps 2-3 (2026-11-16) are a DRAFT: selftest only (never run in a real Blender), no bake yet.

## When
After the pre-bake gate (stage 2) and the user's go. Nothing here starts without that go: preparing scripts, settings and pre-flight lists is
fine; a bake or dry run is not.

## Inputs
- The main VLM blend (never baked itself: every rung bakes a COPY, saved with `relative_remap` so `//` paths survive).
- A COPY of the current table `.vpx` as the export target (`table_file`). VLM's batch signature hashes that path: it must not change until
  the export is final.
- The table's driver + configs (below), `tools/vlm/` mirrored on the box.

## Steps
1. **Climb the ladder, small to big.** Each rung: bake -> export -> look in VPX -> record -> delete its scratch (blend copies + `.blend1`,
   `- Bakes`, exports, table copies; 4-7 GB per rung at 2K).
   - **Micro:** a copy stripped to one of each class in gate 22 (stage 2). Keep each kept light's parent chain (gotchas/vlm-bake.md "[TC] Stripping a
     scene copy"). ~5 min on render-pc; with the TE driver: `--list`, then `--scoped A,B --scenarios s1,s2` on a throw-away copy name.
   - **1K full table:** catches the major issues and gives gate 0 its numbers.
   - **2K**, then **4K** only when stage 2's gate 0 passes at 4K. Skipping 1K is the user's call per table.
   - Keep the last full bake's blend + `- Bakes` folder (renders AND masks): re-nests and partial re-bakes need them. A folder cleaned
     down to `Export/` makes a later re-nest silently do nothing.
2. **Driver.** Table-neutral since 2026-11-16: `tools/vlm/vlm_bake_driver.py` + a per-table config + (only if the table needs fixes) a hooks
   module. Do not copy a driver. **Status: draft, not yet proven by a bake.** Proof so far: `vlm_bake_selftest.py` (Mac + Linux) only;
   it has not yet run in a real Blender. The first table to use it starts with `--dry`, then the micro rung, and records the result here.
   - **A table that already has its own driver** (Table E `te_vlm_bake.py`, Table A `scripts/ta_vlm_bake.py`) keeps it for a ladder it
     has started. Moving to the neutral driver is that table's blender-ops call, between ladders, with a micro rung to compare.
   - **Config:** `<prefix>_bake.json` in the table's master dir. Copy `tools/vlm/bake_config.example.json` (every key is explained in it), then
     `python3 tools/vlm/vlm_bake_cfg.py check <config>`. Root = the config's folder, on the Mac and on a box. It names `main_blend`, the
     `copy` path (`{tag}`, `{stem}`), `copy_mode`, `table_file` (+ `table_src`, `table_md5`), `addon.build_prefix`, `sizes`, `keep_module`,
     `depthmask`, `export_names`, `hooks`, the `flags` of every run, the `rungs`, and the chain's check steps. State is always
     `bake/<tag>/`, the log `bake/<tag>/<copy name>.log`.
   - **copy_mode:** `src` = pass 1 makes the copy from `main_blend` with `save_as(relative_remap)` (`--src`), so it can live in `bake/<tag>/`
     (Table E). `prepared` = the table's own prep steps make and edit the copy first and write `<copy>.prep.json` with `source_md5`; keep
     that copy in the root so `//` paths stay valid (Table A). The driver never bakes `main_blend`.
   - **Hooks** (`tools/vlm/bake_hooks.example.py`, all optional): `after_open` (table fixes on the copy), `render_baker_patches` (text edits
     of the add-on's bake functions), `extra_guards`, `dry_report` (the table's gate-0 numbers in a `--dry` run), `before_render`,
     `scoped_setup`, `after_export`.
   - **Run:** `blender -b --python tools/vlm/vlm_bake_driver.py -- <config> <tag> [flags]`. Flags = the config's `flags` + the `--rung NAME`
     flags + the command line; the last occurrence wins; an unknown flag refuses. Full list: the driver's docstring. The ones to know:
     `--rung`, `--dry [--no-gpu]` (guards + settings, nothing saved, nothing rendered), `--list`, `--src`, `--stop-after render` (= pass 1),
     `--no-export`, `--export-only`, `--batch-bake`, `--aoi-area`, `--pair-skip on|off` (both skips), `--meshes-numpy` (default on),
     `--batch-masks`, `--scenarios-only FILE` (a pass-1 scenario shard), `--device OPTIX|CUDA`, `--assets-out FILE` (what a box mirror needs).
   - **Micro rung:** `--scope-set FILE` (`{"objects": [...], "scenarios": [...]}`); the driver splits the objects by the copy's own flags
     (use_bake -> scoped, projected -> render groups, the rest indirect) and keeps a scoped object's `bake_to` helpers. Or by hand:
     `--list`, then `--scoped A,B --scenarios s1,s2`. Always on a throw-away tag.
   - **What it does on every run:** opens the copy; export-name map; switches (`VP.apply`, bake-copy fixes 11 + 12, `BB.install`, nest
     levers, `vlm_nest_fast.apply`); settings; guards (assets, camera, table file, grandchild collections, use_bake = MESH + `UVMap`, bake
     masks, scenarios without lights, 31-char names, `vlm_usebake_helpers`, `bake_preflight.py`, the add-on `BUILD` prefix) and refuses on
     any problem; writes `<copy> - prep.json`; bakes; refuses when Cycles reported a missing image or a modifier did not apply; name check;
     export; depth mask.
   - **Env:** `VLM_TOOLS` (the `tools/vlm` mirror; default the driver's own folder), `VLM_BATCH_MAX_MPX`, `VLM_NEST_OPT`, `VLM_NEST_START` /
     `VLM_NEST_STEP` (step 9). The old `VLMX_*` names of each still work; the `VLM_*` name wins.
   - **Not in the neutral driver** (table-owned; Table E files are the reference): `--cache-diff` / seeded partial re-bakes
     (`te_rebake_cache.py`), the nest retry cap (`te_nest_retrycap_patch.py`), the legacy fork and its in-box `--shards` (TC's driver).
   - **Wiring for any OTHER script that bakes** (a test, a re-bake tool), after `addon_utils.enable("vpx_lightmapper")`:
     ```python
     sys.path.insert(0, TOOLS)                                   # tools/vlm or its box mirror
     import vlm_patch as VP, vlm_batchbake as BB, vlm_bake_sizes as S, vlm_nest_fast as NF, vlm_bake_driver as DRV
     S.real_sizes(apply=True, cfg_path="<t>_bake_sizes.json")    # after render_height is set, on the COPY
     print(VP.apply(extra=BB.patches(), insert_reach=True, influence_first_on=True))
     print(DRV.bake_copy_fixes(VP, objslot=True, modapply=True)) # native only; BEFORE BB.install()
     BB.install()                                                # batch-bake; set BB.BATCH_MAX_MPX BEFORE this
     print("nestopt:", NF.apply(os.environ))                     # in every process that nests
     ```
     `VP.apply()` runs in every process that bakes; `VP.apply_post()` in every process that meshes or exports (`vlm_reexport.py` does it
     itself). `bake_copy_fixes` = `VP.objslot_fix()` + `VP.modapply_fix()` + `VP.modapply_live_check()`: see Traps.
3. **Start it.** `tools/vlm/vlm_bake_chain.sh <config> <tag> <mode>`, ON the box, in the table's mirrored master dir.
   - **See the commands first, anywhere, no lock:** `vlm_bake_chain.sh <config> <tag> print <rung> [flags]`.
   - **Passes:** `pass1 <rung> [flags]` (guards, Blender lock, makes the copy in `src` mode, groups + render, stops after render),
     `pass1resume`, `pass2`. Pass 1 stores its resolved flags in `bake/<tag>/pass.flags`; resumes and pass 2 re-use them, so settings cannot
     drift between passes.
   - **The chain,** detached, never from a pipe:
     `cd <master dir> && setsid nohup bash <tools>/vlm_bake_chain.sh <config> <tag> chain <rung> > bake/<tag>_chain.log 2>&1 < /dev/null &`
     = pass 1 (guard refusals retried for 60 min; a gpu_guard stop or stall-watcher kill resumes; a GPU error resumes 3 times; an OOM
     stops) -> the config's `after_pass1` steps -> pass 2 (refuses without the config's `pass2_requires`, e.g. the clamp record) -> `after_pass2` steps -> `CHAIN_DONE`. A
     failed step writes `bake/<tag>/STOP`; writing that file yourself stops the chain between steps; a re-run of the same command skips
     finished steps. One chain per tag (`bake/<tag>/.chain.lock.d`).
   - Guards read `/proc` and call `nvidia-smi` under a 20 s kill timer (`pgrep` / `ps` / `nvidia-smi` hang on a D-state Blender). Under
     `VLM_GPU_VRAM` each pass runs `~/bin/gpu_guard ensure` first (after a box reboot the guard is down). Pass 1 is never requeued by
     gpu_job: a guard stop ends it, the chain drops possibly torn EXRs and resumes it.
   - The chain starts `te_box_watch.sh` and `te_box_memguard.sh` itself with the table's names (step 10); `VLM_WATCH=0` /
     `VLM_MEMGUARD_MIB=0` turn that off.
   - **Per box, as env, not config:** `VLM_ADDON` (the add-on variant dir), `VLM_DEVICE=CUDA` (where OptiX fails: WSL), `VLM_GPU_VRAM=MB` (run
     under `~/bin/gpu_job <prefix>-<tag>-<pass>` on a shared box; `VLM_GPU_VRAM_PASS2` when pass 2 needs less), `VLM_PY` (the venv python
     of the check steps), `VLM_SLOT=local`. Export the driver's env (`VLM_BATCH_MAX_MPX`, `VLM_NEST_*`) before the chain starts: pass 2
     never re-reads it.
   - **Scenario shards across boxes:** `pass1 <rung> --scenarios-only FILE` bakes one share on each box. Merging the shares and the
     full-list proof (`pass1full`: a resume over every scenario that must write nothing) are NOT ported: Table E `te_box_remote.sh merge`
     + `te_rebake_partial.sh pass1full` are the reference.
   - **One Blender step on the main file** (not a bake): `tools/vlm/vlm_locked_run.sh` (stage 1); Table E own wrapper is
     `te_bake_run.sh`.
4. **Before the first pair renders, confirm in the log:** the preflight PASS, the add-on `BUILD`, `bake-copy fixes ...: render_all_groups: objslot + modapply`, `. Bake options:` (the switches that
   are really on), `nestopt: placer on ...`, the sizes report, `max_lighting`.
5. **Switches (native) and patches (legacy).** `vlm_patch.py` holds both; on native `apply()` sets scene switches, on legacy it text-patches
   the loaded add-on (each patch must match exactly once, or `apply()` refuses).
   - 1 `denoise-name` (legacy; gotchas/vlm-bake.md "[TC] Installed VLM 3.0.21 + Blender 5.2"). 2 `area-aoi` / `vlm_area_aoi`: AREA lights get the
     point-light radius x2 instead of the full frame (TC 10.9k -> 4.9k pairs; gotchas/vlm-bake.md "VLM's area-of-influence"). 3 `object-log`: one log
     line per finished use_bake object. 4 `light-link-iter` (legacy; gotchas/vlm-bake.md "[TC] Installed VLM 3.0.21 + light linking").
     5 `colour-attr-strip` (gotchas/vlm-bake.md "[TC] VLM seam layer") and 6 `flasher-height` (gotchas/vlm-export-hookup.md "[TC] VLM export of baked Flashers") are
     meshes / export fixes, built into native. 7 `insert-reach`, 8 `aoi-override`, 9 `influence-first`: step 7. 10 `meshes-numpy` /
     `vlm_fast_lightmaps_np`: the meshes step decides each (scenario, target) pair in numpy first (TC 2 h 21 -> 18.6 min, same LMs).
     11 `objslot_fix()`: the per-object loop relinks OBJECT-linked material slots on the bake copy.
     12 `modapply_fix()` + `modapply_check()`: call after `apply()` in every baking process (any table with modifier-written bake UVs / shells:
        GN, Subdivision, Bevel, UV Warp); without it background 5.2 bakes the BASE mesh (gotchas.md "VLM's use_bake bake silently drops ...").
   - Native also defaults ON: GPU denoise (`vlm_gpu_denoise`) and fast nest prepare (`vlm_fast_nest_prepare`).
   - Native does not support: in-box shards (`BB.SHARD`, a sharded worker raises), `VP.CALIBRATE` / `DEBUG_*`, `REACH_STATS` / `INFL_STATS`
     (read `vlm.log`'s `. Bake options:`, `. Insert reach:`, `. Influence first:` and skip-count lines instead).
   - Native differs from legacy: #42's light-linking rewrite; Moveable defaults ON with the static-transform apply; `clean_filename` cache
     names (old `--resume` caches of renamed objects will not match); in batch-bake, objects that read Object Info Random or have local AO,
     bevel, SSS or a bake mask bake alone or through the per-object loop (`--batch-masks` lets masked objects share a call when the add-on
     variant has `vlm_batch_masks`).
6. **Batch-bake** (`vlm_batchbake.py`, `--batch-bake`, `vlm_batch_bake`). Stock VLM bakes once per (object, scenario) pair and every call
   re-syncs the whole scene (~5.3 s, GPU ~10 % busy; gotchas/vlm-bake.md "One `bpy.ops.object.bake` with several objects").
   - Per scenario, the reached objects' duplicates are joined into ONE temporary mesh per join group; each member keeps its own material
     copies and image, so one bake call writes every member's sheet. Denoise, influence render and file names stay per object, so resume,
     meshes, nestmaps and export are unchanged.
   - Object-dependent shading is baked into the member's material copies (Object / Generated coordinates -> constant affines of world
     Position; implicit UVs -> explicit UV Map nodes; the default radial tangent -> an explicit world-space tangent; Object Info Random ->
     the duplicate's name hash). Anything else object-dependent heads its own join group.
   - Stays per object: `hide_from_others` and `bake_normalmap` objects; a transparent member never shares a batch with an object whose
     footprint overlaps it.
   - Limits: Bevel shader nodes can reach across joined members; per-object Cycles settings come from the head member; neighbours are seen
     at viewport modifier levels.
   - **RAM grows with the use_bake Mpx reached per scenario.** Set `vlm_batch_bake_max_mpx` from gate 0 (gotchas/vlm-bake.md "
     Batch-bake RAM").
7. **Skipping pairs that bake nothing.** VLM's reach test is 2-D (light circle over the object's camera mask, no depth, no occlusion), so
   an insert LED under the playfield "reaches" everything drawn over it; 75 % of TC's insert pairs were pruned to nothing afterwards.
   - `insert-reach` (I-* scenarios): skip when every light is farther than 1.7 x r0 (metal) / 1.4 x r0 (diffuse), r0 = sqrt(0.0254 W /
     0.01) m, or an under-playfield light sees none of 300 object vertices past the opaque geometry. TC: -13 % of pairs.
   - `influence-first`: before any use_bake bake, one 50 % / 1024 spp camera render per non-overlapping object set with a light group per
     insert scenario (back faces shaded white translucent); skip pairs under 0.1 x the LM threshold. TC: -32 % of the kept insert pairs for
     ~5 min.
   - `vlm_aoi_radius_in` (inches, custom property on a light) sets its reach by hand when it is plainly wrong.
   - **Calibrate per table or leave both OFF** (gate 21): bake once with both off (or reuse a finished Bakes folder), compare what the skip
     would have dropped. On legacy `VP.CALIBRATE = <json>` does this; method `TableC/blender/ladder/L2-REACH.md`, `INFLUENCE-FIRST.md`.
     GI and F scenarios are never skipped.
8. **GPU, lighting cap, parallelism.**
   - The GPU must be free: `nvidia-smi` first (gotchas/vlm-bake.md "A VLM bake on render-pc needs the GPU to itself"). Exactly one GPU Blender per box.
   - `max_lighting`: 32 at 2K, 16 at 4K (gotchas/vlm-bake.md "**Group render crash = too many light scenarios**").
   - Native = one process per box. To go faster, shard SCENARIOS across boxes: `--scenarios-only FILE` + `--stop-after render` on each box,
     merge the Renders folders on the merge host, then `pass1full` (a resume over the full scenario list that must write nothing new) and
     pass 2 there. Plan: `TableE/vpx-work/bake/k3e/SHARD_PLAN_K3E_1108.md`.
   - Legacy only: `--shards N` = N-1 pair workers + the main process in one box, ~6.5 GB RAM each (render-pc: at most 3).
9. **Nesting (pass 2).** 99.9 % of stock nest time is `perform_nesting`'s pure-Python placement search, run once per trial; trials multiply
   with island count and with overflow retries (a page starts at 85 % fill and drops 1 % per overflow).
   - **The fast placer is the default:** `vlm_nest_fast.apply(os.environ)` swaps in an exact C replica (`tools/vlm/nestopt/`,
     `libno_place.{darwin-arm64.dylib, linux-x86_64.so, linux-arm64.so}`; rebuild with `nestopt/build.sh`). Same places, pages and UVs.
     `VLM_NEST_OPT` (old name `VLMX_NEST_OPT`) unset = placer; `=off` = stock. A missing / failing library or a failed load-time self-test logs
     `placer OFF: <why>; everything stays stock` and is never fatal.
   - With the placer leave `VLM_NEST_START` / `VLM_NEST_STEP` (old names `VLMX_NEST_*`) and `VLMX_NEST_RETRY_CAP` UNSET (they only cost pages at
     placer speed).
   - Fallback when the placer is OFF on a box: `VLM_NEST_START=0.72 VLM_NEST_STEP=0.04`. Table E driver adds `VLMX_NEST_RETRY_CAP=3` (a block
     that overflows 3 times on one page gets its own page); the neutral driver does not have the retry cap (`te_nest_retrycap_patch.py` is
     Table E): on a box without the placer, fix the mirror instead.
   - Not for production: nestopt levers `ffd` (changes layouts) and `reuse`.
   - A headless nest holds a GPU context (~355 MiB of mask draws). On render-pc that blocks the VPX rig: nest under the rig lock, in short
     holds.
   - The nestmap step saves the whole blend after every page (its resume checkpoint). Never start a second Blender on a nesting copy.
10. **Watch it.** A session that starts or schedules a bake MUST arm a watcher, or nobody notices the end.
    - **The four box tools take the table's names from env; with none set they watch Table E.** `te_box_watch.sh`, `te_box_memguard.sh`,
      `te_mac_boxcheck.sh`, `bake_eta.py` (parameterised 2026-11-16). `vlm_bake_chain.sh` exports the right values itself. By hand:
      `eval "$(python3 tools/vlm/vlm_bake_cfg.py env <config> <tag>)"`, which sets `VLM_BAKE_ROOT` (the master dir), `VLM_BAKE_LOG_GLOB` /
      `VLM_BAKE_LOG_NAME` (the bake log), `VLM_BAKE_BAKES` (the Bakes folder), `VLM_BAKE_OURS` (the command-line text that marks a Blender as
      ours: the copy's file name), `VLM_BAKE_PROC_RE` (our runner processes) and `VLM_BAKE_JOB_PREFIX` (gpu_job names), and prints the
      `te_mac_boxcheck.sh <host> <tag> 900 45 '<root on the box>' '<log glob>'` line for the Mac side.
      - Each tool prints a `config:` line at start: read it. A watcher whose glob matches no log for 10 minutes writes `NOLOG` to
        `runner.log`; `te_mac_boxcheck.sh` ALERTs on a missing log; `bake_eta.py` prints `NO SUCH LOG YET`.
      - A table with its own copies of these tools (Table A's `ta_box_*`) keeps them for a running ladder.
      - Smoke test before a table's first run: `python3 tools/vlm/vlm_bake_selftest.py` ON the box (it runs the watcher, memguard and ETA
        against a growing dummy log, with env and with Table E defaults).
      - `bake_eta.py` knows the step names `pass1, blank, audit, clamp, check1, pass2, check2`: name the config's chain steps alike.
        `bake_watch.sh` is table-neutral.
    - Mac side, with Bash `run_in_background`: `tools/vlm/bake_watch.sh bake@<box> '<copy log>' '<chain log>' 45 120` exits on ENDED /
      STALLED / GONE / SSH. After a hang-prone run use `te_mac_boxcheck.sh <host> <tag>` (one ssh per check under a hard alarm, reads only
      `/proc/<pid>/stat` + file mtimes; ALERT on a D-state Blender, stale heartbeat, silent log, `STALL_ALERT` / `STOP`).
    - On the box, started by the chain: `te_box_watch.sh bake/<tag> 60 1` (10 s CSV `memgpu.csv`, stall watcher) and `te_box_memguard.sh
      <tag>` (MemAvailable low while our Blender runs -> writes `STOP`, SIGTERMs that exact PID, writes `MEMGUARD_TRIPPED`).
    - **ETA:** `cd <_master on the box> && nohup nice -n 19 python3 bake_eta.py <tag> --loop 600 >> bake/<tag>/eta.log 2>&1 &` (stop by
      its exact pid; exits on `CHAIN_DONE` / `STOP`). Writes `bake/<tag>/ETA.txt` and `ETA_HISTORY.csv`. Ranges are ~80 % bands on ACTIVE
      time (restarts are not predicted); `rho` = pace vs the reference run. Trust pass 1 from 25 % on (backtest within ~15 %); pass 2 is a
      wide guess until pages show. Its model is one 4K run (TE k3d4k): a new table needs `bake_eta_build.py --embed` with its own log
      + `memgpu.csv`.
    - **On wake** (`bake_watch.sh` exited): ENDED -> pull the copy, then export + hookup (stage 4); STALLED -> read `status` (a gpu_guard pause =
      re-arm the watcher); GONE -> read the log tail. It only wakes a live session, so keepalive must be on.
    - Nesting is lumpy and silent: tolerate long gaps in pass 2 before calling a stall (blender alive at >= 100 % CPU = working).
11. **Resume and partial re-bake.**
    - `--resume` / `pass1resume` needs identical settings (height, tex, spp, `max_lighting`, sizes, every flag that decides pairs).
    - Render caches are keyed by FILE NAME only (gotchas.md "VLM's render caches are keyed by FILE NAME"): after a material, sheet or mask
      change delete the affected `Bake` + `Influence` (+ `Group`) EXRs, or use a new copy name.
    - Partial re-bake = seed a new copy from a finished Bakes folder (`--seed-renders`, `--cache-diff` deletes the stale files and refuses
      when globals differ), or delete the changed objects' / scenarios' EXRs and resume. Re-apply the HDR clamp to the new EXRs. VLM has no
      partial meshes step: even a one-object re-bake pays the full meshes + nestmaps + export time.
12. **When it dies.** Find the PID state first (alive / D state / gone); read the per-process log, not only `vlm.log`; check `STOP`,
    `MEMGUARD_TRIPPED`, `STALL_ALERT`. OOM -> lower `vlm_batch_bake_max_mpx`, `pass1resume`. Group-render crash -> lower `max_lighting`,
    resume. GPU / driver wedge (Blender in D state, `nvidia-smi` hangs) -> the box needs a reboot by its owner; resume afterwards skips the
    cached renders.

## Checks
- Log lines of step 4 present. Pass 1 ends with every expected EXR and zero blank images (blank check on the Renders folder).
- HDR audit / clamp record written before pass 2.
- After pass 2: `Nestmap generation finished (N nestmaps ...)`, no object left without a nestmap, then stage 4.

## Traps
- Wait on a headless Blender's PID, never on "Traceback" in its log (gotchas.md "Waiting on a headless Blender").
- Internal resume tags keep a `TC` prefix (`_TC_PATCHED`, `tc_batch_noinfluence-*.json`, `tc_inflfirst-*.json` in the Bakes folder): do
  not rename them, or a resume re-decides everything.
- `BB.BATCH_MAX_MPX` set after `install()` is ignored.
- A box whose tools mirror lacks `nestopt/` + `vlm_nest_fast.py` runs stock nesting and says so only in one log line: check step 4.
- **A source patch of an add-on module must build on the already patched text.** `inspect.getsource()` reads the FILE, so a second
  whole-module exec from it silently undoes every earlier patch of that module, and the earlier patch's log line still says applied
  (Table A micro2: `objslot_fix` after its modapply fix dropped the modifier-apply context fix from the per-object loop; one part baked
  ~93 % of its texels empty. On legacy the same trap dropped insert-reach, influence-first, area-aoi and batch-bake after `VP.apply()`).
  Fixed 2026-11-16 in `vlm_patch.py` (`_mod_src` / `_exec_mod`: patches compose in any order). Rules that remain: patch only through
  `vlm_patch` (a table's own edits via the driver hook `render_baker_patches`, never a bare exec); patch BEFORE `BB.install()`; trust
  `VP.modapply_live_check()`, which inspects the code that will run, not a log line. Evidence:
  `TableA/blender/_checks/audit_1116/modapply_order/MODAPPLY_ORDER.md`.
- The chain's markers are read only from the bytes a pass wrote itself: passes append to one log, so never grep the whole log for
  `DRYRUN done` / `SCOPED done` / `DRYRUN stop after render`.
- A prepared copy kept in the root shares `vlm.log` and the export `<table> - VLM.vpx` with every other tag: pass 2 moves an export left by
  another run to `bake/_old_exports/` (never deletes it). That needs `table_file` in the config: with `null` the chain cannot see the export
  (`vlm_bake_cfg.py check` warns).
- In bash, an apostrophe inside `${VAR:-text}` or `${1:?text}` breaks the parse (found in the chain script): no apostrophes there.
- In bash, `kill -0 "$(cat pidfile || echo 0)"` is always true when the file is missing (pid 0 = the caller's own process group): test the
  pid is a number above 1 first (the chain's `alive`). The stub-Blender chain test in `vlm_bake_selftest.py` caught it.
- Stop only exact PIDs you started; never `pkill`.
