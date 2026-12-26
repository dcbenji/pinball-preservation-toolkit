"""UV check for use_bake meshes, READ-ONLY (never saves). G07 (recipe vpx-conversion.md 10.7); merges TableC
`tc_uvcheck.py` (raster gaps at the REAL sheet size) and `tc_bake2k_p1_verify.py` (structural checks) for any table.

    ./vlm_locked_run.sh --wait <P>/blender/scripts/<t>_table.json vlm_uvcheck.py -- \
        [--plan <P>/blender/uv/uv_plan.json | --objects A,B | --all-use-bake] [--stash TFTex] [--root VLM.Bake] \
        [--padding N] [--json out.json] [--png-dir dir] [--max-raster-tris 120000]

Every checked object: MESH, in a collection that is a DIRECT child of the bake root, layer exactly `UVMap` present and non-empty,
use_bake ON with bake size > 0, no bake_to, UVs in 0..1, UV overlap <= 1 % (listed exceptions via the plan's `uvcheck_exceptions` or
--allow-overlap A,B), area-weighted anisotropy <= 2, texel-density spread <= 1 stop, flipped-face share < 2 %, island gaps >= 2 x
(padding + 1) px and a border >= padding + 1 px at the real sheet size (padding = scene vlmSettings.padding), the stash layer (if the
object has one) is render-ACTIVE, a bake mask on every clear part.  Library use: `check(ob, W, H, gap_px)` -> dict;
`metrics(...)` shared with vlm_solid_unwrap.  Prints `UVCHECK PASS|FAIL` and exits nonzero on FAIL.
"""
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

IN = 0.0254
LAYER = "UVMap"
THRESH = dict(overlap_pct=1.0, aniso=2.0, dstd=1.0, flip=0.02)


# ------------------------------------------------------------------------------------------ shared metrics (numpy only)
def npmat(m):
    return np.array(m, dtype=np.float64)


def tri_data(me, M):
    """Triangles of a mesh in world INCHES: loops, verts, polygon index, 3D points, 3D area, edge vectors."""
    me.calc_loop_triangles()
    lt = me.loop_triangles
    T = len(lt)
    vi = np.zeros(T * 3, dtype=np.int64); lt.foreach_get("vertices", vi); vi = vi.reshape(-1, 3)
    li = np.zeros(T * 3, dtype=np.int64); lt.foreach_get("loops", li); li = li.reshape(-1, 3)
    pi = np.zeros(T, dtype=np.int64); lt.foreach_get("polygon_index", pi)
    co = np.zeros(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    pw = (co @ M[:3, :3].T + M[:3, 3]) / IN
    p3 = pw[vi]
    e1, e2 = p3[:, 1] - p3[:, 0], p3[:, 2] - p3[:, 0]
    a3 = 0.5 * np.linalg.norm(np.cross(e1, e2), axis=1)
    return dict(li=li, vi=vi, pi=pi, p3=p3, a3=a3, e1=e1, e2=e2)


def tri_metrics(uv, td):
    """Per-triangle (aniso, density uv-units per inch, sign of the UV area, ok mask). uv = (L,2) loop UVs in any unit."""
    t = uv[td["li"]]
    d1, d2 = t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]
    sa = 0.5 * (d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0])
    e1, e2, a3 = td["e1"], td["e2"], td["a3"]
    l1 = np.linalg.norm(e1, axis=1)
    with np.errstate(all="ignore"):
        x2 = (e1 * e2).sum(1) / np.maximum(l1, 1e-12)
        y2 = 2 * a3 / np.maximum(l1, 1e-12)
        i00, i01, i11 = 1 / l1, -x2 / (l1 * y2), 1 / y2
        J00, J01 = d1[:, 0] * i00, d1[:, 0] * i01 + d2[:, 0] * i11
        J10, J11 = d1[:, 1] * i00, d1[:, 1] * i01 + d2[:, 1] * i11
        det = np.abs(J00 * J11 - J01 * J10)
        fro = J00 ** 2 + J01 ** 2 + J10 ** 2 + J11 ** 2
        disc = np.sqrt(np.maximum(fro ** 2 - 4 * det ** 2, 0))
        s1, s2 = np.sqrt((fro + disc) / 2), np.sqrt(np.maximum((fro - disc) / 2, 0))
        an = s1 / np.maximum(s2, 1e-12)
    ok = (a3 > 1e-9) & np.isfinite(an) & (det > 0)
    return an, np.sqrt(det), np.sign(sa), ok


