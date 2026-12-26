"""Steel grain layout in the brushed-steel kit's UV convention (G21, VPX->VLM conversion; table-agnostic port of TC's `tc_steel1_lib.py`
grain_layout / bracket_layout / ball_side, the author 2026-10-06; generalised for the TableF pilot 2026-10-10). Runs inside Blender.

  grain_layout(objs, kind, path=None, path_objs=()) -> {obj name: (uv array per loop (n_loops, 2) in UV units, face class per polygon, report)}
        The kit convention (look.json "uv_convention"), measured in WORLD inches, 16 in per UV unit:
          deck faces (|nz| >= 0.5): U = arc length along the deck's own centreline (the ball's travel) / 16, V = signed lateral offset / 16;
          wall faces (|nz| <  0.5): U = developed length along the wall's own foot line / 16, V = height above the FLOOR TOP at that station / 16
                                    (floor = the group's deck under the wall, else the playfield top z 0, else the wall's own foot);
          compact pieces (entry plates) are sampled together with the ramp they sit on, so they take the ramp's stations, never their own axes.
        One call per group = per ramp / per guide straight (the sheet is grained BEFORE it is formed): pass the ramp's plates and walls
        together, a guide on its own. kind 'bracket': per planar patch, U along its longest in-plane axis (no ball travel).
  ball_side(o, cls, uv, env, deck=None, axis=None) -> per polygon True = channel-side wall face (the kit's wear slot).
  write_uv(o, uv, layer) -> create / overwrite the named UV layer (never the active / render layer); False when already identical.
  kit_checks(o, cls, problems, layer) -> the kit's own UV + slot checks (bs_apply_look.check_uv / check_slots) per face class on a temporary copy.
  apply_group(...)  -> grain layer + kit checks + materials (plain / wear slots) for one group; see vlm_apply_table.py for the caller.
Gotchas "A metal grain UV built per mesh COMPONENT" is why this exists: a naive per-mesh PCA runs the grain across ramp decks and up walls.
"""
import heapq
import math
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "tools", "vlm")))
sys.path.insert(0, HERE)
from vlm_common import W  # noqa: E402  (world matrix without the depsgraph)

IN = 0.0254
UVU = 16.0                  # inches per UV unit (kit)
SAMPLE = 0.15               # in, sample spacing on faces
LINK = 0.30                 # in, samples closer than this are neighbours
BIN = 0.30                  # in, centreline station spacing
EXT = 3.0                   # in, centreline extended past both ends (projection never clamps)
WALL_NZ = 0.5
RIM_H = 0.15                # in: a 'wall' sheet lower than this (or thinner on average: area / length) is a plate's cut edge (class 'rim'), not a wall the ball runs on
SLIVER_W = 0.04             # in: a face whose mean width (area / longest edge) is below this is a sheet-edge sliver (class 'rim')
CAP_W = 0.25                # in: a deck piece narrower than this is a wall's top cap / rolled edge (own line, class 'cap')
BALL_C = 0.531              # in, ball centre above the floor (kit WEAR_CENTER)
BALL_D = 1.0625
GAP = 0.01                  # in, mask offset behind the owner (TB / P1)


# ------------------------------------------------------------------------------------------------ mesh in world inches
def mesh_in(o):
    me = o.data
    M = np.array(W(o))
    nv = len(me.vertices)
    co = np.empty(nv * 3)
    me.vertices.foreach_get("co", co)
    P = (co.reshape(nv, 3) @ M[:3, :3].T + M[:3, 3]) / IN
    npoly = len(me.polygons)
    ls = np.empty(npoly, int)
    lt = np.empty(npoly, int)
    me.polygons.foreach_get("loop_start", ls)
    me.polygons.foreach_get("loop_total", lt)
    lv = np.empty(len(me.loops), int)
    me.loops.foreach_get("vertex_index", lv)
    N = np.zeros((npoly, 3))
    A = np.zeros(npoly)
    for i in range(npoly):
        V = P[lv[ls[i]:ls[i] + lt[i]]]
        n = np.zeros(3)
        for k in range(1, len(V) - 1):
            n += np.cross(V[k] - V[0], V[k + 1] - V[0])
        a = np.linalg.norm(n)
        A[i] = 0.5 * a
        N[i] = n / a if a > 1e-12 else 0
    me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    tv = np.empty(nt * 3, int)
    tp = np.empty(nt, int)
    me.loop_triangles.foreach_get("vertices", tv)
    me.loop_triangles.foreach_get("polygon_index", tp)
    return dict(P=P, ls=ls, lt=lt, lv=lv, N=N, A=A, tris=tv.reshape(-1, 3), tpoly=tp)


def face_class(m):
    return np.where(np.abs(m["N"][:, 2]) >= WALL_NZ, "deck", "wall")


