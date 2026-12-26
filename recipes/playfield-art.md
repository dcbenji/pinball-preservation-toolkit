# Recipe: playfield art without a scan (owner photos -> photo mosaic -> image-model tile redraw -> 300 dpi art)
Status: proven once. Proven on: Table A 2026-09-24. The image-model route below (which model, by hand in which UI)
is what that build used: ask the user for the current model before reusing it. Last verified: 2026-11-16 (text only).

## When to use
- There is NO playfield scan. With a scan, build from it (`recipes/playfield.md`). To put an existing image into a new
  art style: `recipes/playfield-restyle.md`.
- Script names in the steps are the reference implementation's (`TableA/playfield/`).

## What it produces
- A flat, clean, 300 dpi playfield texture on the **VPX canvas** (the same pixel frame as the table's own playfield
  images: TA 20.25 × 47.5 in = 6075 × 14250 px), with every insert on its real cut-out and every label spelled right.
- Two generated variants: raw model colours, and colour-corrected (one global Lab match toward the old base at 70 %,
  more muted). The user's Photoshop file links the colour-corrected one and exports the hand-fixed final
  (`…_CC_fixed_300dpi.png`: rollover switches re-aligned, hand patches). **The hand-fixed file is the one to use.**
- A 150 dpi progressive-JPG share copy (~8 MB).
- Per-tile source folders (image 1, image 2, prompt, outputs), so any tile can be regenerated and re-stitched later.

## Inputs: collect first
- **The VPX table**, `vpxtool extract` → `table/extracted/`:
  - **Canvas** = the playfield in inches × 300 dpi. Note where the wood starts: TA's canvas has 2.5 in above the wood
    (under the back wall), which no tile covers (step 8).
  - **Insert map** (TA `TA-PF.png`, 100 dpi, inserts as alpha cut-outs): **ground truth for every insert's shape and
    position.** No insert map → trace one on the blueprint first. Insert lens/footprint masks at 300 dpi derive from it.
  - `Light.*.json`: lamp name per insert.
- **A straight-down studio overhead** of the same model (TA: Pinball News LE). Anchors registration; goes to GPT as
  image 2. **Never use AI upscales of it as pixel data.** A studio shot of a sibling model (TA Pro) can show art the
  model's own toys hide (small prop under another toy): reference only.
- **Owner photos**, as many as you can get, classified (model, junk, which playfield area). TA: ~1,470 from the Pinside
  owners and mods threads, 264 registered. Close-ups of inserts matter most.
- **Hardware geometry** for occlusion: the table's VLM `.blend`, exported read-only.
- **The manual:** lamp list and the printed-text vocabulary (for OCR confirmation).
- The user's own photos of any area that comes back wrong (step 9).

## Steps
1. **Canvas and insert list.** Extract the table; build the insert list (`redraw/full/_cache/inserts.json`: one record
   per insert-map component, bbox and centre in canvas inches, nearest VPX light → lamp name).
   - Check: blueprint and insert map overlay on the canvas; wood start measured on the blueprint.
2. **Photo mosaic** (`mosaic/`): the photo "truth" for image 1 and for reading labels. Never the final art: it can't
   recover what no camera sees (TA: the top quarter).
   - `anchor.py`: studio overhead → canvas. RootSIFT + MAGSAC seed against a colour top view, then refine on the insert
     centres (each lens shape as a matched filter on a lit-insert response map, sub-pixel peaks, iterated search
     radii). Manual point pairs as a fallback.
   - `register.py`: each owner photo → canvas homography. RootSIFT at 3 scales, ratio 0.80, MAGSAC. Gate: inliers ≥ 40,
     median reprojection ≤ 0.03 in, convex plausible footprint, 35–800 photo px per canvas inch, anisotropy ≤ 2.2, and
     **masked high-pass NCC ≥ 0.15** against the reference. Pass 2 registers against the pass-1 mosaic (TA: 2.6× the
     inliers) and keeps the better homography per photo. `--regate` re-applies thresholds without re-matching.
   - `export_hardware.py` (Blender `-b`, never saves) + `hardware.py`: evaluated triangles of every bake object; each
     photo's camera recovered from its homography (`K⁻¹H = λ[r1 r2 t]`, f from orthogonality, sanity bounds; no pose
     → no mask, nothing faked; a fixed-focal prior rescues some). Masks = union of projected triangles, dilated.
   - `blend.py`: per-pixel per-channel **weighted median** (weights: source scale × local sharpness × feather; glare
     ×0.1, letterbox black ×0.02, lit inserts ×0.3, colour-changing mods ×0.3). Hardware masks fade in with the
     clean-sample count (`clip((contrib−1)/4)`). Tiled colour gain/offset against the running mosaic, clamped, with the
     colour target seeded from the anchor where samples are scarce. The anchor is a permanent sample at 1.5× the
     median weight (up to 3× where the photos disagree). Implementation: pre-resample each photo with `INTER_AREA`
     to canvas scale, then warp with Lanczos (`warpPerspective` has no `INTER_AREA`); the weighted median is an 8-step
     bitwise binary search over 0–255, run in row bands to bound memory.
   - `gapmap.py`: clean samples per pixel and a shot list of what more photos could reach.
   - Check: anchor lens-fit zoom (TA 0.02–0.05 in on inserts); `_checks/reg/` per photo; registrations contact sheet;
     mask sanity (red on hardware in the photo and on the canvas); mosaic vs anchor zooms; gap map.
