#!/usr/bin/env python3
"""Prepare the table COPY a VLM bake exports into (edit a vpxtool EXTRACT, then assemble + verify). Skill copy, canonical from 2026-10-06
(source TableC/blender/bake2k/p4/p4_table_edit.py, TCBake2k-P4). Idempotent; prints every change.

usage: vpx_table_prep.py <extract dir> [--hide-list hide_list.json] [--keep-faders] [--keep-playfield-material] [--no-vlm-mats]

  --hide-list  JSON {"types": {item name: VPX type}}: items the bake replaces (visible false; walls top + side off; colliders stay collidable)
  faders       every Light fader -> "none" (for tables whose ROM does the fading; any VPX fade lags) unless --keep-faders
  playfield_material cleared (pink / grey wash otherwise) unless --keep-playfield-material
  VLM materials in the 10.8 format (vpx_vlm_mats.py) unless --no-vlm-mats

Flow: vpxtool extract -f <copy.vpx> -> this -> vpxtool assemble -f <extract> <copy.vpx> -> vpxtool verify -> re-extract and diff.
Edit the copy IN PLACE at the path the bake signed (VLM's batch signature hashes table_file), then re-export with vlm_reexport.py."""
import glob, json, os, subprocess, sys
a = sys.argv[1:]
EX = a[0]
def opt(k): return a[a.index(k) + 1] if k in a else None
def load(p): return json.load(open(p))
def save(p, d): json.dump(d, open(p, "w"), indent=2)
n = {"hide": 0, "fader": 0}
if opt("--hide-list"):
    _idx = None
    for name, t in load(opt("--hide-list"))["types"].items():
        p = os.path.join(EX, "gameitems", f"{t}.{name}.json")
        if not os.path.exists(p):   # vpxtool >= 0.24 sanitises file names ('A - B' -> 'A___B'): find the item by its NAME (Table E 2026-10-29)
            if _idx is None:
                _idx = {}
                for q in glob.glob(os.path.join(EX, "gameitems", "*.json")):
                    try:
                        d_ = load(q); t_ = list(d_)[0]; _idx[(t_, d_[t_].get("name"))] = q
                    except Exception:
                        pass
            p = _idx.get((t, name), p)
        if not os.path.exists(p):
            print("MISSING", t, name); continue
        d0 = load(p); d = d0[t]
        if t == "Wall":
            d["is_top_bottom_visible"] = False; d["is_side_visible"] = False
        elif t == "Light":
            d["visible"] = False
        else:
            assert "is_visible" in d, p
            d["is_visible"] = False
        save(p, d0); n["hide"] += 1
if "--keep-faders" not in a:
    for p in glob.glob(os.path.join(EX, "gameitems", "Light.*.json")):
        d0 = load(p); d = d0["Light"]
        if d.get("fader") != "none":
            d["fader"] = "none"; save(p, d0); n["fader"] += 1
if "--keep-playfield-material" not in a:
    g = os.path.join(EX, "gamedata.json"); d = load(g)
    print("playfield_material", repr(d["playfield_material"]), "-> ''; image", d["image"])
    d["playfield_material"] = ""
    save(g, d)
print(n)
if "--no-vlm-mats" not in a:
    subprocess.check_call([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vpx_vlm_mats.py"), EX])
