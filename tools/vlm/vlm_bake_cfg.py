#!/usr/bin/env python3
"""vlm_bake_cfg.py: the per-table bake config, shared by vlm_bake_driver.py (Blender), vlm_bake_chain.sh (bash) and the box tools.
Plain Python 3, no bpy. Method: recipes/vlm-bake/3-bake-run.md step 2; example: bake_config.example.json.

ROOT = the folder that holds the config file. Every relative path in the config resolves against it, on the Mac and on a box alike
(a box mirrors the folder). The copy template takes {tag} and {stem}. State is always <root>/bake/<tag>/ and the bake log
<root>/bake/<tag>/<copy name>.log (the box tools rely on it). Host-specific values (add-on dir, venv python, slot) are env, not config.

CLI (used by the chain script and by hand):
  python3 vlm_bake_cfg.py check  <config.json>                  validate; exit 1 + the problems
  python3 vlm_bake_cfg.py layout <config.json> <tag>            the resolved paths as JSON
  python3 vlm_bake_cfg.py shell  <config.json> <tag>            bash assignments (C_ROOT, C_COPY, C_LOG, ...) for `eval`
  python3 vlm_bake_cfg.py env    <config.json> <tag>            `export VLM_BAKE_*=...` lines for the four te_* box tools
  python3 vlm_bake_cfg.py flags  <config.json> <rung> [extra]   the resolved driver flags, one per line (config flags + rung + extra)
  python3 vlm_bake_cfg.py keep   <flag> ...                     the flags minus the pass-1-only ones (what pass.flags stores)
  python3 vlm_bake_cfg.py steps  <config.json> <tag> after_pass1|after_pass2    'name<TAB>command' per chain step
"""
import json
import os
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


class CfgError(Exception):
    pass


# ---- driver flags: name -> number of values. A hooks module may add its own (FLAGS = {"--micro": 0}). -------------------------------
FLAGS = {
    # settings
    "--rung": 1, "--height": 1, "--tex": 1, "--spp": 1, "--max-lighting": 1, "--table": 1, "--device": 1, "--sizes": 1, "--real-size": 1,
    "--clamp-direct": 1, "--adaptive": 1, "--adaptive-threshold": 1, "--gpu-denoise": 1,
    # switches
    "--native": 0, "--legacy": 0, "--batch-bake": 0, "--aoi-area": 1, "--insert-reach": 1, "--influence-first": 1, "--pair-skip": 1, "--meshes-numpy": 1,
    "--batch-masks": 1, "--objslot-fix": 1, "--modapply-fix": 1, "--usebake-aoi-crop": 1, "--aoi-crop-objects": 1, "--bake-spp": 1,
    # what to run
    "--src": 0, "--dry": 0, "--no-gpu": 0, "--list": 0, "--no-export": 0, "--export-only": 0, "--stop-after": 1, "--depth-mask": 1,
    "--scoped": 1, "--scenarios": 1, "--scoped-groups": 1, "--scoped-groups-col": 1, "--scoped-steps": 1, "--scope-set": 1,
    "--scenarios-only": 1,
    # guards and records
    "--keep-module": 1, "--allow-long-names": 0, "--allow-build": 0, "--assets-out": 1, "--xf-out": 1,
    # plumbing
    "--resolved": 0,
}
ONOFF = {"--real-size", "--adaptive", "--gpu-denoise", "--aoi-area", "--insert-reach", "--influence-first", "--pair-skip", "--meshes-numpy",
         "--batch-masks", "--objslot-fix", "--modapply-fix", "--usebake-aoi-crop", "--depth-mask"}
# flags that belong to the FIRST pass 1 only: never stored in pass.flags (a resume / pass 2 must not repeat them)
PASS1_ONLY = {"--src": 0, "--stop-after": 1, "--scenarios-only": 1, "--dry": 0, "--no-gpu": 0, "--list": 0, "--assets-out": 1}
REPEATABLE = set()

