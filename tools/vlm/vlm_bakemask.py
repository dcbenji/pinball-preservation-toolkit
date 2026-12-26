"""Bake masks (VPW "layer separator") for clear bake objects: build, audit, material. Skill copy, canonical from 2026-10-06; sources
TableC/blender/scripts/tc_steel1_lib.py (farthest_layer_mask, audit_mask: the author 2026-10-06), tc_steel1_apply.py (transmissive),
tc_bake2k_p1_apply.py (layer_separator: TB method, the author 2026-10-03). Library only: the table's install script owns the collection,
the save and the order (camera fit FIRST: masks are built from the bake camera; recipes/vlm-bake/2-prebake.md D "Bake masks").

    import vlm_bakemask as BM
    mat = BM.layer_separator(bpy, "Layer Separator")
    me  = BM.farthest_layer_mask(bpy, owner, cam_pos, dg, f"BakeMask {owner.name}");  me.materials.append(mat)
    me2 = BM.back_faces_mask(bpy, owner, cam_pos, dg, name)   # closed thin shells where farthest_layer_mask leaves uncovered rays
   a   = BM.audit_mask(bpy, owner, mask_obj, cam_pos, dg, BM.transmissive)   # cover >= 0.95, in_front <= 0.05, spike_verts 0
cam_pos = vlm_common.W(scene.camera).translation (world metres). Masks live in an EXCLUDED collection; owner.vlmSettings.bake_mask = mask.
"""
import bmesh
import numpy as np
from mathutils.bvhtree import BVHTree

from vlm_common import IN, W

GAP = 0.01   # in, mask offset behind the owner along the camera ray


def transmissive(m):
    """Refractive clear: Glass / Refraction BSDF, or Principled transmission >= 0.9, at any node-group depth."""
    if not m or m.node_tree is None:
        return False
    seen = set()

    def walk(nt):
        if nt is None or nt.name in seen:
            return False
        seen.add(nt.name)
        for x in nt.nodes:
            if x.type in ("BSDF_GLASS", "BSDF_REFRACTION"):
                return True
            if x.type == "BSDF_PRINCIPLED":
                t = x.inputs.get("Transmission Weight")
                if t is not None and t.default_value >= 0.9:
                    return True
            if x.type == "GROUP" and walk(x.node_tree):
                return True
        return False
    return walk(m.node_tree)


def layer_separator(bpy, name="Layer Separator"):
    """Holdout for refraction rays only: Is Transmission Ray x (1 - Is Diffuse Ray) -> Holdout, else Transparent (a print's Translucent BSDF
    still passes GI from below; the VPW separator holds out every transmission ray)."""
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    lp = nt.nodes.new("ShaderNodeLightPath")
    notd = nt.nodes.new("ShaderNodeMath"); notd.operation = "SUBTRACT"; notd.inputs[0].default_value = 1.0
    fac = nt.nodes.new("ShaderNodeMath"); fac.operation = "MULTIPLY"
    tr = nt.nodes.new("ShaderNodeBsdfTransparent"); ho = nt.nodes.new("ShaderNodeHoldout")
    mx = nt.nodes.new("ShaderNodeMixShader"); out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(lp.outputs["Is Diffuse Ray"], notd.inputs[1])
    nt.links.new(lp.outputs["Is Transmission Ray"], fac.inputs[0]); nt.links.new(notd.outputs[0], fac.inputs[1])
    nt.links.new(fac.outputs[0], mx.inputs[0])
    nt.links.new(tr.outputs[0], mx.inputs[1]); nt.links.new(ho.outputs[0], mx.inputs[2])
    nt.links.new(mx.outputs[0], out.inputs["Surface"])
    m.diffuse_color = (1.0, 0.0, 1.0, 0.3)
    return m


def eval_world(bpy, o, dg):
    me = bpy.data.meshes.new_from_object(o.evaluated_get(dg), depsgraph=dg)
    me.transform(W(o))
    return me


