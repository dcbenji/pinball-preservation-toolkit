# Gotchas: Scans, images, playfield art, plastics cut-outs

One entry per trap: the rule and the fix, then `[Table date; source]`. Core traps every session reads are in `../gotchas.md`.

## Scan basics and measurement

- **DPI tags lie** (a scan tagged 300 was 600). Measure px/in per axis against a tape, or accept the tag when sheet px ÷ dpi = the scanner bed (5103 × 7020 at 600 = 8.50 × 11.70 in) and check scale at placement. Stitched scans (PTGui) have 0.01–0.02 in steps at seams. [TB]
- **Pillow needs `Image.MAX_IMAGE_PIXELS = None`** for full playfield scans (~330 MP). [TB]
- **Photoshop places a layer at its physical size:** an overlay PNG tagged 300 dpi on art tagged 72 comes in at ~¼ size. Write overlays with the art file's own dpi tag.
- **Quote a colour measured on a scan only after looking at a crop of the exact sample point** (a "white backing ink" reading came from grey printed art).
- **Printed "white" on plastics is not white, and may equal clear:** one scanner put white ink at ~172 vs lid ~212 (don't level it); another scanned white ink and clear acrylic the SAME ((228,226,233) vs (232,228,236)). No threshold separates them: decide by context (touches the outer edge = clear, fenced by art = printed white) and ask the user for the rule. [TA, TB]
- **Flatbed scans of plastics: the lamp throws a shadow ABOVE every up-facing edge** (a 20-35 px ramp, 0.03-0.06 in). Edge = the first rise after the ramp, for edges facing straight up only; up-left / up-right edges merge shadow and edge. Detrend each profile against the lid (it darkens 1-1.5 levels/px toward the borders), cap every rule at the first SHARP feature going in, and take the steepest point after a DoG's first response (its shoulder runs ~5 px ahead).
  - At 300 dpi the edge highlight and a hole's dark ring are not resolved: holes come out ~0.02 in too big. Cap the up-edge rule near the first sharp feature, take the hole edge mid-ring, loosen slot-vs-circle to 0.85, ask for 600 dpi.
  - Diff every outline the user already OK'd after any method change: a fix for one edge facing broke approved plastics twice. [TB]
- **Measuring print edges on a scan:** take the 50 % crossing of a LINEAR-light signal between the local plateaus on both sides; an "outermost drop" locator sat 3-7 px out. Fit the printed shape (rectangle + per-corner radii, robust loss), not a free line. [TB]
- **A scan's orientation is not the installed orientation.** A part-number tag that reads backwards is as likely a 180 deg ROTATION as a mirror: compare letterforms (a mirror reverses them) and CAD hole positions before flipping. A scan can also be turned 90 deg: compare the triangulated screw pattern with the scan's holes and check printed letters read upright in two photos.
- **Scan size fields are BOUNDING BOXES of parts scanned slightly tilted** (0.88 vs real 0.615 in at ~2.4 deg). Square the scan and take widths from an internal scale before building. Limited-dissolve + triangulate on a traced plastic destroys the print faces.
- **A playfield PHOTO-scan (not a flatbed) sees into every opening off-axis:** the black through-view is the lens where top and bottom rims overlap, short of the true rim by the wall's parallax (up to 0.1 in). Centre round holes on Stern's printed knockout ring, push each lens contour out by a parallax field, and rectify through the registration before fitting. [TC 2026-10]
- **Registering a near-planar photogrammetry scan to the canvas by geometry-only ICP slides along the flat wood** (1.74 deg / 0.4-0.6 in off at 0.7 mm residual). Register on TEXTURE features against an already-registered scan and check one known landmark (a post screw) before measuring.

## Tracing outlines and text

- **Traced outlines: smoothing a per-point edge OFFSET across a corner where it jumps** bows the neighbouring sides ~0.015 in: fit a model (offset vs normal direction) and filter only the residual. [TB]
- **Rebuilding an outline from lines + fillets:** two nearly collinear lines either side of a notch got a "corner" at their far intersection and the feature vanished. Rebuild a corner only when the trace between the lines follows the fillet (within ~10 px). [TB]
- **Smoothing a polyline with `np.convolve(..., 'same')` and a kernel wider than the padding** pulls end points toward (0, 0) (190 px spikes). Pad by the full kernel radius (`mode='reflect', reflect_type='odd'`), convolve 'valid', check for jumps. [TB]
- **Loose tracing settings made for hand-painted masks** (potrace -O 5, 0.05 in smoothing) leave ±0.01 in waves on straight edges: fit lines/arcs first, then trace faithfully (-O 0.2, 0.004 in). [TB]
- **Tracing printed text from a scan:** tightly kerned glyphs have 3–6 px gaps at 600 dpi. Threshold near the INK level (~27 % toward the keyline), no morphological closing, then smooth the contour, not the bitmap. Blur ≥ 1.5 px or a midway threshold merges the word. [TB]
- **Font matching on playfield text:** fit x-scale, y-scale, shear AND rotation together (Stern stretches text ~12 % vertically; with only x free the fit "found" 110 % width). Place glyphs from measured scan gaps, not advance widths. On frosted inserts blur the render like the scan (~2.5 px) first. [TB]
- **Tracing a clear insert window from a scan:** flare adds a NEUTRAL haze to dark plastic (classify on chroma orthogonal to grey), dark facets need a brightness-normalised hue, and bare plastic along a printed ring scans DARKER than the ink: the ring starts where the ink's speckle starts. Fit the printed shape; a hull hugs the noise. [TB]
- **Insert lettering on a low-res photo scan (~165 px/in): do not threshold black.** Segment the letters as the dark HOLES of the closed white-keyline mask, then drop components inside a bigger one's hull (counters of O / D / A). Find unlit coloured windows from the coloured print round them, not the black ring. [TC 2026-09-28; `TableC/blender/playfield/inserts/tc_ins_text.py`]

## Stern and factory references

- **Stern's web-PDF diagrams are ~500 px rasters:** upscaling sharpens nothing. Use the vector CAD pages or the table author's blueprint. The manual's colour assembly plan is a 25 px/in raster: registration only. [TA]
- **Stern manual underside views** (~507 px wide) are ~1 % taller than a uniform scale: register x by the wood width and y by BOTH wood edges (else up to ~0.5 in off at the player end). The grey at the player end is the APRON through the cut-away wood, so the tan/grey line is the rout. [TA]
- **Modern Stern tables share the player-end rout** (left/right notches, drain notch, shooter groove at x 19.10 in): reuse a scanned outline across them and verify on the manual. [TA]
- **Stern's FLAT playfield art file: WHITE = no-print knockouts (bare wood), NOT the routs.** The routs sit inside the white zones. Use it as print-locked outer bounds and to test a hole frame (a real hole can't overlap print).
- **Factory stills of a BARE routed board are a good holes source:** one homography per photo on the printed inserts (0.01-0.02 in), then the art → holes frame correction. Each photo sees a slot's TRUE end only on its near side: measure lengths between near ends from two photos. Don't add a residual fit to blueprint slots (shifted everything ~0.13 in).
- **The VPX trigger → rollover-slot offset is table-author specific** (+0.06 to +0.30 in, even within one table): take each slot from the table's own blueprint/scan, not an offset rule. [TA, TB]