3. **Insert labels, read by eye.** Printed labels ≠ lamp names (TA "EXAMPLE LABEL" is printed EXAMPLE LABEL). Contact
   sheets of each insert from its two sharpest registered photos (`gpt/gpt_insert_sheets.py`) → `gpt/insert_labels.json`
   (`{"id": {"text": "LIGHT / MAIN LOCK", "desc": "dark gem-shaped insert in a stone frame"}}`; `" / "` = line break,
   `text: null` = icon only).
   - Check: every insert a tile will contain has an entry, icon-only ones too.
4. **Tile plan** (`redraw/full/tiling.py`, `visibility.py`): ~4.5 in cores + 0.75 in padding → square tiles (≥ 300 dpi
   at 2048 px). Place cuts so **no insert or string is split between cores** (leftovers get notches: the insert goes
   wholly to one tile). Visibility = fraction of 24 viewpoints that see a pixel past the hardware; tiles ≥ 25 % visible
   are the main rounds, the rest are clean-up rounds.
   - Check: `_checks/tiling.jpg`, no insert crossed.
5. **Text and image 1** (`text_stage.py`, `fprep.py`, `run_full.py --free`): OCR each tile's truth at several
   rotations; only strings confirmed against the manual's vocabulary go into prompts (keep a table phrase list for the
   rest). Image 1 = the truth composite with hidden/smeared areas blanked and the insert-map outline baked into every
   blanked insert. Don't name hardware in notes.
   - Check: `text_review.md` read once by eye.
6. **Stitch base.** Something must sit under tiles not yet redrawn. Use the mosaic x2 as the base (OPEN: untested; TA
   used a full API redraw of every tile that the tile rounds then replaced wholesale). Never spend API credits without
   asking the user.
7. **Tile rounds** (`redraw/gpt/`): The user generates by hand in the image-model UI, 1 image per tile at 1:1, high quality
   (the top quality tier cost ~4x and looked the same). Test on 4 manual tiles before any full run.
   - **Rounds** (`gpt_common.ROUNDS`): tiles in one round must not touch (greedy colouring of the overlap graph, most
     visible first), so every round continues finished work. TA: 4 manual test tiles, 4 rounds for the 34 visible tiles
     (+ F22 for one insert), 4 clean-up rounds for 23 hidden ones.
   - **Per tile** `roundN/NN_<tile>/`: `image1_tile.jpg` (finished neighbours pasted into its margins),
     `image2_overhead.jpg` (studio overhead around the tile, tile boxed in red), `prompt.txt`, `outputs/`. Attach image
     1 then image 2, paste the prompt, save into `outputs/` (newest file wins, so a redo goes in the same folder).
   - **Prompt** (`gpt_prep.prompt()`): a `[TILE]` tag first (the user finds it in the Leonardo history); image 2 is
     reference only (ignore rails, plastics, toys, lamps); repaint image 1 as a flat print with its exact framing; the
     confirmed lettering; **every insert fully inside the tile, top to bottom, with position, look and exact label**;
     grids of repeated labels spelled out (TA repeated labels); no metal, plastic, glare or glow. Tile-specific lines
     live in `prompt()`.
   - **`NEXT_ROUND.command`** (= `gpt_next.py`): align every output to its image 1 (resize, SIFT + MAGSAC →
     `_aligned/`, shift logged) → stitch → rebuild the current round's pending tiles with the newest neighbours → build
     the next round once the current one is complete.
   - Check: every round, the round checks below. Redo in the tile's own folder (fix the prompt first), then
     NEXT_ROUND again.
8. **Clean-up rounds and stitch** (`gpt_stitch.py` → `redraw/final/`):
   - Hidden tiles: image 1 = **a crop of the current stitch**; the prompt adds "repaint the rough parts as a plain
     continuation, keep the clean edges, remove every photo element", names the stray words to remove (apron stickers)
     and asks to break mirror seams. Skip tiles that are already clean or bare wood (TA C1 art pocket). Classical fills (flat tone,
     blur, inpaint) pass only where nobody can see them.
   - Stitch: each tile covers its core + 0.2 in, feathered, in round order over the base. The strip above the wood (no
     tile core) is filled by mirroring the art below it; flat blank bars under the side rails by mirroring the art
     beside them, per row. Writes the raw and colour-corrected finals.
   - Check: raw vs colour-corrected side by side (on TA raw looked better once every tile was GPT); the whole-field
     insert-outline sheet; a look at the top and edge fills.
