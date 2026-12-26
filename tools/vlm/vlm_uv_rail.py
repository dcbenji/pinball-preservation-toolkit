"""Skill copy (canonical from 2026-10-06; source TableC/blender/scripts/tc_uv_rail.py, the author / Bake2k-P1). Table-agnostic:
needs the bake camera object (default "VPX Camera", --camera NAME). README.md in this folder.

Metal wire rail / wireform UV unwrap (the user's rule 2026-10-04): every rail splays out flat into one clean metallic strip.

Re-runnable, parametric; works on the LIVE file in memory and NEVER saves unless --save (needs the save lock, see THREAD-RULES).

    B=/Applications/Blender.app/Contents/MacOS/Blender
    $B -b <table>-VLM.blend --python vlm_uv_rail.py -- \
        --objects RightWireRail --out blender/uv/exemplar [--sheet-w 4096] [--density 0] [--margin 5] [--no-pin] [--images]
    ... --save   (writes UVMap into the open blend after a backup; refuses without <blend dir>/.vlm.lock.d/owner)

Method (per loose component of the mesh; a wire = a tube with two flat end caps, possibly with welded cross-struts):
  1. caps   : planar n-gon (>= 8 sides) = a tube end (CAP_VALENCE3 can demand valence-3 vertices).  Each cap ring is cut (seam) so
              caps are their own tiny islands (flat chamfered ends, hidden in practice).
  2. seam   : Dijkstra from one trunk cap to the other (trunk = the two caps farthest apart along the surface) with edge cost
              length * (BASE + K * facing^2), facing = how much the vertex normal points at the bake camera (0 = away, 1 = at),
              plus RINGPEN for edges that go round a ring.  The cut runs along the UNDERSIDE / back of the tube; every other
              cap gets a branch from the nearest seam vertex (welded struts), same cost.
  3. pins   : every vertex on the trunk tube surface is pinned: u = arc length along the centre line, v = angle round it measured
              FROM THE SEAM PATH x tube radius.  Centre line = seam path moved inward by the radius, refined with median ring
              centroids of the vertices that hug it (welded struts are left out); u is the projection onto that polyline, so it
              does not depend on the mesh's ring topology (it is staggered / spiral in places).  Vertices far off the tube stay
              free.  Components with more than MAX_BRANCH_PIN branches (fused wire networks) are not pinned (plain conformal).
  4. unwrap : Blender LSCM (conformal) on the cut mesh with those pins: straight strips however much the wire bends in 3D.
  5. layout : each island scaled to one pixel density (uv units = inches), rotated long side along u, shelf-packed into a
              W x H px sheet (H rounded up to 64), margin px between islands (VLM pads nest islands by padding + 1).
Outputs (with --out): <obj>_uv.png (layout), <obj>_uv_report.json, and with --images checker renders (Workbench: top, underside, close-ups).
Components with no caps (junction blobs, loops) fall back to Smart UV Project and are listed in the report (needs a human look).
"""
import heapq
import json
import math
import os
import sys

import bmesh
import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vlm_common as C  # noqa: E402

IN = 0.0254
CAMERA = "VPX Camera"
LAYER = "UVMap"
SEAMS = {}                                # object name -> seam segments (world inches + normals) of the last unwrap, for the renders
CAP_VALENCE3 = 0.0                        # share of a cap's vertices that must have valence 3 (0 = any planar n-gon >= 8 sides)
MAX_BRANCH_PIN = 99                        # components with more branches than this are unwrapped conformal but not straightened
RINGPEN = 100.0                           # trunk seam: an edge that goes AROUND a ring costs this much extra (inch-equivalents): the cut stays on one length line
BASE, K = 0.15, 8.0                       # seam cost = length * (BASE + K * facing^2)


def W(o):
    return (W(o.parent) @ o.matrix_parent_inverse @ o.matrix_basis) if o.parent else o.matrix_basis.copy()


def args():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    d = {"objects": [], "out": None, "sheet_w": 4096, "density": 0.0, "margin": 5, "pin": True, "images": False,
         "save": False, "cam": None, "debug": False, "zooms": [], "pow2": False}
    i = 0
    while i < len(a):
        t = a[i]
        if t == "--objects":
            d["objects"] = a[i + 1].split(","); i += 1
        elif t == "--out":
            d["out"] = a[i + 1]; i += 1
        elif t == "--sheet-w":
            d["sheet_w"] = int(a[i + 1]); i += 1
        elif t == "--density":
            d["density"] = float(a[i + 1]); i += 1
        elif t == "--margin":
            d["margin"] = int(a[i + 1]); i += 1
        elif t == "--camera":                                # bake camera object (default VPX Camera)
            global CAMERA
            CAMERA = a[i + 1]; i += 1
        elif t == "--no-pin":
            d["pin"] = False
        elif t == "--images":
            d["images"] = True
        elif t == "--zoom":                                  # canvas inches: x,y,z,half-extent,name   (repeatable)
            d["zooms"].append(a[i + 1]); i += 1
        elif t == "--pow2":
            d["pow2"] = True
        elif t == "--debug":
            d["debug"] = True
        elif t == "--save":
            d["save"] = True
        i += 1
    return d


# ------------------------------------------------------------------ graph helpers
def components(bm):
    seen, out = set(), []
    for v in bm.verts:
        if v.index in seen:
            continue
        st, comp = [v], []
        seen.add(v.index)
        while st:
            x = st.pop()
            comp.append(x)
            for e in x.link_edges:
                y = e.other_vert(x)
                if y.index not in seen:
                    seen.add(y.index)
                    st.append(y)
        out.append(comp)
    return out


MAX_CAP_R_IN = 0.5                        # a tube end is a wire cross-section: mean radius <= this (inches)
MIN_CAP_SIDES = 8                         # a tube end n-gon has at least this many sides (TC rollover wires: 7; set by the caller)
CAP_ROUND = 1.5                           # in-plane extent ratio (sqrt of the 2 in-plane eigenvalues) of a round ring


