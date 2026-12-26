"""G06: generic decision-table applier (phase 7.3 of recipes/vpx-conversion.md; table-agnostic, no table names inside).
Applies a `MAP.json` (one row per object: which material, which look, which modifiers) to the open live blend. Run it LOCKED:

    cd tools/vlm && ./vlm_locked_run.sh --wait <t>_table.json vlm_apply_table.py -- --table <P>/blender/materials/MAP.json [--dry | --save | --restore]
                                                                                    [--only A,B] [--report out.json] [--link auto|data|object] [--no-kit]
    (standalone read-only look: blender -b <blend> --python vlm_apply_table.py -- --table MAP.json   -> same as --dry)

  --dry (default)  everything happens in memory and is reported; nothing is saved.
  --save           backup (vlm_common.backup_and_save) + save, but only when something changed, and only after `assert_libraries_intact`
                   (Guard 6: library count + linked IDs unchanged).
  --restore        undo every change this tool tagged (slots, modifiers, kit grain layer + slots + wear indices, parked objects); with --save it saves.
  Idempotent: a second run reports "NOTHING TO DO" and saves nothing. Rows whose object is gone from `VLM.Bake` (parked by another step, or
  a PARK-OFF) are skipped and reported, never touched.

MAP.json row (what the tool reads; extra keys ignored):
  object, action (toolkit | kit | custom | keep), toolkit_material + toolkit_file (relative to the top-level `toolkit_root`), keep_image + image
  (Blender image name), uv_layer, kit (+ optional kit_kind guide|ramp|bracket), custom_spec {name, base_color, roughness, metallic, coat,
  coat_roughness, why_no_toolkit, optional base_toolkit {file, material}}, smooth_by_angle (+ optional smooth_angle_deg), noexp_bevel,
  bake_recommendation, mover.   Top level: toolkit_root, kit_root, optional park_collections {physics, off}.

What each action does (every change is tagged with the object custom property `vlm_apply` (JSON) so --restore can undo it):
  toolkit, keep_image false   the toolkit material, appended from its file by EXACT name (reused when a library-free material of that name is
                              already in the file; never `.001`), assigned to every visible slot. Slots whose material name starts with
                              `VPX.Core.Mat.Invisible` stay (they sit on bottom / top caps). Slot link: OBJECT-linked when the slot's data
                              material (a shared VPX material) or the mesh is shared, else the mesh slot (--link auto; data / object force it).
  toolkit, keep_image true    a per-object COPY `<toolkit> - <object>` of that material with the object's own image plugged into its colour input
                              (an existing image node, else Principled `Base Color`, else a node group's `Color` input), UV Map node on the row's
                              uv layer; alpha is wired when the image has real alpha under the object's faces (Principled Alpha, an alpha-aware
                              group such as a decal group, else a Transparent mix before the output). Tag: material property `vlm_apply_base`.
  custom                      one shared material per `custom_spec.name` (a copy of `custom_spec.base_toolkit` when given, so its scratch groups
                              stay, else a plain Principled), the spec's values set, material property `custom` = "no toolkit equivalent: <why>"
                              (the 7.1 re-run counts a CUSTOM material without that flag as unflagged).
  kit brushed-steel-look      kits/brushed-steel-look/bs_grain.py builds the grain on the row's uv layer (one object = one group; kind guide, ramp
                              or bracket by `kit_kind` or by deck share; a failing deck check retries with the failing deck faces as tabs, then
                              a bracket layout), runs the kit's own UV checks (a failure refuses that object and removes the layer it just
                              made), appends the kit materials with the layer retargeted (bs_apply_look --uv-layer rules), puts `wear` on the
                              ball-side wall faces and `plain` elsewhere, `rr_wear_cut` / `rr_kind` (kit convention). Other kits (inserts-look,
                              ...) belong to their own phase: reported, not applied.
  keep                        no material change. With bake_recommendation false and the object still in VLM.Bake: PARK-TO-REF (a REF collection by
                              the object's `*collidable` custom prop: `park_collections` in the table, else the existing REF collections by name
                              (Physics / Off), else `REF . Parked`; hide_render ON, display / lock state copied from the collection's members).
  all non-parked rows         smooth_by_angle: ONE live `Smooth by Angle` modifier (Blender's own node group, Ignore Sharpness ON, angle 35 deg
                              sheet / plastic, 30 deg mover or figure, 55 deg wire; `smooth_angle_deg` overrides) when the evaluated mesh would
                              change (faceted edges under the angle) and the object has no custom normals / other smoothing modifier;
                              noexp_bevel: `Bevel NoExp` (<= 0.008 in, 2 segments, 30 deg angle limit) LAST in the stack (VLM stops applying at the
                              first `NoExp` modifier: recipes/vlm-bake/2-prebake.md A.7 "Render-only modifiers"); Smooth always sits before any NoExp modifier.
                              A use_bake object ignores NoExp (the bevel would export): reported and skipped.
Stamps: the tag holds the originals (slot links + data materials, kit slots + face indices + created layer, modifier names, parked-from collections).
"""
import hashlib
import json
import math
import os
import sys

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vlm_common as VC  # noqa: E402
import vlm_smooth_lib as SL  # noqa: E402

