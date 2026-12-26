"""Skill copy (canonical from 2026-10-06; source TableC/blender/scripts/tc_vlm_batchbake.py). Table-agnostic; README.md in this folder.

Scenario-major use_bake path for the INSTALLED VLM (vpx_lightmapper 3.0.21), as a runtime patch (addon files untouched).  Design, validation
and numbers: bake2k/BATCHBAKE.md.

Stock VLM runs one `bpy.ops.object.bake` per (object, scenario) pair and every call re-syncs the whole scene in Cycles (TC 2k: ~5.5 s per pair).
Here, per light scenario, the reached duplicates are joined into ONE temporary mesh per join group (each member keeps its own material copies,
so it still bakes into its own image) and baked with one call; denoise, influence render and file names stay per object, exactly as stock.
(Selecting several objects in one bake call does NOT help: Blender 5.2 bakes them one by one with a full sync each.)

    import vlm_patch as VP, vlm_batchbake as BB
    VP.apply(..., extra=BB.patches());  BB.install()                 # BB.SHARD = (k, n) in a scenario-sharded worker

Rules (see BATCHBAKE.md): hide_from_others / bake_normalmap objects -> stock per-object loop; transparent members never share a batch with an
object whose screen footprint overlaps them; join groups share the scenario lights' light-link state; object-dependent shading (Texture Coordinate
Object / Generated / UV, implicit UVs, default radial tangent, Object Info Random) is rewritten to per-member constants in the material copies.
Same output names -> --resume, meshes, nestmaps work unchanged.
"""
import glob
import json
import os
import sys
import time

import bpy
import numpy as np

SHARD = None            # (k, n): bake only scenarios with index % n == k (batch members); None = all
FALLBACK_FILTER = None  # set of object names this process hands to the stock per-object loop (None = all fallback objects)
BATCH_MAX_MPX = 0.0     # >0: cap the sheet megapixels per batch (GPU memory); 0 = no cap
LAST = {}               # stats of the last run (for the test harness)

_OLD = ("    for obj in [obj for obj in bake_col.all_objects if obj.vlmSettings.use_bake]:\n"
        "        if obj.vlmSettings.bake_mask:\n"
        "            render_col.objects.link(obj.vlmSettings.bake_mask)\n")
_NEW = ("    _tc_objs = [obj for obj in bake_col.all_objects if obj.vlmSettings.use_bake]\n"
        "    if globals().get('_TC_BATCH') is not None:  # TC batch-bake: scenario-major multi-object bake, returns what the stock loop still does\n"
        "        _tc_objs, n_render_performed, n_skipped, n_existing = _TC_BATCH(dict(locals()), _tc_objs)\n"
        "    for obj in _tc_objs:\n"
        "        if obj.vlmSettings.bake_mask:\n"
        "            render_col.objects.link(obj.vlmSettings.bake_mask)\n")


def _native():
    import vpx_lightmapper.vlm_render_baker as RB
    return hasattr(RB, "read_bake_options")


def patches():
    """Text patches for vlm_patch.apply(extra=...). None on the native VLM build (batch-bake is built in there)."""
    return [] if _native() else [("batch-bake", _OLD, _NEW)]


def _native_guard(fn):
    def render_all_groups(op, context):
        if SHARD is not None or FALLBACK_FILTER is not None:
            raise RuntimeError("vlm_batchbake: SHARD / FALLBACK_FILTER (scenario-sharded workers) are not supported by the native VLM build's "
                               "batch-bake; every worker would bake every pair. Run one process, or use the legacy add-on for sharded runs.")
        return fn(op, context)
    render_all_groups._vlm_native_guard = True
    return render_all_groups


def _rb():
    return sys.modules["vpx_lightmapper.vlm_render_baker"]


def install(enabled=True):
    RB = _rb()
    if _native():
        import bpy
        bpy.context.scene["vlm_batch_bake"] = bool(enabled)
        bpy.context.scene["vlm_batch_bake_max_mpx"] = float(BATCH_MAX_MPX)
        if not getattr(RB.render_all_groups, "_vlm_native_guard", False):
            RB.render_all_groups = _native_guard(RB.render_all_groups)
        return "NATIVE batch-bake " + ("ON" if enabled else "off") + (f" (max {BATCH_MAX_MPX:g} Mpx)" if BATCH_MAX_MPX else "")
    if "batch-bake" not in str(getattr(RB, "_TC_PATCHED", "")):
        raise RuntimeError("vlm_batchbake: vlm_render_baker was not patched with BB.patches() (pass extra=BB.patches() to VP.apply)")
    RB._TC_BATCH = run if enabled else None
    return "batch-bake " + ("ON" if enabled else "off")


