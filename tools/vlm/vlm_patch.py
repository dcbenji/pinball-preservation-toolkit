"""Skill copy (canonical from 2026-10-06; source TableC/blender/scripts/tc_bake2k_vlmpatch.py, which TC keeps using). Table-agnostic:
"TC" in names/log lines/cache file names is only a tag (kept so --resume caches stay valid). README.md in this folder.

Runtime patches of the INSTALLED VLM (vpx_lightmapper 3.0.21) for the TC 2k test bake.  The addon files on disk are never touched:
the patched source of vlm_render_baker.py is exec'd into the already loaded module (so the Mac and render-pc installs stay identical).

    import vlm_patch as VP;  VP.apply()           # after addon_utils.enable("vpx_lightmapper")

Patches (each is a literal text replacement that must match exactly once; apply() raises if the addon changed):
  1. denoise output name (use_bake path, vlm_render_baker.py l.1113): the installed code renames '<name>0001.exr', but Blender 5.2's File
     Output node writes '<name>Image' (TB's vlm-member-test found the same and shimmed it on its deployed copy). The groups path already
     resolves the name robustly; the use_bake path would die with FileNotFoundError on the very first (object, scenario) pair.
  2. area-light area-of-influence: get_light_influence_radius() only knows POINT / SPOT lights, so every scenario with an AREA light
     (all 68 insert / flash scenarios: LED area + Spread spot) returns the full frame and every use_bake object is baked for every one of
     them (gotchas "AREA lights ... get none"). Here an AREA light gets the point-light formula with its own watts, radius x AREA_SCALE
     (an area emitter is ~4x brighter along its normal than a point light of the same watts => x2 radius). Lights whose emission Strength
     is driven by a node tree stay unsupported (full frame), as for VLM itself.
  3. one log line per finished use_bake object (elapsed, performed / skipped / cached counters) so the run's pace can be read from vlm.log.
  4. light-link loop (use_bake path): VLM iterates `receiver_collection.all_objects` while it LINKS the bake duplicate into that same
     collection; Blender rebuilds the all_objects cache on link and the running iterator can then yield None -> AttributeError
     "'NoneType' object has no attribute 'name'" -> run_with_logger -> render_all_groups returns CANCELLED (bake2k worker 0 on TT_Top,
     2026-10-05 03:50; reproduced on TB_Disc in a standalone loop, memory-layout dependent, so it can hit any receiver object). It also
     copied link_state by an all_objects index into collection_objects (direct members only). Patched: snapshot the direct members,
     link once, copy the state of the matching CollectionObject.
  5. colour-attr-strip (vlm_meshes_baker.py, before the UV-layer cleanup ~l.242): VLM adds its white seam-fading layer only
     `if not bake_mesh.vertex_colors` (l.406). Any source object with its own colour attribute (TC: 43 Parts washers etc. and 42 PF
     inserts carry 'Col') stops that, the join fills 0 for every other object, and the nestmap shader multiplies each texel by that
     seam value (vlm_nest.py l.620/745) -> BM.Parts all black in bake2k (DIAG.md item 1). Patched: strip every colour attribute from
     each dup before the join, so the white layer is always added.
  6. flasher-height (vlm_export.py l.281): `item_data.skip(-4)` before `put_float(-2800)` steps back over the tag NAME, so -2800
     overwrote the 4 bytes 'FHEI' and the height kept its value: baked flashers stay visible at VPX's default 50 (bake2k: 23 of
     32, the l10-l12 grid and the Flasherflash9 disc; DIAG.md items 3-4). Patched: drop the skip, write the value.
     Patches 5-6 live in other modules: apply_post() (called by apply()) execs patched sources of vlm_meshes_baker / vlm_export.
  7. insert-reach (use_bake path, stock loop + batch-bake): AOI is a 2D test (light sphere projected on the object's camera mask, no depth,
     no occlusion), so an insert LED under the playfield "reaches" every object drawn over its circle: bake2k baked 4,089 insert pairs,
     ~49 objects per insert, 75 % of them pruned to nothing. For scenarios named I-* a pair is skipped (logged as "no influence") when
       far:      every light is farther (3D, light centre -> nearest evaluated vertex) than k_class x r0, r0 = sqrt(0.0254 W / 0.01)
                 (VLM's point radius, no area x2); class 'metal' (Principled Metallic >= 0.5 or textured, or a chrome/steel/metal...
                 material / node-group name) k = 1.7, 'diffuse' k = 1.4; or
       occluded: the scenario has a light under the playfield (z < 0: the insert LED) and every ray from a light sample (centre + area corners /
                 soft radius) to 300 object vertices hits OPAQUE VLM.Bake geometry first (transmissive parts - non-opaque collections, alpha / transmission / glass materials - let light through).
     Calibrated on the bake2k EXRs (ladder/L2-REACH.md): skips 525 of 4,089, loses 18 near-black lightmap pieces (influence max <= 0.115,
     <= 62 px over 0.01). REACH holds the numbers; REACH_STATS counts the decisions.
  8. aoi-override: a light object (or its data) with the custom property `vlm_aoi_radius_in` (inches) uses that radius as its area of
     influence everywhere (groups and use_bake, any light type, any scenario) and as its insert reach, winning over the stock formula,
     the AREA x2 rule and the per-class reach. (`enable_aoi` off still means full frame.)
  9. influence-first (use_bake path, stock loop + batch-bake, runner --influence-first on): before any use_bake bake, one low-res / low-spp Cycles
     camera render per non-overlapping set of use_bake objects with a light group per lightmap scenario stands in for VLM's per-pair Influence
     render; pairs under INFL['factor'] x lm_threshold are not baked (no files: the meshes step prunes them the same way). ladder/INFLUENCE-FIRST.md.
 10. meshes-numpy (vlm_meshes_baker.py, opt-in: apply(meshes_numpy=True) / apply_post(meshes_numpy=True), runner --meshes-numpy on): the
     lightmap loop copied every bake mesh (Parts 221k tris) per scenario x target, shade_flat + EDIT mode, then walked the 131x256 prune map
     pixel by pixel in Python, before learning that ~96 % of the pairs keep nothing. Per target the visibility map becomes a CSR
     (pixel -> faces, numpy) once; per scenario the influence maps become arrays once; per pair the stock rule
       hdr = max G over visible pixels with G > thr;  tagged = faces f in vis(px), G(px) > thr, R_{group(f)}(px) > thr
     is evaluated in numpy and the pair is dropped BEFORE any copy when hdr <= 2 thr or nothing is tagged (stock unlinks those anyway).
     Kept pairs run the stock copy / shade_flat / neighbour ring / seam colours / delete unchanged, with the tags handed in. A dropped pair
     still does the stock side effects that reach the result: the pending shade_flat of the previous kept LM (stock's shade_flat acts on
     the view layer selection, one pair late) and get_material() for names long enough to be truncated. NP_VERIFY = True also runs the
     stock tag loop per pair and counts disagreements (TC night2k: 14,647 pairs, 0). 2 h 21 -> 18.6 min, same 565 LMs; only the mesh
     DATABLOCK names of LMs differ (fewer .NNN copies made). TableC/blender/ladder/MESHES-NUMPY.md.
 11. objslot_fix() (opt-in, see below).
 12. modapply_fix() / modapply_check(): the use_bake paths' modifier_apply on the bake duplicate returns CANCELLED in
     background 5.2 (override lacks object=dup, selected_editable_objects=[dup]) and the bake uses the base mesh / UVs. Fixed at runtime,
     non-FINISHED is logged and raised by modapply_check(). gotchas.md "VLM's use_bake bake silently drops the bake duplicate's modifiers".
"""
import inspect
import math

import numpy as np

AREA_SCALE = 2.0
AOI_OVERRIDE_PROP = "vlm_aoi_radius_in"
# patch 7: insert reach per material class (k x r0, floor in inches); scenario name prefixes it applies to. Calibrated in ladder/L2-REACH.md.
REACH = {"prefixes": ("I-",), "metal": (1.7, 0.0), "diffuse": (1.4, 0.0), "under_z": 0.0, "samples": 300}

