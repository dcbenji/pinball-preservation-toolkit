#!/usr/bin/env python3
"""Pre-bake unwrap plan: inventory_raw.json (vlm_uv_inventory.py) + a rules json -> uv_plan.json + UNWRAP-PLAN.md. Plain Python 3
(no Blender). G07 (recipe vpx-conversion.md 10.1); generalised from TableC `tc_uv_plan.py` (the author 2026-10-04): The user's unwrap
rule (recipes/vlm-bake/2-prebake.md A "Unwrap policy") lives in the RULES FILE, not in code.

    python3 vlm_uv_plan.py --inventory <P>/blender/uv/inventory_raw.json --rules <P>/blender/uv/<t>_uv_rules.json \
        --out-json <P>/blender/uv/uv_plan.json --out-md <P>/blender/UNWRAP-PLAN.md [--table-name TableF]

Rules file (`uv_rules.example.json` is the template, ordered, FIRST matching class wins):
  thresholds        usable-UV test (overlap_pct, aniso, dstd, degenerate_frac), gap/border formula inputs, rail retess edge length
  stash_layer       name of the preserved texture-UV layer (TC `TCTex`, Table F `TFTex`)
  mover_collection_regex   collections whose objects are movables
  sheet_categories  {name: {multiplier, note}} for the sheet-size category column (match vlm_bake_sizes_config categories)
  classes[]         {name, match{names|name_regex|name_prefix|collections|top_collection|types|mat_regex|clear|helper|mover|use_bake_now|
                      has_uvmap},  when{y_frac_lt|y_frac_gt|area_lt|area_gt|uv_usable|verts_gt},  action, uv_usable_action,
                      else{action,reason}, tier, reason, stash (auto|true|false), sheet_category, provisional, uvcheck_exceptions,
                      fixed_size, bake_deferred}
                    y_frac = 0 at the top edge of the playfield .. 1 at the apron (canvas y, from the inventory's playfield bbox).
  open_questions[]  text lines copied into the plan's "Open questions" section
Actions: na-helper | keep-projected | unwrap-solid | unwrap-rail | keep-uv-use-bake | already-baked | mover-use-bake | mover-unwrap |
         mover-projected | REVIEW.  Output per object: action, tier, reason, stash flag, sheet category, UV-check targets, texel estimate.
"""
import argparse
import collections
import json
import os
import re
import sys

DEFAULT_THRESH = dict(overlap_pct=1.0, aniso=2.0, dstd=1.0, degenerate_frac=0.01, padding=1, rail_retess_edge_in=0.5, target_px_per_in=45, sheet_max_px=2048,
                      flip_share=0.02, density_px_per_in=[45, 90, 170])
UNWRAPS = ("unwrap-solid", "unwrap-rail", "mover-unwrap")
BAKED_ON = ("unwrap-solid", "unwrap-rail", "keep-uv-use-bake", "already-baked", "mover-use-bake", "mover-unwrap")


def fam(n):
    return re.sub(r"\d+$", "", re.sub(r"(?<=\D)\d+(?=\.|$)", "#", n))


def as_list(v):
    return v if isinstance(v, list) else [v]


def is_clear(r, pf_name, rules=None):
    """rules `clear_mat_regex` (+ `clear_names`) decide when given: the node flags are noisy on toolkit materials (dead
    Transparent / Glass nodes inside shared groups). Without them, TC's test: a Transparent / Glass / Refraction / Translucent
    BSDF in the material."""
    f = set(r.get("mat_clear_flags") or [])
    if r["name"] == pf_name:
        return False                       # its transparent BSDF is the insert windows, handled by the insert kit
    if rules and (rules.get("clear_mat_regex") or rules.get("clear_names")):
        return (r["name"] in rules.get("clear_names", [])
                or any(re.search(x, m) for x in rules.get("clear_mat_regex", []) for m in (r.get("mats") or []) if m))
    return bool(f & {"BSDF_TRANSPARENT", "BSDF_GLASS", "BSDF_REFRACTION", "BSDF_TRANSLUCENT"})


