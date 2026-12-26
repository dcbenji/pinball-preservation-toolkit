"""vlm_hdr_audit.py: blank + HDR hot-pixel check of a VLM bake's per-object renders, between pass 1 and pass 2. Read-only, CPU.
Runs inside Blender (it reads the EXRs with bpy, so a box without an OpenEXR venv can run it):

  nice blender -b --python vlm_hdr_audit.py -- <Renders dir> <out.json> (<scenario> ... | --scenarios-file FILE | --all)
        [--cap-f 100] [--cap 300] [--f-prefix F-] [--solid World] [--blank-ok REGEX] [--fail-blank] [--fail-hot]

Table-neutral since 2026-11-16 (from Table E te_hdr_audit.py + check b of te_rebake_microcheck.py). A chain after_pass1 step.

THE SCENARIO LIST IS EXPLICIT. Name the scenarios, give a file (one name per line, '#' comments), or say --all (every scenario that has a
'<scn> - Bake - <obj>.exr' file). No list = exit 2. A named scenario with no Bake file = exit 2 (a list that matches nothing must never
read as a clean audit: the old clamp did exactly that with a stale list).

Per file: max over RGB, pixels > 10 / 100 / 1000, p99.9, where the max is, blank or not.
  blank  no pixel with alpha > 0, or max RGB <= 1e-4. Reported per object: BLANK = its solid bake (--solid, default World) is blank, or
         every one of its images is. --blank-ok REGEX accepts objects where that is expected (clear glass). --fail-blank: exit 1 on any other.
  HOT    max over the cap: --cap-f (default 100) for scenarios starting with --f-prefix (flashers), --cap (default 300) for the rest.
         Reported always; --fail-hot: exit 1 when any file is hot (use it once the clamp has run, to prove the clamp took).
Writes <out.json>: {"scenarios": {scn: [rows]}, "hot": [...], "blank": [...], "caps": {...}}. Prints the top files per scenario.
Exit: 0 ok (or findings without a --fail flag), 1 a --fail flag tripped, 2 bad arguments / a scenario with no files.
"""
import glob
import json
import os
import re
import sys


def parse(argv):
    """-> dict(renders, out, scenarios (list or None), all, caps...). Raises ValueError with the message to print."""
    if len(argv) < 2:
        raise ValueError("usage: -- <Renders dir> <out.json> (<scenario> ... | --scenarios-file FILE | --all) [options]")
    val = {"--scenarios-file": None, "--cap-f": "100", "--cap": "300", "--f-prefix": "F-", "--solid": "World", "--blank-ok": None}
    flag = {"--all": False, "--fail-blank": False, "--fail-hot": False}
    names, i, rest = [], 0, argv[2:]
    while i < len(rest):
        a = rest[i]
        if a in val:
            if i + 1 >= len(rest):
                raise ValueError(f"{a} needs a value")
            val[a] = rest[i + 1]
            i += 2
        elif a in flag:
            flag[a] = True
            i += 1
        elif a.startswith("--"):
            raise ValueError(f"unknown option {a!r}")
        else:
            names.append(a)
            i += 1
    if val["--scenarios-file"]:
        with open(val["--scenarios-file"], encoding="utf-8") as fh:
            names += [x for x in (l.split("#", 1)[0].strip() for l in fh) if x]
    if flag["--all"] and names:
        raise ValueError("--all and a scenario list together: pick one")
    if not flag["--all"] and not names:
        raise ValueError("no scenario list: name the scenarios, give --scenarios-file FILE, or say --all (an empty list would audit nothing and pass)")
    if len(set(names)) != len(names):
        raise ValueError("duplicate scenario names")
    return dict(renders=argv[0], out=argv[1], scenarios=names or None, all=flag["--all"], cap_f=float(val["--cap-f"]), cap=float(val["--cap"]),
                f_prefix=val["--f-prefix"], solid=val["--solid"], blank_ok=val["--blank-ok"], fail_blank=flag["--fail-blank"], fail_hot=flag["--fail-hot"])


def bake_files(renders):
    """{scenario: {object: path}} from '<scn> - Bake - <obj>.exr'."""
    out = {}
    for p in sorted(glob.glob(os.path.join(glob.escape(renders), "* - Bake - *.exr"))):
        scn, obj = os.path.basename(p)[:-4].split(" - Bake - ", 1)
        out.setdefault(scn, {})[obj] = p
    return out


