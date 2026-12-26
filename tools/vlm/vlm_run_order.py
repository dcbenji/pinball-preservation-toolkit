"""G26: run-order manifest + ownership check (recipe `recipes/vpx-conversion.md` step 7.5 + Guard 5; table-agnostic, no table names inside).

A table's live-file steps (each an idempotent script that edits `<T>-VLM.blend` and saves through `vlm_common.backup_and_save`) must run in
ONE known order, and no two steps may quietly fight over the same (object, property): a re-run of an older step undoes a later decision
(gotchas "An idempotent patch that runs LAST", "A board re-merge"). `<t>_run_order.json` records that order and who owns what.

    cd tools/vlm && ./vlm_locked_run.sh --wait <t>_table.json vlm_run_order.py -- --check <t>_run_order.json [--report r.json] [--only a,b]
                                                                                   [--passes 2] [--strict-owns] [--blend X.blend] [--verbose]
    python3 vlm_run_order.py --list <t>_run_order.json          # plain Python, no Blender: order, script paths exist, selectors well formed
    blender -b --factory-startup --python vlm_run_order.py -- --selftest                # synthetic 4-step chain (take the Mac lock yourself)

MANIFEST  `<t>_run_order.json`  (paths: `~`, `{root}` = table.json root, `{tools}` = this folder, `{dir}` = the manifest's folder)
    {"table": "...", "guard_files": ["{dir}/hide_list.json"],            # optional: files that must not change during a check (the live blend always is)
     "steps": [ {"name": "keep", "script": "{dir}/t_keep_apply.py", "args": ["--save"],   # script gets argv = [<table.json>, *args]
                 "once": false,                       # true = a first-run-only step (a re-run refuses or errors): that is a WARN, not a FAIL
                 "owns": [ {"objects": ["col:VLM.Bake", "!col:REF*"],   # entity selector (below); string or list
                            "kind": "object",         # object (default) | material | collection | image | world | scene | any
                            "props": ["vlmSettings.no_mesh_optimization"],     # property-path globs; "@exists" = creation / deletion
                            "shared": false,          # true | ["other_step", ...] = those steps write it too, on purpose (last writer wins, order is the contract)
                            "note": "why"} ]} ]}
    selector terms: `glob` (fnmatch on the name) | `re:<regex>` (fullmatch) | `col:<glob>` (members of a matching collection, recursive) |
    `!<term>` (exclusion). Positive terms are OR'ed, then exclusions removed. Property paths are the snapshot's keys (see `--report`:
    `location`, `parent`, `collections`, `vlmSettings.<f>`, `idprop.<key>`, `mesh.geometry`, `mesh.uv.<layer>`, `modifier.<name>`, `light.energy`,
    `material_slots`, material `nodes` / `links`, collection `children` / `layer.exclude`, scene `cycles.<f>` ...).

WHAT `--check` DOES  (the live blend is loaded in memory and NEVER saved: `vlm_common.backup_and_save`, `bpy.ops.wm.save_mainfile`
and `save_as_mainfile` are no-ops for the whole run, and the live blend's size + mtime are compared at the end)
    pass 1, pass 2 = the whole chain again.  Around every step a snapshot (every object / material / collection / image / world / scene property
    a conversion script writes; meshes by coordinate / UV hash) is diffed -> the (entity, property) pairs that step wrote.
    FAIL  CONFLICT      an (entity, property) written by two steps (observed), unless every writer declares it `shared`.
    FAIL  OVERLAP       two steps DECLARE the same (entity, property) in `owns` and not both `shared`. Needed because a converged file makes a
                        re-run write nothing (the value is already there), so the observed diff cannot see a second owner; the declarations can.
    FAIL  NON-IDEMPOTENT a step changes something in pass 2 (not excused by that step's `shared` declaration; also excused: the entity was RE-CREATED in pass 2 by a step this entry shares with, e.g. pose copies re-made every pass and re-unwrapped by a later step), or the chain's end state differs
                        between pass 1 and pass 2. Each is labelled `self` or `undone by <step>` (= Guard 5: a later step's decision re-opened).
    FAIL  REFUSED/ERROR a step stops (SystemExit with a message / exception) so it cannot be judged (a `once` step may: WARN).
    WARN  UNDECLARED    a write outside the step's `owns` (FAIL with --strict-owns). WARN SIDE-EFFECT a guard file changed on disk (its original bytes are restored).
Creation of an entity counts as `@exists` only (its initial properties belong to the creator); later edits of them are the editing step's writes.
Limits: a value written to what it already is is not a write (run it from a pre-install backup with --blend to see a first run); node-group
internals, animation, pixel data and view-layer selection are not tracked; module-level caches inside step scripts are dropped between
steps (script-folder modules are purged from sys.modules) so every step starts like a fresh process.
"""
import argparse
import contextlib
import fnmatch
import hashlib
import io
import json
import os
import re
import runpy
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
KINDS = {"object": "ob", "material": "ma", "collection": "co", "image": "im", "world": "wo", "scene": "sc"}
PREFIX_KIND = {v: k for k, v in KINDS.items()}
EXISTS = "@exists"


