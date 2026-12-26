"""Skill copy (canonical from 2026-10-06; source TableC/blender/scripts/tc_sliver_lib.py). Table-agnostic.
TC sliver tooling, shared (the author, 2026-10-05): triangle-quality + UV-margin metrics and the planar-region re-triangulator. Run inside Blender."""
import math
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Vector, geometry
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# ---- metrics --------------------------------------------------------------------------------------------------------------------
MIN_ANGLE_DEG = 3.0      # "3-D sliver": min angle below this ...
ASPECT = 20.0            # ... or longest edge / smallest altitude above this
STREAK_LEN_PX = 6.0      # "texel streak": a UV triangle longer than this many sheet pixels ...
STREAK_ALT_PX = 1.0      # ... and thinner than this many pixels (it can only be painted by pixel-centre luck, so the margin fill bleeds a neighbour in)


def _tri_arrays(me):
    me.calc_loop_triangles()
    n = len(me.loop_triangles)
    t = np.empty(n * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", t)
    tl = np.empty(n * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("loops", tl)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3), t.reshape(-1, 3), tl.reshape(-1, 3)


def _shape(a, b, c):
    """(min angle deg, longest edge, smallest altitude, area) per triangle for points shaped (n, d)."""
    e = np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1), np.linalg.norm(a - c, axis=1)], 1)
    if a.shape[1] == 2:
        area = np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])) / 2
    else:
        area = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
    lo, hi = e.min(1), e.max(1)
    alt = 2 * area / np.maximum(hi, 1e-30)
    # smallest angle is opposite the shortest edge: sin(A) = 2*area / (e_i * e_j)
    mid = e.sum(1) - lo - hi
    sinA = np.clip(2 * area / np.maximum(hi * mid, 1e-30), 0, 1)
    ang = np.degrees(np.arcsin(sinA))                      # angle between the two longer edges = the smallest angle
    return ang, hi, alt, area


def tri_quality(me, sheet=None, uv_name="UVMap", edge_slots=(), flat_normals=()):
    """Counts on a triangulated mesh: dict(tris, sliver3d, streak_px, streak_edge, min_angle). `sheet` = (W, H) px for the texel-streak test;
    streak_edge = the streaks among triangles whose material slot is in edge_slots (the bevelled routed-edge band, which is one flat colour);
    streak_flat = the streaks among triangles facing along one of flat_normals (the plate faces, as opposed to the 0.4 mm rim bevel strips)."""
    co, vt, lt = _tri_arrays(me)
    n = len(vt)
    out = dict(tris=n, sliver3d=0, streak_px=0, streak_edge=0, streak_flat=0, min_angle=0.0)
    if not n:
        return out
    ang, hi, alt, area = _shape(co[vt[:, 0]], co[vt[:, 1]], co[vt[:, 2]])
    ok = area > 1e-14
    out["sliver3d"] = int((ok & ((ang < MIN_ANGLE_DEG) | (hi / np.maximum(alt, 1e-30) > ASPECT))).sum())
    out["min_angle"] = float(ang[ok].min()) if ok.any() else 0.0
    if sheet and uv_name in me.uv_layers:
        uv = np.empty(len(me.loops) * 2)
        me.uv_layers[uv_name].data.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2) * np.array(sheet, dtype=float)
        _, hi_p, alt_p, area_p = _shape(uv[lt[:, 0]], uv[lt[:, 1]], uv[lt[:, 2]])
        st = (area_p > 1e-9) & (hi_p > STREAK_LEN_PX) & (alt_p < STREAK_ALT_PX)
        out["streak_px"] = int(st.sum())
        if len(flat_normals):
            # only the streak triangles are tested, against the DISTINCT flat normals (a 354k-tri board with 15k flat regions made the full
            # tris x regions product 44 GB: Table F plywood, 2026-10-10), in chunks
            fn = np.unique(np.round(np.array(flat_normals, dtype=float), 5), axis=0)
            idx = np.where(st)[0]
            nflat = 0
            for c0 in range(0, len(idx), 20000):
                ii = idx[c0:c0 + 20000]
                nr = np.cross(co[vt[ii, 1]] - co[vt[ii, 0]], co[vt[ii, 2]] - co[vt[ii, 0]])
                nr /= np.maximum(np.linalg.norm(nr, axis=1, keepdims=True), 1e-30)
                nflat += int((np.abs(nr @ fn.T).max(1) > 0.9999).sum())
            out["streak_flat"] = nflat
        if edge_slots:
            mi = np.empty(n, dtype=np.int64)
            me.loop_triangles.foreach_get("material_index", mi)
            out["streak_edge"] = int((st & np.isin(mi, list(edge_slots))).sum())
    return out


