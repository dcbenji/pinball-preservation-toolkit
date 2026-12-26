#!/usr/bin/env python3
"""bt_analyse.py: read one ball-test run and judge it on the protocol's limits (recipes/ball-tests.md steps 4-6).

    python bt_analyse.py RUN_DIR [--path PATH.json] [--prefix BT] [--baseline RUN_DIR] [--read TRIAL] [--sheet]
                         [--collidable NAME,..] [--not-collidable NAME,..] [--expect-miss TRIAL,..]
                         [--lift-in 0.1] [--dvz 15] [--reach-pct 90] [--reach-vpu 2] [--quiet]

RUN_DIR holds what the rig wrote: rig.csv (every ball every 1 ms + every collision), vpinball.log (the sidecar's
`<PREFIX> START / END` lines cut rig.csv into trials), optionally geom.csv (collider dump) and *.build.json.
Needs numpy (any venv Writes RUN_DIR/summary.json (and lift_sheet.png with --sheet).
Exit code: 0 = every limit passed and the run is valid, 1 = a limit failed, 2 = the run is not valid / bad input.

PATH.json = the part's model path, the only table-specific input (all lengths in inches, canvas frame: x right, y toward
the player, z up from the playfield; 1 in = 952.94 / 20.25 VPU):
    {"name": "tb-left-ramp",
     "s": [..], "xy": [[x, y], ..], "floor": [..],     # arc length, plan position, FLOOR height under the ball along the path
     "z_is": "floor",                                  # or "centre" when "floor" holds the ball-CENTRE height (wire hand-offs)
     "half_width": 1.5,                                # a sample counts as on the part within this plan distance of the path
     "flight_zones": [[s0, s1], ..],                   # declared flights (a jump, a drop end): lift and vz are not judged there
     "handoff": [x, y] | [[x1, y1], [x2, y2]],         # where a made shot leaves the part: a point, or a GATE (the span the
                                                       # ball CENTRE can cross at the exit); default: the path's last point
     "entry": [x, y]}                                  # where the shot enters (default: the path's first point), for timings
Limits (defaults = protocol.md "Ball path"): reach >= 90 % of the trials that should make it pass within 2 VPU of the
hand-off; lift (ball bottom - model floor) <= 0.1 in on the part; no collision changes vz by more than 15 VPU per 10 ms on
the part. The made-it count never passes alone: read one ball (--read N prints its contacts and 25 ms samples with lift).
"""
import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

VPU = 952.94 / 20.25          # VPX units per inch
BALL_R_IN = 25.0 / VPU        # 0.53125 in
NUM = ("x", "y", "z", "vx_in", "vy_in", "vz_in", "vx_out", "vy_out", "vz_out", "ke_in", "ke_out")


# ---------------------------------------------------------------- loading
def load_rig(run):
    """rig.csv -> dict of numpy columns (t, kind is_samp, obj_type, obj_name list, x.. in VPU, v in VPU per 10 ms)."""
    t, samp, otype, oname = [], [], [], []
    cols = {k: [] for k in NUM}
    with open(Path(run) / "rig.csv", newline="") as f:
        for r in csv.DictReader(f):
            t.append(int(r["t_ms"]))
            samp.append(r["kind"] == "samp")
            otype.append(int(r["obj_type"] or 0))
            oname.append(r["obj_name"])
            for k in NUM:
                v = r.get(k)
                cols[k].append(float(v) if v else 0.0)
    d = {k: np.array(v) for k, v in cols.items()}
    d.update(t=np.array(t), samp=np.array(samp), otype=np.array(otype), oname=np.array(oname, dtype=object))
    return d


def load_trials(log, prefix):
    """`<P> START trial=N ... gt=..` / `<P> END trial=N end=.. rt=.. gt=..` -> {n: dict}, plus log health counters."""
    trials, health = {}, dict(script_errors=0, prefix_errors=0, done_ok=False, paused=0, init="")
    for line in open(log, errors="replace"):
        if "OnScriptError" in line:
            health["script_errors"] += 1
        if prefix + " " not in line:
            continue
        msg = line.split(prefix + " ", 1)[1].strip().rstrip("'")
        word, _, rest = msg.partition(" ")
        kv = dict(p.split("=", 1) for p in rest.split(" ") if "=" in p)
        if word == "START":
            trials[int(kv["trial"])] = dict(start=kv.get("start", ""), speed=float(kv["speed_mUT"]) / 1000.0,
                                            rep=int(kv.get("rep", 1)), aim=float(kv.get("aim", 0)), t0=int(kv["gt"]))
        elif word == "END":
            trials.setdefault(int(kv["trial"]), {}).update(end=kv["end"], rt=int(kv["rt"]), t1=int(kv["gt"]))
        elif word == "ERROR":
            health["prefix_errors"] += 1
        elif word == "DONE":
            health["done_ok"] = rest.startswith("ok")
        elif word == "PAUSED":
            health["paused"] += 1
        elif word == "INIT":
            health["init"] = rest
    return trials, health