# ======================================================================= pure Python: manifest, selectors, analysis
def expand(s, ctx):
    s = os.path.expanduser(s)
    for k, v in ctx.items():
        s = s.replace("{" + k + "}", v)
    return s


def load_manifest(path, table_json=None):
    path = os.path.abspath(path)
    man = json.load(open(path))
    root = ""
    if table_json and os.path.isfile(table_json):
        root = os.path.expanduser(json.load(open(table_json)).get("root", ""))
    ctx = {"dir": os.path.dirname(path), "tools": HERE, "root": root}
    names = set()
    for i, st in enumerate(man["steps"]):
        for k in ("name", "script"):
            if k not in st:
                raise SystemExit(f"[run_order] step {i}: missing {k!r}")
        if st["name"] in names:
            raise SystemExit(f"[run_order] duplicate step name {st['name']!r}")
        names.add(st["name"])
        st["script"] = expand(st["script"], ctx)
        st["args"] = [expand(a, ctx) for a in st.get("args", [])]
        st.setdefault("owns", [])
        st["_i"] = i
        for o in st["owns"]:
            o.setdefault("kind", "object")
            if o["kind"] != "any" and o["kind"] not in KINDS:
                raise SystemExit(f"[run_order] step {st['name']}: unknown kind {o['kind']!r}")
            if isinstance(o.get("objects"), str):
                o["objects"] = [o["objects"]]
            if isinstance(o.get("props"), str):
                o["props"] = [o["props"]]
            for t in o.get("objects", []):
                if t.lstrip("!").startswith("re:"):
                    re.compile(t.lstrip("!")[3:])
            if not o.get("objects") or not o.get("props"):
                raise SystemExit(f"[run_order] step {st['name']}: every owns entry needs objects and props")
    man["guard_files"] = [expand(g, ctx) for g in man.get("guard_files", [])]
    man["_path"] = path
    return man


def eid(kind_prefix, name):
    return f"{kind_prefix}:{name}"


def split_eid(e):
    p, _, n = e.partition(":")
    return p, n


class Ctx:
    """Collection membership (recursive) and the property universe, accumulated over every snapshot of a run."""

    def __init__(self):
        self.direct = {}      # object eid -> set(collection names)
        self.children = {}    # collection name -> set(child names)
        self.universe = {}    # kind prefix -> set(property paths)
        self.entities = {}    # kind prefix -> set(names)
        self._anc = None

    def absorb(self, snap, full=True):
        for e, props in snap.items():
            p, n = split_eid(e)
            self.entities.setdefault(p, set()).add(n)
            if p == "ob":
                self.direct.setdefault(e, set()).update(props.get("collections", ()))
            elif p == "co":
                self.children.setdefault(n, set()).update(props.get("children", ()))
            if full:
                self.universe.setdefault(p, set()).update(props)
        self._anc = None

    def cols_of(self, e):
        if self._anc is None:
            parent = {}
            for c, ch in self.children.items():
                for x in ch:
                    parent.setdefault(x, set()).add(c)
            self._anc = {}
            for oe, cs in self.direct.items():
                seen, todo = set(), list(cs)
                while todo:
                    c = todo.pop()
                    if c not in seen:
                        seen.add(c)
                        todo.extend(parent.get(c, ()))
                self._anc[oe] = seen
        return self._anc.get(e, set())


def term_match(term, e, ctx):
    p, name = split_eid(e)
    if term.startswith("re:"):
        return re.fullmatch(term[3:], name) is not None
    if term.startswith("col:"):
        return p == "ob" and any(fnmatch.fnmatchcase(c, term[4:]) for c in ctx.cols_of(e))
    if term.startswith("glob:"):
        term = term[5:]
    return fnmatch.fnmatchcase(name, term)


def owns_match_entity(own, e, ctx):
    p, _ = split_eid(e)
    if own["kind"] != "any" and KINDS[own["kind"]] != p:
        return False
    pos = [t for t in own["objects"] if not t.startswith("!")]
    neg = [t[1:] for t in own["objects"] if t.startswith("!")]
    return any(term_match(t, e, ctx) for t in pos) and not any(term_match(t, e, ctx) for t in neg)


def owns_match_prop(own, prop):
    return any(fnmatch.fnmatchcase(prop, g) for g in own["props"])


def covering(step, e, prop, ctx):
    """owns entries of `step` that cover (entity, prop)"""
    return [o for o in step["owns"] if owns_match_prop(o, prop) and owns_match_entity(o, e, ctx)]


def shares(own, other_step):
    """does this owns entry excuse a shared write with `other_step`? `shared: true` = any step, `shared: [names]` = only those."""
    sh = own.get("shared")
    return sh is True or (isinstance(sh, list) and other_step in sh)


def diff_snap(a, b):
    """(entity, prop, old, new) for what changed between two snapshots. Creation / deletion = '@exists' only."""
    out = []
    for e, pb in b.items():
        pa = a.get(e)
        if pa is None:
            out.append((e, EXISTS, None, True))
            continue
        if pa is pb:
            continue
        for k in pa.keys() | pb.keys():
            va, vb = pa.get(k), pb.get(k)
            if va != vb:
                out.append((e, k, va, vb))
    for e in a.keys() - b.keys():
        out.append((e, EXISTS, True, None))
    return out


