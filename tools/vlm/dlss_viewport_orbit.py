# DLSS viewport orbit capture (experiment, 2026-11-13). Never saves the blend.
# Steps a camera along an arc around the table in a Rendered viewport and grabs
# one screenshot per step, once per value in WAITS (seconds allowed per frame).
# Launch from the Blender folder (see recipes/beauty-renders.md):
#   cd /usr/local/blender-5.3.0-linux-x64 && DISPLAY=:0 blender -p 1920 0 1280 720 <blend> --python this.py
# Env: TAG, SPP, FRAMES, WAITS (csv), A0/A1 (degrees, 0 = player end), RADIUS/HEIGHT
#      (table lengths), LENS, DN, HIDE, FIRST (settle seconds before each pass).
import bpy, time, os, math
from mathutils import Vector

E = os.environ.get
TAG = E("TAG", "orbit")
OUT = os.path.expanduser("~/blender-render/dlss_test/vid/" + TAG)
SPP = int(E("SPP", "64"))
FRAMES = int(E("FRAMES", "120"))
WAITS = [float(x) for x in E("WAITS", "0.15,0.4,1.0").split(",")]
A0, A1 = float(E("A0", "-50")), float(E("A1", "50"))
RADIUS, HEIGHT, LENS = float(E("RADIUS", "1.05")), float(E("HEIGHT", "0.62")), float(E("LENS", "35"))
DN, FIRST = E("DN", "DLSS"), float(E("FIRST", "12"))
# TARGET: orbit centre as x,y,z offsets from the table centre, in table lengths.
TARGET = [float(x) for x in E("TARGET", "0,0,0").split(",")]
# FSTOP > 0 switches to a temporary camera object with depth of field focused on the
# target (viewport DOF only exists in camera view). The camera is never saved.
FSTOP = float(E("FSTOP", "0"))
os.makedirs(OUT, exist_ok=True)
log = open(os.path.join(OUT, "log.txt"), "w")


def L(*a):
    log.write(" ".join(str(x) for x in a) + "\n")
    log.flush()


st = {"step": 0, "pass": 0, "f": 0, "t": 0.0}


def ctx():
    win = bpy.context.window_manager.windows[0]
    area = max((a for a in win.screen.areas if a.type == "VIEW_3D"), key=lambda a: a.width * a.height)
    region = [r for r in area.regions if r.type == "WINDOW"][0]
    return win, area, region


def table():
    mn = Vector((1e9,) * 3)
    mx = Vector((-1e9,) * 3)
    for o in bpy.data.collections["Playfield"].all_objects:
        if o.type != "MESH":
            continue
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            for i in range(3):
                mn[i] = min(mn[i], w[i])
                mx[i] = max(mx[i], w[i])
    return (mn + mx) / 2, mx.y - mn.y


def setview(i):
    win, area, region = ctx()
    sp = area.spaces.active
    rv = sp.region_3d
    c, ln = st["table"]
    c = c + Vector(TARGET) * ln
    a = math.radians(A0 + (A1 - A0) * i / max(1, FRAMES - 1))
    eye = c + Vector((RADIUS * math.sin(a), -RADIUS * math.cos(a), HEIGHT)) * ln
    if FSTOP > 0:
        cam = st["cam"]
        cam.location = eye
        cam.rotation_euler = (eye - c).to_track_quat("Z", "Y").to_euler()
        cam.data.dof.focus_distance = (eye - c).length
        if rv.view_perspective != "CAMERA":
            rv.view_perspective = "CAMERA"
            rv.view_camera_zoom = 29.29  # camera frame exactly fills the region
            rv.view_camera_offset = (0.0, 0.0)
        return
    rv.view_perspective = "PERSP"
    sp.lens = LENS
    sp.clip_start, sp.clip_end = 0.01, 1000
    rv.view_location = c
    rv.view_rotation = (eye - c).to_track_quat("Z", "Y")
    rv.view_distance = (eye - c).length


def grab(path):
    win, area, region = ctx()
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.screen.screenshot(filepath=path)


def passdir():
    d = os.path.join(OUT, "w%04d" % round(WAITS[st["pass"]] * 1000))
    os.makedirs(d, exist_ok=True)
    return d


def tick():
    try:
        s = st["step"]
        if s == 0:
            win, area, region = ctx()
            sc = bpy.context.scene
            pr = bpy.context.preferences.addons["cycles"].preferences
            pr.compute_device_type = "OPTIX"
            pr.get_devices()
            for d in pr.devices:
                d.use = (d.type == "OPTIX")
            c = sc.cycles
            c.device = "GPU"
            c.preview_samples = SPP
            c.use_preview_denoising = True
            c.preview_denoiser = DN
            if DN == "DLSS":
                c.preview_denoising_upscale_quality = E("UP", "NONE")
            sc.render.film_transparent = False
            c.preview_denoising_start_sample = 1
            sc.render.preview_pixel_size = "1"
            for cn in E("HIDE", "F").split(","):
                if cn in bpy.data.collections:
                    bpy.data.collections[cn].hide_viewport = True
            sp = area.spaces.active
            sp.overlay.show_overlays = False
            sp.show_gizmo = False
            sp.show_region_header = False
            sp.show_region_toolbar = False
            sp.show_region_ui = False
            if hasattr(sp, "show_region_tool_header"):
                sp.show_region_tool_header = False
            with bpy.context.temp_override(window=win, area=area, region=region):
                bpy.ops.screen.screen_full_area(use_hide_panels=True)
            st["table"] = table()
            if FSTOP > 0:
                win, area, region = ctx()
                cd = bpy.data.cameras.new("DLSS_orbit_cam")
                cd.lens = LENS
                cd.clip_start, cd.clip_end = 0.005, 1000
                cd.dof.use_dof = True
                cd.dof.aperture_fstop = FSTOP
                cam = bpy.data.objects.new("DLSS_orbit_cam", cd)
                sc.collection.objects.link(cam)
                sc.camera = cam
                sc.render.resolution_x, sc.render.resolution_y = region.width, region.height
                sc.render.resolution_percentage = 100
                st["cam"] = cam
            st["step"] = 1
            return 1.0
        if s == 1:  # start a pass: go to frame 0 and let it settle
            setview(0)
            win, area, region = ctx()
            area.spaces.active.shading.type = "RENDERED"
            L("pass", WAITS[st["pass"]], "region", region.width, region.height, DN, SPP)
            st["f"] = 0
            st["step"] = 2
            return FIRST
        if s == 2:  # grab the current frame, move to the next
            if st["f"] == 0:
                st["t"] = time.time()
            grab(os.path.join(passdir(), "f_%04d.png" % st["f"]))
            st["f"] += 1
            if st["f"] >= FRAMES:
                L("done pass", WAITS[st["pass"]], "frames", FRAMES, "seconds", round(time.time() - st["t"], 1))
                st["pass"] += 1
                st["step"] = 1 if st["pass"] < len(WAITS) else 3
                if st["step"] == 1:
                    FIRST_NEXT = 4.0
                    setview(0)
                    st["f"] = 0
                    st["step"] = 2
                    return FIRST_NEXT
                return 0.2
            setview(st["f"])
            return WAITS[st["pass"]]
        if s == 3:
            L("all done")
            log.close()
            bpy.ops.wm.quit_blender()
            return None
    except Exception:
        import traceback
        L("ERR", traceback.format_exc())
        log.close()
        bpy.ops.wm.quit_blender()
        return None


bpy.app.timers.register(tick, first_interval=3.0)
