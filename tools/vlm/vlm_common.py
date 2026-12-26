"""Shared helpers for the VLM bake tools (run inside Blender). Table-agnostic copy of TC's tc_common / tc_mov_common / P1 bits
(the author, SkillBakeUpdate 2026-10-06). Nothing here knows a table path: the live blend is whatever file Blender has open.
"""
import math
import os
import re
import shutil
import subprocess
import time

import numpy as np

IN = 0.0254
BAKE_UV = "UVMap"          # the only layer VLM bakes / exports on a use_bake object


def W(o):
    """World matrix without the depsgraph (headless: objects in unticked collections have a zero matrix_world)."""
    return (W(o.parent) @ o.matrix_parent_inverse @ o.matrix_basis) if o.parent else o.matrix_basis.copy()


def gui_holds(path):
    """A GUI Blender (not -b) whose command line names the file: its next save would overwrite ours. Table-agnostic
    port of TC's tc_common.gui_holds (G01, 2026-10-09): takes the blend path as an argument instead of a
    hardcoded one, otherwise identical, blind spot included.
    Blind spot: a GUI Blender opened from Finder/Dock has no file on its command line (gotchas "GUI-save guard
    blind spot") -- any bare GUI Blender process is treated as a hold."""
    base = os.path.splitext(os.path.basename(path))[0]
    me = os.getpid()
    for line in subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout.splitlines():
        pid, _, cmd = line.strip().partition(" ")
        if int(pid) == me or " -b" in cmd or "thumbnailer" in cmd:
            continue
        if "Blender" in cmd and base in cmd:
            return f"pid {pid}: {cmd[:120]}"
        if cmd.rstrip().endswith("/Contents/MacOS/Blender"):
            return f"pid {pid}: GUI Blender with no file on its command line (opened from Finder/Dock/open -a)"
    return None


def backup_and_save(bpy, tag, backups=None):
    """Back the open blend up to <its folder>/_backups/<name>.<stamp>-pre-<tag>.blend, then save it in place."""
    path = bpy.data.filepath
    remote = bool(os.environ.get("VLM_BACKUP_MAC_SIDE"))     # running on render-pc under vlm_locked_run.sh: the Mac makes this backup (of the Mac's pre-run live blend) before it swaps the result in
    held = None if remote else gui_holds(path)
    if held:
        raise SystemExit(f"REFUSED: a GUI Blender holds {path} ({held}); close it or Revert after")
    backups = backups or os.path.join(os.path.dirname(path), "_backups")
    stem = os.path.splitext(os.path.basename(path))[0]
    bak = os.path.join(backups, f"{stem}.{time.strftime('%Y%m%d-%H%M%S')}-pre-{tag}.blend")
    if not remote:
        os.makedirs(backups, exist_ok=True)
        shutil.copy2(path, bak)
    print("backup ->", bak)
    bpy.ops.wm.save_mainfile()
    print("SAVED", path)


# ---------------------------------------------------------------- post-save library/linked-ID assert (G01, Guard 6)
_LINKABLE_COLLECTIONS = ("objects", "materials", "meshes", "node_groups", "images", "collections",
                          "armatures", "actions", "worlds")


def capture_state(bpy):
    """Library count + the name of every linked ID (across the collections VLM/conversion scripts touch), for a
    before/after diff around a script's changes. Call once right after the blend loads, before any edit."""
    linked = sorted(
        f"{coll_name}:{item.name}"
        for coll_name in _LINKABLE_COLLECTIONS
        for item in getattr(bpy.data, coll_name)
        if item.library is not None
    )
    return {"libraries": sorted(l.name for l in bpy.data.libraries), "linked_ids": linked}


def assert_libraries_intact(bpy, before):
    """Compare capture_state() from before a script's edits against now: library count unchanged and no linked ID
    vanished (recipe Guard 6: 'library count and linked IDs unchanged, no new empty slots / broken groups' --
    the empty-slot / broken-group / missing-library half of that guard is `bake_preflight.check(bpy)`; this is the
    before/after half bake_preflight can't do on its own since it only ever sees one snapshot).
    New libraries / new linked IDs are fine (an install script is expected to add some) and only noted, not failed.
    Raises SystemExit with a clear diff on a problem; call this right before backup_and_save(), after the script's
    edits are done but before the save that would make them permanent."""
    after = capture_state(bpy)
    problems = []
    gone_libs = set(before["libraries"]) - set(after["libraries"])
    new_libs = set(after["libraries"]) - set(before["libraries"])
    if gone_libs:
        problems.append(f"{len(gone_libs)} librar{'y' if len(gone_libs) == 1 else 'ies'} vanished: {sorted(gone_libs)[:6]}")
    if new_libs:
        print(f"[assert_libraries_intact] note: {len(new_libs)} new librar{'y' if len(new_libs) == 1 else 'ies'}: {sorted(new_libs)[:6]}")
    gone_ids = set(before["linked_ids"]) - set(after["linked_ids"])
    if gone_ids:
        problems.append(f"{len(gone_ids)} linked ID(s) vanished, e.g. {sorted(gone_ids)[:6]}")
    if problems:
        raise SystemExit("REFUSED: " + "; ".join(problems))
    return after


