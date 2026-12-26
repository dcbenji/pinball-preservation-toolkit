"""Isolated part fidelity test, Blender side: bake ONE part under ONE lighting state, and render the same scene with Cycles from the camera
the throwaway VPX table uses, so VPX's screenshot and Blender's render can be compared pixel for pixel. Pairs with vpx_fidelity_table.py.
Method + timings: recipes/vlm-bake/4-export-hookup.md "Isolated part fidelity test". Run on the render host, on a COPY of the table's VLM blend
(put the copy next to the live blend's mirror so relative texture paths resolve). Never run on the live file: `build` refuses it.

  B="blender -b"; T=<this folder>
  # 1. strip the copy to the parts + the lights of one scenario (+ a uniform grey world for the base pass), set the table, save as OUT
  $B COPY.blend --python $T/vlm_part_fidelity.py -- build --parts RPFA_Phone --scenario I-lPhone --table DIR/fid.vpx --out FID.blend
         [--world 0.5:0.05 (grey:strength)] [--height 2048 --tex 2048 --spp 256] [--sizes bake_sizes.json] [--live PATH (refuse this file)]
  # 2. Cycles renders from the VPX camera (DIR/fid.pov.json): all = world + lights, base = world only (what the BM holds),
  #    lm = lights only, world black (what the LM holds); linear EXR + AgX / Standard / VPX-Reinhard PNGs
  $B FID.blend --python $T/vlm_part_fidelity.py -- render --pov DIR/fid.pov.json --out OUTDIR [--spp 512] [--modes all,base,lm] [--scale 0.5]
         [--lut LUT.png (only if the table's colour grade is not identity)]
  # 3. VLM bake + export into the table, step by step (groups, render, meshes, nestmaps, export; patches from vlm_patch, no pair skips),
  #    then the results (hdr_range > 1 = EXR page). The export lands next to the blend as '<table stem> - VLM.vpx': move it to DIR.
  #    Re-bake after a material change = a fresh `build` (the render cache is keyed by file name: never re-bake into an old Bakes folder).
  $B FID.blend --python $T/vlm_part_fidelity.py -- bake
  # 4. tonemap a linear EXR (a render or a bake) the way VPX shows it: Reinhard (VPX 10.8 luminance Reinhard, burn 0.25) + sRGB
  $B -b --python $T/vlm_part_fidelity.py -- tonemap IN.exr OUT.png [--exposure 1.0] [--lut LUT.png]
"""
import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def opt(k, d=None):
    return A[A.index(k) + 1] if k in A else d


def log(*m):
    print("[fid]", *m, flush=True)


def W(o):
    """World matrix without the depsgraph (headless: objects in excluded collections have a zero matrix_world)."""
    return (W(o.parent) @ o.matrix_parent_inverse @ o.matrix_basis) if o.parent else o.matrix_basis.copy()


def _addon():
    import addon_utils
    addon_utils.enable("vpx_lightmapper", default_set=True)
    sc = bpy.data.scenes["Scene"]
    try:
        bpy.context.window.scene = sc
    except Exception:                                   # noqa: BLE001
        pass
    return sc


