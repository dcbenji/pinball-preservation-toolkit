"""Real-size bake sheets for every use_bake object (skill copy, canonical from 2026-10-06; source: real_sizes() in
TableC/blender/scripts/tc_ladder_micro.py + tc_bake_sizes.json, TCLadder1 2026-10-05). Run inside Blender; never saves.

    $B -b <table>-VLM.blend --python vlm_bake_sizes.py -- [--config bake_sizes.json] [--height 2048] [--tex 2048] [--json out.json] [--apply]
    from a runner (after the render height is set):  import vlm_bake_sizes as S;  S.real_sizes(apply=True, cfg_path=...)

Base size = VLM's Fit Bake Size ratio (camera-projected px per UV unit at the scene render height), measured on every face of UVMap as the
UV->screen Jacobian, aggregated per axis as an area-weighted percentile (VLM's own max over edges runs to 6e8 px on degenerate UV edges),
then x the first matching category's multiplier (optional per-category floor `min_px`), rounded up, clamped. Config: bake_sizes.example.json.
Sheets should stay <= the page size (tex_size) per side, or nesting splits the object into extra prims.
"""
import json
import math
import os
import sys

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vlm_common import W  # noqa: E402
import vlm_uvcheck as U  # noqa: E402

IN = 0.0254
CFG = os.path.join(HERE, "bake_sizes.example.json")


def _cfg(path=None):
    return json.load(open(path or CFG))


def _category(o, cfg):
    cols = {c.name for c in o.users_collection}
    mw = W(o)
    ys = [(mw @ __import__("mathutils").Vector(c)).y / IN for c in o.bound_box]
    yc = (min(ys) + max(ys)) / 2
    orig = cfg.get("orig_name_prop")
    for cat in cfg.get("categories", []):
        hit = bool(cols & set(cat.get("collections", []))) or any(o.name.startswith(p) or (orig and o.get(orig, "").startswith(p)) for p in cat.get("name_prefixes", []))
        if not hit:
            continue
        if "y_max_in" in cat and yc > cat["y_max_in"]:
            continue
        if "y_min_in" in cat and yc < cat["y_min_in"]:
            continue
        return cat["name"], float(cat["multiplier"]), yc
    return "default", float(cfg.get("default", 1.0)), yc


def _screen(o, scene):
    """Per-loop screen pixel coordinates, exactly vlm_utils.project_uv (scaled by get_render_size) but vectorised."""
    from vpx_lightmapper import vlm_utils
    cam = scene.camera
    rw, rh = vlm_utils.get_render_size(bpy.context)
    ar = rw / rh
    xasp, yasp = (1.0, ar) if ar > 1.0 else (1.0 / ar, 1.0)
    shiftx = 0.5 - cam.data.shift_x * xasp
    shifty = 0.5 - cam.data.shift_y * yasp
    camsize = math.tan(cam.data.angle / 2.0)
    me = o.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    vi = np.empty(len(me.loops), dtype=np.int64)
    me.loops.foreach_get("vertex_index", vi)
    M = np.array(cam.matrix_world.normalized().inverted() @ W(o))
    p = np.c_[co, np.ones(len(co))] @ M.T
    z = np.where(p[:, 2] == 0.0, 1e-5, p[:, 2])
    u = shiftx + xasp * (-p[:, 0] * ((1.0 / camsize) / z)) / 2.0
    v = shifty + yasp * (-p[:, 1] * ((1.0 / camsize) / z)) / 2.0
    return np.c_[u * rw, v * rh][vi], (rw, rh)