def _ring_shape(pts):
    """(mean radius, out-of-plane / radius, roundness) of a planar point ring, pts in LOCAL units."""
    c = pts.mean(0)
    Q = pts - c
    if len(Q) < 3:
        return 0.0, 1e9, 1e9
    w, V = np.linalg.eigh(Q.T @ Q)
    r = float(np.linalg.norm(Q, axis=1).mean())
    planar = float(np.abs(Q @ V[:, 0]).max()) / max(r, 1e-12)
    rnd = math.sqrt(max(w[2], 1e-30) / max(w[1], 1e-30))
    return r, planar, rnd


def is_round_ngon(f):
    if len(f.verts) < MIN_CAP_SIDES:
        return False
    r, planar, rnd = _ring_shape(np.array([v.co[:] for v in f.verts]))
    return rnd <= CAP_ROUND


def is_cap(f, P=None):
    """Planar, ROUND n-gon (>= 8 sides, in-plane extent ratio <= CAP_ROUND, mean radius <= MAX_CAP_R_IN when world points P are given).
    Long planar strips (dissolved straight runs: Table F LW 8-gons 2.8 in 'radius') are NOT caps."""
    if len(f.verts) < MIN_CAP_SIDES or sum(len(v.link_edges) == 3 for v in f.verts) < CAP_VALENCE3 * len(f.verts):
        return False
    pts = np.array([v.co[:] for v in f.verts])
    r, planar, rnd = _ring_shape(pts)
    if planar >= 0.02 or rnd > CAP_ROUND:
        return False
    if P is not None:
        rw = float(np.linalg.norm(np.array([P[v.index] for v in f.verts]) - np.mean([P[v.index] for v in f.verts], 0), axis=1).mean())
        if rw > MAX_CAP_R_IN:
            return False
    return True


class VCap:
    """An OPEN tube end: a simple closed boundary-edge loop that is planar, round and wire-sized. Quacks like a cap face for
    unwrap_object / tube_pins (.verts, .edges, .index); its index is negative so it never matches a real face index."""
    def __init__(self, verts, edges, index):
        self.verts, self.edges, self.index = verts, edges, index


def boundary_caps(comp, P, start_index):
    vset = {v.index for v in comp}
    bnd = {e for v in comp for e in v.link_edges if e.is_boundary}
    adj = {}
    for e in bnd:
        a, b = e.verts
        adj.setdefault(a.index, []).append((b, e))
        adj.setdefault(b.index, []).append((a, e))
    seen, out = set(), []
    for e0 in bnd:
        if e0.verts[0].index in seen:
            continue
        loopv, loope, st = [], set(), [e0.verts[0]]
        seen.add(e0.verts[0].index)
        while st:
            x = st.pop()
            loopv.append(x)
            for y, e in adj.get(x.index, []):
                loope.add(e)
                if y.index not in seen:
                    seen.add(y.index)
                    st.append(y)
        if len(loopv) < 6 or any(len(adj[v.index]) != 2 for v in loopv):
            continue
        pts = np.array([P[v.index] for v in loopv])
        r, planar, rnd = _ring_shape(pts)
        if planar < 0.05 and rnd <= CAP_ROUND and r <= MAX_CAP_R_IN:
            out.append(VCap(loopv, list(loope), start_index - len(out)))
    return out


def dijkstra(sources, vset, cost, targets=None):
    dist = {s.index: 0.0 for s in sources}
    prev = {}
    pq = [(0.0, s.index, s) for s in sources]
    heapq.heapify(pq)
    while pq:
        d, _, v = heapq.heappop(pq)
        if d > dist.get(v.index, 1e30):
            continue
        if targets is not None and v.index in targets:
            return v, dist, prev
        for e in v.link_edges:
            w = e.other_vert(v)
            nd = d + cost(e)
            if nd < dist.get(w.index, 1e30):
                dist[w.index] = nd
                prev[w.index] = (v, e)
                heapq.heappush(pq, (nd, w.index, w))
    return None, dist, prev


def path_edges(end, prev, bm):
    es, v = [], end
    while v.index in prev:
        p, e = prev[v.index]
        es.append(e)
        v = p
    return es, v                                    # v = the source vertex reached


