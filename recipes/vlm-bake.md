# Recipe: the VLM bake (a table's VLM blend -> a baked, hooked-up, sized VPX build)
Status: proven. Proven on: Table C 2K (2026-10-06), Table B 4K (2026-10-29), Table E 4K (2026-11-10). Last verified: 2026-11-16.

This file is the index. Load it, then only the stage file you are in. Shared traps are in `gotchas.md` and `gotchas/<topic>.md`, cited as `gotchas/<topic>.md "<start of the entry>"`.
How the add-on works inside: `reference/vlm-internals.md` (its line numbers are the legacy 3.0.21 fork's).

## When to use
- Building or re-baking a table's lightmapped VPX build with the VLM (vpx_lightmapper) Blender add-on.
- Not for: building the parts themselves (the part recipes), converting an existing VPX table with little new modelling
  (`recipes/vpx-conversion.md`, which calls into these stages).

## What it produces
- The table's main VLM blend: VLM's import of the VPX table, sorted into bake / movable / light collections, part files merged in, one light
  per physical bulb, the user's world, the fitted bake camera.
- A bake COPY of that blend + its `- Bakes` folder (renders, meshes, nestmap pages). Keep the last full bake's copy + folder: re-nests,
  re-exports and partial re-bakes start from it.
- A `.vpx`: a copy of the current table build with `BM_*` (base) and `LM_*` (lightmap) primitives, nestmap pages, the hookup script,
  LM-slimmed and size-passed, load-checked.

## Toolchain as of 2026-11-16
- **Add-on: the native VLM build** (`BUILD` 38da619, branch `local/vlm-ours`; upstream master + export PR #41 + our bake-speed commits + a contributor's
  patches). It is the default add-on on render-pc and the bake boxes; a per-table patched variant is picked with
  `BLENDER_USER_SCRIPTS=~/blender-addons/<variant>` (TE: `vlm-native-poptest`). On native, `vlm_patch.apply()` / `vlm_batchbake.install()`
  set scene switches (`vlm_*`); they do not text-patch.
- **Blender:** 5.2 LTS or 5.3. render-pc's `blender` is 5.3.0 with the native build installed for 5.2 and 5.3. Record `blender --version` and the
  add-on's `BUILD` file in the bake's prep record; never mix versions between a bake and its resume.
- **Legacy fork** (VLM 3.0.21 + text patches 1-10, `BLENDER_USER_SCRIPTS=~/blender-addons/vlm-legacy`): only for TC re-runs, resuming old
  caches, `VP.CALIBRATE`, and in-box `--shards`. Everything marked "legacy" in the stage files applies only there.
- **Tools:** `tools/vlm/` (index: `tools/vlm/README.md`). render-pc venv for the VPX-side tools: `~/.venvs/vlm-tools`. `vpxtool` for extract /
  assemble / verify.
- **Driver:** `tools/vlm/vlm_bake_driver.py` + `vlm_bake_chain.sh` with a per-table config and hooks module (`vlm-bake/3-bake-run.md` steps 2-3).
  Draft since 2026-11-16: selftest only; it has not yet run in a real Blender, and no bake. Table E and Table A still run their own copies (`te_vlm_bake.py`,
  `ta_vlm_bake.py`); a new table starts on the neutral one.

## Words
- **Scenario:** one lighting state VLM bakes (World = the solid base, each GI string, each insert / flasher light collection).
- **use_bake object:** an unwrapped object baked to its own UV sheet per scenario. Everything else is projected from the bake camera in
  render groups.
- **Pass 1:** groups + renders (group renders and every use_bake object x scenario pair), ends with all EXRs in `- Bakes/Renders`. GPU-bound.
- **Pass 2:** meshes + nestmaps + export, on the same copy. CPU-bound. The HDR audit / clamp runs between the passes.
- **Chain:** pass 1 -> checks -> pass 2 run unattended on a box by the table's chain script, with `STOP` / `CHAIN_DONE` marker files.
- **Nest group / page:** nesting packs the UV islands of one class (BM, LDR LM, HDR LM) onto pages (nestmaps) of `tex_size` px.
- **Shard:** a disjoint list of scenarios baked by another process or another box into the same Renders folder.
- **Rung:** one step of the bake ladder (micro, 1K, 2K, 4K).

## Stages (in order)
1. `vlm-bake/1-scene-setup.md`: import, sort, lamp-table check, part merges, playfield, GI, world, previews, Cycles settings, Fit Camera,
   first dry run.
2. `vlm-bake/2-prebake.md`: unwrap policy, UV tools, sheet sizes, bake masks, Depth Mask plan, and THE pre-bake gate (gate 0 budget + gates
   1-32). Ends with the user's go.
3. `vlm-bake/3-bake-run.md`: ladder, driver and start, native switches / legacy patches, batch-bake, pair skipping, GPU / RAM / shards,
   watchers, ETA, nesting speed, resume and partial re-bake, recovery.
4. `vlm-bake/4-export-hookup.md`: export target, export, bake QA, re-nest / re-export, hookup script, chatter fix, Room Light + Ball Shadows,
   fidelity test.
5. `vlm-bake/5-size-release.md`: LM slim -> size pass -> extras -> prune -> 4K load check -> release checks.
6. `vlm-bake/6-cost-model.md`: every measured time and size, per stage and per table; the budget formulas.
7. `vlm-bake/7-open-techniques.md`: planned or half-built techniques and open decisions.

## Required on every bake (one line each; the stage file has the how)
- The user's go before any bake or dry run; at 4K only with gate 0's numbers on the go sheet (stage 2).
- Lamp-table check of every light before GI work; `VLM.Bake` flat; world set in the scene AND `VLM.Lights/World`; Clamp Indirect 30 (stage 1).
- Fit Camera after the last install, then bake masks for every clear part (stages 1-2).
- Unwrap policy applied and printed per object with its cost; every use_bake object is a MESH with a layer named `UVMap` (stage 2).
- Pre-bake gates 0-32 with evidence, reviewed by a fresh reader (stage 2).
- Ladder: micro rung first, each rung's scratch deleted once recorded (stage 3).
- `bake_preflight.py` PASS in the driver; GPU free; `max_lighting` set; `vlm_nest_fast.apply()` logged; watcher + ETA armed (stage 3).
- The box's tools mirror is synced whole (`tools/vlm/` incl. `nestopt/`, `vlm_nest_fast.py`, the `vlm_bake_*` files; else pass 2 nests stock,
  50-70x slower, or the chain runs an old driver); the table has a `<prefix>_bake.json` that passes `vlm_bake_cfg.py check` (stage 3).
