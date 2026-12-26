"""Solid-part UV unwrap + use_bake ON, table-agnostic (G07, recipe vpx-conversion.md 10.4; recipes/vlm-bake/2-prebake.md A-B). Generalised from TableC
`tc_bake2k_p1_apply.py` (`solid_unwrap()`, `stash_old_uv`, `drop_noexp`, the use_bake / bake-size step), TCBake2k-P1 2026-10-05.
Rails / wireforms are NOT done here: they go to `vlm_uv_rail.py` (this tool lists them).

    cd ~/pinball/pinball-rebuild/tools/vlm
    ./vlm_locked_run.sh --wait <P>/blender/scripts/<t>_table.json vlm_solid_unwrap.py -- \
        --plan <P>/blender/uv/uv_plan.json [--only A,B] [--dry | --save] [--force] [--drop-noexp] [--check] [--images --out DIR] \
        [--dens 64] [--maxpx 2048] [--margin 5] [--camera "VPX Camera"]
    (standalone dry look: blender -b <table>-VLM.blend --python vlm_solid_unwrap.py -- --plan uv_plan.json   -> same as --dry)

  --dry (default)  everything happens in memory and is reported (and the UV numbers are measured); nothing is saved.
  --save           assert_libraries_intact + backup (vlm_common.backup_and_save) + save, only when something changed.

Per plan object (uv_plan.json `objects[]`: name, action, stash, ...), by `action`:
  unwrap-solid / mover-unwrap   per connected component several seam strategies are unwrapped (silhouette / underside split, + hard
                                edges, + disc cuts, Smart UV) x angle-based / conformal; the best-scoring one is kept per component
                                (score = islands, anisotropy, density spread, flips, self-overlap); islands are packed once per object
                                (uniform density, `margin` px), Blender packer or shelf packer, whichever wastes less; a CURVE object is
                                converted to a mesh first (the render baker cannot bake a curve). If `stash` is true the old `UVMap` is
                                copied to the plan's `stash_layer` (render-ACTIVE) first and the materials' UV Map nodes naming `UVMap`
                                are re-pointed (vlm_common.stash_texture_uv / repoint_materials; gotchas/vlm-bake.md "[TC] UV unwrap vs materials").
  keep-uv-use-bake / mover-use-bake / already-baked
                                the live `UVMap` already passes: untouched, use_bake ON, bake size from the texel density.
  everything else               not handled (printed: rails -> vlm_uv_rail.py --objects ...).
use_bake ON and bake_width / bake_height = the layout sheet (final real-size sheets: `vlm_bake_sizes.py`, recipe 10.8). Idempotent: each
mesh carries `vlm_uv_done` once done; a re-run only reports. `--drop-noexp` renames ` NoExp` modifiers on the unwrapped parts (the bake
render path applies EVERY modifier, the export stops at the first NoExp: the bevel becomes real exported geometry; the user's TC default,
opt-in here: it adds export triangles). Run vlm_uvcheck.py afterwards (10.7).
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
import vlm_common as VC  # noqa: E402
import vlm_uv_rail as R  # noqa: E402
from vlm_common import W  # noqa: E402
from vlm_uvcheck import npmat, tri_data, tri_metrics, wstat, overlap_pct, object_stats  # noqa: E402

IN = 0.0254
VERSION = 1
LAYER = "UVMap"
D = bpy.data
CFG = dict(dens=64.0,        # target px / in (2k bake: render height 2048 = ~45 px/in on the playfield; the real sheets come from vlm_bake_sizes)
           maxpx=2048,       # per-object layout sheet cap (rails excepted: one long strip sheet)
           margin_px=5, camera="VPX Camera")
LOG = []


def log(*a):
    s = " ".join(str(x) for x in a)
    print("[solid]", s, flush=True)
    LOG.append(s)



# ------------------------------------------------------------------------------------------ helpers
def vert_components(me):
    """Vertex-connected component id per vertex (union-find over edges), count."""
    n = len(me.vertices)
    ev = np.zeros(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    par = np.arange(n)

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for a, b in ev:
        ra, rb = find(a), find(b)
        if ra != rb:
            par[rb] = ra
    roots = np.array([find(i) for i in range(n)])
    _, inv = np.unique(roots, return_inverse=True)
    return inv, int(inv.max()) + 1 if n else 0


def in_unit(uv, tol=1e-4):
    """True when every UV lies inside 0..1 (a layout that leaves the sheet is not a valid candidate)."""
    return bool(len(uv) == 0 or (uv.min() >= -tol and uv.max() <= 1.0 + tol))


def pow2_ge(x, lo=64, hi=None):
    hi = hi or CFG["maxpx"]
    n = lo
    while n < x and n < hi:
        n *= 2
    return n



def group_metrics(uv, td, tri_group, ngroups, island_of_tri, with_overlap=False):
    """Per group (component): aniso_mean, aniso_p95, dstd_log2, flip fraction, islands, tris."""
    an, dens, sg, ok = tri_metrics(uv, td)
    a3 = td["a3"]
    out = []
    for g in range(ngroups):
        m = tri_group == g
        mo = m & ok
        if m.sum() == 0:
            out.append(None); continue
        if mo.sum() == 0:
            out.append(dict(aniso=99.0, p95=99.0, dstd=9.0, flip=1.0, islands=len(set(island_of_tri[m])), tris=int(m.sum()), area=float(a3[m].sum()))); continue
        w = a3[mo]
        la = np.log2(np.maximum(an[mo], 1.0))
        ld = np.log2(dens[mo])
        mean_ld = wstat(ld, w)
        # flips: per island, share of the area whose orientation differs from the island's majority
        flip_a = 0.0
        for isl in set(island_of_tri[mo]):
            mi = island_of_tri[mo] == isl
            pos = w[mi & (sg[mo] > 0)].sum(); neg = w[mi & (sg[mo] < 0)].sum()
            flip_a += min(pos, neg)
        out.append(dict(aniso=float(2 ** wstat(la, w)), p95=float(np.sort(an[mo])[int(0.95 * (mo.sum() - 1))]),
                        dstd=float(math.sqrt(wstat((ld - mean_ld) ** 2, w))), flip=float(flip_a / w.sum()),
                        islands=len(set(island_of_tri[m])), tris=int(m.sum()), area=float(a3[m].sum()),
                        ov=comp_overlap(uv, td, m) if with_overlap else 0.0))
    return out


def score(m):
    if m is None:
        return 0.0
    return (0.05 * m["islands"] + 4.0 * max(0.0, m["aniso"] - 1.05) + 2.0 * m["dstd"] + 0.6 * max(0.0, math.log2(max(m["p95"], 1.0)) - 1.5)
            + (60.0 * m["flip"] if m["flip"] > 0.002 else 0.0) + (40.0 * m.get("ov", 0.0) if m.get("ov", 0.0) > 0.005 else 0.0))


def comp_overlap(uv, td, mask, res=160):
    """Self-overlap share (0..1) of one component's UV triangles, bbox normalised, coarse raster."""
    idx = np.where(mask & (td["a3"] > 1e-9))[0]
    if len(idx) == 0 or len(idx) > 2500:
        return 0.0
    t = uv[td["li"][idx]]
    lo, hi = t.reshape(-1, 2).min(0), t.reshape(-1, 2).max(0)
    sc = float(max(hi[0] - lo[0], hi[1] - lo[1], 1e-12))
    t = (t - lo) / sc
    cnt = np.zeros((res, res), dtype=np.uint16)
    for tri in t:
        x0, y0 = tri.min(0); x1, y1 = tri.max(0)
        ix0, ix1 = max(int(x0 * res), 0), min(int(math.ceil(x1 * res)), res)
        iy0, iy1 = max(int(y0 * res), 0), min(int(math.ceil(y1 * res)), res)
        if ix1 <= ix0 or iy1 <= iy0:
            continue
        X, Y = np.meshgrid((np.arange(ix0, ix1) + 0.5) / res, (np.arange(iy0, iy1) + 0.5) / res)
        d = (tri[1, 1] - tri[2, 1]) * (tri[0, 0] - tri[2, 0]) + (tri[2, 0] - tri[1, 0]) * (tri[0, 1] - tri[2, 1])
        if abs(d) < 1e-14:
            continue
        l1 = ((tri[1, 1] - tri[2, 1]) * (X - tri[2, 0]) + (tri[2, 0] - tri[1, 0]) * (Y - tri[2, 1])) / d
        l2 = ((tri[2, 1] - tri[0, 1]) * (X - tri[2, 0]) + (tri[0, 0] - tri[2, 0]) * (Y - tri[2, 1])) / d
        cnt[iy0:iy1, ix0:ix1] += ((l1 >= 0) & (l2 >= 0) & (l1 + l2 <= 1))
    cov = int((cnt > 0).sum())
    return int((cnt > 1).sum()) / cov if cov else 0.0