DEFAULTS = {
    "copy_mode": "src", "copy": "bake/{tag}/{stem}-{tag}.blend",
    "table_file": None, "table_src": None, "table_md5": None, "addon": {}, "sizes": None, "keep_module": None, "depthmask": None,
    "export_names": None, "orig_name_prop": "vlm_orig_name", "hooks": None, "flags": [], "rungs": {}, "chain": {}, "slot": {},
    "work_lock": None, "box_root": None, "hdr_clamp": None,
}
REQUIRED = ("table", "prefix", "stem", "main_blend")
KNOWN = set(DEFAULTS) | set(REQUIRED) | {"_doc"}
RUNG_KEYS = {"height": "--height", "tex": "--tex", "spp": "--spp", "max_lighting": "--max-lighting"}


def load(path):
    """Read + validate a <t>_bake.json. Returns the config with defaults filled, `_path` and `root` (the config's folder)."""
    path = os.path.abspath(os.path.expanduser(path))
    try:
        with open(path) as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        raise CfgError(f"{path}: {e}")
    probs = [f"missing key {k!r}" for k in REQUIRED if not raw.get(k)]
    probs += [f"unknown key {k!r} (typo? known: {sorted(KNOWN)})" for k in raw if k not in KNOWN and not k.startswith("_")]
    cfg = dict(DEFAULTS)
    cfg.update(raw)
    cfg["_path"], cfg["root"] = path, os.path.dirname(path)
    if cfg["copy_mode"] not in ("src", "prepared"):
        probs.append(f"copy_mode {cfg['copy_mode']!r}: 'src' (the driver makes the copy) or 'prepared' (the copy exists, with <copy>.prep.json)")
    for k in ("copy",):
        if "{tag}" not in str(cfg[k]):
            probs.append(f"{k} {cfg[k]!r} has no {{tag}}: two bakes would share it")
    if not str(cfg["copy"]).endswith(".blend"):
        probs.append(f"copy {cfg['copy']!r} must end in .blend")
    if not isinstance(cfg["flags"], list) or not all(isinstance(x, str) for x in cfg["flags"]):
        probs.append("flags must be a list of strings (each flag and each value its own item)")
    for name, r in (cfg["rungs"] or {}).items():
        bad = [k for k in r if k not in RUNG_KEYS and k != "flags" and not k.startswith("_")]
        if bad:
            probs.append(f"rung {name!r}: unknown key(s) {bad} (height, tex, spp, max_lighting, flags)")
    ch = cfg["chain"] or {}
    for when in ("after_pass1", "after_pass2"):
        seen = set()
        for st in ch.get(when, []):
            if not st.get("name") or not (st.get("cmd") or st.get("manual")) or not str(st["name"]).isidentifier():
                probs.append(f"chain.{when}: each step needs a 'name' (letters, digits, _) and a 'cmd' (or a 'manual' text): {st}")
            elif st["name"] in seen or st["name"] in ("pass1", "pass2", "full"):
                probs.append(f"chain.{when}: step name {st['name']!r} is repeated or reserved (pass1, pass2, full)")
            seen.add(st.get("name"))
    if probs:
        raise CfgError(f"{path}: " + "; ".join(probs))
    return cfg


def warnings(cfg):
    """Things that load fine but switch a safeguard off."""
    w = []
    if not cfg.get("table_file"):
        w.append("table_file is null: the chain cannot see the export, so it does not move an older '<table> - VLM.vpx' out of the way before pass 2 "
                 "and {vpx} is empty in the check steps. Name it (e.g. \"//bake/<TABLE>-<build>.vpx\") and give table_md5")
    elif not cfg.get("table_md5"):
        w.append("table_md5 is not set: pass 1 does not verify the export target")
    ch = cfg.get("chain") or {}
    if not ch.get("after_pass1"):
        w.append("chain.after_pass1 is empty: no blank / HOT check between the passes ({tools}/vlm_hdr_audit.py needs no venv)")
    return w


