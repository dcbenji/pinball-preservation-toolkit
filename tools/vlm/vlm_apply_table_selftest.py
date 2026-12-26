"""Selftest of vlm_apply_table.py (G06): open a COPY / backup of a table blend (never the live file), snapshot the state, apply the table,
check idempotency (second apply = nothing to do), restore, and compare the snapshot. No save anywhere.

    vlm_locked_run.sh --wait <t>_table.json vlm_apply_table_selftest.py -- --table MAP.json --blend <backup.blend>
"""
import json
import os
import runpy
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
A = sys.argv[sys.argv.index("--") + 1:]
TABLE = A[A.index("--table") + 1]
BLEND = A[A.index("--blend") + 1]
assert "-VLM.blend" not in os.path.basename(BLEND) or "_backups" in BLEND or "/tmp" in BLEND or "scratch" in BLEND, "pass a backup / copy, not the live file"
bpy.ops.wm.open_mainfile(filepath=BLEND)


def snap():
    out = {}
    for o in bpy.data.objects:
        e = dict(cols=sorted(c.name for c in o.users_collection), hide=o.hide_render, props=sorted(k for k in o.keys() if k.startswith(("vlm_apply", "rr_"))))
        if o.type == "MESH":
            me = o.data
            e["slots"] = [(s.link, s.material.name if s.material else None) for s in o.material_slots]
            e["data_mats"] = [m.name if m else None for m in me.materials]
            e["idx"] = hash(tuple(p.material_index for p in me.polygons))
            e["mods"] = [m.name for m in o.modifiers]
            e["uv"] = [u.name for u in me.uv_layers]
        out[o.name] = e
    return out


def run(*extra):
    sys.argv = ["x", "--", "--table", TABLE, "--report", os.path.join(bpy.app.tempdir, "_selftest_report.json")] + list(extra)
    try:
        runpy.run_path(os.path.join(HERE, "vlm_apply_table.py"), run_name="__main__")
    except SystemExit as ex:
        if ex.code:
            raise


s0 = snap()
run()
s1 = snap()
changed = [n for n in s0 if s0[n] != s1[n]]
print(f"[selftest] apply changed {len(changed)} objects")
rep = json.load(open(os.path.join(bpy.app.tempdir, "_selftest_report.json")))
run()                                                  # idempotency: nothing to do
rep2 = json.load(open(os.path.join(bpy.app.tempdir, "_selftest_report.json")))
again = [n for n, v in rep2["objects"].items() if isinstance(v, dict) and v.get("changes")]
print("[selftest] IDEMPOTENT" if not again and not rep2["changed"] else f"[selftest] FAIL second run changed {again}")
run("--restore")
s2 = snap()
diff = [(n, k) for n in s0 for k in s0[n] if n in s2 and s0[n][k] != s2[n][k]]
print("[selftest] RESTORE EXACT" if not diff else f"[selftest] FAIL restore differs: {diff[:12]}")
