#!/usr/bin/env python3
"""Snap the meshes of baked POSE COPIES onto their Home part's exact vertex positions, so a lightmap of one pose drawn over the base
(BM) of another pose has bit-identical depth (no z-fight speckle). Post-export table pass, no bake. TCChatter, 2026-10-07.

Why: a pose copy (a part duplicated and turned to another angle for its own bake, e.g. TC turntable PA_/QA_/CA_ at 49/120/174) is
exported by VLM in its own object frame: VLM rebuilds the local mesh from the posed world mesh, so its local vertices differ from the
Home part's by float32 noise (TC build016: 3e-5..1.6e-4 VPU, 0 of 14,073 Phone tris bit-identical). The hookup script writes the same
X / Y / Rot to every pose, so that noise is all that separates the surfaces. A BM and the lightmaps baked WITH it share one mesh (bit-
identical) and never fight; but whenever the script draws a lightmap of family A over the BM of family B (lamps that ride the part keep
their Home lightmap at every pose; the crossfade draws the neighbour pose's lightmaps over the nearest pose's BM), the additive lightmap
fails the depth test on a random half of its pixels: black speckle + stripes that crawl with the view angle. Depth bias does not help
(VPX uses a primitive's depth bias only to sort transparent draws). Making the coincident vertices bit-identical does.

What it does (extract -> edit -> assemble): for every primitive named <BM_|LM_*_><pose prefix><rest> it moves each vertex to the
position of the nearest vertex of BM_<home prefix><rest> (copying its exact OBJ text), when that is within --tol-vpu; rotates each
triangle's corner order to the Home triangle's order where the same three positions form a Home triangle (same winding); and copies the
Home BM's size + position.z (the script does not write them). Vertices further than the tolerance (faces only one pose kept) stay.
A pose BM and its own lightmaps get the same mapping, so they stay bit-identical to each other.

usage: vpx_pose_snap.py IN.vpx OUT.vpx --pose PA_=TT_ [--pose ...] [--tol-vpu 0.002] [--keep DIR]
       vpx_pose_snap.py --check IN.vpx --pose PA_=TT_ [...]     (read only: bit-identical fraction per pose part, exit 1 if any < 97 %: the rest are faces only one pose kept)
  TC: --pose PA_=TT_ --pose QA_=TT_ --pose CA_=TT_ --pose PB_=TB_ --pose QB_=TB_ --pose CB_=TB_
Needs: vpxtool (env VPXTOOL, default ~/.local/bin/vpxtool), numpy, scipy (render-pc: ~/.venvs/vlm-tools/bin/python).
"""
import json, os, shutil, subprocess, sys, tempfile
import numpy as np
from scipy.spatial import cKDTree

VPXTOOL = os.environ.get("VPXTOOL") or os.path.expanduser("~/.local/bin/vpxtool")   # Mac: VPXTOOL=~/vpxtool
A = sys.argv[1:]


