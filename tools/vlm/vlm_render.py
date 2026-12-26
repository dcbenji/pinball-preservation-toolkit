"""vlm_render.py (G12 / gap-list P2): remote Cycles render + check-sheet runner for the VPX->VLM conversion pathway. Table-agnostic.
Generalised from TC's tc_vlm_render_remote.sh + tc_remote_prelude.py + tc_check_render.py + tc_preview_render.py + tc_beauty_*
(TableF pilot, 2026-10-10). The Mac never loads the blend: it copies it to render-pc, renders there, copies PNGs home.

  vlm_render.py --table <P>/blender/scripts/tf_table.json --views all --res 1024 --samples 128 --lit --out <dir>
        [--views A,B,...]   comma list. Camera token = camera name (any case), unique substring ("overview", "toy"), or a number
                            ("2" = the camera whose name has a standalone 2); looked up in the table's preview-camera collection first, then
                            any camera in the file. "all" = every camera of that collection. "bake" = the scene camera as saved.
                            Close-up of an object: "obj:Name" or just "Name" (exact object name, else a case-insensitive glob "Name*");
                            auto camera on the bounding box (--closeup-dir AZ,EL, --lens, --margin).
        [--lit | --unlit | --both]   lit = GI + every lamp collection on (all lamps at their saved power); unlit = GI only (lamps hidden)
        [--lamps I,F]   which lamp collections are ON in lit mode (default all; Table F: F = 16 flashers at 907 W vs I = 140 inserts at 15 W)
        [--samples N] [--res W] [--aspect 16:10]   (default 64 spp, 1024 px wide, 16:10)
        [--apply script.py]   run in memory on the render-pc copy after load, before the views resolve: globals `bpy` and `CTX`
                              (dict: job, scene, out). Never saved: the copy is deleted at the end. Siblings (*.py, *.json) are synced too.
        [--circle SPEC ...]   red circle on the sheet: "[view@]x,y[,z][:label]" canvas inches (x right, y down, z up from the playfield)
                              or "[view@]obj:Name[:label]". [--world-lights hide|saved] [--lut LUT.png] [--exposure E]
        [--keep-exr] [--keep-remote] [--wait] [--no-source-check] [--cpu]
  vlm_render.py --check [--table T]      offline self-test (parsers, sync plan, sheet, tone math) + render-pc reachability; prints PASS/FAIL

Outputs in --out: <view>_<lit|unlit>_agx.png + _vpxreinhard.png (VPX 10.8 luminance Reinhard, `vlm_part_fidelity.vpx_reinhard`),
render_report.json (views, camera, per-image metrics: clipped / over-1 fractions, timings, blend mtime/md5, warnings), render.log,
contact_sheet[_N].jpg (captioned, 2 columns AgX | VPX-Reinhard, red circles). Remote work is done by vlm_render_remote.sh (guards, sync,
cleanup); the Blender side is the second half of this file (run with `blender -b copy.blend --python vlm_render.py -- --remote job.json
--stage deps|render`).

Table config: reads <t>_table.json (vlm_table.py). Optional "render" block, every key has a default:
  camera_collection  default "<PREFIX> · Preview cameras"      lamp_collections default ["I","F"]      gi_collections default ["GI"]
  exclude_collections extra names to exclude (always excluded: names starting "REF", ending ".Reference", "VPX.Import.Hidden")
  mac_base  default = parent folder of the table root (the Pinball/ folder; the mirror on render-pc is ~/blender-render = mac_base)
"""
import argparse
import fnmatch
import hashlib
import json
import math
import os
import re
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
IN = 0.0254
HOST = "render-pc"
MIRROR_NAME = "blender-render"
DEFAULTS = {
    "lamp_collections": ["I", "F"],
    "gi_collections": ["GI"],
    "exclude_collections": [],
    "include_collections": ["VLM.Bake", "VLM.Lights", "World"],
}


# ====================================================================================================================
# Pure helpers (Mac and Blender side)
# ====================================================================================================================
def slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower() or "view"


def render_cfg(cfg):
    r = dict(DEFAULTS)
    r["camera_collection"] = f"{cfg.get('prefix', cfg['table'][:3]).upper()} · Preview cameras"
    r.update(cfg.get("render", {}))
    return r


def match_camera(names, token):
    """Pick one name from `names` for a --views token: exact (any case) > standalone number > unique substring. None = no match;
    raises ValueError on an ambiguous token."""
    t = token.strip().lower()
    low = [n.lower() for n in names]
    if t in low:
        return names[low.index(t)]
    if t.isdigit():
        hits = [n for n in names if re.search(r"(?<!\d)%s(?!\d)" % re.escape(t), n)]
    else:
        hits = [n for n in names if t in n.lower()]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        raise ValueError(f"view {token!r} is ambiguous: {hits}")
    return None


