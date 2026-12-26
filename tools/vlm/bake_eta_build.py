#!/usr/bin/env python3
"""bake_eta_build.py - Mac-side: build the history MODEL for bake_eta.py from finished bake logs (k3d4k, k3d2k, k3c ...)
and (optionally) embed it into the tool.  Reads logs only.  WIP, not reviewed.

  python3 bake_eta_build.py --embed bake_eta.py          # deployed model: k3d4k (4K, solo) weighted + k3d2k/k3c shapes
Library use (backtests): build_model(hists, ...) -> dict
"""
import os, sys, json, re, bisect, importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("bake_eta", os.path.join(HERE, "bake_eta.py"))
eta = importlib.util.module_from_spec(spec); spec.loader.exec_module(eta)

GRID = 41


def load(h):
    sc = eta.Scan(keep_series=True)
    with open(h["log"], "rb") as f:
        sc.feed_all(f.read())
    mem = eta.Mem(h["mem"]); mem.update()
    return sc, mem


def stitch(runs, kind, minlines=30):
    segs = []
    for r in runs:
        pts = [(x[1], x[2]) for x in (r["ser"] or []) if x[0] == kind]
        if len(pts) >= minlines:
            segs.append(pts)
    segs.sort(key=lambda s: s[0][0])
    out = []; tc = 0.0; pmax = -1.0
    for s in segs:
        s = [(p, el) for p, el in s if p > pmax + 1e-9]
        if not s:
            continue
        base = s[0][1]
        for p, el in s:
            out.append((p, tc + el - base))
        tc = out[-1][1]; pmax = s[-1][0]
    return out


def curve(pts, ps, pe):
    ps_ = [p for p, _ in pts]; cs = [c for _, c in pts]
    def cum(p):
        i = bisect.bisect_left(ps_, p)
        if i <= 0:
            return 0.0
        if i >= len(ps_):
            return cs[-1]
        f = (p - ps_[i - 1]) / max(ps_[i] - ps_[i - 1], 1e-9)
        return cs[i - 1] + f * (cs[i] - cs[i - 1])
    tot = cum(pe)
    g = [cum(ps + (pe - ps) * i / (GRID - 1)) / tot for i in range(GRID)]
    for i in range(1, GRID):
        g[i] = max(g[i], g[i - 1])
    g[-1] = 1.0
    return g, tot


def pass1_stats(sc):
    runs = sc.runs
    tot = max((r["total"] or 0) for r in runs)
    b = stitch(runs, "bat"); k = stitch(runs, "bake")
    ps = b[0][0]
    # P2 end = first bake percent in the earliest run that has both
    pe2 = min(p for p, _ in k)
    G2, T2 = curve(b, ps, pe2)
    pe3 = k[-1][0]
    G3, T3 = curve(k, pe2, pe3)
    pairs2 = (pe2 - ps) / 100 * tot; pairs3 = (pe3 - pe2) / 100 * tot
    return dict(G2=G2, G3=G3, T2=T2, T3=T3, spp2=T2 / pairs2, spp3=T3 / pairs3, pairs2=pairs2, pairs3=pairs3, total=tot,
                left=sc.left, nscen=sc.nscen, p2=(ps, pe2), p3=(pe2, pe3))


def fixed_stats(sc):
    c = sc.chain
    base = c.get("full") or c.get("pass1")
    f = {}
    prev = base
    for s in ("blank", "audit", "clamp", "check1"):
        f[s] = c[s] - prev; prev = c[s]
    f["pass2_total"] = (c["pass2"] - prev) if "pass2" in c else None
    return f


def pass2_stats(sc, mem, chain_check1):
    P = sc.p2
    w = mem.wall
    out = {}
    if P["nest_off"] is None:
        return out
    out["pre"] = w(P["nest_off"]) - chain_check1
    if P["gen_done_off"] is not None and sc.chain.get("pass2"):
        out["post"] = sc.chain["pass2"] - w(P["gen_done_off"])
    ph = {}
    for p in P["phases"]:
        if p["end_off"] is None:
            continue
        t0, t1 = w(p["off"]), w(p["end_off"])
        pages = [w(o) for o in p["pages"]]
        n = len(pages)
        pts = [(0.0, 0.0)] + [((i + 1) / n, (pages[i] - t0) / (t1 - t0)) for i in range(n)]
        g = []
        for i in range(GRID):
            x = i / (GRID - 1)
            j = bisect.bisect_left([a for a, _ in pts], x)
            if j <= 0:
                g.append(0.0)
            elif j >= len(pts):
                g.append(1.0)
            else:
                f = (x - pts[j - 1][0]) / max(pts[j][0] - pts[j - 1][0], 1e-9)
                g.append(pts[j - 1][1] + f * (pts[j][1] - pts[j - 1][1]))
        g[-1] = 1.0
        ph[p["name"]] = dict(secs=t1 - t0, pages=n, px=sum(p["prep"].values()), curve=g)
    out["phases"] = ph
    return out


