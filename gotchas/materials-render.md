# Gotchas: Materials, Cycles, judging a look

One entry per trap: the rule and the fix, then `[Table date; source]`. Core traps every session reads are in `../gotchas.md`.

## Judging a look: renderer, tone-mapping, viewport

- **EEVEE refraction is screen-space:** it can't show an underside print through the same mesh's clear top. Two Material Outputs (CYCLES = physical, EEVEE = simple alpha blend); judge looks in Cycles. [TA]
- **A material driven by Ambient Occlusion / Pointiness nodes looks right in EEVEE and different in Cycles** (bronze in every EEVEE sheet, near-black in the Cycles beauty and the bake). Judge baked-part materials in Cycles, or bake cavity into a texture.
- **Neither Blender view is the game: VPX 10.8 tone-maps by LUMINANCE** (`c * (1 + 0.25 L) / (1 + L)`, L = 0.18 R + 0.81 G + 0.01 B) and keeps hue; AgX turns an over-bright red pink-white, Standard clips it toward yellow. Judge glows and lit colours with `tools/vlm/vlm_part_fidelity.py tonemap` (or `render`'s `_vpxreinhard.png`). A yellow hot core needs green in the radiance: add a transmission term, not a tint.
- **The Blender GUI's Rendered viewport ignores hide_render and swaps in a studio HDRI** unless `shading.use_scene_world_render` / `use_scene_lights_render` are on: render-hidden lights still light the viewport.
- **Close-up check renders of a VLM file show the VPX physics objects too** (`REF · Physics layer`, lilac `VPX.Mat.`): a collider inside a new part z-fights and reads as a broken material. Hide every mesh outside `VLM.Bake` before judging.
- **Close-up preview renders of 1-in parts:** set the camera's `clip_start` to 0.001 (the 0.1 m default hides the part). [TA]
- **A render script that auto-keys exposure hides colour changes:** pin the EV (`--fixed-ev`) when judging a material.
- **Chrome under a bright uniform environment renders as a flat white slab.** Give it a dark surround with a few soft panels (or an HDRI). Leave depth of field off on sub-metre parts (f/4 blurs everything).
- **Workbench / Solid "Texture" mode samples the ACTIVE UV layer + active image node, not the material's UV Map node.** With art on another UV layer every check card shows the art slid (1.4-2.4 in) and hardware looks misaligned. Judge art vs hardware in Cycles, or set the art UV active in memory for the shot. A huge board material (852 nodes, 174 images) renders pink in Eevee: use a preview material toggle.
- **Hide some members of a shared bake collection in a beauty scene only:** link the wanted members into a beauty-only collection and `exclude` the bake child collection in the beauty view layer. Object `hide_render` stays untouched, so the bake keeps them all.

## Colour and photo matching

- **Colour-matching a render to a photo:** a hue-band meter over the whole frame also counts matching ART around the part. Measure inside the window only (flood-fill from a seed, convex hull) and split coloured plastic from glints / keyline (saturation > 0.3). [TB]
- **Predicting a material colour from a fitted "albedo -> table render" transfer overshot twice in opposite directions.** The table's lighting differs per object and per camera. Render a 3-4 variant BRACKET on the real table in one pass and pick by measured match to the photo.
- **Compare a render strip against a real clip in the SAME units** (linear luma both sides): a linear-vs-sRGB mix-up reported a decay tail "2x fast" when it was slow.
- **Calibrating an equirect render with coloured markers: a marker at the u = 0/1 seam averages to u = 0.5.** Use the marker's extent or a circular mean.

## Shader nodes and Cycles limits

- **Cycles flips the shading normal on back-facing hits:** a "top face" test via normal z must be un-flipped with `Backfacing` (z × (1 − 2·backfacing)). Solidify's offset sign decides which face is "outside", so Backfacing-based tests need outward normals. [TB, TA]
- **Cycles SVM stack (255 floats per shader):** many chained texture patches in one material fail with 'out of SVM stack space' and render BLACK (EEVEE fine; error only in the Cycles log). Give each chain its own mapping → image → split, made unique (1e-6 UV offset per chain) so deduplication can't merge them. Check big materials with a 16 x 16 px Cycles render and grep the log. [TB]
- **Setting a Principled input's default while the socket is linked does nothing.** Check `is_linked` and put the scale / cap node between the texture and the socket.
- **`ShaderNodeMix` (RGBA) keeps float / vector / colour sockets that share the names `A`, `B`, `Result`:** `node.outputs["Result"]` is the FLOAT one and a link from it does nothing, silently. Pick sockets by name AND type.
- **Objects sharing ONE mesh datablock share its material slots.** Swapping the material on the first changes what the others read as their original: read every object's material names BEFORE the first swap.
- **Cycles `bpy.ops.object.bake` writes through each object's ACTIVE uv layer, not the layer the target Image Texture node samples.** A lightmap UV added as a second layer got the bake written into the art UVs. Set `uv_layers.active` to the bake layer and pass `uv_layer=` to the bake.

## Metals, plastics, glass and wood

- **A metal grain UV built per mesh COMPONENT** runs across ramp decks and up the walls, and the bake reproduces it. Build grain per ramp: one traced straight per formed ramp, walls U along their own foot line, V = height, 16 in per unit, on its own UV layer; check with `kits/brushed-steel-look/` `--uv-layer`. Toolkit `Metal - Steel` grain direction is also arbitrary (streaks from the UV, tangent from a random per-object rotation) until long parts get a UV layer along the path (U = along, walls U = height) and a material copy reading it (tangent = that U turned 90 deg; Cycles is rougher ALONG the tangent). VLM's mesh baker strips a mesh's extra UV layer. Use `kits/brushed-steel-look/`.
- **A macro test strip does not predict how brushed grain reads at ramp distance** (~0.3 in strokes were lost): judge a metal look at both.
- **Principled anisotropy stretches the highlight ALONG its tangent:** grooves along UV U need Anisotropic Rotation 0.25. Flat-shaded wall segments + an anisotropic tangent = a seam at every segment: set wall faces smooth.
- **Plywood ply bands driven by object-space Z / thickness,** not wall UVs: survives Apply + re-unwrap. Sample its colour from the scan's routed wood, don't pick it by eye. [TB]
- **Cycles has no Dispersion input.** Fake it with three Glass BSDFs (R / G / B), each with its own IOR (Cauchy fit to the Abbe number), added; add a front-face Fresnel Glossy of colour (1 - tint) for a white reflection. Real acrylic dispersion is invisible at the bake camera; ~11x shows on CLEAR parts only and shifts tints.
- **Clear glass over an empty box reads as a dark mirror.** Keep dome / lens plastic at 70-90 % transmission or less.
- **Plastics baked nearly black in the VLM file:** the print sits under a refracting clear top and with caustics off (the bake setting) nothing lights it. Clear acrylic must pass shadow and diffuse rays straight (Light Path → Transparent). Test under the bake's Cycles settings.

## Toolkit and library materials

- **Library `Rubber - Black` (roughness 0.32-0.50) glints tan under warm GI on a long thin curve (slings).** Matte its roughness ramp or keep the table's flat rubber; judge on a before / after render.
- **Library `Plastic - Nylon White` has 60 % transmission (an opaque part renders as clear glass); `Plastic - White Glossy` renders near-black under a dark dome world.** Use a flagged custom opaque ivory diffuse.
- **Toolkit `Scratches` node groups stretch their noise along the material UV, so on re-unwrapped / VPX-atlas UVs scratches streak across plastics.** Fixed in `pinball-parts-main` on 2026-10-08 (non-metals `U Brush Factor` 0.01). A part copied from the toolkit before that date, and tables' own copies, get the fix with `tools/toolkit/scratch_uv_safe.py` (dry run by default, `--apply` saves).
- **Toolkit `Plastic - Clear` scratch / speckle noise runs off the UVs:** on a small part with 0..1 planar UVs it renders as dense white specks; zero the group's Scratch / Speckles. Solidify rims on a printed card stretch the art's edge pixels: give the rim its own plain material (`material_offset_rim`).
- **Blocky / crinkled tiles in a toolkit flasher dome's reflection = a downsized bump image** (`Flasher Plastic` group's scratch bump `Bump.001`, image cut 8k -> 1k and sampled at 0.1x UV: each texel a flat tile). Mesh smoothing does not fix it; Bump Strength 0 does. When you downsize a bump image, check every material that bumps with it.