## Placing art, decals and photo mosaics

- **Decals into a UV atlas:** project the scan through the mesh UVs from the solved 3D pose (not a 2D paste) and SIFT-register it to the old picture. Paint a gutter only on texels no triangle owns; give sliver triangles a true texel-distance margin; coplanar duplicate faces (0.001-0.007 in apart) need the decal too. Never match a decal to an old picture that covers less area, or to a dim lit-render atlas.
- **A texture match proves the art, not the position.** A plastic SIFT-placed onto the VPX author's art landed 2.7 in off (the author's art was drawn upside down). Check the placed outline against the VPX object's own extent in a top view. When one mesh carries many plastics, cut out only the replaced faces / islands (keep the mesh, remnant `import_mesh` off). Workbench Texture mode shows an underside print only if the print material is on the top slot.
- **Flat printed parts (decals on a plate): rectify a near-plan photo with a homography from the plate corners and trace against it.** Redrawing by eye from oblique photos got the shapes wrong. When the user supplies cleaned art, register it by similarity transform and keep OUR traced trim as the mask.
- **Printed plastics with see-through areas: cut only what the PRINT design leaves clear,** not every gap between members, and build them like the table's other plastics (clear acrylic in front, print behind, white flood back). Get an in-machine close-up of the see-through areas first.
- **`cv2.fillPoly` with all triangles in ONE call fills even-odd: overlapping faces cancel and masks come out hollow** (~20 % of hardware missed). One `fillConvexPoly` per triangle. Check a mask's interior, not its outline. [TA 2026-09]
- **A photo mosaic's colour target iterated from the mosaic itself drifts dark where samples are scarce.** Seed it from the rectified studio overhead there. AI upscales of the overhead are never pixel sources. [TA 2026-09]
- **Occluders missing from the hardware export leak into the photo mosaic and its masks** (toys, guides under the 0.25 in height cut-off). Add them to the export or mask them with hand polygons. [TA 2026-09]

