"""Object-state dump of a live VLM blend, for the auditor's before/after diff (recipe `vpx-conversion.md`: "an
object-state diff of the live blend before/after the phase"). A flat JSON list of every object's name, collection
path, visibility flags, key transform values and `vlmSettings` fields -- cheaply introspectable, not exhaustive.
Table-agnostic (G01); run against whatever blend Blender has open.

    blender -b <table>-VLM.blend --python vlm_state_dump.py -- --out <dump.json>
    blender -b <table>-VLM.blend --python vlm_state_dump.py --              # prints to stdout

This tool only dumps -- diff two dumps with a plain `diff <(jq -S . before.json) <(jq -S . after.json)` or similar.
"""
import json
import os
import sys

import bpy

_VLM_ATTRS = ("use_bake", "bake_width", "bake_height", "bake_mask", "hide_from_others", "bake_normalmap",
              "bake_nestmap", "enable_aoi", "light_mode", "world", "render_height", "padding", "tex_size")


def _vlm_fields(o):
    """Whatever vlmSettings fields exist and are set on this object/collection/light/scene -- the PropertyGroup
    differs by datablock type and by the installed VLM version, so this reads defensively instead of assuming."""
    vs = getattr(o, "vlmSettings", None)
    if vs is None:
        return {}
    out = {}
    for attr in _VLM_ATTRS:
        if hasattr(vs, attr):
            v = getattr(vs, attr)
            out[attr] = v.name if hasattr(v, "name") else v
    return out


def _collection_of(o, membership):
    names = membership.get(o.name)
    return sorted(names) if names else []


def dump_state(bpy_=bpy):
    D = bpy_.data
    membership = {}
    for c in D.collections:
        for o in c.objects:
            membership.setdefault(o.name, set()).add(c.name)

    objects = []
    for o in D.objects:
        try:
            rec = {
                "name": o.name,
                "type": o.type,
                "collections": _collection_of(o, membership),
                "library": o.library.name if o.library else None,
                "parent": o.parent.name if o.parent else None,
                "hide_render": o.hide_render,
                "hide_viewport": bool(o.hide_get()) if hasattr(o, "hide_get") else None,
                "location": [round(v, 5) for v in o.location],
                "rotation_euler": [round(v, 5) for v in o.rotation_euler],
                "scale": [round(v, 5) for v in o.scale],
                "vlmSettings": _vlm_fields(o),
            }
        except Exception as e:  # one odd object should not blow up the whole dump
            rec = {"name": getattr(o, "name", "?"), "error": str(e)}
        objects.append(rec)

    return {
        "filepath": D.filepath,
        "object_count": len(objects),
        "library_count": len(D.libraries),
        "libraries": sorted(l.name for l in D.libraries),
        "objects": sorted(objects, key=lambda r: r["name"]),
    }


def _main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    out = argv[argv.index("--out") + 1] if "--out" in argv else None
    state = dump_state(bpy)
    if out:
        out_dir = os.path.dirname(os.path.abspath(out))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(out, "w") as f:
            json.dump(state, f, indent=2)
        print(f"[vlm_state_dump] {state['object_count']} objects, {state['library_count']} libraries -> {out}")
    else:
        print(json.dumps(state, indent=2))


if __name__ == "__main__":
    _main()