def load_path(p):
    j = json.loads(Path(p).read_text())
    s, xy, fl = np.array(j["s"], float), np.array(j["xy"], float), np.array(j["floor"], float)
    if j.get("z_is", "floor") == "centre":
        fl = fl - BALL_R_IN
    sd = np.arange(s[0], s[-1], 0.02)                       # dense resample: nearest point = distance to the line
    path = dict(name=j.get("name", Path(p).stem), s=sd, floor=np.interp(sd, s, fl),
                xy=np.c_[np.interp(sd, s, xy[:, 0]), np.interp(sd, s, xy[:, 1])],
                half_width=float(j.get("half_width", 1.5)), zones=[tuple(z) for z in j.get("flight_zones", [])],
                handoff=np.array(j.get("handoff", xy[-1]), float), entry=np.array(j.get("entry", xy[0]), float))
    return path


def geom_check(run, want_on, want_off):
    """Collider dump: every name in want_on has an enabled collider, every name in want_off has none."""
    g = Path(run) / "geom.csv"
    if not g.exists():
        return dict(present=False)
    on = set()
    with open(g, newline="") as f:
        for r in csv.DictReader(f):
            if r["enabled"] == "1":
                on.add(r["oname"])
    return dict(present=True, colliders_enabled=len(on), missing_collidable=sorted(n for n in want_on if n not in on),
                still_collidable=sorted(n for n in want_off if n in on))


def names_from_build_json(run):
    """Added / switched-off object names from a *.build.json in the run folder (bt_build.py or the TB builder)."""
    on, off = [], []
    for p in Path(run).glob("*.build.json"):
        j = json.loads(p.read_text())
        e = j.get("edits") or j                             # TB builder nests them under "edits"; bt_build.py is flat
        on += [a["name"] if isinstance(a, dict) else a for a in e.get("primitives_added", e.get("added", []))
               if not (isinstance(a, dict) and a.get("role") == "visual")]
        off += e.get("not_collidable", [])
    return on, off


# ---------------------------------------------------------------- one trial
def seg_dist(P, q):
    """Smallest plan distance from point q to the polyline P (N,2), and the segment index."""
    a, b = P[:-1], P[1:]
    ab = b - a
    L2 = (ab ** 2).sum(1)
    u = np.clip(((q - a) * ab).sum(1) / np.where(L2 > 0, L2, 1), 0, 1)
    d = np.linalg.norm(a + u[:, None] * ab - q, axis=1)
    i = int(d.argmin())
    return float(d[i]), i


def on_path(path, x_in, y_in):
    """Nearest dense path index and plan distance per sample; on = within half_width and not beyond either end."""
    P = path["xy"]
    idx = np.empty(len(x_in), int)
    dist = np.empty(len(x_in))
    for a in range(0, len(x_in), 4000):                     # chunked: N x M distances
        q = np.c_[x_in[a:a + 4000], y_in[a:a + 4000]]
        d2 = ((q[:, None, :] - P[None, :, :]) ** 2).sum(2)
        idx[a:a + 4000] = d2.argmin(1)
        dist[a:a + 4000] = np.sqrt(d2.min(1))
    on = (dist <= path["half_width"]) & (idx > 0) & (idx < len(P) - 1)
    return idx, dist, on


def in_zone(path, s):
    z = np.zeros(len(s), bool)
    for a, b in path["zones"]:
        z |= (s >= a) & (s <= b)
    return z


