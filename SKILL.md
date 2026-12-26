---
name: pinball-rebuild
description: Playbook for documenting and restoring real pinball machines as accurate digital tables for Visual Pinball X - modelling the playfield, inserts, plastics, ramps, wireforms, hardware and toys in Blender from the user's own manuals, scans and photos, baking light with VLM (vpx_lightmapper), and ball-testing in VPX. Also applies to original tables. Load before starting or resuming any part, bake or ball test.
---

# Pinball restoration: Blender + VLM + VPX

This file is the index. The user supplies scans, photos and tables they own or may use. Table names ("Table A" to "Table F"), `TableA/...`
paths and `ta_*` / `tb_*` / `tc_*` scripts are examples from the author's projects and are NOT in this repo: never look for them, write your own.
The same goes for `kits/inserts-look/`, `reference/calibration/`, the bake chain and any other named file that is missing: use the method, not the file.

## Start here
1. Read `gotchas.md` (the core list) and `protocol.md` (how every part is briefed, checked and reviewed).
2. Pick the recipe below and read it. Read a `gotchas/<topic>.md` file when the recipe names it.
3. Resuming a part: its `CHECKPOINT.md`, then the table's root checkpoint, then the recipe.
4. "Work on <part>" runs the full protocol. "Refine <part>" runs `protocol.md` section 6 only.

## Hard rules
- **No bake without the user's go.** Preparing one is fine. Show the pre-bake budget first (`recipes/vlm-bake/2-prebake.md`).
- **Respect the table's author.** On someone else's table, report a change list; do not edit or release without their permission.
- **Never `pkill` or `killall`.** Stop only exact PIDs you started.
- **Never open or save a table's main VLM file from a part session.** Parts are standalone files, merged by one owning session.
- **One Blender at a time per machine,** under a lock.
- **What the real machine shows overrides the model.** Apply the difference and tell the user.

## Working model
- **Script = source of truth.** Each part is a parametric Python script plus a headless Blender build script that writes a standalone `.blend`.
- **Traced outlines use the fewest points:** straight runs joined by tangent arcs, one control per curve.
- **Formed parts are a sparse cage + live Subdivision Surface,** creased on real edges. Every mesh has a UV layer named `UVMap`.
- **One Claude session per part,** with its own `CHECKPOINT.md`. Sessions exchange interfaces as JSON hand-off files.
- **Frames:** canvas inches (x right, y toward the player, z up from the playfield; LEFT-handed). Blender metres =
  (x * 0.0254, -y * 0.0254, z * 0.0254 + playfield top). VPX units = inches * 47.06.

## Which recipe for which job
- **Playfield from a scan:** `recipes/playfield.md`. **From photos only:** `recipes/playfield-art.md`.
- **Inserts:** `recipes/inserts.md`. **Flat plastics:** `recipes/plastics.md`. **Standing signs:** `recipes/standing-sign.md`.
- **Plastic and formed-metal ramps:** `recipes/plastic-ramp.md` + `kits/brushed-steel-look/`. **Clear ramps in a bake:** `recipes/clear-ramp-look.md`.
- **Wireforms and rails, photo camera recovery:** `recipes/wireform.md`. **Hardware:** `recipes/hardware.md`. **Toys:** `recipes/toys-and-mechs.md`.
- **Ball tests:** `recipes/ball-tests.md` + `tools/balltest/`. **Reference video:** `recipes/reference-video.md`.
- **An existing VPX table to a VLM-baked version:** `recipes/vpx-conversion.md`.
- **The bake, export and VPX hookup:** `recipes/vlm-bake.md` (index of the stages) + `tools/vlm/`. Internals: `reference/vlm-internals.md`.
- **Still renders:** `recipes/beauty-renders.md`. **Backglass:** `tools/b2s/`.
- **Original work** (not restoration): a physics-only whitewood from a concept, `recipes/whitewood-from-concept.md`; new art on an existing
  layout, `recipes/playfield-restyle.md`.

## Machines
The recipes were written on three machines. On a single machine, run every role there, one heavy job at a time.
- **"the Mac":** the source of truth for files, and light modelling.
- **"render-pc":** Cycles renders, VLM bakes and VPX tests. Use your GPU machine.
- **"home-server":** CPU-heavy work such as camera solves. Any spare machine.

Ask the user which machines they have, and for paths and ssh names, before the first remote job. Never guess a host.