# ---------------------------------------------------------------- reuse instead of duplicate on append (G26 run-order: name drift)
_DUP_SUFFIX = re.compile(r"^(.*)\.\d{3}$")


def id_pointers(bpy):
    """Pointer set of every local material + image, taken BEFORE a `bpy.data.libraries.load(..., link=False)`; pass it to `reuse_appended`."""
    return {i.as_pointer() for coll in (bpy.data.materials, bpy.data.images) for i in coll}


def _img_key(im):
    if im.source != "FILE" or not im.filepath or im.packed_file is not None:
        return None
    return os.path.normpath(os.path.abspath(bpy_abspath(im.filepath)))


def bpy_abspath(p):
    import bpy
    return bpy.path.abspath(p)


def reuse_appended(bpy, before, materials=True, images=True):
    """After an append (`libraries.load(link=False)`): every material / image that arrived and duplicates a local one already in the file
    is re-pointed at the existing one and removed (an append of 'X' into a file that has 'X' lands as 'X.001' and silently doubles it; two
    scripts appending the same source then ping-pong the name on every re-run).
      * material: the existing local material of the same base name (no `.NNN`) wins ("toolkit materials: reuse, never duplicate").
      * image: the existing local FILE image with the same absolute filepath wins; a keeper left with a `.NNN` name is renamed to the plain name
        when that is free (the cleanup of a `.001` an earlier run left behind).
    Returns {'materials': [kept new names], 'images': [kept new names], 'reused': [(new, existing)]}: IDs that arrived and were NOT merged,
    so the caller can apply first-load-only settings (e.g. clear a library fake-user) to exactly those and leave pre-existing ones alone."""
    D = bpy.data
    out = {"materials": [], "images": [], "reused": []}
    if materials:
        for m in [m for m in D.materials if m.as_pointer() not in before and m.library is None]:
            mt = _DUP_SUFFIX.match(m.name)
            ex = D.materials.get(mt.group(1)) if mt else None
            if ex is not None and ex is not m and ex.library is None and ex.as_pointer() in before:
                out["reused"].append((m.name, ex.name))
                fake = ex.use_fake_user                              # a remap must not hand the library copy's fake user to the existing one
                m.user_remap(ex)
                ex.use_fake_user = fake
                if m.users == 0:
                    D.materials.remove(m)
            else:
                out["materials"].append(m.name)
    if images:
        old = {}
        for im in D.images:
            k = _img_key(im) if im.library is None else None
            if k is not None and im.as_pointer() in before:
                old.setdefault(k, []).append(im)
        keepers = []
        for im in [i for i in D.images if i.as_pointer() not in before and i.library is None]:
            k = _img_key(im)
            cand = sorted(old.get(k, []), key=lambda x: (len(x.name), x.name)) if k else []
            if cand:
                ex = cand[0]
                keepers.append(ex)
                out["reused"].append((im.name, ex.name))
                fake = ex.use_fake_user
                im.user_remap(ex)
                ex.use_fake_user = fake
                if im.users == 0:
                    D.images.remove(im)
            else:
                out["images"].append(im.name)
        for ex in keepers:                                           # a reused `.NNN` keeper takes the plain name back when it is free
            mt = _DUP_SUFFIX.match(ex.name)
            if mt and D.images.get(mt.group(1)) is None:
                ex.name = mt.group(1)
    return out


def uv_arrays(me, layer=BAKE_UV):
    """Per-face UV triangles of a mesh: (tris (N,3,2) float64, face index per tri, loop UV (L,2))."""
    uvl = me.uv_layers.get(layer)
    uv = np.zeros(len(me.loops) * 2, dtype=np.float64)
    uvl.data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    me.calc_loop_triangles()
    lt = me.loop_triangles
    li = np.zeros(len(lt) * 3, dtype=np.int32)
    lt.foreach_get("loops", li)
    pi = np.zeros(len(lt), dtype=np.int32)
    lt.foreach_get("polygon_index", pi)
    return uv[li.reshape(-1, 3)], pi, uv