D = bpy.data
TAG = "vlm_apply"
INVIS = "VPX.Core.Mat.Invisible"
SMOOTH_MOD, BEVEL_MOD = "Smooth by Angle", "Bevel NoExp"
BEVEL_W_IN, BEVEL_SEGS, BEVEL_ANGLE = 0.008, 2, 30.0
IN = 0.0254
SEP = " · "                                  # middle dot, as the toolkit / TC derived-material names

A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def opt(k, d=None):
    return A[A.index(k) + 1] if k in A and A.index(k) + 1 < len(A) else d


FLAG = lambda k: k in A  # noqa: E731
TABLE = opt("--table")
SAVE, RESTORE = FLAG("--save"), FLAG("--restore")
ONLY = set(filter(None, (opt("--only", "") or "").split(",")))
LINK = opt("--link", "auto")
NO_KIT = FLAG("--no-kit")
BAKE_COL = opt("--bake-collection", "VLM.Bake")


def log(*a):
    print("[apply_table]", *a, flush=True)


# ================================================================================================ tags
def tag_of(ob):
    return json.loads(ob[TAG]) if TAG in ob else {}


def set_tag(ob, d):
    ob[TAG] = json.dumps(d)


def bake_members():
    c = D.collections.get(BAKE_COL)
    return set(c.all_objects) if c else set()


def vis_slot(slot):
    m = slot.material
    return not (m is not None and m.name.startswith(INVIS))


# ================================================================================================ materials
CFG = {}


def toolkit_mat(file_rel, name, fake=False):
    """The toolkit material `name` from `file_rel` (relative to toolkit_root): reuse an exact-name library-free material, else append it."""
    m = D.materials.get(name)
    if m is not None and m.library is None:
        if fake:
            m.use_fake_user = True
        return m
    path = os.path.join(os.path.expanduser(CFG["toolkit_root"]), file_rel)
    before = {x.name for x in D.materials}
    with D.libraries.load(path, link=False) as (src, dst):
        if name not in src.materials:
            raise SystemExit(f"REFUSED: toolkit file {path} has no material '{name}'")
        dst.materials = [name]
    m = D.materials.get(name)
    assert m is not None and m.name == name and name not in before, f"append of '{name}' landed as {m.name if m else None}"
    m["vlm_apply_src"] = file_rel
    m.use_fake_user = bool(fake)                  # a base that only feeds per-object copies would be purged at save with 0 users
    log("appended", name, "from", file_rel)
    return m


def image_alpha_share(ob, im, uv_layer):
    """UV-area share of the object's faces that sit on texels with alpha < 0.5 (28 barycentric samples per loop triangle, UV-area weighted:
    a coarse quad is judged over its whole footprint, not its centre)."""
    me = ob.data
    uvl = me.uv_layers.get(uv_layer) or me.uv_layers.active
    if uvl is None or im is None or not im.size[0]:
        return 0.0
    w, h = im.size
    px = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(px)
    a = px.reshape(h, w, 4)[:, :, 3]
    if float(a.min()) >= 0.99:
        return 0.0
    me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    if not nt:
        return 0.0
    tl = np.empty(nt * 3, np.int64)
    me.loop_triangles.foreach_get("loops", tl)
    uv = np.empty(len(me.loops) * 2)
    uvl.data.foreach_get("uv", uv)
    T = uv.reshape(-1, 2)[tl.reshape(-1, 3)]                     # (nt, 3, 2)
    k = 5
    bary = np.array([(i / k, j / k, 1 - i / k - j / k) for i in range(k + 1) for j in range(k + 1 - i)])      # (m, 3)
    pts = np.einsum("mk,tkc->tmc", bary, T)                      # (nt, m, 2)
    area = 0.5 * np.abs(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]))
    x = np.clip((pts[..., 0] % 1.0 * w).astype(int), 0, w - 1)
    y = np.clip((pts[..., 1] % 1.0 * h).astype(int), 0, h - 1)
    low = (a[y, x] < 0.5).mean(axis=1)
    return float((low * area).sum() / max(area.sum(), 1e-12))


