"""Apply the brushed-steel look to a table's sheet-metal parts (headless Blender; table-agnostic).

    Blender -b <part.blend> --python bs_apply_look.py -- [--floor A,B] [--plain C] [--wall D,E] [--coll NAME:ROLE ...]
                                                          [--cut NAME=0.45 ...] [--travel auto|x,y,z] [--channel-ref OBJ]
                                                          [--gauge 0.06] [--update] [--replace OLDMATERIAL ...] [--uv-layer NAME] [--check-only] [--save]

  --uv-layer NAME  the UV layer that carries the kit convention (default `UVMap`). On a VLM table `UVMap` is the bake unwrap: keep the grain on its own
                   layer (TC: `TCGrain`); the checks then measure that layer and the kit materials' UV Map + Tangent nodes are pointed at it
                   (`retarget_uv`, recorded as the material's `kit_uv_layer`). One layer name per table: the materials are shared.

  Roles (one per object; objects by name, or a whole collection with --coll NAME:ROLE):
    floor | plain   slot 0 = `Kit Stainless brushed` on every face (floors, flaps, tabs, wall rims that are separate parts, wall outsides).
    wall            slot 0 = `Kit Stainless brushed wear` on the CHANNEL-SIDE faces, slot 1 = `Kit Stainless brushed`; Solidify material_offset 1 +
                    rim 1 (an existing Solidify is reused, else one is added: --gauge in, offset -1 = thickens AWAY from the channel, so the face
                    normals must point INTO the channel); wall faces set smooth (flat wall segments + anisotropy = a panel seam per segment);
                    custom property `rr_wear_cut` from --cut (0 = full wear .. 1 = none; kept if already set, else 0.0).

  WHAT IT DOES NOT DO: it does not generate UVs. The look needs the kit's UV convention (look.json "uv_convention"): layer `UVMap`, 16 in per UV unit,
  U along the ball's travel, floor V across, WALL V = inches ABOVE THE FLOOR TOP / 16. For a layout see TB's tb_rr_model.wall_panel (walls) and
  floor_uv (floor). This script CHECKS the UVs of every target first and REFUSES (exit code 2, nothing changed) on:
    - no `UVMap` layer;  - U not along the travel (area-weighted MEDIAN angle > 10 deg; the travel is --travel x,y,z in world axes, or auto = the local
      principal direction of the part, which works on strips up to a few inches wide: wider parts need --travel; on a WALL auto only
      checks that U runs along the foot line, within 30 deg of horizontal, because V vertical already fixes the rest);
    - texel density not 16 in per UV unit in U and V (+-10 %);  - wall V not vertical (dP/dV within 10 deg of world +Z) or the wall's foot not at V ~ 0;
    - with --channel-ref OBJ (the floor): wall normals not pointing into the channel (a ray along the normal, tilted down, must reach that object) on >= 50 % of the area (a flipped wall scores ~0: floor ends and U-turns leave real walls at 75-100 %).
  Look first without --save (everything happens in memory and is reported); re-run with --save (backup to _backups/ next to the blend).
  Materials are appended from brushed-steel-look.blend only when missing, by exact name (never `.001`); an older kit_version needs --update;
  --replace OLD remaps another material (e.g. a table's earlier brushed steel) onto the kit's plain material first.
"""
import json
import math
import os
import shutil
import sys
import time

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
KIT_BLEND = os.path.join(HERE, "brushed-steel-look.blend")
LOOK = json.load(open(os.path.join(HERE, "look.json")))
TOL = LOOK["uv_convention"]["tolerances"]
MAT, MAT_WEAR = LOOK["materials"]["plain"], LOOK["materials"]["wear"]
IN_PER_UV = LOOK["uv_convention"]["uv_unit_in"]
KIT_VERSION = LOOK["version"]
UV_LAYER = "UVMap"   # --uv-layer NAME: the grain layer the materials read and the checks measure (a VLM table keeps `UVMap` for the bake unwrap)