def layout(cfg, tag):
    """Every path of one bake, absolute. The Bakes folder is VLM's own rule: '<copy without .blend> - Bakes'."""
    if not tag or any(c in tag for c in "/\\ \t") or tag.startswith("-"):
        raise CfgError(f"tag {tag!r}: no spaces, slashes or leading '-'")
    root = cfg["root"]

    def p(t):
        return os.path.normpath(os.path.join(root, os.path.expanduser(str(t).format(tag=tag, stem=cfg["stem"]))))
    copy = p(cfg["copy"])
    base = os.path.splitext(copy)[0]
    bakes = base + " - Bakes"
    tf = cfg.get("table_file")
    table_abs = None
    if tf:
        table_abs = os.path.normpath(os.path.join(os.path.dirname(copy), tf[2:])) if tf.startswith("//") else p(tf)
    vpx = os.path.join(os.path.dirname(copy), os.path.splitext(os.path.basename(table_abs))[0] + " - VLM.vpx") if table_abs else None
    state = os.path.join(root, "bake", tag)
    return {"root": root, "tag": tag, "main": p(cfg["main_blend"]), "copy": copy, "state": state,
            "log": os.path.join(state, os.path.basename(base) + ".log"), "vlmlog": os.path.join(os.path.dirname(copy), "vlm.log"),
            "bakes": bakes, "renders": os.path.join(bakes, "Renders"), "masks": os.path.join(bakes, "Object Masks"),
            "prep": base + " - prep.json", "prep_in": base + ".prep.json", "table_file": tf, "table_abs": table_abs, "vpx": vpx,
            "table_src": p(cfg["table_src"]) if cfg.get("table_src") else None,
            "job": f"{cfg['prefix']}-{tag}"}


def rel(path, root):
    return os.path.relpath(path, root) if path else ""


def rung_flags(cfg, rung):
    if rung is None:
        return []
    r = (cfg.get("rungs") or {}).get(rung)
    if r is None:
        raise CfgError(f"rung {rung!r} is not in the config's rungs {sorted(cfg.get('rungs') or {})}")
    out = []
    for k, flag in RUNG_KEYS.items():
        if r.get(k) is not None:
            out += [flag, str(r[k])]
    return out + list(r.get("flags", []))


def resolve_flags(cfg, argv):
    """config flags + the rung's flags + argv (later wins). `--resolved` in argv = already resolved (the chain's pass.flags): as is."""
    if "--resolved" in argv:
        return list(argv)
    rung = None
    if "--rung" in argv:
        i = len(argv) - 1 - argv[::-1].index("--rung")
        if i + 1 >= len(argv):
            raise CfgError("--rung needs a name")
        rung = argv[i + 1]
    return list(cfg.get("flags") or []) + rung_flags(cfg, rung) + list(argv) + ["--resolved"]


def parse_flags(argv, extra=None):
    """[flags] -> {flag: value | True | [values]} (the LAST occurrence wins, so later flags override the config's). Raises on anything unknown."""
    spec = dict(FLAGS)
    spec.update(extra or {})
    out, i = {}, 0
    while i < len(argv):
        a = argv[i]
        if a not in spec:
            raise CfgError(f"unknown flag {a!r}" + (" (a value without its flag?)" if not a.startswith("--") else ""))
        n = spec[a]
        vals = argv[i + 1:i + 1 + n]
        if len(vals) < n:
            raise CfgError(f"{a} needs {n} value(s)")
        v = True if n == 0 else vals[0] if n == 1 else vals
        if a in REPEATABLE:
            out.setdefault(a, []).append(v)
        else:
            out[a] = v
        i += 1 + n
    return out


def keep_flags(argv, extra=None):
    """argv minus the pass-1-only flags (and their values): what a resume, pass1full and pass 2 re-use."""
    spec = dict(FLAGS)
    spec.update(extra or {})
    out, i = [], 0
    while i < len(argv):
        a = argv[i]
        n = spec.get(a, 0)
        if a not in PASS1_ONLY:
            out += argv[i:i + 1 + n]
        i += 1 + n
    return out


