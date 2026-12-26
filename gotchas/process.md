# Gotchas: Process: agents, review discipline, evidence

One entry per trap: the rule and the fix, then `[Table date; source]`. Core traps every session reads are in `../gotchas.md`.

## Method and review

- **Silhouette numbers can't see "does it read as the object":** five optimiser rounds hit 2-3 px held-out edge error and still looked like "blocks of clay". For designed/cast parts: rectified blueprints from solved cameras + outlines placed point by point + intersect-of-extrusions + fillets; optimisers only refine a few dimensions inside a decided shape. Show the owner a side-by-side within ~1-2 h. [2026-10-10]
- **A concept image turned straight into a coordinate spec builds "exactly to spec" and looks nothing like the image:** build-vs-spec checks cannot see shape-vs-reference. Census + register first, trace curves on an underlay, score build over reference (`recipes/whitewood-from-concept.md`). [Whitewood 2026-10-03]
- **A named sub-part built by a GENERIC helper never gets questioned again** (a swept rectangle survived five rebuilds while the manual's vectors held the real outline). Trace the outline BEFORE writing the sweep and stamp any helper-shaped named part PROVISIONAL in the hand-off (`protocol.md` sub-parts).
- **A refine that checks only the model's DESCRIPTION against the photo misses shape** ("front lip bent down" passed a sharp fold for a rolled bend). Before building, a fresh read-only agent that never opens the model lists every visible feature from the photos (edges, bends, thickness, corners, holes, fasteners and what each goes into); tick each against a render from the photo's angle.
- **A top-down before / after cannot show a bend, a thickness or a gap.** Pick the view that shows the feature being fixed (side for bends and slopes, raking for edges) and match the photo's angle. A reflection-stripe matcap (`check_reflection_horizontal.exr`, Workbench) shows surface wobble plain shading hides.

## Evidence and references

- **Sweep a photo gallery by LOCATION, not only by tag, and search a retailer product shot by part number first** (it shows what is welded to what). A tag-only sweep filed the right wires as "a different part" and missed the best photos.
- **An ID agent reading part numbers by eye missed a plainly printed "-63":** spot-check every "unnumbered" at full resolution. [TB]
- **Reference-mismatch examples (colour, type, edition).** Several rounds chased a CLEAR dome clip's white-out for a RED dome; owner photos of the Pro edition made an audit call one edition's centre structure 1.3x too big. Tag each reference (dome colour / type; LE / Premium vs Pro, and how you know); prefer the scan + the maker's own footage of the right edition.
- **Mislabelled-evidence examples.** A solve sheet's "lift ramp" rows were the centre ramp; a footage inventory called an edge-on flipper a "spinner" (the flat art's printed footprint settled it). Check every mechanism the footage names against the art's printed footprints.
- **The direction of a fast release cannot be read from a 30-60 fps stream.** Ask the owner before scripting which end balls leave a toy; an owner slow-mo settles it.

## Agents, files and tooling

- **Cleanup agents must never delete a live session's scratchpad / temp dirs.** Exclude session scratch + `tasks/` while any agent runs; give the cleanup agent a literal list, never a glob over a shared parent. [TA 2026-10]
- **Two generators writing outputs for the same item must use distinct file names;** a test of one silently overwrote the other. Test new pickup paths against a scratch copy (env-var the input dir). [TB]
- **Subagents cannot message peer sessions and may be refused report-file writes.** The main session sends GPU hold notices itself before spawning a subagent that renders on a shared box, and writes a report file from the subagent's final message when the harness refuses the write.
- **Drivers keep their tools in the project folder.** A "clean the Mac" pass wiped a driver's render scripts mid-round; session scratch is not disposable while an agent runs.
- **Never hand the user an untested control panel** (dead sliders, gated controls, drags lost when a button appeared mid-frame). Self-test every control (min -> max changes the frame; a 20-step drag in each scope) and look at a screenshot with the panel open first.