def plug_image(m, im, uv_layer, use_alpha):
    """Put `im` into the colour input of material copy `m`. Returns a short description."""
    nt = m.node_tree
    tex = next((n for n in nt.nodes if n.type == "TEX_IMAGE"), None)
    if tex is not None:                                           # a print material: swap the picture, point its UV node at the layer
        tex.image = im
        for n in nt.nodes:
            if n.type == "ATTRIBUTE" and n.attribute_name != uv_layer:
                n.attribute_name = uv_layer
            if n.type == "UVMAP":
                n.uv_map = uv_layer
        return "image node swapped"
    target = None
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED" and not n.inputs["Base Color"].is_linked:
            target = (n, n.inputs["Base Color"])
            break
    if target is None:
        for n in nt.nodes:
            if n.type == "GROUP":
                s = next((i for i in n.inputs if i.name in ("Color", "Base Color") and not i.is_linked), None)
                if s is not None:
                    target = (n, s)
                    break
    if target is None:
        raise SystemExit(f"REFUSED: no free colour input in toolkit material copy '{m.name}'")
    node, sock = target
    uvn = nt.nodes.new("ShaderNodeUVMap")
    uvn.uv_map = uv_layer
    uvn.location = (node.location.x - 700, node.location.y - 300)
    tn = nt.nodes.new("ShaderNodeTexImage")
    tn.image = im
    tn.extension = "EXTEND"
    tn.location = (node.location.x - 450, node.location.y - 300)
    nt.links.new(uvn.outputs["UV"], tn.inputs["Vector"])
    nt.links.new(tn.outputs["Color"], sock)
    how = "Base Color" if node.type == "BSDF_PRINCIPLED" else f"group '{node.node_tree.name}' Color"
    if use_alpha:
        if node.type == "BSDF_PRINCIPLED":
            nt.links.new(tn.outputs["Alpha"], node.inputs["Alpha"])
            how += " + Alpha"
        elif "Alpha" in node.inputs and not node.inputs["Alpha"].is_linked:
            nt.links.new(tn.outputs["Alpha"], node.inputs["Alpha"])
            how += " + Alpha"
        else:                                                     # a shader group with no alpha input: Transparent mix before the output
            out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
            src = out.inputs["Surface"].links[0].from_socket
            tr = nt.nodes.new("ShaderNodeBsdfTransparent")
            mx = nt.nodes.new("ShaderNodeMixShader")
            mx.location = (out.location.x - 200, out.location.y)
            tr.location = (mx.location.x - 200, mx.location.y - 200)
            nt.links.new(tn.outputs["Alpha"], mx.inputs["Fac"])
            nt.links.new(tr.outputs["BSDF"], mx.inputs[1])
            nt.links.new(src, mx.inputs[2])
            nt.links.new(mx.outputs["Shader"], out.inputs["Surface"])
            how += " + Transparent mix (alpha)"
    return how


def derived_mat(row, ob):
    """Per-object copy of the row's toolkit material with the object's image in the colour input (TOOLKIT-DERIVED). Returns (material, changed)."""
    base = toolkit_mat(row["toolkit_file"], row["toolkit_material"], fake=True)
    im = D.images.get(row["image"])
    if im is None:
        raise SystemExit(f"REFUSED: image '{row['image']}' of row {ob.name} is not in the file")
    name = base.name + SEP + ob.name
    m = D.materials.get(name)
    uv = row.get("uv_layer") or "UVMap"
    stamp = json.dumps(dict(base=base.name, image=im.name, uv=uv), sort_keys=True)
    if m is not None and m.get("vlm_apply_base") == stamp:
        return m, False
    if m is not None:
        D.materials.remove(m)
    share = image_alpha_share(ob, im, uv)
    m = base.copy()
    m.name = name
    how = plug_image(m, im, uv, share > 0.02)
    m["vlm_apply_base"] = stamp
    m["vlm_apply_alpha_share"] = round(share, 3)
    m["vlm_apply_made"] = 1
    log(f"derived {name}: {how} (alpha share under the faces {share:.2f})")
    return m, True