def analyse_trial(d, tr, path, lim):
    m = (d["t"] >= tr["t0"]) & (d["t"] <= tr.get("t1", tr["t0"] + 6000))
    sm, cm = m & d["samp"], m & ~d["samp"]
    out = dict(start=tr.get("start", ""), speed=tr["speed"], aim=tr["aim"], rep=tr.get("rep"), end=tr.get("end"),
               rt_ms=tr.get("rt"), samples=int(sm.sum()))
    if not sm.any():
        return out
    t = d["t"][sm]
    x, y, zb = d["x"][sm] / VPU, d["y"][sm] / VPU, d["z"][sm] / VPU - BALL_R_IN      # inches, ball BOTTOM
    idx, dist, on = on_path(path, x, y)
    s = path["s"][idx]
    lift = zb - path["floor"][idx]
    judged = on & ~in_zone(path, s) & (lift > -0.5)          # lift << 0 = on the playfield under the part, not on it
    out["z_max_vpu"] = round(float(d["z"][sm].max()), 1)
    out["on_part_ms"] = int(judged.sum())
    if judged.any():
        k = int(np.argmax(np.where(judged, lift, -9)))
        out.update(lift_max_in=round(float(lift[k]), 3), lift_max_s=round(float(s[k]), 2),
                   lift_over_ms=int((judged & (lift > lim["lift"])).sum()),
                   s_reached=round(float(s[judged].max()), 2), dev_max_in=round(float(dist[judged].max()), 2))
    # reach: closest pass to the hand-off (between samples too), then exit state there
    P = np.c_[d["x"][sm], d["y"][sm]]
    H = np.atleast_2d(path["handoff"]) * VPU                # a point, or a gate sampled along its length
    if len(H) == 2:
        H = H[0] + np.linspace(0, 1, 41)[:, None] * (H[1] - H[0])
    hd, hi = min(seg_dist(P, h) for h in H) if len(P) > 1 else (9e9, 0)
    out["handoff_dist_vpu"] = round(hd, 2)
    out["reached"] = bool(hd <= lim["reach_vpu"])
    if out["reached"]:
        vx, vy = d["vx_in"][sm][hi], d["vy_in"][sm][hi]
        out.update(exit_speed_in_s=round(float(np.hypot(vx, vy)) * 100 / VPU, 1),
                   exit_heading_deg=round(float(np.degrees(np.arctan2(vy, vx))), 1))
        ed, ei = seg_dist(P[:hi + 2], path["entry"] * VPU) if hi > 0 else (9e9, 0)
        if ed <= path["half_width"] * VPU:
            out["entry_to_handoff_ms"] = int(t[hi] - t[ei])
    # vz jumps at collisions on the part
    jumps = []
    if cm.any():
        cx, cy = d["x"][cm] / VPU, d["y"][cm] / VPU
        ci, cd, con = on_path(path, cx, cy)
        cs = path["s"][ci]
        dvz = d["vz_out"][cm] - d["vz_in"][cm]
        czb = d["z"][cm] / VPU - BALL_R_IN - path["floor"][ci]
        for j in np.flatnonzero(con & ~in_zone(path, cs) & (np.abs(dvz) > lim["dvz"]) & (czb > -0.5)):
            jumps.append(dict(t=int(d["t"][cm][j] - tr["t0"]), s=round(float(cs[j]), 2), dvz=round(float(dvz[j]), 1),
                              obj=str(d["oname"][cm][j]), type=int(d["otype"][cm][j])))
        ke = {}
        for nm, a, b in zip(d["oname"][cm][con], d["ke_in"][cm][con], d["ke_out"][cm][con]):
            ke[nm] = ke.get(nm, 0.0) + float(a - b)
        out["ke_lost_top"] = {k: round(v, 2) for k, v in sorted(ke.items(), key=lambda kv: -kv[1])[:4]}
    out["vz_jumps"] = len(jumps)
    out["vz_jump_max"] = max((abs(j["dvz"]) for j in jumps), default=0.0)
    out["vz_jump_list"] = jumps[:6]
    return out


