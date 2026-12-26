#!/usr/bin/env python
"""vlm_bake_driver.py: the table-neutral VLM bake driver (2026-11-16). groups -> render -> meshes -> nestmaps -> export of a bake COPY.
Method: recipes/vlm-bake/3-bake-run.md step 2. A table supplies a config (bake_config.example.json) and, if it needs table fixes, a hooks
module (bake_hooks.example.py): it does not copy this file. General parts come from Table E te_vlm_bake.py (2026-11-15) and Table A's
ta_vlm_bake.py (2026-11-16); everything that was one table's is a config key or a hook.

  blender -b --python vlm_bake_driver.py -- <config.json> <tag> [flags]
  (normally started by vlm_bake_chain.sh, which adds the locks, the guards, the flag file and the markers)

NATIVE VLM build only for anything that bakes. On the legacy fork only --dry / --list run (a Mac check); a legacy re-bake uses the table's
own old driver. One process per box: scenario shards go across boxes with --scenarios-only.

The copy. config copy_mode 'src': --src makes <copy> from main_blend with save_as(relative_remap) (pass 1 only; refuses when the copy or its
'- Bakes' folder exists); without --src the copy must exist (resume, pass 2). 'prepared': the table made and prepared the copy, with
'<copy>.prep.json' holding source_md5; --src is refused. --dry / --list with no copy yet open main_blend read-only. main_blend is never baked.

Flags (config 'flags' + the --rung's flags come first, the command line after: the LAST occurrence wins; unknown flags refuse):
  settings   --rung NAME | --height N --tex N --spp N --max-lighting auto|N|0 (auto = 32 from 2K, 16 from 4K) | --table PATH (the export
             target, a COPY of the table: VLM's batch signature hashes it, never change it before the export is final) | --device OPTIX|CUDA
             --real-size on|off (default on when the config has 'sizes') --sizes PATH | --clamp-direct X | --adaptive on|off
             --adaptive-threshold T | --gpu-denoise on|off
  switches   --batch-bake | --aoi-area on|off | --insert-reach on|off | --influence-first on|off | --pair-skip on|off (both skips) |
             --meshes-numpy on|off (default on) | --batch-masks on|off | --objslot-fix on|off (default on) | --modapply-fix on|off
             (default on) | --usebake-aoi-crop on|off + --aoi-crop-objects A,B | --bake-spp NAME=N[,..]
  what       --dry (guards + settings, nothing saved, nothing baked) [--no-gpu] | --list | --stop-after render (= pass 1) |
             --no-export | --export-only | --depth-mask on|off (default on when the config has 'depthmask') |
             --scoped A,B --scenarios s1,s2 [--scoped-groups A,B] [--scoped-groups-col C] [--scoped-steps render|all]
             (the micro rung, on a throw-away tag; a scoped use_bake object's bake_to helpers keep their flags) |
             --scope-set FILE ({"objects": [...], "scenarios": [...]}: the same, the objects split by the copy's own flags) |
             --scenarios-only FILE (a pass-1 scenario shard)
  guards     --keep-module PATH | --allow-long-names | --allow-build | --assets-out FILE | --xf-out FILE
  accepted, no effect: --native, --legacy (old runners pass them; the loaded add-on decides)
Not here (table-owned, see recipes/vlm-bake/3-bake-run.md step 2): cache-diff / seeded partial re-bakes, the nest retry cap, in-box
shards. A hook must never re-execute an add-on module itself (it would undo the bake-copy fixes): return text edits from
render_baker_patches(ctx) and the driver applies everything in one pass.
Env: VLM_TOOLS (the tools/vlm mirror; else VLMX_TOOLS, else this file's folder), VLM_BATCH_MAX_MPX (cap of bake Mpx per batch; set it from
  gate 0), VLM_NEST_OPT (unset = the fast placer, off = stock), VLM_NEST_START / VLM_NEST_STEP (fallback levers for a box without the
  placer), VLM_SHARD_NO_SOLID=1. The old VLMX_* names of each still work; the VLM_* name wins.

Log lines other tools read (do not change): 'DRYRUN done', 'SCOPED done', 'DRYRUN stop after render', 'DRYRUN REFUSED: ...' (exit 2).
Exit codes: 0 done, 1 a step failed / names too long / a modifier did not apply, 2 refused (nothing baked), 9 Cycles reported missing
images in THIS run (the renders are suspect). 3-8 are the chain script's.

Resume rules: a re-run on the same copy resumes from VLM's file cache ONLY with identical settings; renders are cached by FILE NAME, so
after a material / sheet / mask change delete the affected EXRs or use a new tag. Never start a second Blender on a nesting copy.
"""
import importlib.util
import inspect
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.expanduser(os.environ.get("VLM_TOOLS") or os.environ.get("VLMX_TOOLS") or HERE)
sys.path.insert(0, TOOLS)
import vlm_bake_cfg as C                                             # noqa: E402


def say(m):
    print(f"DRYRUN {m}", flush=True)


def die(msg, code=2):
    print(f"DRYRUN REFUSED: {msg}", flush=True)
    sys.exit(code)


def env(name):
    """VLM_<name>, else the old VLMX_<name>."""
    return os.environ.get("VLM_" + name) or os.environ.get("VLMX_" + name) or None


class Ctx:
    """What a hook gets: bpy, cfg, layout (dict of paths), flags (parsed; after_open may edit it), prep (-> '<copy> - prep.json'), say, die,
    VP, BB, tools (path), root, dry (bool), renames (old -> new export names applied on the copy), renders / masks (from before_render on)."""


def load_hooks(cfg):
    if not cfg.get("hooks"):
        return None
    p = os.path.join(cfg["root"], os.path.expanduser(cfg["hooks"]))
    if not os.path.isfile(p):
        die(f"hooks module {p} missing")
    if os.path.dirname(p) not in sys.path:
        sys.path.insert(0, os.path.dirname(p))                      # a hooks module may import its table's own scripts
    sp = importlib.util.spec_from_file_location("vlm_bake_hooks_" + cfg["prefix"], p)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def hook(ctx, name, *a):
    fn = getattr(ctx.hooks, name, None) if ctx.hooks is not None else None
    if fn is None:
        return None
    say(f"hook {name}")
    return fn(ctx, *a)


