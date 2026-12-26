"""Put the kit look on a table's EXISTING steel parts: remap a table's own copies of the look onto the kit's, and adapt parts-library ball guides.

    Blender -b <table.blend> --python bs_upgrade_table.py -- [--remap OLD=plain|wear ...] [--guides NAME,NAME | --guides-coll COLL]
                                                             [--guide-ball-mat "Metal - Aluminium Ball Guide"] [--update] [--save]

  --remap OLD=plain|wear   every user of material OLD gets the kit's plain / wear material instead (TB: 'TB Stainless brushed=plain',
                           'TB Stainless brushed wear=wear': the right ramp, right half-pipe and a tower part share them). OLD is then deleted.
  --guides / --guides-coll ball guides built from the parts library's Lane Guides rig (one solid sheet, UV U along the path, V = z / 1.0625 in,
                           three materials). For each: UVs RESCALED to the kit's 16 in per UV unit (measured per object: a pure scale, U and V
                           keep their direction), faces on --guide-ball-mat -> slot 0 = kit wear, all other faces -> slot 1 = kit plain; no Solidify
                           (the guide is already a solid sheet); custom properties rr_wear_cut 0 (full wear; set your own afterwards) + rr_kind wall.
                           Then the kit's own checks (bs_apply_look check_uv / check_slots) must pass, or NOTHING is changed (exit 2).
                           (Look-dev precedent: TableB/blender/steel_lookdev/build_lookdev.py adapt_guide(), 5 TB guides, 2026-10-03.)
  --patch-v1 MAT           a table's OWN derivative of the v1 kit tree that cannot be swapped (TB: 'TB Stainless brushed wear RH housing', the right
                           half-pipe's wear computed from object-space position): the v1 grain/colour values are moved to the current kit's, at
                           their v1 node names, each first checked to hold the v1 value (refuses otherwise). The per-sheet grain angle / tone (v2) is
                           NOT added to such a copy.
  --uv-layer NAME          the grain UV layer (default `UVMap`; see bs_apply_look.py): guides are rescaled on it and the kit materials read it.
  --update                 replace kit materials already in the file whose kit_version is older (else they are reused as they are).
Without --save everything happens in memory and is reported. With --save: the blend is copied to _backups/ next to it first.
"""
import os
import shutil
import sys
import time

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bs_apply_look as bs  # noqa: E402


def parse(argv):
    a = dict(patch=[], remap=[], guides=[], coll=None, ball="Metal - Aluminium Ball Guide", update=False, save=False)
    it = iter(argv)
    for x in it:
        if x == "--remap":
            old, role = next(it).rsplit("=", 1)
            assert role in ("plain", "wear"), role
            a["remap"].append((old, role))
        elif x == "--patch-v1":
            a["patch"].append(next(it))
        elif x == "--guides":
            a["guides"] += [n for n in next(it).split(",") if n]
        elif x == "--guides-coll":
            a["coll"] = next(it)
        elif x == "--uv-layer":
            bs.set_uv_layer(next(it))
        elif x == "--guide-ball-mat":
            a["ball"] = next(it)
        elif x in ("--update", "--save"):
            a[x[2:]] = True
        else:
            raise SystemExit("unknown argument " + x + "\n" + __doc__)
    return a


def guide_plan(o, ball):
    import numpy as np
    f = bs.uv_frames(o)
    lu, lv = np.linalg.norm(f["dpdu"], axis=1), np.linalg.norm(f["dpdv"], axis=1)
    mu, mv = bs.wmedian(lu, f["area"]), bs.wmedian(lv, f["area"])
    names = [s.material.name if s.material else "" for s in o.material_slots]
    if ball not in names:
        raise bs.Refused(f"{o.name}: no slot with '{ball}' (slots {names}): which faces are the ball side?")
    idx = [0 if names[p.material_index] == ball else 1 for p in o.data.polygons]
    return mu, mv, idx


def adapt_guide(o, plain, wear, mu, mv, idx):
    import numpy as np
    me = o.data
    uvl = me.uv_layers[bs.UV_LAYER]
    arr = np.empty(len(me.loops) * 2, np.float64)
    uvl.data.foreach_get("uv", arr)
    arr = arr.reshape(-1, 2)
    arr[:, 0] *= mu / bs.IN_PER_UV
    arr[:, 1] *= mv / bs.IN_PER_UV
    uvl.data.foreach_set("uv", arr.reshape(-1))
    me.materials.clear()
    me.materials.append(wear)
    me.materials.append(plain)
    me.polygons.foreach_set("material_index", idx)
    me.update()
    if "rr_wear_cut" not in o.keys():
        o["rr_wear_cut"] = 0.0
    o["rr_kind"] = "wall"
    o["kit_adapt"] = f"bs_upgrade_table: UV x({mu / bs.IN_PER_UV:.4f}, {mv / bs.IN_PER_UV:.4f}); ball faces -> kit wear, rest -> kit plain"