9. **Fix patches after the finals** (`gpt/fixes/<name>/`): for one wrong area (TA: glyph-panel labels wrong and turned
   across the panel; ART PANEL painted 0.22 in off its cut-out).
   - `image1_tile.jpg` = crop of the current colour-corrected final; `box.json` = its canvas box plus `mask_inserts`
     (the blend area = hull of those inserts, grown).
   - **Pre-fix image 1 where geometry is wrong:** move the painted insert onto its cut-out and inpaint the gap, or paste
     a clean sibling insert rotated onto the target's cut-out (`gpt_patch.py`: all 7 TA repeated arrows share one cut-out,
     IoU 0.96–0.97). Tell the model it's already drawn: keep it, clean around it.
   - **Image 2 = real photos** of that spot (the user's own, or the insert-sheet close-ups) when the overhead is blocked.
   - A second image model can do better on fixes than the one that drew the tiles (it did on TA: it kept the framing
     and followed the guide): try it on the first fix.
   - Align the output to image 1 → `aligned.png`; the stitch feathers every `fixes/*/aligned.png` into both finals,
     colour-matched per variant, overwriting them in place so the user's PSD re-links. The user re-exports the hand-fixed file.
   - Check: the insert-outline overlay on the fixed area; the patch in both finals.
10. **Deliver:** hand the final path to the table's blender-ops thread in one line; make the 150 dpi share JPG from
    the user's latest export whenever they ask (Lanczos, quality 88, progressive).

## Checks (protocol.md Modules: Core + Bulk gallery, + these)
- **Each round, before handing the user the next:**
  - Alignment shift ≤ ~0.015 in. A 0.1–0.5 in shift means the model reframed: look at the stitch around the tile and
    accept it if lines continue across the seams.
  - A 3×3 grid of the round's aligned tiles at ~640 px: read every word against the prompt and `insert_labels.json`;
    diff input vs output for invented words, dropped text, kept photo junk (stickers, mirrored text, mirror seams).
  - **Every insert's painted shape against its insert-map cut-out** (contact sheet with the outlines drawn). Reading
    labels at grid size missed two wrong-shaped TA arrows.
- **Before calling it done:** the whole-field outline sheet again, text orientation inside inserts (along vs across a
  panel), a blend against the blueprint at 3–4 spots, and the user's look at the full-resolution file.

## Traps
- A full API redraw as the stitch base, later replaced wholesale: test 4 manual tiles first.
- No label list in round 1: a tile came back with invented words. Label every insert (icon-only too) before round 1;
  describe only what is printed (a prompt's "knot at its tip" lengthened an arrow and merged two inserts).
- Reading labels at grid size misses wrong-shaped inserts and dropped letters: the insert-outline sheet every round.
- Clean-up prompts need the sticker and mirror-seam lines from the start.
- Whole-field outline sheet + text-orientation check BEFORE delivering, or the user finds the misses after the finals.
- Compare raw and colour-corrected at full field before recommending one.
- Hardware masks filled even-odd come out hollow: check a mask's interior (`gotchas/scans-art.md` "`cv2.fillPoly` with all triangles in ONE call fills even-odd").
- Not avoidable: areas every photo sees only through a ramp or flap need a guided fix with close-ups.

## Notes for the next table
- Realistic target: mosaic in 1 day, 4 + 4 rounds, redos <= 5 % of tiles (TA: ~3.5 days).
- What to change in the TA scripts:
  Copy the scripts (not the data) into `<Table>/playfield/`, then:
- `mosaic/common.py`: table root, blueprint, insert map, lens/footprint masks, colour top view, anchor photo,
  owner-photo folders, classifier, `FORBIDDEN`, canvas inches, wood height / top margin.
- `redraw/rd_common.py`, `redraw/full/fcommon.py`: the same paths, `WOOD_Y0_IN`, the hardware export.
- `redraw/gpt/gpt_common.py`: `ROUNDS` from the new tile plan, `MANUAL` / `MANUAL_UPLOAD` / `POC_INPUT` (empty for a
  fresh table), `CLEANUP`, the TA T5 special case in `base_input()`.
- `redraw/gpt/gpt_prep.py`: overhead and anchor paths, `EXTRA_PHRASES` / `FIX` / `MERGE` (the table's text),
  `APRON_STICKERS`; delete the TA tile blocks (T5, F22, F18).
- `redraw/gpt/gpt_patch.py`: `DONOR` / `PATCHES`.
- `redraw/gpt/gpt_stitch.py`: canvas size (6075 / 14250 are literal), `TOP` (= wood start × 300), output names.
- `gpt_labels.py`, `gpt_insert_sheets.py`: paths only.
Python: `~/.venvs/ta-plastics` (OpenCV 5, SciPy, Pillow). Everything is local; nothing leaves the Mac except what the user
uploads to Leonardo or Gemini themself.