def sample_faces(m, polys):
    """points on the given polygons, ~SAMPLE apart; returns (pts, poly index per point)."""
    pts, owner = [], []
    sel = np.zeros(len(m["A"]), bool)
    sel[list(polys)] = True
    for t, p in zip(m["tris"], m["tpoly"]):
        if not sel[p]:
            continue
        a, b, c = m["P"][t]
        area = 0.5 * np.linalg.norm(np.cross(b - a, c - a))
        if area < 1e-9:
            continue
        k = max(1, int(math.ceil(max(np.linalg.norm(b - a), np.linalg.norm(c - a), np.linalg.norm(c - b)) / SAMPLE)))
        for i in range(k + 1):
            for j in range(k + 1 - i):
                u, v = i / k, j / k
                pts.append(a + (b - a) * u + (c - a) * v)
                owner.append(p)
        pts.append((a + b + c) / 3)
        owner.append(p)
    return np.array(pts).reshape(-1, 3), np.array(owner, int)


def neighbours(X, r):
    """pairs (i, j, dist) of points within r (grid hash)."""
    cell = np.floor(X / r).astype(int)
    grid = {}
    for i, c in enumerate(map(tuple, cell)):
        grid.setdefault(c, []).append(i)
    off = [(a, b, c) for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1)] if X.shape[1] == 3 else [(a, b) for a in (-1, 0, 1) for b in (-1, 0, 1)]
    adj = [[] for _ in range(len(X))]
    for c, idx in grid.items():
        cand = []
        for o in off:
            cand += grid.get(tuple(np.add(c, o)), [])
        cand = np.array(cand)
        for i in idx:
            d = np.linalg.norm(X[cand] - X[i], axis=1)
            for j, dd in zip(cand[(d <= r) & (cand != i)], d[(d <= r) & (cand != i)]):
                adj[i].append((int(j), float(dd)))
    return adj


def clusters(adj):
    lab = -np.ones(len(adj), int)
    n = 0
    for s in range(len(adj)):
        if lab[s] >= 0:
            continue
        lab[s] = n
        st = [s]
        while st:
            a = st.pop()
            for b, _ in adj[a]:
                if lab[b] < 0:
                    lab[b] = n
                    st.append(b)
        n += 1
    return lab, n


def dijkstra(adj, seeds, members):
    dist = {s: 0.0 for s in seeds}
    h = [(0.0, s) for s in seeds]
    while h:
        d, a = heapq.heappop(h)
        if d > dist.get(a, 1e18):
            continue
        for b, w in adj[a]:
            if b in members and d + w < dist.get(b, 1e18):
                dist[b] = d + w
                heapq.heappush(h, (d + w, b))
    return dist


def _bins(X, Z, idx, d):
    nb = max(1, int(math.ceil(d.max() / BIN)))
    b = np.minimum((d / max(d.max(), 1e-9) * nb).astype(int), nb - 1)
    C_, F, T = [], [], []
    for k in range(nb):
        sel = idx[b == k]
        if len(sel) == 0:
            continue
        C_.append(X[sel].mean(0))
        F.append(Z[sel].min())
        T.append(Z[sel].max())
    return np.array(C_), np.array(F), np.array(T)


def _finish(C_, F, T, X, idx, trim=0.0):
    if trim > 0 and len(C_) >= 6:                            # drop the stations that fan out from a corner end point, keep >= 3
        cum = arclen(C_)
        keep = (cum >= trim) & (cum <= cum[-1] - trim)
        if keep.sum() >= 3:
            C_, F, T = C_[keep], F[keep], T[keep]
    if len(C_) >= 3:                                         # smooth [1 2 1]/4, ends kept
        S = C_.copy()
        S[1:-1] = 0.25 * C_[:-2] + 0.5 * C_[1:-1] + 0.25 * C_[2:]
        C_ = S
    if len(C_) == 1:                                         # a blob: principal axis through the centroid
        Y = X[idx] - X[idx].mean(0)
        ax = np.linalg.svd(Y, full_matrices=False)[2][0]
        C_ = np.array([C_[0] - ax * 0.5, C_[0] + ax * 0.5])
        F, T = np.repeat(F, 2), np.repeat(T, 2)
    t0 = C_[1] - C_[0]
    t1 = C_[-1] - C_[-2]
    t0 /= max(np.linalg.norm(t0), 1e-9)
    t1 /= max(np.linalg.norm(t1), 1e-9)
    C_ = np.vstack([C_[0] - t0 * EXT, C_, C_[-1] + t1 * EXT])
    F = np.concatenate([[F[0]], F, [F[-1]]])
    T = np.concatenate([[T[0]], T, [T[-1]]])
    return C_, F, T


def centreline(X, Z, adj, members):
    """X: plan or 3D coordinates used for the graph; Z: z of each sample. Geodesic distance from the far end point, binned; the stations
    within min(1.2 in, 20 %) of either end are dropped (they fan out from the end point's corner) and the line is extended straight.
    For thin strips (guides, walls, caps). Wide ramp decks take a traced path instead (grain_layout path=). Returns pts, foot / top z."""
    mem = set(members)
    d0 = dijkstra(adj, [members[0]], mem)
    a = max(d0, key=d0.get)
    dA = dijkstra(adj, [a], mem)
    idx = np.array(list(dA.keys()))
    d = np.array([dA[i] for i in idx])
    C_, F, T = _bins(X, Z, idx, d)
    C_, F, T = _finish(C_, F, T, X, idx, trim=min(1.2, 0.2 * d.max()))
    return dict(pts=C_, foot=F, top=T, n_bins=len(C_) - 2, length=float(d.max()))