def tube_pins(bm, P, Nw, comp, capA, capB, trunk_path_verts, cap_face_idx, info):
    """Pins every vertex that sits on the trunk tube surface: u = arc length along the tube's centre line, v = angle round it
    (from the seam, times the radius).  The centre line is the seam path moved inward by the tube radius (robust against
    spiral / staggered ring topology and welded struts); vertices far off the tube (welded struts, junctions) stay free and LSCM
    fills them conformally between the pinned ones."""
    idx = {v.index: k for k, v in enumerate(comp)}
    X = np.array([P[v.index] for v in comp])
    R0 = float(np.mean([np.linalg.norm(P[v.index] - np.mean([P[w.index] for w in capA.verts], 0)) for v in capA.verts]))
    sp0 = [idx[i] for i in trunk_path_verts if i in idx]                   # seam path A -> B (along the underside of the tube)
    # centre line = the seam path moved inward along the vertex normal by the tube radius: exact on the trunk whatever welded
    # struts hang off it (a harmonic / chunked centre line is dragged around by them), then smoothed against the spiral wander
    cs = np.array([X[k] - R0 * Nw[comp[k].index] for k in sp0])
    for _ in range(8):
        cs[1:-1] = 0.25 * cs[:-2] + 0.5 * cs[1:-1] + 0.25 * cs[2:]
    keep = np.concatenate([[True], np.linalg.norm(np.diff(cs, axis=0), axis=1) > 1e-6])
    cs = cs[keep]
    if len(cs) < 3:
        info['pin_skipped'] = 'trunk path too short'
        return []
    def polyline(cs_):
        seg_ = np.linalg.norm(np.diff(cs_, axis=0), axis=1)
        return seg_, np.concatenate([[0.0], np.cumsum(seg_)])

    def make_project(cs_):
        seg_, S_ = polyline(cs_)
        A0_, A1_ = cs_[:-1], cs_[1:]
        D_ = A1_ - A0_
        D2_ = np.maximum((D_ * D_).sum(1), 1e-18)

        def project_(Q):
            t = np.clip(((Q[:, None, :] - A0_[None]) * D_[None]).sum(2) / D2_[None], 0, 1)
            pt = A0_[None] + t[..., None] * D_[None]
            d2 = ((Q[:, None, :] - pt) ** 2).sum(2)
            k = np.argmin(d2, axis=1)
            r = np.arange(len(Q))
            return (S_[:-1][k] + t[r, k] * seg_[k], pt[r, k], D_[k] / np.maximum(np.linalg.norm(D_[k], axis=1, keepdims=True), 1e-12),
                    np.sqrt(d2[r, k]))
        return project_
    # refine: ring-like chunks of the vertices that hug the rough centre line (welded struts and branches are left out), median centroids
    s_r, _, _, d_r = make_project(cs)(X)
    hug = np.where(d_r < 2.0 * R0)[0]
    hug = hug[np.argsort(s_r[hug])]
    nb = max(8, len(hug) // len(capA.verts))
    chunks = np.array_split(hug, nb)
    cs = np.array([np.median(X[c], axis=0) for c in chunks])
    for _ in range(2):
        cs[1:-1] = 0.25 * cs[:-2] + 0.5 * cs[1:-1] + 0.25 * cs[2:]
    seg, S = polyline(cs)
    project = make_project(cs)
    Sx, Cx, Ax, _d = project(X)
    Wv = X - Cx
    Wp = Wv - (Wv * Ax).sum(1, keepdims=True) * Ax
    rho = np.linalg.norm(Wp, axis=1)
    near = np.abs(rho - R0) < 0.35 * R0
    R = float(np.median(rho[near])) if near.any() else R0
    # reference direction = the seam path's radial direction at the same position along the tube
    sp = [idx[i] for i in trunk_path_verts if i in idx]                    # seam path, ordered A -> B
    su = np.maximum.accumulate(Sx[sp])
    su = su + np.arange(len(su)) * 1e-9
    sr = np.array([Wp[k] / max(rho[k], 1e-12) for k in sp])
    for _ in range(3):                                                       # smooth the reference direction along the seam
        sr[1:-1] = 0.25 * sr[:-2] + 0.5 * sr[1:-1] + 0.25 * sr[2:]
    sr /= np.maximum(np.linalg.norm(sr, axis=1, keepdims=True), 1e-12)
    r0 = np.stack([np.interp(Sx, su, sr[:, k]) for k in range(3)], -1)
    r0 = r0 - (r0 * Ax).sum(1, keepdims=True) * Ax
    r0 /= np.maximum(np.linalg.norm(r0, axis=1, keepdims=True), 1e-12)
    b = np.cross(Ax, r0)
    phi_raw = np.arctan2((Wp * b).sum(1), (Wp * r0).sum(1))
    # the real seam path wanders (spiral ring topology): measure every angle from the path itself, so the cut sits exactly at 0
    ph_path = np.unwrap(phi_raw[sp])
    phi = np.mod(phi_raw - np.interp(Sx, su, ph_path), 2 * math.pi)
    d_ = np.degrees(((phi[sp] + math.pi) % (2 * math.pi)) - math.pi)
    info['phi_prime_on_path_deg_absmax'] = round(float(np.abs(d_).max()), 1)
    info['seam_angle_range_deg'] = [round(math.degrees(float(ph_path.min())), 1), round(math.degrees(float(ph_path.max())), 1)]
    pin_ok = near & (rho > 1e-9)
    out = []
    for f in {f for v in comp for f in v.link_faces}:
        if f.index in cap_face_idx:
            continue
        ks = [idx[v.index] for v in f.verts if v.index in idx]
        okk = [k for k in ks if pin_ok[k]]
        if len(okk) < 2:
            continue
        mc = np.mean(np.exp(1j * phi[okk]))
        phif = float(np.mod(np.angle(mc), 2 * math.pi))
        for lp in f.loops:
            k = idx.get(lp.vert.index)
            if k is None or not pin_ok[k]:
                continue
            d = (phi[k] - phif + math.pi) % (2 * math.pi) - math.pi
            out.append((lp, float(Sx[k]), float((phif + d) * R)))
    # debug: where do the pinned loops disagree across an edge (that is where the UV boundary will be)?
    lv = {}
    for lp, uu, vv in out:
        lv[(lp.face.index, lp.vert.index)] = (uu, vv)
    bad_top = bad = 0
    ex = []
    for v in comp:
        for e in v.link_edges:
            w = e.other_vert(v)
            if v.index > w.index or len(e.link_faces) != 2:
                continue
            f1, f2 = e.link_faces
            a1, a2 = lv.get((f1.index, v.index)), lv.get((f2.index, v.index))
            if a1 is None or a2 is None:
                continue
            if abs(a1[1] - a2[1]) > 0.5 * R or abs(a1[0] - a2[0]) > 0.5 * R:
                bad += 1
                ph = float(np.degrees(phi[idx[v.index]]))
                ex.append(round(ph))
    info["pin_disagree_edges"] = bad
    info["pin_disagree_phi_deg_sample"] = ex[:40]
    info["pinned_verts"] = int(pin_ok.sum())
    info["verts_off_tube"] = int((~pin_ok).sum())
    info["tube_len_in"] = round(float(S[-1]), 3)
    info["tube_radius_in"] = round(R, 4)
    return out


_CAPF = {}


def cap_idx_faces(bm, cap_face_indices):
    return cap_face_indices


# ------------------------------------------------------------------ the unwrap of one object
def unwrap_object(ob, p):
    """Writes the `UVMap` layer of `ob` (in memory). Returns a report dict."""
    scn = bpy.context.scene
    me0 = ob.data
    dup = ob.copy()
    dup.data = me0.copy()
    dup.parent = None
    dup.matrix_basis = W(ob)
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
    bpy.ops.object.mode_set(mode="EDIT")
    bm = bmesh.from_edit_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    M = np.array(dup.matrix_world if False else dup.matrix_basis)
    P = {v.index: (np.array(v.co) @ M[:3, :3].T + M[:3, 3]) / IN for v in bm.verts}           # world inches
    cam = p.get("cam")
    if cam is None:
        cam = np.array(W(bpy.data.objects[CAMERA]).translation) / IN
    N = {}
    Rm = M[:3, :3]
    for v in bm.verts:
        n = Rm @ np.array(v.normal)
        N[v.index] = n / max(np.linalg.norm(n), 1e-12)
    facing = {}
    for v in bm.verts:
        d = cam - P[v.index]
        d /= max(np.linalg.norm(d), 1e-12)
        facing[v.index] = 0.5 * (1 + float(N[v.index] @ d))                              # 0 = hidden from the camera, 1 = faces it

    def cost(e):
        a, b = e.verts
        L = float(np.linalg.norm(P[a.index] - P[b.index]))
        f = 0.5 * (facing[a.index] + facing[b.index])
        return L * (BASE + K * f * f)

    for e in bm.edges:
        e.seam = False
    report = {"object": ob.name, "components": [], "fallback_faces": 0}
    pins = []                                                                              # (loop, u, v) in inches
    fallback_faces = set()
    seam_edges = set()
    comp_info = []
    for comp in components(bm):
        vset = {v.index for v in comp}
        faces = list({f for v in comp for f in v.link_faces})
        caps = [f for f in faces if is_cap(f, P)]
        vcaps = boundary_caps(comp, P, -1 - 100000 * len(report["components"]))
        info = {"verts": len(comp), "caps": len(caps) + len(vcaps), "virtual_caps": len(vcaps)}
        big = [f for f in faces if is_round_ngon(f)]
        nreal = len(caps)
        caps = caps + vcaps
        if len(caps) >= 2 and len(big) > nreal:
            info["unrecognised_end_faces"] = len(big) - len(caps)          # a junction network the cap rule can not read: do not guess
            caps = []
        if len(caps) < 2:
            info["fallback"] = "smart_project"
            fallback_faces.update(f.index for f in faces)
            report["components"].append(info)
            continue
        ring_of = {c.index: set(v.index for v in c.verts) for c in caps}
        # trunk: the two caps farthest apart over the surface (plain edge length)
        def plain(e):
            a, b = e.verts
            return float(np.linalg.norm(P[a.index] - P[b.index]))
        _, d0, _ = dijkstra(list(caps[0].verts), vset, plain)
        capA = max(caps, key=lambda c: min(d0[v.index] for v in c.verts))
        _, d1, _ = dijkstra(list(capA.verts), vset, plain)
        capB = max(caps, key=lambda c: min(d1[v.index] for v in c.verts))
        hop = {v.index: 0 for v in capA.verts}
        fr = list(capA.verts)
        while fr:
            nf = []
            for v in fr:
                for e in v.link_edges:
                    w = e.other_vert(v)
                    if w.index not in hop:
                        hop[w.index] = hop[v.index] + 1
                        nf.append(w)
            fr = nf

        def trunk_cost(e):
            a, b = e.verts
            return cost(e) + (RINGPEN if hop.get(a.index) == hop.get(b.index) else 0.0)
        endB, dist, prev = dijkstra(list(capA.verts), vset, trunk_cost, targets=ring_of[capB.index])
        es, srcA = path_edges(endB, prev, bm)
        prev_trunk = prev                                           # the branch searches below rebind `prev`: keep the trunk's own (order_ab)
        sA, sB = srcA, endB
        tree_edges = set(es)
        tree_verts = {v.index for e in tree_edges for v in e.verts} | {sA.index, sB.index}
        trunk_len = sum(plain(e) for e in es)
        for c in caps:
            for e in c.edges:
                seam_edges.add(e)
        # branches for the other caps
        rest = [c for c in caps if c is not capA and c is not capB]
        while rest:
            srcs = [bm.verts[i] for i in tree_verts]
            best = None
            tgt = set().union(*[ring_of[c.index] for c in rest])
            end, dist, prev = dijkstra(srcs, vset, cost, targets=tgt)
            if end is None:
                break
            es2, _ = path_edges(end, prev, bm)
            tree_edges |= set(es2)
            tree_verts |= {v.index for e in es2 for v in e.verts} | {end.index}
            rest = [c for c in rest if end.index not in ring_of[c.index]]
        seam_edges |= tree_edges
        info.update({"trunk_len_in": round(trunk_len, 3), "branches": len(caps) - 2, "seam_len_in": round(sum(plain(e) for e in tree_edges), 3),
                     "seam_facing_mean": round(float(np.mean([0.5 * (facing[e.verts[0].index] + facing[e.verts[1].index]) for e in tree_edges])) if tree_edges else 0, 3),
                     "seam_facing_max": round(float(max([0.5 * (facing[e.verts[0].index] + facing[e.verts[1].index]) for e in tree_edges] or [0])), 3)})
        trunk_verts = {v.index for e in es for v in e.verts} | {sA.index, sB.index}
        order_ab, cur = [sB.index], sB
        while cur.index in prev_trunk:
            cur = prev_trunk[cur.index][0]
            order_ab.append(cur.index)
        order_ab = order_ab[::-1]
        comp_info.append((comp, capA, capB, sA, sB, trunk_len, info, hop, order_ab, set(c.index for c in caps)))
        report["components"].append(info)
    for e in seam_edges:
        e.seam = True
    cap_edge_ids = {e.index for c in bm.faces if is_cap(c) for e in c.edges}
    SEAMS[ob.name] = [(P[e.verts[0].index].tolist(), P[e.verts[1].index].tolist(), N[e.verts[0].index].tolist(), N[e.verts[1].index].tolist())
                      for e in seam_edges if e.index not in cap_edge_ids]
    if p.get('debug'):
        for comp, capA, capB, sA, sB, L, info, *_ in comp_info:
            fs = list({f for v in comp for f in v.link_faces}); seen = set(); n = 0
            for f0 in fs:
                if f0.index in seen: continue
                n += 1; st = [f0]; seen.add(f0.index)
                while st:
                    f = st.pop()
                    for e in f.edges:
                        if e.seam: continue
                        for g in e.link_faces:
                            if g.index not in seen: seen.add(g.index); st.append(g)
            info['seam_islands'] = n
    # ---- pins: trunk end rings on straight lines (u = 0 and u = trunk length, v = ring perimeter from the seam vertex)
    uvl = bm.loops.layers.uv[LAYER]
    if p["pin"]:
        for comp, capA, capB, sA, sB, L, info, hop, order_ab, cap_idx in comp_info:
            if info.get("branches", 0) > MAX_BRANCH_PIN:
                info["network"] = "plain conformal (too many branches to straighten: split the tree into strips later)"
                continue
            pins.extend(tube_pins(bm, P, N, comp, capA, capB, order_ab, cap_idx, info))
    seen = set()
    for lp, u, v in pins:
        if id(lp) in seen:
            continue
        seen.add(id(lp))
        lp[uvl].uv = (u, v)
        lp[uvl].pin_uv = True
    for f in bm.faces:
        f.select_set(f.index not in fallback_faces)
    bm.select_flush(True)
    bmesh.update_edit_mesh(me)
    n_pins = len({id(lp) for lp, _, _ in pins})
    report["pins"] = n_pins
    main_faces = [f for f in bm.faces if f.index not in fallback_faces]
    if main_faces:
        bpy.ops.uv.unwrap(method="CONFORMAL", fill_holes=False, correct_aspect=True, margin=0.0)
    if fallback_faces:
        for f in bm.faces:
            f.select_set(f.index in fallback_faces)
        bm.select_flush(True)
        bmesh.update_edit_mesh(me)
        bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.0, correct_aspect=True, scale_to_bounds=False)
    report["fallback_faces"] = len(fallback_faces)
    # un-pin so the layer is clean
    bm = bmesh.from_edit_mesh(me)
    uvl = bm.loops.layers.uv[LAYER]
    if p.get('debug'):
        bm.faces.ensure_lookup_table()
        d = []
        for lp, u, v in pins:
            q = lp[uvl].uv
            d.append(math.hypot(q[0] - u, q[1] - v))
        print('[uvrail] pin drift: max', max(d), 'mean', sum(d) / len(d), 'n', len(d), 'pinflag', sum(1 for lp, u, v in pins if lp[uvl].pin_uv))
    for f in bm.faces:
        for lp in f.loops:
            lp[uvl].pin_uv = False
    bmesh.update_edit_mesh(me)
    bpy.ops.object.mode_set(mode="OBJECT")
    # ---- own layout: islands, isotropic scale (uv = inches), long side along u, shelf pack
    uv = np.zeros(len(me.loops) * 2)
    me.uv_layers[LAYER].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    layout = relayout(me, uv, dup, p, report)
    me0_uv = me0.uv_layers.get(LAYER) or me0.uv_layers.new(name=LAYER)
    me0_uv.data.foreach_set("uv", layout.ravel())
    me0.update()
    bpy.ops.object.mode_set(mode="OBJECT") if bpy.context.mode != "OBJECT" else None
    bpy.data.objects.remove(dup)
    bpy.data.meshes.remove(me)
    return report