# ---------------------------------------------------------------------------------------------------------------------------------
def build():
    sc = _addon()
    from vpx_lightmapper import vlm_utils
    D = bpy.data
    live = opt("--live")
    assert not (live and os.path.samefile(bpy.data.filepath, live)), "refusing to work on the live file"
    out = os.path.abspath(opt("--out"))
    assert os.path.abspath(bpy.data.filepath) != out
    bake, lights = D.collections["VLM.Bake"], D.collections["VLM.Lights"]
    parts = [D.objects[n] for n in opt("--parts").split(",")]
    for o in parts:
        assert o.name in bake.all_objects, f"{o.name} is not in VLM.Bake"
    scen = {s[0]: s for s in vlm_utils.get_lightings(bpy.context)}
    name = opt("--scenario")
    assert name in scen, f"scenario {name!r} not in {sorted(scen)[:20]}..."
    keep_lights = set(scen[name][3] or [])
    masks = {o.vlmSettings.bake_mask for o in parts if o.vlmSettings.bake_mask is not None}
    keep = set(parts) | keep_lights | masks
    mw = {o.name: W(o) for o in keep}
    for o in keep:                                      # deleting a parent moves its children: unparent, keep the world transform
        if o.parent is not None:
            o.parent = None
            o.matrix_parent_inverse = Matrix.Identity(4)
            o.matrix_basis = mw[o.name]
    dele = [o for o in D.objects if o not in keep and o.type != "CAMERA"]
    D.batch_remove(dele)
    moved = [n for n, m in mw.items() if (W(D.objects[n]).translation - m.translation).length > 1e-6]
    assert not moved, f"objects moved by the strip: {moved}"
    for parent in (bake, lights):                       # empty collections out of the bake (a solid World collection stays: the base pass)
        for c in list(parent.children):
            if len(c.all_objects) == 0 and not (parent is lights and c.vlmSettings.light_mode == "solid"):
                parent.children.unlink(c)
    g, s = (float(x) for x in opt("--world", "0.5:0.05").split(":"))
    w = D.worlds.new("FID Grey")
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background") or w.node_tree.nodes.new("ShaderNodeBackground")
    bg.inputs[0].default_value = (g, g, g, 1.0)
    bg.inputs[1].default_value = s
    sc.world = w
    for c in lights.children:
        if c.vlmSettings.light_mode == "solid":
            c.vlmSettings.world = w
    v = sc.vlmSettings
    v.table_file = os.path.abspath(opt("--table"))
    v.render_height = int(opt("--height", "2048"))
    v.tex_size = opt("--tex", "2048")
    sc.cycles.samples = int(opt("--spp", "256"))
    if opt("--sizes"):
        import vlm_bake_sizes as S
        S.real_sizes(apply=True, cfg_path=opt("--sizes"), log=log)
    for _ in range(3):
        D.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    info = dict(parts={o.name: [o.vlmSettings.use_bake, o.vlmSettings.bake_width, o.vlmSettings.bake_height] for o in parts},
                lights={l.name: [l.data.type, round(l.data.energy, 4), [round(c, 3) for c in l.data.color]] for l in keep_lights},
                scenarios=[(s_[0], [l.name for l in (s_[3] or [])]) for s_ in vlm_utils.get_lightings(bpy.context)],
                world=[g, s], table=v.table_file, height=v.render_height, tex=v.tex_size, spp=sc.cycles.samples,
                view_transform=sc.view_settings.view_transform, deleted=len(dele))
    log("build", json.dumps(info))
    bpy.ops.wm.save_as_mainfile(filepath=out)
    log(f"saved {out}")


# ---------------------------------------------------------------------------------------------------------------------------------
def vpx_camera(sc, P, scale=1.0):
    """A Blender camera identical to the VPX camera-mode view in pov.json (pinhole, vertical FOV, no yaw; VPX y -> Blender -y)."""
    from vpx_lightmapper import vlm_utils
    gs = vlm_utils.get_global_scale(bpy.context)
    E = Vector((P["eye_vpu"][0], -P["eye_vpu"][1], P["eye_vpu"][2])) * gs
    T = Vector((P["target_vpu"][0], -P["target_vpu"][1], P["target_vpu"][2])) * gs
    f = (T - E).normalized()
    up = Vector((0, 0, 1))
    right = f.cross(up).normalized()
    up = right.cross(f).normalized()
    R = Matrix((right, up, -f)).transposed()           # camera axes: x right, y up, looks down -z
    cam = bpy.data.cameras.new("FID.Cam")
    cam.sensor_fit = "VERTICAL"
    cam.angle_y = math.radians(P["fov_deg"])
    cam.clip_start, cam.clip_end = 0.001, 100.0
    co = bpy.data.objects.new("FID.Cam", cam)
    sc.collection.objects.link(co)
    co.matrix_world = Matrix.Translation(E) @ R.to_4x4()
    sc.camera = co
    sc.render.resolution_x, sc.render.resolution_y = int(P["res"][0] * scale), int(P["res"][1] * scale)
    sc.render.resolution_percentage = 100
    sc.render.pixel_aspect_x = sc.render.pixel_aspect_y = 1.0
    return co