def wstat(vals, w):
    return float((vals * w).sum() / max(w.sum(), 1e-12))


def overlap_pct(uv, td, res_x, res_y):
    """Share (%) of covered texels used twice (rasterised at res_x x res_y, pixel centres), 0..1 UV space."""
    cnt = np.zeros((res_y, res_x), dtype=np.uint16)
    t = uv[td["li"]]
    for tri in t[td["a3"] > 1e-9]:
        x0, y0 = tri.min(0); x1, y1 = tri.max(0)
        if x1 < 0 or y1 < 0 or x0 > 1 or y0 > 1:
            continue
        ix0, ix1 = max(int(math.floor(x0 * res_x)), 0), min(int(math.ceil(x1 * res_x)), res_x)
        iy0, iy1 = max(int(math.floor(y0 * res_y)), 0), min(int(math.ceil(y1 * res_y)), res_y)
        if ix1 <= ix0 or iy1 <= iy0:
            continue
        X, Y = np.meshgrid((np.arange(ix0, ix1) + 0.5) / res_x, (np.arange(iy0, iy1) + 0.5) / res_y)
        d = (tri[1, 1] - tri[2, 1]) * (tri[0, 0] - tri[2, 0]) + (tri[2, 0] - tri[1, 0]) * (tri[0, 1] - tri[2, 1])
        if abs(d) < 1e-14:
            continue
        l1 = ((tri[1, 1] - tri[2, 1]) * (X - tri[2, 0]) + (tri[2, 0] - tri[1, 0]) * (Y - tri[2, 1])) / d
        l2 = ((tri[2, 1] - tri[0, 1]) * (X - tri[2, 0]) + (tri[0, 0] - tri[2, 0]) * (Y - tri[2, 1])) / d
        cnt[iy0:iy1, ix0:ix1] += ((l1 >= 0) & (l2 >= 0) & (l1 + l2 <= 1))
    cov = int((cnt > 0).sum())
    return 100.0 * int((cnt > 1).sum()) / cov if cov else 0.0


def island_ids(me, uv, seam_tol=1e-5):
    """Face -> island id from UV connectivity (a shared edge with identical UVs at both ends), vectorised."""
    nl, npoly = len(me.loops), len(me.polygons)
    lv = np.zeros(nl, dtype=np.int64); me.loops.foreach_get("vertex_index", lv)
    le = np.zeros(nl, dtype=np.int64); me.loops.foreach_get("edge_index", le)
    ls = np.zeros(npoly, dtype=np.int64); me.polygons.foreach_get("loop_start", ls)
    lt = np.zeros(npoly, dtype=np.int64); me.polygons.foreach_get("loop_total", lt)
    lf = np.repeat(np.arange(npoly), lt)
    nxt = np.arange(nl) + 1
    nxt[ls + lt - 1] = ls
    lo_first = lv <= lv[nxt]
    uv_lo = np.where(lo_first[:, None], uv, uv[nxt])
    uv_hi = np.where(lo_first[:, None], uv[nxt], uv)
    order = np.argsort(le, kind="stable")
    se = le[order]
    same = se[1:] == se[:-1]
    i0, i1 = order[:-1][same], order[1:][same]
    eq = (np.abs(uv_lo[i0] - uv_lo[i1]).max(1) < seam_tol) & (np.abs(uv_hi[i0] - uv_hi[i1]).max(1) < seam_tol)
    par = np.arange(npoly)

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for a, b in zip(lf[i0[eq]], lf[i1[eq]]):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[rb] = ra
    roots = np.array([find(i) for i in range(npoly)])
    _, inv = np.unique(roots, return_inverse=True)
    return inv, lf, int(inv.max()) + 1 if npoly else 0