def check_flags(f, cfg):
    """The flag matrix (no bpy needed). Returns the list of problems; empty = fine."""
    p = []

    def on(k, d):
        return f.get(k, d) == "on"
    for k in sorted(ONOFF & set(f)):
        if f[k] not in ("on", "off"):
            p.append(f"{k} on|off, got {f[k]!r}")
    if f.get("--device", "OPTIX") not in ("OPTIX", "CUDA"):
        p.append(f"--device OPTIX|CUDA, got {f.get('--device')!r}")
    if "--no-gpu" in f and "--dry" not in f and "--list" not in f:
        p.append("--no-gpu is only for --dry / --list runs")
    sa = f.get("--stop-after")
    scoped = "--scoped" in f or "--scoped-groups" in f or "--scoped-groups-col" in f or "--scope-set" in f
    if "--scope-set" in f and ("--scoped" in f or "--scoped-groups" in f or "--scenarios" in f) and not f.get("_scope_expanded"):
        p.append("--scope-set FILE sets --scoped / --scoped-groups / --scenarios itself")
    if sa not in (None, "render"):
        p.append(f"--stop-after render, got {sa!r}")
    if sa and ("--export-only" in f or "--list" in f):
        p.append("--stop-after render is for the main path or a --scoped run, not --export-only / --list")
    if "--src" in f and ("--dry" in f or "--list" in f or "--export-only" in f):
        p.append("--src makes the copy: not with --dry / --list / --export-only")
    if "--src" in f and cfg.get("copy_mode") != "src":
        p.append("--src: this table's copy_mode is 'prepared' (the copy is made and prepared before the driver)")
    if "--export-only" in f and ("--no-export" in f or scoped or "--scenarios-only" in f):
        p.append("--export-only runs the export of a finished copy alone: no --no-export / --scoped / --scenarios-only")
    if "--scenarios-only" in f and not scoped and sa != "render":
        p.append("--scenarios-only needs --stop-after render on the main path (a shard never meshes or exports: pass 2 runs on the merged full list)")
    if scoped and "--scenarios" not in f and "--scope-set" not in f:
        p.append("--scoped / --scoped-groups need --scenarios s1,s2 (choose with --list)")
    if f.get("--scoped-steps", "all") not in ("all", "render"):
        p.append(f"--scoped-steps render|all, got {f.get('--scoped-steps')!r}")
    if on("--batch-masks", "off") and "--batch-bake" not in f:
        p.append("--batch-masks on needs --batch-bake")
    if on("--usebake-aoi-crop", "off") and not f.get("--aoi-crop-objects"):
        p.append("--usebake-aoi-crop on needs --aoi-crop-objects NAME[,..] (the crop is per object)")
    for k in ("--height", "--spp"):
        if k in f and not str(f[k]).isdigit():
            p.append(f"{k} needs an integer, got {f[k]!r}")
    ml = f.get("--max-lighting", "auto")
    if ml != "auto" and not str(ml).isdigit():
        p.append(f"--max-lighting auto|N|0, got {ml!r}")
    for kv in [x for x in str(f.get("--bake-spp", "")).split(",") if x.strip()]:
        n, _, s = kv.rpartition("=")
        if not n or not s.isdigit():
            p.append(f"--bake-spp NAME=N[,NAME=N]: {kv!r}")
    if on("--real-size", "on" if cfg.get("sizes") else "off") and not (f.get("--sizes") or cfg.get("sizes")):
        p.append("--real-size on needs a sizes config (config key 'sizes' or --sizes PATH)")
    return p


def read_scenarios(path):
    """A --scenarios-only file: one exact scenario name per line, '#' comments. Raises on empty / duplicates."""
    try:
        with open(path, encoding="utf-8") as fh:
            names = [l.split("#", 1)[0].strip() for l in fh]
    except OSError as e:
        raise CfgError(f"--scenarios-only {path}: {e}")
    names = [n for n in names if n]
    if not names or len(set(names)) != len(names):
        raise CfgError(f"--scenarios-only {path}: empty or duplicate names")
    return names