_R1_OLD = """                        os.rename(bpy.path.abspath(f'{render_path_denoise}0001.exr'), bpy.path.abspath(f'{render_path_denoise}.exr'))
"""
_R1_NEW = """                        # TC patch 1 (Blender 5.2 File Output naming): find what the compositor wrote, normalise it to '<name>.exr'
                        _p = bpy.path.abspath(render_path_denoise)
                        _src = next((c for c in (f'{_p}0001.exr', f'{_p}Image0001.exr', f'{_p}Image.exr', f'{_p}Image', f'{_p}0001', f'{_p}Image0001') if os.path.isfile(c)), None)
                        if _src is None:
                            import glob as _glob
                            _c = [c for c in _glob.glob(_glob.escape(_p) + '*') if c != _p + '.exr' and not c.lower().endswith(('.png', '.webp'))]
                            _src = max(_c, key=os.path.getmtime) if _c else None
                        if _src is None:
                            raise RuntimeError(f'TC patch: compositor denoise output for {_p} not found')
                        os.replace(_src, f'{_p}.exr')
"""

_R2_OLD = """        if light.data.type == 'POINT' or light.data.type == 'SPOT':
            radius = light.data.shadow_soft_size
            power = emission_strength * light.data.energy
            threshold = vlm_utils.get_lm_threshold()
            aoi_radius = math.sqrt(0.0254 * power / threshold)
"""
_R2_NEW = """        if light.data.type == 'POINT' or light.data.type == 'SPOT' or (_TC_AOI_AREA and light.data.type == 'AREA'):
            radius = getattr(light.data, 'shadow_soft_size', 0.0)
            power = emission_strength * light.data.energy
            threshold = vlm_utils.get_lm_threshold()
            aoi_radius = math.sqrt(0.0254 * power / threshold) * (_TC_AOI_AREA_SCALE if light.data.type == 'AREA' else 1.0)
"""

_R8_OLD = """    if light.type == 'LIGHT':
        emission_strength = 0
"""
_R8_NEW = """    if light.type == 'LIGHT':
        _ov = _TC_AOI_OVERRIDE(light)  # TC patch 8: hand-set radius (inches) wins
        if _ov is not None:
            return (light.matrix_world @ mathutils.Vector((0,0,0)), _ov)
        emission_strength = 0
"""
_R7_OLD = """                state, restore_func = setup_light_scenario(scene, context.view_layer.depsgraph, camera_object, scenario, obj_mask, render_col)
"""
_R7_NEW = """                state, restore_func = (None, None) if _TC_REACH_SKIP(obj, scenario) else setup_light_scenario(scene, context.view_layer.depsgraph, camera_object, scenario, obj_mask, render_col)  # TC patch 7
"""

_R4_OLD = "                    if receiver_collection:\n                        for index, link_obj in enumerate(receiver_collection.all_objects):\n                            if link_obj.name == obj.name and dup.name not in receiver_collection.all_objects:  \n                                logger.info(f'Linking light for {obj.name} to Recevier Collection {receiver_collection.name}')\n                                light_linking_collections.append(receiver_collection)\n                                receiver_collection.objects.link(dup)\n                                receiver_collection.collection_objects[-1].light_linking.link_state = receiver_collection.collection_objects[index].light_linking.link_state\n"
_R4_NEW = "                    if receiver_collection:\n                        # TC patch 4: never iterate all_objects while linking into it (cache rebuild -> None); state from the matching direct member\n                        _direct = [o_.name for o_ in receiver_collection.objects]\n                        _all = set(o_.name for o_ in receiver_collection.all_objects)\n                        if obj.name in _all and dup.name not in _all:\n                            _state = receiver_collection.collection_objects[_direct.index(obj.name)].light_linking.link_state if obj.name in _direct else 'INCLUDE'\n                            logger.info(f'Linking light for {obj.name} to Recevier Collection {receiver_collection.name}')\n                            light_linking_collections.append(receiver_collection)\n                            receiver_collection.objects.link(dup)\n                            receiver_collection.collection_objects[len(_direct)].light_linking.link_state = _state\n"

_R3_OLD = """        bpy.data.images.remove(bake_img_normal)
"""
_R3_NEW = """        bpy.data.images.remove(bake_img_normal)
        logger.info(f'. TC bake object done: {obj.name} (elapsed {vlm_utils.format_time(time.time() - start_time)}, performed {n_render_performed}, skipped {n_skipped}, cached {n_existing})')
"""


def aoi_override(light):
    """Patch 8: the hand-set area-of-influence radius in metres, or None."""
    for holder in (light, getattr(light, "data", None)):
        if holder is not None:
            try:
                v = holder.get(AOI_OVERRIDE_PROP)
            except TypeError:
                v = None
            if v is not None:
                return max(0.0, float(v)) * 0.0254
    return None


def _light_r0(light):
    """VLM's point-light radius (metres) for this light's watts, or None if its strength is node-driven."""
    e = 1.0
    if light.data.use_nodes and light.data.node_tree:
        st = []
        for n in light.data.node_tree.nodes:
            if n.bl_idname == "ShaderNodeEmission":
                if n.inputs["Strength"].is_linked:
                    return None
                st.append(n.inputs["Strength"].default_value)
        if st:
            e = sum(st)
    w = e * light.data.energy
    return math.sqrt(0.0254 * w / 0.01) if w > 0 else 0.0


_METAL_WORDS = ("chrome", "steel", "metal", "nickel", "brass", "alumin", "silver", "zinc", "iron")


def material_class(obj):
    """'metal' if any material looks like shiny metal (keeps the generous reach for reflections), else 'diffuse'."""
    for slot in obj.material_slots:
        m = slot.material
        if m is None:
            continue
        if any(w in m.name.lower() for w in _METAL_WORDS):
            return "metal"
        if m.use_nodes and m.node_tree:
            for n in m.node_tree.nodes:
                if n.bl_idname == "ShaderNodeBsdfPrincipled" and (n.inputs["Metallic"].is_linked or n.inputs["Metallic"].default_value >= 0.5):
                    return "metal"
                if n.bl_idname == "ShaderNodeGroup" and n.node_tree and any(w in n.node_tree.name.lower() for w in _METAL_WORDS):
                    return "metal"
    return "diffuse"


_TR_NODES = {"BSDF_TRANSPARENT", "HOLDOUT", "BSDF_GLASS", "BSDF_REFRACTION", "BSDF_TRANSLUCENT"}


def _tree_transmissive(t, seen):
    if t is None or t.name in seen:
        return False
    seen.add(t.name)
    for n in t.nodes:
        if n.type in _TR_NODES:
            return True
        if n.type == "BSDF_PRINCIPLED":
            for k, bad in (("Alpha", lambda v: v < 1.0), ("Transmission Weight", lambda v: v > 0.0), ("Transmission", lambda v: v > 0.0)):
                sk = n.inputs.get(k)
                if sk is not None and (sk.is_linked or bad(sk.default_value)):
                    return True
        if n.type == "GROUP" and _tree_transmissive(n.node_tree, seen):
            return True
    return False


def transmissive(obj, bake_col):
    """Light may pass: a non-opaque VLM collection, or any material with alpha / transmission / glass / translucent / holdout (deliberately broad)."""
    for c in bake_col.children:
        if obj.name in c.all_objects and not getattr(c.vlmSettings, "is_opaque", True):
            return True
    return any(sl.material is not None and sl.material.use_nodes and _tree_transmissive(sl.material.node_tree, set()) for sl in obj.material_slots)


_GEOM = {}          # use_bake object name -> (KDTree of world vertices, class, sample points)
_OCC = {}           # 'bvh', 'owner', 'ids': opaque blockers of VLM.Bake (built once per process, at the first insert pair)
REACH_STATS = {"skipped_far": 0, "skipped_occluded": 0, "kept": 0}


def _world_verts(obj, dg):
    import numpy as np
    ev = obj.evaluated_get(dg)
    try:
        me = ev.to_mesh()
    except Exception:
        return None, None, None
    if me is None:
        return None, None, None
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    m = np.array(obj.matrix_world)
    w = co @ m[:3, :3].T + m[:3, 3]
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, np.int32)
    me.loop_triangles.foreach_get("vertices", tri)
    ev.to_mesh_clear()
    return w, tri.reshape(-1, 3), True


