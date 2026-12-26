"""Table-agnostic KEEP-or-trim policy guard (G24; generalized from TableC/blender/scripts/tc_keep_policy_check.py,
FIXBATCH 2026-10-08). READ-ONLY; fails (exit 1) when a KEEP-class bake object would be mesh-optimised by VLM.

    blender -b <table>-VLM.blend --python vlm_keep_policy.py -- --rules <t>_keep_policy.json [--strict]

VLM optimises (merge, limited dissolve, LOD decimate, backface removal) a bake object iff `not use_bake and not
no_mesh_optimization` (vlm_meshes_baker.py l.204). KEEP classes (recipe phase 8.1: hole walls, insert-pocket walls,
rollover/gate wires, leaf switches, VUK arms, plunger spring, thin plastics, anything seen into or around) lose real
detail to that on thin parts, so every KEEP object must have `use_bake` or `no_mesh_optimization` set.

Rules file (`<t>_keep_policy.json`, lives beside `<t>_table.json`; see `keep_policy.example.json` in this folder):
    {
      "skip_prefixes": ["BakeMask", "KIT ", "INS ", "TXT "],   # never a KEEP object (helper/kit/overlay prims)
      "skip_custom_prop": "tc_pose",                            # objects carrying this custom prop are regenerated elsewhere, skip
      "name_regex_classes": {"wire": "^(Gate\\w*\\.Wire|sw(Inlane\\d|LeftOrbit|...))$"},
      "name_prefix_classes": {"LeafSwitch": "LeafSwitch", "VUKArm": "VUKArm"},
      "exact_name_classes": {"HW.Plunger.Spring": "plunger spring"},
      "name_substr_classes": {"plastic": "thin plastic"},        # case-insensitive substring match on object name
      "material_prefix_classes": {"Plastic -": "thin plastic", "Lane - Plastic": "thin plastic"},
      "exclude_name_prefixes": ["HW."],                           # library hardware: never a KEEP class even if another rule matches
      "pending_names": [],                                        # objects owned by another in-flight agent; reported but don't fail unless --strict
      "object_types": ["MESH"]                                    # optional; default ["MESH"]. Add "CURVE" for curve-built parts (rubber bands, sling poses)
    }
Every *_classes dict maps a match -> a human-readable label used only in PASS/FAIL output. A rules file with empty/missing
sections is valid (no KEEP objects match, the check trivially passes) -- fill it in as the table's phase 8.1 does.

Importable: keep_class(ob, rules) -> label or None; violations(rules) -> (fails, pending, ok_count).
Wired into bake_preflight.py's `--keep-module` hook (a module with violations() -> (fails, pending, ok)): pass this file's
path there plus `--keep-rules <t>_keep_policy.json` once bake_preflight.py is extended to forward that argument, or call
`violations()` directly from a thin per-table wrapper module (see bake_preflight.py's existing hook docstring).
"""
import json
import re
import sys

import bpy


def load_rules(path):
    with open(path) as f:
        r = json.load(f)
    r.setdefault("skip_prefixes", [])
    r.setdefault("skip_custom_prop", None)
    r.setdefault("name_regex_classes", {})
    r.setdefault("name_prefix_classes", {})
    r.setdefault("exact_name_classes", {})
    r.setdefault("name_substr_classes", {})
    r.setdefault("material_prefix_classes", {})
    r.setdefault("exclude_name_prefixes", [])
    r.setdefault("pending_names", [])
    r.setdefault("object_types", ["MESH"])
    r["_name_regex_compiled"] = {label: re.compile(pat) for label, pat in r["name_regex_classes"].items()}
    return r


def keep_class(o, rules):
    n = o.name
    if rules["skip_prefixes"] and n.startswith(tuple(rules["skip_prefixes"])):
        return None
    if rules["skip_custom_prop"] and rules["skip_custom_prop"] in o.keys():
        return None
    for label, pat in rules["_name_regex_compiled"].items():
        if pat.match(n):
            return label
    for prefix, label in rules["name_prefix_classes"].items():
        if n.startswith(prefix):
            return label
    exact = rules["exact_name_classes"].get(n)
    if exact:
        return exact
    # exclude_name_prefixes is checked AFTER exact/regex/prefix classes so a specific exact-name rule (e.g.
    # "HW.Plunger.Spring") can still win over a broader exclusion prefix (e.g. "HW.") that would otherwise shadow it.
    if rules["exclude_name_prefixes"] and n.startswith(tuple(rules["exclude_name_prefixes"])):
        return None
    for sub, label in rules["name_substr_classes"].items():
        if sub.lower() in n.lower():
            return label
    for mat_prefix, label in rules["material_prefix_classes"].items():
        for s in o.material_slots:
            if s.material and s.material.name.startswith(mat_prefix):
                return label
    return None


def optimised(o):
    v = o.vlmSettings
    return (not v.use_bake) and (not v.no_mesh_optimization)


def violations(rules):
    fails, pending, ok = [], [], 0
    if "VLM.Bake" not in bpy.data.collections:
        return fails, pending, ok
    for o in bpy.data.collections["VLM.Bake"].all_objects:
        if o.type not in rules["object_types"]:
            continue
        if o.name in rules["pending_names"]:
            if optimised(o):
                pending.append((o.name, "pending (other agent)"))
            else:
                ok += 1
            continue
        k = keep_class(o, rules)
        if k is None:
            continue
        if optimised(o):
            fails.append((o.name, k))
        else:
            ok += 1
    return fails, pending, ok


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--rules" not in argv:
        sys.exit("usage: blender -b <table>-VLM.blend --python vlm_keep_policy.py -- --rules <t>_keep_policy.json [--strict]")
    rules = load_rules(argv[argv.index("--rules") + 1])
    strict = "--strict" in argv

    f, p, ok = violations(rules)
    for n, k in f:
        print(f"[keep] FAIL {n} ({k}): mesh optimisation ON")
    for n, k in p:
        print(f"[keep] PENDING {n} ({k}): mesh optimisation ON (expected use_bake True or no_mesh_optimization True)")
    print(f"[keep] {ok} KEEP objects ok, {len(f)} fail, {len(p)} pending -> {'FAIL' if f or (strict and p) else 'PASS'}")
    if f or (strict and p):
        sys.exit(1)