def parse_circle(spec):
    """'[view@]x,y[,z][:label]' or '[view@]obj:Name[:label]' -> dict(view, kind, ...)."""
    view = None
    if "@" in spec:
        v, rest = spec.split("@", 1)
        if "," not in v and not v.startswith("obj:"):
            view, spec = v, rest
    if spec.startswith("obj:"):
        name, _, label = spec[4:].partition(":")
        return dict(view=view, kind="obj", name=name, label=label or name)
    pt, _, label = spec.partition(":")
    xs = [float(x) for x in pt.split(",")]
    if len(xs) not in (2, 3):
        raise ValueError(f"circle {spec!r}: want x,y[,z]")
    return dict(view=view, kind="pt", xyz=[xs[0], xs[1], xs[2] if len(xs) == 3 else 0.0], label=label)


def sync_plan(deps, mac_base, tol_s=2.0):
    """deps = remote report (see Blender side `collect_deps`). Returns files to push: (base-relative list, external-absolute list)
    plus counts. A file is pushed when the remote lacks it, the size differs, or the Mac copy is newer. Remote paths are kept AS
    WRITTEN (Linux case): the Mac source path is looked up as written (APFS is case-insensitive), the destination keeps the case."""
    base, ext, mac_missing, libs_missing, push_bytes = [], [], [], 0, 0
    seen = set()
    for d in deps["items"]:
        mac = d.get("mac")
        if not mac or mac in seen:
            continue
        seen.add(mac)
        try:
            st = os.stat(mac)
        except OSError:
            if not d["exists"]:
                mac_missing.append(mac)
                if d["kind"] == "library":
                    libs_missing += 1
            continue
        if not os.path.isfile(mac):
            continue
        stale = (not d["exists"]) or d["size"] != st.st_size or st.st_mtime > d["mtime"] + tol_s
        if not stale:
            continue
        push_bytes += st.st_size
        if mac.startswith(mac_base.rstrip("/") + "/"):
            base.append(mac[len(mac_base.rstrip("/")) + 1:])
        else:
            ext.append(mac.lstrip("/"))
    return dict(base=base, ext=ext, mac_missing=mac_missing, libs_missing=libs_missing, push_mb=round(push_bytes / 1048576, 1))


def metrics_line(m):
    return f"clip {m['clip_pct']:.2f}%  >1.0 {m['lin_gt1_pct']:.1f}%  mean {m['lin_mean']:.3f}"


# ====================================================================================================================
# Mac side
# ====================================================================================================================
def mac_plan(table_json):
    sys.path.insert(0, HERE)
    import vlm_table
    cfg = vlm_table.load_table(table_json)
    rc = render_cfg(cfg)
    base = os.path.abspath(os.path.expanduser(rc.get("mac_base") or os.path.dirname(cfg["root"].rstrip("/"))))
    root = os.path.abspath(cfg["root"])
    if not root.startswith(base + "/"):
        raise SystemExit(f"REFUSED: table root {root} is not under mac_base {base}")
    tools_rel = os.path.relpath(HERE, base)
    if tools_rel.startswith(".."):
        tools_rel = "_vlm_tools"
    return cfg, rc, dict(MAC_BASE=base, ROOT_REL=os.path.relpath(root, base), TABLE=cfg["table"],
                         BLEND=vlm_table.blend_path(cfg), TOOLS_REL=tools_rel, TOOLS_SRC=HERE)


def cmd_plan(table_json):
    _, _, p = mac_plan(table_json)
    for k, v in p.items():
        print(f"{k}={shlex.quote(str(v))}")


def cmd_sync_plan(deps_json, mac_base, out_dir):
    deps = json.load(open(deps_json))
    p = sync_plan(deps, mac_base)
    open(os.path.join(out_dir, ".sync_base.txt"), "w").write("".join(x + "\n" for x in p["base"]))
    open(os.path.join(out_dir, ".sync_ext.txt"), "w").write("".join(x + "\n" for x in p["ext"]))
    missing_remote = [d for d in deps["items"] if not d["exists"]]
    print(f"PUSH_BASE={len(p['base'])}")
    print(f"PUSH_EXT={len(p['ext'])}")
    print(f"PUSH_MB={p['push_mb']}")
    print(f"MAC_MISSING={len(p['mac_missing'])}")
    print(f"LIBS_MISSING={p['libs_missing']}")
    print(f"REMOTE_MISSING={len(missing_remote)}", flush=True)
    for m in p["mac_missing"][:20]:
        print(f"[vlm_render] WARN not on the Mac either: {m}", file=sys.stderr)