def _occluders():
    if not _OCC:
        import bpy
        import numpy as np
        from mathutils.bvhtree import BVHTree
        dg = bpy.context.evaluated_depsgraph_get()
        bake_col = bpy.data.collections["VLM.Bake"]
        V, P, owner, ids = [], [], [], {}
        base = 0
        for o in bake_col.all_objects:
            # hide_from_others objects are in nobody else's scene (TC toys, turntable pose copies at other angles): not occluders
            if o.type not in ("MESH", "CURVE") or transmissive(o, bake_col) or o.vlmSettings.hide_from_others:
                continue
            w, tri, ok = _world_verts(o, dg)
            if not ok or not len(tri):
                continue
            ids[o.name] = len(ids)
            V.append(w)
            P.append(tri + base)
            owner.append(np.full(len(tri), ids[o.name], np.int32))
            base += len(w)
        V = np.concatenate(V)
        P = np.concatenate(P)
        _OCC["bvh"] = BVHTree.FromPolygons(V.tolist(), P.tolist(), all_triangles=True)
        _OCC["owner"] = np.concatenate(owner)
        _OCC["ids"] = ids
        print(f"TC insert-reach: occluder BVH {len(P)} tris from {len(ids)} opaque VLM.Bake objects", flush=True)
    return _OCC


def _geom(obj):
    g = _GEOM.get(obj.name)
    if g is None:
        import bpy
        import random
        from mathutils import Vector
        from mathutils.kdtree import KDTree
        w, _tri, ok = _world_verts(obj, bpy.context.evaluated_depsgraph_get())
        kd = KDTree(len(w) if ok else 0)
        if ok:
            for i, p in enumerate(w):
                kd.insert(p, i)
        kd.balance()
        idx = list(range(len(w) if ok else 0))
        random.Random(1).shuffle(idx)
        g = _GEOM[obj.name] = (kd, material_class(obj), [Vector(w[i]) for i in idx[:REACH["samples"]]])
    return g


def _light_points(light):
    from mathutils import Vector
    c = light.matrix_world.translation.copy()
    pts = [c]
    if light.data.type == "AREA":
        sx = light.data.size / 2
        sy = (light.data.size_y if light.data.shape in ("RECTANGLE", "ELLIPSE") else light.data.size) / 2
        pts += [light.matrix_world @ Vector(d) for d in ((sx, 0, 0), (-sx, 0, 0), (0, sy, 0), (0, -sy, 0), (sx * .7, sy * .7, 0), (-sx * .7, -sy * .7, 0))]
    elif getattr(light.data, "shadow_soft_size", 0) > 0:
        r = light.data.shadow_soft_size
        pts += [c + Vector(d) for d in ((r, 0, 0), (-r, 0, 0), (0, r, 0), (0, -r, 0), (0, 0, r))]
    return pts


def _sees(obj, light, samples):
    """Any unobstructed ray (opaque VLM.Bake geometry only; transmissive parts let it through) from a light sample to an object sample."""
    occ = _occluders()
    tid = occ["ids"].get(obj.name)
    for lp in _light_points(light):
        for p in samples:
            d = p - lp
            dist = d.length
            if dist < 1e-6:
                return True
            dn = d / dist
            _loc, _nor, fi, _hd = occ["bvh"].ray_cast(lp + dn * 1e-5, dn, dist - 2e-4)
            if fi is None or (tid is not None and occ["owner"][fi] == tid):
                return True
    return False


def reach_skip(obj, scenario):
    """Patch 7: True = skip this (use_bake object, insert scenario) pair (ladder/L2-REACH.md):
         far:      every light of the scenario is farther (3D, nearest vertex) than its reach = k_class x r0 (or its hand-set radius), or
         occluded: the scenario has a light under the playfield (z < REACH['under_z']) and no light sample has an unobstructed ray to any
                   object sample (lights with a hand-set radius always count as seeing)."""
    name, is_lightmap, light_col, lights = scenario
    if not REACH or not is_lightmap or light_col.vlmSettings.world or not name.startswith(tuple(REACH["prefixes"])):
        return False
    lights = list(lights)
    if not lights or any(l.type != "LIGHT" or not l.vlmSettings.enable_aoi for l in lights):
        return False                                    # emissive meshes / AOI off: no rule
    kd, cls, samples = _geom(obj)
    if not samples:
        return False
    k, floor_in = REACH[cls]
    near, manual = [], False
    for light in lights:
        reach = aoi_override(light)
        manual = manual or reach is not None
        if reach is None:
            r0 = _light_r0(light)
            if r0 is None:
                return False                            # node-driven strength: VLM bakes it full frame, so do we
            reach = max(k * r0, floor_in * 0.0254)
        d = kd.find(light.matrix_world.translation)[2]
        if d is None or d <= reach:
            near.append(light)
    if not near:
        REACH_STATS["skipped_far"] += 1
        return True
    if not manual and any(l.matrix_world.translation.z < REACH["under_z"] for l in lights) and not any(_sees(obj, l, samples) for l in lights):
        REACH_STATS["skipped_occluded"] += 1
        return True
    REACH_STATS["kept"] += 1
    return False


# ---- patch 9: influence-first ----------------------------------------------------------------------------------------------------------------
# VLM's per-pair Influence image is an EEVEE render of the finished bake used as emission, so it cannot come before the bake. Its stand-in: per
# render set (use_bake objects whose dilated camera masks do not overlap; hide_from_others objects alone) ONE low-res, low-spp Cycles camera render
# with one light group per lightmap scenario. The members are camera-visible copies whose material is, for camera rays only, Add(original,
# Transparent): every layer of the object adds up along the ray like the EEVEE influence render; other rays see the original material and the
# scene is the bake's (other objects indirect_only). A pair is skipped when the max channel over the object's mask stays under
# factor x lm_threshold (scenarios named I-* only). Skipped pairs write no files, which is exactly what the meshes step reads for a pruned pair (no 'Influence - <obj>' ->
# no face of that object is kept; the global map only loses values under the threshold). Calibration: ladder/INFLUENCE-FIRST.md.
# factor 0.1: the proxy reads ~2x under the real influence (median) and misses only near-black 1-7 px pieces there; 1024 spp with all light groups
# in ONE render per set beats more renders with fewer groups (Cycles splits its light samples among all lights; the sync is the cost).
INFL = {"factor": 0.1, "res_pct": 50, "spp": 1024, "chunk": 96, "prefixes": ("I-",)}
INFL_STATS = {"candidates": 0, "skipped": 0, "renders": 0, "seconds": 0.0, "cached_skips": 0, "used": 0}
CALIBRATE = None        # path: compute the proxy for EVERY pair (no cache, no reach), dump {scenario|object: max} there and stop the render step
_IF_SKIP = set()        # (scenario name, object name)
DEBUG_ONLY = None       # set of object names: evaluate only these (debugging)
DEBUG_KEEP = None       # folder: keep the light-group EXRs of the proxy renders there (debugging)
_REACH_DEC = {}         # (scenario name, object name) -> patch 7 decision, made once
_BASE_REACH = None


def _wrap_material(m, made):
    """Copy of m that, for CAMERA rays only, is Add(shading, Transparent): every layer of the object adds up along the ray like the EEVEE
    influence render. shading = the original on front faces; on back faces a white Translucent BSDF: a bake lights a face from its OWN side
    (its normal is never turned toward the camera), and Cycles culls lights behind a camera-facing back face, so the lit far side would read
    black. White translucent = an upper bound of the diffuse light on that side (conservative); other rays see the original material."""
    if m is None or not m.use_nodes or m.node_tree is None:
        return m
    if m.name in made:
        return made[m.name]
    m2 = made[m.name] = m.copy()
    nt = m2.node_tree
    out = nt.get_output_node('CYCLES')
    if out is None or not out.inputs['Surface'].is_linked:
        return m2
    src = out.inputs['Surface'].links[0].from_socket
    N = nt.nodes.new
    lp, geo, tl = N('ShaderNodeLightPath'), N('ShaderNodeNewGeometry'), N('ShaderNodeBsdfTranslucent')
    tl.inputs['Color'].default_value = (1.0, 1.0, 1.0, 1.0)
    side, cam = N('ShaderNodeMixShader'), N('ShaderNodeMixShader')
    nt.links.new(geo.outputs['Backfacing'], side.inputs[0])
    nt.links.new(src, side.inputs[1])
    nt.links.new(tl.outputs[0], side.inputs[2])
    add, tr = N('ShaderNodeAddShader'), N('ShaderNodeBsdfTransparent')
    nt.links.new(side.outputs[0], add.inputs[0])
    nt.links.new(tr.outputs[0], add.inputs[1])
    nt.links.new(lp.outputs['Is Camera Ray'], cam.inputs[0])
    nt.links.new(src, cam.inputs[1])
    nt.links.new(add.outputs[0], cam.inputs[2])
    nt.links.new(cam.outputs[0], out.inputs['Surface'])
    return m2


def _clear_lightgroups(vl):
    for g in list(vl.lightgroups):
        vl.lightgroups.remove(g)