# ---------------------------------------------------------------------------------------------------------------------------------------------
def _is_transparent(obj):
    if not obj.users_collection:
        return False

    def tree_tr(tree, seen):
        if tree is None or tree.name in seen:
            return False
        seen.add(tree.name)
        for n in tree.nodes:
            if n.type in ("BSDF_TRANSPARENT", "HOLDOUT"):
                return True
            if n.type == "BSDF_PRINCIPLED":
                a = n.inputs.get("Alpha")
                if a is not None and (a.is_linked or a.default_value < 1.0):
                    return True
            if n.type == "GROUP" and tree_tr(n.node_tree, seen):
                return True
        return False
    for sl in obj.material_slots:
        m = sl.material
        if m is not None and m.use_nodes and tree_tr(m.node_tree, set()):
            return True
    return False


def _collection_opaque(obj, bake_col):
    for c in bake_col.children:
        if obj.name in c.all_objects:
            return bool(getattr(c.vlmSettings, "is_opaque", True))
    return True


def _mask_rect(scene, camera, mask_obj, w, h, pad=3):
    """Conservative screen bbox (bool array h x w, row 0 = top) of a bake mask object."""
    from bpy_extras.object_utils import world_to_camera_view
    out = np.zeros((h, w), bool)
    if mask_obj is None or mask_obj.type != "MESH" or not len(mask_obj.data.vertices):
        return out
    mw = mask_obj.matrix_world
    xs, ys = [], []
    for v in mask_obj.data.vertices:
        p = world_to_camera_view(scene, camera, mw @ v.co)
        xs.append(p.x)
        ys.append(1.0 - p.y)
    x0 = max(0, int(min(xs) * (w - 1)) - pad)
    x1 = min(w - 1, int(max(xs) * (w - 1)) + pad)
    y0 = max(0, int(min(ys) * (h - 1)) - pad)
    y1 = min(h - 1, int(max(ys) * (h - 1)) + pad)
    if x1 >= x0 and y1 >= y0:
        out[y0:y1 + 1, x0:x1 + 1] = True
    return out


def _reaches(RB, scene, depsgraph, camera, scenario, obj_mask):
    """Same decision as stock setup_light_scenario(..., obj_mask, ...) returning a state (without linking anything)."""
    name, is_lightmap, light_col, lights = scenario
    if not is_lightmap or light_col.vlmSettings.world:
        return True
    influence = None
    for light in lights:
        li = RB.get_light_influence(scene, depsgraph, camera, light, obj_mask)
        if li:
            influence = li if influence is None else (min(influence[0], li[0]), max(influence[1], li[1]), min(influence[2], li[2]), max(influence[3], li[3]))
    if not influence:
        return False
    min_x, max_x, min_y, max_y = influence
    return int((max_x - min_x) * scene.render.resolution_x) >= 1 and int((max_y - min_y) * scene.render.resolution_y) >= 1


def _find_denoise_output(p):
    """TC patch 1 logic: Blender 5.2's File Output writes '<name>Image' (older: '<name>0001.exr'); normalise to '<name>.exr'."""
    src = next((c for c in (f'{p}0001.exr', f'{p}Image0001.exr', f'{p}Image.exr', f'{p}Image', f'{p}0001', f'{p}Image0001') if os.path.isfile(c)), None)
    if src is None:
        cands = [c for c in glob.glob(glob.escape(p) + '*') if c != p + '.exr' and not c.lower().endswith(('.png', '.webp', '.json'))]
        src = max(cands, key=os.path.getmtime) if cands else None
    if src is None:
        raise RuntimeError(f'TC batch-bake: compositor denoise output for {p} not found')
    os.replace(src, f'{p}.exr')



# ---- material rewrite: make every object-dependent input a per-member constant, so members can share ONE (joined) bake object -------------
_M32 = 0xFFFFFFFF


def _rot(x, k):
    return ((x << k) | (x >> (32 - k))) & _M32


def _hash_uint2(kx, ky):
    a = b = c = (0xdeadbeef + (2 << 2) + 13) & _M32
    a = (a + kx) & _M32
    b = (b + ky) & _M32
    c ^= b; c = (c - _rot(b, 14)) & _M32; a ^= c; a = (a - _rot(c, 11)) & _M32; b ^= a; b = (b - _rot(a, 25)) & _M32   # noqa: E702
    c ^= b; c = (c - _rot(b, 16)) & _M32; a ^= c; a = (a - _rot(c, 4)) & _M32; b ^= a; b = (b - _rot(a, 14)) & _M32    # noqa: E702
    c ^= b; c = (c - _rot(b, 24)) & _M32                                                                              # noqa: E702
    return c


def cycles_object_random(name):
    """Object Info > Random of a plain (non-instanced) object, as Cycles computes it (verified on render-pc, see BATCHBAKE.md)."""
    h = 0
    for ch in name.encode():
        h = (h * 37 + ch) & _M32
    return _hash_uint2(h, 0) / _M32


RANDOM_CONST = True      # False: an Object-Info-Random member must be the active (named) object of its join group instead


def _texspace(me):
    """(location, size) of the mesh texture space as Cycles reads it (auto: bbox, Blender's size clamps)."""
    if not getattr(me, "use_auto_texspace", True):
        return np.array(me.texspace_location[:]), np.array(me.texspace_size[:])
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)
    if not len(co):
        return np.zeros(3), np.ones(3)
    lo, hi = co.min(0), co.max(0)
    loc, size = (lo + hi) / 2, (hi - lo) / 2
    size = np.where(size == 0, 1.0, np.where(size < 1e-5, 1e-5, size))
    return loc, size


