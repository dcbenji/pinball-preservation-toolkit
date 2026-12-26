#!/usr/bin/env python3
"""Post-export prune: drop what nothing in the exported table uses. Run after EVERY VLM export (vlm_reexport.py) + script embed.
Skill copy, canonical from 2026-10-06 (source TableC/blender/bake2k/p4/p4_prune.py, the author: build012cand 561.7 -> 180.8 MB).

  vpx_prune.py <in.vpx> <out.vpx> [--script SIDECAR.vbs] [--dry-run] [--report REPORT.md] [--json REPORT.json]
              [--vpxtool PATH] [--extra-script F.vbs ...] [--keep PATTERN ...] [--work DIR] [--keep-work]
              [--ignore-comments] [--extract-dir DIR]

Works on a vpxtool extract -> edit -> assemble -> verify. The input .vpx is never touched. `--dry-run` writes only the report.

What is removed (everything else stays):
  images / materials / sounds  no kept item, no table setting and no script text refers to them
  game items                   Primitive / Wall / Ramp / Flasher / Light that is hidden AND not collidable AND not named by the
                               script (word, string literal, "Prefix" & n, & "Suffix", Item_Event sub, or member of a script-used
                               collection) AND not the `surface` etc. of a kept item AND not Controller*/--keep
  cleared (kept)               image / normal_map / light_map / side_image of a hidden, collidable, script-unreferenced item
Never touched: collidable items, every Bumper/Flipper/Gate/Kicker/Plunger/Spinner/Trigger/HitTarget/Timer/TextBox/LightSequencer,
the script, table settings, collections' members that stay.
Script names = every \\w word of the sidecar (comments included unless --ignore-comments) and of --extra-script files
(a controller plugin's .vbs), plus string literals, prefix/suffix literals around `&`, and `Item_Hit`-style event subs.
"""
import argparse, collections, fnmatch, json, os, re, shutil, subprocess, sys, tempfile

ALWAYS_KEEP_TYPES = None  # everything not in CAND_TYPES
CAND_TYPES = ("Primitive", "Wall", "Ramp", "Flasher", "Light")
EVENTS = ("hit", "unhit", "timer", "init", "spin", "slingshot", "dropped", "raised", "collide", "animate", "limiteventspos",
          "limitevents", "switched", "paint", "dblclick", "click", "pulse", "exit", "keyup", "keydown")
IMG_FIELDS_CLEAR = ("image", "normal_map", "light_map", "side_image", "image_a", "image_b")


# ---------------------------------------------------------------- script scan
def scan_script(text, ignore_comments=False):
    """-> words, literals, prefixes, suffixes (all lowercase). Prefix/suffix only from code, never comments."""
    words, lits, pre, suf, lwords = set(), set(), set(), set(), set()
    for line in text.splitlines():
        i, n, code, cmt = 0, len(line), [], ""
        segs = []  # (start, end, literal) for string literals in code
        while i < n:
            c = line[i]
            if c == '"':
                j, buf = i + 1, []
                while j < n:
                    if line[j] == '"':
                        if j + 1 < n and line[j + 1] == '"':
                            buf.append('"'); j += 2; continue
                        break
                    buf.append(line[j]); j += 1
                segs.append((i, j, "".join(buf)))
                code.append(" ")
                i = j + 1
            elif c == "'":
                cmt = line[i + 1:]; break
            else:
                code.append(c); i += 1
        stripped = "".join(code).strip().lower()
        if stripped.startswith("rem ") or stripped == "rem":
            cmt = line; segs = []; code = []
        for a, b, lit in segs:
            lits.add(lit.lower())
            for w in re.findall(r"\w+", lit.lower()):
                if not w.isdigit(): words.add(w); lwords.add(w)
            k = b + 1
            while k < n and line[k] in " \t": k += 1
            namelike = re.fullmatch(r"[A-Za-z0-9_.\-]+", lit) is not None  # skips log/message strings
            if k < n and line[k] == "&" and namelike:
                pre.add(lit.lower())
            k = a - 1
            while k >= 0 and line[k] in " \t": k -= 1
            if k >= 0 and line[k] == "&" and namelike:
                suf.add(lit.lower())
        for w in re.findall(r"\w+", "".join(code).lower()):
            if not w.isdigit(): words.add(w)  # bare numbers are never names (image "11" vs a loop count)
        if cmt and not ignore_comments:
            for w in re.findall(r"\w+", cmt.lower()):
                if not w.isdigit(): words.add(w)
    return words, lits, pre, suf, lwords