class Refused(Exception):
    pass


def set_uv_layer(name):
    """--uv-layer: which UV layer carries the kit convention (default `UVMap`). Checks read it; the kit materials in the file are retargeted to it."""
    global UV_LAYER
    UV_LAYER = name


def retarget_uv(m, layer=None):
    """Point every UV Map node and every UV_MAP Tangent node of a kit material (incl. node groups) at `layer`. Idempotent; returns the nodes changed."""
    layer = layer or UV_LAYER
    n = 0
    seen = set()

    def walk(nt):
        nonlocal n
        if nt is None or nt.name in seen:
            return
        seen.add(nt.name)
        for x in nt.nodes:
            if x.bl_idname == "ShaderNodeUVMap" and x.uv_map != layer:
                x.uv_map = layer
                n += 1
            elif x.bl_idname == "ShaderNodeTangent" and x.direction_type == "UV_MAP" and x.uv_map != layer:
                x.uv_map = layer
                n += 1
            elif x.bl_idname == "ShaderNodeGroup":
                walk(x.node_tree)
    walk(m.node_tree)
    m["kit_uv_layer"] = layer
    return n


# ------------------------------------------------------------------------------------------------ args
def parse(argv):
    a = dict(roles={}, colls=[], cut={}, travel="auto", channel_ref=None, gauge=0.06, update=False, replace=[], check_only=False, save=False)
    it = iter(argv)
    for x in it:
        if x in ("--floor", "--plain", "--wall"):
            for n in next(it).split(","):
                if n:
                    a["roles"][n] = "wall" if x == "--wall" else "floor"
        elif x == "--coll":
            n, r = next(it).rsplit(":", 1)
            a["colls"].append((n, r))
        elif x == "--cut":
            n, v = next(it).rsplit("=", 1)
            a["cut"][n] = float(v)
        elif x == "--travel":
            a["travel"] = next(it)
        elif x == "--channel-ref":
            a["channel_ref"] = next(it)
        elif x == "--gauge":
            a["gauge"] = float(next(it))
        elif x == "--uv-layer":
            set_uv_layer(next(it))
        elif x == "--replace":
            a["replace"].append(next(it))
        elif x in ("--update", "--check-only", "--save"):
            a[x[2:].replace("-", "_")] = True
        else:
            raise SystemExit("unknown argument " + x + "\n" + __doc__)
    return a


def resolve(a):
    roles = {}
    for n, r in a["roles"].items():
        roles[n] = r
    for cn, r in a["colls"]:
        c = bpy.data.collections.get(cn)
        if c is None:
            raise Refused(f"collection '{cn}' not found")
        if r not in ("floor", "plain", "wall"):
            raise Refused(f"role '{r}' for collection '{cn}' is not floor / plain / wall")
        for o in c.all_objects:
            if o.type == "MESH":
                roles.setdefault(o.name, "wall" if r == "wall" else "floor")
    if not roles:
        raise Refused("no targets: give --floor / --plain / --wall names or --coll NAME:ROLE")
    out = []
    for n, r in roles.items():
        o = bpy.data.objects.get(n)
        if o is None or o.type != "MESH":
            raise Refused(f"object '{n}' is not a mesh object in this file")
        out.append((o, r))
    return out


# ------------------------------------------------------------------------------------------------ UV checks
def _np():
    import numpy as np
    return np