def object_stats(ob, size=(1024, 1024), layer=LAYER, matrix=None):
    """Whole-object numbers of a UV layer, in world inches and TEXELS of the bake sheet (size = bake_width, bake_height):
    islands, aniso (area-weighted mean), p95, dstd (texel-density spread, log2 stops), flip share, overlap %, in_range, density."""
    me = ob.data
    M = npmat(matrix if matrix is not None else _world(ob))
    td = tri_data(me, M)
    uv = np.zeros(len(me.loops) * 2); me.uv_layers[layer].data.foreach_get("uv", uv); uv = uv.reshape(-1, 2)
    inv, lf, nisl = island_ids(me, uv)
    isl_tri = inv[td["pi"]]
    uvp = uv * np.array([float(size[0]), float(size[1])])
    an, dens, sg, ok = tri_metrics(uvp, td)
    a3 = td["a3"]
    out = dict(islands=int(nisl), tris=int(len(a3)), area_in2=round(float(a3.sum()), 3))
    lo, hi = uv.min(0), uv.max(0)
    out["in_range"] = bool(lo.min() >= -1e-4 and hi.max() <= 1 + 1e-4)
    out["uv_range"] = [round(float(x), 4) for x in (*lo, *hi)]
    if not ok.any():
        out.update(aniso=99.0, p95=99.0, dstd=9.0, flip=1.0, overlap=100.0, dens_med_px_per_in=0.0)
        return out
    w = a3[ok]
    ld = np.log2(dens[ok])
    mean_ld = wstat(ld, w)
    flip_a = 0.0
    isl_ok = isl_tri[ok]
    for isl in np.unique(isl_ok):
        mi = isl_ok == isl
        pos = w[mi & (sg[ok] > 0)].sum(); neg = w[mi & (sg[ok] < 0)].sum()
        flip_a += min(pos, neg)
    out.update(aniso=round(float(2 ** wstat(np.log2(np.maximum(an[ok], 1.0)), w)), 3),
               p95=round(float(np.sort(an[ok])[int(0.95 * (ok.sum() - 1))]), 2),
               dstd=round(float(math.sqrt(wstat((ld - mean_ld) ** 2, w))), 3), flip=round(float(flip_a / w.sum()), 4),
               overlap=round(overlap_pct(uv, td, min(int(size[0]), 2048), min(int(size[1]), 2048)), 3),
               dens_med_px_per_in=round(float(np.median(dens[ok])), 1))
    return out


def _world(ob):
    return (_world(ob.parent) @ ob.matrix_parent_inverse @ ob.matrix_basis) if ob.parent else ob.matrix_basis.copy()


def uv_from_modifiers(ob):
    """True when a render-enabled Geometry Nodes modifier writes `UVMap` (TB tb_clear_unwrap 'TB Bake UV*', tb_steel_usebake 'TB Bake UV
    Steel'): the base mesh's UVMap is then NOT what VLM bakes, so checks / sheet sizes must read the evaluated mesh. (TB writer-a 2026-10-18)"""
    for m in ob.modifiers:
        if m.type == "NODES" and m.show_render and m.node_group and any(
                n.bl_idname == "GeometryNodeStoreNamedAttribute" and n.inputs["Name"].default_value == LAYER for n in m.node_group.nodes):
            return True
    return False


def eval_proxy(ob):
    """Unlinked object holding ob's evaluated mesh (modifiers applied) at ob's world matrix. Caller removes it: drop_proxy()."""
    import bpy
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    px = bpy.data.objects.new(ob.name + ".uvproxy", me)
    px.matrix_basis = _world(ob)
    return px


def drop_proxy(px):
    import bpy
    me = px.data
    bpy.data.objects.remove(px)
    bpy.data.meshes.remove(me)