def _if_hook(obj, scenario):
    """Replaces RB._TC_REACH_SKIP when influence-first is on (both the stock loop and batch-bake call it): patch 7 first, then patch 9."""
    k = (scenario[0], obj.name)
    r = _REACH_DEC[k] if k in _REACH_DEC else _BASE_REACH(obj, scenario)
    if r:
        return True
    if k in _IF_SKIP:
        INFL_STATS["used"] += 1
        return True
    return False


def influence_first(L):
    """Patch 9, called at the top of the use_bake section with render_all_groups' locals. Fills _IF_SKIP. Never raises (except CALIBRATE):
    on any error the pairs it did not decide are simply baked (stock behaviour)."""
    import glob
    import json
    import os
    import sys
    import time
    import bpy
    import numpy as np
    from PIL import Image
    RB = sys.modules["vpx_lightmapper.vlm_render_baker"]
    log = RB.logger.info
    t_start = time.time()
    scene, render_col, indirect_col, bake_col = L["scene"], L["render_col"], L["indirect_col"], L["bake_col"]
    bakepath, mask_path = bpy.path.abspath(L["bakepath"]), bpy.path.abspath(L["mask_path"])
    thr = RB.vlm_utils.get_lm_threshold()
    key = f"{getattr(RB, '_TC_PATCHED', '')} | {sorted(INFL.items())}"
    decided = set()                                                        # pairs already evaluated by any process of this run (resume, shards)
    if not CALIBRATE:
        for f in glob.glob(os.path.join(bakepath, "tc_inflfirst-*.json")):
            try:
                j = json.load(open(f))
                if j.get("key") == key:
                    for a, b, v in j["values"]:
                        decided.add((a, b))
                        if v < INFL["factor"] * thr:
                            _IF_SKIP.add((a, b))
            except Exception:                                              # noqa: BLE001
                pass
        for f in glob.glob(os.path.join(bakepath, "tc_batch_noinfluence-*.json")):   # batch-bake's AOI skips: nothing to decide there
            try:
                j = json.load(open(f))
                if j.get("key") == str(getattr(RB, "_TC_PATCHED", "stock")):
                    decided.update(tuple(x) for x in j.get("skips", []))
            except Exception:                                              # noqa: BLE001
                pass
        INFL_STATS["cached_skips"] = len(_IF_SKIP)
    # a batch-bake shard worker decides only what it bakes: its scenarios (i % n == k) for batched objects, its own per-object fallbacks
    BBm = sys.modules.get("vlm_batchbake")
    shard = getattr(BBm, "SHARD", None) if BBm is not None and getattr(RB, "_TC_BATCH", None) is not None else None
    ffilter = getattr(BBm, "FALLBACK_FILTER", None) if shard is not None else None
    sidx = {s_[0]: i for i, s_ in enumerate(L["light_scenarios"])}

    def mine(o, s_):
        if shard is None:
            return True
        if o.vlmSettings.hide_from_others or o.vlmSettings.bake_normalmap:
            return ffilter is None or o.name in ffilter
        return sidx[s_[0]] % shard[1] == shard[0]
    scen = [s for s in L["light_scenarios"] if s[1] and not s[2].vlmSettings.world and s[3] and all(l.type == 'LIGHT' for l in s[3])
            and s[0].startswith(tuple(INFL["prefixes"]))]                 # inserts: 74 % of their pairs are pruned (GI 31 %, F 52 %)
    objs = [o for o in bake_col.all_objects if o.vlmSettings.use_bake and (DEBUG_ONLY is None or o.name in DEBUG_ONLY)]
    cand = {}                                                              # object name -> [scenarios]
    for o in objs:
        for s in scen:
            k = (s[0], o.name)
            if not CALIBRATE:
                if k in decided or not mine(o, s) or (os.path.exists(f'{bakepath}{s[0]} - Bake - {o.name}.exr') and os.path.exists(f'{bakepath}{s[0]} - Influence - {o.name}.exr')):
                    continue
                _REACH_DEC[k] = bool(_BASE_REACH(o, s))
                if _REACH_DEC[k]:
                    continue
            cand.setdefault(o.name, []).append(s)
    INFL_STATS["candidates"] += sum(len(v) for v in cand.values())
    log(f'\nTC influence-first: {INFL_STATS["candidates"]} candidate pairs over {len(cand)} objects ({len(_IF_SKIP)} cached skips)')

    # render sets: greedy first fit of the dilated 1024-px object masks (VLM's group rule); hide_from_others objects alone
    masks = {}
    ms = L["mask_scene"]
    for n in cand:
        p = f'{mask_path}{RB.vlm_utils.clean_filename(n)}.png'
        mw, mh = int(L["opt_mask_size"] * L["opt_ar"]), L["opt_mask_size"]
        if not os.path.exists(p) or Image.open(p).size != (mw, mh):     # VLM's object mask (EEVEE, 1024 high), written atomically like batch-bake
            keep_ms = (ms.render.resolution_x, ms.render.resolution_y, ms.render.filepath, ms.render.image_settings.file_format, ms.render.image_settings.color_mode)
            d = bpy.data.objects[n].copy()
            try:
                ms.render.resolution_x, ms.render.resolution_y = mw, mh
                ms.render.image_settings.file_format, ms.render.image_settings.color_mode = 'PNG', 'RGBA'
                ms.render.filepath = f'{p[:-4]}.vlmtmp{os.getpid()}.png'
                ms.collection.objects.link(d)
                bpy.ops.render.render(write_still=True, scene=ms.name)
                os.replace(bpy.path.abspath(ms.render.filepath), p)
            except Exception as e:                                         # noqa: BLE001
                log(f'TC influence-first: no object mask for {n} ({e!r}): its pairs are baked')
            finally:
                bpy.data.objects.remove(d)
                (ms.render.resolution_x, ms.render.resolution_y, ms.render.filepath, ms.render.image_settings.file_format,
                 ms.render.image_settings.color_mode) = keep_ms
        if os.path.exists(p):
            im = Image.open(p).convert("RGBA")
            for _ in range(L["opt_mask_pad"]):
                for d in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                    im.alpha_composite(im, d)
            masks[n] = np.asarray(im)[..., 3] > 0
    sets = []
    for n in sorted(masks, key=lambda k: -int(masks[k].sum())):
        if not bpy.data.objects[n].vlmSettings.hide_from_others:
            for st in sets:
                if not st["solo"] and not (st["acc"] & masks[n]).any():
                    st["names"].append(n)
                    st["acc"] |= masks[n]
                    break
            else:
                sets.append(dict(names=[n], acc=masks[n].copy(), solo=False))
        else:
            sets.append(dict(names=[n], acc=masks[n], solo=True))
    log(f'TC influence-first: {len(sets)} render sets {[len(s_["names"]) for s_ in sets]} ({len(cand) - len(masks)} objects without a mask: kept)')

    vl = scene.view_layers[0]
    tmp = os.path.join(bakepath, f'tc_inflfirst_tmp{os.getpid()}')
    keep = dict(pct=scene.render.resolution_percentage, spp=scene.cycles.samples, dn=scene.cycles.use_denoising, border=scene.render.use_border,
                world=scene.world, comp=scene.render.use_compositing, dsp=vl.cycles.denoising_store_passes, path=scene.render.filepath,
                lgs=[g.name for g in vl.lightgroups])
    made, values = {}, {}
    try:
        scene.render.resolution_percentage = INFL["res_pct"]
        scene.cycles.samples = INFL["spp"]
        scene.cycles.use_denoising = False
        scene.render.use_border = False
        scene.world = None
        scene.render.use_compositing = False
        vl.cycles.denoising_store_passes = False
        for si, st in enumerate(sets):
            names_ = sorted({s[0]: s for n in st['names'] for s in cand[n]}.items())
            for c0 in range(0, len(names_), INFL['chunk']):        # few light groups per render: Cycles shares its samples among all lights
                t0 = time.time()
                members = [bpy.data.objects[n] for n in st["names"]]
                my_scen = dict(names_[c0:c0 + INFL['chunk']])
                dups, ll_links, out_of_indirect, lights_in, lg_prev, colors = [], [], [], [], {}, []
                try:
                    for o in members:
                        d = o.copy()
                        for sl in d.material_slots:
                            m = sl.material
                            sl.link = 'OBJECT'
                            sl.material = _wrap_material(m, made)
                        render_col.objects.link(d)
                        dups.append(d)
                        if o.name in indirect_col.objects:
                            indirect_col.objects.unlink(o)
                            out_of_indirect.append(o)
                        for s in my_scen.values():                              # light linking: the copy joins every collection holding o, same state
                            for l in s[3]:
                                ll = getattr(l, "light_linking", None)
                                for c in ((ll.receiver_collection, ll.blocker_collection) if ll else ()):
                                    if c is None or d.name in c.objects or o.name not in set(x.name for x in c.all_objects):
                                        continue
                                    direct = [x.name for x in c.objects]
                                    state = c.collection_objects[direct.index(o.name)].light_linking.link_state if o.name in direct else 'INCLUDE'
                                    c.objects.link(d)
                                    c.collection_objects[len(direct)].light_linking.link_state = state
                                    ll_links.append((c, d))
                    _clear_lightgroups(vl)
                    for name, s in my_scen.items():
                        lg = name.replace(".", "_")
                        vl.lightgroups.add(name=lg)
                        if RB.vlm_utils.is_rgb_led(s[3]):
                            colors += [(l, tuple(l.data.color)) for l in s[3]]
                            for l in s[3]:
                                l.data.color = (1.0, 1.0, 1.0)
                        for l in s[3]:
                            lg_prev.setdefault(l.name, (l, l.lightgroup))
                            l.lightgroup = lg
                            if l.name not in render_col.objects:
                                render_col.objects.link(l)
                                lights_in.append(l)
                    # one compositor File Output per light group, each into its own folder (Blender 5.2 decorates the file names)
                    tree = RB.get_compositor_tree(scene, create=True, clear=True)
                    rl = tree.nodes.new("CompositorNodeRLayers")
                    rl.scene = scene
                    outdir = {}
                    for k_, name in enumerate(my_scen):
                        outdir[name] = os.path.join(tmp, str(k_))
                        os.makedirs(outdir[name], exist_ok=True)
                        out = tree.nodes.new("CompositorNodeOutputFile")
                        RB.configure_file_output_node_52(out, socket_name='Image', directory=outdir[name], file_name='p', file_format='OPEN_EXR',
                                                         color_mode='RGB', color_depth='16', exr_codec='ZIP', use_file_extension=False)
                        tree.links.new(rl.outputs[f'Combined_{name.replace(".", "_")}'], out.inputs[0])
                    scene.render.use_compositing = True
                    bpy.ops.render.render(write_still=False, scene=scene.name)
                    scene.render.use_compositing = False
                    INFL_STATS["renders"] += 1
                    import OpenImageIO as oiio
                    mres = None
                    for name in my_scen:
                        fs = [os.path.join(outdir[name], f) for f in os.listdir(outdir[name])]
                        if len(fs) != 1:
                            raise RuntimeError(f"light group output for {name}: {fs}")
                        inp = oiio.ImageInput.open(fs[0])
                        w, h = inp.spec().width, inp.spec().height
                        px = np.nan_to_num(np.asarray(inp.read_image(0, 0, 0, 3, "float")).reshape(h, w, 3)).max(axis=2)
                        inp.close()
                        if DEBUG_KEEP:
                            os.replace(fs[0], os.path.join(DEBUG_KEEP, f"{name} - set{si}.exr"))
                        else:
                            os.remove(fs[0])
                        if mres is None:
                            mres = {n: np.asarray(Image.fromarray(masks[n].astype(np.uint8) * 255).resize((w, h), Image.BOX)) > 0 for n in st["names"]}
                        for n in st["names"]:
                            if any(s[0] == name for s in cand[n]):
                                values[(name, n)] = float(px[mres[n]].max()) if mres[n].any() else 0.0
                finally:
                    for c, d in ll_links:
                        c.objects.unlink(d)
                    for d in dups:
                        bpy.data.objects.remove(d)
                    for o in out_of_indirect:
                        indirect_col.objects.link(o)
                    for l in lights_in:
                        render_col.objects.unlink(l)
                    for l, g in lg_prev.values():
                        l.lightgroup = g
                    for l, c in colors:
                        l.data.color = c
                log(f'TC influence-first: set {si + 1}/{len(sets)} chunk {c0 // INFL["chunk"] + 1} ({len(members)} objects, {len(my_scen)} light groups) in {time.time() - t0:.1f} s')
    except Exception as e:                                                 # noqa: BLE001
        if CALIBRATE:
            raise
        log(f'TC influence-first: ERROR {e!r}: the undecided pairs are baked as usual')
    finally:
        _clear_lightgroups(vl)
        for g in keep["lgs"]:
            vl.lightgroups.add(name=g)
        scene.render.resolution_percentage, scene.cycles.samples, scene.cycles.use_denoising = keep["pct"], keep["spp"], keep["dn"]
        scene.render.use_border, scene.world, scene.render.use_compositing = keep["border"], keep["world"], keep["comp"]
        vl.cycles.denoising_store_passes, scene.render.filepath = keep["dsp"], keep["path"]
        for m in made.values():
            bpy.data.materials.remove(m)
        RB.get_compositor_tree(scene, create=True, clear=True)
        if os.path.isdir(tmp):
            import shutil
            shutil.rmtree(tmp)
    new = [k for k, v in values.items() if v < INFL["factor"] * thr]
    _IF_SKIP.update(new)
    INFL_STATS["skipped"] += len(new)
    INFL_STATS["seconds"] += round(time.time() - t_start, 1)
    if CALIBRATE:
        reach = {f"{s[0]}|{n}": bool(_BASE_REACH(bpy.data.objects[n], s)) for n in cand for s in cand[n]}
        json.dump(dict(INFL=INFL, stats=INFL_STATS, sets=[s_["names"] for s_ in sets], values={f"{a}|{b}": v for (a, b), v in values.items()}, reach=reach),
                  open(CALIBRATE, "w"))
        raise RuntimeError(f"TC influence-first CALIBRATE done -> {CALIBRATE}")
    if values:
        f = os.path.join(bakepath, f"tc_inflfirst-{os.getpid()}.json")
        json.dump(dict(key=key, values=[[a, b, v] for (a, b), v in sorted(values.items())]), open(f + ".tmp", "w"))
        os.replace(f + ".tmp", f)
    log(f'TC influence-first: {len(new)} of {len(values)} evaluated pairs under {INFL["factor"] * thr:g} -> not baked; {INFL_STATS}')


