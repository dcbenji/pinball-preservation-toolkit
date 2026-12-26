"""Kit self-test (in memory; never saves).

    /Applications/Blender.app/Contents/MacOS/Blender -b brushed-steel-look.blend --python bs_selftest.py

  1. the kit blend: both materials present, fake user ON, no images, no libraries, kit_version set;
  2. the template wall's EVALUATED mesh: wear material (slot 0) only on the channel-side faces (normals -Y), plain everywhere else;
  3. bs_apply_look.main() on scratch copies of the templates: passes the UV check and assigns the slots / Solidify offsets;
  4. it REFUSES (returns 2, changes nothing) on deliberately wrong objects: U and V swapped, wall V measured from the wrong zero, wrong texel scale,
     wall normals pointing away from the channel, no `UVMap` layer.
Prints one PASS / FAIL line per check; exit code 1 if any failed.
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(bpy.data.filepath))
sys.path.insert(0, HERE)
import bs_apply_look as A  # noqa: E402

RES = []


def check(name, ok, detail=""):
    RES.append(bool(ok))
    print(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail else ""))


def copy_obj(src, name):
    o = src.copy()
    o.data = src.data.copy()
    o.name = name
    o.modifiers.clear()
    for c in src.users_collection:
        c.objects.link(o)
    o.data.materials.clear()
    return o


def run(argv):
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            code = A.main(argv)
        except A.Refused as ex:
            print("REFUSED:", ex)
            code = 2
    return code, buf.getvalue()


# 1 -------------------------------------------------------------------------------------------------
for n in (A.MAT, A.MAT_WEAR):
    m = bpy.data.materials.get(n)
    check(f"material {n} present, fake user, kit_version", m is not None and m.use_fake_user and m.get("kit_version") == A.KIT_VERSION)
check("no libraries, no images", not bpy.data.libraries and not [i for i in bpy.data.images if i.name not in ("Render Result", "Viewer Node")])

# 2 -------------------------------------------------------------------------------------------------
wall, floor = bpy.data.objects["KIT_wall_strip"], bpy.data.objects["KIT_floor_strip"]
ev = wall.evaluated_get(bpy.context.evaluated_depsgraph_get())
em = ev.to_mesh()
wear = [p for p in em.polygons if p.material_index == 0]
plain = [p for p in em.polygons if p.material_index == 1]
check("template wall: wear material only on channel-side faces (normal -Y)", wear and all(p.normal.y < -0.99 for p in wear), f"{len(wear)} wear faces")
check("template wall: wear faces = the base mesh's faces, nothing else", len(wear) == len(wall.data.polygons) and len(plain) == len(em.polygons) - len(wear), f"{len(wear)} wear / {len(plain)} plain / {len(em.polygons)} total")
check("template wall: shell + rim are plain (no face on slot 1 faces the channel side)", not any(p.normal.y < -0.99 for p in plain))
ev.to_mesh_clear()

# 3 -------------------------------------------------------------------------------------------------
f1, w1 = copy_obj(floor, "SCR_floor"), copy_obj(wall, "SCR_wall")
code, out = run(["--floor", "SCR_floor", "--wall", "SCR_wall", "--channel-ref", "SCR_floor", "--cut", "SCR_wall=0.3", "--check-only"])
check("scratch floor + wall pass the UV check (--check-only)", code == 0, out.strip().splitlines()[-1] if out.strip() else "")
code, out = run(["--floor", "SCR_floor", "--wall", "SCR_wall", "--channel-ref", "SCR_floor", "--cut", "SCR_wall=0.3"])
check("apply on scratch objects returns 0", code == 0, out.strip().splitlines()[-1] if out.strip() else "")
check("scratch wall: slots [wear, plain], Solidify added (offset -1, material_offset 1 / rim 1), rr_wear_cut 0.3, smooth",
      [s.material.name for s in w1.material_slots] == [A.MAT_WEAR, A.MAT] and w1.modifiers[0].type == "SOLIDIFY" and w1.modifiers[0].offset == -1.0
      and w1.modifiers[0].material_offset == 1 and w1.modifiers[0].material_offset_rim == 1 and abs(w1["rr_wear_cut"] - 0.3) < 1e-9 and all(p.use_smooth for p in w1.data.polygons))
check("scratch floor: slot [plain]", [s.material.name for s in f1.material_slots] == [A.MAT])
check("no .001 material appeared", not [m.name for m in bpy.data.materials if m.name[-4:-3] == "." and m.name[-3:].isdigit()])

# 4 -------------------------------------------------------------------------------------------------
def uv_edit(o, fn):
    uvl = o.data.uv_layers["UVMap"]
    for d in uvl.data:
        d.uv = fn(d.uv[0], d.uv[1])


cases = []
b = copy_obj(floor, "BAD_floor_uv_swapped")
uv_edit(b, lambda u, v: (v, u))
cases.append(("floor with U and V swapped (grain across the ramp)", ["--floor", b.name]))
b = copy_obj(floor, "BAD_floor_scale")
uv_edit(b, lambda u, v: (u * 2, v * 2))
cases.append(("floor with the wrong texel scale (8 in per UV unit)", ["--floor", b.name]))
b = copy_obj(wall, "BAD_wall_v_zero")
uv_edit(b, lambda u, v: (u, v + 3.0 / 16))
cases.append(("wall whose V is 3 in off the floor top", ["--wall", b.name]))
b = copy_obj(wall, "BAD_wall_uv_swapped")
uv_edit(b, lambda u, v: (v, u))
cases.append(("wall with U and V swapped", ["--wall", b.name]))
b = copy_obj(wall, "BAD_wall_flipped")
b.data.flip_normals()
cases.append(("wall with the normals pointing away from the channel (--channel-ref)", ["--wall", b.name, "--channel-ref", "KIT_floor_strip"]))
b = copy_obj(wall, "BAD_wall_nouv")
b.data.uv_layers.remove(b.data.uv_layers["UVMap"])
cases.append(("wall without a UVMap layer", ["--wall", b.name]))
for label, argv in cases:
    name = argv[1]
    before = [s.material.name if s.material else None for s in bpy.data.objects[name].material_slots]
    code, out = run(argv)
    after = [s.material.name if s.material else None for s in bpy.data.objects[name].material_slots]
    msg = [l for l in out.splitlines() if l.strip().startswith("- ") or l.startswith("REFUSED")]
    check(f"REFUSES {label}", code == 2 and before == after, msg[0].strip()[:200] if msg else out[-200:])

# --uv-layer: a copy of the scratch floor whose grain lives on a layer named KitGrainTest (its UVMap scrambled): the check must pass on the
# named layer, and the kit materials must then read that layer (UV Map + Tangent nodes); restored to UVMap afterwards.
b = copy_obj(floor, "UVL_floor")
gl = b.data.uv_layers.new(name="KitGrainTest")
src = b.data.uv_layers["UVMap"]
for i in range(len(b.data.loops)):
    gl.data[i].uv = src.data[i].uv
    src.data[i].uv = (src.data[i].uv[1] * 0.3, src.data[i].uv[0] * 2.0)
code, out = run(["--floor", b.name, "--uv-layer", "KitGrainTest"])
import bs_apply_look as _bs  # noqa: E402
nodes = [n for m in (bpy.data.materials[_bs.MAT], bpy.data.materials[_bs.MAT_WEAR]) for n in m.node_tree.nodes
         if n.bl_idname == "ShaderNodeUVMap" or (n.bl_idname == "ShaderNodeTangent" and n.direction_type == "UV_MAP")]
check("--uv-layer: the check passes on the named layer and the kit materials read it", code == 0 and nodes and all(n.uv_map == "KitGrainTest" for n in nodes),
      f"exit {code}, {len(nodes)} UV/Tangent nodes -> {sorted({n.uv_map for n in nodes})}")
_bs.set_uv_layer("UVMap")
for m in (bpy.data.materials[_bs.MAT], bpy.data.materials[_bs.MAT_WEAR]):
    _bs.retarget_uv(m, "UVMap")

print(f"\n[bs_selftest] {sum(RES)} / {len(RES)} passed")
if not all(RES):
    sys.exit(1)
