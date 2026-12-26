#!/usr/bin/env python3
"""vpx_lm_slim.py (shared copy of TableE vpx-work/te_lm_slim.py, 2026-11-04) EXTRACT_DIR [--mode flat+weld|weld|flat] [--normal 0,0,1] [--only REGEX] [--dry-run] [--report OUT.json]

LM-slim: shrink the LM (lightmap) meshes of a vpxtool-extracted table. TE size lever 1 (SIZE_AUDIT_1104.md).
Touches ONLY gameitems/Primitive.LM_*.obj (name prefix 'Primitive.LM_' exactly; BM_*, flippers, statics, everything else untouched,
and the .json of the primitive is not changed). In-place on EXTRACT_DIR (work on a copy!).

Why it is safe (TE hook11d LM prims all have add_blend=true, use_depth_mask=false, material "", disable_lighting_top_old=1.0):
  - vpinball src/parts/primitive.cpp:1388-1397 draws add_blend prims with the 'unshaded_with_texture' (or '..._texture_shadow') technique;
  - shader/BasicShader.hlsl:289-298 (vs_depth_only_main_with_texture) and :308-315 (vs_main_unshaded_with_texture_shadow) read only
    POSITION0 + TEXCOORD0; ps at :428-431 / :441-447 = staticColor_Alpha * tex(uv) (* ball-shadow term from world POSITION). No normal is read;
  - primitive.cpp:1313 culling: depthMask = use_depth_mask && !add_blend -> false -> CULL_NONE, so winding is irrelevant (kept anyway).
Per LM prim:
  1. flat: every vertex normal := one constant (default 0 0 1)   [mode 'flat+weld' / 'flat']
  2. weld: vertices identical in position text AND uv text (AND the vn when mode='weld') are merged; faces rewritten (same order, same winding);
     unreferenced vertices dropped.  [mode 'flat+weld' / 'weld']
OBJ layout assumed (vpxtool writer): 3 '#' header lines, 'o name', N 'v', N 'vt', N 'vn', M 'f a/b/c a/b/c a/b/c'. Anything else -> prim skipped + warned.
Vertices are compared by their TEXT (vpxtool writes shortest-round-trip floats, so equal text == equal float32); -0 vs 0 just fails to weld.
Output keeps the 1:1 v/vt/vn array layout (n-th v <-> n-th vt <-> n-th vn), which is what vpxtool already reads.
"""
import json, os, re, sys, time

A = sys.argv[1:]


def opt(k, d=None):
    return A[A.index(k) + 1] if k in A else d


def slim(path, mode, normal, dry):
    data = open(path, 'rb').read()
    lines = data.split(b'\n')
    if lines and lines[-1] == b'':
        lines.pop()
    i = 0
    head = []
    while i < len(lines) and (lines[i][:1] == b'#' or lines[i][:2] == b'o '):
        head.append(lines[i]); i += 1
    v = []; vt = []; vn = []; f = []
    for l in lines[i:]:
        if l.startswith(b'v '):
            if vt or vn or f: return None, 'v after vt/vn/f'
            v.append(l[2:])
        elif l.startswith(b'vt '):
            if vn or f: return None, 'vt after vn/f'
            vt.append(l[3:])
        elif l.startswith(b'vn '):
            if f: return None, 'vn after f'
            vn.append(l[3:])
        elif l.startswith(b'f '):
            f.append(l[2:])
        else:
            return None, 'unexpected line ' + l[:30].decode('latin1')
    nv0, nf0 = len(v), len(f)
    if not (len(vt) == nv0 and len(vn) == nv0):
        return None, f'v/vt/vn counts differ {nv0}/{len(vt)}/{len(vn)}'
    flat = mode in ('flat+weld', 'flat')
    weld = mode in ('flat+weld', 'weld')
    nbytes = normal.encode()
    # walk faces, build new vertex list
    newidx = {}
    nv, nvt, nvn = [], [], []
    out_f = []
    for fl in f:
        toks = fl.split(b' ')
        if len(toks) != 3:
            return None, 'non-triangle face'
        row = []
        for t in toks:
            a, b, c = t.split(b'/')
            ia, ib, ic = int(a) - 1, int(b) - 1, int(c) - 1
            if weld:
                key = (v[ia], vt[ib]) if flat else (v[ia], vt[ib], vn[ic])
                n = newidx.get(key)
                if n is None:
                    n = len(nv) + 1
                    newidx[key] = n
                    nv.append(v[ia]); nvt.append(vt[ib]); nvn.append(nbytes if flat else vn[ic])
            else:
                # flat only: keep every vertex as is (1:1 layout), just overwrite the normal
                n = ia + 1
            row.append(b'%d/%d/%d' % (n, n, n))
        out_f.append(b' '.join(row))
    if not weld:
        nv, nvt, nvn = v, vt, [nbytes] * nv0
    nv1 = len(nv)
    # header: rewrite the numVerts/numFaces comment
    head2 = []
    for h in head:
        if h.startswith(b'# numVerts:'):
            h = b'# numVerts: %d numFaces: %d' % (nv1, nf0)
        head2.append(h)
    out = head2 + [b'v ' + x for x in nv] + [b'vt ' + x for x in nvt] + [b'vn ' + x for x in nvn] + [b'f ' + x for x in out_f]
    blob = b'\n'.join(out) + b'\n'
    if not dry:
        tmp = path + '.slimtmp'
        open(tmp, 'wb').write(blob)
        os.replace(tmp, path)
    return dict(v0=nv0, v1=nv1, f0=nf0, f1=len(out_f), b0=len(data), b1=len(blob)), None


def main():
    d = A[0]
    mode = opt('--mode', 'flat+weld')
    normal = opt('--normal', '0,0,1').replace(',', ' ')
    only = re.compile(opt('--only', '.')) if opt('--only') else None
    dry = '--dry-run' in A
    gi = os.path.join(d, 'gameitems') if os.path.isdir(os.path.join(d, 'gameitems')) else d
    names = sorted(n for n in os.listdir(gi) if n.startswith('Primitive.LM_') and n.endswith('.obj'))
    if only:
        names = [n for n in names if only.search(n)]
    rep = {}
    t0 = time.time()
    tv0 = tv1 = tf0 = tf1 = 0
    for n in names:
        r, err = slim(os.path.join(gi, n), mode, normal, dry)
        if err:
            print(f'SKIP {n}: {err}', file=sys.stderr); continue
        rep[n[len('Primitive.'):-4]] = r
        tv0 += r['v0']; tv1 += r['v1']; tf0 += r['f0']; tf1 += r['f1']
        print(f"{n[10:-4]:48s} v {r['v0']:>8d} -> {r['v1']:>8d} ({r['v1']/max(1,r['v0']):.3f})  f {r['f0']:>7d} -> {r['f1']:>7d}  obj {r['b0']/1e6:7.2f} -> {r['b1']/1e6:7.2f} MB", flush=True)
    print(f"TOTAL {len(rep)} LM prims ({mode}{', dry-run' if dry else ''}): verts {tv0} -> {tv1} ({tv1/max(1,tv0):.3f}), faces {tf0} -> {tf1}, {time.time()-t0:.0f}s")
    if opt('--report'):
        json.dump(dict(mode=mode, normal=normal, dry=dry, prims=rep, totals=dict(v0=tv0, v1=tv1, f0=tf0, f1=tf1)), open(opt('--report'), 'w'), indent=1)


if __name__ == '__main__':
    if len(A) < 1:
        sys.exit(__doc__)
    main()
