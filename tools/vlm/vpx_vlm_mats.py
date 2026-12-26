#!/usr/bin/env python3
"""Add VLM.Bake.Solid / VLM.Bake.Active / VLM.Lightmap to a vpxtool EXTRACT in the VPX 10.8 material format (materials.json -> MATR chunks).
Skill copy, canonical from 2026-10-06 (source TableC/blender/bake2k/p4/p4_vlm_mats.py, TCVlmMats).
usage: vpx_vlm_mats.py <extract dir>   (idempotent; replaces same-name entries). Called by vpx_table_prep.py.

WHY (gotchas " VLM's auto-added ..."): VLM's exporter writes missing VLM materials only into the LEGACY MASI/MATE/PHMA chunks.
VPX 10.8+ drops every legacy material at the first MATR chunk, so the BM_ parts resolve to the dummy material (hot pink, edge 1): pink and blown
out. VLM skips adding them when the SOURCE table already has them, so put them there in the new format. Values = Bad Cats VPW 3.0 = VLM's own
defaults. Check after every export: MATR count == MASI count."""
import json, os, sys
EX = sys.argv[1]
new = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "vlm_materials.json")))
p = os.path.join(EX, "materials.json")
m = [x for x in json.load(open(p)) if x["name"] not in {n["name"] for n in new}]
# vpxtool >= 0.24 writes the material kind as "type_" (older builds "type"): follow whatever the extract already uses, or assemble fails with
# "missing field `type_`" (Table F 2026-10-10, vpxtool 0.24.12)
if m and "type_" in m[0]:
    new = [{("type_" if k == "type" else k): v for k, v in n.items()} for n in new]
elif m and "type" in m[0]:
    new = [{("type" if k == "type_" else k): v for k, v in n.items()} for n in new]
m += new
json.dump(m, open(p, "w"), indent=2)
print("VLM materials added:", [n["name"] for n in new], "-> total", len(m))
