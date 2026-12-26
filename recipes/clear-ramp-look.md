# Recipe: clear plastic ramp look in a VLM bake (modelled clear ramp -> thin lit baked body + live VPX refraction)
Status: proven. Proven on: Table B left ramp, v0.015 (4K bake) 2026-10-29. The optional reflection overlay is
unbuilt. Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- A clear (transparent) plastic ramp, hood or cover that must look like glass in VPX with the ball visible under it.
- Not for modelling the ramp (`recipes/plastic-ramp.md`), printed flat plastics, or bake masks in general
  (`recipes/vlm-bake/2-prebake.md` D "Bake masks").

## What it produces
- The ramp split into non-opaque bake groups, each its own bake mesh + lightmaps, with a thin lit body material.
- VPX: one refraction probe per group, per-group depth bias, thickness and material settings.

## Inputs: collect first
- The finished ramp model (single part file), split-able into: planar body, bends + lips, and hood / hood edges if any.
- Any decal under the ramp floor, and the table's printed plastics list (they keep Depth Mask ON).

## Why it works
- Real glass in the bake gives nothing: with the bake mask on, refraction rays are held out and transmissive glass bakes
  near-black at low alpha. So the bake holds only a thin lit body that catches light; refraction is live in VPX (the
  probe), so the ball moves correctly under the ramp.
- Don't bake with the mask off: that freezes the playfield and its lighting into the glass, and VPX adds it on top of
  the live playfield (doubled light, a "smoky band").

## Steps
1. **Split into non-opaque groups:** planar body; bends + lips; then hood and hood edges if present. Refraction shift is
   ~0 on a face-on floor and large on bends, so each needs its own thickness. Group names short enough that every LM / BM name is <= 31 (stage 2 gate 2; 14 on TB).
2. **Material:** `Mix(Principled glass, Mix(Diffuse 0.8, Translucent 0.8, 0.5), F)`, F from a per-object attribute:
   **planar 0.07, edges 0.20**. The body isn't transmissive, so the mask doesn't hold it out: alpha becomes about F +
   Fresnel, and the ramp gets real GI and flasher lightmaps. A shared library clear material needs a part-only copy
   before a body is added.
3. **Shadow pass:** `MAX(Is Shadow Ray, Is Diffuse Ray) -> Transparent`, or the ramp shadows the playfield and any decal
   under it.
4. **Decal under the floor:** `hide_from_others = True`, or the glass group bakes a second copy (double brightness).
5. **Unwrap the parts** instead of camera-projecting them (TB walls: 0.25x -> 95.8 px/in).
6. **Rim faces:** flange cut edges and hole rims go in the edge group, so they catch the thin white edge line. Re-run
   the rim step after any re-split (the split drops the rim faces).
7. **VPX side** (the export writes all but the Depth Mask step):
   - Bake mesh: static rendering OFF, backfaces off, reflection off, disable lighting below 1. **Depth Mask OFF on these
     probe meshes**, ON only for printed plastics (`tools/vlm/vpx_depthmask.py` + a per-table json).
   - Probes: type `screen_space_transparency`, roughness 0, one per group. Each probe is a colour + depth copy per frame
     (inferred from source, not measured): keep the count low.
   - Per group, deeper bias for each later group (TB: body -1000, edges -2000, hood -3000, hood edges -4000). A
     refractive mesh draws `mix(probe, texture x base, alpha)` with blending off and overwrites what's under it; VLM
     gives its lightmaps a lower bias so they draw on top, and anything you add needs the same.
   - Starting values (TB): body thickness 4, material opacity 0.1, base #232323; edges thickness 9, opacity 0.2, base
     white; hood edges thickness 12. Tuning range: thickness 4-7 planar, 9-25 edges.

## Checks (protocol.md Modules: Core + Formed, + these)
- In VPX: the ball is visible and correctly placed under the ramp; no doubled light on the floor decal; a thin white
  line on every cut edge; no torn floor or sunk decals (thickness too high); not milky (material opacity too high).
- In the bake: the body's colour and alpha are not near-black (TB's failed hood: colour 0.0038, alpha 0.075).

## Traps
- **Black glass can't be fixed in VPX:** base multiplies a black texture and opacity scales a tiny alpha. Fix the bake
  material. gotchas/vlm-bake.md "Bake masks hold out the refraction".
- OPEN: whether the ramp mesh must be single-wall is unverified.

## Variants
- **Reflection overlay (unbuilt):** only if the ramp still reads too clean; adds room reflections and scratches as a
  separate primitive baked glossy-only under an HDRI. Research: `TableB/blender/prebake/RAMP-LOOK-FLUPPER-PROBES-2026-10-22.md`.

## Notes for the next table
- Decide the groups before the unwrap; the split is cheap early and expensive after UV work.