def analyse(man, writes, end1, end2, ctx, strict_owns=False):
    """writes[(pass, step_name)] = [(e, prop, old, new)]; end1 / end2 = snapshots at the end of pass 1 / 2.
    Returns dict(conflicts, overlaps, nonidem, undeclared)"""
    steps = {s["name"]: s for s in man["steps"]}
    order = [s["name"] for s in man["steps"]]
    # ---- observed double writes (any pass) -----------------------------------------------------------------------------
    writers = {}
    for (ps, sn), lst in writes.items():
        for e, prop, _, _ in lst:
            writers.setdefault((e, prop), set()).add(sn)
    conflicts = {}
    for (e, prop), sns in writers.items():
        if len(sns) < 2:
            continue
        if all(any(all(shares(o, x) for x in sns if x != sn) for o in covering(steps[sn], e, prop, ctx)) for sn in sns):
            continue
        key = (tuple(sorted(sns, key=order.index)), gprop(prop))
        conflicts.setdefault(key, []).append(e)
    # ---- declared overlaps ----------------------------------------------------------------------------------------------
    resolved = []   # (step, own, entities, props)
    for st in man["steps"]:
        for o in st["owns"]:
            kinds = [KINDS[o["kind"]]] if o["kind"] != "any" else list(ctx.entities)
            ents = {eid(k, n) for k in kinds for n in ctx.entities.get(k, ())}
            ents = {e for e in ents if owns_match_entity(o, e, ctx)}
            props = {pr for k in kinds for pr in ctx.universe.get(k, ()) if owns_match_prop(o, pr)} | {pr for pr in o["props"] if "*" not in pr and "?" not in pr and "[" not in pr}
            resolved.append((st["name"], o, ents, props))
    overlaps = {}
    for i in range(len(resolved)):
        for j in range(i + 1, len(resolved)):
            (sa, oa, ea, pa), (sb, ob_, eb, pb) = resolved[i], resolved[j]
            if sa == sb or (shares(oa, sb) and shares(ob_, sa)):
                continue
            ce, cp = ea & eb, pa & pb
            if ce and cp:
                overlaps.setdefault((sa, sb, tuple(sorted(cp))), set()).update(ce)
    # ---- pass 2 / fixpoint ----------------------------------------------------------------------------------------------
    last1 = {}
    for sn in order:
        for e, prop, _, _ in writes.get((1, sn), ()):
            last1[(e, prop)] = sn
    nonidem = {}
    recreated = {}      # entity -> steps that created it in pass 2 (an earlier step re-makes it every pass: a later step re-filling it is the replay, not a drift)
    for sn in order:
        for e, prop, _, _ in writes.get((2, sn), ()):
            if prop == EXISTS:
                recreated.setdefault(e, set()).add(sn)
    for sn in order:
        for e, prop, old, new in writes.get((2, sn), ()):
            mk = recreated.get(e, set()) - {sn}
            if prop != EXISTS and mk and any(any(shares(o, x) for x in mk) for o in covering(steps[sn], e, prop, ctx)):
                continue
            others = [x for x in order if x != sn and any((e2, p2) == (e, prop) for ps_ in (1, 2) for e2, p2, _, _ in writes.get((ps_, x), ()))]
            if others and any(all(shares(o, x) for x in others) for o in covering(steps[sn], e, prop, ctx)):
                continue
            other = [x for x in order if x != sn and any((e2, p2) == (e, prop) for ps in (1, 2) for e2, p2, _, _ in writes.get((ps, x), ()))]
            cause = ("undone by " + "/".join(other)) if other else "self"
            nonidem.setdefault((sn, cause, gprop(prop)), []).append((e, old, new))
    fix = diff_snap(end1, end2) if end2 is not None else []
    # ---- undeclared writes ----------------------------------------------------------------------------------------------
    undeclared = {}
    for (ps, sn), lst in writes.items():
        if ps != 1:
            continue
        for e, prop, _, _ in lst:
            if not covering(steps[sn], e, prop, ctx):
                undeclared.setdefault((sn, split_eid(e)[0], gprop(prop)), []).append(e)
    return dict(conflicts=conflicts, overlaps=overlaps, nonidem=nonidem, fixpoint=fix, undeclared=undeclared)


def gprop(prop):
    """group per-UV-layer paths in the report (mesh.uv.<layer> -> mesh.uv.*); every other path stays exact"""
    return "mesh.uv.*" if prop.startswith("mesh.uv.") else prop


def short(v, n=70):
    s = repr(v)
    return s if len(s) <= n else s[: n - 3] + "..."


def fmt_ents(es, n=4):
    es = sorted(set(es))
    return ", ".join(x.split(":", 1)[1] for x in es[:n]) + (f" (+{len(es) - n} more)" if len(es) > n else "")


# ======================================================================= Blender side: snapshot
_SKIP = {"rna_type", "matrix_world", "matrix_local", "dimensions", "mode", "session_uid", "is_evaluated", "original", "users", "tag",
         "active_material_index", "active_shape_key_index", "name", "name_full", "id_type", "use_nodes", "pixels", "bindcode", "buffers", "is_runtime_data", "preview", "bound_box"}
_PLIST = {}