## Image-model redraws

- **Image-model redraws of printed art** change the proportions between frame and art: register onto the scan on the ART you'll use (ECC on the window interior), keep the scan's own pixels in a thin band along the traced window edge, take only shapes from the redraw and colours from the scan. Image-model outputs come back reframed (up to 0.55 in) or resized. Always resize to image 1 and homography-align; judge a big shift by the stitch's seams, not the number. [TB; TA 2026-09]
- **AI-generated playfield art** does not paint through-holes (VUK spots come out as full art) but keeps bare-wood regions around routs: a hint, never a hole source. [TA]
- **Image models invent insert labels, and printed labels differ from lamp-list names.** Read every label by eye off the sharpest photos into a labels file and list each insert's exact text in its tile prompt. Check every label against a real photo or the machine, never against the redraw (a wrong word survives into `inserts.json`).
- **An insert with no labels-file entry is left out of the prompt and merged into its neighbour.** Give every insert an entry, icon-only ones too. [TA 2026-09]
- **The image model draws what the prompt names.** Describe only what is printed; never name hardware (a note naming a ramp got the ramp painted). [TA 2026-09]
- **Where every photo sees an area through a ramp or flap, the model guesses shape and orientation wrong.** Pre-draw the right geometry in image 1 (a clean sibling insert pasted onto the cut-out) and add real close-ups as image 2. [TA 2026-09]
- **Reading labels on a grid misses wrong insert SHAPES.** Overlay the insert map's cut-outs on every insert each round and on the final. [TA 2026-09]
- **"Keep every character" clean-up prompts keep photo junk** (apron stickers, mirrored text, mirror seams). Name the stray words to remove and ask to break mirror seams. [TA 2026-09]
- **Escalating image size with the same seed repeats an invention: change the seed.** A second reference image can cost fidelity on some models (Seedream: SSIM 0.92 -> 0.72); "lite" model tiers invent objects. Model names and size limits date fast: re-check the current model list before a run.
- **Colour correction of redrawn tiles: one global fit at most.** A per-tile fit on non-corresponding pixels collapses contrast; a Lab match toward the old base dulls model-painted tiles; per-pixel back-projection greys flat fills. Compare raw vs corrected at full field before choosing. [TA 2026-09]
- **OCR of insert labels (macOS Vision) is too noisy.** Read contact sheets by eye. [TA 2026-09]
- **AI decal redraw: ONE request per art ELEMENT.** Grid tiles are each repainted differently and a whole-decal request re-lays out the art. Crop = element + >= 250 px margin from the original scan, register back, paste along the element's own non-background mask onto a degrained background (~$0.07 per element). Expect a black keyline and bolder fonts; check the text word by word.
- **Redrawing art from a lit render or a photo through plastic: the model paints post shadows, screw heads and things under clear plastic into the art.** Inpaint at the hardware positions before cutting holes there; align the redraw by its SILHOUETTE first (intensity-only ECC slid a reflective piece 0.1 in). Plan IoU of a bevelled plate vs its outline reads ~0.94 until you dilate by the bevel width.
- **Image-model redraws wash out fine repeating patterns (halftone dots, diamond mesh).** Draw the pattern procedurally onto the redrawn art (mask to the field, off lettering / borders; pitch + angle from an FFT of a reference photo).
- **OpenAI Batch waiter: test the batch's `status` field, never grep the printed status line** (`'completed': 6` inside request_counts matched "completed": the merge started at once and regenerated 264 tiles synchronously at full price while the batch ran them too). Merge steps must have a no-API mode.

## Video and promo references

- **Official-video art scans: the flat-art segment cross-dissolves an opaque plastics / ramp layer over the playfield.** Split states by fitted overlay alpha per frame and median each state separately; never mean-blend across.
- **Streamed overhead gameplay feeds can be 30 fps doubled to 60, and lamp shows change most pixels each frame:** frame-difference and moving-Hough ball tracking lock onto lamps. A ball scale bar there needs hand-picked frames.
- **Don't assume the printed art's width = the board width** (art sat ~0.4 in inside each side, under the rails; scaling it to the board gave a false length). Scale from physical bars (flipper bats, legs) first.
- **Composite checks over a bare flat-art board: the art's white NO-PRINT blobs (post / sling footprints) read to a reviewer as "extra posts".** Tell the reviewer the board carries bare art, or render the board in a flat tint for hardware checks.
- **Promo close-up vs a low-res rectified frame: SIFT + MAGSAC returned degenerate homographies.** 6 hand-picked coplanar print features (insert centres, roundels) gave residuals <= 0.005 W. Pick features ON the plane only (bats, rails and toys sit above it).