# ------------------------------------------------------------------------------------------ raster gap check at the real sheet
def check(ob, W, H, gap_px=6, matrix=None, png=None, max_tris=120000):
    """Raster check of `UVMap` at the REAL sheet size W x H: islands, flipped / zero-area faces, island-vs-island overlap, island gaps
    (`min_gap_px`: smallest distance between two islands seen within gap_px, None if none closer), border distance, px per inch."""
    me = ob.data
    M = npmat(matrix if matrix is not None else _world(ob))
    uv = np.empty(len(me.loops) * 2); me.uv_layers[LAYER].data.foreach_get("uv", uv); uv = uv.reshape(-1, 2)
    inv, lf, nisl = island_ids(me, uv)
    td = tri_data(me, M)
    isl_t = inv[td["pi"]]
    q_all = uv[td["li"]] * np.array([W, H], dtype=np.float64)                 # (T,3,2) px
    d1, d2 = q_all[:, 1] - q_all[:, 0], q_all[:, 2] - q_all[:, 0]
    sa = 0.5 * (d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0])
    flips = 0
    for r in np.unique(isl_t):
        s = sa[isl_t == r]
        flips += int(min((s > 0).sum(), (s < 0).sum()))
    ok3 = td["a3"] > 1e-10
    dens = np.sqrt(np.abs(sa[ok3]) / td["a3"][ok3])
    res = dict(sheet=[W, H], islands=int(nisl), faces=len(me.polygons), tris=int(len(sa)),
               uv_in01=bool((uv >= -1e-6).all() and (uv <= 1 + 1e-6).all()),
               zero_area_tris=int((np.abs(sa) < 1e-3).sum()), flipped_tris=flips, flip_share=round(flips / max(len(sa), 1), 4))
    if len(sa) > max_tris:
        res["raster_skipped"] = f"{len(sa)} tris > {max_tris}"
        return res
    lab = np.full((H, W), -1, np.int32)
    overl = 0
    for k in range(len(sa)):
        q = q_all[k]
        r = isl_t[k]
        x0, y0 = np.floor(q.min(0)).astype(int); x1, y1 = np.ceil(q.max(0)).astype(int)
        x0, y0 = max(x0, 0), max(y0, 0); x1, y1 = min(x1, W), min(y1, H)
        if x1 <= x0 or y1 <= y0:
            continue
        X, Y = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        (ax, ay), (bx, by), (cx, cy) = q
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-12:
            continue
        l1 = ((by - cy) * (X - cx) + (cx - bx) * (Y - cy)) / d
        l2 = ((cy - ay) * (X - cx) + (ax - cx) * (Y - cy)) / d
        ins = (l1 >= -1e-9) & (l2 >= -1e-9) & (1 - l1 - l2 >= -1e-9)
        sub = lab[y0:y1, x0:x1]
        overl += int((ins & (sub >= 0) & (sub != r)).sum())
        sub[ins & (sub < 0)] = r
    used = int((lab >= 0).sum())
    # gap: nearest pixel of ANOTHER island, scanning offsets within gap_px
    best = None
    R = int(math.ceil(gap_px))
    close = 0
    for dy in range(-R, R + 1):
        for dx in range(0, R + 1):
            dist = math.hypot(dx, dy)
            if dist >= gap_px or (dx == 0 and dy <= 0):
                continue
            A = lab[max(0, -dy):H - max(0, dy), 0:W - dx]
            B = lab[max(0, dy):max(0, dy) + A.shape[0], dx:dx + A.shape[1]]
            n = int(((A >= 0) & (B >= 0) & (A != B)).sum())
            if n:
                close += n
                best = dist if best is None else min(best, dist)
    ys, xs = np.nonzero(lab >= 0)
    border = int(min(xs.min(), ys.min(), W - 1 - xs.max(), H - 1 - ys.max())) if used else None
    if png:
        import bpy
        rng = np.random.default_rng(1)
        pal = rng.uniform(0.25, 1.0, (int(lab.max()) + 2, 3))
        rgb = np.where(lab[..., None] >= 0, pal[np.maximum(lab, 0) % len(pal)], 0.08)
        img = bpy.data.images.new("_uvcheck", W, H, alpha=True)
        img.pixels.foreach_set(np.concatenate([rgb, np.ones((H, W, 1))], 2).astype(np.float32).ravel())
        img.filepath_raw = png; img.file_format = "PNG"; img.save()
        bpy.data.images.remove(img)
    res.update(overlap_px=overl, overlap_island_pct=round(100.0 * overl / max(used, 1), 3), pixel_pairs_closer_than_gap=close, gap_px=gap_px,
               min_gap_px=None if best is None else round(best, 2), border_px=border, sheet_fill=round(used / (W * H), 3),
               px_per_in=dict(min=round(float(dens.min()), 1), p5=round(float(np.percentile(dens, 5)), 1), median=round(float(np.median(dens)), 1),
                              p95=round(float(np.percentile(dens, 95)), 1), max=round(float(dens.max()), 1)) if ok3.any() else None)
    return res