def fit(o, scene, pct):
    """(width, height, vlm_max_w, vlm_max_h, n_faces): pixels per UV unit along U and V at the scene's render height."""
    me = o.data
    uvl = me.uv_layers["UVMap"]
    uv = np.empty(len(me.loops) * 2)
    uvl.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    scr, _rs = _screen(o, scene)
    me.calc_loop_triangles()
    tl = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("loops", tl)
    tl = tl.reshape(-1, 3)
    du = uv[tl[:, 1:]] - uv[tl[:, :1]]            # (n, 2 edges, 2)
    dp = scr[tl[:, 1:]] - scr[tl[:, :1]]
    A = np.transpose(du, (0, 2, 1))               # columns = UV edges
    P = np.transpose(dp, (0, 2, 1))
    det = A[:, 0, 0] * A[:, 1, 1] - A[:, 0, 1] * A[:, 1, 0]
    ok = np.abs(det) > 1e-10
    A, P, det = A[ok], P[ok], det[ok]
    inv = np.stack([np.stack([A[:, 1, 1], -A[:, 0, 1]], -1), np.stack([-A[:, 1, 0], A[:, 0, 0]], -1)], 1) / det[:, None, None]
    J = P @ inv                                   # screen px per UV unit: column 0 = d/du, column 1 = d/dv
    ju = np.linalg.norm(J[:, :, 0], axis=1)
    jv = np.linalg.norm(J[:, :, 1], axis=1)
    w_ = np.abs(det) / 2                          # UV area weight
    if len(ju) == 0:
        return 0, 0, 0, 0, 0

    def wpct(x):
        idx = np.argsort(x)
        cw = np.cumsum(w_[idx])
        return float(x[idx][min(np.searchsorted(cw, cw[-1] * pct / 100.0), len(x) - 1)])
    return wpct(ju), wpct(jv), float(ju.max()), float(jv.max()), int(ok.sum())