# ---------------------------------------------------------------- whole run
def analyse_run(run, path, prefix, lim, want_on=(), want_off=(), expect_miss=()):
    run = Path(run)
    d = load_rig(run)
    trials, health = load_trials(run / "vpinball.log", prefix)
    st = d["t"][d["samp"]]
    gaps = np.diff(np.unique(st)) if len(st) > 1 else np.array([1])
    on, off = names_from_build_json(run)
    valid = dict(samples=int(d["samp"].sum()), collisions=int((~d["samp"]).sum()), max_gap_ms=int(gaps.max()),
                 gaps_over_1ms=int((gaps > 1).sum()), trials_started=len(trials),
                 trials_ended=sum("t1" in v for v in trials.values()), **health,
                 geom=geom_check(run, list(want_on) + on, list(want_off) + off))
    g = valid["geom"]
    problems = []
    if valid["gaps_over_1ms"]:
        problems.append(f"sample spacing over 1 ms ({valid['gaps_over_1ms']} gaps, max {valid['max_gap_ms']} ms)")
    if not trials:
        problems.append(f"no '{prefix} START' lines in vpinball.log (wrong --prefix?)")
    if valid["trials_started"] != valid["trials_ended"]:
        problems.append("a trial has no END line")
    if valid["script_errors"] or valid["prefix_errors"]:
        problems.append(f"script errors: {valid['script_errors']} OnScriptError, {valid['prefix_errors']} {prefix} ERROR")
    if g.get("missing_collidable") or g.get("still_collidable"):
        problems.append(f"collider dump: not collidable {g.get('missing_collidable')}, still collidable {g.get('still_collidable')}")
    valid["problems"] = problems
    rows = []
    for n in sorted(trials):
        if "t0" not in trials[n]:
            continue
        r = analyse_trial(d, trials[n], path, lim)
        r["trial"] = n
        r["expect_make"] = n not in expect_miss
        rows.append(r)
    should = [r for r in rows if r["expect_make"]]
    reach_n = sum(r.get("reached", False) for r in should)
    reach_pct = 100.0 * reach_n / len(should) if should else 0.0
    lifts = [r["lift_max_in"] for r in rows if "lift_max_in" in r]
    lift_bad = [r["trial"] for r in rows if r.get("lift_max_in", 0) > lim["lift"]]
    jump_bad = [r["trial"] for r in rows if r.get("vz_jumps")]
    verdict = dict(
        reach=dict(passed=reach_pct >= lim["reach_pct"], made=reach_n, of=len(should), pct=round(reach_pct, 1)),
        lift=dict(passed=not lift_bad and bool(lifts), max_in=max(lifts, default=None),
                  median_of_trial_max_in=round(float(np.median(lifts)), 3) if lifts else None,
                  trials_over=len(lift_bad), trials=len(rows)),
        vz_jump=dict(passed=not jump_bad, max=max((r.get("vz_jump_max", 0) for r in rows), default=0),
                     trials_with_jump=len(jump_bad), jumps=sum(r.get("vz_jumps", 0) for r in rows)),
        z_max_vpu=max((r.get("z_max_vpu", 0) for r in rows), default=0))
    verdict["passed"] = all(verdict[k]["passed"] for k in ("reach", "lift", "vz_jump"))
    return dict(run=run.name, path=path["name"], limits=lim, valid=valid, verdict=verdict, trials=rows), d, trials


def print_run(res, quiet=False):
    v, val = res["verdict"], res["valid"]
    print(f"== {res['run']}  (path {res['path']})")
    print(f"   valid: {val['samples']} samples, max gap {val['max_gap_ms']} ms, trials {val['trials_started']} started / "
          f"{val['trials_ended']} ended, script errors {val['script_errors'] + val['prefix_errors']}, done_ok {val['done_ok']}, "
          f"geom {'checked' if val['geom'].get('present') else 'absent'}"
          + ("" if not val["problems"] else "\n   NOT VALID: " + "; ".join(val["problems"])))
    if not quiet:
        for r in res["trials"]:
            print(f"   trial {r['trial']:3d} {r['start']:>2s} v={r['speed']:5.1f} aim={r['aim']:+4.1f} end={str(r.get('end')):8s} "
                  f"reach={'Y' if r.get('reached') else 'n'} ({r.get('handoff_dist_vpu', '-')} VPU)  "
                  f"lift max {r.get('lift_max_in', '-')} in at s {r.get('lift_max_s', '-')} ({r.get('lift_over_ms', 0)} ms over)  "
                  f"vz jumps {r.get('vz_jumps', 0)} (max {r.get('vz_jump_max', 0)})  z max {r.get('z_max_vpu', '-')}")
    lim = res["limits"]
    P = lambda b: "PASS" if b else "FAIL"      # noqa: E731
    print(f"   REACH   {P(v['reach']['passed'])}  {v['reach']['made']}/{v['reach']['of']} = {v['reach']['pct']} %  (limit >= {lim['reach_pct']} % within {lim['reach_vpu']} VPU)")
    print(f"   LIFT    {P(v['lift']['passed'])}  max {v['lift']['max_in']} in, median of trial maxima {v['lift']['median_of_trial_max_in']} in, "
          f"{v['lift']['trials_over']}/{v['lift']['trials']} trials over  (limit <= {lim['lift']} in)")
    print(f"   VZ JUMP {P(v['vz_jump']['passed'])}  max {v['vz_jump']['max']} VPU/10ms, {v['vz_jump']['jumps']} jumps in "
          f"{v['vz_jump']['trials_with_jump']} trials  (limit <= {lim['dvz']})")
    print(f"   ball-centre z max {v['z_max_vpu']} VPU   VERDICT {P(v['passed'] and not val['problems'])}"
          + ("  (reach alone never passes: read one ball with --read N)" if v["passed"] else ""))