def island_split(bm):
    """Face lists of the islands (flood fill across edges that are not seams)."""
    seen, out = set(), []
    for f0 in bm.faces:
        if f0.index in seen:
            continue
        st = [f0]; seen.add(f0.index); isl = []
        while st:
            f = st.pop(); isl.append(f)
            for e in f.edges:
                if e.seam:
                    continue
                for g in e.link_faces:
                    if g.index not in seen:
                        seen.add(g.index); st.append(g)
        out.append(isl)
    return out


def cut_to_disc(bm, P, facing, flat_deg=18.0):
    """Non-flat islands that are not discs (boundary loops != 1) get cut along a hidden path joining their boundary loops (or one
    hidden path if closed). Returns the number of cuts made."""
    import heapq
    ncut = 0
    for _ in range(6):
        changed = False
        for isl in island_split(bm):
            if len(isl) < 6:
                continue
            fs = set(isl)
            nrm = np.array([f.normal[:] for f in isl]); ar = np.array([f.calc_area() for f in isl])
            mn = (nrm * ar[:, None]).sum(0); mn /= max(np.linalg.norm(mn), 1e-12)
            if np.degrees(np.arccos(np.clip((nrm @ mn), -1, 1))).max() < flat_deg:
                continue
            edges = {e for f in isl for e in f.edges}
            bnd = [e for e in edges if sum(1 for g in e.link_faces if g in fs) == 1]
            # boundary loops by union-find over boundary vertices
            par = {}

            def find(x):
                while par.setdefault(x, x) != x:
                    par[x] = par[par[x]]; x = par[x]
                return x
            for e in bnd:
                a, b = find(e.verts[0].index), find(e.verts[1].index)
                if a != b:
                    par[a] = b
            loops = {}
            for e in bnd:
                loops.setdefault(find(e.verts[0].index), set()).update(v.index for v in e.verts)
            if len(loops) == 1:
                continue
            vset = {v.index for e in edges for v in e.verts}

            def cost(e):
                a, b = e.verts
                L = float(np.linalg.norm(P[a.index] - P[b.index]))
                fc = 0.5 * (facing[a.index] + facing[b.index])
                return L * (R.BASE + R.K * fc * fc)
            if len(loops) >= 2:
                keys = list(loops)
                src = [bm.verts[i] for i in loops[keys[0]]]
                tgt = set().union(*[loops[k] for k in keys[1:]])
            else:                                    # closed: hidden-most vertex -> farthest vertex
                vs = [bm.verts[i] for i in vset]
                v0 = min(vs, key=lambda v: facing[v.index])
                _, d0, _ = R.dijkstra([v0], vset, lambda e: float(np.linalg.norm(P[e.verts[0].index] - P[e.verts[1].index])))
                far = max(d0, key=lambda k: d0[k])
                src, tgt = [v0], {far}
            end, dist, prev = R.dijkstra(src, vset, cost, targets=tgt)
            if end is None:
                continue
            es, _ = R.path_edges(end, prev, bm)
            for e in es:
                e.seam = True
            ncut += 1; changed = True
            break
        if not changed:
            break
    return ncut