# ---- bake-copy fixes 11 (objslot) + 12 (modapply) ---------------------------------------------------------------------------------
# vlm_patch composes its source patches since 2026-11-16 (each builds on the module's already patched text, mod._VP_SRC), so the order of
# objslot_fix / modapply_fix no longer matters. What still matters: (1) run them BEFORE BB.install(), whose native guard wraps
# render_all_groups (a later whole-module exec would drop the wrapper); (2) trust only VP.modapply_live_check(), which inspects the code
# objects that will run; (3) a table's own text edits go through VP._patch_module too (hook render_baker_patches), never a bare exec.
def bake_copy_fixes(VP, objslot, modapply, extra=()):
    """Apply a table's render-baker edits, patch 11 and patch 12 through vlm_patch, then verify the live code. Returns the status list;
    raises RuntimeError when anything did not take."""
    import vpx_lightmapper.vlm_render_baker as RB
    done = []
    if extra:
        tags = tuple(t for t, _o, _n in extra)
        if getattr(RB, "_VLM_TABLE_PATCHES", None) != tags:
            VP._patch_module(RB, list(extra))                       # raises unless each edit matches exactly once
            RB._VLM_TABLE_PATCHES = tags
        done.append(f"table edits {list(tags)}")
    if objslot:
        done.append(VP.objslot_fix())
    if modapply:
        done.append(f"modapply-fix {VP.modapply_fix(log=lambda m: None)}")
        done.append(f"live: {VP.modapply_live_check(objslot=objslot)}")
    elif objslot and "_TC_OBJSLOT_STATS" not in VP._code_names(VP._live_fn(RB.render_all_groups).__code__):
        raise RuntimeError("objslot fix is not in the live render_all_groups")
    return done


# ---- nest fallback levers (only for a box whose placer is OFF; with the placer leave them unset) -------------------------------------
_NEST_OLD = (("start", "    pack_threshold = int(tex_w * tex_h * 0.85)\n",
              "    pack_threshold = int(tex_w * tex_h * _RB_NEST_START)  # VLM_NEST_START (stock 0.85)\n"),
             ("step", "limited_threshold = pack_threshold - int(tex_w * tex_h * 0.01 * retry_count)",
              "limited_threshold = pack_threshold - int(tex_w * tex_h * _RB_NEST_STEP * retry_count)"))


def nest_levers(start, step):
    """Runtime patch of vlm_nest.nest's start fill and per-retry step. Both None = no patch. Line numbers are kept."""
    if start is None and step is None:
        return "off (stock start 0.85 step 0.01)"
    import vpx_lightmapper.vlm_nest as NM
    start = 0.85 if start is None else float(start)
    step = 0.01 if step is None else float(step)
    if not (0.30 <= start <= 0.95 and 0.001 <= step <= 0.20):
        raise RuntimeError(f"VLM_NEST_START {start} / VLM_NEST_STEP {step} out of range (0.30..0.95 / 0.001..0.20)")
    orig = getattr(NM, "_RB_NEST_ORIG", None)
    if orig is None:
        orig = NM._RB_NEST_ORIG = NM.nest
    src, first = inspect.getsource(orig), orig.__code__.co_firstlineno
    for tag, old, new in _NEST_OLD:
        if src.count(old) != 1:
            raise RuntimeError(f"nest lever '{tag}': expected 1 match in vlm_nest.nest, found {src.count(old)} (add-on changed)")
        src = src.replace(old, new)
    NM._RB_NEST_START, NM._RB_NEST_STEP = start, step
    exec(compile("\n" * (first - 1) + src, NM.__file__, "exec"), NM.__dict__)
    NM._RB_NEST_PATCHED = (start, step)
    return f"start {start:g} step {step:g}"