def uv_state(r, th):
    uv = r.get("uv") or {}
    layers = r.get("uv_layers") or []
    s = {"layers": layers, "has_UVMap": "UVMap" in layers, "render_active": r.get("uv_render_active")}
    if r["type"] != "MESH":
        s["note"] = "curve object: no UV (VLM converts it to a mesh)"
        s["usable"] = False
        return s
    if uv.get("skipped"):
        s["note"] = uv["skipped"]
    if uv.get("error"):
        s["note"] = "uv error " + uv["error"]
    if "islands" in uv:
        s.update(islands=uv.get("islands"), overlap_pct=round(100 * uv["overlap"], 2) if uv.get("overlap") is not None else None,
                 in_range=uv.get("in_range"), aniso_mean=round(uv["aniso_mean"], 2) if uv.get("aniso_mean") else None,
                 aniso_best=round(uv["aniso_best"], 2) if uv.get("aniso_best") else None, aspect_k=round(uv.get("aspect_k", 1.0), 2),
                 density_std_log2=round(uv["density_std_log2"], 2) if uv.get("density_std_log2") is not None else None,
                 degenerate_tris=uv.get("degenerate_tris"), seam_hidden_frac=round(uv["seam_hidden_frac"], 2) if "seam_hidden_frac" in uv else None)
        tris = max(r.get("base_tris") or 1, 1)
        s["usable"] = bool(s["has_UVMap"] and uv.get("in_range") and (s["overlap_pct"] or 0) <= th["overlap_pct"]
                           and (uv.get("aniso_best") or uv.get("aniso_mean") or 99) <= th["aniso"] and (uv.get("density_std_log2") or 0) <= th["dstd"]
                           and (uv.get("degenerate_tris") or 0) / tris <= th["degenerate_frac"])
    else:
        s["usable"] = False
    return s


def match(rule_m, ctx):
    r = ctx["r"]
    for k, v in (rule_m or {}).items():
        vals = as_list(v)
        if k == "names":
            ok = r["name"] in vals
        elif k == "name_regex":
            ok = any(re.search(x, r["name"]) for x in vals)
        elif k == "name_prefix":
            ok = any(r["name"].startswith(x) for x in vals)
        elif k == "collections":
            ok = any(re.search(x, c) for x in vals for c in r.get("collections", []))
        elif k == "top_collection":
            ok = any(re.search(x, r.get("top_collection") or "") for x in vals)
        elif k == "types":
            ok = r["type"] in vals
        elif k == "mat_regex":
            ok = any(re.search(x, m) for x in vals for m in (r.get("mats") or []) if m)
        elif k == "clear":
            ok = ctx["clear"] == bool(v)
        elif k == "helper":
            ok = bool(r.get("helper")) == bool(v)
        elif k == "mover":
            ok = ctx["mover"] == bool(v)
        elif k == "use_bake_now":
            ok = bool(r.get("use_bake")) == bool(v)
        elif k == "has_uvmap":
            ok = ("UVMap" in (r.get("uv_layers") or [])) == bool(v)
        else:
            raise SystemExit(f"unknown match key {k!r}")
        if not ok:
            return False
    return True


def when_ok(w, ctx):
    r, st = ctx["r"], ctx["uv"]
    for k, v in (w or {}).items():
        if k == "y_frac_lt":
            ok = ctx["yf"] is not None and ctx["yf"] < v
        elif k == "y_frac_gt":
            ok = ctx["yf"] is not None and ctx["yf"] > v
        elif k == "area_lt":
            ok = (r.get("area_in2") or 0) < v
        elif k == "area_gt":
            ok = (r.get("area_in2") or 0) > v
        elif k == "uv_usable":
            ok = bool(st["usable"]) == bool(v)
        elif k == "verts_gt":
            ok = (r.get("verts") or 0) > v
        else:
            raise SystemExit(f"unknown when key {k!r}")
        if not ok:
            return False
    return True


def sheet_cat_from_config(r, cfg_cats):
    """Same matching as vlm_bake_sizes._category (collections / name_prefixes / y window; y = BLENDER y = -canvas y)."""
    if not cfg_cats:
        return None
    yb = -(r.get("center_in") or [0, 0, 0])[1]
    for cat in cfg_cats:
        hit = bool(set(cat.get("collections", [])) & set(r.get("collections", []))) or any(r["name"].startswith(p) for p in cat.get("name_prefixes", []))
        if not hit:
            continue
        if "y_max_in" in cat and yb > cat["y_max_in"]:
            continue
        if "y_min_in" in cat and yb < cat["y_min_in"]:
            continue
        return cat["name"]
    return "default"