_R9_OLD = """    if bake_info_group: bake_info_group.nodes['IsBake'].outputs["Value"].default_value = 2.0
"""
_R9_NEW = """    if bake_info_group: bake_info_group.nodes['IsBake'].outputs["Value"].default_value = 2.0
    if _TC_INFL is not None: _TC_INFL(dict(locals()))  # TC patch 9 influence-first: decide the use_bake pairs before any bake
"""



# ---- native build (2026-10-15) ---------------------------------------------------------------------------------------------------------------
# The VLM build from branch local/vlm-ours (vpx_lightmapper master 40dcc25 + #41 + our 6 bake-speed commits + a contributor's 0005/0007/0009/0010) has
# patches 2/7/8/9/10 + batch-bake BUILT IN behind scene custom properties, and master already fixes 1/4/5/6. On that build apply()/apply_post()
# do no text patching: they map the same arguments to the scene switches (vlm_area_aoi, vlm_insert_reach + vlm_insert_scenarios,
# vlm_influence_first, vlm_fast_lightmaps_np) and copy REACH / INFL / AREA_SCALE tuning into the add-on. Not available natively: CALIBRATE,
# DEBUG_ONLY, DEBUG_KEEP, REACH_STATS / INFL_STATS (stay at 0; read vlm.log instead), batch-bake shards (vlm_batchbake.SHARD / FALLBACK_FILTER).
def native():
    """True when the installed VLM has the bake-speed features built in."""
    import vpx_lightmapper.vlm_render_baker as RB
    return hasattr(RB, "read_bake_options")


