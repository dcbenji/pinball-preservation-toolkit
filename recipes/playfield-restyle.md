# Recipe: playfield restyle (existing flat playfield image -> same layout in a new art style)
Status: proven once. Proven on: Table E re-theme 2026-09-22. Image-model names below are that date's; ask the user which
model to use now. Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- A good flat playfield image already exists (a scan, or a finished redraw) and the goal is the same layout in a new
  art style. Recovering art that has no scan: `recipes/playfield-art.md`.

## What it produces
- The playfield repainted in the new style at full resolution, with every insert, lane and label where the source has
  it, stitched from model tiles and colour-fitted as one piece.

## Inputs: collect first
- The source playfield image at full resolution (its canvas = the table's playfield frame).
- A style target: one reference image, or a written style description.
- The exact wording of every label you want changed (the model will not invent the right words).

## Steps
1. **Master pass (whole field, one generation).** Pad the playfield to 9:16 with **black side bars** and tell the model
   to keep the bars (the user's trick): the result lines up with the original after cropping the bars, with no stretching.
   Keep the prompt short (~130 words); a ~380-word version lost its "flat, no scenery" rules.
   - Check: crop the bars and overlay on the source; inserts and lane lines should coincide.
2. **Tile pass** (`leo_redraw.py`, a `job.json` per job: grid cols × rows, tile size, output size, model, strength,
   prompt). `--slice` cuts the tiles, the default run generates missing ones, `--redo <tiles>` regenerates,
   `--stitch` assembles. Give each tile **only its crop of the restyled master** with a "redraw crisply, change
   nothing" prompt. Two references (original crop + master crop) made the model blend them, and the original's
   gradients and zebra stripes came back. Table E: 3 × 7 tiles, Seedream 4.5, source strength HIGH, 2048 px out.
   - Check: `tilecheck.py` (next).
3. **Catch reframed tiles.** ~15–20 % of Seedream tiles came back reframed or shifted. `tilecheck.py` scores each
   output against its source tile by edge correlation (good ≥ 0.87, bad < 0.1; it flags < 0.8). One retry fixed all
   four on Table E.
4. **Colour.** Fit **one** quadratic RGB transform from all tiles together (output → source) and apply it to the
   stitch. Per-tile histogram matching made blotches.
   - Check: the stitch at 25 % for seams and blotches.
5. **Wrong lettering.** Crop that region from the final, regenerate it with the exact words in the prompt (one line
   per board or sign, top to bottom, with the font style and "change only the lettering"), colour-fit it, and paste it
   back with a feathered mask (`te-signfix/`).

## Checks (protocol.md Modules + these)
- Master vs source overlay after cropping the bars.
- `tilecheck.py` on every tile, and a look at each flagged one.
- Every label read against the intended wording.

## Traps
- A long master prompt (~380 words) lost its "flat, no scenery" rules: keep it ~130 words.
- Two-reference tiles (original crop + master crop) blend the old style back in: one reference per tile.
- Per-tile histogram colour matching makes blotches: one global quadratic fit.

## Variants
- **No scan (art from photos):** the tiling, the "change nothing, redraw crisply" tile prompt, reframe detection and the
  global colour fit carry over to `recipes/playfield-art.md`; there every tile also needs its labels and a reference
  overhead, because the design must come from photos.

## Notes for the next table
- About one day of work on Table E.
