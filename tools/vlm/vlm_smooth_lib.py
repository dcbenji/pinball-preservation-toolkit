"""Smooth-by-Angle helpers (G06; verbatim copy of TC's `tc_smooth_lib.py`, TC smooth thread 2026-09-29, table-agnostic; run inside Blender).
Evaluated-mesh metrics of "how faceted does this look":

  flat        faces whose use_smooth is False (sharp_face attribute) - the crude number
  faceted     manifold edges whose two faces meet at a crease < THR degrees but whose CORNER NORMALS (what the renderer shades with,
              custom normals included) differ by more than 2 deg on the two sides at either end = an edge the eye reads as a facet
              that Smooth by Angle <THR> would remove. faceted_frac = faceted / edges below THR.
  hard        manifold edges with crease >= THR (stay sharp by design; not counted as faceted)
  dev         area-weighted mean angle between the corner normals and the face normal (0 = fully flat look) and its 95th percentile
"""
import math

import bpy
import numpy as np

D = bpy.data


def is_smoothing_mod(md):
    if md.type != 'NODES' or md.node_group is None:
        return False
    return 'smooth' in md.node_group.name.lower() or 'smooth' in md.name.lower()


def flat_stats(me):
    n = len(me.polygons)
    sf = me.attributes.get('sharp_face')
    if not n or sf is None:
        return n, 0
    a = np.zeros(n, dtype=np.int8)
    sf.data.foreach_get('value', a)
    return n, int(a.sum())


def eval_mesh(ob, only_smooth_mods_off=False):
    """Evaluated mesh (modifier stack applied the way VLM applies it: every modifier shown in render) of ob, made in a scratch scene.
    Returns a NEW mesh datablock: the caller removes it."""
    sc = D.scenes.new('vlm_smooth_tmp')
    tmp = ob.copy()
    tmp.hide_viewport = False
    sc.collection.objects.link(tmp)
    for md in tmp.modifiers:
        md.show_viewport = md.show_render
    vl = sc.view_layers[0]
    vl.update()
    dg = vl.depsgraph
    dg.update()
    em = D.meshes.new_from_object(tmp.evaluated_get(dg), depsgraph=dg)
    D.objects.remove(tmp)
    D.scenes.remove(sc)
    return em


def metrics(me, thrs=(30.0, 35.0, 55.0)):
    """Faceting metrics of a Mesh (see the module doc). Numpy over loops / edges; ~0.1 s per 50k faces."""
    nf, flat = flat_stats(me)
    out = dict(faces=nf, verts=len(me.vertices), flat=flat, flat_frac=round(flat / nf, 4) if nf else 0.0,
               custom_normals=bool(getattr(me, 'has_custom_normals', False)))
    if not nf:
        return out
    nl, ne = len(me.loops), len(me.edges)
    lt = np.zeros(nf, dtype=np.int64); ls = np.zeros(nf, dtype=np.int64)
    me.polygons.foreach_get('loop_total', lt); me.polygons.foreach_get('loop_start', ls)
    le = np.zeros(nl, dtype=np.int64); me.loops.foreach_get('edge_index', le)
    cn = np.zeros(nl * 3, dtype=np.float32); me.corner_normals.foreach_get('vector', cn); cn = cn.reshape(-1, 3)
    fn = np.zeros(nf * 3, dtype=np.float32); me.polygon_normals.foreach_get('vector', fn); fn = fn.reshape(-1, 3)
    area = np.zeros(nf, dtype=np.float32); me.polygons.foreach_get('area', area)
    poly_of_loop = np.repeat(np.arange(nf), lt)
    nxt = np.arange(nl) + 1
    last = ls + lt - 1
    nxt[last] = ls
    # angle between each corner normal and its face normal
    dot = np.clip((cn * fn[poly_of_loop]).sum(1), -1.0, 1.0)
    dev = np.degrees(np.arccos(dot))
    w = area[poly_of_loop] / np.maximum(lt[poly_of_loop], 1)
    out['dev_mean_deg'] = round(float((dev * w).sum() / max(w.sum(), 1e-12)), 3)
    o = np.argsort(dev)
    cw = np.cumsum(w[o]); k = np.searchsorted(cw, 0.95 * cw[-1])
    out['dev_p95_deg'] = round(float(dev[o][min(k, len(o) - 1)]), 3)
    # manifold edges = exactly 2 loops
    cnt = np.bincount(le, minlength=ne)
    order = np.argsort(le, kind='stable')
    starts = np.concatenate(([0], np.cumsum(cnt)))
    man = np.where(cnt == 2)[0]
    out['edges'] = ne
    out['edges_manifold'] = int(len(man))
    out['edges_boundary'] = int((cnt == 1).sum())
    out['edges_nonmanifold'] = int((cnt > 2).sum())
    if len(man):
        la = order[starts[man]]; lb = order[starts[man] + 1]          # the two loops of each manifold edge
        pa, pb = poly_of_loop[la], poly_of_loop[lb]
        crease = np.degrees(np.arccos(np.clip((fn[pa] * fn[pb]).sum(1), -1.0, 1.0)))
        # the edge's endpoints: loop la starts at vertex a, its next loop at b; loop lb starts at b (or a, if the two faces wind the same way)
        lv = np.zeros(nl, dtype=np.int64); me.loops.foreach_get('vertex_index', lv)
        same = lv[la] == lv[lb]                                       # same winding: la.start == lb.start
        # pair (corner of face A at vertex v) with (corner of face B at vertex v)
        a0 = la; b0 = np.where(same, lb, nxt[lb]); a1 = nxt[la]; b1 = np.where(same, nxt[lb], lb)
        d0 = np.degrees(np.arccos(np.clip((cn[a0] * cn[b0]).sum(1), -1.0, 1.0)))
        d1 = np.degrees(np.arccos(np.clip((cn[a1] * cn[b1]).sum(1), -1.0, 1.0)))
        disc = np.maximum(d0, d1)                                     # normal jump across the edge (deg)
        out['edge_disc_mean_deg'] = round(float(disc.mean()), 3)
        for t in thrs:
            below = crease < t
            fac = below & (disc > 2.0)
            out[f'below{int(t)}'] = int(below.sum())
            out[f'faceted{int(t)}'] = int(fac.sum())
            out[f'faceted_frac{int(t)}'] = round(float(fac.sum() / max(below.sum(), 1)), 4)
            out[f'hard{int(t)}'] = int((~below).sum())
        # crease histogram of the mesh (which angle thresholds would matter): counts of edges with crease in bands
        out['crease_bands'] = {k: int(((crease >= lo) & (crease < hi)).sum()) for k, (lo, hi) in
                               {'0-1': (0, 1), '1-15': (1, 15), '15-30': (15, 30), '30-35': (30, 35), '35-55': (35, 55), '55-90': (55, 90), '90+': (90, 181)}.items()}
    return out