def render():
    sc = _addon()
    D = bpy.data
    P = json.load(open(opt("--pov")))
    outd = os.path.abspath(opt("--out"))
    os.makedirs(outd, exist_ok=True)
    vpx_camera(sc, P, float(opt("--scale", "1.0")))
    if "VLM.Result" in D.collections:                   # a baked file: never render the result meshes
        for o in D.collections["VLM.Result"].all_objects:
            o.hide_render = True
    sc.render.engine = "CYCLES"
    sc.cycles.device = "GPU"
    sc.cycles.samples = int(opt("--spp", "512"))
    sc.cycles.use_denoising = True
    sc.render.film_transparent = False
    try:                                                # VPX shows the black playfield behind the part: the world lights, is not seen
        sc.world.visibility.camera = False
    except AttributeError:
        sc.world.cycles_visibility.camera = False
    lights = [o for o in D.collections["VLM.Lights"].all_objects if o.type == "LIGHT"]
    energy = {o.name: o.data.energy for o in lights}
    w = sc.world
    bg = w.node_tree.nodes["Background"]
    s0 = bg.inputs[1].default_value
    # everything outside the bake (parked refs, helpers) off; the kept parts + lights are all that is left after `build`
    for o in D.objects:
        if o.type == "MESH" and o.name not in D.collections["VLM.Bake"].all_objects and not o.name.startswith("FID."):
            o.hide_render = True
    for mode in opt("--modes", "all,base,lm").split(","):
        sc.render.image_settings.file_format = "OPEN_EXR"          # (views() switches it to PNG)
        sc.render.image_settings.color_depth = "32"
        sc.render.image_settings.exr_codec = "ZIP"
        for o in lights:
            o.data.energy = energy[o.name] if mode in ("all", "lm") else 0.0
        bg.inputs[1].default_value = s0 if mode in ("all", "base") else 0.0
        p = os.path.join(outd, f"blender_{mode}.exr")
        sc.render.filepath = p
        bpy.ops.render.render(write_still=True)
        log(f"render {mode} -> {p}")
        views(p, opt("--lut"))
    bg.inputs[1].default_value = s0


# ---------------------------------------------------------------------------------------------------------------------------------
REC709_Y_VPX = np.array([0.176204, 0.812985, 0.0108109])     # VPX 10.8 fs_pp_tonemap.sc ReinhardToneMap (sic: CIE RGB Y row)


def vpx_reinhard(rgb, exposure=1.0):
    """VPX 10.8 'Reinhard': c * (1 + 0.25 L) / (1 + L), L = luminance of c (one scale for all 3 channels: hue kept, R clips first), then
    saturate. Returns display-linear values (sRGB encode follows)."""
    c = rgb * exposure
    L = np.minimum(c @ REC709_Y_VPX, 1000.0)[..., None]
    return np.clip(c * (L * 0.25 + 1.0) / (L + 1.0), 0.0, 1.0)


def srgb(x):
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(np.maximum(x, 1e-12), 1 / 2.4) - 0.055)


def lut(rgb_srgb, path):
    """VPX colour grade (FBColorGrade): a 256x16 strip LUT (16 blue slices of 16x16 red x green), sampled on the sRGB-encoded value."""
    im = bpy.data.images.load(path)
    im.colorspace_settings.name = "Non-Color"           # VPX samples the LUT raw (SetTexture linear, bilinear, clamp)
    w, h = im.size
    a = np.array(im.pixels[:]).reshape(h, w, 4)[::-1, :, :3]   # row 0 = the PNG's top row (texture v = 0)
    n = h                                               # 16
    r, g, b = (rgb_srgb[..., i] * (n - 1) for i in range(3))
    b0 = np.floor(b).astype(int).clip(0, n - 1)
    b1 = (b0 + 1).clip(0, n - 1)
    fb = (b - b0)[..., None]

    def samp(bi):
        x = bi * n + r
        x0 = np.floor(x).astype(int).clip(0, w - 1)
        x1 = (x0 + 1).clip(0, w - 1)
        y0 = np.floor(g).astype(int).clip(0, h - 1)
        y1 = (y0 + 1).clip(0, h - 1)
        fx, fy = (x - x0)[..., None], (g - y0)[..., None]
        return (a[y0, x0] * (1 - fx) * (1 - fy) + a[y0, x1] * fx * (1 - fy) + a[y1, x0] * (1 - fx) * fy + a[y1, x1] * fx * fy)
    return samp(b0) * (1 - fb) + samp(b1) * fb


