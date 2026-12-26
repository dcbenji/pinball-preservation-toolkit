"""Sliver fix for flat use_bake faces (skill copy, canonical from 2026-10-06; source TableC/blender/scripts/tc_sliver_fix.py, the author
2026-10-05). Idempotent; a DRY RUN (in memory, nothing written) unless --save.

    $B -b <table>-VLM.blend --python vlm_sliver_fix.py -- [--survey] [--save] [--only NAME,NAME] [--report report.json]
                              [--sizes-config <table>_bake_sizes.json] [--height 1024]
    --save only under the table's save lock (TC: tc_sliver_fix_locked.sh = lock -> backup + apply --save -> unlock).

Why: a flat plastic (PL.05.Panel) showed thin pink lines in VPX with every light off (ladder/L1-MICRO.md problem 4). The flat top / bottom faces were
triangulated as FANS from a few outline vertices: ~100 triangles that are many texels long and under one texel thick. A bake rasterises such a triangle
only where a pixel centre falls inside it; the margin fill then copies the neighbouring texel (the pink routed-edge strip) along the whole sliver.

What it does, for every use_bake mesh (read -> fix -> verify, each step logged):
  1. SURVEY (always, before and after): per object, on the evaluated mesh the export sees, at the real-size sheet of the sizes config (vlm_bake_sizes.py, at --height):
       streak_px   UV triangles longer than 6 px and thinner than 1 px           <- the bleed (streak_flat = on the plate faces, streak_edge = routed-edge slot)
       flat_sliver triangles of the BASE mesh's flat regions thinner than 6 deg   <- the cause
       gap_px      smallest gap between two UV islands, border_px to the sheet edge; wanted: gap >= 2 * (padding + 1), border >= padding + 1.
  2. FIX: every planar region (edge-connected, coplanar, one material, UV-continuous) of >= 8 faces that has a triangle thinner than 6 deg and is wider
     than 0.12 in is re-triangulated: the outline (including holes), the bevel weights, the material and every UV layer's outline values are kept;
     graded interior points (edge length ~ nearest outline edge + 0.6 * distance, capped by 1.4 x the local half-width, 0.04..1 in) + a constrained Delaunay triangulation; the new points take
     their UVs from the old triangles (UVMap and the preserved texture layer alike, so the mapping is the old one). Objects with SUBSURF, vertex groups, shape keys, or attributes
     this does not know are left alone (logged).
  3. MARGIN: an object that was re-triangulated and whose UV gap is under the target has each UV island shrunk about its own centre (UVMap only,
     other layers untouched) until the gap at the NEW real-size sheet meets the target (the sheet grows by the same factor, so the texel density stays).
Re-run: a mesh carries `vlm_sliver_fix` (TC meshes: `tc_sliver_fix`, also honoured) = "<verts>:<faces>" after the fix and is skipped while it still matches; the margin test is a plain measurement.
"""
import json
import math
import os
import sys
import time

import bmesh
import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vlm_common as C  # noqa: E402
import vlm_bake_sizes as LMS  # noqa: E402
import vlm_sliver_lib as L  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
SAVE = "--save" in argv
SURVEY = "--survey" in argv


def opt(k, d=None):
    return argv[argv.index(k) + 1] if k in argv and argv.index(k) + 1 < len(argv) else d


ONLY = set(filter(None, (opt("--only", "") or "").split(",")))
REPORT = opt("--report", os.path.join(os.path.dirname(bpy.data.filepath), "sliver_report.json"))
SIZES = opt("--sizes-config")     # None = bake_sizes.example.json
HEIGHT = int(opt("--height", 1024))   # render height the sheets are measured at (TC: the 1k ladder rung)
MARK = "vlm_sliver_fix"
MARK_OLD = "tc_sliver_fix"
OK_ATTRS = {"position", "material_index", "sharp_face", "sharp_edge", "bevel_weight_edge", "crease_edge", "bevel_weight_vert", "crease_vert"}
SC = bpy.data.scenes["Scene"]
PAD = SC.vlmSettings.padding
GAP_WANT, BORDER_WANT = 2 * (PAD + 1), PAD + 1


def log(*a):
    print("[sliver]", *a, flush=True)


def bake_objects():
    out = []
    for o in sorted(bpy.data.objects, key=lambda x: x.name):
        if o.type == "MESH" and o.vlmSettings.use_bake and "UVMap" in o.data.uv_layers and (not ONLY or o.name in ONLY):
            out.append(o)
    return out


def sheets():
    """{object name: (W, H)} real-size sheets at the ladder's render height (the live file's own height is restored afterwards)."""
    old = SC.vlmSettings.render_height
    SC.vlmSettings.render_height = HEIGHT
    try:
        rows = LMS.real_sizes(apply=False, cfg_path=SIZES, names=ONLY or None, log=lambda m: None)
    finally:
        SC.vlmSettings.render_height = old
    return {r["obj"]: tuple(r["new"]) for r in rows}