def _plist(bpy, struct):
    key = struct.bl_rna.identifier
    lst = _PLIST.get(key)
    if lst is None:
        lst = []
        for p in struct.bl_rna.properties:
            if p.identifier in _SKIP or p.is_readonly or p.type == "COLLECTION":
                continue
            lst.append((p.identifier, p.type))
        _PLIST[key] = lst
    return lst


def _norm(bpy, v):
    if isinstance(v, float):
        return round(v, 6) + 0.0
    if isinstance(v, (bool, int, str)) or v is None:
        return v
    if isinstance(v, set):
        return tuple(sorted(v))
    if isinstance(v, bpy.types.ID):
        return v.name
    try:
        return tuple(_norm(bpy, x) for x in v)
    except TypeError:
        return repr(v)


def _simple(bpy, struct, prefix, out):
    if struct is None:
        return
    for ident, typ in _plist(bpy, struct):
        try:
            v = getattr(struct, ident)
        except Exception:
            continue
        if typ == "POINTER" and not isinstance(v, bpy.types.ID):
            continue
        if ident.startswith(("muv_", "mio3", "cursor_")):     # add-on UI state (magic_uv remembers the last image added), not a table property
            continue
        try:
            out[prefix + ident] = _norm(bpy, v)
        except Exception:      # add-on getters (e.g. magic_uv cursor props) raise outside the UI
            continue


def _idprops(bpy, idb, prefix, out):
    try:
        keys = list(idb.keys())
    except Exception:
        return
    for k in keys:
        if k.startswith("_"):
            continue
        v = idb[k]
        if hasattr(v, "to_dict"):
            v = v.to_dict()
        elif hasattr(v, "to_list"):
            v = v.to_list()
        out[f"{prefix}idprop.{k}"] = repr(v) if not isinstance(v, (int, float, str, bool)) else _norm(bpy, v)


def _h(*arrs):
    m = hashlib.md5()
    for a in arrs:
        m.update(a.tobytes())
    return m.hexdigest()[:16]


def _mesh_props(bpy, np, me, out, prefix="mesh."):
    nv, nl, npoly = len(me.vertices), len(me.loops), len(me.polygons)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    li = np.empty(nl, dtype=np.int32)
    me.loops.foreach_get("vertex_index", li)
    out[prefix + "geometry"] = (nv, npoly, _h(np.round(co, 6) + 0.0, li))
    names = []
    for uv in me.uv_layers:
        a = np.empty(nl * 2, dtype=np.float32)
        uv.data.foreach_get("uv", a)
        out[f"{prefix}uv.{uv.name}"] = _h(np.round(a, 5) + 0.0)
        names.append((uv.name, uv.active, uv.active_render))
    out[prefix + "uvlayers"] = tuple(names)
    out[prefix + "materials"] = tuple(m.name if m else None for m in me.materials)
    out[prefix + "attributes"] = tuple(sorted((a.name, a.data_type, a.domain) for a in me.attributes if not a.name.startswith(".")))
    sh = me.attributes.get("sharp_face")
    if sh is not None:
        b = np.empty(len(sh.data), dtype=np.bool_)
        sh.data.foreach_get("value", b)
        out[prefix + "sharp_face"] = _h(b)
    elif npoly:
        out[prefix + "smooth"] = None
    _idprops(bpy, me, prefix, out)


def _curve_props(bpy, np, cu, out):
    _simple(bpy, cu, "curve.", out)
    m = hashlib.md5()
    for sp in cu.splines:
        m.update(f"{sp.type}{sp.use_cyclic_u}{len(sp.points)}{len(sp.bezier_points)}".encode())
        if sp.type == "BEZIER":
            for bp in sp.bezier_points:
                m.update(repr((tuple(round(x, 6) for x in bp.co), tuple(round(x, 6) for x in bp.handle_left), tuple(round(x, 6) for x in bp.handle_right))).encode())
        else:
            a = np.empty(len(sp.points) * 4, dtype=np.float32)
            sp.points.foreach_get("co", a)
            m.update((np.round(a, 6) + 0.0).tobytes())
    out["curve.splines"] = m.hexdigest()[:16]


def _tree_props(bpy, tree, out, prefix=""):
    if tree is None:
        out[prefix + "nodes"] = None
        return
    nodes = []
    for n in sorted(tree.nodes, key=lambda x: x.name):
        row = [n.name, n.bl_idname, n.label, n.mute]
        for i in n.inputs:
            dv = getattr(i, "default_value", None)
            if dv is not None:
                row.append(_norm(bpy, dv) if not isinstance(dv, bpy.types.ID) else dv.name)
        for attr in ("image", "node_tree", "uv_map", "attribute_name", "interpolation", "distribution", "subsurface_method", "blend_type", "operation"):
            if hasattr(n, attr):
                v = getattr(n, attr)
                row.append(v.name if isinstance(v, bpy.types.ID) else v)
        if n.bl_idname.startswith("ShaderNodeVal"):
            row.append(_norm(bpy, getattr(n, "outputs")[0].default_value))
        nodes.append(tuple(row))
    out[prefix + "nodes"] = hashlib.md5(repr(nodes).encode()).hexdigest()[:16]
    out[prefix + "nodes.count"] = len(nodes)
    out[prefix + "links"] = hashlib.md5(repr(sorted((l.from_node.name, l.from_socket.identifier, l.to_node.name, l.to_socket.identifier) for l in tree.links)).encode()).hexdigest()[:16]


