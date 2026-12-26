# VLM bake 6: cost model (measured times and sizes; the numbers behind gate 0)
Status: measured data, three tables. Last verified: 2026-11-16. Index: `recipes/vlm-bake.md`. Per-knob analysis of the add-on:
`reference/vlm-internals.md` §7.

## When
Planning a bake (gate 0, the go sheet), choosing 2K vs 4K, estimating a re-bake, judging whether a running bake is slow.

## What scales what
- **Group renders (projected parts):** ~75-90 s per render group with every scenario in ONE batched render at 2K / 256 spp on an RTX 4070.
  Linear in pixels x samples; independent of the scenario count.
- **use_bake pairs** (object x scenario), stock per-pair loop: ~5.3 s each = 2.55 s scene sync + 1.34 s shader / image load + 1.16 s
  sampling + denoise + write + 0.19 s influence. Rule of thumb per pair: ~5.7 s + 1.4 s per Mpx of the object's sheet. So pair COUNT
  drives pass 1, not sheet size; batch-bake removes most of the sync (2.1x on 14 objects, 1.37x on a micro scene).
- **Meshes:** ~58-63 min at TC size on the legacy path; with the numpy decision (`meshes-numpy`, default on) 2 h 21 -> 18.6 min on TC,
  25 min on TB 4K, ~49 min on TE 4K.
- **Nestmaps:** stock code is CPU-bound at ~6k islands/h at 4K with overflow retries on top. With the fast placer placement is ~50-70x
  faster (below) and prepare (mask draws) + page renders + per-page blend saves remain.
- **Export:** ~1 min.
- **After every bake, any size of change:** meshes + nestmaps + export run in full (no partial meshes step).
- **2K -> 4K:** fixed stages ~4x (pixels); check GPU memory and `max_lighting`.
- Cheap levers: samples (sampling is ~20 % of a pair); a light bake scene (every pair re-syncs every object and image); decimated heavy
  movables.

## Before costing a rung (TA 2026-11-16)
Cost the rung with the flags it will actually run: batch-bake, batch-masks, aoi-area and both pair skips ON, as the reference runs below had. A
micro run with them off is not a basis for the 1K (TA: 57 h vs ~4.5 h). Pass 1 = bake calls x ~8 s (Box B); check the dry log's pairs per
call and what keeps objects out of batches (gotchas/vlm-bake.md "Bake time"). State the assumptions in the go sheet and set a stop rule (TA: stop
if pass 1 projects past 8 h after 30 min).

## Reference runs
- **TB 1K dry run** (RTX 4070, 1024 px / 1024 pages / 512 spp): 16 min (groups 1, renders 4, meshes 6, nestmaps 5); 7 render groups x 97
  scenarios, 231 lightmaps, 8 pages, 21 MB.
- **TC `bake2k`** (render-pc, legacy, 2K, 256 spp, sheets x0.5, stock per-pair loop, `--shards 3`; 136 use_bake objects, 99 scenarios, 7
  groups): 6.9 h wall incl. a crash and resume. 4,786 pairs baked + 8,381 skipped by AOI = 7.8 worker-hours; group renders 8.5 min total;
  meshes 63 min; nestmaps 19 min (18 pages); export 46 s. 550.8 MB, 77 BM + 455 LM prims, 1.85 M tris.
- **TC `ladder2k`** (render-pc, legacy, 2K, 256 spp, real-size sheets 23.1 Mpx, batch-bake + insert-reach + influence-first, one process):
  3.6 h wall; batched use_bake step ~2.2 h; skipped 5,409 pairs by reach and 2,844 by influence-first. 561 MB -> 180.8 MB pruned, 87 BM +
  453 LM, 1.91 M tris, 60 fps.
- **TE `k3d4k`** (Box B RTX 5070 Ti + Box C, native, 4K, 394 use_bake objects / ~404 Mpx of sheets, 95 scenarios, Mpx cap 60 / 30):
  pass 1 ~21 h compute / ~28 h wall; pass 2 16.9 h, of which nest 15 h 50 for ~90k islands (19.5k in BM groups, 71k in 662 LM groups) /
  492 trials / 46 pages (17 WebP + 29 EXR); BM.Parts alone 6465 islands at 211 % of a page. 0.96 M BM tris, 5.88 M shipped. Used 10.9 GB
  VRAM at 1080p; device lost at 3840x2160 on 12 GB; plays its 4K lightmaps only at <= 2560x1440.
  (`TableE/vpx-work/bake/k3e/SHARD_PLAN_K3E_1108.md`, `TableE/vpx-work/bake/k3d4k/ISLAND_COUNTS_1108.md`,
  `POLY_AND_FASTENER_AUDIT_1108.md`.)