def classify(raw, rules):
    th = dict(DEFAULT_THRESH, **rules.get("thresholds", {}))
    meta = raw["meta"]
    if "padding" not in rules.get("thresholds", {}) and meta.get("padding") is not None:
        th["padding"] = int(meta["padding"])          # the scene's VLM padding decides the gap target
    pf_name = rules.get("playfield_object") or meta.get("playfield") or "Playfield"
    py = meta.get("playfield_y_in")
    mover_re = rules.get("mover_collection_regex")
    stash_layer = rules.get("stash_layer", "TexUV")
    cfg_cats = None
    if rules.get("bake_sizes_config") and os.path.exists(os.path.expanduser(rules["bake_sizes_config"])):
        cfg_cats = json.load(open(os.path.expanduser(rules["bake_sizes_config"]))).get("categories")
    rows = []
    for r in raw["objects"]:
        mover = bool(mover_re and any(re.search(mover_re, c) for c in r.get("collections", []))) or bool(r.get("is_movable"))
        cy = (r.get("center_in") or [0, 0, 0])[1]
        yf = None if not py or py[1] <= py[0] else (cy - py[0]) / (py[1] - py[0])
        st = uv_state(r, th)
        clear = is_clear(r, pf_name, rules) if not r.get("helper") else False
        ctx = dict(r=r, uv=st, clear=clear, mover=mover, yf=yf)
        hit, el = None, None
        for cl in rules["classes"]:
            if not match(cl.get("match"), ctx):
                continue
            if cl.get("when") and not when_ok(cl["when"], ctx):
                if "else" in cl:                    # terminal else row: the class matched by name, the position / size window failed
                    hit, el = cl, cl["else"]
                    break
                continue                            # no else: `when` is just one more match condition, try the next class
            hit = cl
            break
        if hit is None:
            hit = {"name": "Z. Unclassified", "action": "REVIEW", "tier": "?", "reason": "no rule matched"}
        cl = hit
        action, reason, tier = cl["action"], cl.get("reason", ""), cl.get("tier", "-")
        if "uv_usable_action" in cl and st["usable"]:
            action = cl["uv_usable_action"]
            reason = cl.get("uv_usable_reason", reason)
        if el:
            action, reason, tier = el["action"], el.get("reason", reason), el.get("tier", "C")
        # stash: the old UVMap is a texture mapping when a material reads it implicitly (or the rule forces it)
        stash_rule = cl.get("stash", "auto")
        has_uv = "UVMap" in (r.get("uv_layers") or [])
        stash_done = stash_layer in (r.get("uv_layers") or [])
        stash = False
        if action in ("unwrap-solid", "unwrap-rail", "mover-unwrap") and has_uv:
            implicit = [u for u in (r.get("mat_uv_readers") or []) if u.startswith(("IMAGE_IMPLICIT", "TEXCOORD_UV", "UVMAPNODE:UVMap", "ATTR:UVMap"))]
            stash = (stash_rule is True) or (stash_rule == "auto" and bool(implicit))
        rec = {"name": r["name"], "class": cl["name"], "top_collection": r.get("top_collection"), "collections": r.get("collections"),
               "type": r["type"], "action": action, "tier": tier, "reason": reason,
               "provisional": bool(el.get("provisional", False) if el else cl.get("provisional")), "use_bake_now": bool(r.get("use_bake")), "bake_to": r.get("bake_to"),
               "bake_mask_now": r.get("bake_mask"), "clear": clear, "mover": mover,
               "modifiers": [m["name"] for m in r.get("mods", [])], "noexp": any("NoExp" in m["name"] for m in r.get("mods", [])),
               "tris_base": r.get("base_tris"), "tris_export": r.get("export_tris"), "tris_render": r.get("render_tris"),
               "area_in2": r.get("area_in2"), "dims_in": r.get("dims_in"), "center_canvas_in": r.get("center_in"),
               "y_frac": None if yf is None else round(yf, 3), "cam_dist_in": r.get("cam_dist_in"),
               "materials": [m for m in r.get("mats", []) if m], "uv_now": st, "mesh_name": r.get("mesh_name"),
               "mesh_users": r.get("data_users"), "stash": bool(stash), "stash_already_done": bool(stash_done and has_uv),
               "mat_uv_readers": r.get("mat_uv_readers"),
               "sheet_category": sheet_cat_from_config(r, cfg_cats) or cl.get("sheet_category", "default")}
        if cl.get("fixed_size"):
            rec["fixed_size"] = cl["fixed_size"]
        if cl.get("bake_deferred"):
            rec["bake_deferred"] = cl["bake_deferred"]
        if cl.get("uvcheck_exceptions"):
            rec["uvcheck_exceptions"] = cl["uvcheck_exceptions"]
        ed = r.get("edge_len_in")
        if action == "unwrap-rail" and ed and ed["p95"] > th["rail_retess_edge_in"]:
            rec["retess_first"] = f"edge p95 {ed['p95']} in > {th['rail_retess_edge_in']}: look at the bends for kinks; re-tessellate (G25 metal_retess) before vlm_uv_rail if the checker shows facets"
        if action in BAKED_ON or action == "mover-projected":
            rec["unwrapped_by_rule"] = action in UNWRAPS
        mult = rules.get("sheet_categories", {}).get(rec["sheet_category"], {}).get("multiplier", 1.0)
        if rec["area_in2"] and action not in ("keep-projected", "na-helper", "mover-projected"):
            pp = th.get("target_px_per_in", 45) * mult
            rec["est_sheet_px"] = int(max(64, ((rec["area_in2"] * pp * pp / 0.55) ** 0.5 // 8 + 1) * 8))
        if action in UNWRAPS and rec["area_in2"]:
            rec["texels_M"] = {str(d): round(rec["area_in2"] * d * d / 1e6, 3) for d in th["density_px_per_in"]}
        rows.append(rec)
    return rows, th, meta, stash_layer


def sheet_suggestion(rows, meta, rules):
    cats = []
    movs = sorted({c for x in rows if x["mover"] for c in (x["collections"] or [])})
    sc = rules.get("sheet_categories", {})
    if movs and "movables" in sc:
        cats.append({"name": "movables", "multiplier": sc["movables"]["multiplier"], "collections": movs})
    if "flipper-area plastics" in sc:
        py = meta.get("playfield_y_in") or [0, 45]
        cats.append({"name": "flipper-area plastics", "multiplier": sc["flipper-area plastics"]["multiplier"], "name_prefixes": rules.get("flipper_area_prefixes", ["PL."]),
                     "y_max_in": round(-(py[0] + (py[1] - py[0]) * rules.get("flipper_area_y_frac", 0.62)), 1)})
    return {"_doc": "starting point for <t>_bake_sizes.json (vlm_bake_sizes.py, 10.8): y in BLENDER inches (negative toward the flippers)", "categories": cats}


def build_plan(rows, th, meta, stash_layer, rules, table_name):
    exc = {x["name"]: x["uvcheck_exceptions"] for x in rows if x.get("uvcheck_exceptions")}
    pad = th["padding"]
    return {"table": table_name, "stash_layer": stash_layer, "source_blend": meta.get("blend"), "camera_canvas_in": meta.get("camera_in"),
            "playfield_y_in": meta.get("playfield_y_in"),
            "uvcheck": {"in_01": True, "overlap_pct_max": th["overlap_pct"], "aniso_max": th["aniso"], "density_spread_stops_max": th["dstd"],
                        "flip_share_max": th["flip_share"], "padding": pad, "gap_px_min": 2 * (pad + 1), "border_px_min": pad + 1,
                        "note": "gap/border at the REAL sheet size (bake_width x bake_height); padding = scene vlmSettings.padding (inventory meta says "
                                f"{meta.get('padding')})"},
            "uvcheck_exceptions": exc, "bake_sizes_suggestion": sheet_suggestion(rows, meta, rules), "sheet_categories": rules.get("sheet_categories", {}), "thresholds": th, "objects": rows}


def md(rows, th, meta, stash_layer, rules, table_name, src_note):
    out, P = [], None
    P = out.append
    n_total = len(rows)
    real = [x for x in rows if x["action"] != "na-helper"]
    cnt = collections.Counter(x["action"] for x in rows)
    P(f"# {table_name} pre-bake UV unwrap plan\n")
    P(src_note + "\n")
    P("## 1. Headline\n")
    P(f"- `{meta.get('root', 'VLM.Bake')}` holds **{n_total} objects**; {cnt.get('na-helper', 0)} are insert-kit helpers (`bake_to`, export nothing), so **{len(real)} real bake objects**.")
    P("- Counts by action:")
    for a, n in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0])):
        P(f"  - `{a}`: {n}")
    unwrap = [x for x in rows if x["action"] in UNWRAPS]
    P(f"- **{len(unwrap)} objects get a new `UVMap`** ({sum(1 for x in rows if x['action'] == 'unwrap-solid')} solid, {sum(1 for x in rows if x['action'] == 'unwrap-rail')} rail, {sum(1 for x in rows if x['action'] == 'mover-unwrap')} mover); "
      f"**{sum(1 for x in rows if x['action'] in ('keep-uv-use-bake', 'mover-use-bake'))} keep a usable UV and only get use_bake ON**; "
      f"**{cnt.get('already-baked', 0)} are already UV-baked**; **{cnt.get('keep-projected', 0) + cnt.get('mover-projected', 0)} stay camera-projected**.")
    st = [x for x in rows if x["stash"]]
    P(f"- **Stash needed before re-unwrap: {len(st)} objects** (`UVMap` -> `{stash_layer}`, render-active, UV Map nodes re-pointed): "
      + ", ".join(f"`{x['name']}`" for x in st[:40]) + (f" ... (+{len(st) - 40})" if len(st) > 40 else "") + ".")
    P(f"- Clear parts needing a bake mask (phase 10.10): **{sum(1 for x in rows if x['clear'] and x['action'] != 'keep-projected')}** unwrapped / baked, "
      f"{sum(1 for x in rows if x['clear'] and x['action'] == 'keep-projected')} projected (masks still apply when baked); already with a mask: {sum(1 for x in rows if x['bake_mask_now'])}.")
    prov = [x for x in rows if x["provisional"]]
    P(f"- PROVISIONAL calls (judgement, listed in section 8): {len(prov)} objects.\n")
    P("## 2. How objects were classified\n")
    P(rules.get("_rule_text", "the user's rule (Bake pipeline 1): anything that would look wrong in 3D when the player's view moves a little from the bake camera. Always: every rail / wireform, every plastic, clear parts, flippers, the rubbers nearest the camera, the plastic posts visible in the top third, movables; the playfield is UV-baked in a final bake; projection stays for far, flat, low parts."))
    P("- \"UV today\" = islands, overlap (share of covered texels used twice, 512 raster), area-weighted anisotropy, texel-density spread, and whether a layer named exactly `UVMap` exists. \"usable\" = `UVMap`, inside 0..1, overlap <= %g %%, aniso <= %g, density spread <= %g stop, degenerate tris <= %g %%." % (th["overlap_pct"], th["aniso"], th["dstd"], 100 * th["degenerate_frac"]))
    P("- Position tests use `y_frac` = 0 at the top edge of the playfield .. 1 at the apron (playfield canvas y %s in).\n" % (meta.get("playfield_y_in"),))
    P("## 3. Inventory by class\n")
    P("tris = base / export (mesh baker: modifiers until the first `NoExp`) / render (all modifiers).\n")
    classes = collections.OrderedDict()
    for x in sorted(rows, key=lambda x: (x["class"], x["name"])):
        classes.setdefault(x["class"], []).append(x)

    def names(ns):
        return ", ".join(f"`{x}`" for x in ns) if len(ns) <= 5 else f"`{ns[0]}` ... `{ns[-1]}`"

    def uvtxt(g):
        u = g[0]["uv_now"]
        if g[0]["type"] == "CURVE":
            return "none (curve)"
        if "islands" not in u:
            return "none" if not u.get("note") else u["note"]
        ovs = [x["uv_now"].get("overlap_pct") for x in g if x["uv_now"].get("overlap_pct") is not None]
        ov = (f"{min(ovs):g}" if ovs and min(ovs) == max(ovs) else f"{min(ovs):g}-{max(ovs):g}") if ovs else "?"
        return f"{u['islands']} isl, ov {ov} %, aniso {u.get('aniso_mean')}" + (", UVMap" if u["has_UVMap"] else ", NO UVMap") + (" (usable)" if u.get("usable") else "")

    for cname, recs in classes.items():
        P(f"### {cname}  ({len(recs)} objects)\n")
        if cname.startswith("M.") or recs[0]["action"] == "na-helper":
            P(f"| {len(recs)} insert-kit helper objects | `bake_to` set: render inside their target, export nothing | N/A |\n")
            continue
        P("| objects | n | tris | area in2 | UV today | action | stash | sheet | why |")
        P("|---|---|---|---|---|---|---|---|---|")
        groups = collections.OrderedDict()
        for x in recs:
            groups.setdefault((fam(x["name"]) if len(recs) > 6 else x["name"], x["action"], x["reason"], x["stash"], x["sheet_category"]), []).append(x)
        for (k, act, why, stash, sc), g in groups.items():
            t = g[0]
            tr = f"{t['tris_base']} / {t['tris_export']} / {t['tris_render']}" + (" (first)" if len(g) > 1 else "")
            ars = [x["area_in2"] for x in g if x["area_in2"]]
            ar = (f"{min(ars):g}" if min(ars) == max(ars) else f"{min(ars):g}-{max(ars):g}") if ars else "-"
            P(f"| {names([x['name'] for x in g])} | {len(g)} | {tr} | {ar} | {uvtxt(g)} | `{act}`{' PROVISIONAL' if t['provisional'] else ''} | {'yes' if stash else '-'} | {sc} | {why} |")
        P("")
    P("## 4. Rails / wireforms\n")
    rails = [x for x in rows if x["action"] == "unwrap-rail"]
    if rails:
        P("Tool: `vlm_uv_rail.py --objects <list> --out <dir> --images` (seam underneath, one straight strip per wire, caps as discs), look at the checker renders before `--save`.")
        for x in rails:
            P(f"- `{x['name']}`: {x['tris_base']} tris, area {x['area_in2']} in2, UV today: {uvtxt([x])}" + (f"; **{x['retess_first']}**" if x.get("retess_first") else "") + (", stash first" if x["stash"] else ""))
            d = RAILREP.get(x["name"])
            if d:
                st = d["stats"]
                comps = d.get("components", [])
                fb = sum(1 for c in comps if c.get("fallback"))
                net = sum(1 for c in comps if c.get("network"))
                sw, sh = d["sheet_px"]
                bad = []
                if fb:
                    bad.append(f"{fb} of {len(comps)} components have no tube caps and fell back to Smart UV Project (open-ended tubes: vlm_uv_rail wants planar cap n-gons)")
                if net:
                    bad.append(f"{net} fused-wire network component(s)")
                if st["overlap_pct"] > th["overlap_pct"]:
                    bad.append(f"overlap {st['overlap_pct']:.1f} %")
                if st["aniso_mean"] > th["aniso"]:
                    bad.append(f"aniso {st['aniso_mean']:.2f}")
                if st["density_std_log2"] > th["dstd"]:
                    bad.append(f"density spread {st['density_std_log2']:.1f} stops")
                if max(sw, sh) > th.get("sheet_max_px", 2048):
                    bad.append(f"sheet {sw}x{sh} exceeds {th.get('sheet_max_px', 2048)} (lower --density)")
                P(f"  - dry run (in memory, sheet-w {sw}): {d['islands']} islands, {d['density_px_per_in']} px/in, sheet {sw}x{sh}, aniso {st['aniso_mean']:.2f} (p95 {st['aniso_p95']:.1f}), spread {st['density_std_log2']:.2f} stops, overlap {st['overlap_pct']:.2f} %, "
                  f"seams {100 * d['seams']['seam_hidden_frac']:.0f} % hidden. " + ("**Verdict: needs work** - " + "; ".join(bad) if bad else "Verdict: passes the numbers (look at the checker renders)."))
    else:
        P("None.")
    P("")
    P("## 5. Movers\n")
    mv = [x for x in rows if x["mover"]]
    mc = collections.Counter(x["action"] for x in mv)
    P(f"- {len(mv)} movables: " + ", ".join(f"`{a}` {n}" for a, n in sorted(mc.items())) + ". Sheets: x%s per `Mov` category (Bake pipeline 3); atlas overlap checked before use_bake (GOTCHAS \"Movables ship with use_bake OFF\")." % rules.get("sheet_categories", {}).get("movables", {}).get("multiplier", "2.5"))
    mg = collections.OrderedDict()
    for x in mv:
        mg.setdefault((x["class"], x["action"], x["reason"]), []).append(x["name"])
    for (c, a_, why), ns in mg.items():
        P(f"  - {c} -> `{a_}` ({len(ns)}: {names(ns)}): {why}")
    P("")
    P("### 5b. NoExp bevels and curves on objects that become use_bake\n")
    bk = [x for x in rows if x["action"] in BAKED_ON or x["action"] == "mover-projected"]
    nx = [x for x in bk if x["noexp"]]
    tr_ex = sum((x["tris_export"] or 0) for x in nx)
    tr_re = sum((x["tris_render"] or 0) for x in nx)
    P(f"- {len(nx)} use_bake objects carry a `NoExp` modifier" + (f" ({', '.join('`' + x['name'] + '`' for x in nx[:12])}{' ...' if len(nx) > 12 else ''})" if nx else "") + ". The mesh baker stops at the first `NoExp` for the EXPORT mesh, but the use_bake render path applies EVERY show_render modifier (GOTCHAS \"Render-only modifiers for the bake\"): the bevel highlight lands on texels no exported face samples. "
      f"`vlm_solid_unwrap.py --drop-noexp` renames the marker so the bevel is real exported geometry: export tris {tr_ex:,} -> {tr_re:,} (+{tr_re - tr_ex:,}) on these.")
    cv = [x for x in bk if x["type"] == "CURVE"]
    P(f"- {len(cv)} curve objects are planned for use_bake (the render baker cannot bake a curve): " + (", ".join(f"`{x['name']}`" for x in cv) if cv else "none") + ". `vlm_solid_unwrap.py` converts them to meshes first.")
    kp = [x for x in rows if x["action"] in ("keep-uv-use-bake", "mover-use-bake")]
    P(f"- {len(kp)} objects keep their live UVMap: it passes the numbers but their island GAPS are the author's (TC: 107 such objects had gaps under 6 px), so expect `vlm_sliver_fix.py` / a re-pack after 10.8 sets the real sheets.\n")
    P("## 6. Texture budget (unwrapped objects only)\n")
    by = collections.OrderedDict()
    ds = th["density_px_per_in"]
    for x in rows:
        if x.get("texels_M"):
            b = by.setdefault(x["class"], [0] + [0.0] * len(ds))
            b[0] += 1
            for i, d in enumerate(ds):
                b[i + 1] += x["texels_M"][str(d)]
    P("Base texels = surface area (export mesh, both faces) x density^2 before island margins (+10-20 %) and before VLM's lightmap multiplier (one lightmap per light scenario that reaches the object, nested into pages <= tex_size).\n")
    P("| class | objects | " + " | ".join(f"Mpx at {d} px/in" for d in ds) + " |")
    P("|---|---|" + "---|" * len(ds))
    tot = [0] + [0.0] * len(ds)
    for k, b in by.items():
        P(f"| {k} | {b[0]} | " + " | ".join(f"{v:.1f}" for v in b[1:]) + " |")
        for i in range(len(tot)):
            tot[i] += b[i]
    P(f"| **total** | {tot[0]} | " + " | ".join(f"**{v:.1f}**" for v in tot[1:]) + " |\n")
    if DRYRUN:
        d = DRYRUN
        objs = d.get("objects", {})
        fl = (d.get("uvcheck") or {}).get("fails", [])
        failed = collections.OrderedDict()
        for f in fl:
            failed.setdefault(f.split(":")[0], []).append(f.split(": ", 1)[1])
        P("## 6b. Dry-run prediction (vlm_solid_unwrap.py --dry --check, in memory, nothing saved)\n")
        P(f"- {len(objs)} planned solid / mover / keep objects processed; {sum(1 for v in objs.values() if v.get('error'))} errors; {len(failed)} objects fail the 10.7 targets as laid out (gaps at the layout sheet are the usual cause: `vlm_sliver_fix.py` / 10.8 resizing follow).")
        P(f"- Unwrapped: {sum(1 for v in objs.values() if v.get('action') in ('unwrap-solid', 'mover-unwrap') and not v.get('error'))} objects; max islands "
          f"{max((v.get('stats', {}).get('islands', 0) for v in objs.values() if v.get('action') in ('unwrap-solid', 'mover-unwrap')), default=0)}; worst anisotropy "
          f"{max((v.get('stats', {}).get('aniso', 0) for v in objs.values() if v.get('action') in ('unwrap-solid', 'mover-unwrap')), default=0)}.")
        kf = [n for n, v in objs.items() if v.get("keep_uv_fails_targets")]
        P(f"- Kept-UV rows that fail the numbers (re-plan as unwrap): {', '.join(f'`{n}`' for n in kf) if kf else 'none'}.")
        gapo = [n for n, w in failed.items() if all(("island gap" in x or "border" in x) for x in w)]
        oth = [(n, w) for n, w in failed.items() if n not in gapo]
        byact = collections.Counter(objs[n]["action"] for n in gapo if n in objs)
        P(f"- Gap / border only ({len(gapo)} objects: " + ", ".join(f"{a} {c}" for a, c in sorted(byact.items())) + "): the layout is fine but islands sit closer than 2 x (padding + 1) px at the PROVISIONAL layout sheet. Kept author UVs are packed tight; fix with `vlm_sliver_fix.py` / a re-pack once 10.8 sets the real sheets (gaps in px scale with the sheet).")
        P(f"- Other failures ({len(oth)} objects):" + ("" if oth else " none"))
        for n, why in oth[:40]:
            P(f"  - `{n}`: {'; '.join(why)}")
        P("")
    P("## 7. UV-check targets (phase 10.7, `vlm_uvcheck.py`)\n")
    P(f"- Every `use_bake` object: a MESH in a direct child collection of the bake root, layer exactly `UVMap` non-zero, `use_bake` ON, bake size > 0, no `bake_to`, UVs in 0..1, overlap <= {th['overlap_pct']:g} %, anisotropy <= {th['aniso']:g}, texel-density spread <= {th['dstd']:g} stop, flipped share < {100 * th['flip_share']:g} %, "
      f"island gaps >= 2 x (padding + 1) = **{2 * (th['padding'] + 1)} px** and border >= {th['padding'] + 1} px at the real sheet size (padding {th['padding']}; scene says {meta.get('padding')}), stash layer render-active where one exists, bake mask on every clear part.")
    exc = [x for x in rows if x.get("uvcheck_exceptions")]
    P("- Listed exceptions: " + ("; ".join(f"`{x['name']}` ({', '.join(x['uvcheck_exceptions'])})" for x in exc) if exc else "none") + ".")
    P("- Order: 10.2 stash -> 10.3 rails -> 10.4 solids -> 10.5 slivers (`vlm_sliver_fix.py --survey`, which also opens gaps) -> 10.7 check -> 10.8 sheets.\n")
    P("## 8. PROVISIONAL calls and open questions\n")
    pc = collections.OrderedDict()
    for x in prov:
        pc.setdefault((x["class"], x["action"], x["reason"]), []).append(x["name"])
    for (c, a, why), ns in pc.items():
        P(f"- PROVISIONAL `{a}` for {c} ({len(ns)}: {names(ns)}): {re.sub(r'^PROVISIONAL(?: \([^)]*\))?:\s*', '', why)}")
    for i, q in enumerate(rules.get("open_questions", []), 1):
        P(f"{i}. {q}")
    P("")
    P("## 9. Apply order (nothing applied by this plan)\n")
    for s in rules.get("apply_order", ["1. stash texture UVs (vlm_common.stash_texture_uv + repoint_materials)", "2. rails: vlm_uv_rail.py", "3. solids + use_bake: vlm_solid_unwrap.py --plan uv_plan.json", "4. vlm_sliver_fix.py --survey", "5. vlm_uvcheck.py --plan uv_plan.json", "6. vlm_bake_sizes.py (10.8)"]):
        P(s)
    return "\n".join(out) + "\n"