def parse_args(argv):
    ap = argparse.ArgumentParser(description="remote Cycles render + check sheet (G12)", add_help=True)
    ap.add_argument("--table")
    ap.add_argument("--views", default="all")
    ap.add_argument("--apply")
    ap.add_argument("--samples", type=int, default=64)
    ap.add_argument("--res", type=int, default=1024, help="image width in px")
    ap.add_argument("--aspect", default="16:10")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--lit", action="store_true")
    g.add_argument("--unlit", action="store_true")
    g.add_argument("--both", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--circle", action="append", default=[])
    ap.add_argument("--closeup-dir", default="0,35", help="AZ,EL degrees; az 0 = from the player's end")
    ap.add_argument("--lens", type=float, default=60.0, help="close-up lens mm")
    ap.add_argument("--margin", type=float, default=1.25)
    ap.add_argument("--lamps", help="comma list of lamp collections that count as ON in lit mode (default: all of the table's lamp_collections)")
    ap.add_argument("--world-lights", choices=("saved", "hide"), default="saved")
    ap.add_argument("--lut")
    ap.add_argument("--exposure", type=float, default=1.0)
    ap.add_argument("--keep-exr", action="store_true")
    ap.add_argument("--keep-remote", action="store_true")
    ap.add_argument("--wait", action="store_true")
    ap.add_argument("--no-source-check", action="store_true")
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--plan")
    ap.add_argument("--sync-plan", nargs=3, metavar=("DEPS_JSON", "MAC_BASE", "OUT_DIR"))
    return ap.parse_args(argv)


def mac_main(argv):
    a = parse_args(argv)
    if a.plan:
        return cmd_plan(a.plan)
    if a.sync_plan:
        return cmd_sync_plan(*a.sync_plan)
    if a.check:
        return selfcheck(a)
    if not a.table or not a.out:
        raise SystemExit(__doc__)
    t0 = time.time()
    cfg, rc, p = mac_plan(a.table)
    import vlm_table
    if not a.no_source_check:
        vlm_table.check_source(cfg)
    if not os.path.isfile(p["BLEND"]):
        raise SystemExit(f"REFUSED: live blend missing: {p['BLEND']}")
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    modes = ["lit", "unlit"] if a.both else ["unlit"] if a.unlit else ["lit"]
    aw, ah = (float(x) for x in a.aspect.split(":"))
    circles = [parse_circle(c) for c in a.circle]               # validate early
    az, el = (float(x) for x in a.closeup_dir.split(","))
    if a.lamps:
        rc = dict(rc, lit_collections=[x.strip() for x in a.lamps.split(",") if x.strip()])
    job = dict(table=cfg["table"], prefix=cfg.get("prefix", ""), mac_base=p["MAC_BASE"], views=[v.strip() for v in a.views.split(",") if v.strip()],
               modes=modes, samples=a.samples, width=a.res, aspect=[aw, ah], circles=circles, closeup=dict(az=az, el=el, lens=a.lens, margin=a.margin),
               world_lights=a.world_lights, lut=None, exposure=a.exposure, keep_exr=a.keep_exr, cpu=a.cpu, render=rc,
               apply=os.path.basename(a.apply) if a.apply else None)
    if a.lut:                                                   # LUT must exist on render-pc: only the mirror's copy is read; refuse the rest
        job["lut"] = os.path.relpath(os.path.abspath(a.lut), p["MAC_BASE"])
        if job["lut"].startswith(".."):
            raise SystemExit("REFUSED: --lut must live under the Pinball/ folder (it is mirrored by relative path)")
    jpath = os.path.join(out, ".vlm_render_job.json")
    json.dump(job, open(jpath, "w"), indent=1)
    cmd = ["bash", os.path.join(HERE, "vlm_render_remote.sh")]
    if a.wait:
        cmd.append("--wait")
    if a.keep_remote:
        cmd.append("--keep-remote")
    if a.apply:
        cmd += ["--apply", os.path.abspath(a.apply)]
    if a.keep_exr:
        cmd.append("--keep-exr")
    cmd += [os.path.abspath(a.table), jpath, out]
    print("[vlm_render]", " ".join(shlex.quote(c) for c in cmd), flush=True)
    r = subprocess.run(cmd)
    try:
        os.remove(jpath)
    except OSError:
        pass
    if r.returncode != 0:
        raise SystemExit(f"FAIL: vlm_render_remote.sh rc={r.returncode} (see {out}/render.log)")
    rep_path = os.path.join(out, "render_report.json")
    rep = json.load(open(rep_path))
    meta = os.path.join(out, ".blend_meta")
    if os.path.exists(meta):
        rep["blend"] = dict(kv.split("=", 1) for kv in open(meta).read().split())
        rep["blend"]["mtime_iso"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(rep["blend"]["mtime"])))
        os.remove(meta)
    tim = os.path.join(out, ".timing")
    if os.path.exists(tim):
        rep.update({k: float(v) for k, v in (kv.split("=", 1) for kv in open(tim).read().split())})
        os.remove(tim)
    for f in (".sync_base.txt", ".sync_ext.txt", ".deps.json"):
        try:
            os.remove(os.path.join(out, f))
        except OSError:
            pass
    sheets = build_sheet(out, rep)
    rep["total_s"] = round(time.time() - t0, 1)
    rep["sheets"] = [os.path.basename(s) for s in sheets]
    json.dump(rep, open(rep_path, "w"), indent=1)
    print(f"PASS: {len(rep['images'])} images, {rep.get('remote_run_s')} s on {HOST} (render {rep.get('render_s')} s), total {rep['total_s']} s")
    for im in rep["images"]:
        if im["tone"] == "vpxreinhard":
            print(f"  {im['view']:<34} {im['mode']:<5} {metrics_line(im['metrics'])}")
    for w in rep.get("warnings", []):
        print("  WARN", w)
    for s in sheets:
        print("sheet:", s)