V1_TO_KIT = [   # (v1 node name, input index, v1 value, current-kit value source)
    ("roughness (grain)", 0, 0.22, lambda M: M.ROUGHNESS - M.GRAIN_ROUGH_VAR),
    ("Math.006", 1, 0.32, lambda M: 2 * M.GRAIN_ROUGH_VAR),
    ("Math", 1, 1.2, lambda M: M.GRAIN_FINE[0]),
    ("Math.001", 1, 110.0, lambda M: M.GRAIN_FINE[1]),
    ("Math.002", 1, 0.55, lambda M: M.GRAIN_COARSE[0]),
    ("Math.003", 1, 22.0, lambda M: M.GRAIN_COARSE[1]),
    ("Math.047", 1, 0.085, lambda M: M.GRAIN_BUMP),
]


def patch_v1(name, problems):
    import bs_materials as M
    m = bpy.data.materials.get(name)
    if m is None:
        raise bs.Refused(f"--patch-v1: no material '{name}'")
    n = m.node_tree.nodes
    for node, i, v1, _ in V1_TO_KIT:
        x = n.get(node)
        if x is None or abs(x.inputs[i].default_value - v1) > 1e-4:
            problems.append(f"{name}: {node}[{i}] = {None if x is None else x.inputs[i].default_value}, expected the v1 value {v1}: not a v1 kit tree, patch by hand")
    tc = n.get("tint colour")
    if tc is None or abs(tc.inputs[6].default_value[0] - 0.45) > 1e-4:
        problems.append(f"{name}: no 'tint colour' with the v1 colour 0.45")
    if problems:
        return
    for node, i, _, f in V1_TO_KIT:
        n[node].inputs[i].default_value = f(M)
    tc.inputs[6].default_value = (*M.BASE_COLOR, 1.0)
    m["kit_version_patched"] = M.KIT_VERSION
    print(f"[bs_upgrade_table] patched '{name}' v1 -> kit v{M.KIT_VERSION} values (no per-sheet variation)")


def main(argv):
    a = parse(argv)
    guides = [bpy.data.objects[n] for n in a["guides"]]
    if a["coll"]:
        guides += [o for o in bpy.data.collections[a["coll"]].all_objects if o.type == "MESH" and o not in guides]
    # ---- look first: guide plans (UV density, ball faces) and the remap sources; nothing is changed until all pass
    plans = {}
    for o in guides:
        plans[o.name] = guide_plan(o, a["ball"])
    for old, _ in a["remap"]:
        if bpy.data.materials.get(old) is None:
            raise bs.Refused(f"--remap: no material '{old}' in this file")
    pp = []
    for name in a["patch"]:
        patch_v1(name, pp)
    if pp:
        for p in pp:
            print("  - " + p)
        raise bs.Refused("--patch-v1 found trees that are not v1")
    plain, wear = bs.ensure_materials(a["update"])
    for old, role in a["remap"]:
        m = bpy.data.materials[old]
        n = m.users
        m.user_remap(wear if role == "wear" else plain)
        bpy.data.materials.remove(m)
        print(f"[bs_upgrade_table] remapped '{old}' ({n} users) -> '{(wear if role == 'wear' else plain).name}'")
    problems = []
    for o in guides:
        mu, mv, idx = plans[o.name]
        adapt_guide(o, plain, wear, mu, mv, idx)
        p = []
        info = bs.check_uv(o, "wall", "auto", p)
        bs.check_slots(o, "wall", p)
        problems += p
        print(f"[bs_upgrade_table] guide {o.name}: UV was {mu:.2f} / {mv:.2f} in per unit, {idx.count(0)} of {len(idx)} faces on wear; check {'OK' if not p else 'FAILED'} {info}")
    if problems:
        print("\n[bs_upgrade_table] REFUSED after adapting (nothing saved):")
        for p in problems:
            print("  - " + p)
        return 2
    if a["save"]:
        path = bpy.data.filepath
        bk = os.path.join(os.path.dirname(path), "_backups")
        os.makedirs(bk, exist_ok=True)
        dst = os.path.join(bk, os.path.basename(path).replace(".blend", "") + ".pre-steel-kit-v%d-%s.blend" % (bs.KIT_VERSION, time.strftime("%Y%m%d-%H%M%S")))
        shutil.copy2(path, dst)
        bpy.ops.wm.save_mainfile()
        print("[bs_upgrade_table] saved", path, "(backup", dst + ")")
    else:
        print("[bs_upgrade_table] looked only (no --save): nothing written")
    return 0


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    try:
        code = main(argv)
    except bs.Refused as ex:
        print("\n[bs_upgrade_table] REFUSED:", ex, "\nNOTHING WAS CHANGED.")
        code = 2
    sys.stdout.flush()
    if code:
        sys.exit(code)