# ------------------------------------------------------------------------------------------ the solid unwrapper
STRATS = ["up", "cam", "up_hard80", "cam_hard80", "hard80", "up_hard", "cam_hard", "hard", "smart"]
HARD_ANGLE = {"up_hard80": 80.0, "cam_hard80": 80.0, "hard80": 80.0, "up_hard": 55.0, "cam_hard": 55.0, "hard": 50.0}


# ----------------------------------------------------------------------------------------------------
# the solid unwrapper


def solid_unwrap(ob, fixed=None, dens=None):
    """Writes the `UVMap` layer of ob.data (in memory) and returns a report dict. `fixed` = square sheet size to lay out for (else the
    size follows `dens` px/in); the objects sheet size for the bake is decided by vlm_bake_sizes (10.8), this one is the layout size."""
    dens = dens or CFG["dens"]
    scn = bpy.context.scene
    me0 = ob.data
    dup = ob.copy()
    dup.data = me0.copy()
    dup.parent = None
    dup.matrix_basis = W(ob)
    dup.modifiers.clear()
    scn.collection.objects.link(dup)
    for o in list(bpy.context.selected_objects):
        o.select_set(False)
    dup.select_set(True)
    bpy.context.view_layer.objects.active = dup
    me = dup.data
    if LAYER not in me.uv_layers:
        me.uv_layers.new(name=LAYER)
    me.uv_layers.active = me.uv_layers[LAYER]
    bpy.context.scene.tool_settings.use_uv_select_sync = True
    M = npmat(dup.matrix_basis)
    cam = np.array(W(D.objects[CFG["camera"]]).translation) / IN
    td = tri_data(me, M)
    comp_v, ncomp = vert_components(me)
    # component of each triangle / polygon
    vpoly = np.zeros(len(me.polygons), dtype=np.int64)
    first_v = np.zeros(len(me.polygons), dtype=np.int64)
    for p in me.polygons:
        first_v[p.index] = p.vertices[0]
    poly_comp = comp_v[first_v]
    tri_comp = poly_comp[td["pi"]]
    cands = {}
    info = {}
    rot = M[:3, :3]
    nmat = np.linalg.inv(rot).T
    bpy.ops.object.mode_set(mode="EDIT")
    CANDS = [(st, m) for st in STRATS for m in (("A", "C") if st != "smart" else ("A",))]
    for strat, meth in CANDS:
        key = f"{strat}/{meth}"
        bm = bmesh.from_edit_mesh(me)
        bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()
        P = {v.index: (np.array(v.co) @ M[:3, :3].T + M[:3, 3]) / IN for v in bm.verts}
        facing = {}
        for v in bm.verts:
            n = nmat @ np.array(v.normal); n /= max(np.linalg.norm(n), 1e-12)
            d = cam - P[v.index]; d /= max(np.linalg.norm(d), 1e-12)
            facing[v.index] = 0.5 * (1 + float(n @ d))
        for e in bm.edges:
            e.seam = False
        if strat != "smart":
            fn = {}
            front = {}
            for f in bm.faces:
                n = nmat @ np.array(f.normal); n /= max(np.linalg.norm(n), 1e-12)
                fn[f.index] = n
                c = (M @ np.append(np.array(f.calc_center_median()), 1.0))[:3] / IN
                if strat.startswith("up"):
                    front[f.index] = n[2] > -0.5
                elif strat.startswith("cam"):
                    front[f.index] = float(n @ (cam - c)) > 0.0
                else:
                    front[f.index] = True
            ang = HARD_ANGLE.get(strat)
            for e in bm.edges:
                lf = e.link_faces
                if len(lf) != 2:
                    continue
                a, b = lf
                if front[a.index] != front[b.index]:
                    e.seam = True
                elif ang is not None and math.degrees(math.acos(max(-1.0, min(1.0, float(fn[a.index] @ fn[b.index]))))) > ang:
                    e.seam = True
            if meth == "A":
                info[strat + "_cuts"] = cut_to_disc(bm, P, facing)
            else:
                info[strat + "_cuts_c"] = cut_to_disc(bm, P, facing)
        bmesh.update_edit_mesh(me)
        bpy.ops.mesh.select_all(action="SELECT")
        if strat == "smart":
            bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.003, correct_aspect=True, scale_to_bounds=False)
        else:
            bpy.ops.uv.unwrap(method="ANGLE_BASED" if meth == "A" else "CONFORMAL", fill_holes=True, correct_aspect=True, margin=0.0)
        bpy.ops.object.mode_set(mode="OBJECT")
        uv = np.zeros(len(me.loops) * 2); me.uv_layers[LAYER].data.foreach_get("uv", uv)
        cands[key] = uv.reshape(-1, 2).copy()
        bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.object.mode_set(mode="OBJECT")
    # per component pick the best
    mets = {}
    for s, uv in cands.items():
        inv, lf, n = R.island_ids(me, uv)
        mets[s] = group_metrics(uv, td, tri_comp, ncomp, inv[td["pi"]], with_overlap=True)
    choice = [None] * ncomp
    for g in range(ncomp):
        best = None
        for k, s in enumerate(cands):
            m = mets[s][g]
            if m is None:
                continue
            sc = score(m) + 0.01 * k
            if best is None or sc < best[0]:
                best = (sc, s, m)
        choice[g] = best
    loop_poly = np.zeros(len(me.loops), dtype=np.int64)
    me.loops.foreach_get("polygon_index", loop_poly) if hasattr(me.loops, "foreach_get") and False else None
    lt_ = np.zeros(len(me.polygons), dtype=np.int64); me.polygons.foreach_get("loop_total", lt_)
    ls_ = np.zeros(len(me.polygons), dtype=np.int64); me.polygons.foreach_get("loop_start", ls_)
    loop_poly = np.repeat(np.arange(len(me.polygons)), lt_)
    loop_comp = poly_comp[loop_poly]
    uv_final = np.zeros((len(me.loops), 2))
    for g in range(ncomp):
        if choice[g] is None:
            continue
        m = loop_comp == g
        uv_final[m] = cands[choice[g][1]][m]
    me.uv_layers[LAYER].data.foreach_set("uv", uv_final.ravel())
    # pack once: uniform density, margin
    A = float(td["a3"].sum())
    size = fixed or pow2_ge(dens * math.sqrt(A / 0.55))

    def pack(sz, shape="CONCAVE", rot=True):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.average_islands_scale()
        try:
            bpy.ops.uv.pack_islands(udim_source="CLOSEST_UDIM", rotate=rot, rotate_method="ANY", scale=True, merge_overlap=False,
                                    margin_method="FRACTION", margin=CFG["margin_px"] / sz, pin=False, shape_method=shape)
        except TypeError:
            bpy.ops.uv.pack_islands(rotate=rot, margin=CFG["margin_px"] / sz)
        bpy.ops.object.mode_set(mode="OBJECT")

    def cur_uv():
        a_ = np.zeros(len(me.loops) * 2); me.uv_layers[LAYER].data.foreach_get("uv", a_)
        return a_.reshape(-1, 2)

    def shelf(wsz, d):
        rep_ = {}
        nu = R.relayout(me, uv_final.copy(), dup, {"sheet_w": wsz, "density": d, "margin": CFG["margin_px"], "pow2": False, "debug": False}, rep_)
        W_, H_ = rep_["sheet_px"]
        mx = nu.max(0) * np.array([W_, H_])                 # crop the sheet to what the islands use (multiples of 8 px)
        Wu = int(math.ceil((mx[0] + CFG["margin_px"]) / 8.0) * 8); Hu = int(math.ceil((mx[1] + CFG["margin_px"]) / 8.0) * 8)
        Wu, Hu = min(Wu, W_), min(Hu, H_)
        nu = nu * np.array([W_ / Wu, H_ / Hu])
        rep_["sheet_px"] = [Wu, Hu]
        return nu, rep_

    # --- layout 1: Blender's packer (square), density decided by the packed fill
    pack(size)
    ov_b = overlap_pct(cur_uv(), td, 256, 256)
    if not fixed:
        an_, dn_, sg_, ok_ = tri_metrics(cur_uv(), td)
        dmed = float(np.median(dn_[ok_])) if ok_.any() else 1.0
        size2 = pow2_ge(dens / max(dmed, 1e-9))
        if size2 != size:
            size = size2
            me.uv_layers[LAYER].data.foreach_set("uv", uv_final.ravel())
            pack(size)
            ov_b = overlap_pct(cur_uv(), td, 256, 256)
    uv_b = cur_uv().copy()
    if not in_unit(uv_b):                                 # a candidate layout that leaves 0..1 is rejected (the next one is tried)
        ov_b = max(ov_b, 99.0)
    best = ("blender", [size, size], None, ov_b)
    # --- layout 2: shelf packer (sheet of any aspect: long thin parts waste far less); also the fallback when Blender nested islands
    if not fixed or ov_b > 0.3:
        cands_s = []
        for wsz in (128, 256, 512, 1024, 2048):
            nu, rp = shelf(wsz, dens)
            W_, H_ = rp["sheet_px"]
            if H_ <= CFG["maxpx"] and rp["density_px_per_in"] >= 0.9 * dens - 1e-6 and in_unit(nu):
                cands_s.append((W_ * H_, nu, [W_, H_], rp))
        if not cands_s:                                   # nothing reaches the density: lower it until a 2048 sheet fits
            d_ = dens
            for _ in range(14):
                d_ *= 0.85
                nu, rp = shelf(CFG["maxpx"], d_)
                if rp["sheet_px"][1] <= CFG["maxpx"] and in_unit(nu):
                    cands_s.append((rp["sheet_px"][0] * rp["sheet_px"][1], nu, list(rp["sheet_px"]), rp)); break
        if cands_s:
            cands_s.sort(key=lambda c: c[0])
            ar, nu, wh, rp = cands_s[0]
            if ov_b > 0.3 or ar < 0.85 * size * size:
                best = ("shelf", wh, nu, 0.0)
    if best[0] == "shelf":
        me.uv_layers[LAYER].data.foreach_set("uv", best[2].ravel())
        info["pack"] = f"shelf {best[1][0]}x{best[1][1]}"
    else:
        me.uv_layers[LAYER].data.foreach_set("uv", uv_b.ravel())
        info["pack"] = f"blender {size}"
    size_wh = list(best[1])
    uvp = np.zeros(len(me.loops) * 2); me.uv_layers[LAYER].data.foreach_get("uv", uvp)
    me0_uv = me0.uv_layers.get(LAYER) or me0.uv_layers.new(name=LAYER)
    me0_uv.data.foreach_set("uv", uvp)
    me0.update()
    D.objects.remove(dup)
    D.meshes.remove(me)
    strat_count = {}
    for c in choice:
        if c:
            strat_count[c[1]] = strat_count.get(c[1], 0) + 1
    return dict(method="solid", components=ncomp, strategies=strat_count, size=size_wh, **info)