def read_scope_set(path):
    """A --scope-set file: {"objects": [names in VLM.Bake], "scenarios": [names]} (a micro rung's set). The driver splits the objects by the
    copy's own flags: use_bake -> --scoped, projected -> --scoped-groups, the rest stay indirect / helpers."""
    try:
        with open(path) as fh:
            d = json.load(fh)
    except (OSError, ValueError) as e:
        raise CfgError(f"--scope-set {path}: {e}")
    d = d.get("micro", d)                                           # TA keeps its set under "micro" in ta_bake_params.json
    ob, sn = d.get("objects"), d.get("scenarios")
    if not (isinstance(ob, list) and ob and isinstance(sn, list) and sn and all(isinstance(x, str) for x in ob + sn)):
        raise CfgError(f"--scope-set {path}: needs non-empty string lists 'objects' and 'scenarios'")
    if len(set(ob)) != len(ob) or len(set(sn)) != len(sn):
        raise CfgError(f"--scope-set {path}: duplicate names")
    return ob, sn


def export_name(prefix, s):
    """vlm_export.export_name: what a result object is called in the .vpx (the script arrays cut at 31 chars)."""
    return prefix + s.replace(".", "_").replace(" ", "_").replace("-", "_")


def build_ok(build_line, prefix):
    """The add-on guard: the FIRST token of the BUILD file's first line must start with the config's addon.build_prefix
    ('38da619+poptest (K4-... )' passes '38da619' and '38da619+poptest'; plain '38da619' fails '38da619+poptest')."""
    return not prefix or ((build_line or "").split() or [""])[0].startswith(prefix)


def max_lighting_auto(height, given="auto"):
    """'auto' = 32 from 2K, 16 from 4K, None (keep the file's value) below; 'N' = N. gotchas/vlm-bake.md "Group render crash"."""
    if given != "auto":
        return int(given)
    return 16 if height >= 4096 else 32 if height >= 2048 else None


def chain_steps(cfg, tag, when):
    """[(name, command)] with the templates filled. Commands run with cwd = root under `bash -c`."""
    L = layout(cfg, tag)
    ch = cfg.get("chain") or {}
    q = shlex.quote
    v = {"py": os.path.expanduser(os.environ.get("VLM_PY") or ch.get("python", "python3")), "tag": tag, "root": q(L["root"]), "state": q(rel(L["state"], L["root"])),
         "copy": q(rel(L["copy"], L["root"])), "log": q(rel(L["log"], L["root"])), "bakes": q(rel(L["bakes"], L["root"])),
         "renders": q(rel(L["renders"], L["root"])), "vpx": q(rel(L["vpx"], L["root"])) if L["vpx"] else "''", "tools": q(HERE),
         "vlmlog": q(rel(L["vlmlog"], L["root"])),
         "stem": cfg["stem"], "config": q(cfg["_path"])}
    out = []
    for st in ch.get(when, []):
        try:
            out.append((st["name"], st["cmd"].format(**v) if st.get("cmd") else "@manual " + " ".join(str(st["manual"]).format(**v).split())))
        except (KeyError, IndexError, ValueError) as e:
            raise CfgError(f"chain.{when} step {st.get('name')!r}: bad template ({e}); variables: {sorted(v)}")
    return out


def box_env(cfg, tag):
    """What the four te_* box tools read (their defaults are Table E). VLM_BAKE_OURS = text that marks a Blender as ours: the copy's file name."""
    L = layout(cfg, tag)
    job = cfg["prefix"]
    name_t = os.path.splitext(os.path.basename(cfg["copy"]))[0].replace("{stem}", cfg["stem"])   # still has {tag}
    return {"VLM_BAKE_ROOT": L["root"],
            "VLM_BAKE_LOG_GLOB": os.path.basename(L["log"]),
            "VLM_BAKE_LOG_NAME": name_t + ".log",
            "VLM_BAKE_BAKES": os.path.join(os.path.dirname(cfg["copy"]), name_t + " - Bakes"),
            "VLM_BAKE_OURS": os.path.basename(L["copy"]),
            "VLM_BAKE_JOB_PREFIX": job,
            "VLM_BAKE_PROC_RE": f"vlm_bake_chain.sh .* {tag}( |$)|gpu_job {job}-{tag}[- ]|vlm_bake_driver.py .* {tag}( |$)"}