def snapshot(bpy, np):
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return _snapshot(bpy, np)


def _snapshot(bpy, np):
    D = bpy.data
    snap = {}
    for o in D.objects:
        p = {}
        _simple(bpy, o, "", p)
        _simple(bpy, getattr(o, "vlmSettings", None), "vlmSettings.", p)
        _idprops(bpy, o, "", p)
        p["type"] = o.type
        p["collections"] = tuple(sorted(c.name for c in o.users_collection))
        p["data"] = o.data.name if o.data else ""
        try:
            p["view.hide"] = o.hide_get()
        except Exception:
            p["view.hide"] = None
        p["material_slots"] = tuple((s.link, s.material.name if s.material else None) for s in o.material_slots)
        for m in o.modifiers:
            d = {}
            _simple(bpy, m, "", d)
            _idprops(bpy, m, "", d)
            p["modifier." + m.name] = hashlib.md5(repr(sorted(d.items(), key=lambda kv: kv[0])).encode()).hexdigest()[:16]
        p["modifiers"] = tuple(m.name for m in o.modifiers)
        d = o.data
        if o.type == "MESH":
            _mesh_props(bpy, np, d, p)
        elif o.type in ("CURVE", "SURFACE", "FONT"):
            _curve_props(bpy, np, d, p)
        elif o.type == "LIGHT":
            _simple(bpy, d, "light.", p)
            _idprops(bpy, d, "light.", p)
        elif o.type == "CAMERA":
            _simple(bpy, d, "camera.", p)
        snap[eid("ob", o.name)] = p
    for m in D.materials:
        p = {}
        _simple(bpy, m, "", p)
        _idprops(bpy, m, "", p)
        _tree_props(bpy, m.node_tree, p)
        snap[eid("ma", m.name)] = p
    lc_by_name = {}

    def walk(lc):
        lc_by_name[lc.name] = lc
        for c in lc.children:
            walk(c)
    for sc in D.scenes:
        for vl in sc.view_layers:
            walk(vl.layer_collection)
    for c in D.collections:
        p = {}
        _simple(bpy, c, "", p)
        _simple(bpy, getattr(c, "vlmSettings", None), "vlmSettings.", p)
        _idprops(bpy, c, "", p)
        p["children"] = tuple(sorted(x.name for x in c.children))
        lc = lc_by_name.get(c.name)
        if lc is not None:
            p["layer.exclude"], p["layer.hide_viewport"] = lc.exclude, lc.hide_viewport
        snap[eid("co", c.name)] = p
    for im in D.images:
        p = {}
        _simple(bpy, im, "", p)
        _simple(bpy, im.colorspace_settings, "colorspace.", p)
        p["size"] = tuple(im.size)
        p["packed"] = im.packed_file.size if im.packed_file else None
        p["has_data"] = im.has_data
        snap[eid("im", im.name)] = p
    for w in D.worlds:
        p = {}
        _simple(bpy, w, "", p)
        _idprops(bpy, w, "", p)
        _tree_props(bpy, w.node_tree, p)
        snap[eid("wo", w.name)] = p
    for s in D.scenes:
        p = {}
        _simple(bpy, s, "", p)
        for sub in ("render", "cycles", "view_settings", "display_settings", "eevee"):
            _simple(bpy, getattr(s, sub, None), sub + ".", p)
        _idprops(bpy, s, "", p)
        snap[eid("sc", s.name)] = p
    return snap


# ======================================================================= Blender side: running steps
class StepResult:
    def __init__(self):
        self.status, self.msg, self.secs, self.tail, self.saves = "OK", "", 0.0, [], []


def install_guards(bpy, saves):
    """Make every save a no-op for the run (and refuse a step that would open another file)."""
    sys.path.insert(0, HERE)
    import vlm_common

    def fake_backup_and_save(bpy_, tag, backups=None):
        saves.append(tag)
        print(f"[run_order] (in memory) backup_and_save({tag!r}) suppressed")

    vlm_common.backup_and_save = fake_backup_and_save
    real_ops, block_save = bpy.ops, ("save_mainfile", "save_as_mainfile", "save_userpref", "save_homefile")
    block_open = ("open_mainfile", "revert_mainfile", "read_homefile", "read_factory_settings")

    class _Wm:      # bpy.ops is a C module that builds `wm` fresh on every access (Blender 5.2), so patch `bpy.ops` itself with a proxy
        def __init__(self, real):
            self._real = real

        def __getattr__(self, attr):
            if attr in block_save:
                def noop(*a, **k):
                    saves.append("wm." + attr)
                    print(f"[run_order] (in memory) bpy.ops.wm.{attr} suppressed")
                    return {"FINISHED"}
                return noop
            if attr in block_open:
                def refuse(*a, **k):
                    raise SystemExit(f"[run_order] REFUSED: a step called bpy.ops.wm.{attr}, which would replace the in-memory blend under the check")
                return refuse
            return getattr(self._real, attr)

    class _Ops:
        def __getattr__(self, attr):
            return _Wm(getattr(real_ops, attr)) if attr == "wm" else getattr(real_ops, attr)

        def __dir__(self):
            return dir(real_ops)
    bpy.ops = _Ops()
    return real_ops