- **TE `k3e4k`** (Box B alone, after the one-piece unwrap + mesh reduction, nest thresholds 0.72 / 0.04 + retry cap 3): pass 1 ~95 %
  in 19 h (then a GPU hang, resumed after a reboot); pass 2 5 h 01 (vs 16.9 h). 30 EXR + 21 WebP pages.

## Nesting: stock vs levers
- Stock model: hours ≈ total islands / 6000 at 4K when every group is within the fill limit (TB 35k -> 5.7 h; TE ~90k -> 15.8 h with
  overflows).
- Threshold levers on real BM masks (68 blocks, 8,485 islands, half-res 2048 page): stock 0.85 / 0.01 = 111 trials, 8 pages, 2402-2483 s;
  0.72 / 0.04 = 38 trials, 9 pages, 658 s; + retry cap 3 = 22 trials, 10 pages, 367 s.
- **Fast placer** (exact, same layout as stock): the same set 2483 s -> 51.6 s (48x); in Blender on render-pc, a TB k4g BM subset (69 objects,
  2048 page, 333 trials): placement 291.8 s -> 4.1 s (72x), whole nest step 362 s -> 67 s (prepare ~60 s remains). Estimate for a
  k3d4k-sized pass 2 with the placer: nest ~1 h + per-page saves, pass 2 about 2-3 h. Not yet measured on a full chain.

## Size
- TC 2K: 561.7 MB raw -> 180.8 MB after prune; size pass on a later build -35.6 MiB.
- TE 2K: LM prims were 174 MB of a 427 MB file (630 LM prims from 394 use_bake objects). LM slim: verts 12.19 M -> 3.04 M, size-passed
  426.9 -> 318.1 MB; pixel diff max 2.0 / 255 (= base vs base).
- TE 2K size pass: 0 of 8 EXR pages (106 MB) converted with 226 of 396 lights qualifying (155 failed p99.9, 12 script-synced); the top
  17 non-nestmap images 58 -> 14 MB as WebP.
- TE 4K extras: 456.2 -> 358.2 MB (-21.5 %): 30 EXR pages 278.0 -> 195.6 MB at DWAA 100 (DWAA 45 re-encode would give 242.7), 16 stripped
  images -4.2 MB, small images -2.1 MB, one lossless WebP 8.6 -> 3.6 MB. Peak VRAM 10.5 GB at 1080p.
- Fastener A/B at 4K: high-poly head 654 tris vs 212 per head, +~5 % of the table's tris once LM copies count, no visible gain at the cabinet eye.
- Overlay back-face prune (TC): -165k tris. Back-face cull (TE): 22 MB of file / 35 MiB of VRAM.

## Budget formulas (gate 0)
- **Tris shipped** = Σ object BM tris x (1 + Σ over its LMs of the lit share). Example: a 36k-face wire in 91 LMs shipped 622k.
- **EXR pages** ≈ HDR LM px / (0.85 x page px). **Nest fill** = a group's texel px / page px (<= 0.85).
- **RAM** in batch-bake grows with the use_bake Mpx reached per scenario: 404 Mpx OOM'd a 73-object flasher scenario at 28 GB; cap 60 held
  at 24 GB RSS on a 31 GB box; cap 30 still tripped the memory guard 3x on a 24 GB box; 99 Mpx needed no cap.
- **Playfield sheet:** a use_bake playfield's lightmaps are nested at the sheet resolution. TC 2K: playfield LMs kept 3.3 % of the faces
  on average over 82 LMs -> ~55 Mpx of LM pages at a 20 Mpx sheet (vs ~23 Mpx projected at 4K), before the GI LMs, which keep most of the
  board; pairs ~98 x (5.7 s + 1.4 s x sheet Mpx) ≈ 1 h at 20 Mpx. A finer playfield mesh tightens LM islands. Reference density: Fish Tales
  bakes its playfield at 3000 x 6814 px on a 20.25 x 46 in canvas (≈ 148 px/in); VLM's maximum bake is 8192 px.
- **Limits these runs support:** sheets <= ~150 Mpx, BM <= ~0.7 M tris, BM + LM <= ~4.2 M, islands <= 1500 per group and <= ~40k per table,
  pages <= ~32 with <= ~21 EXR, file <= ~450 MB (TB inside all of them; TE k3d4k outside most).
