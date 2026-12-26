#!/usr/bin/env python
"""bt_build.py: build table-neutral VPX ball-test tables from a pristine extract + a JSON config.

    ~/.venvs/ta-plastics/bin/python bt_build.py --config <part>.balltest.json [--variants TEST,TESTVIS,BASELINE]
                                                [--logdir /run/host/folder/fso] [--out DIR]

Variants (recipes/ball-tests.md steps 1 and 10), each <name>_<V>.vpx + <name>_<V>.build.json (+ sidecars where noted):
  BASELINE  the untouched table (vpxtool round trip), same test sidecar.
  TEST      "changes" applied: collision adds invisible + collidable, not_collidable + set applied.  Sidecar.
  TESTVIS   TEST with the collision adds drawn red (visible, see-through).  Sidecar.
  WATCH     TESTVIS + "hide" (the replaced visuals invisible).  Sidecar.
  PLAY      TEST physics + hide.  NO sidecar written: the table's own script stays (hand over the .vpx only).
  SHOW      PLAY + the "visual" adds (visible, not collidable, toys).  NO sidecar.
Sidecars: <name>_<V>.vbs.full / .smoke / .demo (demo only if the config has a "demo" plan) and <name>_<V>.vbs (= full).
Config schema: see README.md / the example configs (part.balltest.json, ta_smoke.balltest.json).
Checks on every build (fail loudly): every named item exists; vpxtool verify; re-extract and compare the edited files
by value and every changed flag by value; VBS lint (built in + tools/vbs_lint.py) of every sidecar; triangles per OBJ.
Nothing here imports from a table folder; the source extract is never modified.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

import bt_geom as G

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "bt_template.vbs"
VBS_LINT = HERE.parent / "vbs_lint.py"
VPXTOOL = Path(os.environ.get("VPXTOOL") or "vpxtool")

SIDECAR_VARIANTS = ("BASELINE", "TEST", "TESTVIS", "WATCH")
MESH_VARIANTS = ("TEST", "TESTVIS", "WATCH", "PLAY", "SHOW")
RED_VARIANTS = ("TESTVIS", "WATCH")
HIDE_VARIANTS = ("WATCH", "PLAY", "SHOW")
ALL_VARIANTS = ("BASELINE",) + MESH_VARIANTS
END_DEFAULTS = dict(settle_ms=1500, gap_ms=0, timeout_ms=6000, land_z=30, up_z=60, post_land_ms=300,
                    stop_ms=1500, stop_v=0.05, bounds=[-60, 1015, -60, 2300, -60])
VIS_KEYS = ("is_visible", "is_top_bottom_visible", "is_side_visible", "visible")
RED_MATERIAL = "zBT_Red"


# ------------------------------------------------------------------ small helpers
def run(cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise SystemExit(f"{' '.join(map(str, cmd))} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}")
    return (r.stdout + r.stderr).strip()


def sha(path, n=12):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:n]


def md5(path):
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


def jload(p):
    return json.loads(Path(p).read_text())


def jdump(p, obj):
    Path(p).write_text(json.dumps(obj, indent=2, ensure_ascii=False))


def clone_tree(src, dst):
    if dst.exists():
        shutil.rmtree(dst)
    r = subprocess.run(["cp", "-cR", str(src), str(dst)], capture_output=True)   # APFS clone
    if r.returncode != 0:
        shutil.copytree(src, dst)


# ------------------------------------------------------------------ config
def load_config(path, args):
    path = Path(path).resolve()
    cfg = jload(path)
    base = path.parent

    def rp(p):
        p = Path(os.path.expanduser(str(p)))
        return p if p.is_absolute() else (base / p).resolve()
    cfg["_base"] = base
    cfg["_path"] = path
    cfg["_work"] = rp(cfg.get("work", "work"))
    cfg["_out"] = Path(args.out).resolve() if args.out else rp(cfg.get("out", "."))
    cfg["_logdir"] = args.logdir or cfg.get("logdir") or cfg["host_dir"].rstrip("/") + "/fso"
    src = cfg["source"]
    if bool(src.get("vpx")) == bool(src.get("extract")):
        raise SystemExit("config source: give exactly one of vpx / extract")
    cfg["_src"] = rp(src.get("vpx") or src.get("extract"))
    cfg["_src_is_vpx"] = bool(src.get("vpx"))
    cfg.setdefault("prefix", "BT")
    cfg.setdefault("kickers", [])
    if not cfg["kickers"]:
        raise SystemExit("config: kickers is empty")
    ch = cfg.setdefault("changes", {})
    for k in ("add", "not_collidable", "hide", "set"):
        ch.setdefault(k, [])
    for a in ch["add"]:
        a["role"] = a.get("role", "collision")
        if a["role"] not in ("collision", "visual", "test_only"):
            raise SystemExit(f"add {a['name']}: bad role {a['role']}")
        a["_obj"] = rp(a["obj"])
        if not a["_obj"].exists():
            raise SystemExit(f"add {a['name']}: OBJ not found: {a['_obj']}")
        if a["role"] != "visual" and not ("phys" in a or a.get("physics_material")):
            raise SystemExit(f"add {a['name']}: give phys or physics_material")
        if a["role"] == "visual" and not a.get("material"):
            raise SystemExit(f"add {a['name']}: a visual add needs a material")
    cfg["end"] = {**END_DEFAULTS, **cfg.get("end", {})}
    if "full" not in cfg.get("plans", {}):
        raise SystemExit("config: plans.full is required")
    return cfg


# ------------------------------------------------------------------ pristine
def ensure_pristine(cfg):
    """Clone / extract the source once into <work>/src_<name>[_<stem>]; afterwards only check it against its manifest."""
    work = cfg["_work"]
    work.mkdir(parents=True, exist_ok=True)
    src = cfg["_src"]
    if not src.exists():
        raise SystemExit(f"source not found: {src}")
    pristine = work / (f"src_{cfg['name']}_{src.stem}" if cfg["_src_is_vpx"] else f"src_{cfg['name']}")
    manifest = Path(str(pristine) + ".manifest.json")
    if not pristine.exists():
        if cfg["_src_is_vpx"]:
            print(f"extracting {src.name} -> {pristine}")
            run([VPXTOOL, "extract", "-f", "-o", pristine, src])
        else:
            print(f"cloning {src} -> {pristine}")
            clone_tree(src, pristine)
    files = sorted(pristine.rglob("*.json")) + [pristine / "script.vbs"]
    man = {str(p.relative_to(pristine)): sha(p, 16) for p in files if p.exists()}
    if manifest.exists():
        old = jload(manifest)
        if cfg["_src_is_vpx"] and old.get("source_size") != src.stat().st_size:
            raise SystemExit(f"source vpx changed size since extraction; delete {pristine} (and its manifest) to re-extract")
        bad = [k for k in old["files"] if man.get(k) != old["files"][k]] + [k for k in man if k not in old["files"]]
        if bad:
            raise SystemExit(f"pristine extract changed ({len(bad)} files, e.g. {bad[:3]}); delete {pristine} to re-extract")
    else:
        jdump(manifest, {"source": str(src), "source_size": src.stat().st_size if src.is_file() else None,
                         "source_md5": md5(src) if cfg["_src_is_vpx"] else None, "files": man})
    if cfg["_src_is_vpx"]:
        return pristine, manifest
    # an extract made by another vpxtool version differs in schema from this one's (renamed keys, null keys): builds start
    # from its round trip through THIS vpxtool, so the re-extract check compares like with like.  pristine stays untouched.
    rt = Path(str(pristine) + "_rt")
    if not rt.exists():
        tmpv = work / f"{pristine.name}_rt.tmp.vpx"
        run([VPXTOOL, "assemble", "-f", pristine, tmpv])
        run([VPXTOOL, "extract", "-f", "-o", rt, tmpv])
        tmpv.unlink()
    return rt, manifest


# ------------------------------------------------------------------ items
class Items:
    """name -> gameitems file for a gameitems folder ('Name' or 'Type.Name')."""
    def __init__(self, root):
        self.root = root
        self.entries = jload(root / "gameitems.json")
        self.files = {}
        for e in self.entries:
            t, rest = e["file_name"].split(".", 1)
            self.files.setdefault(rest[:-5], []).append((t, e["file_name"]))

    def find(self, name):
        if name in self.files:
            hits = self.files[name]
            if len(hits) > 1:
                raise SystemExit(f"item name {name} is ambiguous ({[h[1] for h in hits]}): write Type.Name")
            return hits[0]
        if "." in name:
            t, n = name.split(".", 1)
            for h in self.files.get(n, []):
                if h[0] == t:
                    return h
        return None

    def load(self, name):
        t, fn = self.find(name)
        return t, fn, jload(self.root / "gameitems" / fn)

    def save(self, fn, d):
        jdump(self.root / "gameitems" / fn, d)


def set_flag(inner, keys, value, what):
    hit = [k for k in keys if k in inner]
    if not hit:
        raise SystemExit(f"{what}: item has none of {keys}")
    for k in hit:
        inner[k] = value
    return hit


def flags(inner):
    c = inner.get("is_collidable")
    v = [inner[k] for k in VIS_KEYS if k in inner]
    return dict(collidable=c, visible=(any(v) if v else None))


def check_names(cfg, items, timer):
    names = set()
    ch = cfg["changes"]
    names |= set(ch["not_collidable"]) | set(ch["hide"]) | {s["item"] for s in ch["set"]}
    if timer:
        names.add(timer)
    if cfg.get("template_primitive"):
        names.add(cfg["template_primitive"])
    missing = sorted(n for n in names if not items.find(n))
    kick = cfg["kickers"]
    missing += sorted(f"kicker {k}" for k in kick if not (items.find(k) and items.find(k)[0] == "Kicker"))
    taken = [a["name"] for a in ch["add"] if items.find(a["name"]) and items.find(a["name"])[0] != "Primitive"]
    if missing:
        raise SystemExit(f"names missing from the extract ({len(missing)}): {missing}")
    if taken:
        raise SystemExit(f"added names already exist in the table as non-Primitive items: {taken}")


# ------------------------------------------------------------------ starts, plans
def build_starts(cfg):
    out = {}
    for name, s in cfg["starts"].items():
        if "pos_in" in s:
            x, y = (c * G.VPU_PER_IN for c in s["pos_in"])
            P = np.array([x, y, G.BALL_R + 0.05])
        elif "pos_vpu" in s:
            P = np.array(s["pos_vpu"], float)
        else:
            raise SystemExit(f"start {name}: pos_in or pos_vpu required")
        D = np.array(list(s["dir"]) + [0.0] * (3 - len(s["dir"])), float)
        D /= np.linalg.norm(D)
        n = np.array(s.get("normal", [0, 0, 1]), float)
        n /= np.linalg.norm(n)
        W = G.rolling_spin(D, n, G.BALL_R) if s.get("spin", True) else np.zeros(3)
        out[name] = (P, D, W)
    return out


def plan_rows(cfg, plan, names):
    """rows (start_index, speed, rep, aim)."""
    if "trials" in plan:
        seen, rows = {}, []
        for t in plan["trials"]:
            k = (t["start"], t["speed"])
            seen[k] = seen.get(k, 0) + 1
            rows.append((names.index(t["start"]), float(t["speed"]), t.get("rep", seen[k]), float(t.get("aim", 0.0))))
        return rows
    starts = plan["start"] if isinstance(plan["start"], list) else [plan["start"]]
    aims = plan.get("aims", [0.0])
    return [(names.index(s), float(v), i + 1, float(a)) for s in starts for i, a in enumerate(aims) for v in plan["speeds"]]


def all_plans(cfg, names):
    plans = cfg["plans"]
    res = {k: (plan_rows(cfg, p, names), {**cfg["end"], **{e: p[e] for e in END_DEFAULTS if e in p}}) for k, p in plans.items()}
    if "smoke" not in res:
        full = res["full"][0]
        mid = full[len(full) // 2]
        res["smoke"] = ([(mid[0], mid[1], 1, 0.0)] * 2, res["full"][1])
    return res


# ------------------------------------------------------------------ sidecar
def sidecar_text(cfg, V, build_id, starts, rows, end, table, timer, init_vbs):
    names = list(starts)
    b = end["bounds"]
    g = [f"' ---- generated by bt_build.py {build_id} ----",
         f'Const BT_PFX = "{cfg["prefix"]}"', f'Const BT_VARIANT = "{V}"', f'Const BT_BUILD = "{build_id}"',
         f'Const BT_DEFAULT_LOGDIR = "{cfg["_logdir"]}"',
         f"Const BT_SETTLE_MS = {end['settle_ms']}", f"Const BT_GAP_MS = {end['gap_ms']}",
         f"Const BT_TIMEOUT_MS = {end['timeout_ms']}", f"Const BT_MAXN = {end['timeout_ms'] + 2000}",
         f"Const BT_LAND_Z = {G.vb_num(end['land_z'])}          ' ball centre below this (VPU) = on the playfield (rest = 25)",
         f"Const BT_UP_Z = {G.vb_num(end['up_z'])}            ' landing counts only once the ball has been above this",
         f"Const BT_POST_LAND_MS = {end['post_land_ms']}   ' keep logging after landing",
         f"Const BT_STOP_MS = {end['stop_ms']}       ' |v| below BT_STOP_V this long = stopped",
         f"Const BT_STOP_V = {G.vb_num(end['stop_v'])}        ' VPU per 10 ms",
         f"Const BT_XMIN = {b[0]}", f"Const BT_XMAX = {b[1]}", f"Const BT_YMIN = {b[2]}", f"Const BT_YMAX = {b[3]}",
         f"Const BT_ZMIN = {b[4]}", f"Const BT_BALL_R = {G.vb_num(G.BALL_R)}", f"Const BT_BALL_MASS = {G.vb_num(G.BALL_MASS)}",
         "' starts: position (VPU), unit velocity direction, angular momentum per unit speed (names: " + ", ".join(names) + ")",
         "Dim BT_STARTS : BT_STARTS = Array(" + ", ".join(G.vb_arr(list(P) + list(D) + list(W)) for P, D, W in starts.values()) + ")",
         "Dim BT_START_NAME : BT_START_NAME = Array(" + ", ".join(f'"{n}"' for n in names) + ")",
         "' trial plan: start index, speed (VPU per 10 ms), repeat number, aim change (deg about the vertical)",
         f"Dim BT_PLAN_START : BT_PLAN_START = {G.vb_arr([r[0] for r in rows])}",
         f"Dim BT_PLAN_SPEED : BT_PLAN_SPEED = {G.vb_arr([r[1] for r in rows])}",
         f"Dim BT_PLAN_REP : BT_PLAN_REP = {G.vb_arr([r[2] for r in rows])}",
         f"Dim BT_PLAN_AIM : BT_PLAN_AIM = {G.vb_arr([r[3] for r in rows])}",
         "' ---- end generated ----"]
    t = TEMPLATE.read_text().replace("\r\n", "\n")
    t = t.replace("'@@GENERATED_CONSTANTS@@", "\n".join(g))
    t = t.replace("'@@KICK_LINES@@", "\n".join(f"\t{k}.Kick 0, 1" for k in cfg["kickers"]))
    t = t.replace("'@@INIT_EXTRA@@", "\n".join(f"\t{l}" for l in init_vbs))
    t = t.replace("@@TABLE@@", table).replace("@@TIMER@@", timer).replace("@@KICKER0@@", cfg["kickers"][0])
    if "@@" in t:
        raise SystemExit("unfilled template placeholder: " + re.search(r"@@\w+@@", t).group())
    return t.replace("\n", "\r\n")


def lint_sidecar(text, label, item_names, table, tmpdir):
    problems, used = G.lint_vbs(text, item_names, table)
    if not text.isascii():
        problems.append("non-ASCII text")
    f = tmpdir / f"lint_{label}.vbs"
    f.write_bytes(text.encode("ascii", "replace"))
    r = subprocess.run([sys.executable, str(VBS_LINT), str(f)], capture_output=True, text=True)
    if r.returncode != 0:
        problems.append(f"tools/vbs_lint.py: {(r.stdout + r.stderr).strip()}")
    f.unlink()
    return problems


# ------------------------------------------------------------------ primitives
def add_primitive(cfg, V, a, items, tpl, ref, bdir, report):
    name, role = a["name"], a["role"]
    inp = G.read_obj_inputs(a["_obj"])
    obj_text, mid, tris = G.convert_obj(inp, name)
    gi = bdir / "gameitems"
    (gi / f"Primitive.{name}.obj").write_text(obj_text)
    p = json.loads(json.dumps(tpl))
    p.update(name=name, position={"x": float(mid[0]), "y": float(mid[1]), "z": float(mid[2])},
             size={"x": 1.0, "y": 1.0, "z": 1.0}, rot_and_tra=[0.0] * 9, hit_event=False, use_3d_mesh=True,
             static_rendering=False, mesh_file_name=f"{name}.obj", image="", normal_map="")
    if role == "visual":
        p.update(is_visible=True, is_collidable=False, is_toy=True, collision_reduction_factor=0.0, physics_material="",
                 overwrite_physics=False, material=a["material"], alpha=100.0, backfaces_enabled=False, color="#ffffff")
    else:
        red = V in RED_VARIANTS
        p.update(is_visible=red, is_collidable=True, is_toy=False, physics_material="", material="")
        if "phys" in a:
            p.update(overwrite_physics=True, physics_material=a.get("physics_material", ""), **a["phys"])
        else:
            p.update(overwrite_physics=False, physics_material=a["physics_material"])
        if red:
            p.update(material=RED_MATERIAL, alpha=55.0, backfaces_enabled=True, color="#ff4040")
    replaced = bool(items.find(name))                       # the table already carries a primitive of this name: overwrite it
    items.save(f"Primitive.{name}.json", {"Primitive": p})
    if not replaced:
        e = dict(ref)
        e.update(file_name=f"Primitive.{name}.json", is_locked=False, editor_layer_visibility=True)
        items.entries.append(e)
    report["added"].append(dict(name=name, role=role, replaced_existing_primitive=replaced, obj=str(a["_obj"]), obj_md5=sha(a["_obj"], 12), triangles=len(tris),
                                position_vpu=[round(float(x), 3) for x in mid], is_visible=p["is_visible"],
                                is_collidable=p["is_collidable"], overwrite_physics=p["overwrite_physics"],
                                physics_material=p["physics_material"],
                                phys=a.get("phys"), material=p["material"]))
    return p


def ensure_red_material(bdir):
    mats = jload(bdir / "materials.json")
    if any(m["name"] == RED_MATERIAL for m in mats):
        return
    m = dict(mats[0])
    m.update(name=RED_MATERIAL, base_color="#ff4040", glossy_color="#000000", clearcoat_color="#000000",
             opacity=0.55, opacity_active=True, wrap_lighting=0.5, roughness=0.5)
    mats.append(m)
    jdump(bdir / "materials.json", mats)


# ------------------------------------------------------------------ compare re-extract with edit
def vequal(a, b, lenient):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in set(a) | set(b):
            if k not in a or k not in b:
                if lenient and (a.get(k) is None and b.get(k) is None or k in a and a[k] is None or k in b and b[k] is None):
                    continue
                return False
            if not vequal(a[k], b[k], lenient):
                return False
        return True
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(vequal(x, y, lenient) for x, y in zip(a, b))
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool):
        return abs(a - b) <= 1e-4 * max(1.0, abs(a)) if lenient else abs(a - b) <= 1e-6 * max(1.0, abs(a))
    return a == b


def compare_trees(bdir, chk, added):
    """Every re-extracted file equals the edited extract by value (our own primitives: float tolerance, extra null keys
    allowed; OBJ: vertices / faces).  Returns (ok, notes)."""
    bad = []
    added_files = {f"gameitems/Primitive.{n}.json" for n in added} | {f"gameitems/Primitive.{n}.obj" for n in added}
    n = 0
    for f in sorted(p for p in chk.rglob("*") if p.is_file()):
        rel = str(f.relative_to(chk))
        o = bdir / rel
        n += 1
        if not o.exists():
            bad.append(f"{rel}: not in the edited extract")
        elif f.read_bytes() == o.read_bytes():
            continue
        elif rel.endswith(".json"):
            if not vequal(jload(o), jload(f), rel in added_files):
                bad.append(f"{rel}: values differ")
        elif rel in added_files and rel.endswith(".obj"):
            Va, _, _, Fa, _ = G.read_obj(o)
            Vb, _, _, Fb, _ = G.read_obj(f)
            if not (Va.shape == Vb.shape and np.abs(Va - Vb).max() < 1e-3 and
                    [[t[0] for t in x] for x in Fa] == [[t[0] for t in x] for x in Fb]):
                bad.append(f"{rel}: OBJ differs")
        else:
            bad.append(f"{rel}: bytes differ")
    return not bad, bad, n


# ------------------------------------------------------------------ build one variant
def build_variant(cfg, V, pristine, build_id):
    t0 = dt.datetime.now()
    name = cfg["name"]
    work, out = cfg["_work"], cfg["_out"]
    out.mkdir(parents=True, exist_ok=True)
    bdir = work / f"build_{name}_{V}"
    clone_tree(pristine, bdir)
    items = Items(bdir)
    gi = bdir / "gameitems"
    ch = cfg["changes"]
    table = jload(bdir / "gamedata.json")["name"]
    if not re.fullmatch(r"\w+", table):
        raise SystemExit(f"table name {table!r} is not an identifier")
    report = dict(variant=V, build=build_id, table_name=table, config=str(cfg["_path"]), source=str(cfg["_src"]),
                  added=[], not_collidable=[], hidden=[], set=[], tool=str(Path(__file__).resolve()))
    has_sidecar = V in SIDECAR_VARIANTS

    # timer
    timer = cfg.get("timer") or ""
    if has_sidecar and not timer:
        tims = [e for e in items.entries if e["file_name"].startswith("Timer.")]
        if not tims:
            raise SystemExit("the table has no Timer item and config timer is empty: add a Timer in the editor")
        d = jload(gi / tims[0]["file_name"])
        d["Timer"]["name"] = "BTTimer"
        items.save("Timer.BTTimer.json", d)
        e = dict(tims[0])
        e["file_name"] = "Timer.BTTimer.json"
        items.entries.append(e)
        timer = "BTTimer"
        report["added_timer"] = f"BTTimer (clone of {tims[0]['file_name']})"
    check_names(cfg, items, cfg.get("timer") or None)

    # edits
    expected = {}                                           # item -> {key: value}, checked after the re-extract
    if V in MESH_VARIANTS:
        tpl_name = cfg.get("template_primitive")
        if tpl_name:
            _, tfn, td = items.load(tpl_name)
        else:
            tfn = next((e["file_name"] for e in items.entries if e["file_name"].startswith("Primitive.")
                        and jload(gi / e["file_name"])["Primitive"].get("use_3d_mesh")), None)
            if not tfn:
                raise SystemExit("no use_3d_mesh Primitive to clone: set template_primitive")
            td = jload(gi / tfn)
        tpl = td["Primitive"]
        ref = next(e for e in items.entries if e["file_name"] == tfn)
        report["template_primitive"] = tpl["name"]
        if V in RED_VARIANTS:
            ensure_red_material(bdir)
        for a in ch["add"]:
            if a["role"] == "visual" and V != "SHOW":
                continue
            p = add_primitive(cfg, V, a, items, tpl, ref, bdir, report)
            expected[a["name"]] = dict(is_collidable=p["is_collidable"], is_visible=p["is_visible"])
        for n in ch["not_collidable"]:
            t, fn, d = items.load(n)
            set_flag(d[t], ("is_collidable",), False, f"not_collidable {n}")
            items.save(fn, d)
            expected.setdefault(n, {})["is_collidable"] = False
            report["not_collidable"].append(n)
        for s in ch["set"]:
            t, fn, d = items.load(s["item"])
            bad = [k for k in s["fields"] if k not in d[t]]
            if bad:
                raise SystemExit(f"set {s['item']}: no such fields {bad}")
            d[t].update(s["fields"])
            items.save(fn, d)
            expected.setdefault(s["item"], {}).update(s["fields"])
            report["set"].append(s)
        if V in HIDE_VARIANTS:
            for n in ch["hide"]:
                t, fn, d = items.load(n)
                hit = set_flag(d[t], VIS_KEYS, False, f"hide {n}")
                items.save(fn, d)
                for k in hit:
                    expected.setdefault(n, {})[k] = False
                report["hidden"].append(n)
        jdump(bdir / "gameitems.json", items.entries)
    elif has_sidecar:
        jdump(bdir / "gameitems.json", items.entries)
    report["test_only"] = [a["name"] for a in ch["add"] if a["role"] == "test_only"] if V in MESH_VARIANTS else []

    # sidecars
    sidecars = {}
    if has_sidecar:
        starts = build_starts(cfg)
        plans = all_plans(cfg, list(starts))
        item_names = [e["file_name"].split(".", 1)[1][:-5] for e in items.entries]
        init_vbs = cfg.get("init_vbs", [])
        for k, (rows, end) in plans.items():
            text = sidecar_text(cfg, V, build_id, starts, rows, end, table, timer, init_vbs)
            probs = lint_sidecar(text, f"{name}_{V}_{k}", item_names, table, work)
            if probs:
                raise SystemExit(f"{V}.{k} vbs lint failed: {probs}")
            sidecars[k] = (text, rows, end)
        report["starts"] = {n: dict(position_vpu=[round(float(x), 3) for x in P], position_in=[round(float(P[0]) / G.VPU_PER_IN, 3), round(float(P[1]) / G.VPU_PER_IN, 3)],
                                    direction=[round(float(x), 5) for x in D], spin=[round(float(x), 3) for x in W])
                            for n, (P, D, W) in starts.items()}
        report["plans"] = {k: dict(trials=len(r), starts=sorted({list(starts)[x[0]] for x in r}), speeds=sorted({x[1] for x in r}),
                                   aims=sorted({x[3] for x in r}), end=e, rows=[list(x) for x in r])
                           for k, (_, r, e) in ((k, v) for k, v in sidecars.items())}
        report["vbs_lint"] = f"ok ({', '.join(sidecars)}; built-in + tools/vbs_lint.py)"
    else:
        report["note"] = ".vpx only: no sidecar written, the table's own script stays"
        report["plans"] = None

    # assemble + checks
    vpx = out / f"{name}_{V}.vpx"
    tmp = work / f"{name}_{V}.tmp.vpx"
    if tmp.exists():
        tmp.unlink()
    run([VPXTOOL, "assemble", "-f", bdir, tmp])
    verify = run([VPXTOOL, "verify", tmp])
    report["vpxtool_verify"] = verify
    if "error" in verify.lower() or "fail" in verify.lower() or "✅" not in verify and "ok" not in verify.lower():
        raise SystemExit(f"vpxtool verify failed: {verify}")
    chk = work / f"check_{name}_{V}"
    if chk.exists():
        shutil.rmtree(chk)
    cvpx = work / f"check_{name}_{V}.vpx"
    shutil.copy2(tmp, cvpx)
    run([VPXTOOL, "extract", "-f", "-o", chk, "--only", "gameitems/*", "--only", "gameitems.json", "--only", "gamedata.json",
         "--only", "materials.json", "--only", "script.vbs", cvpx])
    ok, bad, nfiles = compare_trees(bdir, chk, [a["name"] for a in report["added"]])
    report["reextract_equal_to_edit_by_value"] = ok
    report["reextract_files_compared"] = nfiles
    if not ok:
        raise SystemExit(f"re-extract differs from the edited extract: {bad[:10]}")
    after, wrong = {}, []
    chk_items = Items(chk)
    for n, exp in expected.items():
        t, fn, d = chk_items.load(n)
        got = {k: d[t].get(k) for k in exp}
        after[n] = got
        for k, v in exp.items():
            if got[k] != v and not (isinstance(v, float) and abs(got[k] - v) < 1e-6):
                wrong.append(f"{n}.{k}: wanted {v!r}, got {got[k]!r}")
    report["flags_after_build"] = after
    if wrong:
        raise SystemExit(f"flags wrong after build: {wrong}")
    tmp.replace(vpx)
    shutil.rmtree(chk)
    cvpx.unlink()
    shutil.rmtree(bdir)

    # sidecar files (and remove stale ones a PLAY / SHOW build must never sit next to)
    stem = out / f"{name}_{V}"
    for suf in (".vbs", ".vbs.full", ".vbs.smoke", ".vbs.demo"):
        p = Path(str(stem) + suf)
        if p.exists():
            p.unlink()
    outs = {"vpx": str(vpx), "vpx_md5": md5(vpx), "sidecars": {}}
    for k, (text, _, _) in sidecars.items():
        p = Path(f"{stem}.vbs.{k}")
        p.write_bytes(text.encode("ascii"))
        outs["sidecars"][p.name] = md5(p)
        if k == "full":
            Path(f"{stem}.vbs").write_bytes(text.encode("ascii"))
            outs["sidecars"][f"{name}_{V}.vbs"] = md5(Path(f"{stem}.vbs"))
    report["outputs"] = outs
    report["seconds"] = round((dt.datetime.now() - t0).total_seconds(), 1)
    jdump(Path(f"{stem}.build.json"), report)
    tri = {a["name"]: a["triangles"] for a in report["added"]}
    print(f"== built {V}: {vpx} ({vpx.stat().st_size} bytes) {report['seconds']}s; sidecars: {list(sidecars) or 'none (.vpx only)'}; "
          f"triangles {tri}; verify ok")
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--variants", default="TEST,TESTVIS,BASELINE")
    ap.add_argument("--logdir", default=None, help="sidecar log dir on the RUN HOST (default <host_dir>/fso)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    variants = args.variants.split(",")
    bad = [v for v in variants if v not in ALL_VARIANTS]
    if bad:
        raise SystemExit(f"unknown variants {bad}; choose from {ALL_VARIANTS}")
    cfg = load_config(args.config, args)
    pristine, _ = ensure_pristine(cfg)
    build_id = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    for V in variants:
        build_variant(cfg, V, pristine, build_id)


if __name__ == "__main__":
    main()