def _affine_out(nt, rows, off):
    """Node chain: rows (3 x 3) @ world Position + off -> output socket."""
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    comb = nt.nodes.new('ShaderNodeCombineXYZ')
    for i in range(3):
        d = nt.nodes.new('ShaderNodeVectorMath')
        d.operation = 'DOT_PRODUCT'
        d.inputs[1].default_value = [float(x) for x in rows[i]]
        nt.links.new(geo.outputs['Position'], d.inputs[0])
        nt.links.new(d.outputs['Value'], comb.inputs[i])
    add = nt.nodes.new('ShaderNodeVectorMath')
    add.operation = 'ADD'
    add.inputs[1].default_value = [float(x) for x in off]
    nt.links.new(comb.outputs[0], add.inputs[0])
    return add.outputs['Vector']


def _radial_tangent(nt, ctx, axis='Z'):
    """Cycles' radial tangent (Tangent node RADIAL; the default of every BSDF 'Tangent' input = RADIAL Z) for THIS member, in world space:
    T = cross(N, normalize(cross(Nt @ d(generated), N))), d per svm_node_tangent, Nt = the object's normal matrix."""
    G, g0 = ctx["gen_rows"], ctx["gen_off"]
    z = np.zeros(3)
    if axis == 'X':
        A_, b_ = np.array([z, -G[2], G[1]]), np.array([0.0, 0.5 - g0[2], g0[1] - 0.5])
    elif axis == 'Y':
        A_, b_ = np.array([-G[2], z, G[0]]), np.array([0.5 - g0[2], 0.0, g0[0] - 0.5])
    else:
        A_, b_ = np.array([-G[1], G[0], z]), np.array([0.5 - g0[1], g0[0] - 0.5, 0.0])
    Nt = ctx["normal_mat"]
    d = _affine_out(nt, Nt @ A_, Nt @ b_)
    geo = nt.nodes.new('ShaderNodeNewGeometry')
    c1 = nt.nodes.new('ShaderNodeVectorMath')
    c1.operation = 'CROSS_PRODUCT'
    nt.links.new(d, c1.inputs[0])
    nt.links.new(geo.outputs['Normal'], c1.inputs[1])
    nm = nt.nodes.new('ShaderNodeVectorMath')
    nm.operation = 'NORMALIZE'
    nt.links.new(c1.outputs['Vector'], nm.inputs[0])
    c2 = nt.nodes.new('ShaderNodeVectorMath')
    c2.operation = 'CROSS_PRODUCT'
    nt.links.new(geo.outputs['Normal'], c2.inputs[0])
    nt.links.new(nm.outputs['Vector'], c2.inputs[1])
    return c2.outputs['Vector']


def _relink(nt, sock, new_src):
    for lk in list(sock.links):
        nt.links.new(new_src, lk.to_socket)


