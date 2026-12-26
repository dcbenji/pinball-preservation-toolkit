"""Selftest of the G07 UV tools on a SYNTHETIC scene (no table blend is opened or saved): a camera, a flat plastic plate with a textured
material + old planar UVMap, a box, a pre-unwrapped cylinder.  Runs vlm_uv_inventory (read-only), vlm_solid_unwrap.apply (stash +
unwrap + use_bake), vlm_uvcheck.run (PASS expected), vlm_uv_plan on the synthetic inventory, and a second apply (idempotent no-op).

    cd tools/vlm && ./vlm_locked_run.sh --wait <any table>.json vlm_uv_selftest.py          (or: blender -b --factory-startup --python vlm_uv_selftest.py)
Prints `SELFTEST PASS` or `SELFTEST FAIL ...` (exit code 1).
"""
import json
import math
import os
import runpy
import subprocess
import sys
import tempfile

import bmesh
import bpy
import addon_utils

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
IN = 0.0254
fails = []


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


try:
    addon_utils.enable("vpx_lightmapper", default_set=False)
except Exception as e:  # noqa
    print("addon enable:", e)
if not hasattr(bpy.types.Object, "vlmSettings"):
    print("SELFTEST SKIP: vpx_lightmapper add-on not available")
    sys.exit(0)

# ---- scene
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
root = bpy.data.collections.new("VLM.Bake")
bpy.context.scene.collection.children.link(root)
parts = bpy.data.collections.new("Parts")
root.children.link(parts)
cam = bpy.data.objects.new("VPX Camera", bpy.data.cameras.new("VPX Camera"))
cam.location = (0, -40 * IN, 30 * IN)
bpy.context.scene.collection.objects.link(cam)

img = bpy.data.images.new("selftest_img", 64, 64)
mat = bpy.data.materials.new("selftest_print")
mat.use_nodes = True
tex = mat.node_tree.nodes.new("ShaderNodeTexImage")
tex.image = img
mat.node_tree.links.new(tex.outputs["Color"], mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"])


def mk(name, bm, loc, material=None):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    parts.objects.link(ob)
    if material:
        ob.data.materials.append(material)
    return ob


# plate: 8 x 3 in outline with a notch, 0.06 in thick, a few interior vertices
bm = bmesh.new()
bmesh.ops.create_grid(bm, x_segments=8, y_segments=3, size=1.0)
for v in bm.verts:
    v.co.x *= 4 * IN
    v.co.y *= 1.5 * IN
bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.index == 5], context="FACES")      # a notch
ext = bmesh.ops.extrude_face_region(bm, geom=list(bm.faces))
bmesh.ops.translate(bm, vec=(0, 0, 0.06 * IN), verts=[g for g in ext["geom"] if isinstance(g, bmesh.types.BMVert)])
plate = mk("PL.Test", bm, (0, -10 * IN, 0.5 * IN), mat)
uvl = plate.data.uv_layers.new(name="UVMap")                                              # old planar UVs = the "texture mapping"
for lp in plate.data.loops:
    co = plate.data.vertices[lp.vertex_index].co
    uvl.data[lp.index].uv = (co.x / (8 * IN) + 0.5, co.y / (3 * IN) + 0.5)
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2 * IN)
box = mk("Box.Test", bm, (5 * IN, -20 * IN, 1 * IN))
bm = bmesh.new()
bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=0.4 * IN, radius2=0.4 * IN, depth=1.0 * IN)
cyl = mk("Cyl.Keep", bm, (-5 * IN, -20 * IN, 1 * IN))
bpy.context.view_layer.objects.active = cyl
bpy.ops.object.select_all(action="DESELECT")
cyl.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.uv.cube_project(cube_size=1.0)
bpy.ops.uv.pack_islands(margin=0.02)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.context.view_layer.update()
# the Playfield bbox for y_frac
bm = bmesh.new()
bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=10 * IN)
for v in bm.verts:
    v.co.y *= 2.0
pf = mk("Playfield", bm, (0, -22 * IN, 0))