def _native_apply(scene, aoi_area, area_scale, insert_reach, influence_first_on, meshes_numpy):
    import vpx_lightmapper.vlm_render_baker as RB
    import vpx_lightmapper.vlm_bake_skip as SK
    if CALIBRATE or DEBUG_ONLY or DEBUG_KEEP:
        raise RuntimeError("vlm_patch: CALIBRATE / DEBUG_ONLY / DEBUG_KEEP are runtime-patch only; not supported on the native VLM build")
    scene = scene or __import__("bpy").context.scene
    RB.AREA_AOI_SCALE = float(area_scale)
    SK.REACH_FACTOR.update({"metal": REACH["metal"][0], "diffuse": REACH["diffuse"][0]})
    SK.REACH_SAMPLES = int(REACH["samples"])
    SK.UNDER_PLAYFIELD_Z = float(REACH["under_z"])
    SK.INFLUENCE_FIRST.update({k: INFL[k] for k in ("factor", "res_pct", "spp", "chunk")})
    if tuple(REACH["prefixes"]) != tuple(INFL["prefixes"]):
        raise RuntimeError("vlm_patch: the native build has one insert-scenario prefix list (vlm_insert_scenarios); REACH and INFL prefixes differ")
    scene["vlm_area_aoi"] = bool(aoi_area)
    scene["vlm_insert_reach"] = bool(insert_reach)
    scene["vlm_influence_first"] = bool(influence_first_on)
    scene["vlm_insert_scenarios"] = ",".join(REACH["prefixes"])
    if meshes_numpy is not None:
        scene["vlm_fast_lightmaps_np"] = bool(meshes_numpy)
    return (f"NATIVE build: area-aoi={'on x%g' % area_scale if aoi_area else 'off'}, insert-reach={'on' if insert_reach else 'off'}, "
            f"influence-first={'on' if influence_first_on else 'off'}, insert-scenarios={scene['vlm_insert_scenarios']!r}, "
            f"meshes-numpy={'on' if scene.get('vlm_fast_lightmaps_np', False) else 'off'}, gpu-denoise={'on' if scene.get('vlm_gpu_denoise', True) else 'off'}, "
            f"fast-nest-prepare={'on' if scene.get('vlm_fast_nest_prepare', True) else 'off'}")

def apply(aoi_area=True, area_scale=AREA_SCALE, log=print, extra=(), insert_reach=True, aoi_override_prop=True, influence_first_on=False, meshes_numpy=None):
    """Patch vlm_render_baker in place. Returns a short status string. Idempotent.
    extra: more (tag, old, new) text patches applied in the same exec (vlm_batchbake.patches() for --batch-bake).
    On the native build: no patching, the arguments set the scene switches (see native())."""
    import vpx_lightmapper.vlm_render_baker as RB
    if native():
        if aoi_override_prop is False:
            raise RuntimeError("vlm_patch: aoi_override_prop=False is not supported on the native build (the override is always honoured)")
        return _native_apply(None, aoi_area, area_scale, insert_reach, influence_first_on, MESHES_NUMPY if meshes_numpy is None else meshes_numpy)
    post = apply_post(meshes_numpy)
    if getattr(RB, "_TC_PATCHED", None):
        return f"already patched ({RB._TC_PATCHED}, {post})"
    src = _mod_src(RB)
    for tag, old, new in (("denoise-name", _R1_OLD, _R1_NEW), ("area-aoi", _R2_OLD, _R2_NEW), ("object-log", _R3_OLD, _R3_NEW), ("light-link-iter", _R4_OLD, _R4_NEW),
                          ("insert-reach", _R7_OLD, _R7_NEW), ("aoi-override", _R8_OLD, _R8_NEW), ("influence-first", _R9_OLD, _R9_NEW)) + tuple(extra):
        n = src.count(old)
        if n != 1:
            raise RuntimeError(f"TC VLM patch '{tag}': expected 1 match in vlm_render_baker.py, found {n} (addon changed? re-check the patch)")
        src = src.replace(old, new)
    RB._TC_AOI_AREA = bool(aoi_area)
    RB._TC_AOI_AREA_SCALE = float(area_scale)
    RB._TC_REACH_SKIP = reach_skip if insert_reach else (lambda obj, scenario: False)
    RB._TC_INFL = None
    RB._TC_AOI_OVERRIDE = aoi_override if aoi_override_prop else (lambda light: None)
    _exec_mod(RB, src)                                                         # re-defines the module's functions in place
    global _BASE_REACH
    _BASE_REACH = reach_skip if insert_reach else (lambda obj, scenario: False)
    RB._TC_REACH_SKIP = _if_hook if influence_first_on else _BASE_REACH
    RB._TC_INFL = influence_first if influence_first_on else None
    RB._TC_AOI_OVERRIDE = aoi_override if aoi_override_prop else (lambda light: None)
    _rs = ("on " + ", ".join(f"{c} {REACH[c][0]:g}xr0" for c in ("metal", "diffuse")) + " + occlusion") if insert_reach else "off"
    RB._TC_PATCHED = (f"denoise-name, area-aoi={'on x%g' % area_scale if aoi_area else 'off'}, object-log, light-link-iter, insert-reach={_rs}, "
                       f"aoi-override={'on' if aoi_override_prop else 'off'}, influence-first=" + (f"on <{INFL['factor']:g}xthr {INFL['res_pct']}% {INFL['spp']}spp" if influence_first_on else "off") + "".join(", " + t for t, _o, _n in extra))
    RB._TC_AOI_AREA = bool(aoi_area)
    RB._TC_AOI_AREA_SCALE = float(area_scale)
    return RB._TC_PATCHED + ", " + post


_M5_OLD = """            # Create UV layers: 'UVMap' is the render projection, 'UVMap Projected' is the camera projection (identical for camera render)
"""
_M5_NEW = """            # TC patch 5: a source colour attribute would stop VLM's white seam layer (l.406) and the join fills 0 for the rest
            for _ca in list(dup.data.color_attributes):
                dup.data.color_attributes.remove(_ca)
            # Create UV layers: 'UVMap' is the render projection, 'UVMap Projected' is the camera projection (identical for camera render)
"""
_E6_OLD = """                    if item_data.tag == 'FHEI':
                        item_data.skip(-4)
                        item_data.put_float(-2800)
"""
_E6_NEW = """                    if item_data.tag == 'FHEI':
                        item_data.put_float(-2800)  # TC patch 6: no skip(-4) (it overwrote the tag name, not the value)
"""


# ---- patch 10: meshes-numpy -------------------------------------------------------------------------------------------------------
MESHES_NUMPY = False    # default for apply_post() when not told
NP_VERIFY = False       # test only: also run the stock pixel loop for every pair and count disagreements in NP_STATS['verify_*']
NP_STATS = {"pairs": 0, "skipped": 0, "kept": 0, "seconds_decide": 0.0, "targets": 0, "verify_pairs": 0, "verify_mismatch": 0}
_NP = {"tgt": {}, "inf": None, "inf_arrays": None, "pending": None, "flat_due": False}

_M10A_OLD = """            prev_nestmap = bpy.data.objects[obj_name].vlmSettings.bake_nestmap if bpy.data.objects.get(obj_name) else -1
            bake_instance = bpy.data.objects.new(obj_name, bake_mesh.copy())
"""
_M10A_NEW = """            prev_nestmap = bpy.data.objects[obj_name].vlmSettings.bake_nestmap if bpy.data.objects.get(obj_name) else -1
            if not _TC_NP_DECIDE(bake_mesh, lightmap_vmap, influence, prunemap_width * prunemap_height):  # TC patch 10: nothing kept -> no copy
                if _TC_NP_FLAT_DUE():  # stock's per-pair shade_flat acts on the view layer SELECTION (the previous kept LM), not on the new copy
                    with context.temp_override(active_object=context.view_layer.objects.active, selected_objects=list(context.selected_objects)):
                        bpy.ops.object.shade_flat()
                    bpy.ops.object.select_all(action='DESELECT')
                for _mat in bake_mesh.materials:  # the dropped copy's materials are purged at the end; only a name that Blender may truncate
                    _rid = _mat.get('VLM.Render')  # (63 bytes) could steal a '.001' from a kept one, so create just those, as adapt_materials() did
                    if _rid is not None and len(f'VLM.{light_name}.RG{_rid}'.encode()) >= 60:
                        get_material(light_name, is_lightmap, _mat.get('VLM.IsGroup'), _mat.get('VLM.HasNormalMap'), _rid)
                continue
            bake_instance = bpy.data.objects.new(obj_name, bake_mesh.copy())
"""
_M10B_OLD = """    gmap = imaps['Global']
    for xy in range(w * h):
"""
_M10B_NEW = """    gmap = imaps['Global']
    _pre = _TC_NP_TAKE()  # TC patch 10: tags + hdr already computed in numpy for this pair
    if _pre is not None:
        hdr_range = _pre[1]
        for face_index in _pre[0]:
            bm.faces[face_index].tag = True
    for xy in (range(w * h) if _pre is None else ()):
"""


def _np_buf(b):
    try:
        a = np.frombuffer(b, dtype=np.float32)
    except Exception:
        a = np.asarray(b.to_list(), dtype=np.float32)
    return a.reshape(-1).astype(np.float64)