# --------------------------------------------------------------------------------------------------------------------
def _font(size):
    from PIL import ImageFont
    for f in ("/System/Library/Fonts/Helvetica.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except Exception:                                       # noqa: BLE001
            pass
    return ImageFont.load_default()


def build_sheet(out, rep, cell_w=640, rows_per_page=4):
    """Captioned contact sheet: one row per (view, mode), columns AgX | VPX-Reinhard. Red circles from rep['circle_px']."""
    from PIL import Image, ImageDraw
    rows = []
    for v in rep["views"]:
        for mode in rep["modes"]:
            rows.append((v, mode))
    by = {(i["view"], i["mode"], i["tone"]): i for i in rep["images"]}
    circ = {}
    for c in rep.get("circle_px", []):
        circ.setdefault((c["view"]), []).append(c)
    f_cap, f_head = _font(20), _font(24)
    pages = []
    for p0 in range(0, len(rows), rows_per_page):
        chunk = rows[p0:p0 + rows_per_page]
        cells = []
        for v, mode in chunk:
            for tone, label in (("agx", "AgX"), ("vpxreinhard", "VPX-Reinhard")):
                im = by.get((v["slug"], mode, tone))
                if im is None:
                    cells.append(None)
                    continue
                img = Image.open(os.path.join(out, im["file"])).convert("RGB")
                sc = cell_w / img.width
                img = img.resize((cell_w, round(img.height * sc)), Image.LANCZOS)
                d = ImageDraw.Draw(img)
                for c in circ.get(v["slug"], []):
                    x, y = c["px"][0] * sc, c["px"][1] * sc
                    r = cell_w * 0.035
                    d.ellipse([x - r, y - r, x + r, y + r], outline=(255, 0, 0), width=3)
                    if c.get("label"):
                        d.text((x + r + 4, y - r), c["label"], fill=(255, 40, 40), font=f_cap)
                cap = f"{v['name']} · {mode} · {label}"
                if tone == "vpxreinhard":
                    cap += f" · clip {im['metrics']['clip_pct']:.1f}%"
                tw = d.textlength(cap, font=f_cap)
                d.rectangle([4, 4, 12 + tw + 8, 34], fill=(0, 0, 0))
                d.text((10, 7), cap, fill=(255, 255, 255), font=f_cap)
                cells.append(img)
        rh = [max((c.height for c in cells[2 * i:2 * i + 2] if c), default=0) for i in range(len(chunk))]
        head_h = 76
        sheet = Image.new("RGB", (2 * cell_w, head_h + sum(rh)), (24, 24, 24))
        d = ImageDraw.Draw(sheet)
        d.text((10, 6), f"{rep['table']} · {rep['width']}x{rep['height']} · {rep['samples']} spp · {rep['device']} · run {rep['run_id'].replace('_vlm_render_', '')}", fill=(255, 255, 255), font=f_head)
        sub = f"blend {rep.get('blend', {}).get('mtime_iso', '?')} md5 {rep.get('blend', {}).get('md5', '?')[:10]} · world {rep.get('world')} · apply {rep.get('apply') or 'none'}"
        d.text((10, 38), sub, fill=(200, 200, 200), font=f_cap)
        y = head_h
        for i in range(len(chunk)):
            for j in range(2):
                c = cells[2 * i + j]
                if c:
                    sheet.paste(c, (j * cell_w, y))
            y += rh[i]
        name = "contact_sheet.jpg" if len(rows) <= rows_per_page else f"contact_sheet_{p0 // rows_per_page + 1}.jpg"
        path = os.path.join(out, name)
        sheet.save(path, quality=88)
        pages.append(path)
    return pages


# --------------------------------------------------------------------------------------------------------------------
def selfcheck(a):
    import tempfile
    fails = []

    def ok(cond, msg):
        print(("  ok   " if cond else "  FAIL ") + msg)
        if not cond:
            fails.append(msg)
    names = ["Cam Preview 1 · Overview", "Cam Preview 2 · Hero 3-4", "Cam Preview 3 · Toy close-up", "Cam Preview 4 · Flippers-apron"]
    ok(match_camera(names, "2") == names[1], "camera token '2'")
    ok(match_camera(names, "toy") == names[2], "camera token 'toy'")
    ok(match_camera(names, "cam preview 1 · overview") == names[0], "camera exact (case-insensitive)")
    ok(match_camera(names, "nope") is None, "camera token no match -> None")
    try:
        match_camera(names, "preview")
        ok(False, "ambiguous token raises")
    except ValueError:
        ok(True, "ambiguous token raises")
    ok(parse_circle("10.2,9.1,2.2:toy") == dict(view=None, kind="pt", xyz=[10.2, 9.1, 2.2], label="toy"), "circle point")
    ok(parse_circle("overview@obj:Big Toy:toy")["view"] == "overview", "circle view@obj")
    ok(slug("Cam Preview 1 · Overview") == "cam_preview_1_overview", "slug")
    with tempfile.TemporaryDirectory() as td:
        base = os.path.join(td, "base")
        os.makedirs(os.path.join(base, "Shared", "Textures"))
        f1 = os.path.join(base, "Shared", "Textures", "a.png")
        open(f1, "wb").write(b"12345")
        deps = dict(items=[
            dict(kind="image", mac=f1, exists=False, size=0, mtime=0),                               # missing remote -> push
            dict(kind="image", mac=f1.replace("Textures", "textures"), exists=True, size=5, mtime=time.time() + 100),  # same file, other case (APFS only)
            dict(kind="image", mac=os.path.join(base, "gone.png"), exists=False, size=0, mtime=0),   # not on the Mac
            dict(kind="library", mac=os.path.join(base, "gone.blend"), exists=False, size=0, mtime=0)])
        p = sync_plan(deps, base)
        ok(p["base"] == ["Shared/Textures/a.png"], "sync plan pushes the missing file with its as-written path")
        ok(len(p["mac_missing"]) == 2 and p["libs_missing"] == 1, "sync plan reports files missing on the Mac")
        deps["items"] = [dict(kind="image", mac=f1, exists=True, size=5, mtime=time.time() + 50)]
        ok(sync_plan(deps, base)["base"] == [], "sync plan skips a current file")
        # sheet on synthetic images
        from PIL import Image
        for v in ("v1", "v2"):
            for t in ("agx", "vpxreinhard"):
                Image.new("RGB", (320, 200), (90, 90, 120)).save(os.path.join(td, f"{v}_lit_{t}.png"))
        m = dict(clip_pct=0.4, lin_gt1_pct=2.0, lin_mean=0.1)
        rep = dict(table="T", width=320, height=200, samples=8, device="x", run_id="r", world="w", apply=None, modes=["lit"],
                   views=[dict(slug="v1", name="V1"), dict(slug="v2", name="V2")],
                   images=[dict(view=v, mode="lit", tone=t, file=f"{v}_lit_{t}.png", metrics=m) for v in ("v1", "v2") for t in ("agx", "vpxreinhard")],
                   circle_px=[dict(view="v1", px=[100, 80], label="pt")])
        s = build_sheet(td, rep)
        ok(len(s) == 1 and os.path.getsize(s[0]) > 1000, "sheet builds")
    # render-pc reachability + idle GPU (read only)
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", HOST,
                        "blender --version | head -1; nvidia-smi --query-compute-apps=pid,process_name --format=csv,noheader | wc -l"],
                       capture_output=True, text=True)
    ok(r.returncode == 0 and "Blender" in r.stdout, f"render-pc reachable, {r.stdout.splitlines()[0] if r.stdout else r.stderr.strip()[:80]}")
    if r.returncode == 0:
        print("  info GPU compute apps running on render-pc:", r.stdout.splitlines()[-1].strip())
    if a.table:
        cfg, rc, p = mac_plan(a.table)
        ok(os.path.isfile(p["BLEND"]), f"live blend exists: {p['BLEND']}")
        print("  info render cfg:", json.dumps({k: rc[k] for k in ("camera_collection", "lamp_collections", "gi_collections")}))
    print("PASS" if not fails else f"FAIL ({len(fails)})")
    sys.exit(1 if fails else 0)