def _rewrite(nt, ctx, made_groups, memo):
    """In a member's material / group COPY: Texture Coordinate Object / Generated / UV, implicit UVs (image vector, UV Map, Normal Map,
    Tangent with an empty map) and Object Info Random become explicit constants of THIS member. Returns the set of things it could not make
    constant (-> the member must be the active object of its join group)."""
    left = set()
    for n in list(nt.nodes):
        t = n.type
        tin = n.inputs.get('Tangent') if t.startswith('BSDF') else None
        if tin is not None and not tin.is_linked:                      # default tangent = radial Z of the object (generated coordinates)
            nt.links.new(_radial_tangent(nt, ctx), tin)
        if t == 'GROUP' and n.node_tree is not None:
            key = n.node_tree.name
            if key not in memo:
                g = n.node_tree.copy()
                made_groups.append(g)
                memo[key] = g
                left |= _rewrite(g, ctx, made_groups, memo)
            n.node_tree = memo[key]
        elif t == 'TEX_COORD':
            if n.object is not None or n.from_instancer:
                if n.from_instancer:
                    left.add('texco-instancer')
                continue
            if n.outputs['Object'].is_linked:
                _relink(nt, n.outputs['Object'], _affine_out(nt, ctx["obj_rows"], ctx["obj_off"]))
            if n.outputs['Generated'].is_linked:
                _relink(nt, n.outputs['Generated'], _affine_out(nt, ctx["gen_rows"], ctx["gen_off"]))
            if n.outputs['UV'].is_linked:
                uv = nt.nodes.new('ShaderNodeUVMap')
                uv.uv_map = ctx["uv"]
                _relink(nt, n.outputs['UV'], uv.outputs['UV'])
            if n.outputs['Normal'].is_linked:
                left.add('texco-normal')
        elif t == 'TEX_IMAGE':
            if n.projection == 'BOX':
                left.add('image-box')
            if not n.inputs['Vector'].is_linked:
                uv = nt.nodes.new('ShaderNodeUVMap')
                uv.uv_map = ctx["uv"]
                nt.links.new(uv.outputs['UV'], n.inputs['Vector'])
        elif t == 'UVMAP' and not n.uv_map:
            n.uv_map = ctx["uv"]
        elif t == 'NORMAL_MAP':
            if n.space == 'TANGENT' and not n.uv_map:
                n.uv_map = ctx["uv"]
            elif n.space in ('OBJECT', 'BLENDER_OBJECT'):
                left.add('normalmap-object')
        elif t == 'TANGENT' and n.direction_type == 'UV_MAP' and not n.uv_map:
            n.uv_map = ctx["uv"]
        elif t == 'TANGENT' and n.direction_type == 'RADIAL' and n.outputs[0].is_linked:
            _relink(nt, n.outputs[0], _radial_tangent(nt, ctx, n.axis))
        elif t == 'VECT_TRANSFORM' and 'OBJECT' in (n.convert_from, n.convert_to):
            left.add('vector-transform-object')
        elif t == 'ATTRIBUTE' and n.attribute_type in ('OBJECT', 'INSTANCER'):
            left.add('attribute-object')
        elif t == 'OBJECT_INFO':
            for o in n.outputs:
                if not o.is_linked:
                    continue
                if o.name == 'Random' and RANDOM_CONST:
                    v = nt.nodes.new('ShaderNodeValue')
                    v.outputs[0].default_value = ctx["random"]
                    _relink(nt, o, v.outputs[0])
                else:
                    left.add('objinfo-' + o.name)
        elif t in ('TEX_NOISE', 'TEX_VORONOI', 'TEX_WAVE', 'TEX_MUSGRAVE', 'TEX_GRADIENT', 'TEX_MAGIC', 'TEX_CHECKER', 'TEX_BRICK',
                   'TEX_WHITE_NOISE', 'TEX_GABOR'):
            v = n.inputs.get('Vector')
            if v is not None and not v.is_linked:                      # implicit Generated coordinates
                _relink_target = v
                nt.links.new(_affine_out(nt, ctx["gen_rows"], ctx["gen_off"]), _relink_target)
        elif t == 'AMBIENT_OCCLUSION' and n.only_local:
            left.add('ao-only-local')
    return left


def _member_ctx(dup):
    mw = np.array(dup.matrix_world, dtype=np.float64)
    inv = np.linalg.inv(mw)
    loc, size = _texspace(dup.data)
    k = 1.0 / (2.0 * size)
    uvr = next((l.name for l in dup.data.uv_layers if l.active_render), 'UVMap')
    return dict(obj_rows=inv[:3, :3], obj_off=inv[:3, 3], gen_rows=inv[:3, :3] * k[:, None], gen_off=(inv[:3, 3] - (loc - size)) * k,
                uv=uvr, random=cycles_object_random(dup.name), normal_mat=inv[:3, :3].T)