# ------------------------------------------------------------------------------------------ layers / materials / modifiers
def drop_noexp(ob):
    ren = []
    for m in ob.modifiers:
        if "NoExp" in m.name:
            old = m.name
            nn = old.replace(" - NoExp", "").replace(" NoExp", "").replace("NoExp", "").strip() or old
            m.name = nn
            ren.append((old, nn))
    return ren


def to_mesh(ob):
    """Curve -> mesh (the render baker cannot bake a curve)."""
    for o in list(bpy.context.selected_objects):
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.convert(target="MESH")


HANDLED = ("unwrap-solid", "mover-unwrap", "keep-uv-use-bake", "mover-use-bake", "already-baked")


def apply(plan, only=None, force=False, noexp=False, images=False, outdir=None):
    """Run the plan's solid / keep entries in memory. Returns (report, changed)."""
    stash_layer = plan.get("stash_layer") or "TexUV"
    ents = [e for e in plan["objects"] if e["action"] in HANDLED and (not only or e["name"] in only) and not e.get("bake_deferred")]
    rails = [e["name"] for e in plan["objects"] if e["action"] == "unwrap-rail" and (not only or e["name"] in only)]
    if rails:
        log("RAILS (not done here): vlm_uv_rail.py --objects " + ",".join(rails))
    report = {"objects": {}, "version": VERSION}
    changed = False
    for e in ents:
        ob = D.objects.get(e["name"])
        if ob is not None and ob.type == "CURVE" and e["action"] in ("unwrap-solid", "mover-unwrap"):
            to_mesh(ob)
            log("converted curve -> mesh:", ob.name)
            changed = True
    done_mesh, unwrapped = {}, []
    for e in ents:
        n = e["name"]
        ob = D.objects.get(n)
        if ob is None or ob.type != "MESH":
            log("MISSING or not a mesh", n, ob.type if ob else None)
            report["objects"][n] = {"error": "missing" if ob is None else ob.type}
            continue
        me = ob.data
        r = {"action": e["action"]}
        if me.name in done_mesh:
            r.update(done_mesh[me.name]); r["shared_mesh_with"] = done_mesh[me.name]["_first"]
        elif me.get("vlm_uv_done") == VERSION and not force:
            r["noop"] = True
            r["bake_size"] = json.loads(me.get("vlm_uv_size", "[1024,1024]"))
        else:
            if e["action"] in ("unwrap-solid", "mover-unwrap"):
                if e.get("stash") and LAYER in me.uv_layers:
                    VC.stash_texture_uv(me, stash_layer)
                rr = solid_unwrap(ob, fixed=e.get("fixed_size"), dens=e.get("dens"))
                r.update(rr)
                r["bake_size"] = list(rr["size"])
                unwrapped.append(ob)
            else:
                if LAYER not in me.uv_layers:
                    log("NO UVMap on a keep-uv entry:", n)
                    report["objects"][n] = {"error": "no UVMap"}
                    continue
                cur = (int(ob.vlmSettings.bake_width), int(ob.vlmSettings.bake_height))
                if e["action"] == "already-baked" and min(cur) > 0:           # the board / plywood sheet belongs to the phase that built them
                    r["bake_size"] = list(cur)
                    r["_first"] = n
                    me["vlm_uv_done"] = VERSION
                    me["vlm_uv_method"] = e["action"]
                    me["vlm_uv_size"] = json.dumps(r["bake_size"])
                    done_mesh[me.name] = {"bake_size": r["bake_size"], "_first": n}
                    report["objects"][n] = r
                    continue
                st = object_stats(ob)
                dens_uv = st["dens_med_px_per_in"] / 1024.0                  # px/in per sheet-pixel of a 1024 x 1024 square sheet
                k = float((e.get("uv_now") or {}).get("aspect_k") or 1.0)    # sheet height / width that cancels the UV's stretch
                if e.get("fixed_size"):
                    r["bake_size"] = [e["fixed_size"], e["fixed_size"]]
                else:
                    g = max(64.0, CFG["dens"] / max(dens_uv, 1e-9))           # geometric-mean sheet side for the target px/in
                    w_, h_ = g / math.sqrt(k), g * math.sqrt(k)
                    f_ = min(1.0, CFG["maxpx"] / max(w_, h_))
                    r["bake_size"] = [int(math.ceil(w_ * f_ / 8.0) * 8), int(math.ceil(h_ * f_ / 8.0) * 8)]
            me["vlm_uv_done"] = VERSION
            me["vlm_uv_method"] = e["action"]
            me["vlm_uv_size"] = json.dumps(r["bake_size"])
            r["_first"] = n
            done_mesh[me.name] = {k: v for k, v in r.items() if k in ("bake_size", "components", "strategies", "size", "pack")} | {"_first": n}
            changed = True
        report["objects"][n] = r
    if unwrapped:
        nrep, mats, extra = VC.repoint_materials(bpy, [o for o in unwrapped if o.data.uv_layers.get(stash_layer)], stash_layer)
        log(f"repointed {nrep} UV nodes in {len(mats)} materials {mats}; {stash_layer} copies for outside users {extra}")
        report["repointed"] = {"nodes": nrep, "materials": mats, "outside_users_given_stash": extra}
    if noexp:
        for e in ents:
            ob = D.objects.get(e["name"])
            if ob is not None and ob.type == "MESH" and e["action"] in ("unwrap-solid", "mover-unwrap") and any("NoExp" in m.name for m in ob.modifiers):
                report["objects"][ob.name]["noexp_renamed"] = drop_noexp(ob)
                changed = True
    nb = 0
    for e in ents:
        ob = D.objects.get(e["name"])
        r = report["objects"].get(e["name"], {})
        if ob is None or ob.type != "MESH" or "bake_size" not in r:
            continue
        w, h = r["bake_size"]
        s = ob.vlmSettings
        if not (s.use_bake and s.bake_width == int(w) and s.bake_height == int(h)):
            s.use_bake = True
            s.bake_width, s.bake_height = int(w), int(h)
            changed = True
        nb += 1
    log("use_bake ON for", nb, "objects")
    for e in ents:
        ob = D.objects.get(e["name"])
        r = report["objects"].get(e["name"], {})
        if ob is None or ob.type != "MESH" or "bake_size" not in r:
            continue
        r["stats"] = object_stats(ob, tuple(r["bake_size"]))
        stt = r["stats"]
        if r.get("action") in ("keep-uv-use-bake", "mover-use-bake", "already-baked") and not (
                stt["in_range"] and stt["overlap"] <= 1.0 and stt["aniso"] <= 2.0 and stt["dstd"] <= 1.0):
            r["keep_uv_fails_targets"] = True
            log(f"WARNING {ob.name}: kept UV fails the targets at {r['bake_size']} (overlap {stt['overlap']}, aniso {stt['aniso']}, dstd {stt['dstd']}): fix the sheet aspect (UV is stretched at this sheet) or re-plan it as unwrap")
        r["layers"] = [u.name for u in ob.data.uv_layers]
        if images and outdir:
            try:
                tag = ob.name.replace(" ", "_").replace(".", "_")
                R.uv_png(ob.data, os.path.join(outdir, tag + "_uv.png"), r["bake_size"], width=min(1600, r["bake_size"][0]))
            except Exception as ex:  # noqa
                log("  uv png failed", ob.name, ex)
    return report, changed