# ====================================================================================================================
# Blender side (render-pc). `blender --factory-startup -b copy.blend --python vlm_render.py -- --remote job.json --stage deps|render`
# ====================================================================================================================
def _mirror():
    return os.path.expanduser("~/" + MIRROR_NAME)


def conv_path(p, mac_base, mirror):
    """Mac absolute path -> render-pc mirror path, keeping the case as written. None = leave alone."""
    if p.startswith(mac_base + "/"):
        return mirror + "/" + p[len(mac_base) + 1:]
    if re.match(r"^/(Users|Volumes)/", p) and not p.startswith(mirror):
        return mirror + "/_ext" + p
    return None


def _id_colls(bpy):
    return (("image", bpy.data.images), ("font", bpy.data.fonts), ("sound", bpy.data.sounds), ("clip", bpy.data.movieclips))


def remap_paths(bpy, job):
    mirror, n, libs = _mirror(), 0, 0
    for lib in bpy.data.libraries:
        new = conv_path(lib.filepath, job["mac_base"], mirror)
        if new and new != lib.filepath:
            lib.filepath = new
            libs += 1
            if os.path.exists(new):
                try:
                    lib.reload()
                except Exception as e:                           # noqa: BLE001
                    print("[vlm_render] library reload failed:", lib.name, e, flush=True)
    for _, coll in _id_colls(bpy):
        for d in coll:
            if d.library or not d.filepath:
                continue
            new = conv_path(d.filepath, job["mac_base"], mirror)
            if new:
                d.filepath = new
                n += 1
    return n, libs


def collect_deps(bpy, job):
    mirror = _mirror()
    items, seen = [], set()
    entries = [(k, d) for k, coll in _id_colls(bpy) for d in coll] + [("library", d) for d in bpy.data.libraries]
    for kind, d in entries:
        if kind == "image" and (d.source not in ("FILE", "SEQUENCE", "MOVIE") or d.packed_file):
            continue
        if not d.filepath:
            continue
        if kind in ("font", "sound", "clip") and d.filepath.startswith("<builtin>"):
            continue
        absr = os.path.normpath(bpy.path.abspath(d.filepath, library=getattr(d, "library", None)))
        if absr in seen:
            continue
        seen.add(absr)
        if absr.startswith(mirror + "/_ext/"):
            mac = absr[len(mirror + "/_ext"):]
        elif absr.startswith(mirror + "/"):
            mac = job["mac_base"] + "/" + absr[len(mirror) + 1:]
        else:
            mac = None
        ex = os.path.isfile(absr)
        st = os.stat(absr) if ex else None
        items.append(dict(kind=kind, name=d.name, path=absr, mac=mac, exists=ex, size=st.st_size if st else 0, mtime=st.st_mtime if st else 0))
    return dict(items=items, missing=[i["path"] for i in items if not i["exists"]])