def _save_display(arr_srgb, path):
    """Write display-referred (already encoded) RGB as an 8-bit PNG, untouched by colour management."""
    h, w = arr_srgb.shape[:2]
    im = bpy.data.images.new(os.path.basename(path), w, h, alpha=False, float_buffer=True)
    im.colorspace_settings.name = "Non-Color"
    px = np.ones((h, w, 4), dtype=np.float32)
    px[..., :3] = arr_srgb[::-1]
    im.pixels.foreach_set(px.ravel())
    im.filepath_raw = path
    im.file_format = "PNG"
    im.save()
    bpy.data.images.remove(im)


def views(exr, lut_path=None, exposure=1.0):
    """PNG views of one linear EXR: Blender AgX + Standard (scene colour management), and VPX Reinhard (+ LUT if given)."""
    sc = bpy.data.scenes["Scene"] if "Scene" in bpy.data.scenes else bpy.context.scene
    im = bpy.data.images.load(exr)
    stem = os.path.splitext(exr)[0]
    vs = sc.view_settings
    old = (vs.view_transform, vs.look, vs.exposure, vs.gamma)
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_depth = "8"
    for vt in ("AgX", "Standard"):
        vs.view_transform, vs.look, vs.exposure, vs.gamma = vt, "None", 0.0, 1.0
        im.save_render(f"{stem}_{vt.lower()}.png", scene=sc)
    vs.view_transform, vs.look, vs.exposure, vs.gamma = old
    w, h = im.size
    rgb = np.array(im.pixels[:], dtype=np.float32).reshape(h, w, 4)[::-1, :, :3]
    out = srgb(vpx_reinhard(rgb, exposure))
    if lut_path:
        out = lut(out, lut_path)
    _save_display(out, f"{stem}_vpxreinhard.png")
    log(f"views {stem}_[agx|standard|vpxreinhard].png")
    bpy.data.images.remove(im)


# ---------------------------------------------------------------------------------------------------------------------------------
def bake():
    sc = _addon()
    import time
    import vlm_patch as VP
    log("patches", VP.apply(aoi_area=False, insert_reach=False, influence_first_on=False, log=log))
    sc.cycles.device = "GPU"
    bpy.ops.wm.save_mainfile()
    # step by step (the batch operator refuses a scene with 0 render groups, e.g. a single use_bake part)
    for label, fn in (("groups", bpy.ops.vlm.compute_render_groups_operator), ("render", bpy.ops.vlm.render_all_groups_operator),
                      ("meshes", bpy.ops.vlm.create_bake_meshes_operator), ("nestmaps", bpy.ops.vlm.render_nestmaps_operator),
                      ("export", bpy.ops.vlm.export_vpx_operator)):
        t0 = time.time()
        r = fn()
        log(f"{label} -> {r} in {time.time() - t0:.0f} s")
        if "FINISHED" not in str(r):
            sys.exit(f"step {label} did not finish")
        bpy.ops.wm.save_mainfile()
    res = list(bpy.data.collections["VLM.Result"].all_objects)
    rep = []
    for o in res:
        s = o.vlmSettings
        rep.append(dict(name=o.name, lightmap=s.is_lightmap, hdr_range=round(s.bake_hdr_range, 4), nestmap=s.bake_nestmap,
                        tris=sum(len(p.vertices) - 2 for p in o.data.polygons) if o.type == "MESH" else 0))
    log("results", json.dumps(rep))


if __name__ == "__main__":
    cmd = A[0] if A else ""
    if cmd == "tonemap":
        _addon() if "Scene" in bpy.data.scenes else None
        im = bpy.data.images.load(os.path.abspath(A[1]))
        w, h = im.size
        rgb = np.array(im.pixels[:], dtype=np.float32).reshape(h, w, 4)[::-1, :, :3]
        o_ = srgb(vpx_reinhard(rgb, float(opt("--exposure", "1.0"))))
        if opt("--lut"):
            o_ = lut(o_, opt("--lut"))
        _save_display(o_, os.path.abspath(A[2]))
    else:
        {"build": build, "render": render, "bake": bake}.get(cmd, lambda: sys.exit(__doc__))()