def uv_frames(o):
    """per triangle of the BASE mesh (no modifiers), world inches: area, dP/dU, dP/dV (inches per UV unit), centroid; plus the vertex V range."""
    np = _np()
    me = o.data
    uvl = me.uv_layers.get(UV_LAYER)
    if uvl is None:
        raise Refused(f"{o.name}: no UV layer named `{UV_LAYER}` (it has: {[u.name for u in me.uv_layers] or 'none'}); the material reads that name (--uv-layer)")
    me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    if nt == 0:
        raise Refused(f"{o.name}: no faces")
    co = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    mw = np.array(o.matrix_world)
    co = (co @ mw[:3, :3].T + mw[:3, 3]) * (bpy.context.scene.unit_settings.scale_length / 0.0254)
    uv = np.empty(len(me.loops) * 2, np.float64)
    uvl.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    tv = np.empty(nt * 3, np.int64)
    tl = np.empty(nt * 3, np.int64)
    me.loop_triangles.foreach_get("vertices", tv)
    me.loop_triangles.foreach_get("loops", tl)
    tv, tl = tv.reshape(-1, 3), tl.reshape(-1, 3)
    P = co[tv]
    T = uv[tl]
    e1, e2 = P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]
    d1, d2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    det = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    area = 0.5 * np.linalg.norm(np.cross(e1, e2), axis=1)
    ok = (np.abs(det) > 1e-12) & (area > 1e-9)
    det_s = np.where(ok, det, 1.0)[:, None]
    dpdu = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / det_s
    dpdv = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) / det_s
    cen = P.mean(axis=1)
    return dict(area=area[ok], dpdu=dpdu[ok], dpdv=dpdv[ok], cen=cen[ok], vmin=float(uv[:, 1].min()), vmax=float(uv[:, 1].max()), n_bad=int((~ok).sum()), n=nt)


def wmedian(x, w):
    np = _np()
    i = np.argsort(x)
    c = np.cumsum(w[i])
    return float(x[i][np.searchsorted(c, 0.5 * c[-1])])


def local_axes(cen, area, radii=(1.5, 2.5, 4.0, 6.0, 8.0)):
    """per triangle: the principal direction of the centroids within the SMALLEST radius (inches) whose neighbourhood is elongated (std ratio >= 2),
    so a curve's own curvature biases it as little as possible; not good (False) where none of the radii gives an elongated neighbourhood."""
    np = _np()
    n = len(cen)
    ax = np.zeros((n, 3))
    good = np.zeros(n, bool)
    for s in range(0, n, 256):
        c = cen[s:s + 256]
        dist = np.linalg.norm(c[:, None, :] - cen[None, :, :], axis=2)
        for k in range(len(c)):
            for r in radii:
                q = cen[dist[k] <= r]
                if len(q) < 6:
                    continue
                q0 = q - q.mean(axis=0)
                w, v = np.linalg.eigh(q0.T @ q0)
                if w[2] > 4.0 * max(w[1], 1e-12):
                    ax[s + k], good[s + k] = v[:, 2], True
                    break
    return ax, good