# ---------------------------------------------------------------------------------------------------------------------------------------------
def run(L, objs):
    RB = _rb()
    vlm_utils = RB.vlm_utils
    logger = RB.logger
    from PIL import Image

    context = L["context"]
    scene, render_col, indirect_col, mask_scene = L["scene"], L["render_col"], L["indirect_col"], L["mask_scene"]
    camera_object, light_scenarios, bakepath, mask_path = L["camera_object"], L["light_scenarios"], L["bakepath"], L["mask_path"]
    opt_mask_size, opt_mask_pad, opt_ar = L["opt_mask_size"], L["opt_mask_pad"], L["opt_ar"]
    opt_render_width, opt_render_height = L["opt_render_width"], L["opt_render_height"]
    denoise_scene = L["temp_denoise_scene"]
    dn_image, dn_normal, dn_albedo, dn_out = L["denoise_image_node"], L["denoise_normal_map_node"], L["denoise_albedo_map_node"], L["denoise_file_output_node"]
    opt_force_render = L["opt_force_render"]
    start_time, n_total_render = L["start_time"], L["n_total_render"]
    n_performed, n_skipped, n_existing = L["n_render_performed"], L["n_skipped"], L["n_existing"]
    depsgraph = context.view_layer.depsgraph
    padding = context.scene.vlmSettings.padding
    render_ratio = context.scene.vlmSettings.render_ratio / 100.0
    bake_col = L["bake_col"]
    t_run = time.time()
    stats = dict(scenario_bakes=0, bake_calls=0, pairs=0, batches=[], t_setup=0.0, t_join=0.0, t_bake=0.0, t_denoise=0.0, t_influence=0.0, t_aoi=0.0)

    fallback = [o for o in objs if o.vlmSettings.hide_from_others or o.vlmSettings.bake_normalmap]
    members = [o for o in objs if o not in fallback]
    if FALLBACK_FILTER is not None:
        fallback = [o for o in fallback if o.name in FALLBACK_FILTER]
    my_scen = [i for i in range(len(light_scenarios)) if SHARD is None or i % SHARD[1] == SHARD[0]]
    logger.info(f'\nTC batch-bake: {len(members)} objects batched, {len(fallback)} left to the per-object loop '
                f'({[o.name for o in fallback][:12]}), scenarios {len(my_scen)}/{len(light_scenarios)}' + (f' (shard {SHARD[0]}/{SHARD[1]})' if SHARD else ''))
    if not members:
        return fallback, n_performed, n_skipped, n_existing
    # ---- no-influence cache --------------------------------------------------------------------------------------------------------------
    abs_bake = bpy.path.abspath(bakepath)
    skey = str(getattr(RB, "_TC_PATCHED", "stock"))
    known_skip = set()
    for f in glob.glob(os.path.join(abs_bake, "tc_batch_noinfluence-*.json")):
        try:
            j = json.load(open(f))
            if j.get("key") == skey:
                known_skip.update(tuple(x) for x in j.get("skips", []))
        except Exception:                                                  # noqa: BLE001
            pass
    skip_file = os.path.join(abs_bake, f"tc_batch_noinfluence-{os.getpid()}.json")
    new_skip = []

    def flush_skips():
        if new_skip:
            tmp = skip_file + ".tmp"
            json.dump(dict(key=skey, skips=new_skip), open(tmp, "w"))
            os.replace(tmp, skip_file)

    # ---- 1. per object, once: duplicate + modifiers, object mask -------------------------------------------------------------------------
    t0 = time.time()
    info = {}
    for obj in members:
        dup = obj.copy()
        dup.data = dup.data.copy()
        render_col.objects.link(dup)
        # object=dup + selected_editable_objects=[dup]: without them modifier_apply returns CANCELLED in background 5.2 (no exception)
        # and the bake uses the base mesh / UVs (gotchas.md; vlm_patch.modapply_fix is the same fix for the stock add-on paths).
        with context.temp_override(active_object=dup, object=dup, selected_objects=[dup], selected_editable_objects=[dup]):
            for modifier in dup.modifiers:
                if modifier.show_render:
                    try:
                        _r = bpy.ops.object.modifier_apply(modifier=modifier.name)
                        if _r != {'FINISHED'}:                             # loud, never silent
                            logger.info(f'. ERROR {obj.name} modifier {modifier.name} modifier_apply returned {_r} (NOT applied: bakes base mesh / UVs)')
                            raise RuntimeError(f'vlm_batchbake: modifier_apply {obj.name}/{modifier.name} returned {_r}')
                    except RuntimeError as _e:                             # CANCELLED is fatal; invalid-modifier errors below stay logged
                        if 'returned' in str(_e) and 'vlm_batchbake' in str(_e):
                            raise
                        logger.info(f'. ERROR {obj.name} has an invalid modifier which was not applied')
                    except Exception:                                      # noqa: BLE001
                        logger.info(f'. ERROR {obj.name} has an invalid modifier which was not applied')
            dup.modifiers.clear()
        render_col.objects.unlink(dup)
        mask_scene.render.resolution_y = opt_mask_size
        mask_scene.render.resolution_x = int(opt_mask_size * opt_ar)
        mask_scene.render.image_settings.file_format = "PNG"
        mask_scene.render.image_settings.color_mode = 'RGBA'
        mpath = bpy.path.abspath(f'{mask_path}{vlm_utils.clean_filename(obj.name)}.png')
        need = not os.path.exists(mpath)
        if not need:
            im = Image.open(mpath)
            need = im.size[0] != mask_scene.render.resolution_x or im.size[1] != mask_scene.render.resolution_y
        if need:
            tmp = f'{mpath[:-4]}.vlmtmp{os.getpid()}.png'
            mask_scene.render.filepath = tmp
            mask_scene.collection.objects.link(dup)
            bpy.ops.render.render(write_still=True, scene=mask_scene.name)
            mask_scene.collection.objects.unlink(dup)
            os.replace(tmp, mpath)
            im = Image.open(mpath)
        im = im.convert("RGBA") if im.mode != "RGBA" else im
        for _ in range(opt_mask_pad):
            im.alpha_composite(im, (0, 1))
            im.alpha_composite(im, (0, -1))
            im.alpha_composite(im, (1, 0))
            im.alpha_composite(im, (-1, 0))
        w_, h_ = im.size
        a = im.tobytes("raw", "A")
        silh = np.frombuffer(a, np.uint8).reshape(h_, w_) > 0
        info[obj.name] = dict(obj=obj, dup=dup, mask=(w_, h_, a), silh=silh,
                              foot=silh | _mask_rect(scene, camera_object, obj.vlmSettings.bake_mask, w_, h_),
                              tr=_is_transparent(obj) or not _collection_opaque(obj, bake_col),
                              bw=int(dup.vlmSettings.bake_width * render_ratio), bh=int(dup.vlmSettings.bake_height * render_ratio))
    mask_scene.render.resolution_x = opt_render_width
    mask_scene.render.resolution_y = opt_render_height
    stats["t_setup"] += time.time() - t0


    # ---- 2. pending pairs (cache + area of influence) --------------------------------------------------------------------------------------
    t0 = time.time()
    pending = {}                                                        # scenario index -> [object names]
    for i in my_scen:
        scenario = light_scenarios[i]
        for n, d in info.items():
            rp = bpy.path.abspath(f'{bakepath}{scenario[0]} - Bake - {n}.exr')
            ip = bpy.path.abspath(f'{bakepath}{scenario[0]} - Influence - {n}.exr')
            if not opt_force_render and os.path.exists(rp) and os.path.exists(ip):
                n_existing += 1
                continue
            if (scenario[0], n) in known_skip:
                n_skipped += 1
                continue
            if not getattr(RB, "_TC_REACH_SKIP", lambda o, s: False)(d["obj"], scenario) and _reaches(RB, scene, depsgraph, camera_object, scenario, d["mask"]):  # patch 7 insert-reach first
                pending.setdefault(i, []).append(n)
            else:
                logger.info(f". Baking '{n}' for '{scenario[0]}' - Skipped (no influence)")
                n_skipped += 1
                new_skip.append([scenario[0], n])
    flush_skips()
    stats["t_aoi"] += time.time() - t0
    todo = {n for v in pending.values() for n in v}

    # ---- 3. batches: greedy colouring of the transparency / footprint conflict graph ---------------------------------------------------------
    def conflict(a, b):
        A_, B_ = info[a], info[b]
        return (A_["tr"] and bool((A_["silh"] & B_["foot"]).any())) or (B_["tr"] and bool((B_["silh"] & A_["foot"]).any()))
    load = {n: sum(1 for v in pending.values() if n in v) for n in todo}
    batches = []
    for n in sorted(todo, key=lambda k: (-load[k], k)):
        mpx = info[n]["bw"] * info[n]["bh"] / 1e6
        for b in batches:
            if (BATCH_MAX_MPX <= 0 or b["mpx"] + mpx <= BATCH_MAX_MPX) and not any(conflict(n, m) for m in b["names"]):
                b["names"].append(n)
                b["mpx"] += mpx
                break
        else:
            batches.append(dict(names=[n], mpx=mpx))
    logger.info(f'TC batch-bake: {sum(len(v) for v in pending.values())} pending pairs over {len(pending)} scenarios, {len(todo)} objects -> '
                f'{len(batches)} batches {[len(b["names"]) for b in batches]} (transparent: {sorted(n for n in todo if info[n]["tr"])[:20]})')

    # ---- light-link collections of every light (a joined bake object joins the ones that hold its members' originals) ------------------------
    def ll_cols_of(scenario):
        cols = {}
        for lo in scenario[3]:                                          # only the scenario's own lights are in the scene (stock links for every light
                                                                        # of the collection; links for absent lights change nothing)
            ll = getattr(lo, "light_linking", None)
            if ll is None:
                continue
            for c in (ll.receiver_collection, ll.blocker_collection):
                if c is not None:
                    cols[c.name] = c
        return list(cols.values())

    def ll_state(c, name):
        direct = [o.name for o in c.objects]
        if name in direct:
            return c.collection_objects[direct.index(name)].light_linking.link_state
        return 'INCLUDE' if name in set(o.name for o in c.all_objects) else None

    # ---- 4. bake: per batch, per scenario, one Cycles bake per join group -------------------------------------------------------------------
    blanks = {}
    for bi, b in enumerate(batches):
        names = b["names"]
        tb = time.time()
        made_mats, made_imgs, made_groups = [], [], []
        for n in names:
            d = info[n]
            dup = d["dup"]
            img = bpy.data.images.new(f'TCBB.Bake.{bi}.{n}', d["bw"], d["bh"], alpha=True, float_buffer=True)
            made_imgs.append(img)
            if (d["bw"], d["bh"]) not in blanks:
                blanks[(d["bw"], d["bh"])] = (bpy.data.images.new(f'TCBB.Albedo.{d["bw"]}x{d["bh"]}', d["bw"], d["bh"], alpha=True, float_buffer=True),
                                              bpy.data.images.new(f'TCBB.Normal.{d["bw"]}x{d["bh"]}', d["bw"], d["bh"], alpha=True, float_buffer=True))
            alb, nrm = blanks[(d["bw"], d["bh"])]
            d["img"], d["alb"], d["nrm"] = img, alb, nrm
            ctx = _member_ctx(dup)
            left, memo = set(), {}
            for sl in dup.material_slots:
                if sl.material is None:
                    continue
                mat = sl.material.copy()
                made_mats.append(mat)
                sl.material = mat
                nt = mat.node_tree
                left |= _rewrite(nt, ctx, made_groups, memo)
                node_uvmap = nt.nodes.get("VLM_UVMapNode") or nt.nodes.new(type='ShaderNodeAttribute')
                node_uvmap.attribute_name = 'UVMap'
                node_uvmap.name = "VLM_UVMapNode"
                for nm_, im_ in (("VLM_BakeImage", img), ("VLM_AlbedoImage", alb), ("VLM_NormalImage", nrm)):
                    ti = nt.nodes.get(nm_) or nt.nodes.new("ShaderNodeTexImage")
                    ti.name = nm_
                    ti.image = im_
                    if not any(lk.to_node == ti for lk in node_uvmap.outputs[0].links):
                        nt.links.new(node_uvmap.outputs[0], ti.inputs[0])
                nt.nodes.active = nt.nodes.get("VLM_BakeImage")
            dup.data.uv_layers['UVMap'].active = True
            d["needs_active"] = sorted(left)
            if left:
                logger.info(f'. TC batch-bake: {n} keeps object-dependent shading {sorted(left)}: it will be the active object of its join group')
        stats["t_setup"] += time.time() - tb

        n_bake_pairs = 0
        for i in sorted(pending):
            reached = [n for n in names if n in pending[i]]
            if not reached:
                continue
            scenario = light_scenarios[i]
            name, is_lightmap, light_col, lights = scenario
            t0 = time.time()
            # join groups: same light-link state for the scenario's lights; at most one 'needs_active' member, which leads its group
            cols = ll_cols_of(scenario)
            keyed = {}
            for n in reached:
                keyed.setdefault(tuple((c.name, ll_state(c, n)) for c in cols), []).append(n)
            groups = []
            for key, ns in keyed.items():
                heads = [n for n in ns if info[n]["needs_active"]]
                rest = [n for n in ns if not info[n]["needs_active"]]
                gs = [[h] for h in heads] or [[]]
                for k_, n in enumerate(rest):
                    gs[k_ % len(gs)].append(n)
                groups += [(key, g) for g in gs if g]
            joined, hold = [], []
            for key, g in groups:
                head = info[g[0]]["dup"]
                copies = []
                for n in g:
                    c_ = info[n]["dup"].copy()
                    c_.data = info[n]["dup"].data.copy()
                    render_col.objects.link(c_)
                    copies.append(c_)
                if len(copies) > 1:
                    with context.temp_override(scene=scene, view_layer=scene.view_layers[0], active_object=copies[0], object=copies[0],
                                               selected_objects=copies, selected_editable_objects=copies):
                        bpy.ops.object.join()
                j = copies[0]
                j.data.uv_layers['UVMap'].active = True
                hn = head.name                                          # the bake object carries the head duplicate's name (Object Info Random etc.)
                head.name = hn + ".vlmhold"
                j.name = hn
                hold.append((head, hn))
                for c, state in zip(cols, (s for _, s in key)):
                    if state is not None:
                        c.objects.link(j)
                        c.collection_objects[len(c.objects) - 1].light_linking.link_state = state
                joined.append((j, g))
            for n in reached:
                o, mk = info[n]["obj"], info[n]["obj"].vlmSettings.bake_mask
                if o.name in indirect_col.objects:
                    indirect_col.objects.unlink(o)
                if mk is not None and mk.name not in render_col.objects:
                    render_col.objects.link(mk)
            stats["t_join"] += time.time() - t0
            state, restore_func = RB.setup_light_scenario(scene, depsgraph, camera_object, scenario, info[reached[0]]["mask"], render_col)
            elapsed = time.time() - start_time
            done = n_skipped + n_performed + n_existing
            msg = (f". TC batch {bi + 1}/{len(batches)}: baking {len(reached)} objects in {len(joined)} bake calls for '{name}' ({i + 1}/{len(light_scenarios)}). "
                   f"Progress is {done / max(n_total_render, 1):5.2%}, elapsed: {vlm_utils.format_time(elapsed)}")
            if n_performed > 0:
                msg += f', remaining: {vlm_utils.format_time((n_total_render - done) * elapsed / n_performed)} for {n_total_render - done} renders'
            logger.info(msg)
            if state:
                scene.render.image_settings.file_format = 'OPEN_EXR'
                scene.render.image_settings.color_mode = 'RGB' if is_lightmap else 'RGBA'
                scene.render.image_settings.exr_codec = 'ZIP'
                scene.render.image_settings.color_depth = '16'
                t0 = time.time()
                for j, g in joined:
                    with context.temp_override(scene=scene, active_object=j, selected_objects=[j]):
                        scene.render.bake.view_from = 'ACTIVE_CAMERA'
                        scene.cycles.use_denoising = False
                        bpy.ops.object.bake(type='COMBINED', margin=padding, use_selected_to_active=False, use_clear=True)
                    stats["bake_calls"] += 1
                stats["t_bake"] += time.time() - t0
                stats["scenario_bakes"] += 1
                restore_func(state)
            # scene back to the stock baseline
            for j, g in joined:
                for c in list(j.users_collection):
                    c.objects.unlink(j)
                me = j.data
                bpy.data.objects.remove(j)
                bpy.data.meshes.remove(me)
            for head, hn in hold:
                head.name = hn
            for n in reached:
                o, mk = info[n]["obj"], info[n]["obj"].vlmSettings.bake_mask
                if o.name not in indirect_col.objects:
                    indirect_col.objects.link(o)
                if mk is not None and mk.name in render_col.objects:
                    render_col.objects.unlink(mk)
            if not state:                                               # cannot happen (reached), stock semantics anyway
                n_skipped += len(reached)
                continue
            for n in reached:
                d = info[n]
                t0 = time.time()
                render_path_denoise = f'{bakepath}{name} - Bake - {n}'
                with context.temp_override(scene=denoise_scene):
                    dn_out.format.color_mode = 'RGB' if is_lightmap else 'RGBA'
                    dn_image.image = d["img"]
                    dn_normal.image = d["nrm"]
                    dn_albedo.image = d["alb"]
                    RB.configure_file_output_node_52(dn_out, socket_name='Image', directory=os.path.dirname(bpy.path.abspath(render_path_denoise)),
                                                     file_name=os.path.basename(render_path_denoise), file_format='OPEN_EXR',
                                                     color_mode='RGB' if is_lightmap else 'RGBA', color_depth='16', exr_codec='ZIP', use_file_extension=False)
                    bpy.ops.render.render(use_viewport=False, write_still=False)
                    _find_denoise_output(bpy.path.abspath(render_path_denoise))
                stats["t_denoise"] += time.time() - t0
                t0 = time.time()
                # influence map: EEVEE render of the duplicate with the raw bake as emission (stock code)
                dup2 = d["dup"].copy()
                dup2.data = dup2.data.copy()
                for poly in dup2.data.polygons:
                    poly.material_index = 0
                dup2.data.materials.clear()
                mat = bpy.data.materials.new(name)
                mat.use_nodes = True
                nodes = mat.node_tree.nodes
                nodes.clear()
                links = mat.node_tree.links
                node_emission = nodes.new('ShaderNodeEmission')
                node_transparent = nodes.new('ShaderNodeBsdfTransparent')
                node_add = nodes.new('ShaderNodeAddShader')
                node_output = nodes.new(type='ShaderNodeOutputMaterial')
                node_tex = nodes.new(type='ShaderNodeTexImage')
                node_tex.image = d["img"]
                node_uv = nodes.new(type='ShaderNodeUVMap')
                node_uv.uv_map = 'UVMap'
                links.new(node_uv.outputs[0], node_tex.inputs[0])
                links.new(node_tex.outputs[0], node_emission.inputs[0])
                links.new(node_tex.outputs[1], node_emission.inputs[1])
                links.new(node_emission.outputs[0], node_add.inputs[0])
                links.new(node_transparent.outputs[0], node_add.inputs[1])
                links.new(node_add.outputs[0], node_output.inputs[0])
                RB.set_material_surface_render_method(mat, 'BLEND')
                dup2.data.materials.append(mat)
                mask_scene.render.filepath = f'{bakepath}{name} - Influence - {n}.exr'
                mask_scene.collection.objects.link(dup2)
                mask_scene.render.image_settings.file_format = "OPEN_EXR"
                mask_scene.render.image_settings.color_mode = 'RGB'
                mask_scene.render.image_settings.exr_codec = 'DWAA'
                mask_scene.render.image_settings.color_depth = '16'
                bpy.ops.render.render(write_still=True, scene=mask_scene.name)
                mask_scene.collection.objects.unlink(dup2)
                mask_scene.render.image_settings.file_format = "PNG"
                bpy.data.materials.remove(mat)
                me2 = dup2.data
                bpy.data.objects.remove(dup2)
                bpy.data.meshes.remove(me2)
                stats["t_influence"] += time.time() - t0
                n_performed += 1
                n_bake_pairs += 1
            stats["pairs"] += len(reached)
            logger.info(f'. TC batch scenario done: {name} ({len(reached)} objects, {len(joined)} bake calls, elapsed {vlm_utils.format_time(time.time() - start_time)}, '
                        f'performed {n_performed}, skipped {n_skipped}, cached {n_existing})')
        for m in made_mats:
            bpy.data.materials.remove(m)
        for g in made_groups:
            bpy.data.node_groups.remove(g)
        for im_ in made_imgs:
            bpy.data.images.remove(im_)
        stats["batches"].append(dict(objects=names, pairs=n_bake_pairs, seconds=round(time.time() - tb, 1),
                                     needs_active={n: info[n]["needs_active"] for n in names if info[n]["needs_active"]}))
        logger.info(f'. TC batch {bi + 1}/{len(batches)} done: {len(names)} objects, {n_bake_pairs} pairs in {time.time() - tb:.1f} s')

    for alb, nrm in blanks.values():
        bpy.data.images.remove(alb)
        bpy.data.images.remove(nrm)
    for d in info.values():
        me = d["dup"].data
        bpy.data.objects.remove(d["dup"])
        if me.users == 0:
            bpy.data.meshes.remove(me)
    stats["seconds"] = round(time.time() - t_run, 1)
    LAST.clear()
    LAST.update(stats)
    logger.info(f'TC batch-bake finished: {stats["pairs"]} pairs in {stats["scenario_bakes"]} scenarios / {stats["bake_calls"]} bake calls, {stats["seconds"]} s '
                f'(setup {stats["t_setup"]:.0f} s, aoi {stats["t_aoi"]:.0f} s, join {stats["t_join"]:.0f} s, bake {stats["t_bake"]:.0f} s, '
                f'denoise {stats["t_denoise"]:.0f} s, influence {stats["t_influence"]:.0f} s)')
    return fallback, n_performed, n_skipped, n_existing