def arclen(pts3):
    seg = np.linalg.norm(np.diff(pts3, axis=0), axis=1)
    return np.concatenate([[0.0], np.cumsum(seg)])


def project(Q, pts, cum):
    """nearest point on the polyline pts (same dimension as Q) for each row of Q; returns s (via cum), lateral signed (plan), seg index."""
    A = pts[:-1]
    B = pts[1:]
    AB = B - A
    L2 = np.maximum((AB ** 2).sum(1), 1e-12)
    t = np.clip(((Q[:, None, :] - A[None]) * AB[None]).sum(2) / L2[None], 0, 1)
    proj = A[None] + t[..., None] * AB[None]
    dd = ((Q[:, None, :] - proj) ** 2).sum(2)
    k = dd.argmin(1)
    tk = t[np.arange(len(Q)), k]
    s = cum[k] + tk * (cum[k + 1] - cum[k])
    pk = proj[np.arange(len(Q)), k]
    ab = AB[k]
    r = Q - pk
    lat = np.sign(ab[:, 0] * r[:, 1] - ab[:, 1] * r[:, 0]) * np.linalg.norm(r[:, :2], axis=1)
    return s, lat, k, tk


def floor_under(xy, z, deck_pts):
    """playfield-or-deck floor top under a wall point: the deck samples within 0.75 in in plan that lie no higher than the point's own
    foot + 0.3 in (so a wall's top cap is never its floor); else the playfield (z 0) if the foot is within 0.3 in of it; else the foot."""
    if deck_pts is not None and len(deck_pts):
        d = np.linalg.norm(deck_pts[:, :2] - xy, axis=1)
        sel = (d < 0.75) & (deck_pts[:, 2] <= z + 0.3)
        if sel.any():
            return float(np.median(deck_pts[sel, 2]))
    return 0.0 if z < 0.3 else float(z)