def check_uv(o, role, travel, problems):
    np = _np()
    f = uv_frames(o)
    tag = f"{o.name} (role {role})"
    A = f["area"]
    if len(A) == 0 or A.sum() <= 0:
        problems.append(f"{tag}: every triangle has a degenerate UV mapping")
        return {}
    info = dict(tris=f["n"], degenerate=f["n_bad"])
    if f["n_bad"] > 0.2 * f["n"]:
        problems.append(f"{tag}: {f['n_bad']} of {f['n']} triangles have a degenerate UV mapping (zero-area UVs); unwrap it")
    lu, lv = np.linalg.norm(f["dpdu"], axis=1), np.linalg.norm(f["dpdv"], axis=1)
    mu, mv = wmedian(lu, A), wmedian(lv, A)
    info.update(texel_in_per_uv_u=round(mu, 2), texel_in_per_uv_v=round(mv, 2))
    for nm, m in (("U", mu), ("V", mv)):
        if abs(m / IN_PER_UV - 1) > TOL["texel_density_tol"]:
            problems.append(f"{tag}: texel density along {nm} is {m:.2f} in per UV unit (the kit wants {IN_PER_UV:g} +-{TOL['texel_density_tol']:.0%}): the grain / wear height would be "
                            f"{'coarser' if m > IN_PER_UV else 'finer'} than approved. Scale the UVs so 1 UV unit = {IN_PER_UV:g} in")
    # U along the travel.  Floor: against the part's local principal direction (auto) or --travel.  Wall: V is vertical (checked below), so the iso-U lines
    # are vertical and U runs along the foot line: U must be within 30 deg of horizontal (ramp slope), whatever the plan curve (a 0.5 in hairpin arc has no
    # usable principal direction).
    if role == "wall" and travel == "auto":
        u = f["dpdu"] / np.maximum(lu, 1e-12)[:, None]
        ang = np.degrees(np.arcsin(np.clip(np.abs(u[:, 2]), 0, 1)))
        ang_u = float((ang * A).sum() / A.sum())
        info["u_vs_horizontal_deg"] = round(ang_u, 2)
        if ang_u > 30.0:
            problems.append(f"{tag}: wall U climbs {ang_u:.0f} deg out of the horizontal (limit 30): U must run ALONG the foot line (developed length / 16) and V up the wall")
        ang_u = None
    elif travel == "auto":
        axes, good = local_axes(f["cen"], A)
        if A[good].sum() < 0.5 * A.sum():
            problems.append(f"{tag}: cannot find the travel direction automatically (the part is wider than a few inches or not strip-like); pass --travel x,y,z (world axes)")
            ang_u = None
        else:
            u = f["dpdu"][good] / np.maximum(lu[good], 1e-12)[:, None]
            ang = np.degrees(np.arccos(np.clip(np.abs((u * axes[good]).sum(axis=1)), 0, 1)))
            ang_u = wmedian(ang, A[good])
            info["u_vs_travel_mean_deg"] = round(float((ang * A[good]).sum() / A[good].sum()), 2)
            info["share_over_25deg"] = round(float(A[good][ang > 25].sum() / A[good].sum()), 3)
    else:
        t = np.array([float(x) for x in travel.split(",")])
        t /= np.linalg.norm(t)
        u = f["dpdu"] / np.maximum(lu, 1e-12)[:, None]
        ang = np.degrees(np.arccos(np.clip(np.abs(u @ t), 0, 1)))
        ang_u = wmedian(ang, A)
        info["u_vs_travel_mean_deg"] = round(float((ang * A).sum() / A.sum()), 2)
        info["share_over_25deg"] = round(float(A[ang > 25].sum() / A.sum()), 3)
    if ang_u is not None:
        info["u_vs_travel_deg"] = round(ang_u, 2)
        if ang_u > TOL["travel_angle_deg"]:
            problems.append(f"{tag}: U runs {ang_u:.1f} deg off the travel direction (area-weighted median; limit {TOL['travel_angle_deg']:g}): the grain would run across / diagonal to the ramp. "
                            f"U must be the inches along the ball's travel / 16")
    if role == "wall":
        v = f["dpdv"] / np.maximum(lv, 1e-12)[:, None]
        z = v[:, 2]
        angz = np.degrees(np.arccos(np.clip(z, -1, 1)))
        mz = float((angz * A).sum() / A.sum())
        info["v_vs_world_up_deg"] = round(mz, 2)
        if mz > TOL["wall_up_vs_world_z_deg"]:
            problems.append(f"{tag}: wall V is {mz:.1f} deg off world up (limit {TOL['wall_up_vs_world_z_deg']:g}); "
                            + ("V runs DOWNWARD: " if float((z * A).sum()) < 0 else "") +
                            "wall V must be the height ABOVE THE FLOOR TOP (inches / 16), increasing upward")
        lo, hi = TOL["wall_foot_v_in"]
        vfoot = f["vmin"] * IN_PER_UV
        info["wall_min_v_in"] = round(vfoot, 3)
        if not (lo <= vfoot <= hi):
            problems.append(f"{tag}: the wall's lowest V is {vfoot:.2f} in; V must be the height above the FLOOR TOP, so the foot sits at about 0 (allowed {lo} .. {hi} in): "
                            "the wear line (ball-centre height 0.531 in) would land at the wrong height")
    return info