class Script:
    def __init__(self, texts, ignore_comments):
        self.words, self.lits, self.pre, self.suf, self.lwords = set(), set(), set(), set(), set()
        for t in texts:
            w, l, p, s, lw = scan_script(t, ignore_comments)
            self.words |= w; self.lits |= l; self.pre |= p; self.suf |= s; self.lwords |= lw
        self.pre = {p for p in self.pre if len(p) >= 2}
        self.suf = {s for s in self.suf if len(s) >= 2}
        self.pre_hits = collections.Counter(); self.suf_hits = collections.Counter()

    def why(self, name):
        """-> reason string or None. name case-insensitive."""
        n = name.lower()
        if n in self.words: return "script word"
        if n in self.lits: return "script literal"
        for p in self.pre:
            if n.startswith(p): return f'script prefix "{p}"'
        for s in self.suf:
            if n.endswith(s): return f'script suffix "{s}"'
        for ev in EVENTS:
            if f"{n}_{ev}" in self.words: return f"script event sub {name}_{ev}"
        return None

    def asset_why(self, name):
        """images / materials / sounds are only ever named inside string literals (bare identifiers cannot be asset names):
        exact literal, a word inside a literal (delimited lists), or a Prefix/Suffix literal around &."""
        n = name.lower()
        if n in self.lits: return "script literal"
        if n in self.lwords: return "word in script literal"
        for p in self.pre:
            if n.startswith(p): return f'script prefix "{p}"'
        for s in self.suf:
            if n.endswith(s): return f'script suffix "{s}"'
        return None


# ---------------------------------------------------------------- helpers
def jload(p):
    with open(p, encoding="utf-8") as f: return json.load(f)

def jsave(p, d):
    with open(p, "w", encoding="utf-8") as f: json.dump(d, f, indent=2, ensure_ascii=False)

def fsize(p):
    try: return os.path.getsize(p)
    except OSError: return 0

def walk_strings(o, skip=("name", "blink_pattern"), key=None):
    if isinstance(o, str):
        yield key, o
    elif isinstance(o, dict):
        for k, v in o.items():
            if k in skip: continue
            yield from walk_strings(v, skip, k)
    elif isinstance(o, list):
        for v in o: yield from walk_strings(v, skip, key)

def mb(b): return f"{b / 1048576:.2f} MB"


