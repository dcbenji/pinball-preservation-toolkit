"""vlm_skip_log.py - table-neutral record of every skipped use_bake pair of a NATIVE VLM render step, and the per-scenario batching numbers.
(TA 2026-11-16, MODAPPLY_ORDER.md section 2. WIP, not reviewed.)

Where the native add-on (vpx_lightmapper/vlm_bake_skip.py, 38da619+) decides a skip, and what it already keeps:
  - insert reach   : vlm_bake_skip._reach_decide(obj, scenario) -> True = skip ('skipped_far' / 'skipped_occluded' counters). Only the counters reach
                     vlm.log ('. Insert reach: {...}'); the per-pair decisions live in _run['reach'] and are cleared by end_run(). install() wraps
                     _reach_decide in-process to keep them (rule, nearest distance / reach = margin).
  - influence first: proxy value per (scenario, object) is ALREADY written by the add-on to '<Bakes>/Renders/Influence First.json'
                     ({'key', 'values': [[scenario, object, value], ...]}); skip = value < factor x lm_threshold (0.1 x 0.01). Reused, not duplicated.
  - area of influence (aoi): batch path _reaches() / per-object loop light mask overlap = no overlap. Nothing numeric is kept; the pair is
                     logged as ". Baking '<obj>' for '<scenario>' ... - Skipped (no influence)" (the SAME line as the two rules above).
  So: every 'Skipped (no influence)' pair of the last render step in vlm.log = a skip; its rule = reach record, else Influence First.json under
  the threshold, else aoi.

In Blender (driver):  import vlm_skip_log as SL; SL.install()   # before the render operator (native only; no-op on legacy)
                      SL.write_csv(out_csv, vlm_log, renders_dir)  # after it; also writes <out_csv>.reach.json
                      print(SL.format_summary(SL.summarize(open(vlm_log, errors='replace').read())))
Offline (stdlib):     python3 vlm_skip_log.py <vlm.log or Blender log> <Renders dir> <out.csv> [--reach-json F] [--lm-threshold 0.01] [--factor 0.1]
                      python3 vlm_skip_log.py --summary <log>      calls per scenario / pairs per call / skip counts per rule
                      python3 vlm_skip_log.py --selftest
CSV columns: object, scenario, rule (insert-reach-far | insert-reach-occluded | influence-first | aoi), value, threshold, margin, detail.
  margin: influence-first = value / threshold (< 1; closest to 1 = the riskiest skip); reach = nearest light distance / reach (> 1; closest
  to 1 = riskiest); aoi = empty (no number exists).
"""
import csv
import json
import os
import re
import sys

REACH = {}          # (scenario, object) -> dict(rule, margin, detail), filled by the install() wrapper
_SKIP_RE = re.compile(r"Baking '(.+?)' for '(.+?)'.*- Skipped \(no influence\)")
_BATCH_RE = re.compile(r"\. Batch (\d+)/(\d+): baking (\d+) objects in (\d+) bake calls for '(.+?)'")
_LOOP_RE = re.compile(r"^\. Baking '(.+?)' for '(.+?)' \(\d+/\d+\)\. Progress")


def install():
    """Wrap the native add-on's reach decision to keep each skip. Idempotent. Returns a status string."""
    try:
        import vpx_lightmapper.vlm_bake_skip as SK
    except ImportError:
        return "skip log: no vlm_bake_skip (legacy add-on): reach skips not recorded"
    if getattr(SK._reach_decide, "_vlm_skip_log", False):
        return "skip log: already installed"
    orig = SK._reach_decide

    def _reach_decide(obj, scenario):
        st = SK._run.get("stats", {})
        far0, occ0 = st.get("skipped_far", 0), st.get("skipped_occluded", 0)
        skip = orig(obj, scenario)
        if skip:
            far = st.get("skipped_far", 0) > far0
            rec = dict(rule="insert-reach-far" if far else "insert-reach-occluded", margin=None, detail="")
            try:                                                     # nearest light distance / its reach (the add-on's own helpers)
                kd, mat_class, _s = SK._object_geometry(obj)
                ratios = []
                for light in scenario[3]:
                    reach = SK.vlm_utils.get_light_aoi_override(light)
                    if reach is None:
                        r0 = SK._light_r0(light)
                        reach = None if r0 is None else SK.REACH_FACTOR[mat_class] * r0
                    d = kd.find(light.matrix_world.translation)[2]
                    if reach and d is not None:
                        ratios.append((d / reach, light.name, d, reach))
                if ratios:
                    r, ln, d, reach = min(ratios)
                    rec.update(margin=round(r, 4), detail=f"{mat_class}; nearest {ln} {d / 0.0254:.2f} in, reach {reach / 0.0254:.2f} in")
            except Exception as e:                                   # noqa: BLE001  (a record without a margin beats a dead bake)
                rec["detail"] = f"margin not computed: {type(e).__name__}"
            REACH[(scenario[0], obj.name)] = rec
        return skip
    _reach_decide._vlm_skip_log = True
    SK._reach_decide = _reach_decide
    return "skip log: on (insert-reach decisions recorded)"