def check_channel(wall, ref, problems, length=4.0):
    """normals into the channel: from each (near-vertical) wall face centre a ray goes along the face normal, tilted 56 deg downwards; it must hit the
    reference floor object within `length` inches (the floor lies in front of a channel-side face and does not behind it).  >= 50 % of the area (a flipped wall scores ~0: floor ends and U-turns leave real walls at 75-100 %)."""
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    sk = 0.0254 / bpy.context.scene.unit_settings.scale_length
    rm = ref.data
    mr = ref.matrix_world
    bvh = BVHTree.FromPolygons([mr @ v.co for v in rm.vertices], [tuple(p.vertices) for p in rm.polygons])
    mw = wall.matrix_world
    nm = mw.to_3x3()
    good = tot = 0.0
    for p in wall.data.polygons:
        n = (nm @ p.normal).normalized()
        if abs(n.z) > 0.5:
            continue
        c = mw @ p.center
        d = (Vector((n.x, n.y, 0.0)).normalized() + Vector((0, 0, -1.5))).normalized()
        hit = bvh.ray_cast(c + n * (0.002 * sk / 0.0254 * 0.0254), d, length * sk)
        tot += p.area
        if hit[0] is not None:
            good += p.area
    share = good / tot if tot else 0.0
    if share < 0.5:
        problems.append(f"{wall.name}: only {share:.0%} of the wall's area faces '{ref.name}' (the channel floor): the normals point away from the channel, so Solidify offset -1 would put the wear "
                        "material on the OUTSIDE. Flip the wall's normals (they must point into the channel)")
    return round(share, 3)


# ------------------------------------------------------------------------------------------------ materials
def ensure_materials(update):
    for name in (MAT, MAT_WEAR):
        m = bpy.data.materials.get(name)
        if m is not None and m.library is None:
            if m.get("kit_version", 0) >= KIT_VERSION:
                continue
            if not update:
                raise Refused(f"material '{name}' is in the file with kit_version {m.get('kit_version', 'none')} < {KIT_VERSION}: re-run with --update to replace it in place")
        before = set(bpy.data.materials)
        with bpy.data.libraries.load(KIT_BLEND, link=False) as (src, dst):
            if name not in src.materials:
                raise Refused(f"kit blend {KIT_BLEND} has no material '{name}'")
            dst.materials = [name]
        new = [x for x in bpy.data.materials if x not in before][0]
        if m is not None:
            m.user_remap(new)
            bpy.data.materials.remove(m)
        new.name = name
        assert new.name == name, ("append landed as " + new.name)
    for name in (MAT, MAT_WEAR):
        retarget_uv(bpy.data.materials[name])
    return bpy.data.materials[MAT], bpy.data.materials[MAT_WEAR]


def set_smooth(me):
    try:
        me.shade_smooth()
    except Exception:
        for p in me.polygons:
            p.use_smooth = True


def check_slots(o, role, problems):
    """a floor / plain part may use one material (replaced), a wall two (wear + plain, replaced); anything more is not a plain sheet part."""
    used = {p.material_index for p in o.data.polygons}
    mats = {s.material for i, s in enumerate(o.material_slots) if i in used and s.material}
    if len(mats) > (2 if role == "wall" else 1):
        problems.append(f"{o.name}: faces use {len(mats)} materials ({sorted(m.name for m in mats)}); this script handles single-material sheet parts (a wall: wear + plain): split the part or give it one role")