def iso_aspect(o):
    """width / height of a sheet with square texels on o's UVMap: area-weighted median of |dP/du| / |dP/dv| (world length per UV unit)."""
    me = o.data
    uv = np.empty(len(me.loops) * 2); me.uv_layers["UVMap"].data.foreach_get("uv", uv); uv = uv.reshape(-1, 2)
    co = np.empty(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
    M = np.array(W(o)); co = co @ M[:3, :3].T
    me.calc_loop_triangles()
    tl = np.empty(len(me.loop_triangles) * 3, dtype=np.int64); me.loop_triangles.foreach_get("loops", tl); tl = tl.reshape(-1, 3)
    vi = np.empty(len(me.loops), dtype=np.int64); me.loops.foreach_get("vertex_index", vi)
    du = uv[tl[:, 1:]] - uv[tl[:, :1]]
    dp = co[vi][tl[:, 1:]] - co[vi][tl[:, :1]]
    A = np.transpose(du, (0, 2, 1)); P = np.transpose(dp, (0, 2, 1))
    det = A[:, 0, 0] * A[:, 1, 1] - A[:, 0, 1] * A[:, 1, 0]
    ok = np.abs(det) > 1e-12
    A, P, det = A[ok], P[ok], det[ok]
    inv = np.stack([np.stack([A[:, 1, 1], -A[:, 0, 1]], -1), np.stack([-A[:, 1, 0], A[:, 0, 0]], -1)], 1) / det[:, None, None]
    J = P @ inv
    r = np.linalg.norm(J[:, :, 0], axis=1) / np.maximum(np.linalg.norm(J[:, :, 1], axis=1), 1e-12)
    w = np.abs(det); i = np.argsort(r); c = np.cumsum(w[i])
    return float(r[i][min(np.searchsorted(c, c[-1] / 2), len(r) - 1)])


def real_sizes(apply=True, cfg_path=None, names=None, page=None, log=print):
    """Set (or only report) bake_width / height of every use_bake MESH with a UVMap in VLM.Bake. Returns the rows."""
    cfg = _cfg(cfg_path)
    sc = bpy.data.scenes.get("Scene") or bpy.context.scene   # the VLM scene (TC also has a Beauty scene)
    page = int(page or sc.vlmSettings.tex_size)
    orig = cfg.get("orig_name_prop")
    rows = []
    for o in sorted(bpy.data.collections["VLM.Bake"].all_objects, key=lambda x: x.name):
        if not o.vlmSettings.use_bake or o.type != "MESH" or "UVMap" not in o.data.uv_layers:
            continue
        if names and o.name not in names and not (orig and o.get(orig) in names):
            continue
        # opt-in per object (custom prop vlm_size_evaluated): size the GN-written UVMap VLM bakes, not the base layer (writer-a 2026-10-18,
        # TB steel walls). NOT the default: tb_clear_unwrap's sheets put the back side at 0.25 density, and p95 of the evaluated layout lands
        # on those islands (TB 4K: 5.9 -> 108 Mpx for the 50 clear owners); their k2n sizes came from the base print UV and stay so.
        src = U.eval_proxy(o) if (o.get("vlm_size_evaluated") and U.uv_from_modifiers(o)) else o
        try:
            fw, fh, mw, mh, nf = fit(src, sc, cfg.get("percentile", 95))
        finally:
            if src is not o:
                U.drop_proxy(src)
        cat, mult, yc = _category(o, cfg)
        floor = next((int(c.get("min_px", 0)) for c in cfg.get("categories", []) if c["name"] == cat), 0)
        r8 = int(cfg.get("round_to", 8))
        fixed = next((int(c.get("fixed_px", 0)) for c in cfg.get("categories", []) if c["name"] == cat), 0)
        if fixed:     # fixed_px: the LONGER side is exactly this, square texels on UVMap (a playfield sheet the user picks; writer-a 2026-10-18)
            ar = iso_aspect(o)
            fw, fh = (fixed, fixed / ar) if ar >= 1 else (fixed * ar, fixed)
            mult = 1.0

        # min_px: floor on the LONGER side, both sides scaled together (keeps the aspect, i.e. the texel density ratio)
        k = mult * max(1.0, floor / max(fw * mult, fh * mult, 1e-9)) if floor else mult

        def sz(x):
            return int(min(cfg.get("max", 8192), max(cfg.get("min", 64), math.ceil(x * k / r8) * r8)))
        w, h = sz(fw), sz(fh)
        clamp = (fw * mult > cfg.get("max", 8192)) or (fh * mult > cfg.get("max", 8192))
        bc = next((c.name for c in bpy.data.collections["VLM.Bake"].children if o.name in c.all_objects), "?")
        row = dict(obj=o.name, coll=bc, category=cat, mult=mult, y_in=round(yc, 1), faces=nf,
                   fit=[round(fw), round(fh)], vlm_max=[round(mw), round(mh)], old=[o.vlmSettings.bake_width, o.vlmSettings.bake_height],
                   new=[w, h], over_page=(w > page or h > page), clamped=clamp)
        rows.append(row)
        if apply:
            o.vlmSettings.bake_width, o.vlmSettings.bake_height = w, h
    over = [r for r in rows if r["over_page"]]
    log(f"[sizes] render height {sc.vlmSettings.render_height}, page {page}: {len(rows)} unwrapped objects, "
        f"{sum(r['new'][0] * r['new'][1] for r in rows) / 1e6:.2f} Mpx (was {sum(r['old'][0] * r['old'][1] for r in rows) / 1e6:.2f}); "
        f"{len(over)} sheet(s) larger than the {page} page" + (" (applied)" if apply else " (report only)"))
    for r in rows:
        log(f"[sizes] {r['obj']:32s} {r['coll']:9s} {r['category']:22s} x{r['mult']:<4g} fit {r['fit'][0]:5d}x{r['fit'][1]:<5d} (VLM max {r['vlm_max'][0]}x{r['vlm_max'][1]}) "
            f"-> {r['new'][0]}x{r['new'][1]} (was {r['old'][0]}x{r['old'][1]})" + ("  WARNING: wider/taller than the page" if r["over_page"] else "")
            + ("  CLAMPED" if r["clamped"] else ""))
    return rows


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []

    def opt(k, d=None):
        return a[a.index(k) + 1] if k in a else d
    import addon_utils
    addon_utils.enable("vpx_lightmapper", default_set=True)
    sc = bpy.data.scenes.get("Scene") or bpy.context.scene   # the VLM scene (TC also has a Beauty scene)
    if opt("--height"):
        sc.vlmSettings.render_height = int(opt("--height"))
    rows = real_sizes(apply="--apply" in a, cfg_path=opt("--config"), page=int(opt("--tex")) if opt("--tex") else None)
    if opt("--json"):
        json.dump(rows, open(opt("--json"), "w"), indent=1)
    if "--apply" in a:
        print("[sizes] applied in memory only: the runner saves its bake COPY; never save the live file from here")