def last_render_text(text):
    """The last render step of a log that made bake calls ('. Bake options: vlm_area_aoi' starts a step; a resumed pass-2 step that only
    finds cached renders re-logs the skips but makes no call and is passed over; the driver's native-stats echo has neither)."""
    key = ". Bake options: vlm_area_aoi"
    starts = [m.start() for m in re.finditer(re.escape(key), text)]
    if not starts:
        return text
    ends = starts[1:] + [len(text)]
    segs = [text[a_:b_] for a_, b_ in zip(starts, ends)]
    for test in (lambda g: _BATCH_RE.search(g) or any(_LOOP_RE.match(x.strip()) and "Skipped" not in x for x in g.splitlines()),
                 lambda g: _SKIP_RE.search(g)):                     # 1st choice: a step with bake calls; else one with skips (a cached resume)
        for seg in reversed(segs):
            if test(seg):
                return seg
    return segs[-1]


def summarize(text):
    """Counts from the last render step of a log: bake calls / pairs per scenario (batch + per-object loop) and skipped pairs."""
    t = last_render_text(text)
    scen = {}
    for m in _BATCH_RE.finditer(t):
        s = scen.setdefault(m.group(5), dict(calls=0, pairs=0, loop_pairs=0))
        s["calls"] += int(m.group(4))
        s["pairs"] += int(m.group(3))
    skipped = set()
    for ln in t.splitlines():
        m = _SKIP_RE.search(ln)
        if m:
            skipped.add((m.group(2), m.group(1)))
            continue
        m = None if "Skipped" in ln else _LOOP_RE.match(ln.strip())   # 'Skipped since it is already rendered and cached' is no call
        if m:
            s = scen.setdefault(m.group(2), dict(calls=0, pairs=0, loop_pairs=0))
            s["calls"] += 1
            s["pairs"] += 1
            s["loop_pairs"] += 1
    reach = re.findall(r"\. Insert reach: (\{.*?\})", t)
    infl = re.findall(r"\. Influence first: (\d+) of (\d+) evaluated pairs under ([0-9.e-]+)", t)
    fin = re.findall(r"Batch bake finished: (\d+) pairs in (\d+) scenarios / (\d+) bake calls", t)
    head = re.findall(r"Batch bake: (\d+) objects batched, (\d+) left to the per object loop", t)
    return dict(scenarios=scen, skipped=sorted(skipped), reach=reach[-1] if reach else None, influence_first=infl[-1] if infl else None,
                batch_finished=fin[-1] if fin else None, batch_split=head[-1] if head else None)


def format_summary(s):
    sc = s["scenarios"]
    calls = sum(v["calls"] for v in sc.values())
    pairs = sum(v["pairs"] for v in sc.values())
    L = [f"bake calls {calls}, pairs baked {pairs} ({pairs / calls:.2f} pairs/call)" if calls else "no bake calls found in the last render step",
         f"batch split (batched, per-object loop): {s['batch_split']}; batch finished (pairs, scenarios, calls): {s['batch_finished']}",
         f"skipped pairs ('Skipped (no influence)'): {len(s['skipped'])}; insert reach {s['reach']}; influence first (skipped, evaluated, thr) {s['influence_first']}"]
    for name, v in sorted(sc.items()):
        L.append(f"  {name}: {v['calls']} calls, {v['pairs']} pairs ({v['pairs'] / v['calls']:.2f}/call; per-object loop {v['loop_pairs']})")
    return "\n".join(L)


