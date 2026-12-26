"""Build the kit blend (headless, deterministic; re-run to re-create it after a deliberate change to bs_materials.py / look.json).

    /Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup --python bs_build_kit.py

Writes brushed-steel-look.blend next to this file (the previous one is kept as _backups/brushed-steel-look.<timestamp>.blend).
  * the two finished materials, built by bs_materials.stainless() (the TB right ramp's node trees; no images, no libraries), fake user ON;
  * two tiny TEMPLATE objects that show how they are used (collection "KIT · brushed steel templates"), at 1 UV unit = 16 in, travel along +X:
      KIT_floor_strip  7 in long x 1.34 in wide flat floor, UV U = inches along the travel / 16, V = offset from the centre line / 16.  Slot 0 = plain.
      KIT_wall_strip   7 in long x 1.155 in high wall standing on the floor's +Y edge, faces pointing into the channel (-Y), UV U = inches along the foot / 16,
                       V = inches ABOVE THE FLOOR TOP / 16 (the wear mark reads it: ball centre = 0.531 in), smooth shaded, custom property
                       `rr_wear_cut` = 0.0 (0 = full wear .. 1 = none).  Slots [wear, plain] + Solidify (0.06 in, offset -1 = thickens AWAY from the channel,
                       material_offset 1 + rim 1): the original faces (channel side) keep slot 0 = wear, the shell and the rim get slot 1 = plain.
    TB also runs Smooth by Angle after the Solidify (an essentials node group; not built here).
  * Cycles settings the look was judged under (caustics off, clamp indirect 30, bounces 16); the world is NOT stored (the 27 MB machine-shop HDRI stays
    where look.json "judge.hdri" says; bs_compare.py builds the world at render time).
It also asserts that look.json's parameter values equal bs_materials' values (one source of truth, two spellings).
"""
import json
import os
import shutil
import sys
import time

import bpy
import bmesh

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bs_materials as MT   # noqa: E402

IN = 0.0254
L_IN, W_IN, H_IN, GAUGE_IN = 7.0, 1.34, 1.155, 0.06
SEG = 7
OUT = os.path.join(HERE, "brushed-steel-look.blend")


def check_look_json():
    lj = json.load(open(os.path.join(HERE, "look.json")))
    bad = []
    for k, rec in lj["params"].items():
        want = getattr(MT, k)
        got = rec["value"]
        if isinstance(want, dict):
            ok = got == want
        elif isinstance(want, tuple):
            ok = list(want) == list(got)
        else:
            ok = want == got
        if not ok:
            bad.append((k, want, got))
    missing = [k for k, v in MT.params().items() if k not in lj["params"] and k != "KIT_VERSION"]
    assert not bad and not missing, ("look.json differs from bs_materials.py", bad, "missing in look.json:", missing)


def grid_mesh(name, pts, uv_of, flip=False):
    """pts: (a, b) quads' corner function result; here a strip of SEG quads between two edges given as 2 lists of (x, y, z) in inches."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    lo, hi = pts
    vs = [[bm.verts.new((p[0] * IN, p[1] * IN, p[2] * IN)) for p in row] for row in (lo, hi)]
    for i in range(SEG):
        quad = [vs[0][i], vs[0][i + 1], vs[1][i + 1], vs[1][i]]
        f = bm.faces.new(quad)
        f.smooth = True
        for lp in f.loops:
            c = lp.vert.co / IN
            lp[uvl].uv = uv_of(c)
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    return me


def main():
    check_look_json()
    mat_plain, mat_wear = MT.stainless(False), MT.stainless(True)
    for m in (mat_plain, mat_wear):
        m.use_fake_user = True
    xs = [L_IN * i / SEG for i in range(SEG + 1)]
    # floor: normal +Z; wall: normal -Y (into the channel)
    floor_me = grid_mesh("KIT_floor_strip", ([(x, -W_IN, 0) for x in xs], [(x, 0, 0) for x in xs]),
                         lambda c: (c.x * MT.UV_SCALE, (c.y + W_IN / 2) * MT.UV_SCALE))
    wall_me = grid_mesh("KIT_wall_strip", ([(x, 0, 0) for x in xs], [(x, 0, H_IN) for x in xs]),
                        lambda c: (c.x * MT.UV_SCALE, c.z * MT.UV_SCALE))
    # winding: the floor must face +Z, the wall -Y
    for me, want in ((floor_me, (0, 0, 1)), (wall_me, (0, -1, 0))):
        if sum(p.normal[i] * want[i] for p in me.polygons[:1] for i in range(3)) < 0:
            bm = bmesh.new()
            bm.from_mesh(me)
            bmesh.ops.reverse_faces(bm, faces=bm.faces)
            bm.to_mesh(me)
            bm.free()
        assert sum(me.polygons[0].normal[i] * want[i] for i in range(3)) > 0.99, me.name
    scene = bpy.context.scene
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    col = bpy.data.collections.new("KIT · brushed steel templates")
    scene.collection.children.link(col)
    floor = bpy.data.objects.new("KIT_floor_strip", floor_me)
    wall = bpy.data.objects.new("KIT_wall_strip", wall_me)
    col.objects.link(floor)
    col.objects.link(wall)
    floor_me.materials.append(mat_plain)
    wall_me.materials.append(mat_wear)       # slot 0: channel-side faces
    wall_me.materials.append(mat_plain)      # slot 1: shell + rim
    sol = wall.modifiers.new("Solidify", "SOLIDIFY")
    sol.thickness, sol.offset = GAUGE_IN * IN, -1.0
    sol.use_rim, sol.material_offset, sol.material_offset_rim = True, 1, 1
    wall["rr_wear_cut"] = 0.0
    wall["rr_kind"] = "wall"
    wall["rr_gauge_in"] = GAUGE_IN
    floor["rr_kind"] = "floor"
    for o, role in ((floor, "floor"), (wall, "wall")):
        o["kit_role"] = role
        o["kit_note"] = {"floor": "plain steel; UV U along the travel, 16 in per UV unit",
                         "wall": "wear on the channel-side faces: slot 0 wear / slot 1 plain + Solidify material_offset 1; UV V = height above the floor top"}[role]
    cy = scene.cycles
    scene.render.engine = "CYCLES"
    cy.caustics_reflective = cy.caustics_refractive = False
    cy.sample_clamp_indirect, cy.max_bounces, cy.samples = 30.0, 16, 192
    scene.view_settings.view_transform = "Standard"
    scene.name = "Brushed steel look kit"
    scene["kit"] = "brushed-steel-look"
    scene["kit_version"] = MT.KIT_VERSION
    bpy.ops.object.select_all(action="DESELECT")
    # no orphans except the two fake-user materials; no images, no libraries
    assert not bpy.data.libraries and not bpy.data.images or all(i.name in ("Render Result", "Viewer Node") for i in bpy.data.images)
    if os.path.exists(OUT):
        os.makedirs(os.path.join(HERE, "_backups"), exist_ok=True)
        shutil.copy2(OUT, os.path.join(HERE, "_backups", "brushed-steel-look.%s.blend" % time.strftime("%Y%m%d-%H%M%S")))
    bpy.ops.wm.save_as_mainfile(filepath=OUT, compress=True)
    print("[bs_build_kit] wrote", OUT)


main()
