"""Pre-bake UV-unwrap inventory, READ-ONLY (never saves). G07 (recipe vpx-conversion.md 10.1); generalised from TableC
`tc_uv_inventory.py` (the author 2026-10-04) for TableF 2026-10-10. Table-agnostic.

    cd ~/pinball/pinball-rebuild/tools/vlm
    ./vlm_locked_run.sh --wait <P>/blender/scripts/<t>_table.json vlm_uv_inventory.py -- --out <P>/blender/uv/inventory_raw.json [opts]
    (or:  blender -b <table>-VLM.blend --python vlm_uv_inventory.py -- [<table.json>] --out inventory_raw.json)

Options: --root VLM.Bake  --camera "VPX Camera"  --playfield Playfield  --max-uv-tris 200000 (objects above it get no UV analysis)
         --only A,B (names)

One record per object under the bake root (recursive): every collection it sits in, VLM flags (use_bake, bake_to, bake_mask,
is_movable, hide_from_others, indirect_only, no_mesh_optimization, bake size, vpx_object), modifiers, base / export / render triangle
counts, world bbox in CANVAS inches (x right, y toward the player = -blender y, z up), surface area, edge-length stats (a wire ramp
imported as a kinked tube shows a long p95 edge: re-tessellate first, G25), distance + off-axis angle to the bake camera, materials
with clear / transmissive flags and whether any material reads the UV implicitly (image / UV Map / Texture Coordinate nodes: then a
re-unwrap needs the texture-UV stash first), the UV layers (and which is render-active), and the state of `UVMap` today: islands,
overlap, range, anisotropy, texel-density spread, seam placement vs the bake camera.  Insert-kit helpers (bake_to set) get a light
record: they export nothing.  vlm_uv_plan.py turns this into uv_plan.json + UNWRAP-PLAN.md.
"""
import json
import math
import os
import sys

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vlm_common as C  # noqa: E402  (uv_arrays, uv_stats, W)

IN = 0.0254
W = C.W


def arg(name, default=None, flag=False):
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if flag:
        return name in a
    return a[a.index(name) + 1] if name in a else default


# ---------------------------------------------------------------- materials: clear / transmissive + implicit UV readers
_CLEAR_NODES = {"BSDF_TRANSPARENT", "BSDF_GLASS", "BSDF_REFRACTION", "BSDF_TRANSLUCENT"}


def _tree_flags(tree, seen, out, uvuse):
    """out: clear-ish node flags; uvuse: how the material reads a UV layer. IMAGE_IMPLICIT:<img> = an image node whose Vector is
    unlinked (reads the render-ACTIVE layer), TEXCOORD_UV = a Texture Coordinate UV output that is used, UVMAPNODE:<layer> = a UV Map
    node that is used, ATTR:<name> = an Attribute node, IMAGE_LINKED:<img> = image with a linked Vector (not implicit)."""
    if tree is None or tree.name in seen:
        return
    seen.add(tree.name)
    for n in tree.nodes:
        if n.type in _CLEAR_NODES:
            out.add(n.type)
        elif n.type == "BSDF_PRINCIPLED":
            s = n.inputs.get("Transmission Weight")
            if s is not None and (s.is_linked or s.default_value > 0.05):
                out.add("PRINCIPLED_TRANSMISSION")
            a = n.inputs.get("Alpha")
            if a is not None and (a.is_linked or a.default_value < 0.99):
                out.add("ALPHA")
        elif n.type == "GROUP":
            _tree_flags(n.node_tree, seen, out, uvuse)
        elif n.type == "TEX_IMAGE":
            vec = n.inputs.get("Vector")
            uvuse.add(("IMAGE_LINKED:" if vec is not None and vec.is_linked else "IMAGE_IMPLICIT:") + (n.image.name if n.image else "none"))
        elif n.type == "UVMAP":
            if any(o.is_linked for o in n.outputs):
                uvuse.add("UVMAPNODE:" + (n.uv_map or ""))
        elif n.type == "TEX_COORD":
            if n.outputs.get("UV") is not None and n.outputs["UV"].is_linked:
                uvuse.add("TEXCOORD_UV")
        elif n.type == "ATTRIBUTE":
            uvuse.add("ATTR:" + (n.attribute_name or ""))


def mat_flags(m):
    out, uvuse = set(), set()
    tree = getattr(m, "node_tree", None) if m is not None else None     # Material.use_nodes is unreliable in 5.2
    if tree:
        _tree_flags(tree, set(), out, uvuse)
    return sorted(out), sorted(uvuse)


