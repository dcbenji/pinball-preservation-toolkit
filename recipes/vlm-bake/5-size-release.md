# VLM bake 5: LM slim, size pass, load check, release checks
Status: proven. Proven on: Table E (LM slim 2026-11-04, extras 2026-11-10), Table C (size pass, prune 2026-10-08). Index: `recipes/vlm-bake.md`.

## When
On EVERY build after hookup (stage 4), in this order: LM slim -> size pass -> extras -> prune -> load check -> release checks. None of it
is part of VLM, so put it in the post-export list when the bake is planned.

## Inputs
- The hooked-up `.vpx` (script embedded) and `vpxtool`.
- render-pc venv `~/.venvs/vlm-tools` (numpy, scipy, Pillow, OpenEXR); `exrmetrics` (OpenEXR >= 3.3 tools) for the extras.

## Steps
1. **LM slim (REQUIRED).** `vpxtool extract` a copy -> `tools/vlm/vpx_lm_slim.py EXTRACT_DIR` -> re-assemble. It touches only
   `Primitive.LM_*` OBJs: every normal set to one constant, then verts with identical position + uv welded; faces keep order and winding;
   BM and every other prim stay byte-identical.
   - Why VLM leaves this: its mesh optimiser skips every `use_bake` and `no_mesh_optimization` object, and the exporter writes each LM's
     smooth loop normals, so verts that differ only by normal stay split in every LM copy. Tables with many use_bake parts pay most.
   - Why it is safe: LM prims are add-blend, unlit, cull-none; their shaders read only position + uv. Check a new table's LM flags first
     (`add_blend=true`, `disable_lighting_top` 1); a prim with other flags is not an LM and must be skipped.
   - Gate per table: the first time, one lamps-on / lamps-off + flasher pixel diff against the unslimmed build. After that the load check
     is enough.
   - Not this step: decimating heavy use_bake BM objects. That is a master change before the bake (planar dissolve 1° on flat rims / bands,
     bevel 2 -> 1 segments, gated at <= 0.2 mm surface distance per object; a 12-sided wire needs profile-ring simplification at 0.15 mm
     instead, planar 5° measured 1.98 mm off).
2. **Size pass (REQUIRED).** `tools/vlm/vpx_size_pass.py IN.vpx OUT.vpx --measure-only` first (~3 min at 2K), then for real.
   - Base pages -> lossy WebP q95 (alpha bit-exact); LDR light pages -> q90; an HDR (EXR) page -> 8-bit WebP with each LM's `Opacity x
     sqrt(s)` only when the page qualifies.
   - **Whole-page rule:** a page is one texture with one encoding, so it converts only if EVERY lightmap on it measures p99.9 <= 10 and is
     faded by a VPX Light (not script-driven; a BG_/BP_ array handed to an Opacity-writing sub counts as script-driven). One flasher at 50x
     keeps its whole page in EXR. VLM nests all HDR lights together, so mixed pages are the default until brightness-class routing exists
     (OPEN, `7-open-techniques.md`).
   - **Do NOT force mixed HDR pages to 8-bit:** at any one s per page, 24-66 % of the lit texels crush to sRGB code <= 2.
   - Per-table exclusions for script-driven pose LMs: `--exclude-lm REGEX`.
3. **Extras.** On an extract of the size-passed build: `tools/vlm/vpx_size_extras.py EXTRACT [--strip-unused a,b] [--strip-hidden c,d]
   [--strip-bulb e] [--relossy name=q] [--exr-dwaa 100] --apply`, then assemble + verify.
   - Every EXR stays EXR, re-saved DWAA level 100 (Blender writes 45).
   - Strip unused images: names come from a size audit and are re-checked by the tool (no script literal names them; only invisible items
     / bulb lights refer to them). Audits miss `Eval`-built names: grep the script for the name family by hand.
   - Small PNG / JPG -> WebP q92 with no size floor; named big lossless WebPs -> lossy (`--relossy`).
4. **Prune** unused images / materials / sounds / hidden items after the script is embedded: `tools/vlm/vpx_prune.py --dry-run` first. The
   table image is unused when the bake supplies the playfield.
5. **Verify + look:** `vpxtool verify`; same-view VPX captures before / after with lamps on and off (flash state held by a test script).
6. **4K builds: the VRAM load check (REQUIRED).** Launch at 3840x2160 borderless on the 12 GB rig with a private PrefPath and a private
   PinMAME dir; record peak VRAM / RSS; survive 45 s of attract. Pass = alive with >= 1 GB VRAM headroom. Textures own VRAM
   (`CompressTextures=1` had no effect on VPX 10.8.1 BGFX / Vulkan). Delete `cache/<table>/used_textures.xml` before each run in a series
   (a second run at another camera otherwise dies with device lost).
7. **Release checks**:
   - Room Light + Ball Shadows options and the cab / VR group options are in the script (stage 4).
   - Inserts baked onto the Playfield show in every pocket (gate 31).
   - A `.directb2s` over ~20 MB is slimmed first: `tools/b2s/slim_b2s.py` + `tools/b2s/comp.py`.
   - Windows script gate: `tools/vbs_lint.py`.

## Checks
- File <= ~450 MB at 4K (gate 0's prediction held); `vpxtool verify` OK; md5 of the Mac copy = the build host's.
- Lamps-on / lamps-off / flasher frames show no banding, blotchy glow or missing texture against the pre-pass build.
- At 4K: the load check record (peak VRAM, resolution it passed at).

## Traps
- `vpxtool assemble` is not byte-deterministic: the md5 changes per run at the same size.
- macOS `._*` AppleDouble files in an extract's `images/` break assemble: delete them after copying EXRs through a Mac.
- A static scan calls an image unused when the script binds its prims via `Eval`: check before stripping.
- 4K lightmaps that fail the load check still play at a lower window size: say which in the release note.

## Per-lightmap scale for HDR pages (Table E hook14u, 2026-12-25)
- A mixed HDR page does not need to stay EXR: scale each lightmap's own UV island by its own peak (max, or min(p99.9, 10)), store sRGB WebP, set that lightmap's Opacity x sqrt(scale). 30 pages: 195.5 -> 34.5 MB, file 360 -> 199 MB. Script-driven Opacity must use the same factor. Code: `Pinball/TableE/vpx-work/te_hook14u.py pages()`.
- Cost of lossy WebP (4:2:0 colour): the error adds up over many lights and lifts G/B in saturated reds (~+10 of 255 with everything lit). `cwebp -near_lossless 40` has no such bias at ~2.5x the page size.
- Re-themed table with clear posts: check the donor's AO overlay flasher for solid black discs under the old opaque posts.