def eval_mesh(o, dg):
    return o.evaluated_get(dg).to_mesh()


# ---- UV islands and the gap between them ----------------------------------------------------------------------------------------
def uv_islands(me, uv_name="UVMap"):
    """Per loop-triangle island id (faces joined when they share a vertex AT THE SAME UV point)."""
    me.calc_loop_triangles()
    n = len(me.loop_triangles)
    vt = np.empty(n * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("vertices", vt)
    vt = vt.reshape(-1, 3)
    tl = np.empty(n * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("loops", tl)
    tl = tl.reshape(-1, 3)
    uv = np.empty(len(me.loops) * 2)
    me.uv_layers[uv_name].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    key = {}
    node = np.empty((n, 3), dtype=np.int64)
    for i in range(n):
        for k in range(3):
            q = (int(vt[i, k]), round(float(uv[tl[i, k], 0]) * 1e5), round(float(uv[tl[i, k], 1]) * 1e5))
            node[i, k] = key.setdefault(q, len(key))
    par = list(range(len(key)))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for i in range(n):
        a, b, c = (find(int(x)) for x in node[i])
        par[b] = a
        par[find(c)] = find(a)
    root = np.array([find(int(node[i, 0])) for i in range(n)])
    _, isl = np.unique(root, return_inverse=True)
    return isl, uv, tl


def uv_gaps(me, sheet, uv_name="UVMap", sample_px=0.5):
    """(min gap between two islands in px, min distance of any island to the sheet border in px, n islands).
    Boundary edges of every island are sampled every `sample_px` and measured against the other islands' boundary segments."""
    isl, uv, tl = uv_islands(me, uv_name)
    nI = int(isl.max()) + 1 if len(isl) else 0
    wh = np.array(sheet, dtype=float)
    P = uv * wh
    cnt = {}
    for i in range(len(tl)):
        for k in range(3):
            a, b = int(tl[i, k]), int(tl[i, (k + 1) % 3])
            key = (isl[i],) + tuple(sorted((tuple(np.round(uv[a], 5)), tuple(np.round(uv[b], 5)))))
            cnt[key] = cnt.get(key, 0) + 1
    segs = [[] for _ in range(nI)]
    for key, c in cnt.items():
        if c == 1:
            a, b = np.array(key[1]) * wh, np.array(key[2]) * wh
            segs[key[0]].append((a, b))
    segs = [np.array(s).reshape(-1, 2, 2) for s in segs]
    border = float("inf")
    for s in segs:
        if len(s):
            p = s.reshape(-1, 2)
            border = min(border, float(min(p[:, 0].min(), p[:, 1].min(), (wh[0] - p[:, 0]).min(), (wh[1] - p[:, 1]).min())))
    # sample points along every island boundary
    pts = []
    for s in segs:
        out = []
        for a, b in s:
            m = max(1, int(np.linalg.norm(b - a) / sample_px))
            out.append(a + (b - a) * (np.arange(m + 1) / m)[:, None])
        pts.append(np.concatenate(out) if out else np.zeros((0, 2)))
    bb = [(s.reshape(-1, 2).min(0), s.reshape(-1, 2).max(0)) if len(s) else None for s in segs]
    best = float("inf")
    for i in range(nI):
        for j in range(nI):
            if i == j or bb[i] is None or bb[j] is None or len(segs[j]) == 0 or len(pts[i]) == 0:
                continue
            if np.any(bb[i][0] - bb[j][1] > best) or np.any(bb[j][0] - bb[i][1] > best):
                continue
            a, b = segs[j][:, 0], segs[j][:, 1]
            ab = b - a
            L2 = np.maximum((ab ** 2).sum(1), 1e-12)
            for ch in range(0, len(pts[i]), 400):
                p = pts[i][ch:ch + 400][:, None, :]
                t = np.clip(((p - a[None]) * ab[None]).sum(2) / L2[None], 0, 1)
                d = np.linalg.norm(p - (a[None] + ab[None] * t[..., None]), axis=2)
                best = min(best, float(d.min()))
    return best, border, nI


# ---- planar regions + re-triangulation -------------------------------------------------------------------------------------------
IN = 0.0254
SMIN = 0.04 * IN          # smallest triangle edge asked of the interior points
SMAX = 1.0 * IN           # largest
GROW = 0.6                # edge length grows by this per unit distance from the outline
FIX_ANGLE_DEG = 6.0       # a region is rebuilt when any of its triangles is thinner than this ...
FIX_MIN_FACES = 8         # ... and it has at least this many faces (side walls of a plate are a handful of quads)


def _uv_layers(bm):
    return [bm.loops.layers.uv[n] for n in bm.loops.layers.uv.keys()]


def planar_regions(bm, uvs, tol=1e-6):
    """Lists of faces: edge-connected, coplanar, same material, UV-continuous across every shared edge in every UV layer."""
    bm.faces.ensure_lookup_table()
    par = list(range(len(bm.faces)))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        f, g = e.link_faces
        if f.material_index != g.material_index or f.normal.dot(g.normal) < 1 - tol or f.smooth != g.smooth:
            continue
        if abs((g.verts[0].co - f.verts[0].co).dot(f.normal)) > 1e-5 * max(1e-3, (e.verts[0].co - e.verts[1].co).length):
            if abs((g.verts[0].co - f.verts[0].co).dot(f.normal)) > 1e-7:
                continue
        ok = True
        for v in e.verts:
            lf = next(l for l in f.loops if l.vert == v)
            lg = next(l for l in g.loops if l.vert == v)
            for uv in uvs:
                if (lf[uv].uv - lg[uv].uv).length > 1e-6:
                    ok = False
        if ok:
            par[find(f.index)] = find(g.index)
    out = {}
    for f in bm.faces:
        out.setdefault(find(f.index), []).append(f)
    return list(out.values())


def region_info(reg):
    """(normal, boundary loops as lists of BMVert, or None when the outline is not a set of simple loops)."""
    fs = set(reg)
    bedges = [e for f in reg for e in f.edges if sum(1 for h in e.link_faces if h in fs) == 1]
    adj = {}
    for e in bedges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    if any(len(x) != 2 for x in adj.values()):
        return None, None
    loops, seen = [], set()
    for e in bedges:
        if e in seen:
            continue
        v0 = e.verts[0]
        loop, v, cur = [v0], e.other_vert(v0), e
        seen.add(e)
        while v != v0:
            loop.append(v)
            cur = next(x for x in adj[v] if x != cur)
            seen.add(cur)
            v = cur.other_vert(v)
        loops.append(loop)
    n = Vector((0, 0, 0))
    for f in reg:
        n += f.normal * f.calc_area()
    return n.normalized(), loops


def _seg_dist(P, A, B):
    """Distance from points P (n,2) to the nearest of segments A->B (m,2); also the index of that segment."""
    AB = B - A
    L2 = np.maximum((AB ** 2).sum(1), 1e-18)
    dmin = np.full(len(P), np.inf)
    arg = np.zeros(len(P), dtype=np.int64)
    for s in range(0, len(P), 2000):
        p = P[s:s + 2000][:, None, :]
        t = np.clip(((p - A[None]) * AB[None]).sum(2) / L2[None], 0, 1)
        d = np.linalg.norm(p - (A[None] + AB[None] * t[..., None]), axis=2)
        a = d.argmin(1)
        dmin[s:s + 2000] = d[np.arange(len(a)), a]
        arg[s:s + 2000] = a
    return dmin, arg


def _inside(P, A, B):
    """Even-odd point-in-polygon for points P (n,2) against all outline segments (any number of loops)."""
    res = np.zeros(len(P), dtype=bool)
    x, y = P[:, 0], P[:, 1]
    for (ax, ay), (bx, by) in zip(A, B):
        if ay == by:
            continue
        m = (ay > y) != (by > y)
        xi = ax + (y - ay) * (bx - ax) / (by - ay)
        res ^= m & (x < xi)
    return res


def steiner_points(loops2d, smin=SMIN, smax=SMAX, grow=GROW):
    """Interior points with a graded spacing: ~ (nearest outline edge length) + grow * (distance to the outline), clamped smin..smax."""
    A = np.concatenate([np.array(l) for l in loops2d])
    B = np.concatenate([np.roll(np.array(l), -1, axis=0) for l in loops2d])
    seglen = np.linalg.norm(B - A, axis=1)
    lo, hi = A.min(0) - smin, A.max(0) + smin
    c = smin * 0.5
    xs, ys = np.arange(lo[0], hi[0], c), np.arange(lo[1], hi[1], c)
    gx, gy = np.meshgrid(xs, ys)
    P = np.c_[gx.ravel(), gy.ravel()]
    ins = _inside(P, A, B)
    d_all = np.zeros(len(P))
    arg_all = np.zeros(len(P), dtype=np.int64)
    d_all[ins], arg_all[ins] = _seg_dist(P[ins], A, B)
    # local feature size: the widest inscribed circle within reach (a strip 0.3 in wide has R = 0.15 however long its edges are)
    R = d_all.reshape(gx.shape)
    k = int(math.ceil(smax / c))
    for ax in (0, 1):
        pad = np.pad(R, [(k, k) if i == ax else (0, 0) for i in (0, 1)])
        R = np.max([np.take(pad, np.arange(j, j + R.shape[ax]), axis=ax) for j in range(2 * k + 1)], axis=0)
    R = R.ravel()
    P, d, arg, R = P[ins], d_all[ins], arg_all[ins], R[ins]
    s = np.clip(np.minimum(np.minimum(seglen[arg], smax) + grow * d, 1.4 * R), smin, smax)
    keep = d >= 0.55 * s
    P, d, s = P[keep], d[keep], s[keep]
    order = np.argsort(d, kind="stable")
    P, d, s = P[order], d[order], s[order]
    cell = 0.9 * smax
    grid = {}

    def put(p):
        grid.setdefault((int(p[0] // cell), int(p[1] // cell)), []).append((p[0], p[1]))
    for p in A:
        put(p)
    out = []
    for p, sp in zip(P, s):
        cx, cy = int(p[0] // cell), int(p[1] // cell)
        r2 = (0.9 * sp) ** 2
        if any((q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 < r2 for i in (-1, 0, 1) for j in (-1, 0, 1) for q in grid.get((cx + i, cy + j), ())):
            continue
        put(p)
        out.append(p)
    return np.array(out).reshape(-1, 2)


def _bary_lookup(pts, T2, Tuv):
    """For each point in pts (n,2): UV by barycentric interpolation in the triangle (T2 (m,3,2)) that contains it best. Tuv (m,3,2)."""
    a, b, c = T2[:, 0], T2[:, 1], T2[:, 2]
    v0, v1 = b - a, c - a
    d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
    den = np.maximum(d00 * d11 - d01 * d01, 1e-30)
    out = np.empty((len(pts), 2))
    for s in range(0, len(pts), 1000):
        p = pts[s:s + 1000]
        v2 = p[:, None, :] - a[None]
        d20, d21 = (v2 * v0[None]).sum(2), (v2 * v1[None]).sum(2)
        w1 = (d11[None] * d20 - d01[None] * d21) / den[None]
        w2 = (d00[None] * d21 - d01[None] * d20) / den[None]
        w0 = 1 - w1 - w2
        best = np.minimum(np.minimum(w0, w1), w2).argmax(1)
        r = np.arange(len(p))
        W0, W1, W2 = w0[r, best], w1[r, best], w2[r, best]
        out[s:s + 1000] = W0[:, None] * Tuv[best, 0] + W1[:, None] * Tuv[best, 1] + W2[:, None] * Tuv[best, 2]
    return out


def retriangulate(bm, reg, uvs, info=None, log=print):
    """Replace the triangulation of one planar region by a graded constrained-Delaunay one. Returns a dict of checks (before, after, area_ratio, uv_flips, uv_dev, min_angle) or None."""
    n, loops = info or region_info(reg)
    if loops is None:
        return None
    per = sum((a.co - b.co).length for lp in loops for a, b in zip(lp, lp[1:] + lp[:1]))
    if 2 * sum(f.calc_area() for f in reg) / max(per, 1e-9) < 3 * SMIN:      # a strip (plate side wall): nothing to fill
        return None
    o = reg[0].verts[0].co.copy()
    bx = (loops[0][1].co - loops[0][0].co)
    bx = (bx - n * bx.dot(n)).normalized()
    by = n.cross(bx)

    def to2(p):
        d = p - o
        return (d.dot(bx), d.dot(by))
    loops2d = [[to2(v.co) for v in lp] for lp in loops]
    # UV of the outline vertices (unique per vertex inside a UV-continuous region) and the old triangles for the lookup
    fs = set(reg)
    vuv = [{} for _ in uvs]
    for f in reg:
        for l in f.loops:
            for k, uv in enumerate(uvs):
                vuv[k][l.vert] = l[uv].uv.copy()
    tris = []
    for lt in bm.calc_loop_triangles():
        if lt[0].face in fs:
            tris.append(lt)
    T2 = np.array([[to2(l.vert.co) for l in lt] for lt in tris])
    Tuv = [np.array([[tuple(l[uv].uv) for l in lt] for lt in tris]) for uv in uvs]
    st = steiner_points(loops2d)
    allv = [v for lp in loops for v in lp]
    pts2 = [p for lp in loops2d for p in lp] + [tuple(p) for p in st]
    edges, faces, k0 = [], [], 0
    for lp in loops:
        idx = list(range(k0, k0 + len(lp)))
        faces.append(idx)
        edges += [(idx[i], idx[(i + 1) % len(idx)]) for i in range(len(idx))]
        k0 += len(lp)
    # holes: an inner loop is passed as a face of its own; the CDT 'inside' output uses even-odd nesting
    ov, oe, of, ovorig, _, _ = geometry.delaunay_2d_cdt([Vector(p) for p in pts2], edges, faces, 1, 1e-9)
    if len(ov) != len(pts2) or any(len(x) != 1 for x in ovorig[: len(allv)]):
        log(f"    CDT changed the vertex set ({len(pts2)} -> {len(ov)}): region skipped")
        return None
    sti = np.array(pts2[len(allv):]).reshape(-1, 2)
    nuv = [_bary_lookup(sti, T2, Tuv[k]) for k in range(len(uvs))] if len(sti) else [None] * len(uvs)
    mat, smooth = reg[0].material_index, reg[0].smooth
    before = len(tris)
    bmesh.ops.delete(bm, geom=list(reg), context="FACES_KEEP_BOUNDARY")
    vmap = {}
    for i, lst in enumerate(ovorig):
        j = lst[0]
        if j < len(allv):
            vmap[i] = allv[j]
        else:
            vmap[i] = bm.verts.new(o + bx * ov[i][0] + by * ov[i][1])
            for k in range(len(uvs)):
                vuv[k][vmap[i]] = Vector(nuv[k][j - len(allv)])
    A = np.concatenate([np.array(l) for l in loops2d])
    B = np.concatenate([np.roll(np.array(l), -1, axis=0) for l in loops2d])
    cen = np.array([(np.array(ov[f[0]]) + np.array(ov[f[1]]) + np.array(ov[f[2]])) / 3 for f in of])
    newf = []
    for f, keep in zip(of, _inside(cen, A, B)):         # the CDT fills every outline loop, holes included: even-odd drops the hole triangles
        if not keep:
            continue
        vs = [vmap[i] for i in f]
        a, b, c = [ov[i] for i in f]
        if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) < 0:
            vs.reverse()
        nf = bm.faces.new(vs)
        nf.material_index = mat
        nf.smooth = smooth
        for l in nf.loops:
            for k, uv in enumerate(uvs):
                l[uv].uv = vuv[k][l.vert]
        newf.append(nf)
    # ---- checks on what was built
    area_old = sum(0.5 * abs(np.cross(T2[i, 1] - T2[i, 0], T2[i, 2] - T2[i, 0])) for i in range(len(T2)))
    area_new = sum(f.calc_area() for f in newf)
    flips = 0
    for k, uv in enumerate(uvs):
        so = np.sign(np.cross(Tuv[k][:, 1] - Tuv[k][:, 0], Tuv[k][:, 2] - Tuv[k][:, 0]))
        sgn = 1.0 if (so > 0).sum() >= (so < 0).sum() else -1.0
        for f in newf:
            q = [l[uv].uv for l in f.loops]
            if sgn * ((q[1][0] - q[0][0]) * (q[2][1] - q[0][1]) - (q[1][1] - q[0][1]) * (q[2][0] - q[0][0])) < 0:
                flips += 1
    # fidelity: the same random points looked up in the old and in the new triangulation
    rng = np.random.default_rng(1)
    N2 = np.array([[to2(l.vert.co) for l in f.loops] for f in newf])
    pick = rng.integers(0, len(N2), 400)
    w = rng.random((400, 2))
    w = np.where(w.sum(1, keepdims=True) > 1, 1 - w, w)
    pts = N2[pick, 0] + w[:, :1] * (N2[pick, 1] - N2[pick, 0]) + w[:, 1:] * (N2[pick, 2] - N2[pick, 0])
    dev = 0.0
    for k, uv in enumerate(uvs):
        Nuv = np.array([[tuple(l[uv].uv) for l in f.loops] for f in newf])
        dev = max(dev, float(np.abs(_bary_lookup(pts, T2, Tuv[k]) - _bary_lookup(pts, N2, Nuv)).max()))
    ang = np.array([L_ang for L_ang in _shape(N2[:, 0], N2[:, 1], N2[:, 2])[0]])
    return dict(before=before, after=len(newf), area_ratio=area_new / max(area_old, 1e-30), uv_flips=flips, uv_dev=dev,
                min_angle=float(ang.min()), p5_angle=float(np.percentile(ang, 5)))