def load_influence(renders_dir):
    p = os.path.join(renders_dir, "Influence First.json")
    try:
        with open(p) as f:
            return {(a, b): v for a, b, v in json.load(f)["values"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def rows(text, renders_dir, reach=None, lm_threshold=0.01, factor=0.1):
    reach = REACH if reach is None else reach
    infl = load_influence(renders_dir) if renders_dir else {}
    thr = factor * lm_threshold
    out = []
    for scen, obj in summarize(text)["skipped"]:
        r = reach.get((scen, obj))
        if r:
            out.append(dict(object=obj, scenario=scen, rule=r["rule"], value="", threshold="", margin=r.get("margin") if r.get("margin") is not None else "",
                            detail=r.get("detail", "")))
        elif (scen, obj) in infl and infl[(scen, obj)] < thr:
            v = infl[(scen, obj)]
            out.append(dict(object=obj, scenario=scen, rule="influence-first", value=f"{v:.6g}", threshold=f"{thr:g}", margin=f"{v / thr:.4f}",
                            detail="proxy value (Influence First.json)"))
        else:
            out.append(dict(object=obj, scenario=scen, rule="aoi", value="", threshold="", margin="", detail="no light-mask overlap (area of influence)"))
    return out


def write_csv(out_csv, log_path, renders_dir, reach=None, lm_threshold=0.01, factor=0.1):
    """Write the skipped-pair table (+ <out_csv>.reach.json with the in-process reach records). Returns {rule: count}."""
    text = open(log_path, errors="replace").read()
    reach = REACH if reach is None else reach
    rs = rows(text, renders_dir, reach, lm_threshold, factor)
    with open(out_csv + ".tmp", "w", newline="") as f:
        w = csv.DictWriter(f, ["object", "scenario", "rule", "value", "threshold", "margin", "detail"])
        w.writeheader()
        w.writerows(rs)
    os.replace(out_csv + ".tmp", out_csv)
    if reach:
        with open(out_csv + ".reach.json", "w") as f:
            json.dump([[s, o, r] for (s, o), r in sorted(reach.items())], f, indent=0)
    n = {}
    for r in rs:
        n[r["rule"]] = n.get(r["rule"], 0) + 1
    return n


def _selftest():
    import tempfile
    log = "\n".join([
        "old run . Baking 'X' for 'S0' - Skipped (no influence)",
        ". Bake options: vlm_area_aoi=True, vlm_insert_reach=True",
        "Batch bake: 9 objects batched, 2 left to the per object loop (['P', 'Q'])",
        ". Baking 'A' for 'I-l11' - Skipped (no influence)",
        ". Baking 'B' for 'I-l11' - Skipped (no influence)",
        ". Baking 'C' for 'GI-1' - Skipped (no influence)",
        ". Batch 1/2: baking 5 objects in 4 bake calls for 'World' (1/3). Progress is 25.29%, elapsed: 0:00:54, remaining: 0:06:35 for 130 renders",
        ". Batch 2/2: baking 1 objects in 1 bake calls for 'World' (1/3). Progress is 30%, elapsed: 0:01:54, remaining: 0:06:35 for 120 renders",
        ". Baking 'P' for 'World' (1/3). Progress is 48.28%, elapsed: 0:06:22, remaining: 0:09:53 for 90 renders",
        ". Baking 'P' for 'I-l11' (2/3). Progress is 49%, elapsed: 0:06:30, remaining: 0:09:53 for 89 renders - Skipped (no influence)",
        ". Insert reach: {'skipped_far': 1, 'skipped_occluded': 0, 'kept': 23}",
        ". Influence first: 1 of 23 evaluated pairs under 0.001 will not be baked ({})",
        "Batch bake finished: 6 pairs in 1 scenarios / 5 bake calls, 0:05:40"])
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "Influence First.json"), "w") as f:
        json.dump(dict(key="k", values=[["I-l11", "B", 0.0004], ["I-l11", "P", 0.0009], ["GI-1", "C", 0.5]]), f)
    lp = os.path.join(d, "vlm.log")
    with open(lp, "w") as f:
        f.write(log)
    reach = {("I-l11", "A"): dict(rule="insert-reach-far", margin=1.31, detail="diffuse")}
    n = write_csv(os.path.join(d, "s.csv"), lp, d, reach=reach)
    rs = list(csv.DictReader(open(os.path.join(d, "s.csv"))))
    by = {(r["scenario"], r["object"]): r for r in rs}
    s = summarize(log)
    checks = [
        (n == {"insert-reach-far": 1, "influence-first": 2, "aoi": 1}, f"rule counts {n}"),
        (("S0", "X") not in by, "pairs before the last '. Bake options:' are ignored"),
        (by[("I-l11", "B")]["margin"] == "0.4000", f"influence-first margin {by[('I-l11', 'B')]['margin']}"),
        (by[("GI-1", "C")]["rule"] == "aoi", "a proxy value over the threshold is not the reason: aoi"),
        (s["scenarios"]["World"] == dict(calls=6, pairs=7, loop_pairs=1), f"World calls/pairs {s['scenarios'].get('World')}"),
        ("I-l11" not in s["scenarios"], "a skipped loop pair is not a bake call"),
        (s["batch_split"] == ("9", "2"), f"batch split {s['batch_split']}"),
        (os.path.exists(os.path.join(d, "s.csv.reach.json")), "reach records saved"),
    ]
    bad = [m for ok, m in checks if not ok]
    for ok, m in checks:
        print(("ok   " if ok else "FAIL ") + m)
    print(format_summary(s))
    print(f"vlm_skip_log selftest: {len(checks) - len(bad)} of {len(checks)} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--selftest"]:
        sys.exit(_selftest())
    if a[:1] == ["--summary"]:
        print(format_summary(summarize(open(a[1], errors="replace").read())))
        sys.exit(0)
    if len(a) < 3:
        sys.exit(__doc__)

    def opt(k, d):
        return a[a.index(k) + 1] if k in a else d
    rj = opt("--reach-json", None)
    reach = {(s, o): r for s, o, r in json.load(open(rj))} if rj else {}
    print(write_csv(a[2], a[0], a[1], reach=reach, lm_threshold=float(opt("--lm-threshold", 0.01)), factor=float(opt("--factor", 0.1))))