- `vlm_bake_selftest.py` PASS on the box before a table's first run there (it smoke-tests the watcher, memguard and ETA with the table
  env); the `config:` line of each box tool read once the chain runs (stage 3 step 10).
- Export into a COPY of the table at the path the bake signed; MATR count = MASI count; names <= 31 chars (stage 4).
- Hookup: flip rule, fades, halos hidden, `lmpull-fix`, Room Light + Ball Shadows options, page-split name regex (stage 4).
- LM slim, then size pass, then extras; at 4K the VRAM load check (stage 5).
- Release checks, then release (stage 5).

## 2K or 4K
- **Micro / 1K:** gates, looks, hookup debugging. Minutes to ~1 h.
- **2K:** team test builds and the first full bake of a table. TC: 3.6 h bake + ~80 min meshes / nestmaps / export on render-pc; 561 MB raw,
  181 MB pruned.
- **4K:** release candidates only, after a clean 2K, with gate 0 inside its limits. One box takes about a day: TB 24 h total (125 use_bake
  objects, 99 Mpx of sheets, plays at 4K on a 12 GB card); TE ~20 h pass 1 + 5 h pass 2 after its unwrap fix (394 use_bake objects, 4K
  lightmaps need <= 2560x1440 on 12 GB).
- Pass 1 scales with use_bake object count x scenarios and with pixels (~4x from 2K to 4K). Pass 2's nesting no longer dominates: the fast
  placer (stage 3) makes placement ~50-70x faster. An 8 h 4K night needs scenario shards across 2-3 boxes or a lighter scene.
- Numbers and sources: `vlm-bake/6-cost-model.md`.

## Open (details in `vlm-bake/7-open-techniques.md`)
- DRAFT (2026-11-16): the table-neutral driver + chain (`vlm_bake_driver.py`, `vlm_bake_chain.sh`). OPEN until one table bakes a micro
  rung and a full rung with it. Not ported: cache-diff partial re-bakes, the shard merge + `pass1full`, the nest retry cap, the HDR clamp
  and blank check (table-owned chain steps; `vlm_hdr_audit.py` is neutral).
- DONE (2026-11-16): the four box tools take the table's names from env (`vlm_bake_cfg.py env`); Table E names are the defaults.
- DONE (2026-11-16, TA): `vlm_patch.py` source patches compose in any order (`vlm-bake/3-bake-run.md` Traps); land the modifier-apply
  context fix in the add-on itself.
- OPEN: an ETA model per table (`bake_eta.py` still embeds one TE 4K run).
- DECIDED (the user, 2026-11-16, TA): posts, plastics and the other small parts are unwrap bakes, as on Table E, TB and TC; projection only for a low-rung test. Unwrap each as one flat piece, not torn into islands (`vlm-bake/2-prebake.md` rules 1-2).
- OPEN: brightness-class routing of HDR lights at nesting, so EXR pages can convert in the size pass.
- OPEN: sheet-size bump for Movables (x2.5 proposed, never baked).
- OPEN: first full chain bake with the fast placer; Box B / Box C tool mirrors lack `nestopt/` + `vlm_nest_fast.py`.