def island_ids(me, uv, seam_tol=1e-5):
    """Face -> island id from UV connectivity (shared edge with identical UVs)."""
    nl, npoly = len(me.loops), len(me.polygons)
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
    return inv, lf, int(inv.max()) + 1


def relayout(me, uv, dup, p, report):
    inv, lf, n_isl = island_ids(me, uv)
    if p.get('debug'):
        loop_isl_ = inv[lf]
        rows = []
        for k in range(n_isl):
            pts = uv[loop_isl_ == k]
            rows.append((len(pts), float(np.ptp(pts[:, 0])), float(np.ptp(pts[:, 1])), float(pts[:, 0].min()), float(pts[:, 1].min())))
        rows.sort(key=lambda r: -r[0])
        for r in rows[:30]:
            print('[uvrail] island loops %d  w %.3f h %.3f  at (%.2f, %.2f)' % r)
    nl = len(me.loops)
    npoly = len(me.polygons)
    co = np.zeros(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    M = np.array(dup.matrix_basis)
    pw = (co @ M[:3, :3].T + M[:3, 3]) / IN
    me.calc_loop_triangles()
    lt = me.loop_triangles
    vi = np.zeros(len(lt) * 3, dtype=np.int64)
    lt.foreach_get("vertices", vi)
    li = np.zeros(len(lt) * 3, dtype=np.int64)
    lt.foreach_get("loops", li)
    pi = np.zeros(len(lt), dtype=np.int64)
    lt.foreach_get("polygon_index", pi)
    p3 = pw[vi.reshape(-1, 3)]
    a3 = 0.5 * np.linalg.norm(np.cross(p3[:, 1] - p3[:, 0], p3[:, 2] - p3[:, 0]), axis=1)
    t_uv = uv[li.reshape(-1, 3)]
    d1, d2 = t_uv[:, 1] - t_uv[:, 0], t_uv[:, 2] - t_uv[:, 0]
    au = 0.5 * np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0])
    isl_of_tri = inv[pi]
    loop_isl = inv[lf]
    new = uv.copy()
    boxes = []                                                       # per island (w, h) in inches after scale + rotation
    for k in range(n_isl):
        m = isl_of_tri == k
        A3, AU = a3[m].sum(), au[m].sum()
        lm = loop_isl == k
        pts = uv[lm]
        if AU < 1e-14 or A3 < 1e-12 or len(pts) < 3:
            boxes.append((0.01, 0.01))
            new[lm] = 0.0                                            # collapse a degenerate island onto its pack position (raw UVs could land off the sheet)
            continue
        s = math.sqrt(A3 / AU)                                       # uv unit -> inch
        pts = (pts - pts.mean(0)) * s
        # rotate: minimum-area bounding box over 1 degree steps, long side along u
        best = None
        for deg in range(0, 180, 1):
            c, sn = math.cos(math.radians(deg)), math.sin(math.radians(deg))
            q = pts @ np.array([[c, -sn], [sn, c]])
            w, h = np.ptp(q[:, 0]), np.ptp(q[:, 1])
            if best is None or w * h < best[0] - 1e-9:
                best = (w * h, deg)
        deg = best[1]
        c, sn = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        q = pts @ np.array([[c, -sn], [sn, c]])
        if np.ptp(q[:, 1]) > np.ptp(q[:, 0]):
            q = q @ np.array([[0, -1], [1, 0]])
        q -= q.min(0)
        new[lm] = q
        boxes.append((float(np.ptp(q[:, 0])), float(np.ptp(q[:, 1]))))
    boxes = np.array(boxes)
    Wpx = p["sheet_w"]
    mg = p["margin"]
    dens = p["density"]
    if dens <= 0:
        dens = min(170.0, (Wpx - 2 * mg) / max(boxes[:, 0].max(), 1e-6))
    dens = min(dens, (Wpx - 2 * mg) / max(boxes[:, 0].max(), 1e-6))   # an explicit density never overflows the sheet width
    # shelf pack, tallest first
    order = np.argsort(-boxes[:, 1])
    x = y = 0.0
    shelf_h = 0.0
    pos = {}
    for k in order:
        w = boxes[k, 0] * dens + 2 * mg
        h = boxes[k, 1] * dens + 2 * mg
        if x + w > Wpx:
            x, y, shelf_h = 0.0, y + shelf_h, 0.0
        pos[k] = (x + mg, y + mg)
        x += w
        shelf_h = max(shelf_h, h)
    Hpx = int(math.ceil((y + shelf_h) / 4.0) * 4)
    Hpx = max(Hpx, 4)
    if p.get('pow2'):
        pow2 = 1
        while pow2 < Hpx:
            pow2 *= 2
    else:
        pow2 = int(math.ceil(Hpx / 64.0) * 64)
    for k in range(n_isl):
        lm = loop_isl == k
        new[lm] = new[lm] * dens + np.array(pos[k])
    new[:, 0] /= Wpx
    new[:, 1] /= pow2
    report.update({"islands": int(n_isl), "density_px_per_in": round(dens, 2), "sheet_px": [Wpx, pow2], "sheet_used_h": Hpx,
                   "fill": round(float((a3.sum() * dens * dens) / (Wpx * pow2)), 3)})
    return new