def setup_gpu(bpy, cpu=False):
    sc_names = []
    if cpu:
        return "CPU"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for typ in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = typ
            prefs.get_devices()
        except Exception:                                        # noqa: BLE001
            continue
        use = [d for d in prefs.devices if d.type != "CPU"]
        if use:
            for d in prefs.devices:
                d.use = d.type != "CPU"
            return typ + " " + ", ".join(sorted({d.name for d in use}))
    raise SystemExit("[vlm_render] REFUSED: no GPU device in Cycles on this host (pass --cpu to render on CPU)")


def layer_walk(lc):
    yield lc
    for c in lc.children:
        yield from layer_walk(c)


def is_excluded_name(name, extra):
    return name.startswith("REF") or name.endswith(".Reference") or name == "VPX.Import.Hidden" or name in extra


def configure_visibility(bpy, sc, job, mode, warnings):
    rc = job["render"]
    extra = set(rc.get("exclude_collections", []))
    include = set(rc["include_collections"]) | set(rc["lamp_collections"]) | set(rc["gi_collections"])
    vl = sc.view_layers[0]
    for lc in layer_walk(vl.layer_collection):
        if lc.name == "Scene Collection":
            continue
        if is_excluded_name(lc.name, extra):
            lc.exclude = True
        elif lc.name in include:
            lc.exclude = False
            lc.collection.hide_render = False
    lamps, gi, lit_on = set(), set(), set()
    for n in rc["lamp_collections"]:
        c = bpy.data.collections.get(n)
        if c:
            lamps.update(o for o in c.all_objects if o.type == "LIGHT")
            if n in rc.get("lit_collections", rc["lamp_collections"]):
                lit_on.update(o for o in c.all_objects if o.type == "LIGHT")
    for n in rc["gi_collections"]:
        c = bpy.data.collections.get(n)
        if c:
            gi.update(o for o in c.all_objects if o.type == "LIGHT")
    for o in gi:
        o.hide_render = False
    for o in lamps:
        o.hide_render = not (mode == "lit" and o in lit_on)
    wl = []
    wc = bpy.data.collections.get("World")
    if wc:
        wl = [o for o in wc.all_objects if o.type == "LIGHT"]
        if job["world_lights"] == "hide":
            for o in wl:
                o.hide_render = True
    return dict(lamps=len(lamps), lamps_on=len(lit_on) if mode == "lit" else 0, gi=len(gi), world_lights=[(o.name, round(o.data.energy, 2), o.hide_render) for o in wl])


def _bbox(bpy, objs):
    from mathutils import Vector
    import vlm_common
    lo, hi = Vector((1e9,) * 3), Vector((-1e9,) * 3)
    for o in objs:
        if o.type not in ("MESH", "CURVE", "SURFACE", "FONT", "META"):
            continue
        m = vlm_common.W(o)
        for c in o.bound_box:
            p = m @ Vector(c)
            lo = Vector((min(lo[i], p[i]) for i in range(3)))
            hi = Vector((max(hi[i], p[i]) for i in range(3)))
    return lo, hi