tmp = tempfile.mkdtemp(prefix="vlm_uv_selftest_")
# ---- 1. inventory
sys.argv = ["x", "--", "--out", os.path.join(tmp, "inv.json")]
runpy.run_path(os.path.join(HERE, "vlm_uv_inventory.py"), run_name="__main__")
inv = json.load(open(os.path.join(tmp, "inv.json")))
byn = {r["name"]: r for r in inv["objects"]}
check(len(byn) == 4 and byn["PL.Test"]["mat_uv_readers"], "inventory: 4 objects, textured plate reports its implicit UV reader")
check(byn["PL.Test"]["uv"]["in_range"] and byn["Cyl.Keep"]["uv"]["islands"] >= 1, "inventory: UV state measured")
check(inv["meta"]["playfield_y_in"] is not None, "inventory: playfield y range found")

# ---- 2. plan from the synthetic inventory
rules = {"table": "Synthetic", "stash_layer": "TexUV", "playfield_object": "Playfield", "classes": [
    {"name": "A. plastics", "match": {"name_prefix": "PL."}, "action": "unwrap-solid", "tier": "A", "reason": "plastic", "stash": "auto"},
    {"name": "B. box", "match": {"names": ["Box.Test"]}, "action": "unwrap-solid", "tier": "B", "reason": "box"},
    {"name": "C. keep", "match": {"names": ["Cyl.Keep"]}, "action": "keep-uv-use-bake", "tier": "A", "reason": "uv passes"},
    {"name": "D. board", "match": {"names": ["Playfield"]}, "action": "keep-projected", "reason": "board"}]}
json.dump(rules, open(os.path.join(tmp, "rules.json"), "w"))
r = subprocess.run([sys.executable, os.path.join(HERE, "vlm_uv_plan.py"), "--inventory", os.path.join(tmp, "inv.json"), "--rules", os.path.join(tmp, "rules.json"),
                    "--out-json", os.path.join(tmp, "plan.json"), "--out-md", os.path.join(tmp, "plan.md")], capture_output=True, text=True)
print(r.stdout[-400:], r.stderr[-400:])
check(r.returncode == 0 and os.path.getsize(os.path.join(tmp, "plan.md")) > 500, "plan: json + md written")
plan = json.load(open(os.path.join(tmp, "plan.json")))
pl = {o["name"]: o for o in plan["objects"]}
check(pl["PL.Test"]["stash"] and not pl["Box.Test"]["stash"], "plan: stash only for the textured plate")

# ---- 3. apply (dry, in memory)
import vlm_solid_unwrap as S  # noqa: E402
import vlm_uvcheck as U  # noqa: E402
S.CFG["dens"] = 64.0
rep, changed = S.apply(plan)
check(changed, "apply: changed")
check(all(k in plate.data.uv_layers for k in ("UVMap", "TexUV")) and plate.data.uv_layers["TexUV"].active_render, "apply: old UVMap stashed as TexUV, render-active")
check(all(o.vlmSettings.use_bake and o.vlmSettings.bake_width > 0 for o in (plate, box, cyl)), "apply: use_bake ON + sizes")
print({k: (v.get("bake_size"), v.get("stats", {}).get("aniso"), v.get("stats", {}).get("islands")) for k, v in rep["objects"].items()})
for n in ("PL.Test", "Box.Test"):
    st = rep["objects"][n]["stats"]
    check(st["in_range"] and st["overlap"] <= 1.0 and st["aniso"] <= 2.0 and st["dstd"] <= 1.0, f"apply: {n} UV passes the targets ({st['islands']} islands, aniso {st['aniso']}, overlap {st['overlap']})")
check(rep["objects"]["PL.Test"]["islands"] if "islands" in rep["objects"]["PL.Test"] else True, "report ok")
# ---- 4. uvcheck
rows, fl = U.run(["PL.Test", "Box.Test", "Cyl.Keep"], "VLM.Bake", stash="TexUV", padding=1, png_dir=tmp)
for f in fl:
    print("   uvcheck:", f)