# ------------------------------------------------------------------------------------------------ grain layout
def grain_layout(objs, kind, path=None, path_objs=()):
    """objs: the objects of one group (a ramp + its plates + its walls, or one guide). Returns {name: (uv (nloops,2), cls, info)}."""
    ms = {o.name: mesh_in(o) for o in objs}
    out = {}
    if kind in ("bracket", "assembly"):
        for o in objs:
            out[o.name] = bracket_layout(ms[o.name])
        return out
    cls = {n: face_class(m) for n, m in ms.items()}
    # ---- decks: one centreline per linked cluster of deck samples over ALL objects of the group (plates join their ramp)
    dpts, downer, dobj = [], [], []
    for n, m in ms.items():
        p, ow = sample_faces(m, np.nonzero(cls[n] == "deck")[0])
        dpts.append(p)
        downer.append(ow)
        dobj += [n] * len(p)
    dpts = np.vstack(dpts) if dpts else np.zeros((0, 3))
    downer = np.concatenate(downer) if downer else np.zeros(0, int)
    dobj = np.array(dobj)
    deck_lines = []
    face_line = {}
    if path is not None:                                 # the ramp's traced centre path (plan); U = DEVELOPED length along it:
        pp = np.array(path, float)                         # z profile = the deck's top surface under the path every 0.1 in
        t0 = (pp[1] - pp[0]) / np.linalg.norm(pp[1] - pp[0])
        t1 = (pp[-1] - pp[-2]) / np.linalg.norm(pp[-1] - pp[-2])
        pp = np.vstack([pp[0] - t0 * EXT, pp, pp[-1] + t1 * EXT])
        dense = [pp[0]]
        for a_, b_ in zip(pp[:-1], pp[1:]):
            n_ = max(1, int(np.ceil(np.linalg.norm(b_ - a_) / 0.05)))
            dense += [a_ + (b_ - a_) * (i / n_) for i in range(1, n_ + 1)]
        pp = np.array(dense)
        verts, polys = [], []                              # the path objects' deck faces: z = first hit straight down
        for o_ in path_objs:
            if o_ not in ms:
                continue
            m_ = ms[o_]
            base = len(verts)
            verts += [Vector(v) for v in m_["P"]]
            polys += [tuple(base + v for v in m_["lv"][m_["ls"][f]:m_["ls"][f] + m_["lt"][f]]) for f in np.nonzero(cls[o_] == "deck")[0]]
        bvh = BVHTree.FromPolygons(verts, polys)
        zz = np.full(len(pp), np.nan)
        for i, q in enumerate(pp):
            h = bvh.ray_cast(Vector((q[0], q[1], 100.0)), Vector((0, 0, -1)), 200.0)
            if h[0] is not None:
                zz[i] = h[0].z
        ok = ~np.isnan(zz)
        zz = np.interp(np.arange(len(zz)), np.nonzero(ok)[0], zz[ok])
        cum = arclen(np.column_stack([pp, zz]))
        deck_lines.append(dict(pts=pp, cum=cum, z=zz, length=float(cum[-1]), n=0, area=0.0, width=9.9, compact=False, plan=True, traced=True))
    if len(dpts):
        adj = neighbours(dpts, LINK)
        if path is not None:                                 # traced group: other objects' deck pieces never join the ramp's cluster
            onp = np.isin(dobj, list(path_objs))
            adj = [[(j, w) for j, w in a_ if (onp[i] and onp[j]) or dobj[i] == dobj[j]] for i, a_ in enumerate(adj)]
        lab, nl = clusters(adj)
        cl_line = {}
        for c in range(nl):
            mem = list(np.nonzero(lab == c)[0])
            cl = centreline(dpts, dpts[:, 2], adj, mem)
            pts3 = cl["pts"]
            faces = {(dobj[i], int(downer[i])) for i in mem}
            area = float(sum(ms[o_]["A"][f_] for o_, f_ in faces))
            width = area / max(cl["length"], 1e-6)
            on_path = path is not None and all(o_ in path_objs for o_, _ in faces)
            if on_path and width >= CAP_W:                   # every deck piece of a traced ramp (plates, flaps too) takes the path
                cl_line[c] = 0
                continue
            compact = cl["length"] < 3.0 * width and width >= CAP_W
            if compact and path is not None:                 # a tab / flange that is not the ramp's deck: grain along its own long axis
                Y = dpts[mem] - dpts[mem].mean(0)
                ax = np.linalg.svd(Y, full_matrices=False)[2][0]
                pr = Y @ ax
                pts3 = dpts[mem].mean(0) + np.outer(np.array([pr.min() - EXT, pr.min(), pr.max(), pr.max() + EXT]), ax)
                compact = False
                tab = True
            else:
                tab = False
            deck_lines.append(dict(pts=pts3, cum=arclen(pts3), length=cl["length"], n=len(mem), area=area, width=width,
                                   compact=compact, plan=False, cap=width < CAP_W, tab=tab))
            cl_line[c] = len(deck_lines) - 1
        # compact pieces (entry plates, flaps) take the nearest elongated deck's stations, never their own axes
        major = [i for i, d_ in enumerate(deck_lines) if not d_["compact"] and d_["width"] > 0.5]
        for c in range(nl):
            i = cl_line[c]
            if deck_lines[i]["compact"] and major:
                mem = np.nonzero(lab == c)[0]
                cen = dpts[mem].mean(0)
                j = min(major, key=lambda k: np.linalg.norm(deck_lines[k]["pts"][:, :2] - cen[:2], axis=1).min())
                deck_lines[i]["attached_to"] = j
                cl_line[c] = j
            for k in np.nonzero(lab == c)[0]:
                face_line.setdefault((dobj[k], int(downer[k])), []).append(0 if (path is not None and dobj[k] in path_objs) else cl_line[c])
    # ---- walls: per object, wall SHEETS (faces joined at shared edges, horizontal normals within 45 deg: a corner splits), each with
    # its own foot line in plan
    wall_lines = {}
    for n, m in ms.items():
        wf = np.nonzero(cls[n] == "wall")[0]
        if not len(wf):
            continue
        key = np.round(m["P"] / 1e-4).astype(np.int64)
        vid = {}
        weld = np.array([vid.setdefault(tuple(k), len(vid)) for k in key])
        edge_f = {}
        for f in wf:
            vs = weld[m["lv"][m["ls"][f]:m["ls"][f] + m["lt"][f]]]
            for x, y in zip(vs, np.roll(vs, -1)):
                edge_f.setdefault((min(x, y), max(x, y)), []).append(f)
        hn = m["N"][:, :2] / np.maximum(np.linalg.norm(m["N"][:, :2], axis=1, keepdims=True), 1e-9)
        sheet = {f: -1 for f in wf}
        ns = 0
        nb_ = {f: [] for f in wf}
        for fs in edge_f.values():
            for x in fs:
                for y in fs:
                    if x != y and hn[x] @ hn[y] > math.cos(math.radians(45)):
                        nb_[x].append(y)
        for f0 in wf:
            if sheet[f0] >= 0:
                continue
            sheet[f0] = ns
            st = [f0]
            while st:
                x = st.pop()
                for y in nb_[x]:
                    if sheet[y] < 0:
                        sheet[y] = ns
                        st.append(y)
            ns += 1
        for c in range(ns):
            fsel = [f for f in wf if sheet[f] == c]
            p, ow = sample_faces(m, fsel)
            if not len(p):
                continue
            adj = neighbours(p[:, :2], LINK)
            mem = list(range(len(p)))
            lab, nl = clusters(adj)
            big = np.bincount(lab).argmax()
            for x in range(len(p)):
                if lab[x] != big:
                    adj[x].append((int(np.nonzero(lab == big)[0][0]), 1.0))
                    adj[int(np.nonzero(lab == big)[0][0])].append((x, 1.0))
            cl = centreline(p[:, :2], p[:, 2], adj, mem)
            pl = cl["pts"]
            foot = cl["foot"]
            flo = np.array([floor_under(pl[k], foot[k], dpts) for k in range(len(pl))])
            if len(flo) >= 3:
                flo[1:-1] = np.median(np.stack([flo[:-2], flo[1:-1], flo[2:]]), axis=0)
            p3 = np.column_stack([pl, foot])
            sh_area = float(m["A"][fsel].sum())
            rim = float(p[:, 2].max() - p[:, 2].min()) < RIM_H or sh_area / max(cl["length"], 0.05) < RIM_H   # low, or a thin cut edge
            wall_lines[(n, c)] = dict(pts=pl, cum=arclen(p3), floor=flo, length=cl["length"], n=len(mem), rim=rim)
            for i in range(len(p)):
                face_line.setdefault((n, int(ow[i])), []).append(("w", c))
    # ---- per loop
    for n, m in ms.items():
        P, ls, lt, lv = m["P"], m["ls"], m["lt"], m["lv"]
        uv = np.zeros((len(lv), 2))
        fcls = cls[n].copy().astype("<U5")
        fallback = 0
        stats = dict(deck_faces=int((cls[n] == "deck").sum()), wall_faces=int((cls[n] == "wall").sum()))
        for f in range(len(ls)):
            loops = np.arange(ls[f], ls[f] + lt[f])
            Q = P[lv[loops]]
            lines = face_line.get((n, f))
            if lines:
                keys = [str(x) for x in lines]
                line = lines[keys.index(max(set(keys), key=keys.count))]
            else:                                           # unsampled (tiny) face: the nearest line of its class
                c = Q.mean(0)
                if cls[n][f] == "wall" and any(k[0] == n for k in wall_lines):
                    best = min((k for k in wall_lines if k[0] == n), key=lambda k: np.abs(project(c[None, :2], wall_lines[k]["pts"], wall_lines[k]["cum"])[1]).min())
                    line = ("w", best[1])
                elif deck_lines:
                    line = min(range(len(deck_lines)), key=lambda i: np.linalg.norm(deck_lines[i]["pts"][:, :2] - c[:2], axis=1).min())
                else:
                    continue
            size = max(np.linalg.norm(Q[i] - Q[j]) for i in range(len(Q)) for j in range(i + 1, len(Q))) if len(Q) > 1 else 0.0
            if isinstance(line, tuple) and cls[n][f] == "deck":     # a deck face only reached by wall samples: use the nearest deck line
                if deck_lines:
                    line = min(range(len(deck_lines)), key=lambda i: np.linalg.norm(deck_lines[i]["pts"][:, :2] - Q.mean(0)[:2], axis=1).min())
            if isinstance(line, tuple):                     # wall
                W = wall_lines[(n, line[1])]
                if W.get("rim"):
                    fcls[f] = "rim"
                s, lat, k, tk = project(Q[:, :2], W["pts"], W["cum"])
                flo = W["floor"][k] + tk * (W["floor"][np.minimum(k + 1, len(W["floor"]) - 1)] - W["floor"][k])
                V = Q[:, 2] - flo
                if s.max() - s.min() > 1.5 * size + 0.05:
                    fallback += 1
                    c = Q.mean(0)
                    sc, _, kc, _ = project(c[None, :2], W["pts"], W["cum"])
                    t = W["pts"][kc[0] + 1] - W["pts"][kc[0]]
                    t = t / max(np.linalg.norm(t), 1e-9)
                    s = sc[0] + (Q[:, :2] - c[:2]) @ t
                uv[loops, 0] = s / UVU
                uv[loops, 1] = V / UVU
            else:                                           # deck
                D_ = deck_lines[line]
                if D_.get("cap"):
                    fcls[f] = "cap"
                elif D_.get("tab"):
                    fcls[f] = "tab"
                QQ = Q[:, :2] if D_["plan"] else Q
                s, lat, k, tk = project(QQ, D_["pts"], D_["cum"])
                if "z" in D_:                               # traced deck: V = developed distance across (a side fillet drops away)
                    zp = D_["z"][k] + tk * (D_["z"][np.minimum(k + 1, len(D_["z"]) - 1)] - D_["z"][k])
                    lat = np.sign(lat) * np.sqrt(lat ** 2 + (Q[:, 2] - zp) ** 2 * (np.abs(lat) > 0.05))
                if s.max() - s.min() > 1.5 * size + 0.05:
                    fallback += 1
                    c = QQ.mean(0)
                    sc, lc, kc, _ = project(c[None], D_["pts"], D_["cum"])
                    t = D_["pts"][kc[0] + 1] - D_["pts"][kc[0]]
                    t = t / max(np.linalg.norm(t), 1e-9)
                    l_ = np.array([-t[1], t[0]] + ([0.0] if len(t) == 3 else []))
                    l_ /= max(np.linalg.norm(l_), 1e-9)
                    s = sc[0] + (QQ - c) @ t
                    lat = lc[0] + (QQ - c) @ l_
                uv[loops, 0] = s / UVU
                uv[loops, 1] = lat / UVU
        stats["fallback_faces"] = fallback
        for f in range(len(ls)):                           # a sliver along an edge (a chamfer or the sheet's cut edge) is a rim, whatever its normal
            Q = P[lv[ls[f]:ls[f] + lt[f]]]
            longest = max(np.linalg.norm(Q[i] - Q[j]) for i in range(len(Q)) for j in range(i + 1, len(Q))) if len(Q) > 1 else 0.0
            if fcls[f] in ("deck", "wall") and m["A"][f] / max(longest, 1e-6) < SLIVER_W:
                fcls[f] = "rim"
        stats["cap_faces"] = int((fcls == "cap").sum())
        stats["rim_faces"] = int((fcls == "rim").sum())
        out[n] = (uv, fcls, stats)
    info = dict(deck_lines=[dict(length_in=round(d["length"], 2), width_in=round(d["width"], 2), samples=d["n"], attached_to=d.get("attached_to"),
                                 traced=d.get("traced", False), cap=d.get("cap", False)) for d in deck_lines],
                wall_lines={f"{k[0]}#{k[1]}": dict(length_in=round(v["length"], 2), samples=v["n"], floor_in=[round(float(v["floor"].min()), 3), round(float(v["floor"].max()), 3)])
                            for k, v in wall_lines.items()})
    for n in out:
        out[n][2]["group"] = info
    return out