def shell_vars(cfg, tag):
    L = layout(cfg, tag)
    ch, slot, addon = cfg.get("chain") or {}, cfg.get("slot") or {}, cfg.get("addon") or {}
    r = L["root"]
    return {"C_ROOT": r, "C_TABLE": cfg["table"], "C_PREFIX": cfg["prefix"], "C_JOB": L["job"], "C_MODE": cfg["copy_mode"],
            "C_MAIN": rel(L["main"], r), "C_COPY": rel(L["copy"], r), "C_STATE": rel(L["state"], r), "C_LOG": rel(L["log"], r),
            "C_BAKES": rel(L["bakes"], r), "C_RENDERS": rel(L["renders"], r), "C_VPX": rel(L["vpx"], r) if L["vpx"] else "",
            "C_PREP_IN": rel(L["prep_in"], r), "C_TABLE_ABS": L["table_abs"] or "", "C_TABLE_SRC": rel(L["table_src"], r) if L["table_src"] else "",
            "C_TABLE_MD5": cfg.get("table_md5") or "", "C_ADDON": os.path.expanduser(addon.get("user_scripts", "")),
            "C_PY": os.path.expanduser(os.environ.get("VLM_PY") or ch.get("python", "python3")), "C_VLMLOG": rel(L["vlmlog"], r),
            "C_REQ2": "\n".join(str(x).format(tag=tag, stem=cfg["stem"]) for x in ch.get("pass2_requires", [])),
            "C_SLOT_LABEL": slot.get("label", cfg["table"] + " BAKE"), "C_SLOT_FILE": slot.get("mac_file", ""), "C_SLOT_SSH": slot.get("ssh", ""),
            "C_SLOT_PENDING": os.path.expanduser(slot.get("pending", "~/vlm-bake/slot_pending.txt")),
            "C_WORK_LOCK": os.path.expanduser(cfg.get("work_lock") or "")}


def _main(a):
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = a[0]
    try:
        if cmd == "keep":
            print("\n".join(keep_flags(a[1:])))
            return 0
        cfg = load(a[1])
        if cmd == "check":
            for r in cfg.get("rungs") or {}:
                check = check_flags(parse_flags([x for x in resolve_flags(cfg, ["--rung", r]) if x != "--resolved"] + ["--resolved"]), cfg)
                if check:
                    raise CfgError(f"rung {r!r}: " + "; ".join(check))
            for w in warnings(cfg):
                print(f"WARN {w}")
            print(f"OK {cfg['_path']}: table {cfg['table']}, copy_mode {cfg['copy_mode']}, rungs {sorted(cfg.get('rungs') or {})}")
        elif cmd == "layout":
            print(json.dumps(layout(cfg, a[2]), indent=1))
        elif cmd == "shell":
            for k, v in shell_vars(cfg, a[2]).items():
                print(f"{k}={shlex.quote(str(v))}")
        elif cmd == "env":
            be = box_env(cfg, a[2])
            for k, v in be.items():
                print(f"export {k}={shlex.quote(str(v))}")
            br = cfg.get("box_root") or "<the master dir on the box, with a literal $HOME>"
            print(f"# Mac side: te_mac_boxcheck.sh <host> {a[2]} 900 45 '{br}' '{be['VLM_BAKE_LOG_GLOB']}'")
        elif cmd == "flags":
            fl = resolve_flags(cfg, ["--rung", a[2]] + a[3:])
            probs = check_flags(parse_flags(fl), cfg)
            if probs:
                raise CfgError("; ".join(probs))
            print("\n".join(fl))
        elif cmd == "steps":
            for n, c in chain_steps(cfg, a[2], a[3]):
                print(f"{n}\t{c}")
        else:
            raise CfgError(f"unknown command {cmd!r} (check | layout | shell | env | flags | keep | steps)")
    except IndexError:
        print(f"REFUSED: {cmd}: missing argument (see --help)", file=sys.stderr)
        return 1
    except CfgError as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