def _arg(name, default=None, flag=False):
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if flag:
        return name in a
    return a[a.index(name) + 1] if name in a else default


def main():
    if not _arg("--plan"):
        raise SystemExit("usage: vlm_solid_unwrap.py -- --plan uv_plan.json [--only A,B] [--dry|--save] [--force] [--drop-noexp] [--images --out DIR]")
    plan = json.load(open(_arg("--plan")))
    for k, a, cast in (("dens", "--dens", float), ("maxpx", "--maxpx", int), ("margin_px", "--margin", float), ("camera", "--camera", str)):
        if _arg(a):
            CFG[k] = cast(_arg(a))
    only = set(_arg("--only").split(",")) if _arg("--only") else None
    outdir = _arg("--out")
    if outdir:
        os.makedirs(outdir, exist_ok=True)
    save = _arg("--save", flag=True)
    before = VC.capture_state(bpy)
    t0 = time.time()
    report, changed = apply(plan, only, _arg("--force", flag=True), _arg("--drop-noexp", flag=True), _arg("--images", flag=True), outdir)
    log(f"done in {time.time() - t0:.0f}s, changed={changed}")
    if _arg("--check", flag=True):                       # vlm_uvcheck on what was just written (in memory), incl. gaps at the layout sheet
        import vlm_uvcheck as U
        names = [n for n, v in report["objects"].items() if v.get("bake_size")]
        exc = dict(plan.get("uvcheck_exceptions", {}))
        rows, fl = U.run(names, _arg("--root", "VLM.Bake"), stash=plan.get("stash_layer"), exceptions=exc, png_dir=outdir)
        report["uvcheck"] = {"rows": rows, "fails": fl}
        for f in fl:
            log("UVCHECK FAIL", f)
        log("UVCHECK", "PASS" if not fl else f"{len(fl)} fail(s)")
    if outdir:
        json.dump(report, open(os.path.join(outdir, "solid_unwrap_report.json"), "w"), indent=1, default=str)
    if _arg("--report"):
        json.dump(report, open(_arg("--report"), "w"), indent=1, default=str)
    if save and changed:
        VC.assert_libraries_intact(bpy, before)
        VC.backup_and_save(bpy, "solid-unwrap")
    else:
        print("[solid] NOT saved (" + ("nothing changed" if save else "dry run: use --save") + ")")


if __name__ == "__main__":
    main()