def read_ball(d, trials, n, path, lim):
    """One trial by hand: every contact on the part and a 25 ms sample with lift (traj_part.py)."""
    tr = trials[n]
    m = (d["t"] >= tr["t0"]) & (d["t"] <= tr.get("t1", tr["t0"] + 6000))
    x, y = d["x"][m] / VPU, d["y"][m] / VPU
    idx, dist, on = on_path(path, x, y)
    print(f"== trial {n}: start {tr.get('start', '')} v={tr['speed']} aim={tr['aim']} end={tr.get('end')}")
    last = -99
    for k in np.flatnonzero(on):
        t = int(d["t"][m][k] - tr["t0"])
        zb = d["z"][m][k] / VPU - BALL_R_IN
        fl, s = path["floor"][idx[k]], path["s"][idx[k]]
        if zb - fl < -0.5:
            continue
        if not d["samp"][m][k]:
            print(f"  hit t{t:5d} {str(d['oname'][m][k]):26s} type {d['otype'][m][k]:2d} s {s:5.2f} xy({x[k]:5.2f},{y[k]:5.2f}) "
                  f"lift {zb - fl:+5.2f} vz {d['vz_in'][m][k]:+6.1f}->{d['vz_out'][m][k]:+6.1f}")
        elif t - last >= 25:
            last = t
            flag = "  <-- over" if zb - fl > lim["lift"] else ""
            print(f"  t{t:5d} s {s:5.2f} xy({x[k]:5.2f},{y[k]:5.2f}) ball-bottom {zb:5.2f} floor {fl:5.2f} lift {zb - fl:+5.2f} "
                  f"vz {d['vz_in'][m][k]:+6.1f}{flag}")


def sheet(res, d, trials, path, lim, out):
    """lift vs s for every trial, one line each (slow = blue, fast = red), the limit drawn in. PIL only."""
    from PIL import Image, ImageDraw
    W, H, L, B = 1400, 600, 70, 50
    im = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(im)
    s0, s1, y0, y1 = path["s"][0], path["s"][-1], -0.3, 1.5
    X = lambda s: L + (s - s0) / (s1 - s0) * (W - L - 20)            # noqa: E731
    Y = lambda v: H - B - (np.clip(v, y0, y1) - y0) / (y1 - y0) * (H - B - 30)   # noqa: E731
    for v in np.arange(0, y1 + 0.01, 0.25):
        dr.line([L, Y(v), W - 20, Y(v)], fill=(225, 225, 225))
        dr.text((8, Y(v) - 6), f"{v:.2f} in", fill="black")
    for s in np.arange(np.ceil(s0), s1, 1):
        dr.text((X(s) - 4, H - B + 6), f"{s:.0f}", fill="black")
    for a, b in path["zones"]:
        dr.rectangle([X(a), 30, X(b), H - B], fill=(240, 240, 215))
    dr.line([L, Y(lim["lift"]), W - 20, Y(lim["lift"])], fill=(0, 150, 0), width=2)
    sp = [t["speed"] for t in trials.values() if "t0" in t]
    for n, tr in sorted(trials.items()):
        if "t0" not in tr:
            continue
        m = (d["t"] >= tr["t0"]) & (d["t"] <= tr.get("t1", tr["t0"] + 6000)) & d["samp"]
        idx, dist, on = on_path(path, d["x"][m] / VPU, d["y"][m] / VPU)
        lift = d["z"][m] / VPU - BALL_R_IN - path["floor"][idx]
        f = (tr["speed"] - min(sp)) / max(max(sp) - min(sp), 1e-9)
        pts = [(X(path["s"][i]), Y(v)) for i, v, o in zip(idx, lift, on) if o and v > -0.5]
        if len(pts) > 1:
            dr.point(pts, fill=(int(255 * f), 40, int(255 * (1 - f))))
    v = res["verdict"]
    dr.text((L, 8), f"{res['run']}   lift (ball bottom - model floor) vs s (in); green = {lim['lift']} in limit; blue slow -> red fast;"
                    f"  lift max {v['lift']['max_in']} in, reach {v['reach']['made']}/{v['reach']['of']}", fill="black")
    im.save(out)


