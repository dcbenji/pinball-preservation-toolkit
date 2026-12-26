#!/usr/bin/env python3
"""Isolated part fidelity test, VPX side: a throwaway dark table that shows ONE exported part from a fixed camera, and a screenshot of it.
Pairs with vlm_part_fidelity.py (Blender side). Method: recipes/vlm-bake/4-export-hookup.md "Isolated part fidelity test". Runs on the VPX host (render-pc).

  # 1. throwaway table stripped from a donor (the real table build: same tonemapper / exposure / emission / materials as the game),
  #    camera-mode desktop view from EYE through AT (VPX units, z up from the playfield), only the named lights kept (LM sync)
  vpx_fidelity_table.py make --donor REAL.vpx --out DIR/fid.vpx --eye X,Y,Z --at X,Y,Z --fov 26 --lights lPhone [--res 3840x2160]
       -> DIR/fid.vpx + DIR/fid.pov.json (camera for the Blender render) + DIR/fid.ini
  # 2. (Blender: vlm_part_fidelity.py build/bake exports INTO DIR/fid.vpx -> 'DIR/<blend> - VLM.vpx')
  # 3. a variant = the sidecar script + ini next to the exported table (no re-export):
  vpx_fidelity_table.py variant --vpx 'EXPORTED.vpx' [--bm on|off] [--lm on|off] [--lm-opacity 100] [--state 1.0]
                                [--tonemapper reinhard|agx|filmic|neutral] [--exposure 1.0]
  # 3b. a gamedata change needs a re-assembled copy (seconds): e.g. no colour-grade LUT
  vpx_fidelity_table.py gamedata --vpx 'EXPORTED.vpx' --set 'image_color_grade=' --out DIR/fid-nolut.vpx
  # 4. screenshot (refuses while the GPU has a compute app or a VPX runs; stops only the PID it started)
  vpx_fidelity_table.py grab --vpx 'EXPORTED.vpx' --out shot.png [--wait 15]
  # 5. numbers: VPX shot vs the Blender render's VPX-Reinhard view (blender_all_vpxreinhard.png); --center = a pixel to sample (e.g. a hot spot)
  vpx_fidelity_table.py compare shot.png blender_all_vpxreinhard.png [--center X,Y]
  Caveat: an LM-only view (--bm off) shows the LM's back faces (lightmaps draw with no culling; the BM's depth normally hides them).

Kept from the donor: gamedata (tonemapper, exposure, emission scales, env image, colour-grade LUT), materials (VLM.* in 10.8 MATR format), render probes.
Changed: desktop view = camera mode (exact pinhole, no layback/scale), playfield image none + black material, playfield reflections 0,
every game item removed except --lights (kept for the lightmap sync; the script hides their halos), images = the env image only,
script = a small init that shows the BM / LM arrays and sets the lights' state. Bloom off and AA as the donor's ini.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time

VPXTOOL = os.path.expanduser("~/.local/bin/vpxtool")
VPX_DIR = os.path.expanduser("~/Games/VPX")
TM = {"reinhard": 0, "agx": 1, "filmic": 2, "neutral": 3}
A = sys.argv[1:]


def opt(k, d=None):
    return A[A.index(k) + 1] if k in A else d


def vec(s):
    return [float(x) for x in s.split(",")]


def sh(*cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"failed: {' '.join(cmd)}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
    return r.stdout


SCRIPT = """Option Explicit
' ==== FIDELITY TEST TABLE (throwaway; tools/vlm/vpx_fidelity_table.py). Variants rewrite the FID_ constants in the sidecar .vbs ====
Const FID_SHOW_BM = True
Const FID_SHOW_LM = True
Const FID_LM_OPACITY = 100
Const FID_LIGHT_STATE = 1
Sub {name}_Init
    Dim p
    On Error Resume Next
    For Each p In BG_Bakemap : p.Visible = FID_SHOW_BM : Next
    For Each p In BG_Lightmap : p.Visible = FID_SHOW_LM : p.Opacity = FID_LM_OPACITY : Next
{lights}End Sub
"""


def pov(eye, at, fov, res, B, R):
    """Camera-mode view setup (ViewSetup::ComputeMVP, VLM_CAMERA): camera at (R/2 + ViewX, B + ViewY, ViewZ), looking at the playfield
    point (same x, B * (1 - LookAt/100), 0); vertical FOV; no yaw. `at` is any 3D point the view axis must pass through."""
    ex, ey, ez = eye
    ax, ay, az = at
    if abs(ax - ex) > 1e-6:
        print(f"note: camera mode has no yaw, the view axis passes x = {ex} (at.x {ax} ignored)")
    s = ez / (ez - az)                       # ray eye -> at, continued to z = 0
    ty = ey + (ay - ey) * s
    look = 100.0 * (1.0 - ty / B)
    return dict(eye_vpu=[ex, ey, ez], target_vpu=[ex, ty, 0.0], fov_deg=fov, res=res, aspect=res[0] / res[1],
                vpx=dict(bg_view_mode_desktop="camera", bg_rotation_desktop=0.0, bg_inclination_desktop=look, bg_layback_desktop=0.0,
                         bg_fov_desktop=fov, bg_offset_x_desktop=ex - 0.5 * R, bg_offset_y_desktop=ey - B, bg_offset_z_desktop=ez,
                         bg_scale_x_desktop=1.0, bg_scale_y_desktop=1.0, bg_scale_z_desktop=1.0,
                         bg_view_horizontal_offset_desktop=0.0, bg_view_vertical_offset_desktop=0.0))


def make():
    donor, out = os.path.abspath(opt("--donor")), os.path.abspath(opt("--out"))
    lights = [x for x in (opt("--lights", "") or "").split(",") if x]
    res = [int(x) for x in opt("--res", "3840x2160").split("x")]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="fidx_", dir=os.path.dirname(out))
    src, dst = os.path.join(tmp, "donor"), os.path.join(tmp, "fid")
    sh(VPXTOOL, "extract", "-f", "--no-media", "-o", src, donor)
    g = json.load(open(os.path.join(src, "gamedata.json")))
    assert g.get("left", 0) == 0 and g.get("top", 0) == 0, "camera math assumes left = top = 0"
    B, R = float(g["bottom"]), float(g["right"])
    P = pov(vec(opt("--eye")), vec(opt("--at")), float(opt("--fov", "26")), res, B, R)
    g.update(P["vpx"])
    g["image"] = ""
    g["playfield_material"] = "FID.Black"
    g["playfield_reflection_strength"] = 0.0
    os.makedirs(dst)
    for f in ("gamedata.json", "info.json", "version.txt", "renderprobes.json", "fonts.json"):
        if os.path.exists(os.path.join(src, f)):
            shutil.copy(os.path.join(src, f), dst)
    json.dump(g, open(os.path.join(dst, "gamedata.json"), "w"), indent=2)
    mats = json.load(open(os.path.join(src, "materials.json")))
    base = dict(next(m for m in mats if m["name"] == "VLM.Bake.Solid"))
    base.update(name="FID.Black", base_color="#000000", glossy_color="#000000", clearcoat_color="#000000", opacity_active=False)
    json.dump(mats + [base], open(os.path.join(dst, "materials.json"), "w"), indent=2)
    if os.path.exists(os.path.join(src, "materials-old.json")):
        shutil.copy(os.path.join(src, "materials-old.json"), dst)
    # game items: only the kept lights (their lightmaps sync to them; a missing light = the LM shows at its own Opacity)
    os.makedirs(os.path.join(dst, "gameitems"))
    gi = json.load(open(os.path.join(src, "gameitems.json")))
    keep = [e for e in gi if e["file_name"] in {f"Light.{n}.json" for n in lights}]
    assert len(keep) == len(lights), f"lights not in the donor: {set(lights) - {e['file_name'][6:-5] for e in keep}}"
    for e in keep:
        shutil.copy(os.path.join(src, "gameitems", e["file_name"]), os.path.join(dst, "gameitems"))
    json.dump(keep, open(os.path.join(dst, "gameitems.json"), "w"), indent=2)
    # images: only the env image and the colour-grade LUT (the LUT is part of the game's look: keep it)
    keep_im = {g.get("env_image") or "", g.get("image_color_grade") or ""} - {""}
    ims = [i for i in json.load(open(os.path.join(src, "images.json"))) if i["name"] in keep_im]
    if ims:
        sh(VPXTOOL, "extract", "-f", "-o", src, "--only", "images/*", donor)
        os.makedirs(os.path.join(dst, "images"))
        for f in os.listdir(os.path.join(src, "images")):
            if os.path.splitext(f)[0] in keep_im:
                shutil.copy(os.path.join(src, "images", f), os.path.join(dst, "images"))
    json.dump(ims, open(os.path.join(dst, "images.json"), "w"), indent=2)
    for f in ("sounds.json", "collections.json"):
        json.dump([], open(os.path.join(dst, f), "w"))
    lt = "".join(f"    {n}.State = FID_LIGHT_STATE : {n}.Visible = False\n" for n in lights)
    open(os.path.join(dst, "script.vbs"), "w").write(SCRIPT.format(name=g["name"], lights=lt))
    if os.path.exists(out):
        os.remove(out)
    sh(VPXTOOL, "assemble", dst, out)
    sh(VPXTOOL, "verify", out)
    # ini: the donor's [Player] section (bloom off, AA), plugins off
    ini = os.path.splitext(donor)[0] + ".ini"
    player = []
    if os.path.exists(ini):
        sec = None
        for line in open(ini):
            s_ = line.strip()
            if s_.startswith("["):
                sec = s_
            elif sec == "[Player]" and s_ and not s_.startswith("Screen"):
                player.append(s_)
    P["ini_player"] = player or ["ForceBloomOff = 1"]
    P["donor"] = donor
    json.dump(P, open(os.path.splitext(out)[0] + ".pov.json", "w"), indent=1)
    shutil.rmtree(tmp)
    print(f"made {out} ({os.path.getsize(out) / 1e6:.1f} MB): lights {lights}, camera eye {P['eye_vpu']} target {[round(x, 1) for x in P['target_vpu']]} "
          f"fov {P['fov_deg']} LookAt {P['vpx']['bg_inclination_desktop']:.2f}; pov -> {os.path.splitext(out)[0]}.pov.json")


def variant():
    vpx = os.path.abspath(opt("--vpx"))
    stem = os.path.splitext(vpx)[0]
    pj = [p for p in (stem + ".pov.json", os.path.join(os.path.dirname(vpx), "fid.pov.json")) if os.path.exists(p)]
    P = json.load(open(pj[0])) if pj else {"ini_player": ["ForceBloomOff = 1"]}
    tmp = stem + ".embedded.vbs"
    if not os.path.exists(tmp):
        if os.path.exists(stem + ".vbs"):
            os.remove(stem + ".vbs")
        sh(VPXTOOL, "extractvbs", vpx)                       # writes <stem>.vbs
        os.replace(stem + ".vbs", tmp)
    code = open(tmp).read()
    sub = {"FID_SHOW_BM": "True" if opt("--bm", "on") == "on" else "False", "FID_SHOW_LM": "True" if opt("--lm", "on") == "on" else "False",
           "FID_LM_OPACITY": opt("--lm-opacity", "100"), "FID_LIGHT_STATE": opt("--state", "1")}
    out = []
    for line in code.splitlines():
        for k, v in sub.items():
            if line.startswith(f"Const {k} = "):
                line = f"Const {k} = {v}"
        out.append(line)
    open(stem + ".vbs", "w").write("\n".join(out) + "\n")
    ini = ["[Player]"] + P["ini_player"] + ["", "[Plugin.ScoreView]", "Enable = 0", "[Plugin.Serum]", "Enable = 0",
                                            "[Plugin.B2SLegacy]", "Enable = 0", "[Backglass]", "BackglassOutput = 0", "", "[TableOverride]"]
    if opt("--tonemapper"):
        ini.append(f"ToneMapper = {TM[opt('--tonemapper')]}")
    if opt("--exposure"):
        ini.append(f"Exposure = {float(opt('--exposure'))}")
    open(stem + ".ini", "w").write("\n".join(ini) + "\n")
    print(f"variant {sub} tonemapper {opt('--tonemapper', 'table')} exposure {opt('--exposure', 'table')} -> {stem}.vbs / .ini")


def gamedata():
    """A copy of an exported table with gamedata keys changed (e.g. image_color_grade= to drop the LUT): extract, edit, assemble."""
    vpx, out = os.path.abspath(opt("--vpx")), os.path.abspath(opt("--out"))
    tmp = tempfile.mkdtemp(prefix="fidg_", dir=os.path.dirname(out))
    sh(VPXTOOL, "extract", "-f", "-o", tmp, vpx)
    g = json.load(open(os.path.join(tmp, "gamedata.json")))
    for kv in opt("--set").split(";"):
        k, v = kv.split("=", 1)
        try:
            g[k] = json.loads(v)
        except ValueError:
            g[k] = v
    json.dump(g, open(os.path.join(tmp, "gamedata.json"), "w"), indent=2)
    if os.path.exists(out):
        os.remove(out)
    sh(VPXTOOL, "assemble", tmp, out)
    shutil.rmtree(tmp)
    stem = os.path.splitext(vpx)[0]
    if os.path.exists(stem + ".pov.json"):
        shutil.copy(stem + ".pov.json", os.path.splitext(out)[0] + ".pov.json")
    print(f"gamedata {opt('--set')} -> {out} (run `variant --vpx` on it for its sidecar script + ini)")


def compare():
    """VPX screenshot vs a Blender view (same camera, same size): mean / p95 |difference| (8-bit levels) over the part's pixels, the
    silhouette mismatch (alignment check), and with --center X,Y the mean colour of a disc r<60 px and a ring 100-220 px for each image."""
    import numpy as np
    from PIL import Image
    a_, b_ = A[1], A[2]
    ld = lambda p: np.asarray(Image.open(p).convert("RGB")).astype(float)
    X, Y = ld(a_), ld(b_)
    m = (X.max(-1) > 12) | (Y.max(-1) > 12)
    d = np.abs(X - Y)[m]
    sil = ((X.max(-1) > 12) ^ (Y.max(-1) > 12)).sum() / max(m.sum(), 1)
    print(f"mean|d| RGB {np.round(d.mean(0), 1)}  p95 {np.round(np.percentile(d, 95, axis=0))}  silhouette mismatch {100 * sil:.2f}%  "
          f"mean {np.round(X[m].mean(0))} vs {np.round(Y[m].mean(0))}")
    if opt("--center"):
        cx, cy = vec(opt("--center"))
        yy, xx = np.mgrid[0:X.shape[0], 0:X.shape[1]]
        rr = np.hypot(xx - cx, yy - cy)
        for nm, im in ((a_, X), (b_, Y)):
            print(f"  {os.path.basename(nm):36s} disc {np.round(im[rr < 60].mean(0)).astype(int)}  ring {np.round(im[(rr > 100) & (rr < 220)].mean(0)).astype(int)}")


def grab():
    vpx = os.path.abspath(opt("--vpx"))
    out = os.path.abspath(opt("--out"))
    busy = subprocess.run(["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()
    vp = subprocess.run(["pgrep", "-a", "-x", "VPinballX_BGFX"], capture_output=True, text=True).stdout.strip()
    if busy or vp:
        sys.exit(f"render-pc busy, not starting (GPU apps: {busy or '-'}; VPX: {vp or '-'})")
    log = os.path.splitext(out)[0] + ".log"
    with open(log, "w") as lf:
        p = subprocess.Popen(["./VPinballX_BGFX", "-play", vpx], cwd=VPX_DIR, env=dict(os.environ, DISPLAY=":0"), stdout=lf, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        time.sleep(float(opt("--wait", "15")))
        if p.poll() is not None:
            sys.exit(f"VPX exited early ({p.returncode}), log {log}")
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "x11grab", "-video_size", opt("--screen", "3840x2160"), "-i", ":0",
                        "-frames:v", "1", out], env=dict(os.environ, DISPLAY=":0"), check=True)
    finally:
        p.terminate()                                        # our exact PID only
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
    errs = [l_ for l_ in open(log, errors="replace") if "OnScriptError" in l_ or "ERROR" in l_]
    print(f"grabbed {out}; VPX pid {p.pid} stopped; script/log errors: {len(errs)}" + ("".join("\n  " + e.strip()[:200] for e in errs[:5])))


if __name__ == "__main__":
    cmd = A[0] if A else ""
    {"make": make, "variant": variant, "gamedata": gamedata, "grab": grab, "compare": compare}.get(cmd, lambda: sys.exit(__doc__))()
