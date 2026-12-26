# Recipe: standing sign / panel (traced flat plastic -> stood up in 3-D on a bracket, with its lamp hardware)
Status: proven. Proven on: Table B standing sign 2026-10-04; TB back panel and second sign (multi-plate
panels) 2026-10-04. Last verified: 2026-11-16 (consolidation pass, text only).

## When to use
- A printed or clear plastic the flat-plastics thread has already traced (outline, holes, texture) that on the real
  machine stands upright or tilted on a bracket: signs, back-panel plates, fence panels, anything "vertical / 3-D" in
  the plastics placement list.
- Not for plastics lying on the playfield (`recipes/plastics.md`), ramps, moving parts or toys.

## What it produces
- A standalone `<Table>-<name>.blend` built by script from an empty file: the plastic(s) re-posed by matrix only (own
  mesh, UV and materials unchanged), bracket parts (tabs, rivets, standoffs), library screws / nuts / spacers, lamp
  hardware (LED board, laydown socket, flasher bulb), in an opaque static bake group plus a NON-opaque group for the
  printed plastics.
- A hand-off JSON for the installer: group names, library names, lamp MOVES (positions and aims for lights that already
  exist in the table file; the part thread never creates lights), objects to retire, install-order notes, clearances,
  the provisional list with evidence.
- One rebuild command + a from-scratch proof (protocol.md, closing a part), a lit on / off check render, a cold-start
  checkpoint.

## Inputs: collect first
1. The manual's assembly page (vector if the PDF has it): part numbers, which plastic screws to which bracket hole,
   bracket shape. The CAD plate is also a fit target (holes ~1 px after a 4-hole affine).
2. The plastics thread's traces (part JSON + texture + the part blend object) and the scan's part-number TAG: a tag
   that reads mirrored means the part was scanned underside-down (step 5).
3. Retail by part number (protocol.md section 1): board, socket, bulb, bracket; product shots of every lamp part.
4. 25-40 gallery photos with 4+ playfield landmarks each, so cameras can be recovered. EXCLUDE mods (vendor signposts,
   spotlights, replacement signs); classify by looking, not by gallery label. At least one low and one high view; 2-3
   with the screw heads visible; any photo of the bracket from behind.
5. The NEIGHBOURS' meshes (what the bracket rests or stacks on) as a read-only dump, the neighbours' INSTALLED hardware
   list, and one placed plastic's modifier stack (the table's bevel convention), all from the table's blender-ops thread.
6. The user's close-ups for what no photo shows (tabs, standoff diameter). Ask once, in the brief.

## Steps
1. **Brief + retail + sub-part register** (protocol.md section 1, "Before the first detail build"): every sub-part with its evidence source and a provisional
   flag. Neighbour hardware inventory FIRST (step 7 depends on it).
2. **Photo cameras from the playfield art** (PnP on the art window round the sign). Before trusting a camera for a 3-D
   fit, check it at PART HEIGHT: click a neighbour's surveyed feature and reproject. An art residual of 1 px can still
   be 100 px off at z 3.5 in (gotchas/modelling.md "Playfield-art cameras"). A photo whose art is hidden gets a camera from the
   already-fitted sign: tag it `derived_from`; it is never evidence for the sign pose.
3. **Pose of the sign from clicks:** gridded zoom crops; click the sign's virtual sharp corners and screw-head centres in
   4+ views from different directions. Fit x0, y0, z0, yaw, lean (roll fixed 0) with per-view residuals and a
   leave-one-view-out spread. LEAN: fit with the lean fixed over a sweep and on disjoint view PAIRS; several disjoint
   pairs agreeing is a measurement, one fit is not. Quote the tolerance. Use landmarks you re-derived, not the brief's.
4. **Triangulate what pins the bracket:** mount-screw heads seen in 2+ views fix the plate's anchor; a held-out check at
   part height before the pose is accepted.
5. **Underside-up plates:** if the scan tag is mirrored, the plate is installed as the mirror. Do NOT pose it face-down
   (the print shader shows ink only for rays hitting the print face from INSIDE the sheet: face-down renders white).
   Mirror the MESH through its mid-plane (z -> -z - t) and reverse the winding: clear layer on top, print underneath.
   Keep the object matrix as delivered. Compare both variants as photo overlays; keep the evidence in the config.
6. **Tabs and tilt from the planes:** the bracket's upright tabs are defined by TWO planes, the sign's back face and the
   plate top. Let the plate REST on the neighbour mesh it sits on: the smallest tilt that clears it by a small gap
   (0.004 in) with the anchored mount hole pinned; the tab bend angle follows from the tilt. Tab width, thickness and
   foot come from the CAD page and stay provisional when no photo shows them. Build tab boxes with outward normals.
7. **Stacking on an existing plastic's posts:** before adding any standoff, check the installed hardware under the
   bracket's mount holes. If the holes agree with existing posts, stand the new standoffs ON those posts and put the
   displaced top screws in the hand-off's `retire_installed` list. Adding your own posts duplicates hardware.