# ---------------------------------------------------------------- UV analysis
def uv_report(me, layer_name, cam, wm):
    """Islands / overlap / anisotropy / density / seam placement of one UV layer, geometry in world inches (blender y)."""
    uvl = me.uv_layers.get(layer_name)
    nl = len(me.loops)
    npoly = len(me.polygons)
    uv = np.zeros(nl * 2)
    uvl.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    lv = np.zeros(nl, dtype=np.int64)
    me.loops.foreach_get("vertex_index", lv)
    le = np.zeros(nl, dtype=np.int64)
    me.loops.foreach_get("edge_index", le)
    ls = np.zeros(npoly, dtype=np.int64)
    me.polygons.foreach_get("loop_start", ls)
    lt = np.zeros(npoly, dtype=np.int64)
    me.polygons.foreach_get("loop_total", lt)
    lf = np.repeat(np.arange(npoly), lt)
    nxt = np.arange(nl) + 1
    nxt[ls + lt - 1] = ls
    co = np.zeros(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    M = np.array(wm)
    pw = (co @ M[:3, :3].T + M[:3, 3]) / IN
    lo_first = lv <= lv[nxt]
    uv_lo = np.where(lo_first[:, None], uv, uv[nxt])
    uv_hi = np.where(lo_first[:, None], uv[nxt], uv)
    order = np.argsort(le, kind="stable")
    le_s = le[order]
    same = le_s[1:] == le_s[:-1]
    i0, i1 = order[:-1][same], order[1:][same]
    pair_eq = (np.abs(uv_lo[i0] - uv_lo[i1]).max(1) < 1e-5) & (np.abs(uv_hi[i0] - uv_hi[i1]).max(1) < 1e-5)
    parent = np.arange(npoly)

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for f0, f1 in zip(lf[i0[pair_eq]], lf[i1[pair_eq]]):
        r0, r1 = find(f0), find(f1)
        if r0 != r1:
            parent[r1] = r0
    n_isl = len({find(i) for i in range(npoly)})
    tris, pi, _ = C.uv_arrays(me, layer_name)
    lt_ = me.loop_triangles
    vi = np.zeros(len(lt_) * 3, dtype=np.int64)
    lt_.foreach_get("vertices", vi)
    p3 = pw[vi.reshape(-1, 3)]
    e1, e2 = p3[:, 1] - p3[:, 0], p3[:, 2] - p3[:, 0]
    area3 = 0.5 * np.linalg.norm(np.cross(e1, e2), axis=1)
    ok = area3 > 1e-9
    l1 = np.linalg.norm(e1, axis=1)
    x2 = (e1 * e2).sum(1) / np.maximum(l1, 1e-12)
    y2 = 2 * area3 / np.maximum(l1, 1e-12)
    d1, d2 = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        inv00, inv01, inv11 = 1 / l1, -x2 / (l1 * y2), 1 / y2
        J00 = d1[:, 0] * inv00
        J01 = d1[:, 0] * inv01 + d2[:, 0] * inv11
        J10 = d1[:, 1] * inv00
        J11 = d1[:, 1] * inv01 + d2[:, 1] * inv11
        det = np.abs(J00 * J11 - J01 * J10)
        fro = J00 ** 2 + J01 ** 2 + J10 ** 2 + J11 ** 2
        disc = np.sqrt(np.maximum(fro ** 2 - 4 * det ** 2, 0))
        s1 = np.sqrt((fro + disc) / 2)
        s2 = np.sqrt(np.maximum((fro - disc) / 2, 0))
        aniso = s1 / np.maximum(s2, 1e-12)
        dens = np.sqrt(det)                                          # uv units per inch (geometric mean)
    good = ok & np.isfinite(aniso) & np.isfinite(dens) & (dens > 1e-9)
    w = area3[good]
    out = {"layer": layer_name, "islands": int(n_isl)}
    st = C.uv_stats(tris, 512)
    out["degenerate_tris"] = st.get("degenerate_tris")
    if good.sum() == 0 or w.sum() <= 0:
        out["empty"] = True
        out["in_range"] = st.get("in_range")
        out["overlap"] = st.get("overlap", 0.0)
        return out
    la = np.log2(aniso[good])
    ld = np.log2(dens[good])
    mean_ld = float((ld * w).sum() / w.sum())
    out["aniso_mean"] = float(2 ** ((la * w).sum() / w.sum()))
    # a sheet may have any aspect (bake_width x bake_height): the anisotropy that the best aspect leaves (UV scaled (1, k))
    best = (out["aniso_mean"], 1.0)
    for k in 2.0 ** np.arange(-3, 3.01, 0.25):
        dk1, dk2 = d1 * np.array([1.0, k]), d2 * np.array([1.0, k])
        a0 = dk1[:, 0] * inv00; a1 = dk1[:, 0] * inv01 + dk2[:, 0] * inv11
        b0 = dk1[:, 1] * inv00; b1 = dk1[:, 1] * inv01 + dk2[:, 1] * inv11
        with np.errstate(all="ignore"):
            dt = np.abs(a0 * b1 - a1 * b0); fr = a0 ** 2 + a1 ** 2 + b0 ** 2 + b1 ** 2
            dc = np.sqrt(np.maximum(fr ** 2 - 4 * dt ** 2, 0))
            an_k = np.sqrt((fr + dc) / 2) / np.maximum(np.sqrt(np.maximum((fr - dc) / 2, 0)), 1e-12)
        ak = an_k[good]
        if np.isfinite(ak).all():
            v = float(2 ** ((np.log2(np.maximum(ak, 1.0)) * w).sum() / w.sum()))
            if v < best[0] - 1e-6:
                best = (v, float(k))
    out["aniso_best"], out["aspect_k"] = best                       # k = sheet height / width that gives aniso_best
    order_a = np.argsort(aniso[good])
    cw = np.cumsum(w[order_a]) / w.sum()
    out["aniso_p95"] = float(aniso[good][order_a][min(np.searchsorted(cw, 0.95), len(cw) - 1)])
    out["density_std_log2"] = float(math.sqrt(((ld - mean_ld) ** 2 * w).sum() / w.sum()))
    out["density_uv_per_in"] = float(2 ** mean_ld)
    out["u"], out["v"] = st["u"], st["v"]
    out["in_range"] = st["in_range"]
    out["uv_area"] = st["uv_area"]
    out["overlap"] = st.get("overlap", 0.0)
    seam_idx = np.where(~pair_eq)[0]
    if len(seam_idx):
        f0, f1 = lf[i0[seam_idx]], lf[i1[seam_idx]]
        pn = np.zeros(npoly * 3)
        me.polygons.foreach_get("normal", pn)
        pn = pn.reshape(-1, 3) @ M[:3, :3].T
        pn /= np.maximum(np.linalg.norm(pn, axis=1, keepdims=True), 1e-12)
        l0 = i0[seam_idx]
        va, vb = lv[l0], lv[nxt[l0]]
        mid = (pw[va] + pw[vb]) / 2
        ln = np.linalg.norm(pw[va] - pw[vb], axis=1)
        nav = pn[f0] + pn[f1]
        away = (nav * (cam[None, :] - mid)).sum(1) < 0
        under = nav[:, 2] < 0
        out["seam_edges"] = int(len(seam_idx))
        out["seam_len_in"] = float(ln.sum())
        out["seam_hidden_frac"] = float(ln[away].sum() / max(ln.sum(), 1e-12))
        out["seam_underside_frac"] = float(ln[under].sum() / max(ln.sum(), 1e-12))
    else:
        out["seam_edges"] = 0
        out["seam_len_in"] = 0.0
    return out


# ---------------------------------------------------------------- evaluated meshes (modifier stacks) on a temp scene
class Temp:
    def __init__(self):
        self.sc = bpy.data.scenes.new("vlm_uvinv")
        self.vl = self.sc.view_layers[0]

    def evaluated(self, ob, mode):
        """mode 'render' = every show_render modifier; 'export' = VLM mesh baker rule (stop at first NoExp)."""
        dup = ob.copy()
        if ob.type == "MESH":
            dup.data = ob.data.copy()
        dup.parent = None
        dup.matrix_basis = W(ob)
        self.sc.collection.objects.link(dup)
        stop = False
        for md in dup.modifiers:
            if stop or not md.show_render:
                md.show_viewport = False
                continue
            if mode == "export" and "NoExp" in md.name:
                stop = True
                md.show_viewport = False
                continue
            md.show_viewport = True
        self.vl.update()
        dg = self.vl.depsgraph
        dg.update()
        ev = dup.evaluated_get(dg)
        me = bpy.data.meshes.new_from_object(ev, depsgraph=dg)
        res = (me, W(ob))
        self.sc.collection.objects.unlink(dup)
        data = dup.data if ob.type == "MESH" else None
        bpy.data.objects.remove(dup)
        if data is not None and data.users == 0:
            bpy.data.meshes.remove(data)
        return res

    def close(self):
        bpy.data.scenes.remove(self.sc)


def tri_count(me):
    me.calc_loop_triangles()
    return len(me.loop_triangles)


def world_stats(me, wm):
    n = len(me.vertices)
    if n == 0:
        return None
    co = np.zeros(n * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    M = np.array(wm)
    pw = (co @ M[:3, :3].T + M[:3, 3]) / IN
    me.calc_loop_triangles()
    lt = me.loop_triangles
    vi = np.zeros(len(lt) * 3, dtype=np.int64)
    lt.foreach_get("vertices", vi)
    p3 = pw[vi.reshape(-1, 3)]
    area = 0.5 * np.linalg.norm(np.cross(p3[:, 1] - p3[:, 0], p3[:, 2] - p3[:, 0]), axis=1).sum() if len(vi) else 0.0
    ev = np.zeros(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    el = np.linalg.norm(pw[ev[:, 0]] - pw[ev[:, 1]], axis=1) if len(ev) else np.zeros(0)
    return pw, float(area), el


def collect_paths(root):
    """object name -> list of collection names (every collection under root that holds it, nearest-to-root first)."""
    res = {}

    def walk(col, path):
        for o in col.objects:
            res.setdefault(o.name, []).append(path + [col.name])
        for ch in col.children:
            walk(ch, path + [col.name])
    walk(root, [])
    return res


def main():
    root_name = arg("--root", "VLM.Bake")
    cam_name = arg("--camera", "VPX Camera")
    pf_name = arg("--playfield", "Playfield")
    max_uv = int(arg("--max-uv-tris", "200000"))
    only = set(arg("--only").split(",")) if arg("--only") else None
    out_path = arg("--out", os.path.join(os.path.dirname(os.path.abspath(bpy.data.filepath or ".")), "uv", "inventory_raw.json"))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    vb = bpy.data.collections[root_name]
    cam_o = bpy.data.objects[cam_name]
    cam_bl = np.array(W(cam_o).translation) / IN                       # blender-y world inches
    cam_canvas = np.array([cam_bl[0], -cam_bl[1], cam_bl[2]])
    paths = collect_paths(vb)
    objs = list(vb.all_objects)
    print("bake root", root_name, "objects", len(objs), flush=True)
    tmp = Temp()
    recs = []
    for n, o0 in enumerate(sorted(objs, key=lambda x: x.name), 1):
        o = o0
        if only and o.name not in only:
            continue
        vs = o.vlmSettings
        cp = paths.get(o.name, [[]])
        rec = {"name": o.name, "type": o.type,
               "collections": [p[-1] for p in cp],                      # the collection(s) holding it directly
               "collection_paths": ["/".join(p) for p in cp],
               "top_collection": cp[0][1] if len(cp[0]) > 1 else (cp[0][0] if cp[0] else None),   # child of the bake root
               "use_bake": bool(vs.use_bake), "bake_to": vs.bake_to.name if vs.bake_to else None,
               "bake_mask": vs.bake_mask.name if vs.bake_mask else None, "is_movable": bool(vs.is_movable),
               "hide_from_others": bool(vs.hide_from_others), "indirect_only": bool(vs.indirect_only),
               "no_mesh_optimization": bool(vs.no_mesh_optimization), "bake_w": vs.bake_width, "bake_h": vs.bake_height,
               "vpx_object": vs.vpx_object, "hide_render": bool(o.hide_render),
               "mods": [{"name": m.name, "type": m.type, "render": bool(m.show_render)} for m in o.modifiers],
               "mats": [s.material.name if s.material else None for s in o.material_slots],
               "parent": o.parent.name if o.parent else None}
        if rec["bake_to"]:
            rec["helper"] = True                                         # insert-kit helper: exports nothing
            if o.type == "MESH":
                rec["base_tris"] = tri_count(o.data)
            recs.append(rec)
            continue
        flags, uvuse = set(), set()
        for s in o.material_slots:
            f, u = mat_flags(s.material)
            flags.update(f)
            uvuse.update(u)
        rec["mat_clear_flags"] = sorted(flags)
        rec["mat_uv_readers"] = sorted(uvuse)
        me = o.data if o.type == "MESH" else None
        if me is not None:
            rec["base_tris"] = tri_count(me)
            rec["verts"] = len(me.vertices)
            rec["faces"] = len(me.polygons)
            rec["uv_layers"] = [u.name for u in me.uv_layers]
            rec["uv_render_active"] = next((u.name for u in me.uv_layers if u.active_render), None)
            rec["data_users"] = me.users
            rec["mesh_name"] = me.name
        try:
            if o.type == "MESH" and not o.modifiers:
                ex_me, ev_me, wm = None, o.data, W(o)
            else:
                ex_me, wm = tmp.evaluated(o, "export")
                ev_me, _ = tmp.evaluated(o, "render")
                rec["export_tris"] = tri_count(ex_me)
                rec["render_tris"] = tri_count(ev_me)
        except Exception as e:  # noqa
            rec["eval_error"] = repr(e)
            recs.append(rec)
            continue
        if o.type == "MESH" and not o.modifiers:
            rec["export_tris"] = rec["render_tris"] = rec["base_tris"]
        base = ex_me if ex_me is not None else ev_me
        ws = world_stats(base, wm)
        if ws:
            pw, area, el = ws
            lo, hi = pw.min(0), pw.max(0)
            rec["bbox_in"] = {"min": [round(float(lo[0]), 3), round(float(-hi[1]), 3), round(float(lo[2]), 3)],
                              "max": [round(float(hi[0]), 3), round(float(-lo[1]), 3), round(float(hi[2]), 3)]}   # canvas y = -blender y
            cc = np.array([(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2])
            rec["center_in"] = [round(float(x), 2) for x in cc]
            rec["dims_in"] = [round(float(x), 3) for x in (hi - lo)]
            rec["area_in2"] = round(area, 3)
            if len(el):
                rec["edge_len_in"] = {"p50": round(float(np.percentile(el, 50)), 4), "p95": round(float(np.percentile(el, 95)), 4),
                                      "max": round(float(el.max()), 3)}
            d = cc - cam_canvas
            rec["cam_dist_in"] = round(float(np.linalg.norm(d)), 1)
            rec["cam_off_axis_deg"] = round(math.degrees(math.atan2(math.hypot(d[0], d[1]), -d[2])), 1)
        # existing UV on the BASE mesh (what use_bake would read; VLM keeps only a layer named exactly UVMap)
        if me is not None and rec["uv_layers"]:
            layer = "UVMap" if "UVMap" in rec["uv_layers"] else rec["uv_layers"][0]
            if rec["base_tris"] > max_uv:
                rec["uv"] = {"skipped": f"base_tris {rec['base_tris']} > {max_uv}", "layer": layer}
            else:
                try:
                    rec["uv"] = uv_report(me, layer, cam_bl, W(o))
                except Exception as e:  # noqa
                    rec["uv"] = {"error": repr(e)}
        for m in (ex_me, ev_me):
            if m is not None and m is not o.data:
                bpy.data.meshes.remove(m)
        recs.append(rec)
        if n % 50 == 0:
            print("..", n, o.name, flush=True)
    tmp.close()
    # playfield extent (canvas inches) for table-relative thresholds (top third / bottom third)
    pf = next((r for r in recs if r["name"] == pf_name and "bbox_in" in r), None)
    pf_y = [pf["bbox_in"]["min"][1], pf["bbox_in"]["max"][1]] if pf else None
    masks = {}
    for ob in bpy.data.objects:
        try:
            bm = ob.vlmSettings.bake_mask
        except Exception:
            continue
        if bm:
            masks[ob.name] = bm.name
    sc = bpy.context.scene
    meta = {"camera_in": [round(float(x), 2) for x in cam_canvas], "camera_rot_deg": [round(math.degrees(a), 2) for a in cam_o.rotation_euler],
            "playfield": pf_name, "playfield_y_in": pf_y,
            "padding": getattr(getattr(sc, "vlmSettings", None), "padding", None),
            "render_height": getattr(getattr(sc, "vlmSettings", None), "render_height", None),
            "tex_size": getattr(getattr(sc, "vlmSettings", None), "tex_size", None),
            "bake_masks_all_objects": masks, "blend": bpy.data.filepath, "root": root_name,
            "collections": {c.name: {"is_opaque": c.vlmSettings.is_opaque, "bake_mode": c.vlmSettings.bake_mode,
                                     "use_static_rendering": c.vlmSettings.use_static_rendering, "n": len(c.all_objects)} for c in vb.children}}
    json.dump({"meta": meta, "objects": recs}, open(out_path, "w"), indent=1)
    print("WROTE", out_path, len(recs), "objects (NOT saved: read-only)")


main()