def bracket_layout(m):
    P, ls, lt, lv, N = m["P"], m["ls"], m["lt"], m["lv"], m["N"]
    nf = len(ls)
    # edge adjacency between polygons
    edge_f = {}
    for f in range(nf):
        vs = lv[ls[f]:ls[f] + lt[f]]
        for a, b in zip(vs, np.roll(vs, -1)):
            edge_f.setdefault((min(a, b), max(a, b)), []).append(f)
    adj = [[] for _ in range(nf)]
    for fs in edge_f.values():
        for a in fs:
            for b in fs:
                if a != b:
                    adj[a].append(b)
    patch = -np.ones(nf, int)
    npch = 0
    for s in range(nf):
        if patch[s] >= 0:
            continue
        patch[s] = npch
        st = [s]
        while st:
            a = st.pop()
            for b in adj[a]:
                if patch[b] < 0 and N[a] @ N[b] > math.cos(math.radians(10)):
                    patch[b] = npch
                    st.append(b)
        npch += 1
    uv = np.zeros((len(lv), 2))
    for p in range(npch):
        fs = np.nonzero(patch == p)[0]
        loops = np.concatenate([np.arange(ls[f], ls[f] + lt[f]) for f in fs])
        Q = P[lv[loops]]
        n = N[fs].mean(0)
        n /= max(np.linalg.norm(n), 1e-9)
        Y = Q - Q.mean(0)
        Y2 = Y - np.outer(Y @ n, n)
        ax = np.linalg.svd(Y2, full_matrices=False)[2]
        u = ax[0]
        v = np.cross(n, u)
        uv[loops, 0] = (Y @ u) / UVU + 0.37 * p             # patches offset so the noise differs per patch
        uv[loops, 1] = (Y @ v) / UVU
    return uv, np.array(["plain"] * nf), dict(patches=int(npch))