check(not [f for f in fl if f.startswith(("PL.Test", "Box.Test"))], "uvcheck: unwrapped parts PASS (gaps at the real sheet size)")
# ---- 5. idempotent
rep2, changed2 = S.apply(plan)
check(not changed2 and all(v.get("noop") or v.get("shared_mesh_with") for v in rep2["objects"].values()), "apply: second run is a no-op")

# ---- 6. rail tool (vlm_uv_rail): open-ended bent tube, capped regression, long planar n-gon is not a cap
import numpy as np  # noqa: E402
import vlm_uv_rail as R  # noqa: E402


def swept_tube(name, capped, r_in=0.08, rings_per_seg=16, strip=False):
    """8-vertex ring swept along a 10 in XY polyline with two 45 deg bends (mitred), optional end caps; returns (object, length_in)."""
    P = [np.array(v, float) for v in ((0, 0), (3, 0))]
    d1, d2 = np.array([1.0, 0.0]), np.array([math.cos(math.radians(45)), math.sin(math.radians(45))])
    P.append(P[-1] + d2 * 3.0)
    P.append(P[-1] + d1 * 4.0)
    segs = [(P[i], P[i + 1]) for i in range(3)]
    stations = []                                                      # (centre, tangent, mitre scale)
    for i, (a_, b_) in enumerate(segs):
        t = (b_ - a_) / np.linalg.norm(b_ - a_)
        for k in range(rings_per_seg):
            if i > 0 and k == 0:
                continue                                               # the corner ring is added below
            stations.append((a_ + (b_ - a_) * k / rings_per_seg, t, 1.0))
        if i + 1 < len(segs):
            t2 = (segs[i + 1][1] - segs[i + 1][0]) / np.linalg.norm(segs[i + 1][1] - segs[i + 1][0])
            tb = t + t2
            tb /= np.linalg.norm(tb)
            stations.append((b_, tb, 1.0 / float(tb @ t)))
    stations.append((segs[-1][1], t2, 1.0))
    length = sum(float(np.linalg.norm(b_ - a_)) for a_, b_ in segs)
    bm = bmesh.new()
    rings = []
    for c, t, ms in stations:
        e1 = np.array([0.0, 0.0, 1.0])
        e2 = np.array([-t[1], t[0], 0.0])
        ring = []
        for j in range(8):
            ang = 2 * math.pi * j / 8
            c3 = np.array([c[0], c[1], 0.0])
            q = c3 + r_in * (math.cos(ang) * e1 + math.sin(ang) * ms * e2)
            ring.append(bm.verts.new(tuple(q * IN)))
        rings.append(ring)
    for r0, r1 in zip(rings[:-1], rings[1:]):
        for j in range(8):
            bm.faces.new((r0[j], r1[j], r1[(j + 1) % 8], r0[(j + 1) % 8]))      # outward normals
    if capped:
        bm.faces.new(rings[0])
        bm.faces.new(rings[-1][::-1])
    if strip:                                                          # a 6 x 1 in planar octagon welded to the tube at one vertex
        v0 = rings[3][0]
        base = np.array(v0.co) / IN
        oct_ = [(0, 0), (1, -0.4), (3, -0.5), (5, -0.4), (6, 0), (5, 0.4), (3, 0.5), (1, 0.4)]
        vs = [bm.verts.new(tuple((base + np.array([ox, oy - 0.0, 0.0])) * IN)) for ox, oy in oct_]
        vs[0].co = v0.co
        bm.faces.new(vs)
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-7)
    ob = mk(name, bm, (0, -30 * IN, 0.2 * IN))
    return ob, length


camv = np.array(R.W(bpy.data.objects["VPX Camera"]).translation) / IN
RP = {"sheet_w": 2048, "density": 60.0, "margin": 8, "pin": True, "cam": camv, "debug": False, "zooms": [], "pow2": False}


def rail_run(ob):
    rep = R.unwrap_object(ob, RP)
    ob.data.calc_loop_triangles()
    rep["stats"] = R.stats(ob.data, R.W(ob), tuple(rep["sheet_px"]))
    try:
        R.uv_png(ob.data, os.path.join(tmp, ob.name + "_uv.png"), rep["sheet_px"], width=rep["sheet_px"][0])
    except Exception as e:  # noqa
        print("   uv_png:", e)
    return rep


