#!/usr/bin/env python3
"""vlm_hdr_clamp.py: clamp the hot pixels of a VLM bake's cached renders, between pass 1 and pass 2. Needs numpy + OpenEXR (render-pc
`~/venvs/exr`, home-server `~/.venvs/vlm-tools`; a box without them: rsync the Renders to one that has, clamp, rsync back).

  python vlm_hdr_clamp.py <Renders dir> <record.json> --config <clamp.json | the table's bake config> [--dry]

Table-neutral since 2026-11-16 (from Table E te_hdr_clamp.py). A chain after_pass1 step; name <record.json> in the config's
chain.pass2_requires so pass 2 refuses without it.

Why: VLM stores every lightmap of a scenario divided by the scenario's hdr_range = the max of its 'Group' renders (and the Influence
files) over lit pixels. One hot pixel (a bulb seen directly) sets the range and crushes everything else.

Config = a JSON with these keys at the top level or under "hdr_clamp":
  "scenarios": ["F-Flasher1", "GIa", ...]   REQUIRED, explicit. There is no default list. A scenario with no render file = exit 2:
                                            a stale list that matches nothing must never read as "clamped".
  "bake": 100            cap of '<scn> - Bake - <obj>.exr'
  "influence": 100       cap of '<scn> - Influence - <obj>.exr' (default = bake)
  "group": 300           cap of '<scn> - Group N.exr'
  "group_f": 100         cap of the Group files of scenarios starting with "f_prefix" (default "F-")
  "objects": {"Playfield": 300}             per-object cap of Bake files (the board takes more)
  "zero": {"F-Flasher1": ["Dome1.bulb"]}    Bake + Influence files set to all zero (a light's own bulb mesh, hidden in VPX)
Files are rewritten in place, atomically (tmp + rename), same header / compression / pixel type; only files with a pixel over the cap.
Idempotent. --dry: report only. Exit: 0 done, 2 refused (bad config, a scenario without files, an unknown zero object).
"""
import glob
import json
import os
import sys


def load_cfg(path):
    """-> the validated clamp dict. Raises ValueError."""
    with open(path) as f:
        raw = json.load(f)
    c = raw.get("hdr_clamp", raw)
    sc = c.get("scenarios")
    if not (isinstance(sc, list) and sc and all(isinstance(x, str) and x for x in sc)):
        raise ValueError(f"{path}: 'scenarios' must be a non-empty list of scenario names (explicit: there is no default list)")
    if len(set(sc)) != len(sc):
        raise ValueError(f"{path}: duplicate scenario names")
    out = dict(scenarios=sc, bake=float(c.get("bake", 100)), group=float(c.get("group", 300)), f_prefix=c.get("f_prefix", "F-"),
               objects={k: float(v) for k, v in (c.get("objects") or {}).items()}, zero={k: list(v) for k, v in (c.get("zero") or {}).items()})
    out["influence"] = float(c.get("influence", out["bake"]))
    out["group_f"] = float(c.get("group_f", out["group"]))
    bad = sorted(set(out["zero"]) - set(sc))
    if bad:
        raise ValueError(f"{path}: 'zero' names scenarios that are not in 'scenarios': {bad}")
    return out