# ------------------------------------------------------------------------------------------------ ball side (wear slot)
def env_bvh(objs, pad=1.6, collection="VLM.Bake", exclude_prefix=("INS ", "TXT ", "KIT ", "Playfield"), exclude=()):
    """BVH (world inches) of the `collection` meshes near the given objects (base meshes, no modifiers). The playfield / insert parts are left out
    (exclude_prefix): the ball-side test looks for obstacles AT BALL HEIGHT above the floor."""
    lo = np.full(3, 1e9)
    hi = np.full(3, -1e9)
    for o in objs:
        P = mesh_in(o)["P"]
        lo, hi = np.minimum(lo, P.min(0)), np.maximum(hi, P.max(0))
    lo -= pad
    hi += pad
    verts, polys = [], []
    for o in bpy.data.collections[collection].all_objects:
        if o.type != "MESH" or o.hide_render or o.name.startswith(tuple(exclude_prefix)) or o.name in exclude:
            continue
        if "tc_pose" in o:                       # turntable pose copies / spinner back (TCPoses): not physically there
            continue
        bb = np.array([np.array(W(o)) @ np.array([*c, 1.0]) for c in o.bound_box])[:, :3] / IN
        if (bb.max(0) < lo).any() or (bb.min(0) > hi).any():
            continue
        m = mesh_in(o)
        base = len(verts)
        verts += [Vector(p) for p in m["P"]]
        polys += [tuple(base + v for v in m["lv"][m["ls"][f]:m["ls"][f] + m["lt"][f]]) for f in range(len(m["ls"]))]
    return BVHTree.FromPolygons(verts, polys)


LIM = 6.0                   # in, free-distance probe for the narrower-side proxy
AMBIG = 0.25                # in, two free distances closer than this are a tie
DECK_OFF = 0.3              # in, how far beside a wall face the deck-under test looks