# ------------------------------------------------------------------------------------------ the whole-file check
def run(names, root_name="VLM.Bake", stash=None, padding=None, thresh=None, exceptions=None, clear_names=None, png_dir=None,
        max_tris=120000, require_use_bake=True):
    """Check each named object. Returns (rows, fails). `exceptions` = {name: [what, ...]} where what in overlap|aniso|dstd|flip|gap|mask."""
    import bpy
    th = dict(THRESH, **(thresh or {}))
    exceptions = exceptions or {}
    clear_names = set(clear_names or [])
    sc = bpy.context.scene
    pad = padding if padding is not None else getattr(sc.vlmSettings, "padding", 1)
    gap_want = 2 * (pad + 1)
    border_want = pad + 1
    root = bpy.data.collections[root_name]
    direct = {o.name for c in root.children for o in c.objects}
    rows, fails, proxies = [], [], []

    def fail(n, what, msg):
        if what in exceptions.get(n, []):
            rows[-1].setdefault("excepted", []).append(f"{what}: {msg}")
        else:
            fails.append(f"{n}: {msg}")
            rows[-1].setdefault("failed", []).append(what)

    for n in names:
        o = bpy.data.objects.get(n)
        s = o.vlmSettings if o else None
        row = dict(name=n)
        rows.append(row)
        if o is None:
            fails.append(f"{n}: missing"); continue
        row.update(type=o.type, direct=n in direct, use_bake=bool(s.use_bake), w=s.bake_width, h=s.bake_height, mask=bool(s.bake_mask),
                   bake_to=bool(s.bake_to))
        if o.type != "MESH":
            fails.append(f"{n}: type {o.type} (the render baker cannot bake a curve)"); continue
        if not row["direct"]:
            fail(n, "direct", "not in a direct child collection of " + root_name)
        if require_use_bake and not row["use_bake"]:
            fail(n, "use_bake", "use_bake OFF")
        if row["bake_to"]:
            fail(n, "bake_to", "bake_to set")
        if not (s.bake_width > 0 and s.bake_height > 0):
            fail(n, "size", f"bake size {s.bake_width}x{s.bake_height}")
        src = o
        if uv_from_modifiers(o):          # UVMap is written by a GN modifier: check what VLM bakes (the evaluated mesh)
            src = eval_proxy(o); proxies.append(src); row["evaluated"] = True
        me = src.data
        row["layers"] = [u.name for u in me.uv_layers]
        row["render_layer"] = next((u.name for u in me.uv_layers if u.active_render), None)
        if LAYER not in me.uv_layers:
            fail(n, "uvmap", "no layer named exactly UVMap"); continue
        if stash and stash in me.uv_layers and row["render_layer"] != stash:
            fail(n, "stash", f"{stash} is not render-active (render layer {row['render_layer']})")
        W, H = int(s.bake_width), int(s.bake_height)
        try:
            st = object_stats(src, (max(W, 1), max(H, 1)))
        except Exception as e:  # noqa
            fail(n, "stats", f"stats failed {e!r}"); continue
        row.update(st)
        if not st["in_range"]:
            fail(n, "range", f"UVs outside 0..1 {st['uv_range']}")
        if st["overlap"] > th["overlap_pct"]:
            fail(n, "overlap", f"overlap {st['overlap']} % > {th['overlap_pct']}")
        if st["aniso"] > th["aniso"]:
            fail(n, "aniso", f"aniso {st['aniso']} > {th['aniso']}")
        if st["dstd"] > th["dstd"]:
            fail(n, "dstd", f"density spread {st['dstd']} stops > {th['dstd']}")
        if st["flip"] >= th["flip"]:
            fail(n, "flip", f"flipped share {st['flip']} >= {th['flip']}")
        if W > 0 and H > 0:
            tag = n.replace(" ", "_").replace(".", "_")
            rr = check(src, W, H, gap_px=gap_want, png=os.path.join(png_dir, tag + "_uvcheck.png") if png_dir else None, max_tris=max_tris)
            row["raster"] = rr
            if rr.get("raster_skipped"):
                row.setdefault("notes", []).append(rr["raster_skipped"])
            else:
                if rr["min_gap_px"] is not None:
                    fail(n, "gap", f"island gap {rr['min_gap_px']} px < {gap_want} (2 x (padding {pad} + 1)) at {W}x{H}")
                if rr["border_px"] is not None and rr["border_px"] < border_want:
                    fail(n, "gap", f"border {rr['border_px']} px < {border_want} at {W}x{H}")
        if n in clear_names and not row["mask"]:
            fail(n, "mask", "clear part without a bake mask")
    for px in proxies:
        drop_proxy(px)
    return rows, fails


