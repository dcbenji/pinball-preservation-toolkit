#!/usr/bin/env python3
"""Origin / position check for a VLM export (TA 2026-11-17, TOYS_OFFSET.md): catch a baked prim whose vertices are already in world
space while its position is non-zero (drawn displaced by its own position), or any prim drawn off the table.

    python3 -I vpx_origin_check.py <vpxtool extract dir> [--margin-in 1.0] [--json out.json]

Run on a `vpxtool extract` of the raw VLM export (or the play table). Reads gameitems/Primitive.<name>.json + .obj (vpxtool writes
OBJ z = -VPX z) and gamedata.json (table box). Per prim, with c = size * (vertex bbox centre), r = rendered extent:
  ZERO     |position| < 1 VPU: world-space vertices (VLM static result or single object at the origin). OK.
  CENTRED  |c| <= 5 % of the bbox diagonal: VLM's group pivot (bbox centre, vlm_meshes_baker.py:488) with re-based vertices. OK.
  PIVOT    neither: a movable's own origin (split object, 'Use as pivot', hinge offsets: DV_Paddle, TargetPlate*, flippers). OK, listed.
  DOUBLED  position != 0 and c ~ position (within 5 % of the diagonal or 2 VPU): vertices still in world space, so the prim is drawn
           displaced by its position. FAIL. (TA 1K: BM_Toys + 27 LM_*_Toys, a shape-keyed member undid VLM's re-base.)
  OFFTABLE some vertex is drawn outside the table box + margin (x/y beyond the playfield, z below -12 in or above the glass + 2 in;
           rotated prims: their bounding sphere). FAIL.
  LM_<scenario>_<target> prims are pruned copies of BM_<target> (a subset of its faces, so never centred themselves): an LM FAILs when
           its BM is DOUBLED or when its position differs from the BM's.
  Not used: "a group BM with a non-zero position must be CENTRED". A one-object group takes that object's origin (MB:486), e.g. micro3
           BM_Guides (HW7.LoopGuide) is PIVOT and correct, so that rule false-fails; DOUBLED is the signature of the bug.
Exit 1 on any FAIL. Stdlib only.
"""
import glob
import json
import math
import os
import sys


def obj_bbox(path):
    mn, mx, n = [math.inf] * 3, [-math.inf] * 3, 0
    with open(path) as f:
        for line in f:
            if line.startswith('v '):
                p = line.split()
                v = (float(p[1]), float(p[2]), -float(p[3]))          # vpxtool OBJ z = -VPX z
                n += 1
                for i in range(3):
                    if v[i] < mn[i]: mn[i] = v[i]
                    if v[i] > mx[i]: mx[i] = v[i]
    return mn, mx, n


def main(argv):
    if not argv or argv[0] in ('-h', '--help'):
        print(__doc__); return 2
    d = argv[0]
    def opt(k, dflt=None): return argv[argv.index(k) + 1] if k in argv else dflt
    margin = float(opt('--margin-in', '1.0')) * 47.06
    gd = json.load(open(os.path.join(d, 'gamedata.json')))
    box = ((gd['left'] - margin, gd['right'] + margin), (gd['top'] - margin, gd['bottom'] + margin),
           (-12 * 47.06, gd.get('glass_top_height', 400.0) + 2 * 47.06))
    rows, fails = [], []
    for jf in sorted(glob.glob(os.path.join(d, 'gameitems', 'Primitive.*.json'))):
        of = jf[:-5] + '.obj'
        if not os.path.exists(of): continue
        p = json.load(open(jf))['Primitive']
        mn, mx, n = obj_bbox(of)
        if n == 0: continue
        s = [p['size'][k] for k in 'xyz']; pos = [p['position'][k] for k in 'xyz']; rot = p['rot_and_tra']
        lo = [min(mn[i] * s[i], mx[i] * s[i]) for i in range(3)]; hi = [max(mn[i] * s[i], mx[i] * s[i]) for i in range(3)]
        c = [(a + b) / 2 for a, b in zip(lo, hi)]
        diag = math.dist(lo, hi)
        tol = max(0.05 * diag, 2.0)
        npos = math.hypot(*pos)
        rotated = any(abs(r) > 1e-3 for r in list(rot[:3]) + list(rot[6:9])) or any(abs(t) > 1e-3 for t in rot[3:6])
        if rotated:                                                   # bounding sphere about the origin of the mesh
            rad = max(math.hypot(*[max(abs(lo[i]), abs(hi[i])) for i in range(3)]), 0.0)
            wlo, whi = [pos[i] - rad for i in range(3)], [pos[i] + rad for i in range(3)]
            off = any(whi[i] < box[i][0] or wlo[i] > box[i][1] for i in range(3))   # sphere wholly outside on an axis
        else:
            wlo, whi = [pos[i] + lo[i] for i in range(3)], [pos[i] + hi[i] for i in range(3)]
            off = any(wlo[i] < box[i][0] or whi[i] > box[i][1] for i in range(3))
        if npos < 1.0: cls = 'ZERO'
        elif math.dist(c, pos) <= tol: cls = 'DOUBLED'
        elif math.hypot(*c) <= 0.05 * diag: cls = 'CENTRED'
        else: cls = 'PIVOT'
        why = []
        if cls == 'DOUBLED': why.append(f'vertex centre {[round(x, 1) for x in c]} = position {[round(x, 1) for x in pos]}: world-space vertices with a non-zero position')
        if off: why.append(f'drawn outside the table box (+{margin / 47.06:.1f} in): {[round(x) for x in wlo]}..{[round(x) for x in whi]}')
        rows.append(dict(name=p['name'], cls=cls, pos=[round(x, 2) for x in pos], centre=[round(x, 2) for x in c], diag=round(diag, 1),
                         rotated=rotated, fail=why))
    bms = {r['name'][3:]: r for r in rows if r['name'].startswith('BM_')}
    for r in rows:
        if not r['name'].startswith('LM_'): continue
        t = max((k for k in bms if r['name'].endswith('_' + k)), key=len, default=None)
        r['bm'] = 'BM_' + t if t else None
        if t is None: r['fail'].append('no BM_<target> for this lightmap'); continue
        b = bms[t]
        if b['cls'] == 'DOUBLED': r['fail'].append(f'its {r["bm"]} is DOUBLED (same position {b["pos"]})')
        if math.dist(r['pos'], b['pos']) > 0.5: r['fail'].append(f'position {r["pos"]} != {r["bm"]} {b["pos"]}')
    fails = [(r['name'], r['fail']) for r in rows if r['fail']]
    kind = lambda n: 'BM' if n.startswith('BM_') else 'LM' if n.startswith('LM_') else 'other'
    for k in ('BM', 'LM', 'other'):
        by = {}
        for r in rows:
            if kind(r['name']) == k: by.setdefault(r['cls'], []).append(r['name'])
        print(f'[origin] {k}: {sum(len(v) for v in by.values())} prims; ' + ', '.join(f'{c} {len(v)}' for c, v in sorted(by.items())))
    print(f'[origin] {d}')
    for c in ('PIVOT', 'CENTRED'):
        names = sorted(r['name'] for r in rows if r['cls'] == c and kind(r['name']) == 'BM')
        if names: print(f'[origin] BM {c}: {names}')
    for name, why in fails:
        for w in why: print(f'[origin] FAIL {name}: {w}')
    print(f'[origin] {"FAIL" if fails else "PASS"} ({len(fails)} prim(s))')
    if opt('--json'):
        json.dump(dict(rows=rows, fails=[n for n, _ in fails]), open(opt('--json'), 'w'), indent=1)
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