def isl_ratio(ob, rep):
    uv = np.zeros(len(ob.data.loops) * 2)
    ob.data.uv_layers["UVMap"].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2) * np.array(rep["sheet_px"], float)
    length = float(np.ptp(uv[:, 0]))
    bins = np.linspace(uv[:, 0].min(), uv[:, 0].max() + 1e-9, 41)
    ib = np.digitize(uv[:, 0], bins)
    widths = [np.ptp(uv[ib == k, 1]) for k in range(1, 41) if (ib == k).sum() > 2]
    return length / max(float(np.median(widths)), 1e-9)                # strip width = median column height (the mitred bends bulge a few px)


# (a) open-ended bent tube
t_open, L = swept_tube("Rail.Open", capped=False)
rep_o = rail_run(t_open)
c0 = rep_o["components"][0]
print("   open tube:", {k: v for k, v in rep_o.items() if k not in ("components",)}, c0)
check(rep_o["fallback_faces"] == 0, "rail (a): open bent tube: fallback_faces == 0")
check(c0.get("virtual_caps") == 2, "rail (a): open bent tube: virtual_caps == 2")
check(rep_o["stats"]["islands"] == 1, f"rail (a): open bent tube: 1 island ({rep_o['stats']['islands']})")
check(rep_o["stats"]["aniso_mean"] <= 1.3, f"rail (a): aniso_mean {rep_o['stats']['aniso_mean']:.3f} <= 1.3")
want = L / (2 * math.pi * 0.08)
got = isl_ratio(t_open, rep_o)
check(abs(got - want) / want <= 0.10, f"rail (a): island long/short {got:.2f} within 10% of length/(2 pi r) = {want:.2f}")
# (b) capped regression
t_cap, _ = swept_tube("Rail.Capped", capped=True)
rep_c = rail_run(t_cap)
cc = rep_c["components"][0]
print("   capped tube:", {k: v for k, v in rep_c.items() if k not in ("components",)}, cc)
check(cc.get("virtual_caps") == 0 and cc.get("caps") == 2 and rep_c["fallback_faces"] == 0, "rail (b): capped tube: virtual_caps 0, 2 real caps, no fallback")
check(rep_c["stats"]["islands"] >= 1 and rep_c["stats"]["aniso_mean"] <= 1.3, "rail (b): capped tube unwraps (aniso <= 1.3)")
# (c) a long planar 8-gon strip welded to the tube is not a cap
t_strip, _ = swept_tube("Rail.Strip", capped=True, strip=True)
bmx = bmesh.new()
bmx.from_mesh(t_strip.data)
bmx.verts.ensure_lookup_table()
bmx.faces.ensure_lookup_table()
octs = [f for f in bmx.faces if len(f.verts) == 8 and max(np.ptp([v.co[i] for v in f.verts]) for i in range(3)) > 3 * IN]
caps8 = [f for f in bmx.faces if len(f.verts) == 8 and f not in octs]
Pw = {v.index: np.array(v.co) / IN for v in bmx.verts}
check(len(octs) == 1 and not R.is_cap(octs[0], Pw) and not R.is_cap(octs[0]) and not R.is_round_ngon(octs[0]), "rail (c): the 6 x 1 in planar 8-gon is not a cap / round n-gon")
check(len(caps8) == 2 and all(R.is_cap(f, Pw) for f in caps8), "rail (c): the tube's own end caps still are caps")
bmx.free()
rep_s = rail_run(t_strip)
cs = rep_s["components"]
print("   strip+tube:", {k: v for k, v in rep_s.items() if k not in ("components",)}, cs)
check(rep_s["fallback_faces"] == 0 and not any("unrecognised_end_faces" in c for c in cs), "rail (c): component with the strip n-gon is not sent to the fallback")

print("tmp:", tmp)
print("SELFTEST PASS" if not fails else "SELFTEST FAIL " + "; ".join(fails))
sys.exit(1 if fails else 0)