def sh(*cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"failed: {' '.join(cmd)}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    return r.stdout


def read_obj(path):
    lines = open(path).read().split("\n")
    vi = [i for i, l in enumerate(lines) if l.startswith("v ")]
    V = np.array([[float(t) for t in lines[i].split()[1:4]] for i in vi])
    fi = [i for i, l in enumerate(lines) if l.startswith("f ")]
    return lines, vi, V, fi


def face_pos(lines, vi, fi):
    """per face: tuple of its 3 corners' position text (OBJ 'v' line minus the tag), in file order"""
    out = []
    for i in fi:
        toks = lines[i].split()[1:]
        out.append(tuple(lines[vi[int(t.split("/")[0]) - 1]][2:] for t in toks))
    return out


def poses_arg():
    m = []
    for k, v in enumerate(A):
        if v == "--pose":
            p, h = A[k + 1].split("=")
            m.append((p, h))
    if not m:
        sys.exit(__doc__)
    return m


def plan(gi, poses):
    """[(home BM name, [pose prims to snap])] from the gameitems dir"""
    prims = {f[10:-5] for f in os.listdir(gi) if f.startswith("Primitive.") and f.endswith(".json")}
    out = []
    for p, h in poses:
        for bm in sorted(n for n in prims if n.startswith("BM_" + p)):
            rest = bm[3 + len(p):]
            home = "BM_" + h + rest
            if home not in prims:
                print(f"  {bm}: no {home}, skipped")
                continue
            suf = "_" + p + rest
            fam = sorted(n for n in prims if n == bm or (n.startswith("LM_") and n.endswith(suf)))
            out.append((home, fam))
    return out


def check(gi, poses):
    worst = 100.0
    for home, fam in plan(gi, poses):
        hl, hvi, _, hfi = read_obj(os.path.join(gi, f"Primitive.{home}.obj"))
        hset = set(face_pos(hl, hvi, hfi))
        bm = fam[0] if fam[0].startswith("BM_") else [n for n in fam if n.startswith("BM_")][0]
        l, vi, _, fi = read_obj(os.path.join(gi, f"Primitive.{bm}.obj"))
        fp = face_pos(l, vi, fi)
        pct = 100.0 * sum(f in hset for f in fp) / max(len(fp), 1)
        worst = min(worst, pct)
        print(f"  {bm:16s} vs {home:16s}: {pct:6.2f} % of {len(fp)} tris bit-identical (same corner order)")
    return worst


def components(tris):
    """connected components (shared position edge) of a list of position-triples -> lists of indices"""
    edge = {}
    for k, f in enumerate(tris):
        for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            edge.setdefault(frozenset((a, b)), []).append(k)
    seen, out = set(), []
    for s0 in range(len(tris)):
        if s0 in seen:
            continue
        stack, comp = [s0], []
        seen.add(s0)
        while stack:
            k = stack.pop()
            comp.append(k)
            f = tris[k]
            for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
                for j in edge[frozenset((a, b))]:
                    if j not in seen:
                        seen.add(j)
                        stack.append(j)
        out.append(comp)
    return out


def boundary(tris):
    c = {}
    for f in tris:
        for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            e = frozenset((a, b))
            c[e] = c.get(e, 0) + 1
    return {e for e, n in c.items() if n == 1}


def retri_plan(ptris, htris, pkeys=None):
    """pose faces whose 3 positions are not a Home face (VLM triangulated the quad / n-gon the other way): per component, the Home
    faces covering the same polygon. -> [(set of pose face positions, [home faces])]"""
    hset = {frozenset(f) for f in htris}
    pset = {frozenset(f) for f in ptris}
    badk = [k for k, f in enumerate(ptris) if frozenset(f) not in hset]
    bad = [ptris[k] for k in badk]
    ckeys = [pkeys[k] for k in badk] if pkeys else bad      # components never cross a UV seam (corner key = position + UV)
    hfree = [f for f in htris if frozenset(f) not in pset]
    byv = {}
    for f in hfree:
        for x in f:
            byv.setdefault(x, []).append(f)
    plan_, fail = [], 0
    for comp in components(ckeys):
        ct = [bad[k] for k in comp]
        vs = {x for f in ct for x in f}
        cand = {frozenset(f): f for x in vs for f in byv.get(x, []) if all(y in vs for y in f)}
        hc = list(cand.values())
        if len(hc) == len(ct) and boundary(hc) == boundary(ct):
            plan_.append(({frozenset(f) for f in ct}, hc))
        else:
            fail += len(ct)
    return plan_, fail


def apply_retri(l, vi, fi, plan_):
    """rewrite the faces of one OBJ (pose BM or one of its LMs) that belong to a planned component, if ALL of that component's faces
    are in this mesh and each position maps to one vertex (same vt / vn); returns (faces rewritten, faces left)"""
    fp = face_pos(l, vi, fi)
    where = {}
    for i, f in zip(fi, fp):
        where.setdefault(frozenset(f), []).append(i)
    done = left = 0
    drop = set()
    add = []
    for keys, hc in plan_:
        have = [k for k in keys if k in where]
        if not have:
            continue
        if len(have) < len(keys):
            left += len(have)
            continue
        idx = {}
        ok = True
        for k in keys:
            for i in where[k]:
                for t in l[i].split()[1:]:
                    idx.setdefault(l[vi[int(t.split("/")[0]) - 1]][2:], []).append(t)
        # one vertex per position: every candidate carries the same UV (normals differ by float noise between the two halves of a
        # flat quad and are not used for depth: ignored); a real UV seam inside the polygon -> leave the component as it is
        tok = {}
        for pos, ts in idx.items():
            uv = np.array([uvn(l, vi, int(t.split("/")[0]) - 1) for t in ts])
            if np.abs(uv - uv[0]).max() > UV_TOL:
                ok = False
                break
            tok[pos] = ts[0]
        if not ok:
            left += len(keys)
            continue
        for k in keys:
            drop.update(where[k])
        for f in hc:
            add.append("f " + " ".join(tok[x] for x in f))
        done += len(keys)
    if drop:
        first = min(drop)
        for i in sorted(drop, reverse=True):
            del l[i]
        l[first:first] = add
    return done, left


_VT = {}


def uvn(l, vi, j):
    """the UV (vt line j) of vertex j (OBJ indices are shared: v, vt, vn line j)"""
    key = id(l)
    if key not in _VT:
        _VT.clear()
        _VT[key] = [x for x in l if x.startswith("vt ")]
    return [float(t) for t in _VT[key][j].split()[1:3]]


UV_TOL = 2e-4


def snap(gi, poses, tol_vpu):
    tot = dict(v=0, moved=0, far=0, rot=0, tris=0, retri=0, left=0, fail=0)
    for home, fam in plan(gi, poses):
        hj = json.load(open(os.path.join(gi, f"Primitive.{home}.json")))
        size = hj["Primitive"]["size"]["x"]
        hl, hvi, HV, hfi = read_obj(os.path.join(gi, f"Primitive.{home}.obj"))
        htris = face_pos(hl, hvi, hfi)
        tree = cKDTree(HV)
        tol = tol_vpu / size
        horder = {}
        for f in htris:
            horder.setdefault(frozenset(f), f)
        rep, rplan = [], None
        for n in fam:                                   # BM first (sorted: BM_ < LM_): its faces define the re-triangulation plan
            op = os.path.join(gi, f"Primitive.{n}.obj")
            l, vi, V, fi = read_obj(op)
            d, j = tree.query(V)
            ok = d <= tol
            for k in np.nonzero(ok)[0]:
                l[vi[k]] = hl[hvi[j[k]]]
            if rplan is None:
                vt = [x for x in l if x.startswith("vt ")]
                fpos = face_pos(l, vi, fi)
                fkey = [tuple(p_ + "|" + vt[int(t.split("/")[0]) - 1] for p_, t in zip(f, l[i].split()[1:])) for i, f in zip(fi, fpos)]
                rplan, fail = retri_plan(fpos, htris, fkey)
                tot["fail"] += fail
            _VT.clear()
            rdone, rleft = apply_retri(l, vi, fi, rplan)
            fi = [i for i, x in enumerate(l) if x.startswith("f ")]
            rot = 0
            for i, f in zip(fi, face_pos(l, vi, fi)):
                h = horder.get(frozenset(f))
                if h is None or h == f:
                    continue
                for r in (1, 2):                      # same winding = a cyclic rotation of the corners
                    if f[r:] + f[:r] == h:
                        toks = l[i].split()[1:]
                        l[i] = "f " + " ".join(toks[r:] + toks[:r])
                        rot += 1
                        break
            open(op, "w").write("\n".join(l))
            tb = os.path.join(gi, f"Primitive.{n}.json")
            pj = json.load(open(tb))
            pj["Primitive"]["size"] = dict(hj["Primitive"]["size"])
            pj["Primitive"]["position"]["z"] = hj["Primitive"]["position"]["z"]
            json.dump(pj, open(tb, "w"), indent=2)
            tot["v"] += len(V); tot["moved"] += int(ok.sum()); tot["far"] += int((~ok).sum()); tot["rot"] += rot; tot["tris"] += len(fi)
            tot["retri"] += rdone; tot["left"] += rleft
            rep.append(f"{n}: {int(ok.sum())}/{len(V)} v (max shift {d[ok].max() * size if ok.any() else 0:.1e} VPU), {rdone} tris re-triangulated"
                       + (f", {rleft} left (partial quad)" if rleft else "") + f", {rot} re-ordered")
        print(f"  {home} <- " + "; ".join(rep))
    print(f"snapped {tot['moved']}/{tot['v']} vertices ({tot['far']} beyond {tol_vpu} VPU kept); {tot['retri']} triangles re-triangulated as Home, "
          f"{tot['left']} left (lightmap holds only part of a re-triangulated polygon), {tot['fail']} BM triangles with no Home match; "
          f"{tot['rot']}/{tot['tris']} triangles corner-rotated")


def main():
    poses = poses_arg()
    tol = float(A[A.index("--tol-vpu") + 1]) if "--tol-vpu" in A else 0.002
    if A[0] == "--check":
        src = os.path.abspath(A[1])
        tmp = tempfile.mkdtemp(prefix="psnapc_", dir=os.path.dirname(src))
        try:
            sh(VPXTOOL, "extract", "-f", "--no-media", "-o", tmp, src)
            w = check(os.path.join(tmp, "gameitems"), poses)
        finally:
            shutil.rmtree(tmp)
        sys.exit(0 if w >= 97.0 else 1)        # the rest: faces only one pose kept (VLM prunes per object), nothing to match
    src, out = os.path.abspath(A[0]), os.path.abspath(A[1])
    keep = A[A.index("--keep") + 1] if "--keep" in A else None
    tmp = keep or tempfile.mkdtemp(prefix="psnap_", dir=os.path.dirname(out))
    sh(VPXTOOL, "extract", "-f", "-o", tmp, src)
    gi = os.path.join(tmp, "gameitems")
    print("before:"); check(gi, poses)
    snap(gi, poses, tol)
    print("after:"); w = check(gi, poses)
    if os.path.exists(out):
        os.remove(out)
    sh(VPXTOOL, "assemble", tmp, out)
    print(sh(VPXTOOL, "verify", out).strip()[-300:])
    if not keep:
        shutil.rmtree(tmp)
    print(f"wrote {out} ({os.path.getsize(out) / 1e6:.1f} MB); worst pose part {w:.2f} % bit-identical")


if __name__ == "__main__":
    main()