# ---------------------------------------------------------------- analysis
def analyse(ex, script, keep_patterns):
    gi_list = jload(os.path.join(ex, "gameitems.json"))
    items = {}  # file_name -> dict
    for e in gi_list:
        fn = e["file_name"]; t = fn.split(".", 1)[0]
        j = jload(os.path.join(ex, "gameitems", fn))
        d = j[t]
        stem = fn[:-5]
        size = fsize(os.path.join(ex, "gameitems", fn)) + fsize(os.path.join(ex, "gameitems", stem + ".obj"))
        items[fn] = dict(fn=fn, type=t, name=d.get("name", stem.split(".", 1)[1]), d=d, wrap=j, size=size, stem=stem)
    by_name = {it["name"].lower(): it for it in items.values()}

    images = jload(os.path.join(ex, "images.json"))
    mats = jload(os.path.join(ex, "materials.json"))
    sounds = jload(os.path.join(ex, "sounds.json")) if os.path.exists(os.path.join(ex, "sounds.json")) else []
    colls = jload(os.path.join(ex, "collections.json"))
    gd = jload(os.path.join(ex, "gamedata.json"))
    img_names = {e["name"].lower() for e in images}
    mat_names = {e["name"].lower() for e in mats}

    def visible(it):
        d, t = it["d"], it["type"]
        if t == "Wall": return bool(d.get("is_top_bottom_visible") or d.get("is_side_visible"))
        if t == "Light": return bool(d.get("visible"))
        return bool(d.get("is_visible", True))

    def collidable(it):
        return bool(it["d"].get("is_collidable", False))

    # script-used collections
    used_colls = {c["name"] for c in colls if script.why(c["name"])}
    seq_colls = {it["d"].get("collection", "") for it in items.values() if it["type"] == "LightSequencer"}
    used_colls |= {c for c in seq_colls if c}
    coll_members = {}
    for c in colls:
        if c["name"] in used_colls:
            for m in c["items"]: coll_members.setdefault(m.lower(), c["name"])

    keep, reason = set(), {}
    def mark(fn, why):
        if fn not in keep: keep.add(fn); reason[fn] = why; return True
        return False
    for fn, it in items.items():
        n = it["name"]
        if it["type"] not in CAND_TYPES: mark(fn, f"functional type {it['type']}"); continue
        if collidable(it): mark(fn, "collidable"); continue
        if it["d"].get("is_dmd"): mark(fn, "DMD flasher"); continue
        if visible(it): mark(fn, "visible"); continue
        w = script.why(n)
        if w: mark(fn, w); continue
        if n.lower() in coll_members: mark(fn, f"member of script-used collection {coll_members[n.lower()]}"); continue
        if n.lower().startswith("controller"): mark(fn, "controller item"); continue
        if any(fnmatch.fnmatch(n, p) for p in keep_patterns): mark(fn, "--keep pattern"); continue
    # fixpoint: kept items refer to others (surface, image_src_link, ...)
    changed = True
    while changed:
        changed = False
        for fn in list(keep):
            it = items[fn]
            for k, v in walk_strings(it["d"]):
                o = by_name.get(v.lower())
                if o and o["fn"] not in keep and o["fn"] != fn:
                    if mark(o["fn"], f"referenced by {it['name']}.{k}"): changed = True
    removed_items = [it for fn, it in items.items() if fn not in keep]

    # clear unused images on hidden, collidable, script-unreferenced items (they are never drawn)
    cleared = []
    for fn in keep:
        it = items[fn]
        if it["type"] not in CAND_TYPES or visible(it) or script.why(it["name"]): continue
        if it["name"].lower() in coll_members: continue
        for f in IMG_FIELDS_CLEAR:
            if it["d"].get(f): cleared.append((it, f, it["d"][f]))

    # references after the edits
    img_refs = collections.defaultdict(list); mat_refs = collections.defaultdict(list)
    clr = {(id(it), f) for it, f, _ in cleared}
    def reg(owner, d, type_label, owner_it=None):
        for k, v in walk_strings(d):
            if owner_it is not None and (id(owner_it), k) in clr: continue
            lv = v.lower()
            if lv in img_names: img_refs[lv].append(f"{type_label} {owner}.{k}")
            if lv in mat_names: mat_refs[lv].append(f"{type_label} {owner}.{k}")
    for fn in keep: reg(items[fn]["name"], items[fn]["d"], items[fn]["type"], items[fn])
    # VPX draws a primitive named playfield_mesh INSTEAD of the built-in playfield, so with a hidden one the table image is never drawn
    pm = by_name.get("playfield_mesh")
    pf_clear = gd["image"] if (pm and not visible(pm) and not pm["d"].get("image") and gd.get("image")) else None
    reg("Table", {k: v for k, v in gd.items() if not (pf_clear and k == "image")}, "table")
    for e in images + mats + sounds: pass
    sound_refs = {}
    img_script, mat_script, snd_script = {}, {}, {}
    for e in images:
        w = script.asset_why(e["name"])
        if w: img_script[e["name"].lower()] = w
    for e in mats:
        w = script.asset_why(e["name"])
        if w: mat_script[e["name"].lower()] = w
    for e in sounds:
        w = script.asset_why(e["name"])
        if w: snd_script[e["name"].lower()] = w
    keep_img = lambda n: any(fnmatch.fnmatch(n, p) for p in keep_patterns)
    keep_mat = lambda n: keep_img(n) or n.lower() in ("default", "playfield") or fnmatch.fnmatch(n.lower(), "vlm.*")  # VLM toolchain materials + VPX default-name materials (tiny)

    def file_for(dirn, e):
        stem = e.get("name_dedup", e["name"])
        d = os.path.join(ex, dirn)
        for f in os.listdir(d):
            if os.path.splitext(f)[0].lower() == stem.lower(): return os.path.join(d, f)
        return None
    imgs_removed, imgs_kept = [], []
    for e in images:
        n = e["name"].lower(); p = file_for("images", e)
        info = dict(name=e["name"], size=fsize(p) if p else 0, path=p, entry=e)
        if n in img_refs or n in img_script or keep_img(e["name"]):
            info["by"] = (img_refs.get(n) or [])[:3] or [img_script.get(n, "--keep")]
            info["script_only"] = n not in img_refs
            imgs_kept.append(info)
        else: imgs_removed.append(info)
    mats_removed, mats_kept = [], []
    for e in mats:
        n = e["name"].lower()
        info = dict(name=e["name"], entry=e)
        if n in mat_refs or n in mat_script or keep_mat(e["name"]): info["by"] = (mat_refs.get(n) or [])[:3] or [mat_script.get(n, "--keep")]; mats_kept.append(info)
        else: mats_removed.append(info)
    snd_removed, snd_kept = [], []
    for e in sounds:
        n = e["name"].lower(); p = file_for("sounds", e)
        info = dict(name=e["name"], size=fsize(p) if p else 0, path=p, entry=e)
        if n in snd_script or keep_img(e["name"]): info["by"] = [snd_script.get(n, "--keep")]; snd_kept.append(info)
        else: snd_removed.append(info)
    return dict(items=items, keep=keep, reason=reason, removed_items=removed_items, cleared=cleared,
                imgs_removed=imgs_removed, imgs_kept=imgs_kept, mats_removed=mats_removed, mats_kept=mats_kept,
                snd_removed=snd_removed, snd_kept=snd_kept, colls=colls, images=images, mats=mats, sounds=sounds,
                gi_list=gi_list, used_colls=used_colls, gd=gd, pf_clear=pf_clear)