def _np_target(bake_mesh, vmaps):
    """Per bake target, once: CSR of the visibility map + face material slots + slot ids (as the stock prune names them)."""
    key = id(vmaps)
    t = _NP["tgt"].get(key)
    if t is not None and t["vmaps"] is vmaps:
        return t
    import itertools
    lens = np.fromiter((len(v) for v in vmaps), dtype=np.int64, count=len(vmaps))
    faces = np.fromiter(itertools.chain.from_iterable(vmaps), dtype=np.int64, count=int(lens.sum()))
    pix = np.repeat(np.arange(len(vmaps), dtype=np.int64), lens)
    mi = np.zeros(len(bake_mesh.polygons), dtype=np.int64)
    bake_mesh.polygons.foreach_get("material_index", mi)
    ids = []
    for mat in bake_mesh.materials:
        render = mat.get('VLM.Render')
        ids.append(f'Group {render}' if isinstance(render, int) else f'Influence - {render}')
    t = dict(vmaps=vmaps, pix=pix, face=faces, slot=mi[faces] if len(faces) else faces, nonempty=lens > 0, ids=ids)
    _NP["tgt"][key] = t
    NP_STATS["targets"] += 1
    return t


def _np_decide(bake_mesh, vmaps, imaps, npx):
    """Stock prune rule in numpy. True: the pair keeps faces (tags + hdr parked for the prune call); False: stock would drop it."""
    import time as _t
    t0 = _t.time()
    from vpx_lightmapper import vlm_utils
    thr = vlm_utils.get_lm_threshold()
    if _NP["inf"] is not imaps:
        _NP["inf"] = imaps
        _NP["inf_arrays"] = {k: _np_buf(v) for k, v in imaps.items()}
    A = _NP["inf_arrays"]
    g = A['Global'][1::4][:npx]
    t = _np_target(bake_mesh, vmaps)
    NP_STATS["pairs"] += 1
    lit = g > thr
    vis_lit = lit & t["nonempty"]
    hdr = float(g[vis_lit].max()) if vis_lit.any() else 0.0
    keep = False
    tags = None
    if hdr > 2 * thr:
        e = lit[t["pix"]]
        pe, fe, se = t["pix"][e], t["face"][e], t["slot"][e]
        ok = np.zeros(len(pe), dtype=bool)
        for s_, id_ in enumerate(t["ids"]):
            a = A.get(id_)
            if a is None:
                continue
            sel = se == s_
            if sel.any():
                ok[sel] = a[0::4][:npx][pe[sel]] > thr
        tags = np.unique(fe[ok])
        keep = len(tags) > 0
    _NP["pending"] = (tags.tolist(), hdr) if keep else None
    if NP_VERIFY:
        _np_verify(bake_mesh, vmaps, imaps, npx, thr, keep, tags, hdr)
    if keep:
        _NP["flat_due"] = True   # this LM stays linked + selected until the next pair's shade_flat (stock order)
    NP_STATS["kept" if keep else "skipped"] += 1
    NP_STATS["seconds_decide"] += _t.time() - t0
    return keep


def _np_verify(bake_mesh, vmaps, imaps, npx, thr, keep, tags, hdr):
    """The stock tag loop (prune_lightmap_by_visibility_map), verbatim on the same inputs, polygon material_index for face.material_index."""
    mi = [p.material_index for p in bake_mesh.polygons]
    ids = _np_target(bake_mesh, vmaps)["ids"]
    tag = set()
    s_hdr = 0.0
    gmap = imaps['Global']
    for xy in range(npx):
        if vmaps[xy] and gmap[4 * xy + 1] > thr:
            s_hdr = max(s_hdr, gmap[4 * xy + 1])
            for face_index in vmaps[xy]:
                imap = imaps.get(ids[mi[face_index]])
                if imap is not None and imap[4 * xy] > thr:
                    tag.add(face_index)
    s_keep = bool(tag) and not (s_hdr <= 2 * thr)
    NP_STATS["verify_pairs"] += 1
    ok = (s_keep == keep) and (s_hdr == hdr) and (not keep or sorted(tag) == list(map(int, tags)))
    if not ok:
        NP_STATS["verify_mismatch"] += 1
        print(f"TC meshes-numpy VERIFY MISMATCH: keep {s_keep}/{keep} hdr {s_hdr!r}/{hdr!r} tags {len(tag)}/{0 if tags is None else len(tags)}", flush=True)


def _np_flat_due():
    d = _NP["flat_due"]
    _NP["flat_due"] = False
    return d


def _np_take():
    p = _NP["pending"]
    _NP["pending"] = None
    return p


# Every source patch of a module goes through _mod_src / _exec_mod (TA 2026-11-16, MODAPPLY_ORDER.md): inspect.getsource() reads the FILE, so a
# second whole-module exec from it silently undid every earlier patch of that module (objslot_fix after modapply_fix dropped patch 12 from
# render_all_groups in TA micro2; on legacy, objslot_fix after apply() dropped patches 1-9 + batch-bake). The patched text is kept on the
# module (mod._VP_SRC) and each patch builds on it, so the patches compose in any order.
def _mod_src(mod):
    return getattr(mod, "_VP_SRC", None) or inspect.getsource(mod)


def _exec_mod(mod, src):
    exec(compile(src, mod.__file__, "exec"), mod.__dict__)
    mod._VP_SRC = src


def _patch_module(mod, patches):
    src = _mod_src(mod)
    for tag, old, new in patches:
        n = src.count(old)
        if n != 1:
            raise RuntimeError(f"TC VLM patch '{tag}': expected 1 match in {mod.__name__}, found {n} (addon changed? re-check the patch)")
        src = src.replace(old, new)
    _exec_mod(mod, src)


# ---- patch 11: object-linked material slots in the per-object bake loop (Table F 2026-10-30, opt-in) -------------------------------------
# VLM's per-object use_bake loop (render_all_groups, `dup = obj.copy()`) adds VLM_BakeImage / Albedo / Normal to `dup.data.materials` only.
# An OBJECT-linked slot (vlm_apply_table --link auto) renders a material that is NOT in the mesh data, so Cycles finds no active image node
# ("No active and selected image texture node found") and bakes nothing: a black, alpha-255 EXR for every scenario -> black BM, all LMs pruned
# (Table F full1: 35 parts incl. both wire ramps, flipper rubbers, slings, rollovers; LogoL/R showed "Circular dependency for image" because the
# material's own active image node became the bake target). The batched path (vlm_batch_bake) already walks dup.material_slots.
# Fix: on the bake DUPLICATE only (its mesh is already a copy), move every OBJECT slot's material into the mesh data and link the slot to DATA,
# so the stock loop sees the real materials. Source objects, the file and DATA-slot objects are untouched. Works on the native and legacy builds.
_P11_OLD = """        # Create a duplicate and apply modifiers since they can generate/modify the UV map
        dup = obj.copy()
        dup.data = dup.data.copy()
"""
_P11_NEW = """        # Create a duplicate and apply modifiers since they can generate/modify the UV map
        dup = obj.copy()
        dup.data = dup.data.copy()
        for _si, _slot in enumerate(dup.material_slots):  # vlm_patch 11: OBJECT-linked slots -> mesh data of the copy (else the bake writes nothing)
            if _slot.link == 'OBJECT':
                _m = _slot.material
                _slot.link = 'DATA'
                if _si < len(dup.data.materials):
                    dup.data.materials[_si] = _m
                else:
                    dup.data.materials.append(_m)
                _TC_OBJSLOT_STATS.append(obj.name)
"""
OBJSLOT_STATS = []


def objslot_fix():
    """Patch 11 (opt-in): see above. Idempotent; returns a status string. Call after apply() in every process that bakes."""
    import vpx_lightmapper.vlm_render_baker as RB
    if getattr(RB, "_OBJSLOT_PATCHED", False):
        return "objslot-fix: already applied"
    RB._TC_OBJSLOT_STATS = OBJSLOT_STATS
    _patch_module(RB, [("objslot-fix", _P11_OLD, _P11_NEW)])
    RB._OBJSLOT_PATCHED = True
    return "objslot-fix: on (per-object loop relinks OBJECT material slots on the bake copy)"