def stats(me, wm, sheet=(1, 1)):
    """Same measures as tc_uv_inventory.py (islands, overlap, anisotropy, density spread) for the written layer."""
    sys.path.insert(0, HERE)
    MC = C
    uv = np.zeros(len(me.loops) * 2)
    me.uv_layers[LAYER].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    inv, lf, n = island_ids(me, uv)
    tris, pi, _ = MC.uv_arrays(me, LAYER)
    co = np.zeros(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    M = np.array(wm)
    pw = (co.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]) / IN
    lt = me.loop_triangles
    vi = np.zeros(len(lt) * 3, dtype=np.int64)
    lt.foreach_get("vertices", vi)
    p3 = pw[vi.reshape(-1, 3)]
    e1, e2 = p3[:, 1] - p3[:, 0], p3[:, 2] - p3[:, 0]
    area3 = 0.5 * np.linalg.norm(np.cross(e1, e2), axis=1)
    l1 = np.linalg.norm(e1, axis=1)
    x2 = (e1 * e2).sum(1) / np.maximum(l1, 1e-12)
    y2 = 2 * area3 / np.maximum(l1, 1e-12)
    d1, d2 = (tris[:, 1] - tris[:, 0]) * np.array(sheet, float), (tris[:, 2] - tris[:, 0]) * np.array(sheet, float)   # texel units
    with np.errstate(all="ignore"):
        i00, i01, i11 = 1 / l1, -x2 / (l1 * y2), 1 / y2
        J00, J01 = d1[:, 0] * i00, d1[:, 0] * i01 + d2[:, 0] * i11
        J10, J11 = d1[:, 1] * i00, d1[:, 1] * i01 + d2[:, 1] * i11
        det = np.abs(J00 * J11 - J01 * J10)
        fro = J00 ** 2 + J01 ** 2 + J10 ** 2 + J11 ** 2
        disc = np.sqrt(np.maximum(fro ** 2 - 4 * det ** 2, 0))
        s1, s2 = np.sqrt((fro + disc) / 2), np.sqrt(np.maximum((fro - disc) / 2, 0))
        an = s1 / np.maximum(s2, 1e-12)
    ok = (area3 > 1e-9) & np.isfinite(an) & (det > 0)
    w = area3[ok]
    out = {"islands": n, "aniso_mean": float(2 ** ((np.log2(an[ok]) * w).sum() / w.sum())),
           "aniso_p95": float(np.sort(an[ok])[int(0.95 * ok.sum())]),
           "density_std_log2": float(math.sqrt(((np.log2(np.sqrt(det[ok])) - (np.log2(np.sqrt(det[ok])) * w).sum() / w.sum()) ** 2 * w).sum() / w.sum()))}
    isl_tri = inv[pi]
    per = []
    for k in range(n):
        m = ok & (isl_tri == k)
        if m.sum() == 0:
            continue
        ww = area3[m]
        per.append((float(2 ** ((np.log2(an[m]) * ww).sum() / ww.sum())), float(ww.sum()), int(m.sum())))
    per.sort(key=lambda r: -r[1])
    big = np.argmax([r[1] for r in [(0, 0)]]) if False else None
    out['s1_med_texel_per_in'] = float(np.median(s1[ok]))
    out['s2_med_texel_per_in'] = float(np.median(s2[ok]))
    out['s1_p10_p90'] = [float(np.percentile(s1[ok], 10)), float(np.percentile(s1[ok], 90))]
    out['s2_p10_p90'] = [float(np.percentile(s2[ok], 10)), float(np.percentile(s2[ok], 90))]
    out['per_island_top'] = [(round(a, 2), round(b, 2), c) for a, b, c in per[:14]]
    st = MC.uv_stats(tris, 2048)
    out["overlap_pct"] = round(100 * st.get("overlap", 0), 3)
    out["in_range"] = st["in_range"]
    out["covered"] = round(st.get("covered", 0), 3)
    return out