def validity_only(a):
    """No model path: is the run valid (step 4)? Prints each trial's end and highest ball-centre z. Exit 0 valid, 2 not."""
    spl = lambda s: [x for x in s.split(",") if x]          # noqa: E731
    stub = dict(name="(none)", s=np.array([0.0, 1.0]), floor=np.zeros(2), xy=np.array([[-999.0, -999.0], [-998.0, -999.0]]),
                half_width=0.0, zones=[], handoff=np.array([-999.0, -999.0]), entry=np.array([-999.0, -999.0]))
    res, d, trials = analyse_run(a.run, stub, a.prefix, dict(lift=0.1, dvz=15.0, reach_pct=90.0, reach_vpu=2.0),
                                 spl(a.collidable), spl(a.not_collidable))
    val = res["valid"]
    print(f"== {res['run']}  (no model path: validity only)")
    print(f"   {val['samples']} samples, {val['collisions']} collisions, max gap {val['max_gap_ms']} ms, trials {val['trials_started']} "
          f"started / {val['trials_ended']} ended, script errors {val['script_errors'] + val['prefix_errors']}, done_ok {val['done_ok']}")
    g = val["geom"]
    print(f"   collider dump: {'absent' if not g.get('present') else str(g['colliders_enabled']) + ' objects enabled, missing ' + str(g['missing_collidable']) + ', still collidable ' + str(g['still_collidable'])}")
    for r in res["trials"]:
        print(f"   trial {r['trial']:3d} {r['start']:>2s} v={r['speed']:5.1f} aim={r['aim']:+4.1f} end={str(r.get('end')):8s} "
              f"rt={r.get('rt_ms')} ms  samples {r['samples']}  z max {r.get('z_max_vpu', '-')} VPU")
    print("   RUN " + ("VALID" if not val["problems"] else "NOT VALID: " + "; ".join(val["problems"])))
    return 2 if val["problems"] else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run")
    ap.add_argument("--path", help="the part's model path; without it only the validity checks run (a rig smoke)")
    ap.add_argument("--prefix", default="BT")
    ap.add_argument("--baseline", help="a BASELINE run of the same plan, summarised beside this one")
    ap.add_argument("--read", type=int, help="print this trial's contacts and 25 ms samples")
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--collidable", default="")
    ap.add_argument("--not-collidable", default="")
    ap.add_argument("--expect-miss", default="", help="trials that should NOT make it (left out of the reach limit)")
    ap.add_argument("--lift-in", type=float, default=0.1)
    ap.add_argument("--dvz", type=float, default=15.0)
    ap.add_argument("--reach-pct", type=float, default=90.0)
    ap.add_argument("--reach-vpu", type=float, default=2.0)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    lim = dict(lift=a.lift_in, dvz=a.dvz, reach_pct=a.reach_pct, reach_vpu=a.reach_vpu)
    if not a.path:
        return validity_only(a)
    path = load_path(a.path)
    spl = lambda s: [x for x in s.split(",") if x]          # noqa: E731
    try:
        res, d, trials = analyse_run(a.run, path, a.prefix, lim, spl(a.collidable), spl(a.not_collidable),
                                     {int(x) for x in spl(a.expect_miss)})
    except FileNotFoundError as e:
        print(f"bad run folder: {e}")
        return 2
    print_run(res, a.quiet)
    (Path(a.run) / "summary.json").write_text(json.dumps(res, indent=1))
    if a.read:
        read_ball(d, trials, a.read, path, lim)
    if a.sheet:
        sheet(res, d, trials, path, lim, Path(a.run) / "lift_sheet.png")
        print(f"   sheet: {Path(a.run) / 'lift_sheet.png'}")
    if a.baseline:
        base, _, _ = analyse_run(a.baseline, path, a.prefix, lim)
        print_run(base, quiet=True)
    if res["valid"]["problems"]:
        return 2
    return 0 if res["verdict"]["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
