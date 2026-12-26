"""Bake preflight: table-agnostic checks that must pass before ANY VLM bake (the author 2026-10-09, after a 4k overnight bake
crashed at hour 7.5 on a material slot left empty by an install script).

Inside Blender (read-only):
    blender -b <table>.blend --python bake_preflight.py -- [--keep-module /path/to/table_keep_check.py]
    -> prints '[preflight] ...' lines, exit 1 on any problem.
From a driver:  import bake_preflight; problems = bake_preflight.check(bpy)

Checks (render-visible objects under VLM.Bake only):
 1. empty material slots / materials without a node tree on use_bake objects (VLM's bake loop does mat.node_tree on every
    slot: a crash hours in). On camera-projected objects an empty slot renders as the default material: reported, not failed.
 2. group nodes whose node tree is gone, recursively         (a dropped library link leaves these silently)
 3. missing libraries and linked datablocks that failed to load
 4. use_bake objects: a 'UVMap' layer with non-zero area     (VLM bakes into UVMap)
 5. non-finite vertex positions
 6. optional table hook: a module with violations() -> (fails, pending, ok) (TC: scripts/tc_keep_policy_check.py)
 7. shape keys on a baked mesh (TA 2026-11-17, TableA/blender/bake/1k/TOYS_OFFSET.md): VLM re-bases with Mesh.transform() (keys
    untouched) then enters edit mode, which reloads the active key, so the re-base is undone. In a 'group' collection with 2+ exported
    objects that leaves the whole group BM / LMs in world space under the pivot (FAIL); a one-object target ends up right but its
    backface cull and long-edge re-projection ran at the wrong place (note). Fix on the bake copy: write the mix in, remove the keys.
"""
import math
import os
import sys


def _broken_groups(nt, seen):
    for n in nt.nodes:
        if n.bl_idname == "ShaderNodeGroup":
            if n.node_tree is None:
                yield n.name
            elif n.node_tree.name not in seen:
                seen.add(n.node_tree.name)
                yield from _broken_groups(n.node_tree, seen)


def _uv_area(me, name):
    uv = me.uv_layers.get(name)
    if uv is None:
        return None
    a = 0.0
    for p in me.polygons:
        lo = p.loop_start
        pts = [uv.data[lo + k].uv for k in range(p.loop_total)]
        for k in range(1, len(pts) - 1):
            a += abs((pts[k].x - pts[0].x) * (pts[k + 1].y - pts[0].y) - (pts[k + 1].x - pts[0].x) * (pts[k].y - pts[0].y)) * 0.5
        if a > 1e-6:
            return a
    return a


def check(bpy, keep_module=None, limit=6):
    D = bpy.data
    probs = []
    bake = D.collections.get("VLM.Bake")
    if bake is None:
        return ["no VLM.Bake collection"]
    objs = [o for o in bake.all_objects if o.type == "MESH" and not o.hide_render]
    none_slots, warn_slots, no_tree, mats = [], [], [], set()
    for o in objs:
        for i, m in enumerate(o.data.materials):
            if m is None:
                (none_slots if o.vlmSettings.use_bake else warn_slots).append(f"{o.name}[{i}]")
            elif m.use_nodes and m.node_tree is None:
                no_tree.append(f"{o.name}[{i}]={m.name}")
            else:
                mats.add(m)
    if none_slots:
        probs.append(f"{len(none_slots)} empty material slots on use_bake objects, e.g. {none_slots[:limit]}")
    if warn_slots:
        print(f"[preflight] note: {len(warn_slots)} empty slots on camera-projected objects (default material), e.g. {warn_slots[:3]}", flush=True)
    if no_tree:
        probs.append(f"{len(no_tree)} materials without a node tree, e.g. {no_tree[:limit]}")
    bg = [f"{m.name}>{b}" for m in mats if m.node_tree for b in _broken_groups(m.node_tree, set())]
    if bg:
        probs.append(f"{len(bg)} group nodes with no node tree (dropped library link?), e.g. {bg[:limit]}")
    miss_lib = [l.filepath for l in D.libraries if not os.path.exists(bpy.path.abspath(l.filepath))]
    if miss_lib:
        probs.append(f"missing library files: {miss_lib[:limit]}")
    miss_id = [f"{type(i).__name__}:{i.name}" for coll in (D.materials, D.node_groups, D.images, D.meshes, D.objects)
               for i in coll if getattr(i, "is_missing", False)]
    if miss_id:
        probs.append(f"{len(miss_id)} linked datablocks failed to load, e.g. {miss_id[:limit]}")
    nouv, zerouv = [], []
    for o in objs:
        if not o.vlmSettings.use_bake:
            continue
        a = _uv_area(o.data, "UVMap")
        if a is None:
            nouv.append(o.name)
        elif a <= 1e-9:
            zerouv.append(o.name)
    if nouv:
        probs.append(f"{len(nouv)} use_bake objects without a 'UVMap' layer, e.g. {nouv[:limit]}")
    if zerouv:
        probs.append(f"{len(zerouv)} use_bake objects with zero UVMap area, e.g. {zerouv[:limit]}")
    nan = [o.name for o in objs if any(not math.isfinite(c) for v in o.data.vertices for c in v.co)]
    if nan:
        probs.append(f"non-finite vertex positions on {nan[:limit]}")
    keyed = [o for o in objs if o.data.shape_keys is not None and not o.vlmSettings.indirect_only]
    if keyed:
        grp_fail, grp_note = [], []
        for o in keyed:
            col = next((c for c in bake.children if o.name in c.objects), None)
            n_exp = len([x for x in col.objects if not x.hide_render and not x.vlmSettings.indirect_only]) if col else 0
            is_group = col is not None and col.vlmSettings.bake_mode != "split" and n_exp > 1
            (grp_fail if is_group else grp_note).append(f"{o.name} ({col.name if col else 'nested'})")
        if grp_fail:
            probs.append(f"{len(grp_fail)} shape-keyed meshes in a multi-object group (VLM exports that group in world space under its pivot): "
                         f"{grp_fail[:limit]}; flatten the keys on the bake copy")
        if grp_note:
            print(f"[preflight] note: {len(grp_note)} shape-keyed baked meshes (one-object targets: backface cull at the wrong place), e.g. {grp_note[:3]}", flush=True)
    if keep_module:
        import importlib.util
        spec = importlib.util.spec_from_file_location("table_keep_check", keep_module)
        km = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(km)
        f, _p, _ok = km.violations()
        if f:
            probs.append(f"keep-or-trim policy: {len(f)} KEEP objects would be mesh-optimised, e.g. {[n for n, _ in f[:limit]]}")
    return probs


if __name__ == "__main__":
    import bpy
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    km = argv[argv.index("--keep-module") + 1] if "--keep-module" in argv else None
    p = check(bpy, km)
    for m in p:
        print(f"[preflight] FAIL {m}", flush=True)
    print(f"[preflight] {'FAIL' if p else 'PASS'} ({len(p)} problem(s)) {bpy.data.filepath}", flush=True)
    sys.exit(1 if p else 0)