def deck_bvh(layout_items):
    """BVH (world inches) of the DECK-class faces of a group's objects (layout_items: [(object, cls)]) = the ramp floor the ball rolls on."""
    verts, polys = [], []
    for o, cls in layout_items:
        m = mesh_in(o)
        base = len(verts)
        verts += [Vector(p) for p in m["P"]]
        polys += [tuple(base + v for v in m["lv"][m["ls"][f]:m["ls"][f] + m["lt"][f]]) for f in range(len(m["ls"])) if cls[f] in ("deck", "cap")]
    return BVHTree.FromPolygons(verts, polys) if polys else None


def ball_side(o, cls, uv, env, deck=None, axis=None, stats=None):
    """True per polygon = channel-side wall face (wear slot).  Every thin wall (a face with its twin <= 0.15 in behind) wears on exactly ONE face.
    Which face (TC FIXBATCH 2026-10-08), by what the object is:
      axis=(x,y) in : the face whose normal points toward the axis (turntable ring: the disc is inside, the ball rolls on it);
      deck=BVH      : (ramps) the face with the ramp's own deck under the point 0.3 in beside it, along its normal (the ball rolls on the
                      deck, so the deck side of a wall is the ball side; it needs no 'open' test: the channel is narrower than a ball + 0.04);
      neither       : (orbit / lane guides, no deck of their own) the 'open' test as before, then the side with the NEARER obstacle (<= 6 in,
                      at ball height) is the lane the ball runs in (between the guide and the outer wall / rail); the other side is the open
                      playfield.  A tie (< 0.25 in) or two open fields wears NEITHER face of the pair (counted in stats['ambiguous']).
    Single-surface walls (no twin) keep the old rule: either side."""
    m = mesh_in(o)
    P, ls, lt, lv, N = m["P"], m["ls"], m["lt"], m["lv"], m["N"]
    own = BVHTree.FromPolygons([Vector(p) for p in P], [tuple(lv[ls[f]:ls[f] + lt[f]]) for f in range(len(ls))])
    res = np.zeros(len(ls), bool)
    st = dict(walls=0, twin=0, single=0, ambiguous=0, old_open=0)
    for f in range(len(ls)):
        if cls[f] != "wall":
            continue
        loops = np.arange(ls[f], ls[f] + lt[f])
        Q = P[lv[loops]]
        c = Q.mean(0)
        floor = c[2] - uv[loops, 1].mean() * UVU
        z = min(max(floor + BALL_C, Q[:, 2].min() + 0.02), Q[:, 2].max() - 0.02)
        h = Vector((N[f][0], N[f][1], 0.0))
        if h.length < 1e-6:
            continue
        h.normalize()
        p = Vector((c[0], c[1], z))
        st["walls"] += 1
        bh = own.ray_cast(p - h * 0.003, -h, 0.15)[0]
        if bh is None:                                              # the twin may not reach ball height (sloped / short face): look from the face centre too
            bh = own.ray_cast(Vector(c) - h * 0.003, -h, 0.15)[0]
            if bh is not None:
                p = Vector(c)
        back = bh is not None
        thick = (p - bh).length if back else 0.0
        hp = env.ray_cast(p + h * 0.003, h, LIM)[0]
        hn = env.ray_cast(p - h * (thick + 0.02), -h, LIM)[0]      # the far side: start beyond the wall's own twin face
        open_pos = env.ray_cast(p + h * 0.003, h, BALL_D * 1.04)[0] is None
        open_neg = env.ray_cast(p - h * (thick + 0.02), -h, BALL_D * 1.04)[0] is None
        if not back and deck is not None:                           # ramp: the deck side is the ball side, twin or not (a lone face pointing outward wears nothing)
            st["single"] += 1
            q = Vector((c[0], c[1], z)) + h * DECK_OFF
            res[f] = deck.ray_cast(Vector((q.x, q.y, floor + 0.6)), Vector((0, 0, -1)), 1.2)[0] is not None
            continue
        if not back:
            st["single"] += 1
            res[f] = open_pos or open_neg
            continue
        st["twin"] += 1
        if axis is not None:
            res[f] = (h.x * (axis[0] - c[0]) + h.y * (axis[1] - c[1])) > 0
        elif deck is not None:
            q = Vector((c[0], c[1], z)) + h * DECK_OFF
            res[f] = deck.ray_cast(Vector((q.x, q.y, floor + 0.6)), Vector((0, 0, -1)), 1.2)[0] is not None
        else:
            if not open_pos:
                res[f] = False
                continue
            dp = (hp - p).length if hp is not None else LIM
            dn = (hn - p).length if hn is not None else LIM
            if hn is None and hp is None or abs(dp - dn) < AMBIG:
                st["ambiguous"] += 1
                res[f] = False                     # tie: neither face (counted); never both
            else:
                res[f] = dp < dn
    if stats is not None:
        stats.update(st)
    return res