def flat_slivers(me, uv_names):
    """Triangles of the planar regions (>= FIX_MIN_FACES faces) of the base mesh thinner than FIX_ANGLE_DEG: (n_bad, n_tris_in_flat_regions, min angle)."""
    bm = bmesh.new()
    bm.from_mesh(me)
    uvs = [bm.loops.layers.uv[n] for n in uv_names]
    regs = [r for r in L.planar_regions(bm, uvs) if len(r) >= L.FIX_MIN_FACES]
    bad = tot = 0
    mn = 180.0
    normals = [tuple(L.region_info(r)[0]) for r in regs if L.region_info(r)[0] is not None]
    tri_face = {}
    for lt in bm.calc_loop_triangles():
        tri_face.setdefault(lt[0].face, []).append(lt)
    for r in regs:
        for f in r:
            for lt in tri_face.get(f, []):
                p = np.array([list(l.vert.co) for l in lt])
                ang, _, _, area = L._shape(p[None, 0], p[None, 1], p[None, 2])
                if area[0] < 1e-14:
                    continue
                tot += 1
                mn = min(mn, float(ang[0]))
                bad += ang[0] < L.FIX_ANGLE_DEG
    bm.free()
    return int(bad), int(tot), round(mn, 2), normals


def measure(o, sheet, dg):
    em = L.eval_mesh(o, dg)
    edge = {i for i, m in enumerate(o.data.materials) if m and "edge" in m.name.lower()}
    fb, ft, fm, fn = flat_slivers(o.data, list(o.data.uv_layers.keys()))
    q = L.tri_quality(em, sheet, edge_slots=edge, flat_normals=fn)
    gap, border, nisl = L.uv_gaps(em, sheet) if sheet else (None, None, None)
    o.evaluated_get(dg).to_mesh_clear()
    return dict(tris=q["tris"], streak_px=q["streak_px"], streak_edge=q["streak_edge"], streak_flat=q["streak_flat"], flat_sliver=fb, flat_tris=ft, flat_min_angle=fm,
                gap_px=None if gap is None or gap == float("inf") else round(gap, 2),
                border_px=None if border is None or border == float("inf") else round(border, 2), islands=nisl, sheet=list(sheet) if sheet else None)


def skip_reason(o):
    me = o.data
    if any(m.type == "SUBSURF" for m in o.modifiers):
        return "SUBSURF modifier (new points would change the subdivided shape)"
    if o.vertex_groups or me.shape_keys:
        return "vertex groups / shape keys"
    uvn = set(me.uv_layers.keys())
    extra = [a.name for a in me.attributes if not a.name.startswith(".") and a.name not in OK_ATTRS and a.name not in uvn]
    if extra:
        return f"attributes {extra}"
    return None


def fix_mesh(o, sheet, log_=log):
    """Re-triangulate the flat regions of o's mesh. Returns dict(report) or None when nothing was needed / allowed."""
    me = o.data
    if f"{len(me.vertices)}:{len(me.polygons)}" in (me.get(MARK), me.get(MARK_OLD)):
        return None
    why = skip_reason(o)
    bm = bmesh.new()
    bm.from_mesh(me)
    uvs = [bm.loops.layers.uv[n] for n in me.uv_layers.keys()]
    todo = []
    for r in L.planar_regions(bm, uvs):
        if len(r) < L.FIX_MIN_FACES:
            continue
        todo.append(r)
    # which regions have a thin triangle
    face_region = {}
    for i, r in enumerate(todo):
        for f in r:
            face_region[f] = i
    thin = set()
    for lt in bm.calc_loop_triangles():
        i = face_region.get(lt[0].face)
        if i is None:
            continue
        p = np.array([list(l.vert.co) for l in lt])
        ang, _, _, area = L._shape(p[None, 0], p[None, 1], p[None, 2])
        if area[0] > 1e-14 and ang[0] < L.FIX_ANGLE_DEG:
            thin.add(i)
    todo = [todo[i] for i in sorted(thin)]
    if not todo:
        bm.free()
        return None
    if why:
        log_(f"  {o.name}: {len(todo)} flat region(s) with slivers NOT fixed: {why}")
        bm.free()
        return dict(skipped=why, regions=len(todo))
    rows = []
    for r in todo:
        t0 = time.time()
        res = L.retriangulate(bm, r, uvs, log=log_)
        rows.append(dict(faces=len(r), res=res, secs=round(time.time() - t0, 1)))
        if res and (abs(res["area_ratio"] - 1) > 1e-4 or res["uv_flips"]):
            log_(f"  {o.name}: region check FAILED {res}: object left untouched")
            bm.free()
            return dict(skipped="region check failed", regions=rows)
    ok = [x for x in rows if x["res"]]
    if not ok:
        bm.free()
        return dict(skipped="no region could be rebuilt", regions=len(todo))
    nm = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    assert nm == 0, f"{o.name}: {nm} non-manifold edges after the rebuild"
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    me.update()
    me[MARK] = f"{len(me.vertices)}:{len(me.polygons)}"
    return dict(regions=rows, tris_before=sum(x["res"]["before"] for x in ok), tris_after=sum(x["res"]["after"] for x in ok))


def uv_state(o):
    return [(l.name, l.active, l.active_render) for l in o.data.uv_layers]