DRYRUN = None
RAILREP = {}


def main():
    global DRYRUN, RAILREP
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inventory", required=True)
    ap.add_argument("--rules", required=True)
    ap.add_argument("--out-json", required=True)
    ap.add_argument("--out-md")
    ap.add_argument("--table-name", default="")
    ap.add_argument("--rail-reports", help="directory of <obj>_uv_report.json from `vlm_uv_rail.py --out DIR` (annotates section 4)")
    ap.add_argument("--dryrun-report", help="solid_unwrap_report.json from `vlm_solid_unwrap.py --dry --check --out DIR` (adds section 6b)")
    ap.add_argument("--source-note", default="Source: the live blend read-only (vlm_uv_inventory.py, not saved). Nothing baked, no dry run.")
    a = ap.parse_args()
    if a.dryrun_report:
        DRYRUN = json.load(open(a.dryrun_report))
    if a.rail_reports:
        import glob
        for f in glob.glob(os.path.join(a.rail_reports, "*_uv_report.json")):
            RAILREP[json.load(open(f))["object"]] = json.load(open(f))
    raw = json.load(open(a.inventory))
    rules = json.load(open(a.rules))
    rows, th, meta, stash_layer = classify(raw, rules)
    name = a.table_name or rules.get("table") or "Table"
    plan = build_plan(rows, th, meta, stash_layer, rules, name)
    json.dump(plan, open(a.out_json, "w"), indent=1)
    if a.out_md:
        open(a.out_md, "w").write(md(rows, th, meta, stash_layer, rules, name, a.source_note))
    cnt = collections.Counter(x["action"] for x in rows)
    print("wrote", a.out_json, a.out_md or "", len(rows), "objects")
    for k, v in sorted(cnt.items()):
        print(f"  {k:18s} {v}")
    print("  stash needed:", sum(1 for x in rows if x["stash"]), "| provisional:", sum(1 for x in rows if x["provisional"]),
          "| REVIEW:", cnt.get("REVIEW", 0))


if __name__ == "__main__":
    main()