def plan(renders, c):
    """[(path, kind, scenario, object, cap or None for zero)] + the problems (scenarios without files, zero objects without a file)."""
    jobs, probs = [], []
    e = glob.escape(renders)
    for sc in c["scenarios"]:
        n0 = len(jobs)
        zero = set(c["zero"].get(sc, []))
        seen = set()
        for p in sorted(glob.glob(os.path.join(e, glob.escape(sc) + " - Group *.exr"))):
            jobs.append((p, "group", sc, None, c["group_f"] if sc.startswith(c["f_prefix"]) else c["group"]))
        for kind, sep, cap in (("bake", " - Bake - ", c["bake"]), ("influence", " - Influence - ", c["influence"])):
            for p in sorted(glob.glob(os.path.join(e, glob.escape(sc) + sep + "*.exr"))):
                obj = os.path.basename(p)[len(sc) + len(sep):-4]
                if obj in zero:
                    seen.add(obj)
                    jobs.append((p, kind, sc, obj, None))
                else:
                    jobs.append((p, kind, sc, obj, c["objects"].get(obj, cap) if kind == "bake" else cap))
        if len(jobs) == n0:
            probs.append(f"scenario {sc!r}: no '{sc} - Group/Bake/Influence' file in {renders}")
        probs += [f"zero: {sc!r} has no Bake / Influence file of object {o!r}" for o in sorted(zero - seen)]
    return jobs, probs


def rewrite(path, cap, dry):
    """Clamp (cap None = zero) every channel of one EXR. -> (max before, max after, pixels changed)."""
    import numpy as np
    import OpenEXR
    f = OpenEXR.File(path)
    ch = f.channels()
    before = after = 0.0
    n = 0
    for k in ch:
        px = ch[k].pixels
        before = max(before, float(px.max()))
        new = np.zeros_like(px) if cap is None else np.minimum(px, px.dtype.type(cap))
        n = max(n, int((px > 0).sum()) if cap is None else int((px > cap).sum()))
        after = max(after, float(new.max()))
        ch[k].pixels = new.astype(px.dtype)
    if n and not dry:
        f.write(path + ".tmp")
        os.replace(path + ".tmp", path)
    return before, after, n


def main(a):
    if len(a) < 2 or "--config" not in a or a.index("--config") + 1 >= len(a):
        print(__doc__)
        return 2
    rd, logp, dry = a[0], a[1], "--dry" in a
    try:
        c = load_cfg(a[a.index("--config") + 1])
    except (ValueError, OSError) as e:
        print(f"HDR CLAMP REFUSED: {e}", flush=True)
        return 2
    jobs, probs = plan(rd, c)
    if probs:
        for m in probs:
            print(f"HDR CLAMP REFUSED: {m}", flush=True)
        print("nothing was changed", flush=True)
        return 2
    print(f"caps: bake {c['bake']:g} influence {c['influence']:g} group {c['group']:g} group {c['f_prefix']}* {c['group_f']:g} objects {c['objects']} "
          f"zero {c['zero']}; {len(c['scenarios'])} scenarios, {len(jobs)} files{' (DRY: nothing written)' if dry else ''}", flush=True)
    log = {}
    for sc in c["scenarios"]:
        rows = [(os.path.basename(p), kind, obj, cap) + rewrite(p, cap, dry) for p, kind, s2, obj, cap in jobs if s2 == sc]
        ch = [r for r in rows if r[6]]
        gm = max([r[4] for r in rows if r[1] == "group"] or [0])
        ga = max([r[5] for r in rows if r[1] == "group"] or [0])
        print("%-24s %4d files | group max %9.1f -> %7.1f | files changed %3d (px %8d) | zeroed %s" % (
            sc, len(rows), gm, ga, len(ch), sum(r[6] for r in ch), [r[2] for r in ch if r[3] is None and r[1] == "bake"]), flush=True)
        log[sc] = dict(files=len(rows), changed=[dict(file=r[0], kind=r[1], cap=r[3], before=r[4], after=r[5], px=r[6]) for r in ch])
    if not dry:
        os.makedirs(os.path.dirname(os.path.abspath(logp)), exist_ok=True)
        json.dump(dict(renders=os.path.abspath(rd), caps={k: c[k] for k in ("bake", "influence", "group", "group_f", "objects", "zero")}, scenarios=log), open(logp, "w"), indent=1)
    print(f"HDR CLAMP {'DRY ' if dry else ''}done: {sum(len(v['changed']) for v in log.values())} files changed in {len(log)} scenarios"
          + ("" if dry else f"; record {logp}"), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