def resolve_views(bpy, sc, job, warnings):
    """-> list of dict(slug, name, cam, kind, [objs]). Closeup cameras are created in memory."""
    from mathutils import Vector
    rc = job["render"]
    cams_all = sorted((o for o in bpy.data.objects if o.type == "CAMERA"), key=lambda o: o.name)
    coll = bpy.data.collections.get(rc["camera_collection"])
    cams_coll = sorted((o for o in coll.all_objects if o.type == "CAMERA"), key=lambda o: o.name) if coll else []
    if not coll:
        warnings.append(f"camera collection {rc['camera_collection']!r} not found")
    views, scene_cam = [], sc.camera
    for tok in job["views"]:
        if tok == "all":
            for c in cams_coll:
                views.append(dict(slug=slug(c.name), name=c.name, cam=c, kind="camera"))
            continue
        if tok == "bake":
            views.append(dict(slug="bake_camera", name=f"bake camera ({scene_cam.name})", cam=scene_cam, kind="camera"))
            continue
        force_obj = tok.startswith("obj:")
        t = tok[4:] if force_obj else tok[4:] if tok.startswith("cam:") else tok
        hit = None
        if not force_obj:
            for pool in (cams_coll, cams_all):                   # ValueError (ambiguous token) propagates: say which view is meant
                n = match_camera([c.name for c in pool], t)
                if n:
                    hit = next(c for c in pool if c.name == n)
                    break
        if hit is not None:
            views.append(dict(slug=slug(hit.name), name=hit.name, cam=hit, kind="camera"))
            continue
        objs = [o for o in bpy.data.objects if o.name == t] or [o for o in bpy.data.objects if fnmatch.fnmatch(o.name.lower(), t.lower())]
        objs = [o for o in objs if o.type != "CAMERA"][:60]
        if not objs:
            raise SystemExit(f"[vlm_render] REFUSED: view {tok!r} matches no camera and no object")
        views.append(dict(slug="closeup_" + slug(t), name=f"close-up {t}", cam=None, kind="closeup", objs=objs))
    # build close-up cameras
    cu = job["closeup"]
    w, h = job["width"], round(job["width"] * job["aspect"][1] / job["aspect"][0])
    for v in views:
        if v["kind"] != "closeup":
            continue
        lo, hi = _bbox(bpy, v["objs"])
        if lo.x > hi.x:
            raise SystemExit(f"[vlm_render] REFUSED: close-up {v['name']}: no geometry")
        ctr, r = (lo + hi) / 2, max((hi - lo).length / 2, 0.005)
        cd = bpy.data.cameras.new("VR.Closeup")
        cd.sensor_width, cd.sensor_fit, cd.lens, cd.clip_start, cd.clip_end = 36.0, "AUTO", cu["lens"], 0.002, 50.0
        fov = 2 * math.atan((18.0 * min(1.0, h / w)) / cu["lens"])
        dist = r * cu["margin"] / math.sin(fov / 2)
        az, el = math.radians(cu["az"]), math.radians(cu["el"])
        d = Vector((math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el)))
        co = bpy.data.objects.new("VR.Closeup." + v["slug"], cd)
        sc.collection.objects.link(co)
        co.location = ctr + d * dist
        co.rotation_euler = (ctr - co.location).to_track_quat("-Z", "Y").to_euler()
        v["cam"] = co
        v["center_in"] = [round(ctr.x / IN, 2), round(-ctr.y / IN, 2), round(ctr.z / IN, 2)]
        v["objs"] = [o.name for o in v["objs"]]
    seen = set()
    for v in views:                                              # unique slugs
        s, k = v["slug"], 2
        while s in seen:
            s, k = f"{v['slug']}_{k}", k + 1
        v["slug"] = s
        seen.add(s)
    return views


def tone_and_metrics(bpy, sc, exr, stem, F, lut_path, exposure):
    import numpy as np
    im = bpy.data.images.load(exr)
    vs = sc.view_settings
    old = (vs.view_transform, vs.look, vs.exposure, vs.gamma)
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_depth = "8"
    vs.view_transform, vs.look, vs.exposure, vs.gamma = "AgX", "None", 0.0, 1.0
    im.save_render(stem + "_agx.png", scene=sc)
    vs.view_transform, vs.look, vs.exposure, vs.gamma = old
    w, h = im.size
    rgb = np.array(im.pixels[:], dtype=np.float32).reshape(h, w, 4)[::-1, :, :3]
    disp = F.srgb(F.vpx_reinhard(rgb, exposure))
    if lut_path:
        disp = F.lut(disp, lut_path)
    F._save_display(disp, stem + "_vpxreinhard.png")
    lum = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    mm = dict(clip_pct=float((disp.max(axis=2) >= 0.995).mean() * 100), lin_gt1_pct=float((lum > 1.0).mean() * 100),
              lin_gt4_pct=float((lum > 4.0).mean() * 100), lin_mean=float(lum.mean()), lin_p99=float(np.percentile(lum, 99)),
              black_pct=float((disp.max(axis=2) <= 0.02).mean() * 100))
    bpy.data.images.remove(im)
    return {k: round(v, 4) for k, v in mm.items()}