def uv_stats(tris, res=1024):
    """Range, in-range flag and overlap of UV triangles rasterised on a res x res grid (pixel-centre coverage)."""
    if len(tris) == 0:
        return {"empty": True}
    lo, hi = tris.reshape(-1, 2).min(0), tris.reshape(-1, 2).max(0)
    a, b, c = tris[:, 0], tris[:, 1], tris[:, 2]
    area = 0.5 * np.abs((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1]))
    out = {"u": [float(lo[0]), float(hi[0])], "v": [float(lo[1]), float(hi[1])],
           "in_range": bool(lo.min() >= -1e-4 and hi.max() <= 1 + 1e-4), "uv_area": float(area.sum()),
           "degenerate_tris": int((area < 1e-12).sum()), "tris": int(len(tris))}
    cnt = np.zeros((res, res), dtype=np.uint16)
    for t in tris:
        x0, y0 = t.min(0)
        x1, y1 = t.max(0)
        if x1 < 0 or y1 < 0 or x0 > 1 or y0 > 1:
            continue
        ix0, ix1 = max(int(math.floor(x0 * res)), 0), min(int(math.ceil(x1 * res)), res)
        iy0, iy1 = max(int(math.floor(y0 * res)), 0), min(int(math.ceil(y1 * res)), res)
        if ix1 <= ix0 or iy1 <= iy0:
            continue
        xs = (np.arange(ix0, ix1) + 0.5) / res
        ys = (np.arange(iy0, iy1) + 0.5) / res
        X, Y = np.meshgrid(xs, ys)
        d = (t[1, 1] - t[2, 1]) * (t[0, 0] - t[2, 0]) + (t[2, 0] - t[1, 0]) * (t[0, 1] - t[2, 1])
        if abs(d) < 1e-14:
            continue
        l1 = ((t[1, 1] - t[2, 1]) * (X - t[2, 0]) + (t[2, 0] - t[1, 0]) * (Y - t[2, 1])) / d
        l2 = ((t[2, 1] - t[0, 1]) * (X - t[2, 0]) + (t[0, 0] - t[2, 0]) * (Y - t[2, 1])) / d
        l3 = 1 - l1 - l2
        cnt[iy0:iy1, ix0:ix1] += (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
    cov = int((cnt > 0).sum())
    out["covered"] = cov / (res * res)
    out["overlap"] = (int((cnt > 1).sum()) / cov) if cov else 0.0
    return out


# ---------------------------------------------------------------- preserved texture layer (TC "TCTex", P1 2026-10-05)
def stash_texture_uv(me, tex_layer):
    """Before re-unwrapping a use_bake mesh: copy the old UVMap to `tex_layer` and make it render-ACTIVE, so every material that reads
    'the UV' implicitly (image Vector unlinked, Texture Coordinate UV) keeps its mapping; VLM still bakes only UVMap. Idempotent."""
    old = me.uv_layers.get(BAKE_UV)
    if old is None or tex_layer in me.uv_layers:
        return False
    new = me.uv_layers.new(name=tex_layer)
    a = np.zeros(len(me.loops) * 2)
    old.data.foreach_get("uv", a)
    new.data.foreach_set("uv", a)
    new.active_render = True
    me.uv_layers.active = me.uv_layers[BAKE_UV]
    return True


def repoint_materials(bpy, objs, tex_layer):
    """UV Map / Attribute nodes naming UVMap -> tex_layer in the materials of the re-unwrapped objects. Other users of those materials
    get a tex_layer copy of their UVMap so their mapping stays. Returns (nodes changed, materials, outside users given the layer)."""
    mats = {s.material.name: s.material for o in objs for s in o.material_slots if s.material}
    n, touched = 0, set()
    for m in mats.values():
        if m.node_tree is None:          # Material.use_nodes is unreliable in 5.2 (gotchas)
            continue
        for nd in m.node_tree.nodes:
            if nd.type == "UVMAP" and nd.uv_map == BAKE_UV:
                nd.uv_map = tex_layer; n += 1; touched.add(m.name)
            elif nd.type == "ATTRIBUTE" and nd.attribute_name == BAKE_UV:
                nd.attribute_name = tex_layer; n += 1; touched.add(m.name)
    done = {id(o.data) for o in objs}
    extra = []
    for o in bpy.data.objects:
        if o.type != "MESH" or id(o.data) in done:
            continue
        if any(s.material and s.material.name in touched for s in o.material_slots) and stash_texture_uv(o.data, tex_layer):
            extra.append(o.name)
    return n, sorted(touched), extra