def run_step(bpy, st, table_json, verbose):
    r = StepResult()
    script = st["script"]
    if not os.path.isfile(script):
        r.status, r.msg = "ERROR", f"script not found: {script}"
        return r
    sdir = os.path.dirname(os.path.abspath(script))
    before_mods = set(sys.modules)
    argv0 = sys.argv
    sys.argv = [bpy.app.binary_path, "--python", script, "--", table_json] + list(st["args"])
    buf = io.StringIO()
    t0 = time.time()
    saved_path = list(sys.path)
    try:
        ctx = contextlib.nullcontext() if verbose else contextlib.redirect_stdout(buf)
        with ctx:
            runpy.run_path(script, run_name="__main__")
    except SystemExit as e:
        if e.code in (None, 0):
            pass
        else:
            r.status, r.msg = "REFUSED", str(e.code)[:300]
    except BaseException as e:      # noqa: BLE001  a step may raise anything
        r.status, r.msg = "ERROR", "".join(traceback.format_exception_only(type(e), e)).strip()[:300]
        buf.write("\n" + traceback.format_exc())
    finally:
        sys.argv = argv0
        sys.path[:] = saved_path
        for m in set(sys.modules) - before_mods:       # a step starts like a fresh process: drop modules loaded from its own folder
            f = getattr(sys.modules.get(m), "__file__", None)
            if f and os.path.abspath(f).startswith(sdir + os.sep) and os.path.dirname(os.path.abspath(f)) != HERE:
                sys.modules.pop(m, None)
    r.secs = time.time() - t0
    r.tail = buf.getvalue().strip().splitlines()[-14:]
    return r


def file_sig(p):
    try:
        s = os.stat(p)
        return (s.st_size, s.st_mtime_ns, hashlib.md5(open(p, "rb").read()).hexdigest() if s.st_size < 8 << 20 else None)
    except OSError:
        return None