def file_row(obj, a):
    """One image as an (h, w, 4) float array -> its row. numpy only."""
    import numpy as np
    h, w = a.shape[:2]
    v = a[..., :3].max(axis=2)
    seen = v[a[..., 3] > 0] if a.shape[2] > 3 else v.ravel()
    mx = float(v.max()) if v.size else 0.0
    i = int(v.argmax()) if v.size else 0
    y, x = divmod(i, w) if w else (0, 0)
    pos = v[v > 0]
    return dict(obj=obj, w=w, h=h, max=mx, n10=int((v > 10).sum()), n100=int((v > 100).sum()), n1000=int((v > 1000).sum()),
                p999=float(np.percentile(pos, 99.9)) if pos.size else 0.0, nz=int(pos.size), x=x / w if w else 0.0, y=y / h if h else 0.0,
                blank=bool(seen.size == 0 or float(seen.max()) <= 1e-4))


def verdict(res, cap_f=100.0, cap=300.0, f_prefix="F-", solid="World", blank_ok=None):
    """res = {scn: [rows]} -> (hot [(scn, obj, max, cap)], blank [(obj, why)], accepted [obj])."""
    rx = re.compile(blank_ok) if blank_ok else None
    hot, per = [], {}
    for scn, rows in res.items():
        c = cap_f if scn.startswith(f_prefix) else cap
        for r in rows:
            if r["max"] > c:
                hot.append((scn, r["obj"], round(r["max"], 1), c))
            per.setdefault(r["obj"], {})[scn] = r["blank"]
    blank, accepted = [], []
    for obj, m in sorted(per.items()):
        why = f"its {solid} bake is blank" if m.get(solid) else "every one of its images is blank" if all(m.values()) else None
        if why:
            if rx and rx.search(obj):
                accepted.append(obj)
            else:
                blank.append((obj, why))
    return sorted(hot, key=lambda t: -t[2]), blank, accepted


def main():
    import bpy
    import numpy as np
    try:
        a = parse(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    except (ValueError, OSError) as e:
        print(f"HDR AUDIT REFUSED: {e}", flush=True)
        sys.exit(2)
    files = bake_files(a["renders"])
    scen = sorted(files) if a["all"] else a["scenarios"]
    missing = [s for s in scen if not files.get(s)]
    if missing or not scen:
        print(f"HDR AUDIT REFUSED: no '<scenario> - Bake - *.exr' in {a['renders']} for {missing or 'any scenario'} "
              f"(scenarios with files: {sorted(files)[:12]}{' ...' if len(files) > 12 else ''})", flush=True)
        sys.exit(2)
    res = {}
    for sc in scen:
        rows = []
        for obj, f in files[sc].items():
            im = bpy.data.images.load(f, check_existing=False)
            w, h = im.size
            px = np.empty(w * h * 4, np.float32)
            im.pixels.foreach_get(px)
            rows.append(file_row(obj, px.reshape(h, w, 4)))
            bpy.data.images.remove(im)
        rows.sort(key=lambda r: -r["max"])
        res[sc] = rows
        print("==", sc, len(rows), "files", flush=True)
        for r in rows[:4]:
            print("  %-34s max %9.1f  n>10 %7d  n>100 %6d  n>1000 %5d  p99.9 %7.2f  at u%.3f v%.3f%s" % (
                r["obj"][:34], r["max"], r["n10"], r["n100"], r["n1000"], r["p999"], r["x"], r["y"], "  BLANK" if r["blank"] else ""), flush=True)
    hot, blank, accepted = verdict(res, a["cap_f"], a["cap"], a["f_prefix"], a["solid"], a["blank_ok"])
    json.dump(dict(scenarios=res, hot=hot, blank=blank, blank_accepted=accepted, caps=dict(f=a["cap_f"], other=a["cap"], f_prefix=a["f_prefix"]),
                   audited=scen), open(a["out"], "w"))
    print(f"HDR AUDIT {len(scen)} scenarios, {sum(len(r) for r in res.values())} files: HOT {len(hot)} (caps {a['f_prefix']}* {a['cap_f']:g}, other {a['cap']:g}), "
          f"BLANK objects {len(blank)}, blank accepted {len(accepted)} -> {a['out']}", flush=True)
    for h in hot[:20]:
        print("  HOT   %s / %s max %.1f > %g" % h, flush=True)
    for b in blank[:20]:
        print("  BLANK %s: %s" % b, flush=True)
    bad = (a["fail_hot"] and hot) or (a["fail_blank"] and blank)
    print("HDR AUDIT " + ("FAIL" if bad else "OK" if not (hot or blank) else "OK (findings reported, no --fail flag)"), flush=True)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