# ---------------------------------------------------------------- report
def report(A, script, size_in, size_out, dry):
    L = []
    P = L.append
    ri = A["removed_items"]; it_size = sum(i["size"] for i in ri)
    ir = A["imgs_removed"]; sr = A["snd_removed"]
    P(f"# prune report ({'DRY RUN' if dry else 'applied'})")
    P(f"- input .vpx {mb(size_in)}" + (f", output .vpx {mb(size_out)} ({mb(size_in - size_out)} smaller, {100 * (size_in - size_out) / size_in:.1f}%)" if size_out else ""))
    P("- sizes below are EXTRACTED sizes (images/sounds as vpxtool writes them, items = json + obj text); the real .vpx saving is the line above")
    P(f"- images removed {len(ir)}/{len(A['images'])} ({mb(sum(i['size'] for i in ir))}); kept {len(A['imgs_kept'])} ({mb(sum(i['size'] for i in A['imgs_kept']))})")
    P(f"- materials removed {len(A['mats_removed'])}/{len(A['mats'])}")
    P(f"- sounds removed {len(sr)}/{len(A['sounds'])} ({mb(sum(i['size'] for i in sr))})")
    P(f"- game items removed {len(ri)}/{len(A['items'])} (extracted {mb(it_size)}); images cleared on {len(A['cleared'])} hidden collidable items")
    cnt = collections.Counter(i["type"] for i in ri); P("- removed items by type: " + ", ".join(f"{k} {v}" for k, v in cnt.items()))
    P("\n## Script prefix/suffix literals (names starting/ending with these count as used)")
    P("prefix: " + ", ".join(sorted(f'"{p}"' for p in script.pre)))
    P("suffix: " + ", ".join(sorted(f'"{s}"' for s in script.suf)))
    P("\n## Kept items, by reason")
    rc = collections.Counter(re.sub(r'"[^"]*"|\b[\w.]+$', "", r) if r.startswith("referenced by") else r for r in A["reason"].values())
    for r, n in rc.most_common(): P(f"- {n} x {r}")
    P("\n## Removed images")
    for i in sorted(ir, key=lambda x: -x["size"]): P(f"- {i['name']}  {mb(i['size'])}")
    P("\n## Kept images that only the script names (option variants etc.; candidates if the user drops the option)")
    so = [i for i in A["imgs_kept"] if i["script_only"]]
    for i in sorted(so, key=lambda x: -x["size"]): P(f"- {i['name']}  {mb(i['size'])}  [{i['by'][0]}]")
    P("\n## Kept images, largest 25 (why)")
    for i in sorted(A["imgs_kept"], key=lambda x: -x["size"])[:25]: P(f"- {i['name']}  {mb(i['size'])}  <- {'; '.join(i['by'])}")
    P("\n## Removed materials")
    P(", ".join(m["name"] for m in A["mats_removed"]) or "(none)")
    P("\n## Removed sounds")
    for i in sorted(sr, key=lambda x: -x["size"]): P(f"- {i['name']}  {mb(i['size'])}")
    P("\n## Removed game items (largest 60, then names)")
    for i in sorted(ri, key=lambda x: -x["size"])[:60]: P(f"- {i['type']} {i['name']}  {mb(i['size'])}")
    P("all: " + ", ".join(f"{i['type']}.{i['name']}" for i in ri))
    P("\n## Table settings cleared")
    P(f"- table image '{A['pf_clear']}' (hidden playfield_mesh draws the playfield; the bake is the visual)" if A["pf_clear"] else "- none")
    P("\n## Images cleared on hidden collidable items")
    for it, f, v in A["cleared"]: P(f"- {it['type']} {it['name']}.{f} = {v}")
    return "\n".join(L)