def seam_stats(me, cam, wm):
    """Share of the island-boundary length that the bake camera can not see, and the share on the underside."""
    uv = np.zeros(len(me.loops) * 2)
    me.uv_layers[LAYER].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    nl, npoly = len(me.loops), len(me.polygons)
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
    lo = lv <= lv[nxt]
    ulo = np.where(lo[:, None], uv, uv[nxt])
    uhi = np.where(lo[:, None], uv[nxt], uv)
    order = np.argsort(le, kind="stable")
    se = le[order]
    same = se[1:] == se[:-1]
    i0, i1 = order[:-1][same], order[1:][same]
    eq = (np.abs(ulo[i0] - ulo[i1]).max(1) < 1e-4) & (np.abs(uhi[i0] - uhi[i1]).max(1) < 1e-4)
    sm = ~eq
    co = np.zeros(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    M = np.array(wm)
    pw = (co.reshape(-1, 3) @ M[:3, :3].T + M[:3, 3]) / IN
    pn = np.zeros(npoly * 3)
    me.polygons.foreach_get("normal", pn)
    pn = pn.reshape(-1, 3) @ M[:3, :3].T
    pn /= np.maximum(np.linalg.norm(pn, axis=1, keepdims=True), 1e-12)
    l0 = i0[sm]
    va, vb = lv[l0], lv[nxt[l0]]
    mid = (pw[va] + pw[vb]) / 2
    ln = np.linalg.norm(pw[va] - pw[vb], axis=1)
    nav = pn[lf[i0[sm]]] + pn[lf[i1[sm]]]
    nav /= np.maximum(np.linalg.norm(nav, axis=1, keepdims=True), 1e-12)
    tc = cam - mid
    tc /= np.maximum(np.linalg.norm(tc, axis=1, keepdims=True), 1e-12)
    cosv = (nav * tc).sum(1)
    tot = max(ln.sum(), 1e-12)
    return {"seam_len_in": round(float(ln.sum()), 2), "seam_hidden_frac": round(float(ln[cosv < 0].sum() / tot), 3),
            "seam_hidden_30deg_frac": round(float(ln[cosv < -0.5].sum() / tot), 3),
            "seam_underside_frac": round(float(ln[nav[:, 2] < 0].sum() / tot), 3)}


def uv_png(me, path, sheet, width=2400):
    from PIL import Image, ImageDraw
    uv = np.zeros(len(me.loops) * 2)
    me.uv_layers[LAYER].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    inv, lf, n = island_ids(me, uv)
    me.calc_loop_triangles()
    lt = me.loop_triangles
    li = np.zeros(len(lt) * 3, dtype=np.int64)
    lt.foreach_get("loops", li)
    pi = np.zeros(len(lt), dtype=np.int64)
    lt.foreach_get("polygon_index", pi)
    t = uv[li.reshape(-1, 3)]
    isl = inv[pi]
    wpx = width
    hpx = max(int(round(width * sheet[1] / sheet[0])), 16)
    # keep the sheet's aspect: u spans W px, v spans H px of the packed sheet -> draw u,v both with the sheet aspect
    img = Image.new("RGB", (wpx, hpx), (20, 20, 24))
    dr = ImageDraw.Draw(img)
    rng = np.random.RandomState(3)
    cols = (rng.rand(n, 3) * 140 + 90).astype(int)
    vmax = float(t[..., 1].max())
    sc_y = hpx
    for tri, k in zip(t, isl):
        pts = [(float(a * wpx), float(hpx - b * sc_y)) for a, b in tri]
        dr.polygon(pts, fill=tuple(int(c * 0.35) for c in cols[k]), outline=tuple(int(c) for c in cols[k]))
    img.save(path)
    return vmax


def uv_boundary_segments(me):
    """UV-space segments (unit coords) of every island-boundary edge: seams (both copies) and open mesh edges."""
    uv = np.zeros(len(me.loops) * 2)
    me.uv_layers[LAYER].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    nl, npoly = len(me.loops), len(me.polygons)
    lv = np.zeros(nl, dtype=np.int64)
    me.loops.foreach_get("vertex_index", lv)
    le = np.zeros(nl, dtype=np.int64)
    me.loops.foreach_get("edge_index", le)
    ls = np.zeros(npoly, dtype=np.int64)
    me.polygons.foreach_get("loop_start", ls)
    lt = np.zeros(npoly, dtype=np.int64)
    me.polygons.foreach_get("loop_total", lt)
    nxt = np.arange(nl) + 1
    nxt[ls + lt - 1] = ls
    lo = lv <= lv[nxt]
    ulo = np.where(lo[:, None], uv, uv[nxt])
    uhi = np.where(lo[:, None], uv[nxt], uv)
    order = np.argsort(le, kind="stable")
    se = le[order]
    first = np.ones(len(se), bool)
    first[1:] = se[1:] != se[:-1]
    last = np.ones(len(se), bool)
    last[:-1] = se[:-1] != se[1:]
    only = order[first & last]                                        # edges with one loop (open mesh edges)
    same = se[1:] == se[:-1]
    i0, i1 = order[:-1][same], order[1:][same]
    eq = (np.abs(ulo[i0] - ulo[i1]).max(1) < 1e-4) & (np.abs(uhi[i0] - uhi[i1]).max(1) < 1e-4)
    seam = np.concatenate([i0[~eq], i1[~eq], only])
    return np.stack([uv[seam], uv[nxt[seam]]], 1)


# ------------------------------------------------------------------ images
def checker_image(name, Wpx, Hpx, dens, cell_in=0.25, segs=None):
    cell = max(2, int(round(cell_in * dens)))
    yy, xx = np.mgrid[0:Hpx, 0:Wpx]
    chk = (((xx // cell) + (yy // cell)) % 2).astype(np.float32)
    r = 0.25 + 0.55 * chk
    g = r * (0.55 + 0.45 * (xx / Wpx))                              # darkens toward u = 0: direction cue
    b = r * (0.45 + 0.55 * (1 - xx / Wpx))
    # red tick every 5 inches along u so lengths read off the render
    tick = ((xx // int(5 * dens)) % 2 == 0) & ((yy // cell) % 4 == 0) & (xx % int(5 * dens) < 3)
    arr = np.stack([r, g, b, np.ones_like(r)], -1)
    arr[tick] = (1, 0.1, 0.1, 1)
    arr = arr[::-1]                                                  # image row 0 = bottom (v = 0)
    if segs is not None and len(segs):
        from PIL import Image, ImageDraw
        img = Image.fromarray((arr * 255).astype(np.uint8))
        dr = ImageDraw.Draw(img)
        for a, b in segs:
            dr.line((a[0] * Wpx, Hpx - a[1] * Hpx, b[0] * Wpx, Hpx - b[1] * Hpx), fill=(255, 20, 20), width=3)
        arr = np.asarray(img)[::-1].astype(np.float32) / 255.0                # back to Blender's bottom-first row order
        arr = np.concatenate([arr, np.ones(arr.shape[:2] + (1,), np.float32)], -1) if arr.shape[-1] == 3 else arr
    im = bpy.data.images.new(name, Wpx, Hpx, alpha=False, float_buffer=False)
    im.pixels.foreach_set(arr.astype(np.float32).ravel())
    im.pack()
    return im


def render_views(ob, rep, outdir, tag, zooms=()):
    """Workbench checker renders of the unwrapped object: bake-camera view, underside, two close-ups."""
    sc = bpy.data.scenes.new("vlm_uvrail")
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "TEXTURE"
    sc.display.render_aa = "8"
    sc.view_settings.view_transform = "Standard"
    sc.display.shading.show_object_outline = False
    Wp, Hp = rep["sheet_px"]
    im = checker_image(tag + "_checker", Wp, Hp, rep["density_px_per_in"], segs=uv_boundary_segments(ob.data))
    mat = bpy.data.materials.new(tag + "_checker")
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = im
    tex.interpolation = "Closest"
    uvn = nt.nodes.new("ShaderNodeUVMap")
    uvn.uv_map = LAYER
    nt.links.new(uvn.outputs[0], tex.inputs[0])
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(tex.outputs[0], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs[0], out.inputs[0])
    dup = ob.copy()
    dup.data = ob.data.copy()
    dup.parent = None
    dup.matrix_basis = W(ob)
    dup.data.materials.clear()
    dup.data.materials.append(mat)
    for md in list(dup.modifiers):
        md.show_viewport = md.show_render
    dup.data.uv_layers.active = dup.data.uv_layers[LAYER]
    sc.collection.objects.link(dup)
    wm = np.array(dup.matrix_basis)
    co = np.array([v.co[:] for v in dup.data.vertices]) @ wm[:3, :3].T + wm[:3, 3]
    lo, hi = co.min(0), co.max(0)
    cx, cy, cz = (lo + hi) / 2
    cam = bpy.data.cameras.new("c")
    cam.type = "ORTHO"
    co_ = bpy.data.objects.new("c", cam)
    sc.collection.objects.link(co_)
    sc.camera = co_
    cam.clip_start, cam.clip_end = 0.001, 20
    paths = []

    def shot(name, loc, rot, scale, res):
        co_.location, co_.rotation_euler = loc, rot
        cam.ortho_scale = scale
        sc.render.resolution_x, sc.render.resolution_y = res
        pth = os.path.join(outdir, f"{tag}_{name}.png")
        sc.render.filepath = pth
        bpy.ops.render.render(write_still=True, scene=sc.name)
        paths.append(pth)
    ext = max(hi[0] - lo[0], (hi[1] - lo[1]) * 0.75) * 1.06
    shot("top", (cx, cy, hi[2] + 2), (0, 0, 0), ext, (1500, 2000))
    shot("underside", (cx, cy, lo[2] - 2), (math.pi, 0, 0), ext, (1500, 2000))
    # the real bake camera (perspective, VPX Camera): what the VLM base render sees
    vc = bpy.data.objects.get(CAMERA)
    if vc is not None:
        c2 = bpy.data.cameras.new("bakecam")
        for a in ("type", "lens", "sensor_width", "sensor_height", "sensor_fit", "shift_x", "shift_y", "clip_start", "clip_end"):
            setattr(c2, a, getattr(vc.data, a))
        c2.clip_end = max(c2.clip_end, 50)
        o2 = bpy.data.objects.new("bakecam", c2)
        o2.matrix_basis = W(vc)
        sc.collection.objects.link(o2)
        base = bpy.data.scenes.get("Scene")
        rx, ry = (base.render.resolution_x, base.render.resolution_y) if base else (1920, 1080)
        sc.camera = o2
        sc.render.resolution_x, sc.render.resolution_y = int(4000 * rx / max(rx, ry)), int(4000 * ry / max(rx, ry))
        pth = os.path.join(outdir, f"{tag}_bakecam.png")
        sc.render.filepath = pth
        bpy.ops.render.render(write_still=True, scene=sc.name)
        try:
            from PIL import Image
            im_ = Image.open(pth).convert('RGB')
            bb = im_.point(lambda v: 255 if v > 12 else 0).getbbox()
            if bb:
                pad = 40
                im_.crop((max(bb[0] - pad, 0), max(bb[1] - pad, 0), min(bb[2] + pad, im_.width), min(bb[3] + pad, im_.height))).save(pth)
        except Exception as ex:  # noqa
            print('[uvrail] crop failed', ex)
        paths.append(pth)
        sc.camera = co_
    for z in zooms:
        x, y, zz, h, nm = z.split(",")
        x, y, zz, h = float(x) * IN, -float(y) * IN, float(zz) * IN, float(h) * IN
        shot(nm + "_top", (x, y, zz + 2), (0, 0, 0), 2 * h, (1400, 1400))
        shot(nm + "_under", (x, y, zz - 2), (math.pi, 0, 0), 2 * h, (1400, 1400))
    return paths, sc, dup, co_, cam, shot


# ------------------------------------------------------------------ main
def main():
    p = args()
    cam = np.array(W(bpy.data.objects[CAMERA]).translation) / IN
    p["cam"] = cam
    outdir = p["out"]
    if outdir:
        os.makedirs(outdir, exist_ok=True)
    allrep = []
    for name in p["objects"]:
        ob = bpy.data.objects[name]
        rep = unwrap_object(ob, p)
        me = ob.data
        me.calc_loop_triangles()
        rep["stats"] = stats(me, W(ob), tuple(rep["sheet_px"]))
        rep["seams"] = seam_stats(me, cam, W(ob))
        print("[uvrail]", name, json.dumps({k: v for k, v in rep.items() if k != "components"}))
        print("[uvrail] comps", json.dumps(rep["components"]))
        if outdir:
            vmax = uv_png(me, os.path.join(outdir, f"{name}_uv.png"), rep["sheet_px"], width=rep["sheet_px"][0])
            rep["uv_png_vmax"] = vmax
            if p["images"]:
                paths, *_ = render_views(ob, rep, outdir, name, p["zooms"])
                rep["images"] = paths
            json.dump(rep, open(os.path.join(outdir, f"{name}_uv_report.json"), "w"), indent=1)
        allrep.append(rep)
    if p["save"]:
        owner = os.path.join(os.path.dirname(bpy.data.filepath), ".vlm.lock.d", "owner")
        if not os.path.exists(owner):
            raise SystemExit("REFUSED: take the save lock first (mkdir <blend dir>/.vlm.lock.d, write '<thread> <time>' into owner)")
        C.backup_and_save(bpy, "uv-rail")
    else:
        print("[uvrail] NOT saved (no --save): the live blend is untouched")


if __name__ == "__main__":
    main()