8. **Fasteners from the library** (`recipes/hardware.md` rules): front screw heads on the face, back stacks (spacer,
   board, ear, nut) by hole. The library has no 4-40: scale the 6-32 pan head x0.83. Budget on EXPORT tris (every
   `... NoExp` modifier off). Take library materials by NAME; swap "with AO dirt" metals (20 MB images) for the plain ones.
9. **Lamp hardware.**
   - LED board behind a printed translucent window: SMD LED centred on the window.
   - The lamp POINT goes in the gap between the LED face and the plastic back (midway), never inside the LED body (fully
     shadowed). Measure the gap, quote it.
   - Laydown socket + flasher: socket ear bolted on a sign hole, tube along its own axis past the ear, bulb horizontal;
     aim from the face-ellipse aspect in 2 photos (within ~10 deg); a CLEARANCE wins over a triangulated bulb position.
   - Lights are MOVED, not created: the hand-off lists the existing light's current and new position and aim (VPU and
     Blender metres).
10. **Table conventions:** plastics export the table's rounded-edge bevel; clear / printed plastics in a non-opaque bake
    group with a group name short enough that every LM / BM name stays <= 31 (gate 2; 14 on TB) (VLM cuts names at 31 incl. prefixes); render-only bevels as `... NoExp`
    modifiers last; `UVMap` on every mesh, no overlap; `vlmSettings` on the collections.
11. **Build headless on the render box, from an empty file** (never the table's VLM file): the solver writes every
    geometric number into a params JSON, the builder only turns frames into meshes.
12. **Checks and review:** posed composites at every photo camera (photo | 50 % model + silhouette), CAD overlay,
    crop / model pairs (screws, socket + bulb, board, tabs), clearances to every neighbour incl. the ball path,
    penetration of what the bracket rests on, tris per object, UV overlap. Then an independent review. The workbench
    cannot show a printed face: judge it in Cycles.
13. **Lit on / off check (render-only):** add render-only lamps at the hand-off positions and a dark world; sheet = off |
    on | real lit photo. Hand the installer the rig numbers (area disc size + watts at the LED, aim), not the render hacks.
14. **Close** (protocol.md, closing a part): cold-start checkpoint, a rebuild-all script, the from-scratch proof (rebuild
    into `<blend>.rebuild.blend`, never over the approved blend; compare object by object: names, verts / tris, bounds
    1e-5 m, origins, materials, UV layers, vlmSettings, modifiers incl. NoExp / bevel state, packed image md5). Blank
    memory addresses in material custom properties before diffing or the proof shows a false diff.

## Checks (protocol.md Modules: Core + Hardware, + these)
- Disjoint view pairs agree on the lean; a held-out feature at part height reprojects within a few px.
- Seating: heads on the face, nuts on their stack, tab upright on the sign back, foot on the plate, standoffs on the post top.
- Clearances as numbers: the ball (r + 0.05 in) nowhere near; neighbour parts; the plate's gap to what it rests on; no penetration.
- Lamp point in the LED-to-plastic gap; lit render shows the window transmitting and the flasher face lit.
- Hand-off lists retire / keep, install order, bevel convention, group names, provisional list with evidence.

## Traps
- A good art residual does not prove a camera at part height (2 of 18 cameras failed on one build despite ~1 px fits).
- Found only at the installer's dry run unless asked in the brief: standoffs duplicating installed posts; lamps inside
  the LED body; a missing table bevel convention; group names too long.
- Installer ORDER: a hardware batch that re-adds hardware this part retires must run BEFORE this part's installer, and
  so must any step that re-applies an old light position. Put the order in the hand-off and the checkpoint.
- Library screw normal maps live on a 2nd UV layer VLM drops at bake: heads bake plain (known, report only).
- Never run the in-place authoring chain on the approved blend.

## Variants
- **Panels and multi-part assemblies** (a base plate carrying several plastics, boards and socket rows):
  - Trace the base plate from the manual's vector REAR view, mirror about the plate's own centreline, verify against the
    retail photo and the plastics' hole patterns. Edges hidden by a mounted mechanism come from the retail photo and stay
    provisional. Outline CCW in front coords; notches and slots in the outline, not as cut-outs.
  - Hardware read from the manual's parts list + photos beats guesses; holes with no drawn hardware are not cut.
  - Printed art on a base plate with no scan: rectify every posed photo onto the plane, mask occluders by projecting the
    model + hand masks, take the sharpest agreeing texel, fill the rest flat. State the real-photo coverage on the sheet
    and tell the owner which close-up would replace the guess.
  - Assemblies whose halves are drawn mirrored: read the exploded view's handedness AND the scans before assigning part
    numbers to a side; keep a one-switch config.
  - Keep the single-sign regression (object-by-object compare) green after every builder change.

## Notes for the next table
- Realistic target: one build, one review fix round, one install round. The first sign took four rounds; two were the
  face-down plate and the installer-dry-run items (Traps).
- The builder is the most reusable code in a table folder: a candidate for `tools/` when a second table needs it.