# ---------------------------------------------------------------- apply
def apply(A, ex):
    gdir = os.path.join(ex, "gameitems")
    for it in A["removed_items"]:
        for ext in (".json", ".obj"):
            p = os.path.join(gdir, it["stem"] + ext)
            if os.path.exists(p): os.remove(p)
    rm_fn = {it["fn"] for it in A["removed_items"]}
    jsave(os.path.join(ex, "gameitems.json"), [e for e in A["gi_list"] if e["file_name"] not in rm_fn])
    rm_names = {it["name"] for it in A["removed_items"]}
    for c in A["colls"]: c["items"] = [m for m in c["items"] if m not in rm_names]
    jsave(os.path.join(ex, "collections.json"), A["colls"])
    for it, f, v in A["cleared"]:
        it["d"][f] = ""
    for it in {id(i): i for i, _, _ in A["cleared"]}.values():
        jsave(os.path.join(gdir, it["fn"]), it["wrap"])
    for key, rem, fname in (("images", A["imgs_removed"], "images.json"), ("sounds", A["snd_removed"], "sounds.json")):
        drop = {id(i["entry"]) for i in rem}
        for i in rem:
            if i["path"] and os.path.exists(i["path"]): os.remove(i["path"])
        jsave(os.path.join(ex, fname), [e for e in A[key] if id(e) not in drop])
    if A["pf_clear"]:
        A["gd"]["image"] = ""; jsave(os.path.join(ex, "gamedata.json"), A["gd"])
    drop = {id(i["entry"]) for i in A["mats_removed"]}
    jsave(os.path.join(ex, "materials.json"), [e for e in A["mats"] if id(e) not in drop])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("vpx_in"); ap.add_argument("vpx_out", nargs="?")
    ap.add_argument("--script", help="sidecar .vbs (default: script.vbs inside the extract)")
    ap.add_argument("--extra-script", action="append", default=[], help="more scripts whose names count as used (a controller plugin's .vbs)")
    ap.add_argument("--keep", action="append", default=[], help="fnmatch name pattern to always keep (any kind)")
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--ignore-comments", action="store_true")
    ap.add_argument("--report"); ap.add_argument("--json")
    ap.add_argument("--vpxtool", default=os.path.expanduser("~/.local/bin/vpxtool"))
    ap.add_argument("--work"); ap.add_argument("--keep-work", action="store_true")
    ap.add_argument("--extract-dir", help="reuse an existing extract (read-only use with --dry-run)")
    a = ap.parse_args()
    if not a.dry_run and not a.vpx_out: ap.error("vpx_out required unless --dry-run")
    work = a.work or tempfile.mkdtemp(prefix="p4prune-")
    os.makedirs(work, exist_ok=True)
    ex = a.extract_dir or os.path.join(work, "ex")
    if not a.extract_dir:
        subprocess.run([a.vpxtool, "extract", "-f", a.vpx_in, "-o", ex], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    texts = [open(a.script or os.path.join(ex, "script.vbs"), encoding="utf-8", errors="replace").read()]
    texts += [open(p, encoding="utf-8", errors="replace").read() for p in a.extra_script]
    script = Script(texts, a.ignore_comments)
    A = analyse(ex, script, a.keep)
    size_in = os.path.getsize(a.vpx_in); size_out = 0
    if not a.dry_run:
        if a.script: shutil.copyfile(a.script, os.path.join(ex, "script.vbs"))  # embedded script = sidecar (the sidecar wins at runtime anyway)
        apply(A, ex)
        subprocess.run([a.vpxtool, "assemble", "-f", ex, a.vpx_out], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        v = subprocess.run([a.vpxtool, "verify", a.vpx_out], capture_output=True, text=True)
        print("verify:", (v.stdout + v.stderr).strip().splitlines()[-1])
        if v.returncode != 0: sys.exit("verify failed")
        size_out = os.path.getsize(a.vpx_out)
    txt = report(A, script, size_in, size_out, a.dry_run)
    if a.report: open(a.report, "w").write(txt + "\n")
    if a.json:
        json.dump(dict(removed_items=[f"{i['type']}.{i['name']}" for i in A["removed_items"]],
                       removed_images=[i["name"] for i in A["imgs_removed"]], removed_materials=[m["name"] for m in A["mats_removed"]],
                       removed_sounds=[i["name"] for i in A["snd_removed"]], size_in=size_in, size_out=size_out),
                  open(a.json, "w"), indent=1)
    print("\n".join(txt.splitlines()[:9]))
    if not a.work and not a.keep_work and not a.extract_dir: shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