def check(args, table_json):
    import bpy
    import numpy as np
    man = load_manifest(args.check, table_json)
    steps = man["steps"]
    if args.only:
        keep = set(args.only.split(","))
        unknown = keep - {s["name"] for s in steps}
        if unknown:
            raise SystemExit(f"[run_order] --only names not in the manifest: {sorted(unknown)}")
        steps = [s for s in steps if s["name"] in keep]
        man = dict(man, steps=steps)
    if args.blend and os.path.abspath(bpy.data.filepath or "") != os.path.abspath(args.blend):
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(args.blend))
    blend = os.path.abspath(bpy.data.filepath) if bpy.data.filepath else None     # None only in --selftest (synthetic scene)
    if blend is None and not args.selftest:
        raise SystemExit("[run_order] no blend loaded: run through vlm_locked_run.sh (or pass --blend)")
    guard = ([blend] if blend else []) + man["guard_files"]
    sig0 = {g: file_sig(g) for g in guard}
    orig_bytes = {}
    for g in man["guard_files"]:
        if os.path.isfile(g) and os.path.getsize(g) < 64 << 20:
            orig_bytes[g] = open(g, "rb").read()
    saves = []
    install_guards(bpy, saves)
    prog = open(os.path.splitext(args.report or man["_path"])[0] + ".progress.log", "w")

    def say(*a):
        line = " ".join(str(x) for x in a)
        print("[run_order]", line, flush=True)
        prog.write(line + "\n")
        prog.flush()

    T0 = time.time()
    say(f"check {os.path.basename(man['_path'])}: {len(steps)} steps x {args.passes} passes on {blend}")
    ctx = Ctx()
    t = time.time()
    snap = snapshot(bpy, np)
    ctx.absorb(snap)
    first = snap
    say(f"initial snapshot: {len(snap)} entities, {time.time() - t:.1f}s")
    writes, results, ends = {}, {}, {}
    for ps in range(1, args.passes + 1):
        for st in steps:
            res = run_step(bpy, st, table_json, args.verbose)
            t = time.time()
            after = snapshot(bpy, np)
            res.snap_secs = time.time() - t
            lst = diff_snap(snap, after)
            writes[(ps, st["name"])] = lst
            results[(ps, st["name"])] = res
            ctx.absorb(after, full=False)
            for e, prop, _, _ in lst:
                ctx.universe.setdefault(split_eid(e)[0], set()).add(prop)
            snap = after
            say(f"pass {ps} {st['name']:<22} {res.status:<7} {res.secs:6.1f}s run + {res.snap_secs:4.1f}s snap  writes {len(lst)}" + (f"  | {res.msg}" if res.msg else ""))
        ends[ps] = snap
    ctx.absorb(snap)
    ctx.absorb(first)
    A = analyse(man, writes, ends.get(1), ends.get(2) if args.passes >= 2 else None, ctx, args.strict_owns)
    sig1 = {g: file_sig(g) for g in guard}
    restored = []
    for g, data in orig_bytes.items():       # a step wrote a file (report, hide list, ...): put the original bytes back
        if open(g, "rb").read() != data:
            open(g, "wb").write(data)
            restored.append(g)
            sig1[g] = sig0[g]
    # ---------------------------------------------------------------------------------------------- verdict
    fails, warns = [], []
    for (sn_pass), res in results.items():
        st = next(s for s in steps if s["name"] == sn_pass[1])
        if res.status != "OK" and not st.get("once"):
            fails.append(f"{res.status} pass {sn_pass[0]} {sn_pass[1]}: {res.msg}")
        elif res.status != "OK":
            warns.append(f"{res.status} (once-only step, expected) pass {sn_pass[0]} {sn_pass[1]}: {res.msg[:160]}")
    for (sns, prop), es in sorted(A["conflicts"].items()):
        fails.append(f"CONFLICT {prop} written by {' + '.join(sns)} on {len(set(es))} entities: {fmt_ents(es)}")
    for (sa, sb, props), es in sorted(A["overlaps"].items()):
        fails.append(f"OVERLAP (declared) {sa} + {sb} both own {','.join(props)[:120]} on {len(es)} entities: {fmt_ents(es)}")
    for (sn, cause, prop), items in sorted(A["nonidem"].items()):
        e0, o0, n0 = items[0]
        fails.append(f"NON-IDEMPOTENT {sn} ({cause}) changes {prop} on {len(items)} entities in pass 2: {fmt_ents([x[0] for x in items])}  e.g. {short(o0, 40)} -> {short(n0, 40)}")
    if A["fixpoint"]:
        fails.append(f"NOT A FIXPOINT: end of pass 1 != end of pass 2 on {len({x[0] for x in A['fixpoint']})} entities / {len(A['fixpoint'])} properties: " +
                     "; ".join(f"{e}.{p}" for e, p, _, _ in A["fixpoint"][:4]))
    for (sn, kind, prop), es in sorted(A["undeclared"].items()):
        (fails if args.strict_owns else warns).append(f"UNDECLARED write {sn}: {PREFIX_KIND[kind]} {prop} on {len(es)}: {fmt_ents(es, 3)}")
    for g in restored:
        warns.append(f"SIDE-EFFECT: a step rewrote {g}; the original bytes were restored (give that step its dry/no-write argument)")
    for g in guard:
        if sig0[g] != sig1[g]:
            (fails if g == blend else warns).append(f"{'LIVE BLEND CHANGED' if g == blend else 'SIDE-EFFECT guard file changed'}: {g}")
    quiet = [s["name"] for s in steps if not writes.get((1, s["name"]))]
    if quiet:
        warns.append(f"steps that wrote nothing in pass 1 (file already converged; only their `owns` declarations are checked): {', '.join(quiet)}")
    if saves:
        say(f"{len(saves)} save call(s) suppressed ({len(set(saves))} distinct tags)")
    rep = dict(manifest=man["_path"], blend=blend, passes=args.passes, seconds=round(time.time() - T0, 1),
               steps=[dict(name=s["name"], pass1=dict(status=results[(1, s["name"])].status, secs=round(results[(1, s["name"])].secs, 1), writes=len(writes[(1, s["name"])]),
                                                       msg=results[(1, s["name"])].msg, tail=results[(1, s["name"])].tail if results[(1, s["name"])].status != "OK" else []),
                           pass2=(dict(status=results[(2, s["name"])].status, secs=round(results[(2, s["name"])].secs, 1), writes=len(writes[(2, s["name"])]), msg=results[(2, s["name"])].msg)
                                  if args.passes >= 2 else None),
                           observed=summarise(writes[(1, s["name"])])) for s in steps],
               fails=fails, warns=warns, universe={PREFIX_KIND[k]: sorted(v) for k, v in ctx.universe.items()})
    out = args.report or os.path.splitext(man["_path"])[0] + ".report.json"
    json.dump(rep, open(out, "w"), indent=1, default=str)
    say("=" * 70)
    for w in warns:
        say("WARN ", w)
    for f in fails:
        say("FAIL ", f)
    say(f"{'FAIL' if fails else 'PASS'}: {len(fails)} failure(s), {len(warns)} warning(s); {time.time() - T0:.0f}s total; report {out}")
    prog.close()
    sys.exit(1 if fails else 0)


def summarise(lst):
    """kind.prop -> [count, example entity names] (for authoring `owns` from a first run)"""
    d = {}
    for e, prop, _, _ in lst:
        k = f"{PREFIX_KIND[split_eid(e)[0]]}.{prop}"
        v = d.setdefault(k, [0, []])
        v[0] += 1
        if len(v[1]) < 4:
            v[1].append(split_eid(e)[1])
    return d


# ======================================================================= --list and --selftest
def do_list(path, table_json):
    man = load_manifest(path, table_json)
    bad = 0
    for st in man["steps"]:
        ok = os.path.isfile(st["script"])
        bad += not ok
        print(f"{st['_i'] + 1:>2}. {st['name']:<22} {'once ' if st.get('once') else '     '}{'OK     ' if ok else 'MISSING'} {st['script']} {' '.join(st['args'])}  [{len(st['owns'])} owns]")
    print(f"{len(man['steps'])} steps, {bad} missing scripts")
    sys.exit(1 if bad else 0)