def farthest_layer_mask(bpy, o, cam, dg, name):
    """Mask mesh (world metres): the owner's faces with no surface of its own behind them along the camera ray, pushed GAP further along it.
    Works for closed meshes, OPEN sheets and open two-layer plastics (the TB 'back faces + recalc normals' method needs a closed mesh)."""
    me = eval_world(bpy, o, dg)
    bm = bmesh.new()
    bm.from_mesh(me)
    bpy.data.meshes.remove(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7)
    bm.faces.ensure_lookup_table()
    own = BVHTree.FromBMesh(bm)
    eps = 1e-5
    drop = []
    for f in bm.faces:
        c = f.calc_center_median()
        d = (c - cam).normalized()
        if own.ray_cast(c + d * eps, d, 0.4 * IN)[0] is not None:
            drop.append(f)
    bmesh.ops.delete(bm, geom=drop, context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    for v in bm.verts:
        v.co += (v.co - cam).normalized() * (GAP * IN)
    out = bpy.data.meshes.new(name)
    bm.to_mesh(out)
    bm.free()
    return out


def back_faces_mask(bpy, o, cam, dg, name):
    """TB / TC method (tc_bake2k_p1_apply.build_masks) for a CLOSED owner (e.g. a Solidify shell): recalc normals outward, delete the faces
    that face the camera, push every remaining vertex GAP along its planes' normals (away from the owner). World metres. Use as the fallback
    when farthest_layer_mask leaves uncovered rays on a thin closed shell (Table F pApron: cover 0.887)."""
    from mathutils import Vector
    me = eval_world(bpy, o, dg)
    bm = bmesh.new()
    bm.from_mesh(me)
    bpy.data.meshes.remove(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.normal_update()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.normal.dot(f.calc_center_median() - cam) <= 0], context="FACES")
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    moves = []
    for v in bm.verts:
        planes = []
        for f in v.link_faces:
            if f.calc_area() > 0 and not any(f.normal.angle(q, 0) < 0.02 for q in planes):
                planes.append(f.normal.copy())
        moves.append(Vector(np.linalg.pinv(np.array(planes)) @ np.full(len(planes), GAP * IN)) if planes else Vector())
    for v, mv in zip(bm.verts, moves):
        v.co += mv
    out = bpy.data.meshes.new(name)
    bm.to_mesh(out)
    bm.free()
    return out


def audit_mask(bpy, o, mask, cam, dg, is_clear=transmissive, n=300):
    """Rays from the bake camera through the owner's camera-facing clear faces: cover = mask hit BEHIND the owner, in_front = mask hit first
    (inside-out mask), uncovered = no mask hit; spike_verts = mask vertices > 0.25 in outside the owner's box."""
    me = eval_world(bpy, o, dg)
    vs = [v.co.copy() for v in me.vertices]
    fs = [tuple(p.vertices) for p in me.polygons]
    tm = {i for i, s in enumerate(o.material_slots) if s.material and is_clear(s.material)}
    idx = [p.index for p in me.polygons if p.material_index in tm and p.normal.dot(p.center - cam) < 0 and p.area > 0]
    ar = np.array([me.polygons[i].area for i in idx])
    cen = [me.polygons[i].center.copy() for i in idx]
    bpy.data.meshes.remove(me)
    r = dict(clear_front_faces=len(idx))
    if not idx or mask is None:
        return r
    ob = BVHTree.FromPolygons(vs, fs)
    mv = [mask.matrix_world @ v.co for v in mask.data.vertices]
    mb = BVHTree.FromPolygons(mv, [tuple(p.vertices) for p in mask.data.polygons])
    pick = np.random.default_rng(1).choice(len(idx), size=min(n, len(idx)), p=ar / ar.sum())
    good = front = none = 0
    for k in pick:
        d = (cen[k] - cam).normalized()
        h = ob.ray_cast(cam, d, 10)
        if h[0] is None:
            continue
        hm = mb.ray_cast(cam, d, 10)
        if hm[0] is None:
            none += 1
        elif hm[3] < h[3] - 1e-5:
            front += 1
        else:
            good += 1
    tot = max(good + front + none, 1)
    V = np.array(vs)
    M = np.array(mv) if mv else np.zeros((0, 3))
    spikes = int(((M < V.min(0) - 0.25 * IN) | (M > V.max(0) + 0.25 * IN)).any(1).sum()) if len(M) else 0
    r.update(cover=round(good / tot, 3), in_front=round(front / tot, 3), uncovered=round(none / tot, 3), spike_verts=spikes,
             mask_faces=len(mask.data.polygons))
    return r