# ================================================================================================ UV layer + kit checks + materials
def write_uv(o, uv, layer):
    """Create (never touching the active / render layers) or overwrite the named UV layer. Returns 'created' | 'changed' | None (identical)."""
    me = o.data
    lay = me.uv_layers.get(layer)
    created = False
    if lay is None:
        act, ren = me.uv_layers.active, [u.name for u in me.uv_layers if u.active_render]
        lay = me.uv_layers.new(name=layer)
        me.uv_layers.active = act
        for u in me.uv_layers:
            u.active_render = u.name in ren
        created = True
    old = np.empty(len(me.loops) * 2)
    lay.data.foreach_get("uv", old)
    new = uv.astype(np.float32).astype(np.float64).reshape(-1)
    if not created and np.allclose(old, new, atol=1e-6):
        return None
    lay.data.foreach_set("uv", new)
    me.update()
    return "created" if created else "changed"


def kit_checks(o, cls, problems, bs):
    """The kit's own UV checks (`bs_apply_look.check_uv`) per face class on a temporary copy (base mesh) carrying only those faces:
    decks as 'floor', walls as 'wall'; caps / rims / tabs / plain (brackets) only check the texel density. `bs.set_uv_layer(layer)` first."""
    infos = {}
    for c, role in (("deck", "floor"), ("wall", "wall"), ("plain", "floor"), ("cap", "floor"), ("rim", "floor"), ("tab", "floor")):
        sel = cls == c
        if not sel.any():
            continue
        me = o.data.copy()
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if not sel[f.index] or f.calc_area() < 1e-10], context="FACES")   # zero-area faces cover no pixel
        bm.to_mesh(me)
        bm.free()
        tmp = bpy.data.objects.new("_bsgrain_check_" + o.name, me)
        bpy.context.scene.collection.objects.link(tmp)
        tmp.matrix_world = W(o)
        bpy.context.view_layer.update()
        p = []
        try:
            if c in ("plain", "cap", "rim", "tab"):       # a bracket, a wall's top cap, a plate's cut edge, a mounting tab: no ball on it
                f = bs.uv_frames(tmp)
                lu = np.linalg.norm(f["dpdu"], axis=1)
                lv = np.linalg.norm(f["dpdv"], axis=1)
                infos[c] = dict(texel_in_per_uv_u=round(bs.wmedian(lu, f["area"]), 2), texel_in_per_uv_v=round(bs.wmedian(lv, f["area"]), 2),
                                travel="n/a (" + {"plain": "bracket", "cap": "wall top cap", "rim": "plate edge", "tab": "mounting tab"}[c] + ")")
                for nm, m in (("U", infos[c]["texel_in_per_uv_u"]), ("V", infos[c]["texel_in_per_uv_v"])):
                    if c != "rim" and abs(m / bs.IN_PER_UV - 1) > 0.1:     # a cut edge is a few thou thick: its V density means nothing
                        p.append(f"{o.name} ({c}): texel density {nm} {m} in per UV unit")
            else:
                infos[c] = bs.check_uv(tmp, role, "auto", p)
                cant = [x for x in p if "cannot find the travel direction" in x]
                if cant and c == "deck":                      # a short straight strip (few faces): --travel = its long axis
                    p = [x for x in p if x not in cant]
                    m = mesh_in(o)
                    V = np.vstack([m["P"][m["lv"][m["ls"][f]:m["ls"][f] + m["lt"][f]]] for f in np.nonzero(sel)[0]])
                    ax = np.linalg.svd(V - V.mean(0), full_matrices=False)[2][0]
                    infos[c] = bs.check_uv(tmp, role, ",".join(f"{x:.5f}" for x in ax), p)
                    infos[c]["travel_given"] = [round(float(x), 4) for x in ax]
        except bs.Refused as ex:
            p.append(str(ex))
        finally:
            bpy.data.objects.remove(tmp)
            bpy.data.meshes.remove(me)
        problems += [x.replace("_bsgrain_check_", "") + f" [{c} faces]" for x in p]
    return infos


def pick_kind(o, deck_share_min=0.25, foot_tol=0.3):
    """'ramp' (an up-facing deck the ball rolls on, with the object's walls rising from it) or 'guide' (walls only / stand-alone strips and blocks:
    their top and bottom are not a floor). Ramp iff the up-facing deck area share >= deck_share_min AND the deck sits at the walls' foot (within
    foot_tol in): a block's top is a tall cap, not a floor."""
    m = mesh_in(o)
    cls = face_class(m)
    up = (cls == "deck") & (m["N"][:, 2] > 0)
    wall = cls == "wall"
    tot = float(m["A"].sum()) or 1.0
    if not up.any() or not wall.any() or float(m["A"][up].sum()) / tot < deck_share_min:
        return "guide"
    zf = lambda f: m["P"][m["lv"][m["ls"][f]:m["ls"][f] + m["lt"][f]]][:, 2]  # noqa: E731
    deck_z = float(np.median([zf(f).mean() for f in np.nonzero(up)[0]]))
    foot_z = float(np.median([zf(f).min() for f in np.nonzero(wall)[0]]))
    return "ramp" if abs(deck_z - foot_z) <= foot_tol else "guide"