def margin_fix(o, sheet, dg, log_=log):
    """Shrink every UVMap island about its own centre until the real-size sheet has the wanted gap. Returns (factor, gap, border) or None."""
    me = o.data
    if me.users > 1:
        return None
    g0, b0, n = L.uv_gaps(L.eval_mesh(o, dg), sheet)
    o.evaluated_get(dg).to_mesh_clear()
    if n is None or n < 2 or (g0 >= GAP_WANT and b0 >= BORDER_WANT):
        return None
    isl, uv, tl = L.uv_islands(me)
    layer = me.uv_layers["UVMap"].data
    base = np.empty(len(me.loops) * 2)
    layer.foreach_get("uv", base)
    base = base.reshape(-1, 2)
    loop_isl = np.full(len(me.loops), -1)
    for i in range(len(tl)):
        loop_isl[tl[i]] = isl[i]
    ctr = {}
    for k in range(int(isl.max()) + 1):
        pts = base[loop_isl == k]
        ctr[k] = (pts.min(0) + pts.max(0)) / 2
    C_ = np.array([ctr[k] if k >= 0 else (0, 0) for k in loop_isl])
    best = None
    for step in range(0, 41):
        f = 1.0 - 0.005 * step
        new = C_ + (base - C_) * f
        layer.foreach_set("uv", new.ravel())
        me.update()
        dg.update()
        sh = sheet_of(o)
        gap, border, _ = L.uv_gaps(L.eval_mesh(o, dg), sh)
        o.evaluated_get(dg).to_mesh_clear()
        if gap >= GAP_WANT and border >= BORDER_WANT:
            best = (f, round(gap, 2), round(border, 2), sh)
            break
    if best is None:
        layer.foreach_set("uv", base.ravel())
        me.update()
        log_(f"  {o.name}: margin target not reached down to x0.80 (gap was {g0:.1f} px): UVs restored")
        return None
    return best


def sheet_of(o):
    old = SC.vlmSettings.render_height
    SC.vlmSettings.render_height = HEIGHT
    try:
        return tuple(LMS.real_sizes(apply=False, cfg_path=SIZES, names=[o.name], log=lambda m: None)[0]["new"])
    finally:
        SC.vlmSettings.render_height = old


def main():
    t0 = time.time()
    log(f"padding {PAD}: wanted UV gap >= {GAP_WANT} px, border >= {BORDER_WANT} px at the real-size sheets (render height {HEIGHT})")
    objs = bake_objects()
    sz = sheets()
    dg = bpy.context.evaluated_depsgraph_get()
    report = dict(stamp=time.strftime("%Y-%m-%d %H:%M:%S"), padding=PAD, gap_want=GAP_WANT, border_want=BORDER_WANT, objects={})
    for o in objs:
        report["objects"][o.name] = dict(before=measure(o, sz.get(o.name), dg), mesh=o.data.name, users=o.data.users)
    log(f"surveyed {len(objs)} use_bake meshes in {time.time() - t0:.0f}s: streaks {sum(v['before']['streak_px'] for v in report['objects'].values())}, "
        f"flat slivers {sum(v['before']['flat_sliver'] for v in report['objects'].values())}")
    if SURVEY:
        json.dump(report, open(REPORT, "w"), indent=1)
        return
    done_mesh = set()
    changed = []
    for o in objs:
        if o.data.name in done_mesh:
            continue
        done_mesh.add(o.data.name)
        t1 = time.time()
        uvs0 = uv_state(o)
        res = fix_mesh(o, sz.get(o.name))
        if res is None:
            continue
        report["objects"][o.name]["fix"] = res
        if "skipped" not in res:
            assert uv_state(o) == uvs0, f"{o.name}: UV layer flags changed {uv_state(o)} vs {uvs0}"
            changed.append(o)
            log(f"  {o.name}: {res['tris_before']} -> {res['tris_after']} flat triangles in {len(res['regions'])} region(s) ({time.time() - t1:.1f}s)")
    dg.update()
    for o in changed:
        m = margin_fix(o, sz.get(o.name), dg)
        if m:
            report["objects"][o.name]["margin"] = dict(scale=round(m[0], 3), gap_px=m[1], border_px=m[2], sheet=list(m[3]))
            log(f"  {o.name}: UV islands x{m[0]:.3f} about their centres: gap {m[1]} px, border {m[2]} px, sheet {m[3][0]}x{m[3][1]}")
    dg.update()
    sz2 = sheets()
    for o in objs:
        report["objects"][o.name]["after"] = measure(o, sz2.get(o.name), dg)
    json.dump(report, open(REPORT, "w"), indent=1)
    b = sum(v["before"]["streak_px"] for v in report["objects"].values())
    a = sum(v["after"]["streak_px"] for v in report["objects"].values())
    log(f"streak triangles {b} -> {a}; objects changed: {[o.name for o in changed]}")
    if not changed and not any("margin" in v for v in report["objects"].values()):
        log("nothing to do (already fixed): no save")
        return
    if SAVE:
        C.backup_and_save(bpy, "sliver-fix")
    else:
        log("DRY RUN: nothing saved (use --save, under the table's save lock)")


main()
