"""Side-by-side gate + material diff for the brushed-steel look kit.

Two halves in one file: the DRIVER runs in the venv (`~/.venvs/ta-plastics/bin/python`, needs PIL) and starts headless Blender for the renders; the
RENDER half runs inside Blender (`Blender -b <blend> --python bs_compare.py -- render-kit|render-target|dump ...`).

  bs_compare.py gate [--out gate.jpg] [--target part.blend --objects A,B [--camera CAM] [--aim x,y,z] [--no-macro] [--ev -1.0] [--lens 20] [--dist 1.2] [--uv-layer NAME]]
                     [--hdri path] [--spp 192] [--workdir DIR]
      THE GATE for a table (before any tuning): the KIT's own template strips and the TARGET object's patch under the same HDRI, the same Cycles settings and the
      same PINNED exposure (macro EV -1.0, ramp-distance EV -2.3; nothing auto-keys), one JPEG for a human to look at (and for the owner).
        row 1  MACRO   [owner photo b16 (a real ball guide)] [kit: right wall of the 7 in template channel, oblique like b16] [target patch: the nearest face of
                       --objects to --aim (default: the middle of their bounding box), seen along its own UV U from 1.2 in out, 20 mm]
        row 2  RAMP    [kit: the template channel seen from low inside, along it]  [target: --camera CAM (an existing camera of the target blend; its EV is --ev, default -2.3)]
      Without --target only the kit's own frames are rendered (the self-check of the kit). The target blend is opened, overridden in memory (world, exposure,
      table lights off) and NEVER saved.
      Cycles on a tiny patch (192 spp, denoised, Metal GPU on this Mac). REFUSES to run on battery (`pmset -g batt`). Full frames (a whole ramp, a bake
      camera) go to render-pc (Norms in SKILL.md): there run the Blender half directly, e.g.
          blender -b part.blend --python bs_compare.py -- render-target OUTDIR --objects A,B --camera CAM --ev -2.3 --no-macro
      and look at the PNGs directly (that route has not been run from this kit yet; the Mac gate is the tested one).
  bs_compare.py diff-materials part.blend OLD=NEW [OLD=NEW ...]      (NEW is looked up in the kit blend; `file.blend::Name` on either side to override)
      Dumps both node trees (every node, every property, every input default value, every link) and prints every difference apart from the material name. Empty = identical.
      TB check, 2026-10-02: 'TB Stainless brushed' = 'Kit Stainless brushed' (22 nodes, 26 links), '... wear' = '... wear' (99 nodes, 132 links): 0 differences.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT_BLEND = os.path.join(HERE, "brushed-steel-look.blend")
BLENDER = os.environ.get("BS_BLENDER", "/Applications/Blender.app/Contents/MacOS/Blender")   # BS_BLENDER=blender on render-pc
IN = 0.0254
try:
    import bpy  # noqa: F401
    HAVE_BPY = True
except ImportError:
    HAVE_BPY = False

LOOK = json.load(open(os.path.join(HERE, "look.json")))
HDRI = LOOK["judge"]["hdri"]
L_IN, W_IN, H_IN = 7.0, 1.34, 1.155
MACRO_EV, RAMP_EV = -1.0, -2.3
# the frames of the approved look test (tb_rr_mt_looktest_d.py), inches
MACRO_EYE, MACRO_AIM, MACRO_LENS = (2.9, -1.2, 0.95), (3.5, 0.0, 0.56), 20
RAMP_EYE, RAMP_AIM, RAMP_LENS = (0.4, -W_IN / 2, 0.85), (6.4, -W_IN / 2, 0.30), 24


# ======================================================================================== Blender half
def blender_half(argv):
    import bpy
    import bmesh  # noqa: F401
    from mathutils import Vector
    cmd, rest = argv[0], argv[1:]
    sc = bpy.context.scene

    def opt(name, default=None):
        return rest[rest.index(name) + 1] if name in rest else default

    def world(hdri):
        if not os.path.exists(hdri):
            raise SystemExit(f"HDRI not found: {hdri}\n(the kit's judging world is machine_shop_01_4k.hdr; pass --hdri PATH)")
        wd = bpy.data.worlds.new("bs_world")
        wd.use_nodes = True
        nt = wd.node_tree
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(hdri)
        bg = nt.nodes["Background"]
        blk = nt.nodes.new("ShaderNodeBackground")
        blk.inputs["Color"].default_value = (0, 0, 0, 1)
        lp = nt.nodes.new("ShaderNodeLightPath")
        mx = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
        nt.links.new(lp.outputs["Is Camera Ray"], mx.inputs[0])
        nt.links.new(bg.outputs[0], mx.inputs[1])
        nt.links.new(blk.outputs[0], mx.inputs[2])
        nt.links.new(mx.outputs[0], nt.nodes["World Output"].inputs["Surface"])
        sc.world = wd

    def settings(spp):
        sc.render.engine = "CYCLES"
        cy = sc.cycles
        cy.samples, cy.use_denoising = spp, True
        cy.caustics_reflective = cy.caustics_refractive = False
        cy.sample_clamp_indirect, cy.sample_clamp_direct, cy.max_bounces = 30.0, 0.0, 16
        sc.view_settings.view_transform = "Standard"
        sc.view_settings.look = "None"
        sc.render.film_transparent = False
        sc.render.image_settings.file_format = "PNG"
        sc.render.image_settings.color_depth = "8"
        try:
            pr = bpy.context.preferences.addons["cycles"].preferences
            pr.compute_device_type = "METAL" if sys.platform == "darwin" else "OPTIX"
            pr.get_devices()
            for d in pr.devices:
                d.use = d.type != "CPU"
            sc.cycles.device = "GPU"
        except Exception as ex:
            print("[bs_compare] GPU unavailable, CPU:", ex)
            sc.cycles.device = "CPU"

    def camera(eye, tgt, lens, res, ev, path, existing=None):
        if existing is not None:
            cam = existing
        else:
            cd = bpy.data.cameras.new("bs_cam")
            cd.clip_start = 0.001
            cam = bpy.data.objects.new("bs_cam", cd)
            sc.collection.objects.link(cam)
            e, t = Vector(eye) * IN, Vector(tgt) * IN
            cam.location = e
            cam.rotation_euler = (t - e).to_track_quat("-Z", "Y").to_euler()
            cd.lens = lens
        sc.camera = cam
        sc.render.resolution_x, sc.render.resolution_y = res
        sc.render.resolution_percentage = 100
        sc.view_settings.exposure = ev
        sc.render.filepath = path
        bpy.ops.render.render(write_still=True)

    if cmd == "render-kit":
        out = rest[0]
        settings(int(opt("--spp", 192)))
        world(opt("--hdri", HDRI))
        floor, wall = bpy.data.objects["KIT_floor_strip"], bpy.data.objects["KIT_wall_strip"]
        left = wall.copy()                                       # the left wall: the template turned 180 deg about the channel's centre line, weighted down like TB's
        left.name = "KIT_wall_strip_left"
        left.rotation_euler = (0, 0, 3.14159265)
        left.location = (L_IN * IN, -W_IN * IN, 0)
        left["rr_wear_cut"] = 0.45
        wall.users_collection[0].objects.link(left)
        camera(MACRO_EYE, MACRO_AIM, MACRO_LENS, (900, 620), MACRO_EV, os.path.join(out, "kit_macro.png"))
        camera(RAMP_EYE, RAMP_AIM, RAMP_LENS, (900, 600), RAMP_EV, os.path.join(out, "kit_ramp.png"))
        print("[bs_compare] kit frames ->", out)
    elif cmd == "render-target":
        out = rest[0]
        names = [n for n in opt("--objects", "").split(",") if n]
        objs = [bpy.data.objects[n] for n in names]
        settings(int(opt("--spp", 192)))
        world(opt("--hdri", HDRI))
        for o in sc.objects:
            if o.type == "LIGHT":
                o.hide_render = True                              # the table's own lights would change the judging light
        try:
            sc.use_nodes = False
        except Exception:
            pass
        cam_name = opt("--camera")
        if cam_name:
            camera(None, None, None, (900, 600), float(opt("--ev", RAMP_EV)), os.path.join(out, "target_ramp.png"), existing=bpy.data.objects[cam_name])
        if "--no-macro" not in rest:
            from mathutils.bvhtree import BVHTree
            dg = bpy.context.evaluated_depsgraph_get()
            verts, polys, owner = [], [], []
            for o in objs:
                e = o.evaluated_get(dg)
                me = e.to_mesh()
                base = len(verts)
                verts += [e.matrix_world @ v.co for v in me.vertices]
                for p in me.polygons:
                    polys.append(tuple(base + i for i in p.vertices))
                    owner.append((o, p.index, e.matrix_world.to_3x3() @ p.normal, [(base + i) for i in p.vertices]))
                e.to_mesh_clear()
            bvh = BVHTree.FromPolygons(verts, polys)
            if opt("--aim"):
                aim = Vector([float(x) for x in opt("--aim").split(",")])
            else:
                aim = sum(verts, Vector()) / len(verts)
            loc, nrm, idx, _ = bvh.find_nearest(aim)
            o, pi, _, _ = owner[idx]
            n = Vector(owner[idx][2]).normalized()
            if n.dot(aim - loc) < 0 and (aim - loc).length > 1e-6:
                n = -n                                           # look at the side the aim point is on
            # travel direction on that face: dP/dU from its first triangle's UVs (U = the grain)
            me = o.data
            uvl = me.uv_layers.get(opt("--uv-layer", "UVMap"))
            poly = me.polygons[min(pi, len(me.polygons) - 1)]
            t = None
            if uvl is not None and len(poly.loop_indices) >= 3:
                l0, l1, l2 = poly.loop_indices[:3]
                v0, v1, v2 = [o.matrix_world @ me.vertices[me.loops[l].vertex_index].co for l in (l0, l1, l2)]
                u0, u1, u2 = [Vector(uvl.data[l].uv) for l in (l0, l1, l2)]
                d1, d2 = u1 - u0, u2 - u0
                det = d1.x * d2.y - d1.y * d2.x
                if abs(det) > 1e-12:
                    t = ((v1 - v0) * d2.y - (v2 - v0) * d1.y) / det
            if t is None or t.length < 1e-9:
                t = n.cross(Vector((0, 0, 1)))
            t = (t - n * t.dot(n)).normalized()
            up = Vector((0, 0, 1))
            dist = float(opt("--dist", 1.2)) * IN
            eye = loc + n * dist + (-t) * (0.5 * dist) + (up * 0.33 * dist if abs(n.z) < 0.8 else Vector())
            cd = bpy.data.cameras.new("bs_cam")
            cd.clip_start = 0.0005
            cd.lens = float(opt("--lens", 20))
            cam = bpy.data.objects.new("bs_cam", cd)
            sc.collection.objects.link(cam)
            cam.location = eye
            cam.rotation_euler = (loc + t * 0.15 * dist - eye).to_track_quat("-Z", "Y").to_euler()
            sc.camera = cam
            sc.render.resolution_x, sc.render.resolution_y = 900, 620
            sc.view_settings.exposure = float(opt("--ev", MACRO_EV))
            sc.render.filepath = os.path.join(out, "target_macro.png")
            bpy.ops.render.render(write_still=True)
            print(f"[bs_compare] target patch: object {o.name} face {pi} at {tuple(round(c / IN, 2) for c in loc)} in")
    elif cmd == "dump":
        out, names = rest[0], rest[1:]
        json.dump({n: dump_material(bpy.data.materials[n]) for n in names}, open(out, "w"), indent=1, sort_keys=True)
    else:
        raise SystemExit("unknown render command " + cmd)


def dump_material(m):
    props = ("operation", "use_clamp", "blend_type", "data_type", "interpolation_type", "noise_dimensions", "noise_type", "normalize", "feature",
             "voronoi_dimensions", "distance", "direction_type", "uv_map", "attribute_type", "attribute_name", "mode", "clamp", "distribution", "label", "name", "mute")

    def val(v):
        try:
            return [round(x, 9) for x in v]
        except TypeError:
            return round(v, 9) if isinstance(v, float) else v
    nt = m.node_tree
    d = dict(diffuse_color=val(m.diffuse_color), metallic=val(m.metallic), roughness=val(m.roughness), nodes={}, links=[],
             images=[nd.image.name for nd in nt.nodes if nd.bl_idname == "ShaderNodeTexImage" and nd.image])
    for nd in nt.nodes:
        rec = dict(type=nd.bl_idname)
        for p in props:
            if hasattr(nd, p):
                x = getattr(nd, p)
                rec[p] = x if isinstance(x, str) else val(x)
        rec["inputs"] = {f"{i}:{s.identifier}:{s.name}": [val(s.default_value), bool(s.is_linked)] for i, s in enumerate(nd.inputs) if hasattr(s, "default_value")}
        if nd.bl_idname == "ShaderNodeValToRGB":
            rec["ramp"] = [(round(e.position, 9), val(e.color)) for e in nd.color_ramp.elements]
        d["nodes"][nd.name] = rec
    d["links"] = sorted([l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier] for l in nt.links)
    return d


# ======================================================================================== driver half (venv python)
def on_battery():
    try:
        out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        return False
    return "Battery Power" in out


def run_blender(blend, extra):
    pre = os.environ.get("BS_PRELUDE")                    # e.g. a render box's path-remap / GPU prelude (TC render-pc: scripts/tc_remote_prelude.py)
    cmd = [BLENDER, "-b", blend] + (["--python", pre] if pre else []) + ["--python", os.path.abspath(__file__), "--"] + extra
    r = subprocess.run(cmd, capture_output=True, text=True)
    sys.stdout.write("".join(l + "\n" for l in r.stdout.splitlines() if "[bs_compare]" in l))
    if r.returncode != 0:
        sys.stderr.write(r.stdout[-3000:] + r.stderr[-2000:])
        raise SystemExit(f"Blender failed ({r.returncode}): {' '.join(cmd)}")


def label(im, text):
    from PIL import ImageDraw
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 7 * len(text) + 12, 18), fill=(0, 0, 0))
    d.text((5, 4), text, fill=(255, 255, 0))
    return im


def gate(args):
    from PIL import Image
    if on_battery():
        raise SystemExit("REFUSED: this Mac is on battery power (pmset -g batt). Cycles renders only on AC; plug in, or render on render-pc (see this file's docstring).")
    out = os.path.abspath(args.get("--out", os.path.join(HERE, "gate.jpg")))
    work = os.path.abspath(args.get("--workdir", os.path.splitext(out)[0] + "_work"))
    os.makedirs(work, exist_ok=True)
    common = ["--spp", args.get("--spp", "192")] + (["--hdri", args["--hdri"]] if "--hdri" in args else [])
    run_blender(KIT_BLEND, ["render-kit", work] + common)
    target = args.get("--target")
    if target:
        t = ["render-target", work, "--objects", args["--objects"]] + common
        for k in ("--camera", "--aim", "--ev", "--lens", "--dist", "--uv-layer"):
            if k in args:
                t += [k, args[k]]
        if "--no-macro" in args:
            t += ["--no-macro"]
        run_blender(os.path.abspath(target), t)
    H = 520
    ref = os.path.join(HERE, "refs", "b16_real_ball_guide_wear_line_extreme_closeup.jpg")

    def load(p, text):
        im = Image.open(p).convert("RGB")
        im = im.resize((int(im.width * H / im.height), H))
        return label(im, text)

    rows = []
    r1 = []
    if os.path.exists(ref):
        r1.append(load(ref, "owner photo b16: a real ball guide (not the same light)"))
    r1.append(load(os.path.join(work, "kit_macro.png"), f"KIT macro  EV {MACRO_EV}  (right wall of the template channel)"))
    if target and os.path.exists(os.path.join(work, "target_macro.png")):
        r1.append(load(os.path.join(work, "target_macro.png"), "TARGET patch  EV " + args.get("--ev", str(MACRO_EV)) if "--camera" not in args else "TARGET patch"))
    rows.append(r1)
    r2 = [load(os.path.join(work, "kit_ramp.png"), f"KIT ramp-distance  EV {RAMP_EV}")]
    if target and os.path.exists(os.path.join(work, "target_ramp.png")):
        r2.append(load(os.path.join(work, "target_ramp.png"), f"TARGET camera {args['--camera']}  EV {args.get('--ev', RAMP_EV)}"))
    rows.append(r2)
    W = max(sum(i.width for i in r) for r in rows)
    sheet = Image.new("RGB", (W, H * len(rows)), (30, 30, 30))
    for j, r in enumerate(rows):
        x = 0
        for im in r:
            sheet.paste(im, (x, j * H))
            x += im.width
    sheet.save(out, quality=88)
    print("gate sheet ->", out, f"({os.path.getsize(out) // 1024} kB); frames in {work}")


def diff_materials(args_list):
    """args: [default.blend] then OLD=NEW pairs; either side may be `file.blend::Material` (default: the first blend / the kit blend for NEW)."""
    default = args_list[0]
    pairs = []
    for p in args_list[1:]:
        x, y = p.split("=")
        pairs.append([(x.split("::") + [None])[:2] if "::" in x else [default, x], y.split("::") if "::" in y else [KIT_BLEND, y]])
    dumps = {}
    for side in (0, 1):
        for pr in pairs:
            blend, name = pr[side][0], pr[side][1]
            dumps.setdefault(os.path.abspath(blend), []).append(name)
    total = 0
    data = {}
    for blend, names in dumps.items():
        tmp = os.path.join(os.environ.get("TMPDIR", "/tmp"), "bs_dump_%d.json" % os.getpid())
        run_blender(blend, ["dump", tmp] + sorted(set(names)))
        data[blend] = json.load(open(tmp))
        os.remove(tmp)
    for (xb, xn), (yb, yn) in pairs:
        A, B = data[os.path.abspath(xb)][xn], data[os.path.abspath(yb)][yn]
        print(f"{xn} -> {yn}: nodes {len(A['nodes'])}/{len(B['nodes'])}, links {len(A['links'])}/{len(B['links'])}, "
              f"inputs compared {sum(len(r['inputs']) for r in A['nodes'].values())}")
        for k in ("diffuse_color", "metallic", "roughness", "images", "links"):
            if A[k] != B[k]:
                print("  DIFF", k)
                total += 1
        for n in sorted(set(A["nodes"]) | set(B["nodes"])):
            ra, rb = A["nodes"].get(n), B["nodes"].get(n)
            if ra is None or rb is None:
                print("  node only in one:", n)
                total += 1
                continue
            for k in sorted(set(ra) | set(rb)):
                if ra.get(k) != rb.get(k):
                    print("  DIFF", n, k, ra.get(k), rb.get(k))
                    total += 1
    print("differences:", total)
    return total


def parse_kv(argv):
    a, i = {}, 0
    while i < len(argv):
        if argv[i].startswith("--"):
            if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                a[argv[i]] = argv[i + 1]
                i += 2
            else:
                a[argv[i]] = True
                i += 1
        else:
            i += 1
    return a


if __name__ == "__main__":
    if HAVE_BPY:
        blender_half(sys.argv[sys.argv.index("--") + 1:])
    elif len(sys.argv) > 1 and sys.argv[1] == "gate":
        gate(parse_kv(sys.argv[2:]))
    elif len(sys.argv) > 2 and sys.argv[1] == "diff-materials":
        sys.exit(1 if diff_materials(sys.argv[2:]) else 0)
    else:
        print(__doc__)
        sys.exit(2)
