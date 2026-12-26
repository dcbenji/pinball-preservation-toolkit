# Recipe: whitewood (concept image or real evidence -> physics-only VPX table)
Status: draft. Used on: Whitewood wb-003 (AI concept image) 2026-10-03; Table D whitewood (real evidence) 2026-11-13.
Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- A playable, physics-only VPX layout before any Blender work: from an AI concept image / sketch, or from a real
  machine's photos and video.
- Not a rebuild: no part numbers, CAD lifting, Blender or bakes. It uses protocol.md's order of operations, the
  register, CAD-style tracing, the critique loop, a fresh reviewer and one sheet to the user.

## What it produces
- `census.md` + crops (every element in the image), the decision register (= the brief), a shot map, the whitewood
  `.vpx`, ball-test results, one review sheet.

## Inputs: collect first
- The concept image (or, for a real machine: the art canvas with its fitted affine, photos with solved cameras, a
  gameplay overhead).
- A base whitewood table and the build route: VPX Editor via the `vpx` MCP (wb-003), or `layout.json` -> a build script
  writing vpxtool JSON into an extract of a base table (Table D).
- **A concept image is a concept, not evidence.** Every element is a claim to judge (makes sense / contradictory /
  decoration). AI art draws ramps that go nowhere, 4 parallel wires for one return, toys in front of the flippers.
  Evidence ranking flips: playability rules > the image's flow and feel > the image's exact positions.

## Steps
1. **Feature census** (fresh read-only agent): every element, where it starts / ends, what it seems to feed, flagged
   makes-sense / contradictory / decoration, with crops.
2. **Decision register = the brief** (the user approves once): one row per feature: image shows / we decided / why / fed by
   which flipper / where the ball ends / height / confidence. Nonsense gets an explicit verdict (delete, reroute,
   reinterpret).
3. **Shot map before geometry:** top-down flipper -> target lines, ramp entrances, exits, return paths. Check blocked
   lines, same-height crossings, dead ends (the `pinball-blueprint` skill can draw it).
4. **Trace on an underlay, anchored outward from the fixed parts:** the reference warped to playfield coordinates. Lower
   third first (flippers, slings, inlanes), then what touches it, then shots inward. Outlines = straight runs + tangent
   arcs (SKILL.md "Traced outlines"), following the image's curves where they are playable.
5. **Build one feature at a time;** ball test as soon as a ramp + its wire exist (entrance, hand-over, drop).
6. **Critique loop, two scores per view:** resemblance (build over the reference) and playability (shot lines,
   clearances, ball runs). Fix the 3 worst, repeat to >= 8. Playability wins conflicts; the register records each
   departure from the image and why.
7. **Fresh reviewer** re-scores and re-checks the register's verdicts against the image.
8. **One sheet to the user:** overlay views, shot map, ball-test results, remaining departures.

## Checks (protocol.md Modules: Core + Ball path, + these)
- Every register row has a verdict; every departure from the image is recorded with its reason.
- Shot sweep per flipper shot (aim +-3 deg x 3 strengths): look at the traces, not only the made-it counts.
- OPEN: no numeric acceptance limits yet beyond "both scores >= 8".

## Traps
- Matching the image's positions over playability.
- A per-pixel median of mixed-view underlays is mush: trace the lower third from the most vertical camera.
- Shared traps: gotchas `[wb-003]` entries.

## Variants
- **Real evidence instead of a concept (Table D):** no editor: `layout.json` -> `build.py` writes every game item as
  vpxtool JSON into an extract of the base table and assembles. Hardware by reference to the Blender threads'
  hand-offs (`"ref": "<handoff>.json#<id>"`, resolved at build), so a neighbour's correction is one rebuild. Underlays:
  the art canvas through its fitted affine + photos rectified to z = 0 with the solved cameras. Rig:
  `TableD/table/whitewood/rig/` (play sidecar with auto-flip + position log; shot sweep; `shotmap.py`).

## Notes for the next table
- Two uses, two different build routes: decide the route (editor + MCP vs scripted JSON) in the brief.

## From an approved whitewood to Blender parts
The approved whitewood is now the reference: its positions are fixed and the parts are modelled to fit it.
1. Freeze the build: record its md5 and `vpxtool extract` it. Item positions, ramp paths and heights come from the extract.
2. Model in the order the ball meets them: ramps and wireforms first, each ball-tested against the whitewood's own runs, then the playfield
   and inserts, plastics, hardware and toys. Use the part recipes, with your drawings where they ask for scans or photos.
3. If a part cannot fit, change the whitewood, re-test the shot, and freeze again. Never let the part and the physics drift apart.
4. Bake last (`recipes/vlm-bake.md`).

No base table or build script ships with this repo. Start from the VPX example table or your own.