def main():                                                          # noqa: C901  (one linear run, as a bake is)
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) < 2:
        die("usage: blender -b --python vlm_bake_driver.py -- <config.json> <tag> [flags]")
    try:
        cfg = C.load(argv[0])
        L = C.layout(cfg, argv[1])
    except C.CfgError as e:
        die(str(e))
    ctx = Ctx()
    ctx.cfg, ctx.layout, ctx.root, ctx.tools, ctx.say, ctx.die, ctx.prep = cfg, L, cfg["root"], TOOLS, say, die, {}
    ctx.hooks = load_hooks(cfg)
    extra = dict(getattr(ctx.hooks, "FLAGS", {}) or {})
    try:
        raw = C.resolve_flags(cfg, argv[2:])
        f = C.parse_flags(raw, extra)
        probs = C.check_flags(f, cfg)
    except C.CfgError as e:
        die(str(e))
    if probs:
        die("; ".join(probs))
    ctx.flags = f
    PREP = ctx.prep
    PREP.update(args=raw, config=cfg["_path"], tag=L["tag"], table=cfg["table"])

    def on(k, d):
        return f.get(k, d) == "on"
    DRY, LIST, EXPORT_ONLY, NO_EXPORT, BATCH = "--dry" in f, "--list" in f, "--export-only" in f, "--no-export" in f, "--batch-bake" in f
    STOP_AFTER = f.get("--stop-after")
    REACH_ON, INFL_ON = on("--insert-reach", "off"), on("--influence-first", "off")
    if "--pair-skip" in f:
        REACH_ON = INFL_ON = on("--pair-skip", "off")
    ctx.dry = DRY
    BLEND = L["copy"]

    try:                                                            # this run's part of its own log file (passes append to one log)
        LOG_PATH = os.readlink("/proc/self/fd/1")
        LOG_OFF = os.path.getsize(LOG_PATH) if os.path.isfile(LOG_PATH) else None
    except OSError:
        LOG_PATH = LOG_OFF = None
    import addon_utils
    import bpy
    ctx.bpy = bpy
    sys.setrecursionlimit(5000)                                     # VLM on a full table exceeds the stock 1000
    DEVICE = f.get("--device", "OPTIX")
    if "--no-gpu" in f:
        say(f"--no-gpu: {DEVICE} not initialised (read-only check run)")
    else:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = DEVICE
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type != "CPU"
        say(f"{DEVICE} on {[d.name for d in prefs.devices if d.use]}")
        if DEVICE == "CUDA" and not [d for d in prefs.devices if d.use and d.type == "CUDA"]:
            die("--device CUDA but no CUDA device was enabled")     # must not fall back silently

    # ---- 1. the copy -----------------------------------------------------------------------------------------------------------------
    addon_utils.enable("vpx_lightmapper", default_set=True)
    if os.path.abspath(BLEND) == os.path.abspath(L["main"]):
        die(f"the copy path is the main file {L['main']}: bake a COPY")
    readonly_main = False
    if "--src" in f:
        if os.path.exists(BLEND) or os.path.exists(L["bakes"]):
            die(f"--src: {BLEND} or its '- Bakes' folder exists (use a new tag, or run without --src to resume)")
        if not os.path.isfile(L["main"]):
            die(f"--src: {L['main']} missing")
        bpy.ops.wm.open_mainfile(filepath=L["main"])
        os.makedirs(os.path.dirname(BLEND), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=BLEND, relative_remap=True, compress=False)
        say(f"copy: {L['main']} -> {BLEND} (save_as, relative paths remapped)")
        PREP["source"] = L["main"]
    elif os.path.exists(BLEND):
        if cfg["copy_mode"] == "prepared":
            try:
                rec = json.load(open(L["prep_in"]))
            except (OSError, ValueError):
                rec = {}
            if not rec.get("source_md5"):
                die(f"{L['prep_in']} (with source_md5) missing: the copy was not made by the table's prep steps")
            PREP["source"] = rec
        bpy.ops.wm.open_mainfile(filepath=BLEND)
    elif (DRY or LIST) and os.path.isfile(L["main"]):
        readonly_main = True
        bpy.ops.wm.open_mainfile(filepath=L["main"])
        say(f"no copy {BLEND} yet: checking the main file {L['main']} READ-ONLY (nothing is saved in a --dry / --list run)")
    else:
        die(f"{BLEND} does not exist" + (" (pass --src on the first pass 1 to make it)" if cfg["copy_mode"] == "src" else " (make and prepare the copy first)"))
    D = bpy.data
    sc = bpy.context.scene
    v = sc.vlmSettings
    for s_ in D.scenes:
        s_.cycles.device = "GPU"
    import bake_preflight as BPF
    import vlm_bake_sizes as S
    import vlm_batchbake as BB
    import vlm_patch as VP
    import vpx_lightmapper as VLM
    from vpx_lightmapper import vlm_utils
    ctx.VP, ctx.BB = VP, BB
    bfs = [os.path.join(os.path.dirname(VLM.__file__), *[".."] * k, "BUILD") for k in (0, 2)]   # vlm-native/BUILD sits 2 levels above the module
    BUILD = next((open(p).read().strip().splitlines()[0] for p in bfs if os.path.exists(p)), "legacy (no BUILD file)")
    NATIVE = VP.native()
    say(f"VLM add-on {os.path.dirname(VLM.__file__)} BUILD {BUILD}; native={NATIVE}; blender {bpy.app.version_string}")
    PREP.update(vlm_build=BUILD, blender=bpy.app.version_string)
    if not NATIVE and not (DRY or LIST):
        die("the loaded vpx_lightmapper is the LEGACY fork: this driver bakes on the native build only (BLENDER_USER_SCRIPTS=~/blender-addons/"
            "vlm-native); on legacy it runs --dry / --list. A legacy re-bake uses the table's own old driver")
    problems = []
    want_build = (cfg.get("addon") or {}).get("build_prefix")
    if not C.build_ok(BUILD, want_build):
        if NATIVE and "--allow-build" not in f:
            problems.append(f"add-on BUILD {BUILD!r} does not start with the config's addon.build_prefix {want_build!r} (--allow-build to override)")
        else:
            say(f"NOTE: add-on BUILD {BUILD!r} is not {want_build!r} ({'--allow-build' if NATIVE else 'legacy add-on: the build gate applies on the box'})")

    # ---- 2. export names (on the copy only), then the table's own fixes ---------------------------------------------------------------
    RENAMES = {}
    if cfg.get("export_names"):
        RENAMES = json.load(open(os.path.join(cfg["root"], cfg["export_names"])))["map"]
        n_o = n_c = 0
        for old, new in RENAMES.items():
            o, c = D.objects.get(old), D.collections.get(old)
            if o is not None:
                if D.objects.get(new) is not None:
                    die(f"export names: {new!r} already used by another object")
                o[cfg["orig_name_prop"]] = old
                o.name = new
                n_o += 1
            elif c is not None:
                if D.collections.get(new) is not None:
                    die(f"export names: collection {new!r} already exists")
                c.name = new
                n_c += 1
            elif D.objects.get(new) is None and D.collections.get(new) is None:
                say(f"export names: {old!r} not in the file (map entry unused)")
        say(f"export names applied: {n_o} objects, {n_c} collections renamed")
    ctx.renames = RENAMES
    hook(ctx, "after_open")                                         # may edit ctx.flags (a table flag like --micro -> --scoped / --scenarios)
    if "--scope-set" in f:                                          # a micro set as data: split by the copy's own flags
        try:
            s_obj, s_scn = C.read_scope_set(os.path.join(cfg["root"], os.path.expanduser(f["--scope-set"])))
        except C.CfgError as e:
            die(str(e))
        bk_ = D.collections.get("VLM.Bake")
        objs_ = [D.objects.get(n) for n in s_obj]
        miss = [n for n, o in zip(s_obj, objs_) if o is None or bk_ is None or o.name not in bk_.all_objects]
        if miss:
            die(f"--scope-set: objects missing from VLM.Bake on this copy: {miss}")
        s_ub = [o.name for o in objs_ if o.vlmSettings.use_bake]
        s_gr = [o.name for o in objs_ if not o.vlmSettings.use_bake and not o.vlmSettings.indirect_only and not o.vlmSettings.bake_to]
        s_rest = [o.name for o in objs_ if o.name not in s_ub + s_gr]
        f["--scoped"], f["--scenarios"], f["_scope_expanded"] = ",".join(s_ub), ",".join(s_scn), True
        if s_gr:
            f["--scoped-groups"] = ",".join(s_gr)
        PREP["scope_set"] = dict(use_bake=s_ub, projected=s_gr, indirect_or_helper=s_rest, scenarios=s_scn)
        say(f"scope set: {len(s_ub)} use_bake {s_ub}; {len(s_gr)} projected {s_gr}; indirect / helper {s_rest}; scenarios {s_scn}")
    probs = C.check_flags(f, cfg)
    if probs:
        die("after the table's after_open hook: " + "; ".join(probs))
    STOP_AFTER = f.get("--stop-after")

    # ---- 3. switches: every process that bakes, meshes or exports ------------------------------------------------------------------------
    MESHES_NP = on("--meshes-numpy", "on")
    try:
        vp = VP.apply(aoi_area=on("--aoi-area", "off"), extra=BB.patches() if BATCH else (), insert_reach=REACH_ON, influence_first_on=INFL_ON,
                      meshes_numpy=MESHES_NP)
    except RuntimeError as e:
        die(f"VLM switches / patches failed: {e}")
    # bake-copy fixes BEFORE BB.install(): install wraps render_all_groups in a guard (a function of another module, which the fixes would skip)
    OBJSLOT, MODAPPLY = on("--objslot-fix", "on"), on("--modapply-fix", "on")
    if NATIVE:
        try:
            PREP["bake_copy_fixes"] = bake_copy_fixes(VP, OBJSLOT, MODAPPLY, list(hook(ctx, "render_baker_patches") or []))
        except RuntimeError as e:
            die(f"bake-copy fixes failed: {e}")
    else:
        PREP["bake_copy_fixes"] = ["skipped: legacy add-on (dry / list only)"]
    say(f"bake-copy fixes (objslot {'on' if OBJSLOT else 'off'}, modapply {'on' if MODAPPLY else 'off'}): {PREP['bake_copy_fixes']}")
    SL = None                                                       # skipped-pair record (bake/<tag>/skipped_pairs.csv); never fatal
    if NATIVE:
        try:
            import vlm_skip_log as SL
            say(f"skip log: {SL.install()}")
        except Exception as e:                                      # noqa: BLE001  an old tools mirror, or an add-on without vlm_bake_skip
            SL = None
            say(f"skip log: off ({type(e).__name__}: {e})")
    mpx_cap = env("BATCH_MAX_MPX")
    if BATCH:
        if mpx_cap:
            BB.BATCH_MAX_MPX = float(mpx_cap)                       # BEFORE install(): set afterwards it is ignored
        say(BB.install())
    if on("--batch-masks", "off"):
        try:
            import vpx_lightmapper.vlm_batch_bake as _bb
            has = "vlm_batch_masks" in inspect.getsource(_bb)
        except ImportError:
            has = False
        if not (NATIVE and has):
            die("--batch-masks on needs the native build with the vlm_batch_masks switch in the loaded add-on variant")
        sc["vlm_batch_masks"] = True
    say(f"VLM switches: {vp}; batch-bake={'on' if BATCH else 'off'}; batch-masks={'on' if sc.get('vlm_batch_masks', False) else 'off'}; "
        f"vlm_batch_bake_max_mpx={sc.get('vlm_batch_bake_max_mpx', 0)}")
    PREP["vlm_patch"] = vp
    try:
        PREP["nest_levers"] = nest_levers(env("NEST_START"), env("NEST_STEP"))
    except RuntimeError as e:
        die(f"nest levers failed: {e}")
    say(f"nest levers: {PREP['nest_levers']}")
    try:
        import vlm_nest_fast as NF
        nenv = dict(os.environ)
        if os.environ.get("VLM_NEST_OPT") is not None:
            nenv["VLMX_NEST_OPT"] = os.environ["VLM_NEST_OPT"]
        nopt = NF.apply(nenv)
    except Exception as e:                                          # noqa: BLE001  an old tools mirror without nestopt: stock, not a dead bake
        nopt = f"nestopt: placer OFF: {type(e).__name__}: {e} (tools mirror {TOOLS} lacks vlm_nest_fast.py / nestopt/?); everything stays stock"
    say(f"nestopt: {nopt}")
    PREP["nestopt"] = nopt
    if "--clamp-direct" in f:
        sc.cycles.sample_clamp_direct = float(f["--clamp-direct"])
    if "--gpu-denoise" in f:
        sc["vlm_gpu_denoise"] = on("--gpu-denoise", "on")
        say(f"vlm_gpu_denoise = {sc['vlm_gpu_denoise']}")
    if "--usebake-aoi-crop" in f or "--bake-spp" in f:              # opt-in add-on variant switches (the PF patch)
        import vpx_lightmapper.vlm_render_baker as _rbk2
        s2 = inspect.getsource(_rbk2)
        if "usebake_aoi_crop" not in s2 or "vlm_bake_spp" not in s2 or ("--usebake-aoi-crop" in f and "obj.get('vlm_usebake_aoi_crop'" not in s2):
            die("--usebake-aoi-crop / --bake-spp need the per-object PF patch (vlm_usebake_aoi_crop, vlm_bake_spp) in the loaded add-on variant")
    if "--usebake-aoi-crop" in f:
        sc["vlm_usebake_aoi_crop"] = on("--usebake-aoi-crop", "off")
    for n in [x.strip() for x in f.get("--aoi-crop-objects", "").split(",") if x.strip()]:
        if D.objects.get(n) is None or not D.objects[n].vlmSettings.use_bake:
            die(f"--aoi-crop-objects: {n!r} missing or not use_bake")
        D.objects[n]["vlm_usebake_aoi_crop"] = True
    for kv in [x for x in f.get("--bake-spp", "").split(",") if x.strip()]:
        n, _, spp = kv.rpartition("=")
        if D.objects.get(n) is None:
            die(f"--bake-spp: object {n!r} missing")
        D.objects[n]["vlm_bake_spp"] = int(spp)
        say(f"{n}['vlm_bake_spp'] = {int(spp)}")
    if "--adaptive" in f:
        sc.cycles.use_adaptive_sampling = on("--adaptive", "on")
        if "--adaptive-threshold" in f:
            sc.cycles.adaptive_threshold = float(f["--adaptive-threshold"])
    say(f"cycles: adaptive {sc.cycles.use_adaptive_sampling} (threshold {sc.cycles.adaptive_threshold:.4f}), clamp direct "
        f"{sc.cycles.sample_clamp_direct} indirect {sc.cycles.sample_clamp_indirect}")
    sc.cycles.device = "GPU"
    bake = D.collections.get("VLM.Bake")
    if bake is None:
        die("no VLM.Bake collection: this is not a VLM scene")

    def native_stats():
        p_ = os.path.join(os.path.dirname(BLEND), "vlm.log")
        if not os.path.exists(p_):
            return f"no {p_}"
        lines = open(p_, errors="replace").read().splitlines()
        i0 = max([i for i, l_ in enumerate(lines) if ". Bake options: vlm_area_aoi" in l_] or [0])
        tail = lines[i0:]
        keep = [l_.strip()[:240] for l_ in tail if any(k in l_ for k in (". Bake options:", ". Insert reach:", "Influence first:", "Batch bake:",
                                                                         "Batch bake finished", "left to the per object loop"))]
        return "\n".join(["native stats (vlm.log):"] + keep[:40] + [f"'Skipped (no influence)' lines {sum('Skipped (no influence)' in l_ for l_ in tail)}"])

    # ---- 4. --list -------------------------------------------------------------------------------------------------------------------
    if LIST:
        for s in vlm_utils.get_lightings(bpy.context):
            print(f"LIST scenario {s[0]!r} lightmap={bool(s[1])} lights={len(s[3]) if s[3] else 0}", flush=True)
        for c in bake.children:
            pr = sorted(o.name for o in c.objects if not o.vlmSettings.use_bake and not o.vlmSettings.bake_to and not o.vlmSettings.indirect_only
                        and not o.hide_render and o.type in ("MESH", "CURVE"))
            print(f"LIST projected {c.name!r} mode={c.vlmSettings.bake_mode} n={len(pr)} {pr}", flush=True)
        for o in sorted(bake.all_objects, key=lambda x: x.name):
            if o.vlmSettings.use_bake:
                print(f"LIST use_bake {o.name!r} {o.vlmSettings.bake_width}x{o.vlmSettings.bake_height} in {[c.name for c in o.users_collection]}", flush=True)
        sys.exit(0)

    # ---- 5. --scenarios-only: a pass-1 scenario shard. Every solid scenario (World) must be in every shard (the render validator needs one
    # artifact per use_bake object); the merge host then runs a FULL-list pass 1 resume that must render nothing (pass1full).
    SCN_ONLY = None
    scoped_flag = "--scoped" in f or "--scoped-groups" in f or "--scoped-groups-col" in f or "--scope-set" in f
    if "--scenarios-only" in f:
        try:
            SCN_ONLY = C.read_scenarios(f["--scenarios-only"])
        except C.CfgError as e:
            die(str(e))
        all_ = vlm_utils.get_lightings(bpy.context)
        unk = sorted(set(SCN_ONLY) - {s[0] for s in all_})
        if unk:
            die(f"--scenarios-only: {len(unk)} name(s) not in this scene's scenarios: {unk[:8]} (see --list)")
        solid = sorted(s[0] for s in all_ if not s[1])
        if not scoped_flag and not set(solid) <= set(SCN_ONLY) and env("SHARD_NO_SOLID") != "1":
            die(f"--scenarios-only: the solid scenario(s) {solid} must be in every shard file (VLM_SHARD_NO_SOLID=1 = a light-only helper shard)")
        orig_gl, keep_ = vlm_utils.get_lightings, set(SCN_ONLY)
        vlm_utils.get_lightings = lambda c_, _o=orig_gl, _k=keep_: [s for s in _o(c_) if s[0] in _k]
        PREP["scenarios_only"] = dict(file=os.path.abspath(f["--scenarios-only"]), n=len(SCN_ONLY), of=len(all_), names=SCN_ONLY)
        say(f"scenarios-only: {len(SCN_ONLY)} of {len(all_)} scenarios (solid kept: {solid}); first {SCN_ONLY[:6]}")

    # ---- 6. assets: this host must have every external file the bake reads ---------------------------------------------------------------
    def used_images():
        seen, imgs = set(), {}

        def walk(tree):
            if tree is None or tree.as_pointer() in seen:           # by pointer: every embedded material tree has the same name
                return
            seen.add(tree.as_pointer())
            for n in tree.nodes:
                if n.bl_idname in ("ShaderNodeTexImage", "ShaderNodeTexEnvironment") and n.image is not None:
                    imgs[n.image.as_pointer()] = n.image
                elif n.bl_idname == "ShaderNodeGroup":
                    walk(n.node_tree)
        objs = set(bake.all_objects)
        objs |= {o.vlmSettings.bake_mask for o in list(objs) if o.vlmSettings.bake_mask is not None}
        lights = D.collections.get("VLM.Lights")
        if lights is not None:
            objs |= set(lights.all_objects)
        for o in objs:
            for m in [sl.material for sl in o.material_slots] + (list(o.data.materials) if (o.data is not None and hasattr(o.data, "materials")) else []):
                if m is not None and m.node_tree is not None:
                    walk(m.node_tree)
            if o.type == "LIGHT" and o.data.node_tree:
                walk(o.data.node_tree)
        ws = {sc.world}
        wc = D.collections.get("World")
        if wc is not None:
            ws.add(wc.vlmSettings.world)
        for w in ws:
            if w is not None and w.node_tree is not None:
                walk(w.node_tree)
        return list(imgs.values())

    def ext(i):
        return i.source in ("FILE", "SEQUENCE", "MOVIE", "TILED") and i.filepath and not i.packed_file
    if not EXPORT_ONLY:
        used = used_images()
        miss_lib = [(l.name, bpy.path.abspath(l.filepath)) for l in D.libraries if not os.path.exists(bpy.path.abspath(l.filepath))]
        miss_img = [(i.name, bpy.path.abspath(i.filepath, library=i.library)) for i in used
                    if ext(i) and not os.path.exists(bpy.path.abspath(i.filepath, library=i.library))]
        problems += [f"linked library {n!r} not found: {p} (the bake would silently use placeholders)" for n, p in miss_lib]
        problems += [f"image {n!r} used by the bake is missing: {p}" for n, p in miss_img]
        say(f"assets: {len(D.libraries)} libraries ({'all found' if not miss_lib else miss_lib}), {len(used)} used images, {len(miss_img)} missing")
        if "--assets-out" in f:                                     # what a box mirror needs
            up = {i.as_pointer() for i in used}
            rows = [dict(kind="library", name=l.name, path=bpy.path.abspath(l.filepath)) for l in D.libraries] + \
                   [dict(kind="image", name=i.name, path=bpy.path.abspath(i.filepath, library=i.library), used=i.as_pointer() in up,
                         exists=os.path.exists(bpy.path.abspath(i.filepath, library=i.library))) for i in D.images if ext(i)]
            json.dump(dict(blend=bpy.data.filepath, table_file=bpy.path.abspath(v.table_file), files=rows), open(f["--assets-out"], "w"), indent=1)
            say(f"assets list -> {f['--assets-out']} ({len(rows)} files)")

    # ---- 7. settings (in memory; saved only on a real run, on the COPY) ----------------------------------------------------------------
    tf = f.get("--table") or cfg.get("table_file")
    if tf:
        v.table_file = tf
        PREP["table_file"] = tf
    if not EXPORT_ONLY:
        if "--height" in f:
            v.render_height = int(f["--height"])
        if "--tex" in f:
            v.tex_size = f["--tex"]
        if "--spp" in f:
            sc.cycles.samples = int(f["--spp"])
        ml = C.max_lighting_auto(v.render_height, f.get("--max-lighting", "auto"))
        if ml is not None:
            v.max_lighting = ml
        say(f"max_lighting {v.max_lighting}")
        sizes = f.get("--sizes") or cfg.get("sizes")
        if on("--real-size", "on" if cfg.get("sizes") else "off"):  # after render_height: the base size is the camera-projected px per UV unit
            rows = S.real_sizes(apply=True, cfg_path=os.path.join(cfg["root"], sizes), log=say)
            over = [r["obj"] for r in rows if r["over_page"]]
            PREP["real_size"] = dict(n=len(rows), mpx=round(sum(r["new"][0] * r["new"][1] for r in rows) / 1e6, 2), over_page=over, rows=rows)
            if over:
                say(f"WARNING: {len(over)} sheet(s) larger than the {v.tex_size} page (nesting splits them): {over[:8]}")
        else:
            say("real-size off: use_bake sheets stay as the copy has them")
    v.batch_shutdown = False
    v.batch_step_groups = v.batch_step_render = v.batch_step_meshes = v.batch_step_nestmaps = v.batch_step_export = True
    if EXPORT_ONLY:
        v.batch_step_groups = v.batch_step_render = v.batch_step_meshes = v.batch_step_nestmaps = False

    def export_name(s):
        return C.export_name(v.export_prefix, s)

    def bake_parts():
        """The bake-part names a lightmap can carry: split-mode groups are named after the OBJECT."""
        parts = []
        for c in bake.children:
            objs = [o for o in c.objects if not o.hide_render and not o.vlmSettings.indirect_only]
            if c.vlmSettings.bake_mode == "split":
                parts += sorted({o.vlmSettings.bake_to.name if (o.vlmSettings.bake_to and not o.vlmSettings.use_bake) else o.name for o in objs})
            else:
                parts.append(c.name)
        return parts

    # ---- 8. guards (exit 2, nothing baked) -------------------------------------------------------------------------------------------
    SCOPED = (f.get("--scoped") or "") if scoped_flag else None
    if not sc.camera:
        problems.append("no scene camera")
    if NO_EXPORT:
        say(f"--no-export: no table guard (table_file {v.table_file!r}), the run stops after nestmaps")
    else:
        tp = bpy.path.abspath(v.table_file)
        if readonly_main and L["table_abs"]:
            tp = L["table_abs"] if os.path.exists(L["table_abs"]) else (L["table_src"] or tp)   # the copy's folder does not exist yet
        if not os.path.isfile(tp):
            problems.append(f"table file missing: {tp}")
        elif f"{os.sep}release{os.sep}" in tp:
            problems.append(f"table_file {tp} is inside a release folder: export into a COPY of the build")
    if EXPORT_ONLY:
        if not os.path.isdir(L["bakes"]):
            problems.append(f"--export-only: no Bakes folder {L['bakes']}: this is not a finished bake copy")
        if not (D.collections.get("VLM.Result") and len(D.collections["VLM.Result"].all_objects)):
            problems.append("--export-only: VLM.Result is empty, so this copy has no finished bake")
    else:
        for c in bake.children:
            for ch in c.children_recursive:
                for o in ch.objects:
                    if not (o.vlmSettings.bake_to or o.vlmSettings.indirect_only):
                        problems.append(f"{o.name!r} sits in a grandchild collection {ch.name!r} of {c.name!r}: it renders but never becomes a bake mesh")
        n_masks = 0
        for o in bake.all_objects:
            s_ = o.vlmSettings
            if s_.use_bake and o.type != "MESH":
                problems.append(f"use_bake object {o.name!r} is a {o.type}: the render baker cannot bake it (convert it to a mesh)")
            elif s_.use_bake and o.data.uv_layers.get("UVMap") is None:
                problems.append(f"use_bake object {o.name!r} has no UV layer named exactly 'UVMap': VLM drops it silently")
            if s_.use_bake and o.type == "MESH" and not (64 <= s_.bake_width <= 8192 and 64 <= s_.bake_height <= 8192):
                problems.append(f"{o.name!r}: bake size {s_.bake_width}x{s_.bake_height} outside 64..8192")
            m = s_.bake_mask
            if m is not None:
                n_masks += 1
                if m.type != "MESH" or len(m.data.polygons) == 0 or m.hide_render:
                    problems.append(f"bake mask of {o.name!r} ({m.name!r}) is not a renderable mesh")
        say(f"bake masks {n_masks}")
        lightings = vlm_utils.get_lightings(bpy.context)
        problems += [f"lighting scenario {s[0]!r} has no lights" for s in lightings if s[1] and not s[3]]
        scen = [x.strip() for x in f.get("--scenarios", "").split(",") if x.strip()] if SCOPED is not None else [s[0] for s in lightings if s[1]]
        parts = bake_parts()
        longs = [export_name(f"LM.{s}.{p}") for s in scen for p in parts if len(export_name(f"LM.{s}.{p}")) > 31]
        say(f"names: {len(scen)} lightmap scenarios x {len(parts)} bake parts: {len(longs)} combinations over 31 chars (pessimistic: every pair)")
        if longs and "--allow-long-names" not in f:
            problems.append(f"{len(longs)} possible export names over 31 chars, e.g. {longs[:4]} (shorten at the source or in the config's export_names; --allow-long-names to override)")
        if not DRY and not [d for d in bpy.context.preferences.addons["cycles"].preferences.devices if d.use and d.type != "CPU"]:
            problems.append("no GPU device enabled")
        # a use_bake object with bake_to helpers (a UV-baked playfield: inserts seen through the art's windows) bakes those windows through to
        # nothing unless the add-on links the helpers camera-visible for that object's bake
        import vpx_lightmapper.vlm_render_baker as _rbk
        hosts = sorted({h.vlmSettings.bake_to.name for h in bake.all_objects
                        if h.vlmSettings.bake_to and h.vlmSettings.bake_to.vlmSettings.use_bake and not h.vlmSettings.use_bake})
        if hosts and "vlm_usebake_helpers" not in inspect.getsource(_rbk):
            msg = f"use_bake object(s) {hosts} have bake_to helpers but the loaded VLM lacks 'vlm_usebake_helpers': their windows would bake empty"
            if NATIVE:
                problems.append(msg + " (use the add-on variant that has it)")
            else:
                say(f"NOTE (legacy add-on, dry check): {msg}; a guard problem on the box unless its add-on has the change")
        keep = f.get("--keep-module") or cfg.get("keep_module")
        pf = BPF.check(bpy, keep_module=os.path.join(cfg["root"], keep) if keep else None)
        say(f"preflight: {'PASS' if not pf else f'FAIL, {len(pf)} problem(s)'}")
        problems += [f"preflight: {m}" for m in pf]
    problems += [f"table guard: {m}" for m in (hook(ctx, "extra_guards") or [])]
    if problems:
        for m in problems:
            say(f"GUARD: {m}")
        die(f"{len(problems)} guard problem(s), nothing baked")

    n_on = sum(o.vlmSettings.use_bake for o in bake.all_objects)
    mpx = sum(o.vlmSettings.bake_width * o.vlmSettings.bake_height for o in bake.all_objects if o.vlmSettings.use_bake) / 1e6
    lg = vlm_utils.get_lightings(bpy.context)
    say(f"{bpy.data.filepath}: render height {v.render_height}, tex {v.tex_size}, {sc.cycles.samples} spp, world {sc.world.name if sc.world else None}, camera "
        f"{sc.camera.name} {sc.render.resolution_x}x{sc.render.resolution_y}; use_bake ON {n_on} ({mpx:.1f} Mpx of sheets); scenarios "
        f"{len([s for s in lg if s[1]])} lightmap + {len([s for s in lg if not s[1]])} solid; export_mode {v.export_mode}; table {os.path.basename(bpy.path.abspath(v.table_file))}")
    PREP["summary"] = dict(height=v.render_height, tex=v.tex_size, spp=sc.cycles.samples, max_lighting=v.max_lighting, use_bake=n_on, sheets_mpx=round(mpx, 2),
                           scenarios=len(lg), flags=dict(native=NATIVE, batch=BATCH, insert_reach=REACH_ON, influence_first=INFL_ON,
                                                         aoi_area=on("--aoi-area", "off"), meshes_numpy=MESHES_NP, objslot=OBJSLOT, modapply=MODAPPLY))
    xf_out = f.get("--xf-out", L["prep"])
    if DRY:
        fails = hook(ctx, "dry_report") or []
        for m in fails:
            say(f"GATE FAIL: {m}")
        if fails:
            die(f"--dry: the table's dry report has {len(fails)} FAIL(s)")
        say("--dry: guards passed (switches set, preflight PASS). Would save the copy, run vlm.batch_bake_operator (groups, render"
            + ("" if STOP_AFTER else ", meshes, nestmaps") + "), name-check VLM.Result, export. Nothing saved, nothing baked.")
        sys.exit(0)

    def write_prep():
        try:
            json.dump(PREP, open(xf_out, "w"), indent=1, default=str)
        except OSError as e:
            say(f"could not write {xf_out}: {e}")
    write_prep()
    rd = bpy.path.abspath(vlm_utils.get_bakepath(bpy.context, type="RENDERS"))
    md = bpy.path.abspath(vlm_utils.get_bakepath(bpy.context, type="MASKS"))
    ctx.renders, ctx.masks = rd, md
    hook(ctx, "before_render")

    # ---- 9. shared helpers -------------------------------------------------------------------------------------------------------------
    def name_check():
        """VLM's script arrays cut names at 31 chars but the VPX keeps them whole: a longer name is an undefined variable at table load."""
        res = list(D.collections["VLM.Result"].all_objects)
        long_ = sorted(n for n in {export_name(o.name) for o in res} if len(n) > 31)
        if long_:
            say(f"NAME CHECK FAILED: {len(long_)} export names over 31 chars, not exported: {long_[:10]}")
            if not NO_EXPORT:
                write_prep()
                sys.exit(1)
        else:
            say(f"name check OK ({len(res)} results, all <= 31 chars)")

    def depth_mask():
        """Depth Mask ON on the translucent BMs (VLM writes it off for every non-opaque collection): config 'depthmask' = {"on": [BM names]}."""
        if not cfg.get("depthmask") or not on("--depth-mask", "on"):
            return
        import subprocess
        dm = json.load(open(os.path.join(cfg["root"], cfg["depthmask"])))
        ren = {f"BM_{k}": f"BM_{n}" for k, n in RENAMES.items()}
        have = {export_name(f"BM.{p}") for p in bake_parts()}
        want = [ren.get(n, n) for n in dm.get("on", [])]
        on_ = [n for n in want if n in have]
        say(f"depth mask ON {on_} (skipped, not in this bake: {sorted(set(want) - set(on_))})")
        if on_:
            out_vpx = os.path.join(os.path.dirname(BLEND), os.path.splitext(os.path.basename(bpy.path.abspath(v.table_file)))[0] + " - VLM.vpx")
            rc = subprocess.call([shutil.which("python3") or "python3", os.path.join(TOOLS, "vpx_depthmask.py"), out_vpx, "--on", ",".join(on_)])
            say(f"depth mask pass on {out_vpx}: rc {rc}")
            if rc != 0:
                sys.exit(rc)

    def log_missing_images():
        """Cycles prints 'Image file <path> does not exist.' at scene sync and bakes on with pink / black: read this process's own stdout file."""
        lp = LOG_PATH
        if lp is None or LOG_OFF is None:
            return
        with open(lp, "rb") as fh:
            fh.seek(LOG_OFF)                                        # this run only: an earlier run's lines must not block every later one
            bad = sorted({l_.split(b"Image file ", 1)[1].split(b" does not exist", 1)[0].decode("utf8", "replace")
                          for l_ in fh if b"does not exist" in l_ and b"Image file " in l_})
        if bad:
            print(f"DRYRUN REFUSED: Cycles reported {len(bad)} missing image file(s) in {lp} (e.g. {bad[:3]}): mirror them and re-run; the renders "
                  "of this run are suspect (delete them or bake into a new tag)", flush=True)
            write_prep()
            sys.exit(9)

    def after_render_checks():
        log_missing_images()
        if SL is not None:
            try:
                csv_ = os.path.join(L["state"], "skipped_pairs.csv")
                os.makedirs(L["state"], exist_ok=True)
                say(f"skip log: {SL.write_csv(csv_, L['vlmlog'], rd)} -> {csv_}")
                print(SL.format_summary(SL.summarize(open(L["vlmlog"], errors="replace").read())), flush=True)
            except Exception as e:                                  # noqa: BLE001  a record, not a gate
                say(f"skip log: not written ({type(e).__name__}: {e})")
        if MODAPPLY:
            try:
                VP.modapply_check()
            except RuntimeError as e:
                die(f"{e}: those objects baked their BASE mesh / UVs; their renders are wrong (delete them or use a new tag)", 1)
        rel = sorted(set(VP.OBJSLOT_STATS))
        say(f"objslot-fix relinked {len(rel)} per-object bake copies: {rel}")
        PREP["objslot_relinked"] = rel

    def render_groups_map():
        return {"n": vlm_utils.get_n_render_groups(bpy.context),
                "objects": {o.name: o.vlmSettings.render_group for o in sorted(bake.all_objects, key=lambda x: x.name)}}

    # ---- 10. scoped end-to-end (the micro rung): a few objects x a few scenarios, VLM's operators one by one ------------------------------
    if SCOPED is not None:
        names = [x for x in SCOPED.split(",") if x]
        objs = []
        for n in names:
            o = D.objects.get(n)
            if o is None or not o.vlmSettings.use_bake:
                die(f"scoped object {n!r} is missing or not use_bake (see --list)")
            objs.append(o)
        gnames = [x for x in f.get("--scoped-groups", "").split(",") if x]
        for cn in [x for x in f.get("--scoped-groups-col", "").split(",") if x]:
            if D.collections.get(cn) is None:
                die(f"--scoped-groups-col: no collection {cn!r}")
            gnames += sorted(o.name for o in D.collections[cn].objects if o.type in ("MESH", "CURVE") and not o.hide_render)
        gobjs = []
        for n in gnames:
            o = D.objects.get(n)
            if o is None or o.name not in bake.all_objects or o.vlmSettings.use_bake:
                die(f"--scoped-groups object {n!r} is missing, not in VLM.Bake, or use_bake (scope it with --scoped instead)")
            gobjs.append(o)
        for o in bake.all_objects:
            if o.vlmSettings.bake_to in objs:      # a scoped use_bake object's bake_to helpers (insert cells) keep their flags
                continue
            o.vlmSettings.use_bake = o in objs
            o.vlmSettings.indirect_only = o not in objs and o not in gobjs
            o.vlmSettings.render_group = -1                         # no stale group renders in a scoped run
        hook(ctx, "scoped_setup", objs, gobjs)
        steps = "render" if STOP_AFTER == "render" else f.get("--scoped-steps", "all")
        want = [x.strip() for x in f["--scenarios"].split(",") if x.strip()]
        if SCN_ONLY is not None:
            want = [x for x in want if x in SCN_ONLY]
            if not want:
                die("--scenarios-only leaves none of --scenarios for this host")
        orig = vlm_utils.get_lightings
        vlm_utils.get_lightings = lambda c_: [s for s in orig(c_) if s[0] in want]
        got = [s[0] for s in vlm_utils.get_lightings(bpy.context)]
        if set(got) != set(want):
            die(f"--scenarios not found: {sorted(set(want) - set(got))} (see --list)")
        print(f"SCOPED scenarios {got}, objects {[o.name for o in objs]}, group objects {[o.name for o in gobjs]}", flush=True)
        bpy.ops.wm.save_mainfile()
        timings = {}

        def step(label, fn):
            t0 = time.time()
            r = fn()
            timings[label] = round(time.time() - t0, 1)
            print(f"SCOPED {label}: {r} in {timings[label]:.0f} s", flush=True)
            if "FINISHED" not in str(r):
                print(f"SCOPED step {label} did not finish, stopping", flush=True)
                write_prep()
                sys.exit(1)
        if gobjs:
            step("groups", lambda: bpy.ops.vlm.compute_render_groups_operator())
            bpy.ops.wm.save_mainfile()
        step("render", lambda: bpy.ops.vlm.render_all_groups_operator())
        print("SCOPED " + native_stats(), flush=True)
        after_render_checks()
        PREP["render_groups"] = render_groups_map()
        if steps == "all":
            step("meshes", lambda: bpy.ops.vlm.create_bake_meshes_operator())
            step("nestmaps", lambda: bpy.ops.vlm.render_nestmaps_operator())
            name_check()
            if not NO_EXPORT:
                step("export", lambda: bpy.ops.vlm.export_vpx_operator())
                depth_mask()
                hook(ctx, "after_export")
        res = list(D.collections["VLM.Result"].all_objects) if D.collections.get("VLM.Result") else []
        PREP["scoped"] = dict(objects=names, group_objects=gnames, scenarios=got, timings_s=timings, steps=steps, results=len(res),
                              lightmaps=sum(1 for o in res if o.vlmSettings.is_lightmap))
        write_prep()
        print(f"SCOPED RESULT {PREP['scoped']}", flush=True)
        if steps == "render":
            say("stop after render (scoped: render step only; meshes / nestmaps / export NOT run)")
        print("SCOPED done", flush=True)
        sys.exit(0)

    # ---- 11. the main path -------------------------------------------------------------------------------------------------------------
    bpy.ops.wm.save_mainfile()
    t0 = time.time()
    v.batch_step_export = False                                     # bake first, then the name check, then export
    if STOP_AFTER == "render":
        v.batch_step_meshes = v.batch_step_nestmaps = False
    say(f"batch steps: groups={v.batch_step_groups} render={v.batch_step_render} meshes={v.batch_step_meshes} nestmaps={v.batch_step_nestmaps}")
    if v.batch_step_groups or v.batch_step_render or v.batch_step_meshes or v.batch_step_nestmaps:
        r = bpy.ops.vlm.batch_bake_operator()
        say(f"bake -> {r} in {(time.time() - t0) / 60:.1f} min")
        say(native_stats())
        if "CANCELLED" in str(r):
            say(f"bake returned {r} (see the log above); not exporting")
            write_prep()
            sys.exit(1)
        after_render_checks()
    if STOP_AFTER == "render":
        PREP["render_groups"] = render_groups_map()                 # a shard merge compares group membership across hosts
        write_prep()
        say(f"stop after render (groups + render finished in {(time.time() - t0) / 60:.1f} min; meshes / nestmaps / export NOT run; run the "
            f"table's checks on the EXRs, then start again on the same tag without --src / --stop-after to finish)")
        sys.exit(0)
    name_check()
    if NO_EXPORT:
        write_prep()
        say(f"done (--no-export: baked through nestmaps in {(time.time() - t0) / 60:.1f} min; export later from the pulled copy with vlm_reexport.py)")
        sys.exit(0)
    v.batch_step_groups = v.batch_step_render = v.batch_step_meshes = v.batch_step_nestmaps = False
    v.batch_step_export = True
    r = bpy.ops.vlm.batch_bake_operator()
    say(f"export -> {r} in {(time.time() - t0) / 60:.1f} min")
    if "CANCELLED" in str(r):
        write_prep()
        sys.exit(1)
    depth_mask()
    hook(ctx, "after_export")
    write_prep()
    say("done")


if __name__ == "__main__":
    main()