def custom_mat(spec):
    """One shared flagged custom material per spec name. Returns (material, changed)."""
    name = spec["name"]
    stamp = json.dumps({k: spec.get(k) for k in ("base_color", "roughness", "metallic", "coat", "coat_roughness", "base_toolkit")}, sort_keys=True)
    m = D.materials.get(name)
    if m is not None and m.get("vlm_apply_spec") == stamp:
        return m, False
    if m is None:
        bt = spec.get("base_toolkit")
        if bt:
            m = toolkit_mat(bt["file"], bt["material"], fake=True).copy()
            m.name = name
        else:
            m = D.materials.new(name)
            m.use_nodes = True
    ps = [n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"]
    assert ps, f"custom base of '{name}' has no Principled BSDF"
    for p in ps:
        def put(k, v):
            s = p.inputs.get(k)
            if s is not None and not s.is_linked and v is not None:
                s.default_value = (*v, 1.0) if isinstance(v, (list, tuple)) else v
        put("Base Color", spec.get("base_color"))
        put("Roughness", spec.get("roughness"))
        put("Metallic", spec.get("metallic"))
        put("Coat Weight", spec.get("coat"))
        put("Coat Roughness", spec.get("coat_roughness"))
    if spec.get("base_color"):
        m.diffuse_color = (*spec["base_color"], 1.0)
    m["custom"] = "no toolkit equivalent: " + (spec.get("why_no_toolkit") or spec.get("what") or "see MAP row")
    m["vlm_apply_spec"] = stamp
    m["vlm_apply_made"] = 1
    log("custom material", name)
    return m, True


def localise_toolkit_links():
    """Appending a toolkit material can leave node groups LINKED from another toolkit file (`Plastic - Print` -> `Decal` in Shared/Materials.blend):
    a render host without that path would bake with missing groups (gotchas "A linked library", "make_local"). Make those groups local (never
    `bpy.data.libraries.remove`). Returns the names made local."""
    root = os.path.normpath(os.path.expanduser(CFG["toolkit_root"]))
    done = []
    for ng in list(D.node_groups):
        if ng.library is not None and os.path.normpath(bpy.path.abspath(ng.library.filepath)).startswith(root):
            nm = ng.name
            r = ng.make_local()
            if r is not None and r.library is None:
                done.append(nm)
            else:
                log("WARN could not make local:", nm)
    return done


# ================================================================================================ slots
def slots_to(ob, mat, rec):
    """Assign `mat` to every visible slot (except the indices in the object's `vlm_apply_skip_slots` custom property, set by a later step that
    owns those slots). rec = the object's tag; originals recorded once. Returns the number of slots changed."""
    me = ob.data
    orig = rec.setdefault("mat", {}).setdefault("orig", {})
    n = 0
    skip = set(ob.get("vlm_apply_skip_slots", []))      # slots a LATER step owns (Table F outbox_look: per-object look copy + powdercoat): re-applying here would undo it every chain run
    for i, slot in enumerate(ob.material_slots):
        if not vis_slot(slot):
            continue
        if slot.material is mat or i in skip:
            continue
        dm = me.materials[i] if i < len(me.materials) else None
        if str(i) not in orig:
            orig[str(i)] = [slot.link, dm.name if dm else None, slot.material.name if (slot.link == "OBJECT" and slot.material) else None]
        if LINK == "object":
            link = "OBJECT"
        elif LINK == "data":
            link = "DATA"
        else:
            link = "OBJECT" if (me.users > 1 or (dm is not None and dm.users > 1)) else "DATA"
        slot.link = link
        slot.material = mat
        n += 1
    return n


def slots_restore(ob, rec):
    me = ob.data
    for si, (link, dname, oname) in (rec.get("mat", {}).get("orig", {})).items():
        i = int(si)
        if i >= len(ob.material_slots):
            continue
        slot = ob.material_slots[i]
        if slot.link == "OBJECT":
            slot.material = None
        slot.link = "DATA"
        if dname and D.materials.get(dname) and (me.materials[i] is None or me.materials[i].name != dname):
            me.materials[i] = D.materials[dname]
        if link == "OBJECT":
            slot.link = "OBJECT"
            slot.material = D.materials.get(oname) if oname else None


# ================================================================================================ modifiers
def smooth_group():
    ng = D.node_groups.get(SMOOTH_MOD)
    if ng is None:
        ess = os.path.join(bpy.utils.resource_path("LOCAL"), "datafiles", "assets", "nodes", "geometry_nodes_essentials.blend")
        with D.libraries.load(ess, link=False) as (src, dst):
            dst.node_groups = [SMOOTH_MOD]
        ng = D.node_groups[SMOOTH_MOD]
    return ng


def set_smooth_angle(md, ng, deg):
    """Angle + Ignore Sharpness = True (gotchas: with it off the group keeps the imported flat shading and marks EVERY edge sharp)."""
    for it in ng.interface.items_tree:
        if getattr(it, "in_out", "") != "INPUT":
            continue
        if it.name == "Angle":
            getattr(md.properties.inputs, it.identifier).value = math.radians(deg)
        elif it.name == "Ignore Sharpness":
            getattr(md.properties.inputs, it.identifier).value = True


def get_smooth_angle(md, ng):
    for it in ng.interface.items_tree:
        if getattr(it, "in_out", "") == "INPUT" and it.name == "Angle":
            return math.degrees(getattr(md.properties.inputs, it.identifier).value)
    return None


def smooth_deg(row):
    if row.get("smooth_angle_deg"):
        return float(row["smooth_angle_deg"])
    if "wire" in (row.get("physical") or "").lower():
        return 55.0
    return 30.0 if row.get("mover") else 35.0


def normalise_stack(ob):
    """Smooth before the first NoExp modifier, `Bevel NoExp` the very last. Returns True when anything moved."""
    moved = False
    mods = ob.modifiers
    names = lambda: [m.name for m in mods]  # noqa: E731
    sm = mods.get(SMOOTH_MOD)
    if sm is not None:
        nm = names()
        first_no = next((i for i, x in enumerate(nm) if "NoExp" in x), None)
        if first_no is not None and nm.index(SMOOTH_MOD) > first_no:
            mods.move(nm.index(SMOOTH_MOD), first_no)
            moved = True
    bv = mods.get(BEVEL_MOD)
    if bv is not None and names().index(BEVEL_MOD) != len(mods) - 1:
        mods.move(names().index(BEVEL_MOD), len(mods) - 1)
        moved = True
    return moved


def obb_min_extent_in(ob):
    me = ob.data
    M = np.array(VC.W(ob))
    n = len(me.vertices)
    co = np.empty(n * 3)
    me.vertices.foreach_get("co", co)
    P = (co.reshape(n, 3) @ M[:3, :3].T) / IN
    if n < 4:
        return 0.0
    w, ev = np.linalg.eigh(np.cov((P - P.mean(0)).T))
    pr = (P - P.mean(0)) @ ev
    return float((pr.max(0) - pr.min(0)).min())


def mods_step(row, ob, rec, res, notes):
    """smooth_by_angle + noexp_bevel. Returns True when the stack changed."""
    changed = False
    added = rec.setdefault("mods", [])
    if row.get("smooth_by_angle"):
        md = ob.modifiers.get(SMOOTH_MOD)
        deg = smooth_deg(row)
        if md is None:
            foreign = [m.name for m in ob.modifiers if SL.is_smoothing_mod(m)]
            me = ob.data
            if foreign:
                notes.append(f"smooth skipped: other smoothing modifier {foreign}")
            elif getattr(me, "has_custom_normals", False):
                notes.append("smooth skipped: authored custom normals")
            else:
                m = SL.metrics(me, thrs=(deg,))
                if m.get("faceted%d" % int(deg), 0) == 0:
                    notes.append(f"smooth skipped: nothing to smooth under {deg:g} deg")
                else:
                    ng = smooth_group()
                    md = ob.modifiers.new(SMOOTH_MOD, "NODES")
                    md.node_group = ng
                    set_smooth_angle(md, ng, deg)
                    md.show_viewport = md.show_render = True
                    added.append(SMOOTH_MOD)
                    res.append(f"smooth {deg:g} deg ({m['faceted%d' % int(deg)]} faceted edges)")
                    changed = True
        else:
            ng = md.node_group
            if ng is not None and (get_smooth_angle(md, ng) is None or abs(get_smooth_angle(md, ng) - deg) > 0.01):
                set_smooth_angle(md, ng, deg)
                res.append(f"smooth angle reset to {deg:g}")
                changed = True
    if row.get("noexp_bevel"):
        bv = ob.modifiers.get(BEVEL_MOD)
        if bv is None:
            if getattr(getattr(ob, "vlmSettings", None), "use_bake", False):
                notes.append("bevel skipped: use_bake object ignores NoExp (the bevel would export)")
            else:
                thick = obb_min_extent_in(ob)
                w_in = min(BEVEL_W_IN, max(0.0015, 0.25 * thick))
                k = float(np.mean(np.abs(ob.scale))) or 1.0
                bv = ob.modifiers.new(BEVEL_MOD, "BEVEL")
                bv.affect = "EDGES"
                bv.offset_type = "OFFSET"
                bv.width = w_in * IN / k / bpy.context.scene.unit_settings.scale_length
                bv.segments = BEVEL_SEGS
                bv.profile = 0.5
                bv.limit_method = "ANGLE"
                bv.angle_limit = math.radians(BEVEL_ANGLE)
                bv.use_clamp_overlap = True
                bv.harden_normals = False
                bv.show_viewport = bv.show_render = True
                added.append(BEVEL_MOD)
                res.append(f"bevel NoExp {w_in:.4f} in x {BEVEL_SEGS}")
                changed = True
    if normalise_stack(ob):
        res.append("stack reordered (Smooth before NoExp, Bevel NoExp last)")
        changed = True
    return changed


OWN_MODS = (SMOOTH_MOD, BEVEL_MOD)


def eval_counts(ob, skip=()):
    """Faces of the evaluated mesh as VLM EXPORTS it (modifiers applied up to the first `NoExp` one) and as the BAKE renders it (all of them),
    in a scratch scene, with the modifiers named in `skip` switched off."""
    out = []
    for stop in (True, False):
        sc = D.scenes.new("vlm_apply_tmp")
        tmp = ob.copy()
        tmp.hide_viewport = False
        sc.collection.objects.link(tmp)
        seen = False
        for md in tmp.modifiers:
            if "NoExp" in md.name:
                seen = seen or stop
            md.show_viewport = md.show_render = not ((stop and seen) or md.name in skip)
        vl = sc.view_layers[0]
        vl.update()
        dg = vl.depsgraph
        dg.update()
        em = D.meshes.new_from_object(tmp.evaluated_get(dg), depsgraph=dg)
        out.append(len(em.polygons))
        D.meshes.remove(em)
        D.objects.remove(tmp)
        D.scenes.remove(sc)
    return tuple(out)


# ================================================================================================ parking
def collidable(ob):
    return any(k.endswith("collidable") and bool(ob[k]) for k in ob.keys())


def ref_collection(ob):
    pc = CFG.get("park_collections") or {}
    want = pc.get("physics" if collidable(ob) else "off")
    if want and D.collections.get(want):
        return D.collections[want]
    kind = "physics" if collidable(ob) else "off"
    for c in D.collections:
        if c.name.upper().startswith("REF") and kind in c.name.lower():
            return c
    c = D.collections.get("REF" + SEP + "Parked") or D.collections.new("REF" + SEP + "Parked")
    if c.name not in {x.name for x in bpy.context.scene.collection.children_recursive}:
        bpy.context.scene.collection.children.link(c)
    return c


def park(ob, rec, res):
    tgt = ref_collection(ob)
    p = {"cols": [c.name for c in ob.users_collection], "hide_render": ob.hide_render, "display_type": ob.display_type, "locks": [list(ob.lock_location), list(ob.lock_rotation), list(ob.lock_scale)],
         "to": tgt.name}
    rec["park"] = p
    for c in list(ob.users_collection):
        c.objects.unlink(ob)
    tgt.objects.link(ob)
    ob.hide_render = True
    mem = [o for o in tgt.objects if o is not ob]
    if mem:
        ob.display_type = mem[0].display_type
        ob.lock_location, ob.lock_rotation, ob.lock_scale = mem[0].lock_location, mem[0].lock_rotation, mem[0].lock_scale
    res.append(f"parked to {tgt.name}")


def unpark(ob, rec):
    p = rec.get("park")
    if not p:
        return
    for c in list(ob.users_collection):
        c.objects.unlink(ob)
    for cn in p["cols"]:
        if D.collections.get(cn):
            D.collections[cn].objects.link(ob)
    ob.hide_render = p["hide_render"]
    ob.display_type = p["display_type"]
    ob.lock_location, ob.lock_rotation, ob.lock_scale = p["locks"]


# ================================================================================================ kit: brushed steel
def geo_hash(ob):
    me = ob.data
    n = len(me.vertices)
    co = np.empty(n * 3, np.float32)
    me.vertices.foreach_get("co", co)
    lv = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", lv)
    M = np.array(VC.W(ob), np.float32)
    return hashlib.md5(co.tobytes() + lv.tobytes() + M.tobytes()).hexdigest()


def kit_steel(entries, rep):
    """entries: [(row, ob)] of the brushed-steel kit. One object = one grain group. Returns the number of objects changed."""
    sys.path.insert(0, os.path.join(os.path.expanduser(CFG["kit_root"]), "brushed-steel-look"))
    import bs_apply_look as bs
    import bs_grain as BG
    layers = {r.get("uv_layer") for r, _ in entries}
    assert len(layers) == 1 and None not in layers, f"kit rows need ONE uv_layer name (the kit materials are shared): {layers}"
    layer = layers.pop()
    bs.set_uv_layer(layer)
    plain = wear = None
    nchanged = 0
    for row, ob in entries:
        rec = tag_of(ob)
        k = rec.get("kit")
        res = rep.setdefault(ob.name, {}).setdefault("changes", [])
        gh = geo_hash(ob)
        mats_now = [s.material.name if s.material else None for s in ob.material_slots]
        if k and k.get("geo") == gh and k.get("layer") == layer and ob.data.uv_layers.get(layer) and mats_now == k.get("mats") and not k.get("refused"):
            continue
        if k and k.get("refused") and k.get("geo") == gh:
            rep[ob.name]["skipped"] = "kit refused earlier: " + "; ".join(k["refused"])[:200]
            continue
        me = ob.data
        kind = row.get("kit_kind") or BG.pick_kind(ob)
        m_in = BG.mesh_in(ob)
        had_layer = me.uv_layers.get(layer) is not None
        created = None
        problems = []
        note = []
        for attempt in ("grain", "tabs", "bracket"):
            if attempt == "bracket":
                uv, cls, info = (lambda r: (r[0], r[1], r[2]))(BG.bracket_layout(m_in))
                kind_used = "bracket"
            else:
                uv, cls, info = BG.grain_layout([ob], kind)[ob.name]
                kind_used = kind
                if attempt == "tabs":
                    ubr, _, _ = BG.bracket_layout(m_in)
                    cls = cls.copy().astype("<U5")
                    for f in np.nonzero(cls == "deck")[0]:
                        loops = np.arange(m_in["ls"][f], m_in["ls"][f] + m_in["lt"][f])
                        uv[loops] = ubr[loops]
                        cls[f] = "tab"
                    kind_used = kind + "+tabs"
            w = BG.write_uv(ob, uv, layer)
            created = created or w
            problems = []
            infos = BG.kit_checks(ob, cls, problems, bs)
            if not problems:
                break
            note.append(f"{attempt}: {len(problems)} kit-check problem(s)")
        if problems:
            if not had_layer:
                me.uv_layers.remove(me.uv_layers[layer])
            rec["kit"] = dict(geo=gh, refused=problems)
            set_tag(ob, rec)
            rep[ob.name]["refused"] = problems
            log(f"KIT REFUSED {ob.name}: {problems[:2]}")
            continue
        if plain is None:
            plain, wear = bs.ensure_materials(update=False)
        env = BG.env_bvh([ob], collection=BAKE_COL) if kind_used not in ("bracket",) else None
        deck = BG.deck_bvh([(ob, cls)]) if kind_used.startswith("ramp") else None
        if kind_used == "bracket":
            wearf = np.zeros(len(cls), bool)
            bstats = {}
        else:
            bstats = {}
            wearf = BG.ball_side(ob, cls, uv, env, deck=deck, stats=bstats)
        # slots: [wear?] plain [invisible originals]; faces on an Invisible slot keep an Invisible slot
        cur_mats = [s.material for s in ob.material_slots]
        cur_idx = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get("material_index", cur_idx)
        invis = np.array([bool(cur_mats[i] is not None and cur_mats[i].name.startswith(INVIS)) if i < len(cur_mats) else False for i in cur_idx])
        inv_mat = next((m for m in cur_mats if m is not None and m.name.startswith(INVIS)), None)
        want = ([wear] if wearf.any() else []) + [plain] + ([inv_mat] if invis.any() and inv_mat else [])
        ip = 1 if wearf.any() else 0
        idx = np.where(invis, len(want) - 1, np.where(wearf, 0, ip)).astype(np.int32)
        rec2 = tag_of(ob)
        kit = dict(geo=gh, layer=layer, kind=kind_used, layer_created=bool(created == "created" and not had_layer))
        if "kit" in rec2 and rec2["kit"].get("orig_mats") is not None:
            kit["orig_mats"], kit["orig_idx"] = rec2["kit"]["orig_mats"], rec2["kit"]["orig_idx"]
            kit["layer_created"] = rec2["kit"].get("layer_created", kit["layer_created"])
        else:
            kit["orig_mats"] = [m.name if m else None for m in cur_mats]
            kit["orig_idx"] = [int(x) for x in cur_idx]
        me.materials.clear()
        for m in want:
            me.materials.append(m)
        me.polygons.foreach_set("material_index", idx)
        me.update()
        cut = 0.45 if kind_used.startswith("ramp") else 0.0
        ob["rr_wear_cut"] = float(cut)
        ob["rr_kind"] = "floor" if kind_used == "bracket" else "wall"
        kit["mats"] = [m.name if m else None for m in want]
        rec2["kit"] = kit
        set_tag(ob, rec2)
        faces = {c: int((cls == c).sum()) for c in sorted(set(cls.tolist()))}
        res.append(f"kit {layer}: {kind_used} grain {created or 'identical'}; faces {faces}; wear faces {int(wearf.sum())}; slots {kit['mats']}; checks ok")
        rep[ob.name]["grain"] = dict(kind=kind_used, layer=created or "identical", faces=faces, wear_faces=int(wearf.sum()), ball_side=bstats, retries=note,
                                      checks={c: {a: b for a, b in v.items() if a in ("u_vs_travel_deg", "u_vs_horizontal_deg", "v_vs_world_up_deg", "wall_min_v_in", "texel_in_per_uv_u", "texel_in_per_uv_v", "travel_given")} for c, v in infos.items()})
        nchanged += 1
    return nchanged


def kit_restore(ob, rec):
    k = rec.get("kit")
    if not k or k.get("orig_mats") is None:
        return
    me = ob.data
    me.materials.clear()
    for n in k["orig_mats"]:
        me.materials.append(D.materials.get(n) if n else None)
    me.polygons.foreach_set("material_index", np.array(k["orig_idx"], np.int32))
    me.update()
    if k.get("layer_created") and me.uv_layers.get(k["layer"]):
        me.uv_layers.remove(me.uv_layers[k["layer"]])
    for key in ("rr_wear_cut", "rr_kind"):
        if key in ob:
            del ob[key]


# ================================================================================================ rows
def apply_rows(rows, rep):
    members = bake_members()
    kit_entries = []
    changed_objs = set()
    for row in rows:
        n = row["object"]
        if ONLY and n not in ONLY:
            continue
        r = rep.setdefault(n, dict(action=row["action"], changes=[]))
        ob = D.objects.get(n)
        if ob is None or ob.type not in ("MESH", "CURVE"):
            r["skipped"] = "object not in the file"
            continue
        if ob not in members:
            r["skipped"] = f"not in {BAKE_COL} (parked / dropped by another step)"
            continue
        rec = tag_of(ob)
        res = r["changes"]
        act = row["action"]
        if act == "keep":
            if row.get("bake_recommendation") is False:
                park(ob, rec, res)
                set_tag(ob, rec)
                changed_objs.add(n)
            else:
                r["note"] = "keep: no change"
            continue
        if act == "kit":
            if row.get("kit") == "brushed-steel-look":
                if not NO_KIT:
                    kit_entries.append((row, ob))
            else:
                r["skipped"] = f"kit '{row.get('kit')}' belongs to its own phase (not applied here)"
            # modifiers below still apply to a steel row
        mat = None
        touched = False
        if act == "toolkit":
            if row.get("keep_image"):
                mat, ch = derived_mat(row, ob)
            else:
                mat, ch = toolkit_mat(row["toolkit_file"], row["toolkit_material"]), False
        elif act == "custom":
            mat, ch = custom_mat(row["custom_spec"])
        if mat is not None:
            if ch:
                res.append(f"material {mat.name}")
                touched = True
            n_slots = slots_to(ob, mat, rec)
            if n_slots:
                res.append(f"{n_slots} slot(s) -> {mat.name}")
                touched = True
        if mods_step(row, ob, rec, res, r.setdefault("notes", [])):
            touched = True
        if touched:
            set_tag(ob, rec)
            changed_objs.add(n)
    if kit_entries:
        kit_rep = {}
        nk = kit_steel(kit_entries, kit_rep)
        for n, v in kit_rep.items():
            rep[n].update({k: v[k] for k in v if k != "changes"})
            rep[n]["changes"] += v.get("changes", [])
            if v.get("changes"):
                changed_objs.add(n)
    return changed_objs


def restore_all(rep):
    n = 0
    for ob in list(D.objects):
        if TAG not in ob:
            continue
        rec = tag_of(ob)
        r = rep.setdefault(ob.name, dict(changes=[]))
        for mn in rec.get("mods", []):
            md = ob.modifiers.get(mn)
            if md:
                ob.modifiers.remove(md)
        kit_restore(ob, rec)
        slots_restore(ob, rec)
        unpark(ob, rec)
        del ob[TAG]
        r["changes"].append("restored")
        n += 1
    for m in list(D.materials):
        if m.get("vlm_apply_made") and m.users == 0:
            D.materials.remove(m)
    return n


def main():
    global CFG
    if not TABLE:
        raise SystemExit("usage: vlm_apply_table.py -- --table MAP.json [--dry|--save|--restore] [--only A,B] [--report out.json]")
    CFG = json.load(open(TABLE))
    rows = CFG["rows"]
    before = VC.capture_state(bpy)
    rep = {}
    if RESTORE:
        n = restore_all(rep)
        changed = n > 0
        log(f"restore: {n} object(s)")
    else:
        changed = bool(apply_rows(rows, rep))
        loc = localise_toolkit_links()
        if loc:
            log("made local (were linked from the toolkit):", loc)
            rep["_localised_node_groups"] = loc
            gone = {f"node_groups:{n}" for n in loc}                 # intentional: not a vanished library link (Guard 6)
            before["linked_ids"] = [x for x in before["linked_ids"] if x not in gone]
            changed = True
    # export-stack proof on every object this run touched: our modifiers must not change what VLM exports
    bad = []
    if changed and not RESTORE:
        for name, r in rep.items():
            ob = D.objects.get(name) if not name.startswith("_") else None
            if ob is None or not any(m.name in OWN_MODS for m in ob.modifiers) or not r.get("changes"):
                continue
            exp_with, full_with = eval_counts(ob)
            exp_wo, _ = eval_counts(ob, skip=OWN_MODS)
            r["eval_faces"] = dict(export_with=exp_with, export_without_ours=exp_wo, bake_render=full_with)
            if exp_with != exp_wo:
                bad.append((name, exp_wo, exp_with))
        for b_ in bad:
            log("WARN our modifiers change the exported face count:", b_)
        if not bad:
            log("export-stack proof: our modifiers add 0 faces to the export on every touched object")
    out = opt("--report") or os.path.join(os.path.dirname(os.path.abspath(TABLE)), "apply_report.json")
    summary = {}
    for name, r in rep.items():
        if name.startswith("_"):
            continue
        key = r.get("action", "?")
        s = summary.setdefault(key, dict(rows=0, applied=0, skipped=0, already=0))
        s["rows"] += 1
        if r.get("skipped") or r.get("refused"):
            s["skipped"] += 1
        elif r.get("changes"):
            s["applied"] += 1
        else:
            s["already"] += 1
    json.dump(dict(table=TABLE, restore=RESTORE, changed=changed, summary=summary, objects=rep), open(out, "w"), indent=1, default=str)
    log("summary", json.dumps(summary))
    log("report ->", out)
    if not changed:
        log("NOTHING TO DO")
        return
    if SAVE:
        VC.assert_libraries_intact(bpy, before)
        VC.backup_and_save(bpy, "restore-table" if RESTORE else "apply-table")
    else:
        log("dry run: nothing saved (use --save)")


main()