def apply_obj(o, role, plain, wear, cut, gauge):
    me = o.data
    for p in me.polygons:
        p.material_index = 0
    me.materials.clear()
    if role == "wall":
        me.materials.append(wear)
        me.materials.append(plain)
        set_smooth(me)
        sol = next((m for m in o.modifiers if m.type == "SOLIDIFY"), None)
        if sol is None:
            sol = o.modifiers.new("Solidify", "SOLIDIFY")
            sol.thickness = gauge * 0.0254 / bpy.context.scene.unit_settings.scale_length
            sol.offset = -1.0
            added = True
        else:
            added = False
        sol.use_rim, sol.material_offset, sol.material_offset_rim = True, 1, 1
        if "rr_wear_cut" not in o.keys():
            o["rr_wear_cut"] = 0.0
        if cut is not None:
            o["rr_wear_cut"] = float(cut)
        o["rr_kind"] = "wall"
        return dict(slots=[wear.name, plain.name], solidify="added" if added else "kept (material_offset 1, rim 1)", rr_wear_cut=o["rr_wear_cut"])
    me.materials.append(plain)
    return dict(slots=[plain.name])


def evaluated_wear_faces(o):
    dg = bpy.context.evaluated_depsgraph_get()
    e = o.evaluated_get(dg)
    em = e.to_mesh()
    n0 = sum(1 for p in em.polygons if p.material_index == 0)
    n = len(em.polygons)
    e.to_mesh_clear()
    return n0, n


def main(argv):
    a = parse(argv)
    targets = resolve(a)
    problems, infos = [], {}
    ref = None
    if a["channel_ref"]:
        ref = bpy.data.objects.get(a["channel_ref"])
        if ref is None:
            raise Refused(f"--channel-ref '{a['channel_ref']}' not found")
    for o, role in targets:
        infos[o.name] = check_uv(o, role, a["travel"], problems)
        check_slots(o, role, problems)
        if role == "wall" and ref is not None:
            infos[o.name]["normals_into_channel"] = check_channel(o, ref, problems)
    for o, role in targets:
        print(f"[bs_apply_look] UV check {o.name} ({role}): {json.dumps(infos[o.name])}")
    if problems:
        print("\n[bs_apply_look] REFUSED: the UVs / normals do not follow the kit's convention; NOTHING WAS CHANGED.")
        for p in problems:
            print("  - " + p)
        print("  This script does not generate UVs: lay them out per look.json 'uv_convention' (TB: tb_rr_model.wall_panel / floor_uv), then re-run.")
        return 2
    if a["check_only"]:
        print("[bs_apply_look] --check-only: UVs follow the kit's convention.")
        return 0
    plain, wear = ensure_materials(a["update"])
    for old in a["replace"]:
        m = bpy.data.materials.get(old)
        if m is None:
            print(f"[bs_apply_look] --replace: '{old}' not in this file (skipped)")
        else:
            m.user_remap(plain)
    for o, role in targets:
        res = apply_obj(o, role, plain, wear, a["cut"].get(o.name), a["gauge"])
        extra = ""
        if role == "wall":
            n0, n = evaluated_wear_faces(o)
            extra = f" evaluated: {n0} of {n} faces on the wear slot (the channel side)"
        print(f"[bs_apply_look] {o.name} ({role}): {json.dumps(res)}{extra}")
    if a["save"]:
        path = bpy.data.filepath
        if not path:
            raise Refused("the file has no path to save to")
        bk = os.path.join(os.path.dirname(path), "_backups")
        os.makedirs(bk, exist_ok=True)
        dst = os.path.join(bk, os.path.basename(path).replace(".blend", "") + ".pre-steel-" + time.strftime("%Y%m%d-%H%M%S") + ".blend")
        shutil.copy2(path, dst)
        bpy.ops.wm.save_mainfile()
        print("[bs_apply_look] saved", path, "(backup", dst + ")")
    else:
        print("[bs_apply_look] looked only (no --save): nothing written")
    return 0


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    try:
        code = main(argv)
    except Refused as ex:
        print("\n[bs_apply_look] REFUSED:", ex, "\nNOTHING WAS CHANGED.")
        code = 2
    sys.stdout.flush()
    if code:
        sys.exit(code)