def _arg(name, default=None, flag=False):
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if flag:
        return name in a
    return a[a.index(name) + 1] if name in a else default


def main():
    import bpy
    root = _arg("--root", "VLM.Bake")
    plan = json.load(open(_arg("--plan"))) if _arg("--plan") else None
    exceptions = dict((plan or {}).get("uvcheck_exceptions", {}))
    for n in (_arg("--allow-overlap") or "").split(","):
        if n:
            exceptions.setdefault(n, []).append("overlap")
    clear = set()
    if _arg("--objects"):
        names = _arg("--objects").split(",")
    elif plan and not _arg("--all-use-bake", flag=True):
        acts = ("unwrap-solid", "unwrap-rail", "keep-uv-use-bake", "already-baked", "mover-use-bake", "mover-unwrap")
        names = [o["name"] for o in plan["objects"] if o["action"] in acts and not o.get("bake_deferred")]
        clear = {o["name"] for o in plan["objects"] if o.get("clear")}
    else:
        names = sorted(o.name for o in bpy.data.collections[root].all_objects if o.vlmSettings.use_bake)
    if plan and not clear:
        clear = {o["name"] for o in plan["objects"] if o.get("clear")}
    stash = _arg("--stash") or (plan or {}).get("stash_layer")
    padding = int(_arg("--padding")) if _arg("--padding") else None
    png_dir = _arg("--png-dir")
    if png_dir:
        os.makedirs(png_dir, exist_ok=True)
    rows, fails = run(names, root, stash, padding, exceptions=exceptions, clear_names=clear, png_dir=png_dir,
                      max_tris=int(_arg("--max-raster-tris", "120000")), require_use_bake=not _arg("--no-require-use-bake", flag=True))
    print("UVCHECK objects", len(rows), "fails", len(fails))
    for f in fails:
        print("UVCHECK FAIL", f)
    if _arg("--json"):
        json.dump(dict(rows=rows, fails=fails), open(_arg("--json"), "w"), indent=1, default=str)
    print("UVCHECK", "PASS" if not fails else "FAIL")
    if fails:
        sys.exit(1)


if __name__ == "__main__":      # `blender --python vlm_uvcheck.py` runs as __main__; an import from another tool does not
    main()