def remote_main():
    import bpy
    argv = sys.argv[sys.argv.index("--") + 1:]
    tb = argv[argv.index("--remote") + 1]
    stage = argv[argv.index("--stage") + 1]
    job = json.load(open(tb))
    scratch = os.path.dirname(os.path.abspath(tb))
    sys.path.insert(0, HERE)
    t0 = time.time()
    n, libs = remap_paths(bpy, job)
    print(f"[vlm_render] {stage}: {n} Mac paths -> {_mirror()}, {libs} libraries repointed", flush=True)
    if stage == "deps":
        d = collect_deps(bpy, job)
        json.dump(d, open(os.path.join(scratch, "deps.json"), "w"))
        print(f"[vlm_render] deps: {len(d['items'])} files, {len(d['missing'])} missing on this host", flush=True)
        return
    # ---- render stage
    import vlm_part_fidelity as F
    warnings = []
    sc = bpy.data.scenes["Scene"] if "Scene" in bpy.data.scenes else bpy.context.scene
    dev = setup_gpu(bpy, job["cpu"])
    out = os.path.join(scratch, "out")
    os.makedirs(out, exist_ok=True)
    ctx = dict(job=job, scene=sc, out=out)
    if job.get("apply"):
        ap = os.path.join(scratch, "apply", job["apply"])
        sys.path.insert(0, os.path.dirname(ap))
        print(f"[vlm_render] apply {ap} (in memory, never saved)", flush=True)
        exec(compile(open(ap).read(), ap, "exec"), {"__name__": "vlm_render_apply", "__file__": ap, "bpy": bpy, "CTX": ctx})
    miss = collect_deps(bpy, job)["missing"]
    if miss:
        warnings.append(f"{len(miss)} referenced files missing on render-pc after sync (render shows pink): {miss[:5]}")
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU" if job["cpu"] else "GPU"
    sc.cycles.samples = job["samples"]
    sc.render.film_transparent = False
    sc.render.resolution_percentage = 100
    W = job["width"]
    H = round(W * job["aspect"][1] / job["aspect"][0])
    sc.render.resolution_x, sc.render.resolution_y = W, H
    sc.render.pixel_aspect_x = sc.render.pixel_aspect_y = 1.0
    sc.render.image_settings.file_format = "OPEN_EXR"
    sc.render.image_settings.color_depth = "16"
    sc.render.image_settings.exr_codec = "ZIP"
    views = resolve_views(bpy, sc, job, warnings)
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector
    images, circle_px, vrep = [], [], []
    bg = sc.world.node_tree.nodes.get("Background") if sc.world and sc.world.node_tree else None
    world = f"{sc.world.name} {bg.inputs[1].default_value:.2f}" if bg else (sc.world.name if sc.world else None)
    lut = os.path.join(_mirror(), job["lut"]) if job.get("lut") else None
    t_render = 0.0
    lampinfo = None
    for mode in job["modes"]:
        lampinfo = configure_visibility(bpy, sc, job, mode, warnings)
        print(f"[vlm_render] mode {mode}: {lampinfo['lamps_on']} of {lampinfo['lamps']} lamp lights on, {lampinfo['gi']} GI on; "
              f"world lights {lampinfo['world_lights']}", flush=True)
        bpy.context.view_layer.update()
        for v in views:
            sc.camera = v["cam"]
            stem = os.path.join(out, f"{v['slug']}_{mode}")
            sc.render.filepath = stem + ".exr"
            sc.render.image_settings.file_format = "OPEN_EXR"
            sc.render.image_settings.color_depth = "16"
            t1 = time.time()
            bpy.ops.render.render(write_still=True, scene=sc.name)
            dt = time.time() - t1
            t_render += dt
            m = tone_and_metrics(bpy, sc, stem + ".exr", stem, F, lut, job["exposure"])
            print(f"[vlm_render] RENDER {v['slug']} {mode}: {dt:.1f} s  clip {m['clip_pct']:.2f}%  >1 {m['lin_gt1_pct']:.1f}%  mean {m['lin_mean']:.3f}", flush=True)
            for tone in ("agx", "vpxreinhard"):
                images.append(dict(view=v["slug"], mode=mode, tone=tone, file=f"{v['slug']}_{mode}_{tone}.png", metrics=m, seconds=round(dt, 1)))
            if not job["keep_exr"]:
                os.remove(stem + ".exr")
            if mode == job["modes"][0]:
                cam = v["cam"]
                for c in job["circles"]:
                    if c["view"] and c["view"].lower() not in v["slug"]:
                        continue
                    if c["kind"] == "pt":
                        x, y, z = c["xyz"]
                        co = Vector((x * IN, -y * IN, z * IN))
                    else:
                        objs = [o for o in bpy.data.objects if o.name == c["name"]] or [o for o in bpy.data.objects if fnmatch.fnmatch(o.name.lower(), c["name"].lower())]
                        if not objs:
                            warnings.append(f"circle: no object {c['name']!r}")
                            continue
                        lo, hi = _bbox(bpy, objs)
                        co = (lo + hi) / 2
                    p = world_to_camera_view(sc, cam, co)
                    if p.z <= 0 or not (0 <= p.x <= 1 and 0 <= p.y <= 1):
                        warnings.append(f"circle {c['label']!r} is outside view {v['slug']}")
                        continue
                    circle_px.append(dict(view=v["slug"], label=c["label"], px=[round(p.x * W, 1), round((1 - p.y) * H, 1)]))
        # per-view info
    for v in views:
        cam = v["cam"]
        t = cam.matrix_world.translation if cam.parent is None else cam.matrix_world.translation
        vrep.append(dict(slug=v["slug"], name=v["name"], kind=v["kind"], camera=cam.name, lens=cam.data.lens,
                         loc_in=[round(t.x / IN, 1), round(-t.y / IN, 1), round(t.z / IN, 1)], objs=v.get("objs"), center_in=v.get("center_in")))
    from datetime import datetime
    rep = dict(table=job["table"], run_id=os.path.basename(scratch), width=W, height=H, samples=job["samples"], device=dev, modes=job["modes"],
               views=vrep, images=images, circle_px=circle_px, warnings=warnings, world=world, apply=job.get("apply"),
               lamps=lampinfo, blender=bpy.app.version_string, render_s=round(t_render, 1), stage_s=round(time.time() - t0, 1),
               clamp_indirect=sc.cycles.sample_clamp_indirect, view_transform=sc.view_settings.view_transform,
               finished=datetime.now().isoformat(timespec="seconds"))
    json.dump(rep, open(os.path.join(out, "render_report.json"), "w"), indent=1)
    print(f"[vlm_render] DONE {len(images)} images, render {t_render:.1f} s, stage {time.time() - t0:.1f} s", flush=True)


def _in_blender():
    try:
        import bpy  # noqa: F401
        return True
    except ImportError:
        return False


if __name__ == "__main__":
    if "--remote" in sys.argv and _in_blender():
        remote_main()
    else:
        mac_main(sys.argv[1:])