def build_model(hists, name, nest_mult=(0.22, 0.45, 0.80), prior_rho=1.0, res_scale=1.0, curve_w=None, p1_gap=None,
                ren_files=22920, primary=0):
    """hists: [dict(name, log, mem, res)]; primary = index of the history whose constants are used (spp, fixed, nest)."""
    L = []
    for h in hists:
        sc, mem = load(h)
        L.append((h, sc, mem, pass1_stats(sc), fixed_stats(sc)))
    prim = L[primary]
    ph, psc, pmem, p1, fx = prim
    w = curve_w or [1.0] * len(L)
    def avg(key):
        tw = sum(w)
        return [sum(w[i] * L[i][3][key][j] for i in range(len(L))) / tw for j in range(GRID)]
    M = dict(name=name, G2=[round(v, 4) for v in avg("G2")], G3=[round(v, 4) for v in avg("G3")])
    M["spp2"] = p1["spp2"] * res_scale; M["spp3"] = p1["spp3"] * res_scale
    M["T2"] = p1["T2"] * res_scale; M["T3"] = p1["T3"] * res_scale
    M["def_total"] = p1["total"]; M["def_left"] = p1["left"]; M["def_pairs"] = int(round(p1["pairs2"]))
    M["prior_rho"] = prior_rho
    M["p1_gap"] = (p1_gap if p1_gap is not None else 5800) * res_scale
    M["p1_tail"] = 120
    M["band2"] = 0.25; M["band3"] = 0.35; M["band_hi_mult"] = 1.4
    sq = res_scale ** 2 if res_scale != 1.0 else 1.0  # EXR stages scale with pixels
    M["fixed"] = dict(blank=fx["blank"] * sq, audit=fx["audit"] * sq, clamp=fx["clamp"] * sq, check1=fx["check1"] * sq, check2=20.0)
    M["ren_files"] = ren_files
    p2 = pass2_stats(psc, pmem, psc.chain["check1"])
    M["p2_pre"] = p2["pre"]; M["p2_post"] = p2.get("post", 200.0)
    M["nest"] = {}; M["nest_curve"] = {}
    for n in eta.PH:
        d = p2["phases"][n]
        M["nest"][n] = [d["secs"], nest_mult[0], nest_mult[1], nest_mult[2], d["pages"], d["px"]]
        M["nest_curve"][n] = [round(v, 4) for v in d["curve"]]
    return M


def default_hists(base):
    return [dict(name="k3d4k", log=os.path.join(base, "k3d4k.log"), mem=os.path.join(base, "k3d4k.memgpu.csv"), res=4096),
            dict(name="k3d2k", log=os.path.join(base, "k3d2k.log"), mem=os.path.join(base, "k3d2k.memgpu.csv"), res=2048),
            dict(name="k3c", log=os.path.join(base, "k3c.log"), mem=os.path.join(base, "k3c.memgpu.csv"), res=2048)]


def embed(path, M):
    src = open(path).read()
    a = src.index("# BEGIN MODEL"); b = src.index("# END MODEL")
    head = src[:a]; tail = src[b:]
    blk = "# BEGIN MODEL (rewritten by bake_eta_build.py; do not hand edit)\nMODEL = " + json.dumps(M, separators=(",", ":")) + "\n"
    open(path, "w").write(head + blk + tail)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--hist-dir", required=True)
    ap.add_argument("--embed")
    ap.add_argument("--dump", action="store_true")
    a = ap.parse_args()
    H = default_hists(a.hist_dir)
    M = build_model(H, "k3d4k-4K+nestprior-k3e", curve_w=[1.0, 0.0, 0.0], nest_mult=(0.22, 0.45, 0.80))
    if a.dump:
        print(json.dumps(M, indent=1))
    if a.embed:
        embed(a.embed, M); print("embedded", a.embed)