# ---- patch 12: modifier_apply context on the bake duplicate (TA 2026-11-16, default ON in the TA driver) ------------------------------
# VLM's use_bake paths (vlm_batch_bake.bake_batched step 1 on native, vlm_render_baker.render_all_groups per-object loop, + the delete at the
# end of that loop) apply the bake duplicate's modifiers under temp_override(active_object=dup, selected_objects=[dup]) with the dup linked
# only into the temp render scene. In background Blender 5.2 bpy.ops.object.modifier_apply then returns {'CANCELLED'} (no context 'object';
# no exception, nothing logged), the stack is cleared, and the BAKE uses the base mesh + base UVMap while the export uses the evaluated one
# (TA micro: GN-written bake UVs / plastic prints baked on the wrong layout). Fix: add object=dup + selected_editable_objects=[dup], and make
# a non-FINISHED return LOUD (log line + MODAPPLY_BAD; modapply_check() raises). Runtime exec of the patched function source, no add-on file
# edited; works on native and legacy (modules that do not have the text are skipped). Add-on diff for upstream:
# TableA/blender/_checks/audit_1116/bakeprep_dry3/diag03/VLM-modapply-context.diff. Run after apply() in every process that bakes.
MODAPPLY_BAD = []
_P12_CTX_OLD = "context.temp_override(active_object=dup, selected_objects=[dup])"
_P12_CTX_NEW = "context.temp_override(active_object=dup, object=dup, selected_objects=[dup], selected_editable_objects=[dup])"
_P12_CALL_OLD = "bpy.ops.object.modifier_apply(modifier=modifier.name)\n"


def _p12_function_text(src):
    """Patch 12 on one function's text: the override fix + a loud check on every modifier_apply line (stock swallows CANCELLED)."""
    lines = []
    for ln in src.replace(_P12_CTX_OLD, _P12_CTX_NEW).splitlines(True):
        if ln.strip() == _P12_CALL_OLD.strip():
            ind = ln[:len(ln) - len(ln.lstrip())]
            ln = (f"{ind}_ta_r = bpy.ops.object.modifier_apply(modifier=modifier.name)\n"
                  f"{ind}if _ta_r != {{'FINISHED'}}:\n"
                  f"{ind}    _TA_MODAPPLY_BAD.append((obj.name, modifier.name, str(_ta_r)))\n"
                  f"{ind}    logger.info(f'. ERROR [TA modapply] {{obj.name}} {{modifier.name}} modifier_apply returned {{_ta_r}}: bakes BASE mesh/UVs')\n")
        lines.append(ln)
    return "".join(lines)


def modapply_fix(log=print):
    """Patch 12. Idempotent and order-free with apply() / objslot_fix() (all build on the module's patched text, _mod_src). Returns the list
    of 'module.function xN' patched in this process ([] = nothing to patch: add-on already fixed). Check with modapply_live_check()."""
    import ast
    import importlib
    done = []
    for mn in ("vlm_batch_bake", "vlm_render_baker"):                # the Mac's legacy fork has no vlm_batch_bake
        try:
            mod = importlib.import_module("vpx_lightmapper." + mn)
        except ImportError:
            continue
        mod._TA_MODAPPLY_BAD = MODAPPLY_BAD
        src = _mod_src(mod)
        lines = src.splitlines(True)
        hits = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and _P12_CTX_OLD in "".join(lines[n.lineno - 1:n.end_lineno])]
        new = []
        for n in reversed(hits):                                     # bottom-up: earlier line numbers stay valid
            seg = "".join(lines[n.lineno - 1:n.end_lineno])
            lines[n.lineno - 1:n.end_lineno] = [_p12_function_text(seg)]
            new.insert(0, f"{mn}.{n.name} x{seg.count(_P12_CTX_OLD)}")
        if new:
            _exec_mod(mod, "".join(lines))                           # whole module from its patched text: earlier patches stay
            mod._TA_MODAPPLY_DONE = list(getattr(mod, "_TA_MODAPPLY_DONE", [])) + new
        done += getattr(mod, "_TA_MODAPPLY_DONE", [])
    log(f"vlm_patch 12 modapply-fix: {done or 'nothing to patch (add-on already fixed?)'}")
    return done


def _code_names(code):
    """Names + string constants (keyword-argument names are a const tuple) of a code object and its nested code objects."""
    out = set(code.co_names)
    for c in code.co_consts:
        if isinstance(c, str):
            out.add(c)
        elif isinstance(c, tuple):
            out |= {x for x in c if isinstance(x, str)}
        elif hasattr(c, "co_names"):
            out |= _code_names(c)
    return out


def _live_fn(f):
    for _ in range(5):                                               # vlm_batchbake.install's native guard wraps render_all_groups
        inner = [c.cell_contents for c in (f.__closure__ or ()) if inspect.isfunction(c.cell_contents)] if getattr(f, "_vlm_native_guard", False) else []
        if not inner:
            break
        f = inner[0]
    return f


def modapply_live_check(objslot=False):
    """Check the LIVE code objects (inspect.getsource reads the file, so it cannot tell): every function of vlm_render_baker / vlm_batch_bake
    that calls modifier_apply must carry patch 12 (selected_editable_objects + the _TA_MODAPPLY_BAD loud check); with objslot=True,
    render_all_groups must also carry patch 11. Returns ['module.function', ...]; raises RuntimeError on any miss."""
    import importlib
    good, bad = [], []
    for mn in ("vlm_batch_bake", "vlm_render_baker"):
        try:
            mod = importlib.import_module("vpx_lightmapper." + mn)
        except ImportError:
            continue
        for nm, f in sorted(vars(mod).items()):
            if not inspect.isfunction(f):
                continue
            f = _live_fn(f)
            if f.__module__ != mod.__name__:
                continue
            names = _code_names(f.__code__)
            if "modifier_apply" not in names:
                continue
            miss = [k for k in ("selected_editable_objects", "_TA_MODAPPLY_BAD") if k not in names]
            if objslot and nm == "render_all_groups" and "_TC_OBJSLOT_STATS" not in names:
                miss.append("_TC_OBJSLOT_STATS (patch 11)")
            (bad if miss else good).append(f"{mn}.{nm}" + (f" lacks {miss}" if miss else ""))
    if bad:
        raise RuntimeError(f"live VLM code is missing the bake-copy fixes: {bad} (a later whole-module exec undid them?)")
    if "vlm_render_baker.render_all_groups" not in good:
        raise RuntimeError(f"no live vlm_render_baker.render_all_groups calling modifier_apply (add-on changed?); checked {good}")
    return good


def modapply_check():
    """Raise if any modifier_apply on a bake duplicate did not return FINISHED (call after the render pass, before meshing / export)."""
    if MODAPPLY_BAD:
        raise RuntimeError(f"modifier_apply did not return FINISHED for {len(MODAPPLY_BAD)} (object, modifier): {MODAPPLY_BAD[:10]}")


def apply_post(meshes_numpy=None):
    """Patches 5-6 (+ 10 if meshes_numpy) on the meshes + export modules. Idempotent; re-execs the meshes module when the wanted set
    changes. The operators call the module attributes, so they pick them up. Native build: sets scene['vlm_fast_lightmaps_np'] only."""
    if native():
        import bpy
        bpy.context.scene["vlm_fast_lightmaps_np"] = bool(MESHES_NUMPY if meshes_numpy is None else meshes_numpy)
        return "NATIVE meshes-numpy=" + ("on" if bpy.context.scene["vlm_fast_lightmaps_np"] else "off")
    import vpx_lightmapper.vlm_meshes_baker as MB
    import vpx_lightmapper.vlm_export as EX
    if meshes_numpy is None:
        meshes_numpy = MESHES_NUMPY
    want = "colour-attr-strip" + (", meshes-numpy" if meshes_numpy else "")
    if getattr(MB, "_TC_PATCHED", None) != want:
        pts = [("colour-attr-strip", _M5_OLD, _M5_NEW)]
        if meshes_numpy:
            pts += [("meshes-numpy-skip", _M10A_OLD, _M10A_NEW), ("meshes-numpy-tags", _M10B_OLD, _M10B_NEW)]
        MB._TC_NP_DECIDE = _np_decide
        MB._TC_NP_TAKE = _np_take
        MB._TC_NP_FLAT_DUE = _np_flat_due
        MB._VP_SRC = None                                            # the wanted SET changed: rebuild it from the file text, not on top of the old set
        _patch_module(MB, pts)
        MB._TC_PATCHED = want
    if not getattr(EX, "_TC_PATCHED", None):
        _patch_module(EX, (("flasher-height", _E6_OLD, _E6_NEW),))
        EX._TC_PATCHED = "flasher-height"
    return want + ", flasher-height"