def selftest():
    import tempfile
    import bpy
    tmp = tempfile.mkdtemp(prefix="run_order_selftest_")
    w = lambda n, s: open(os.path.join(tmp, n), "w").write(s)   # noqa: E731
    pre = "import bpy, sys\nsys.path.insert(0, %r)\nimport vlm_common\n" % HERE
    w("a.py", pre + "o = bpy.data.objects.get('Cube') or bpy.data.objects.new('Cube', None)\n"
                    "if 'Cube' not in bpy.context.scene.collection.objects: bpy.context.scene.collection.objects.link(o)\n"
                    "o['tag'] = 'A'; o.location = (1, 2, 3)\nvlm_common.backup_and_save(bpy, 'a')\n")
    w("b.py", pre + "bpy.data.objects['Cube']['tag'] = 'B'\nbpy.ops.wm.save_mainfile()\n")          # second writer of idprop.tag
    w("c.py", pre + "o = bpy.data.objects['Cube']; o['count'] = o.get('count', 0) + 1\n")             # not idempotent
    w("d.py", pre + "raise SystemExit('refusing: already done')\n")                                    # once-only refusal
    w("e0.py", pre + "o = bpy.data.objects.get('Fresh')\nif o: bpy.data.objects.remove(o)\n")                       # removes it (like hardware's undo of the pose copies) ...
    w("e.py", pre + "bpy.context.scene.collection.objects.link(bpy.data.objects.new('Fresh', None))\n")           # ... a later step re-creates it every pass
    w("f.py", pre + "bpy.data.objects['Fresh']['filled'] = 1\n")                                         # re-fills it: excused (not NON-IDEMPOTENT)
    man = {"steps": [{"name": n, "script": os.path.join(tmp, n + ".py"), "owns": [{"objects": "Cube", "props": [pr]}], "once": n == "d"}
                     for n, pr in (("a", "location"), ("b", "idprop.tag"), ("c", "idprop.count"), ("d", "none"))]}
    man["steps"] += [{"name": "e0", "script": os.path.join(tmp, "e0.py"), "owns": [{"objects": "Fresh", "props": ["@exists"], "shared": ["e"]}]},
                     {"name": "e", "script": os.path.join(tmp, "e.py"), "owns": [{"objects": "Fresh", "props": ["@exists"], "shared": ["e0", "f"]}]},
                     {"name": "f", "script": os.path.join(tmp, "f.py"), "owns": [{"objects": "Fresh", "props": ["idprop.filled"], "shared": ["e"]}]}]
    man["steps"][0]["owns"].append({"objects": "Cube", "props": ["idprop.tag", "@exists"]})
    mp = os.path.join(tmp, "ro.json")
    json.dump(man, open(mp, "w"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sys.argv = ["x", "--", "--check", mp, "--report", os.path.join(tmp, "rep.json")]
    try:
        check(argparse.Namespace(check=mp, report=os.path.join(tmp, "rep.json"), only=None, passes=2, strict_owns=False, blend=None, verbose=False, selftest=True), os.path.join(tmp, "t.json"))
    except SystemExit as e:
        rep = json.load(open(os.path.join(tmp, "rep.json")))
        f = "\n".join(rep["fails"])
        # expectations: CONFLICT idprop.tag (a+b), OVERLAP a+b on idprop.tag, NON-IDEMPOTENT c (self), refusal of d not a failure
        want = ["CONFLICT idprop.tag", "OVERLAP (declared) a + b", "NON-IDEMPOTENT c (self)"]
        miss = [x for x in want if x not in f]
        print("[selftest] failures seen:\n  " + "\n  ".join(rep["fails"]))
        bad = miss or "REFUSED" in f or e.code != 1 or "NON-IDEMPOTENT f" in f or "NON-IDEMPOTENT e" in f
        print("[selftest]", "FAIL, missing " + str(miss) if bad else "PASS")
        sys.exit(1 if bad else 0)
    print("[selftest] FAIL: check did not exit")
    sys.exit(1)


def main(argv):
    ap = argparse.ArgumentParser(description="run-order manifest + ownership check (G26)")
    ap.add_argument("table", nargs="?", help="<t>_table.json (always argv[0] after -- under vlm_locked_run.sh)")
    ap.add_argument("--check", metavar="RUN_ORDER_JSON")
    ap.add_argument("--list", metavar="RUN_ORDER_JSON")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--report", help="report json (default: next to the manifest, <name>.report.json)")
    ap.add_argument("--only", help="comma-separated step names (run just those, in manifest order)")
    ap.add_argument("--passes", type=int, default=2)
    ap.add_argument("--strict-owns", action="store_true", help="a write outside a step's declared owns is a FAIL, not a WARN")
    ap.add_argument("--blend", help="check a different .blend (e.g. a pre-install backup, to see a first run); default = the open live blend")
    ap.add_argument("--verbose", action="store_true", help="let the steps print")
    a = ap.parse_args(argv)
    if a.selftest:
        selftest()
    if a.list:
        do_list(a.list, a.table)
    if a.check:
        if not a.table:
            raise SystemExit("[run_order] need <table.json> before --check")
        check(a, os.path.abspath(a.table))
    ap.print_help()


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])
