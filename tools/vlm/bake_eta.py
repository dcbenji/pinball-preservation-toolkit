#!/usr/bin/env python3
"""bake_eta.py - READ-ONLY ETA estimator for an TE VLM bake chain (Table E). WIP, not reviewed.

  python3 bake_eta.py <tag> [--loop 600 | --once] [--root DIR] [--log-name T] [--bakes T]   (cwd = the _master dir; reads bake/<tag>/)
  Other tables (2026-11-16): --log-name = the bake log inside bake/<tag>/ (default 'TableE-VLM-{tag}.log', env VLM_BAKE_LOG_NAME);
  --bakes = the copy's Bakes folder relative to --root (default 'bake/{tag}/TableE-VLM-{tag} - Bakes', env VLM_BAKE_BAKES). Both from
  `python3 vlm_bake_cfg.py env <config.json> <tag>`. The MODEL stays one TE 4K run: on another table the times are a rough guide
  until bake_eta_build.py --embed is run on that table's own log. The step names it knows are STEPS below (name chain steps alike).
  Deployed:  nohup nice -n 19 python3 bake_eta.py k3e4k --loop 600 >> bake/k3e4k/eta.log 2>&1 &

READS:  bake/<tag>/TableE-VLM-<tag>.log (add-on log, incremental in --loop), memgpu.csv (log_bytes -> wall clock), runner.log,
        .chain.<step>.ok / CHAIN_DONE / STOP markers, the Renders dir listing (entry count only).
WRITES: bake/<tag>/ETA.txt (overwritten) and bake/<tag>/ETA_HISTORY.csv (one row per run). Nothing else. No Blender, no GPU, stdlib only.
Exits (loop) when CHAIN_DONE or STOP exists.  Log times are box local time; everything printed is America/Los_Angeles.

MODEL (history = k3d4k 4K solo run, k3d2k / k3c 2K shard runs; build with bake_eta_build.py, README in vpx-work/bake/k3e/eta/):
  pass1 = groups + influence ("P1"), batch-bake loop ("P2", batch-major over scenarios) and per-object loop ("P3"), all inside one
  add-on 'Batch step: Render'. The add-on's progress % counts renders incl. skipped ones, so it is NOT linear in time: P2 spans
  pending_pairs/total_renders % and P3 spans objects_left*scenarios/total_renders % (both announced in the log); the cost curves
  over each span (G2, G3) come from history. A live ratio rho = measured/predicted over the window seen so far rescales the rest.
  fixed stages (blank/audit/clamp/check1/check2) = history times; pass2 = fixed parts + nestmap phases (BM, LM-LDR, LM-HDR); the nest
  prior is deliberately wide (the retry-cap patch changes it) and is replaced by observed page progress once pass 2 runs.
"""
import sys, os, re, time, math, bisect, argparse, datetime

VERSION = "2"
LOG_NAME = os.environ.get("VLM_BAKE_LOG_NAME") or "TableE-VLM-{tag}.log"
BAKES = os.environ.get("VLM_BAKE_BAKES") or "bake/{tag}/TableE-VLM-{tag} - Bakes"
STEPS = ["pass1", "blank", "audit", "clamp", "check1", "pass2", "check2"]
PH = ["BM", "LM-LDR", "LM-HDR"]

# BEGIN MODEL (rewritten by bake_eta_build.py; do not hand edit)
MODEL = {"name":"k3d4k-4K+nestprior-k3e","G2":[0.0,0.0258,0.0512,0.0741,0.0977,0.122,0.144,0.1655,0.1865,0.2074,0.2313,0.2526,0.2691,0.2864,0.3043,0.3212,0.3377,0.3577,0.3743,0.3914,0.4077,0.4246,0.4416,0.4615,0.4887,0.5172,0.5453,0.5784,0.6121,0.6389,0.671,0.7019,0.7432,0.7781,0.8058,0.841,0.8679,0.8958,0.9299,0.969,1.0],"G3":[0.0,0.2518,0.2813,0.3041,0.3221,0.3488,0.3595,0.3792,0.3953,0.4165,0.4309,0.4383,0.4518,0.4658,0.4751,0.4841,0.4897,0.5088,0.5329,0.5368,0.5683,0.6049,0.6221,0.6455,0.6601,0.6758,0.6981,0.7182,0.7333,0.7659,0.7839,0.7979,0.8118,0.8173,0.8246,0.8322,0.8384,0.8449,0.8504,0.8587,1.0],"spp2":4.751527243851607,"spp3":4.358012298696346,"T2":41437.0,"T3":23596.0,"def_total":39550,"def_left":57,"def_pairs":8721,"prior_rho":1.0,"p1_gap":5800.0,"p1_tail":120,"band2":0.25,"band3":0.35,"band_hi_mult":1.4,"fixed":{"blank":88.0,"audit":752.0,"clamp":1579.0,"check1":638.0,"check2":20.0},"ren_files":22920,"p2_pre":3873.0,"p2_post":168.0,"nest":{"BM":[36778.0,0.22,0.45,0.8,10,125258048],"LM-LDR":[4122.0,0.22,0.45,0.8,7,76598937],"LM-HDR":[16076.0,0.22,0.45,0.8,29,370153648]},"nest_curve":{"BM":[0.0,0.0452,0.0904,0.1357,0.1809,0.2021,0.2234,0.2446,0.2658,0.2697,0.2735,0.2773,0.2812,0.2814,0.2817,0.282,0.2823,0.2837,0.2851,0.2866,0.288,0.3028,0.3175,0.3322,0.3469,0.4855,0.6242,0.7628,0.9014,0.9233,0.9452,0.9671,0.989,0.9915,0.994,0.9964,0.9989,0.9992,0.9995,0.9997,1.0],"LM-LDR":[0.0,0.009,0.018,0.027,0.036,0.045,0.0552,0.0685,0.0817,0.095,0.1082,0.1214,0.1518,0.195,0.2383,0.2815,0.3247,0.3679,0.4108,0.4536,0.4964,0.5392,0.582,0.6219,0.645,0.6681,0.6912,0.7143,0.7374,0.7691,0.8123,0.8556,0.8988,0.942,0.9852,0.9979,0.9983,0.9987,0.9992,0.9996,1.0],"LM-HDR":[0.0,0.0991,0.1429,0.1544,0.1708,0.2068,0.2551,0.3135,0.3739,0.4314,0.4857,0.5362,0.5445,0.5527,0.5644,0.5862,0.6095,0.6336,0.6584,0.6866,0.7006,0.7325,0.8179,0.834,0.8419,0.8486,0.8613,0.8679,0.8725,0.8766,0.8821,0.8897,0.8979,0.9052,0.9125,0.9392,0.9792,0.9879,0.9938,0.9977,1.0]}}
# END MODEL


# ---------------------------------------------------------------- helpers
def hms(s):
    d = 0
    if "day" in s:
        a, s = s.split(", ")
        d = int(a.split()[0])
    h, m, x = [int(v) for v in s.split(":")]
    return d * 86400 + h * 3600 + m * 60 + x


def interp(curve, x):
    """curve = cumulative time fraction at x = 0, 1/(n-1) ... 1."""
    n = len(curve) - 1
    x = min(max(x, 0.0), 1.0) * n
    i = int(x)
    if i >= n:
        return curve[n]
    f = x - i
    return curve[i] * (1 - f) + curve[i + 1] * f


def box_epoch(stamp):  # naive box-local 'YYYY-MM-DD HH:MM:SS' or ISO with T
    return time.mktime(time.strptime(stamp.replace("T", " "), "%Y-%m-%d %H:%M:%S"))


try:
    from zoneinfo import ZoneInfo
    LA = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    LA = None


def _dt(ep):
    return datetime.datetime.fromtimestamp(ep, LA) if LA else datetime.datetime.utcfromtimestamp(ep - 8 * 3600)


def pst(ep, fmt="%a %H:%M"):
    return _dt(ep).strftime(fmt)


def pst_range(lo, hi):
    a, b = _dt(lo), _dt(hi)
    s = a.strftime("%a %H:%M") + "-" + (b.strftime("%H:%M") if a.date() == b.date() else b.strftime("%a %H:%M"))
    return s + " PST"


def dur(s):
    s = int(max(s, 0))
    return "%d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60)


# ---------------------------------------------------------------- memgpu: log_bytes -> wall clock
class Mem:
    def __init__(self, path):
        self.path = path
        self.pos = 0
        self.xs = []
        self.ts = []
        self.cols = None
        self.partial = b""

    def update(self):
        try:
            sz = os.path.getsize(self.path)
        except OSError:
            return
        if sz < self.pos:
            self.pos = 0; self.xs = []; self.ts = []; self.cols = None; self.partial = b""
        with open(self.path, "rb") as f:
            f.seek(self.pos)
            data = f.read(16 << 20)
            self.pos += len(data)
        lines = (self.partial + data).split(b"\n")
        self.partial = lines.pop()
        for ln in lines:
            p = ln.decode("ascii", "ignore").split(",")
            if self.cols is None:
                if p and p[0] == "time":
                    self.cols = p
                continue
            try:
                lb = int(p[self.cols.index("log_bytes")])
                t = box_epoch(p[0])
            except Exception:
                continue
            if self.xs and lb <= self.xs[-1]:
                continue  # keep the first time a size was seen
            self.xs.append(lb); self.ts.append(t)

    def wall(self, off):
        if not self.xs:
            return None
        i = bisect.bisect_left(self.xs, off)
        return self.ts[min(i, len(self.ts) - 1)]


# ---------------------------------------------------------------- log scanner
R_PROG = re.compile(rb"Progress is ([\d.]+)%, elapsed: ((?:\d+ days?, )?\d+:\d+:\d+)")
R_IDX = re.compile(rb"\((\d+)/(\d+)\)\. Progress")
R_BATCH = re.compile(rb"^\. Batch (\d+)/(\d+): baking")
R_TOT = re.compile(rb"^Evaluating (\d+) renders")
R_PEND = re.compile(rb"^\. Batch bake: (\d+) pending pairs over (\d+) scenarios, (\d+) objects -> (\d+) batches")
R_LEFT = re.compile(rb"^Batch bake: (\d+) objects batched, (\d+) left to the per object loop")
R_CHAIN = re.compile(rb"^\[chain (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] step (\w+) done")
R_PREP = re.compile(rb"^\. Nesting prepared \(\s*(\d+) islands,\s*(\d+)px, \d+x\d+ renders\) for (\S+)")
R_TEX = re.compile(rb"^\. Texture #(\d+) has a size of (\d+)x(\d+) for a fill rate of ([\d.]+)%")
PHASES = {b"LDR visual bake meshes": "BM", b"LDR lightmaps": "LM-LDR", b"HDR lightmaps": "LM-HDR"}


def new_run(off):
    return dict(off=off, total=None, pend=None, nscen=None, left=None, ser=None, first=None, last=None, bat_first=None,
                bat_last=None, bake_first=None, bake_last=None, last_off=off, last_el=0, finished=False, bi=None, bn=None, si=None,
                kind=None)


class Scan:
    def __init__(self, keep_series=False):
        self.off = 0
        self.keep = keep_series
        self.partial = b""
        self.passno = 1
        self.runs = []          # pass-1 runs: add-on 'Batch step: Render' sections before 'RB stop after render'
        self.p2runs = []
        self.cur = None
        self.pass1_end_off = None
        self.chain = {}
        self.p2 = dict(start_off=None, meshes_off=None, nest_off=None, export_off=None, done_off=None, phases=[],
                       gen_done_off=None, trials=0, overflows=0)
        self.pairs_full = 0
        self.total = None
        self.nscen = None
        self.left = None
        self.p2_end_true = None
        self.lastline_off = 0

    def update(self, path):
        try:
            sz = os.path.getsize(path)
        except OSError:
            return False
        if sz < self.off:
            self.__init__(self.keep)
        if sz == self.off:
            return True
        with open(path, "rb") as f:
            f.seek(self.off)
            while True:
                data = f.read(4 << 20)
                if not data:
                    break
                self.feed(data)
        return True

    def feed(self, data):
        lines = (self.partial + data).split(b"\n")
        self.partial = lines.pop()
        off = self.off
        for ln in lines:
            self.line(ln, off)
            off += len(ln) + 1
        self.off = off

    def feed_all(self, data):  # whole buffer incl. an unterminated last line (tests / truncated replays)
        self.feed(data)
        if self.partial:
            self.line(self.partial, self.off); self.off += len(self.partial); self.partial = b""

    def line(self, ln, off):
        c = ln[:1]
        if c == b".":
            if b"Progress is" in ln and (ln.startswith(b". Rendering group") or ln.startswith(b". Batch ") or ln.startswith(b". Baking ")):
                self.progress(ln, off); return
            if ln.startswith(b". Batch bake: "):
                m = R_PEND.match(ln)
                if m and self.cur is not None:
                    self.cur["pend"] = int(m.group(1))
                    self.pairs_full = max(self.pairs_full, int(m.group(1)))
            elif ln.startswith(b". Nesting prepared"):
                m = R_PREP.match(ln)
                if m and self.p2["phases"]:
                    self.p2["phases"][-1]["prep"].setdefault(m.group(3), int(m.group(2)))
            elif ln.startswith(b". Texture #"):
                m = R_TEX.match(ln)
                if m and self.p2["phases"]:
                    self.p2["phases"][-1]["placed"] += int(m.group(2)) * int(m.group(3)) * float(m.group(4)) / 100.0
            elif ln.startswith(b". Nesting checkpoint saved"):
                if self.p2["phases"]:
                    self.p2["phases"][-1]["pages"].append(off)
            elif ln.startswith(b". Nestmapping finished"):
                if self.p2["phases"]:
                    self.p2["phases"][-1]["end_off"] = off
            elif ln.startswith(b". Nesting overflowed"):
                self.p2["overflows"] += 1
            return
        if c == b"B":
            if ln.startswith(b"Batch step: "):
                st = ln[12:].strip().decode("ascii", "ignore")
                if st == "Render":
                    self.cur = new_run(off)
                    if self.keep:
                        self.cur["ser"] = []
                    (self.runs if self.passno == 1 else self.p2runs).append(self.cur)
                elif self.passno == 2:
                    if st == "Groups" and self.p2["start_off"] is None:
                        self.p2["start_off"] = off
                    elif st == "Meshes":
                        self.p2["meshes_off"] = off
                    elif st == "Nestmaps":
                        self.p2["nest_off"] = off
                    elif st == "Export":
                        self.p2["export_off"] = off
            elif ln.startswith(b"Batch bake: "):
                m = R_LEFT.match(ln)
                if m:
                    self.left = int(m.group(2))
                    if self.cur is not None:
                        self.cur["left"] = self.left
            return
        if c == b"E":
            m = R_TOT.match(ln)
            if m:
                self.total = int(m.group(1))
                if self.cur is not None:
                    self.cur["total"] = self.total
            return
        if c == b"R":
            if ln.startswith(b"Rendering finished"):
                if self.cur is not None:
                    self.cur["finished"] = True
                    m = re.search(rb"total time of (\d+:\d+:\d+)", ln)
                    if m:
                        self.cur["fin_el"] = hms(m.group(1).decode())
            elif ln.startswith(b"RB stop after render"):
                self.passno = 2; self.pass1_end_off = off; self.cur = None
            return
        if c == b"[":
            m = R_CHAIN.match(ln)
            if m:
                self.chain[m.group(2).decode()] = box_epoch(m.group(1).decode())
            return
        if c == b"N":
            if ln.startswith(b"Nesting ") and self.passno == 2:
                for k, v in PHASES.items():
                    if k in ln:
                        self.p2["phases"].append(dict(name=v, off=off, prep={}, placed=0.0, pages=[], end_off=None))
                        break
            elif ln.startswith(b"Nestmap generation finished"):
                self.p2["gen_done_off"] = off
            return
        if c == b"T":
            if ln.startswith(b"Trying to nest"):
                self.p2["trials"] += 1
            return
        if c == b"D":
            if ln.startswith(b"DRYRUN done") and self.passno == 2:
                self.p2["done_off"] = off
            elif ln.startswith(b"DRYRUN stop after render"):     # the table-neutral driver's pass-1 end (vlm_bake_driver.py)
                self.passno = 2; self.pass1_end_off = off; self.cur = None

    def progress(self, ln, off):
        run = self.cur
        if run is None:
            return
        m = R_PROG.search(ln)
        if not m:
            return
        p = float(m.group(1)); el = hms(m.group(2).decode())
        k = "grp" if ln.startswith(b". Rendering") else "bat" if ln.startswith(b". Batch") else "bake"
        mi = R_IDX.search(ln)
        if mi:
            run["si"] = int(mi.group(1)); run["nscen"] = int(mi.group(2)); self.nscen = run["nscen"]
        if k == "bat":
            mb = R_BATCH.match(ln)
            if mb:
                run["bi"] = int(mb.group(1)); run["bn"] = int(mb.group(2))
        pt = (p, el, off)
        if run["first"] is None:
            run["first"] = pt
        run["last"] = pt; run["last_el"] = el; run["last_off"] = off; run["kind"] = k
        if k == "bat":
            if run["bat_first"] is None:
                run["bat_first"] = pt
            run["bat_last"] = pt
        elif k == "bake":
            if run["bake_first"] is None:
                run["bake_first"] = pt
                if run["bat_last"] is not None and self.p2_end_true is None and self.passno == 1:
                    self.p2_end_true = p
            run["bake_last"] = pt
        if run["ser"] is not None:
            run["ser"].append((k, p, el, off))
        self.lastline_off = off


# ---------------------------------------------------------------- pass-1 model
def p1_predict(scan, now, t_last, M):
    """-> dict(rem=(lo,mid,hi) seconds of pass-1 work left, detail, pct, phase, rho2, rho3, x)"""
    run = scan.runs[-1] if scan.runs else None
    G2, G3 = M["G2"], M["G3"]
    spp2, spp3 = M["spp2"], M["spp3"]
    prior = M.get("prior_rho", 1.0)
    tail = M.get("p1_tail", 120)
    d_tot, d_nsc, d_left, d_pairs = M.get("def_total", 40000), 95, M.get("def_left", 57), M.get("def_pairs", 8900)
    if run is None or run["first"] is None:
        T2 = spp2 * d_pairs * prior; T3 = spp3 * d_left * d_nsc * prior
        base = M["p1_gap"] + T2 + T3
        return dict(rem=(0.6 * base, base, 1.8 * base), detail="pass1 starting (no progress lines yet)", pct=0.0, phase="P1",
                    rho2=None, rho3=None, x=0.0)
    since = max(0.0, now - t_last) if t_last else 0.0
    el_now = run["last_el"] + since
    pct = run["last"][0]
    tot = run["total"] or scan.total or d_tot
    nsc = run["nscen"] or scan.nscen or d_nsc
    left = run["left"] if run["left"] is not None else (scan.left if scan.left is not None else d_left)
    span3 = left * nsc / float(tot) * 100.0
    pend = run["pend"] if run["pend"] is not None else (scan.pairs_full or d_pairs)
    span2_cur = pend / float(tot) * 100.0
    full2 = max(scan.pairs_full, pend) / float(tot) * 100.0
    if run["bat_first"] is None and run["bake_first"] is None:
        T2 = spp2 * full2 / 100.0 * tot * prior
        T3 = spp3 * span3 / 100.0 * tot * prior
        rem_p1 = max(M["p1_gap"] - el_now, 0.15 * M["p1_gap"])
        mid = rem_p1 + T2 + T3 + tail
        return dict(rem=(0.65 * mid - 0.3 * (T2 + T3), mid, mid + 2.5 * rem_p1 + 0.5 * T2 + 0.6 * T3),
                    detail="groups/influence (P1), add-on %.1f%%, %s in run" % (pct, dur(el_now)), pct=pct, phase="P1",
                    rho2=None, rho3=None, x=0.0)
    in_p3 = run["bake_first"] is not None
    first_b = run["bat_first"] or run["bake_first"]
    # P2 geometry (add-on percent)
    if run["bat_first"] is not None:
        p2_end = run["bat_first"][0] + span2_cur
        if scan.p2_end_true is not None:
            p2_end = scan.p2_end_true
    else:  # resumed straight into P3: P2 finished earlier
        p2_end = scan.p2_end_true if scan.p2_end_true is not None else run["bake_first"][0]
    p2_start = p2_end - full2
    span2 = max(p2_end - p2_start, 1e-6)
    p3_start = p2_end
    p3_end = p3_start + span3
    pairs2 = full2 / 100.0 * tot
    pairs3 = span3 / 100.0 * tot
    T2 = spp2 * pairs2
    T3 = spp3 * pairs3
    # --- P2 window
    rho2m = None; w2 = 0.0; x2 = 1.0
    if run["bat_first"] is not None:
        x2f = (run["bat_first"][0] - p2_start) / span2
        x2 = min(max(((run["bake_first"][0] if in_p3 else run["last"][0]) - p2_start) / span2, 0.0), 1.0)
        obs2 = (run["bake_first"][1] if in_p3 else el_now) - run["bat_first"][1]
        mass2 = max(x2 - x2f, 0.0)
        pred2 = T2 * (interp(G2, x2) - interp(G2, x2f))
        if pred2 > 30 and mass2 > 0.004:
            rho2m = obs2 / pred2; w2 = min(1.0, mass2 / 0.12)
    rho2 = (w2 * rho2m + (1 - w2) * prior) if rho2m else prior
    # --- P3 window
    rho3m = None; w3 = 0.0; x3 = 0.0
    if in_p3:
        x3 = min(max((run["last"][0] - p3_start) / (p3_end - p3_start), 0.0), 1.0)
        x3f = min(max((run["bake_first"][0] - p3_start) / (p3_end - p3_start), 0.0), 1.0)
        mass3 = max(x3 - x3f, 0.0)
        obs3 = el_now - run["bake_first"][1]
        pred3 = T3 * (interp(G3, x3) - interp(G3, x3f))
        if pred3 > 60 and mass3 > 0.004:
            rho3m = obs3 / pred3; w3 = min(1.0, mass3 / 0.12)
    rho3p = 0.5 * rho2 + 0.5 * prior
    rho3 = (w3 * rho3m + (1 - w3) * rho3p) if rho3m else rho3p
    if not in_p3:
        rem2 = max(T2 * rho2 * (1 - interp(G2, x2)) - since, 0.0)
        rem3 = T3 * rho3
        unk2 = rem2 * (1 - 0.5 * w2); unk3 = rem3
    else:
        rem2 = 0.0
        rem3 = max(T3 * rho3 * (1 - interp(G3, x3)) - since, 0.0)
        unk2 = 0.0; unk3 = rem3 * (1 - 0.5 * w3)
    mid = rem2 + rem3 + tail
    # relative sigma of the not-yet-measured work + a floor for curve-shape risk (the history curves are one 4K run)
    sd = math.sqrt((M.get("band2", 0.25) * unk2) ** 2 + (M.get("band3", 0.35) * unk3) ** 2 + (0.08 * rem2) ** 2 + (0.14 * rem3) ** 2) + 0.03 * mid
    ph = "P3 per-object bakes" if in_p3 else "P2 batch bakes"
    det = "%s: scenario %s/%s batch %s/%s, add-on %.2f%%, span %.0f%%, rho %.2f" % (
        ph, run["si"], nsc, run["bi"], run["bn"], pct, 100 * (x3 if in_p3 else x2), rho3 if in_p3 else rho2)
    return dict(rem=(max(mid - sd, 0.0), mid, mid + sd * M.get("band_hi_mult", 1.4)), detail=det, pct=pct,
                phase="P3" if in_p3 else "P2", rho2=rho2, rho3=rho3 if in_p3 else None, x=(x3 if in_p3 else x2))


# ---------------------------------------------------------------- pass-2 model
def nest_prior_rng(M, name, scale=1.0):
    h, lo, mid, hi = M["nest"][name][:4]
    return h * lo * scale, h * mid * scale, h * hi * scale


def nest_total_prior(M):
    r = [nest_prior_rng(M, n) for n in PH]
    return [sum(x[i] for x in r) for i in range(3)]


def p2_predict(scan, mem, now, t_last, M, p2_start_ep):
    """remaining seconds of pass 2 -> (lo, mid, hi, detail)"""
    P = scan.p2
    post = M["p2_post"]
    wall = (lambda off: mem.wall(off)) if mem else (lambda off: None)
    if P["nest_off"] is None:
        t0 = p2_start_ep or now
        el = now - t0
        pre = max(M["p2_pre"] - el, 0.1 * M["p2_pre"])
        n = nest_total_prior(M)
        return (0.8 * pre + n[0] + 0.8 * post, pre + n[1] + post, 1.4 * pre + n[2] + 1.5 * post,
                "pass2 pre-nest (skip-eval / meshes) %s, nest prior only" % dur(el))
    done_phase = {ph["name"]: ph for ph in P["phases"] if ph["end_off"] is not None}
    ratios = []
    for n, ph in done_phase.items():
        a, b = wall(ph["off"]), wall(ph["end_off"])
        if a and b:
            ratios.append((b - a) / M["nest"][n][2] / M["nest"][n][0])
    fscale = 1.0
    if ratios:
        r = sum(ratios) / len(ratios)
        fscale = min(max(1.0 + 0.5 * (r - 1.0), 0.5), 3.0)   # a hard BM phase says little about the LM phases: damped and clamped
    cur = next((ph for ph in P["phases"] if ph["end_off"] is None), None)
    lo = mid = hi = 0.0
    det = "nestmaps starting"
    for n in PH:
        if n in done_phase:
            continue
        if cur is not None and n == cur["name"]:
            ts = wall(cur["off"]) or t_last or now
            el = max(now - ts, 0.0)
            hp = M["nest"][n]
            tot_px = sum(cur["prep"].values())
            pages_now = len(cur["pages"])
            pages_exp = max(hp[4] * tot_px / hp[5], pages_now + 0.5) if (tot_px > 0 and hp[5]) else float(hp[4])
            x = min(pages_now / pages_exp, 0.98)
            gx = interp(M["nest_curve"][n], x)
            plo, pmid, phi = nest_prior_rng(M, n, fscale)
            if x >= 0.15 and gx > 0.02:
                est = el / gx
                wg = min(1.0, x / 0.6)
                Tm = wg * est + (1 - wg) * pmid
                Tl = max(el * 1.02, wg * est * 0.55 + (1 - wg) * plo)
                Th = wg * est * 2.0 + (1 - wg) * phi
            else:
                Tm = max(pmid, el * 1.1); Tl = max(plo, el * 1.02); Th = max(phi, el * 1.3)
            lo += max(Tl - el, 0.0); mid += max(Tm - el, 0.0); hi += max(Th - el, 0.0)
            det = "nest phase %s: page %d of ~%.0f, %s in phase, %d overflow retries so far" % (n, pages_now, pages_exp, dur(el), P["overflows"])
        else:
            a, b, c = nest_prior_rng(M, n, fscale)
            lo += a; mid += b; hi += c
    if P["gen_done_off"] is not None:
        lo = mid = hi = 0.0
        det = "nestmaps done, export"
    return lo + 0.8 * post, mid + post, hi + 1.5 * post, det


# ---------------------------------------------------------------- the whole chain
def stage_ranges(scan, mem, now, M, mk, ren_count):
    """-> (current stage, detail, pct, [(stage, lo_epoch, mid_epoch, hi_epoch)] stage ENDS, extra)"""
    cur = next((s for s in STEPS if not mk.get(s)), None)
    fx = M["fixed"]
    scale = 1.0
    if ren_count and M.get("ren_files") and mk.get("pass1"):
        scale = min(max(ren_count / float(M["ren_files"]), 0.7), 1.6)
    t_last = None
    if scan.runs and scan.runs[-1]["last"] is not None:
        t_last = (mem.wall(scan.runs[-1]["last_off"]) if mem else None) or mk.get("_log_mtime")
    start = {}
    prev = mk.get("_start")
    for s in STEPS:
        start[s] = prev
        if mk.get(s):
            prev = mk[s]
    detail = ""; pct = 0.0; extra = {}
    rows = []
    for s in STEPS:
        if mk.get(s):
            continue
        if s == "pass1":
            if scan.passno == 2:
                lo = mid = hi = 0.0
            else:
                r = p1_predict(scan, now, t_last or now, M)
                lo, mid, hi = r["rem"]
                extra.update(rho2=r.get("rho2"), rho3=r.get("rho3"), phase=r.get("phase"), x=r.get("x"))
                if s == cur:
                    detail = r["detail"]; pct = r["pct"]
        elif s in ("blank", "audit", "clamp", "check1"):
            c = fx[s] * scale
            el = max(now - start[s], 0.0) if (s == cur and start[s]) else 0.0
            mid = max(c - el, 0.1 * c); lo = max(0.75 * c - el, 0.05 * c); hi = max(1.5 * c - el, 0.3 * c)
            if s == cur:
                detail = "%s running %s" % (s, dur(el))
        elif s == "pass2":
            if s != cur:
                n = nest_total_prior(M)
                lo = 0.8 * M["p2_pre"] + n[0] + 0.8 * M["p2_post"]
                mid = M["p2_pre"] + n[1] + M["p2_post"]
                hi = 1.4 * M["p2_pre"] + n[2] + 1.5 * M["p2_post"]
            else:
                lo, mid, hi, d = p2_predict(scan, mem, now, t_last or now, M, start[s])
                detail = d
        else:
            lo, mid, hi = 0.7 * fx["check2"], fx["check2"], 2 * fx["check2"] + 30
        rows.append((s, mid, mid - lo, hi - mid))
    res = []; t = now; vl = vh = 0.0
    for s, mid, dl, dh in rows:
        t += mid; vl += dl * dl; vh += dh * dh
        res.append((s, t - math.sqrt(vl), t, t + math.sqrt(vh)))
    return cur, detail, pct, res, extra


STALL_S = 20 * 60   # log silent this long during pass1/pass2 -> STALLED
LABEL = {"pass1": "pass1 done  ", "blank": "blank done  ", "audit": "audit done  ", "clamp": "clamp done  ",
         "check1": "check1 done ", "pass2": "pass2 done  ", "check2": "CHAIN_DONE  "}


def fmt_eta(tag, now, cur, detail, pct, res, extra, M, note=""):
    L = ["RB BAKE ETA %s   updated %s PST   (tool v%s, model %s)" % (tag, pst(now, "%a %Y-%m-%d %H:%M"), VERSION, M.get("name", "?")),
         "NOW: %s%s" % (cur or "all steps done", (" - " + detail) if detail else "")]
    if extra.get("rho2") is not None:
        x = extra.get("x") or 0
        L.append("measured pace vs k3d4k history: rho P2 %.2f%s (1.00 = same speed, >1 slower); confidence %s" % (
            extra["rho2"], "" if extra.get("rho3") is None else ", P3 %.2f" % extra["rho3"],
            "low (early in the stage)" if x < 0.15 else "medium" if x < 0.5 else "good"))
    L.append("ranges ~80% bands on ACTIVE time; they assume no STOP/OOM/stall restarts (k3d4k lost ~8 h to those); pass 2 stays wide until nest pages are observed.")
    L.append("")
    for (s, lo, mid, hi) in res:
        L.append("%s %s   (mid %s)" % (LABEL[s], pst_range(lo, hi), pst(mid)))
    if note:
        L += ["", note]
    return "\n".join(L) + "\n"


def read_markers(D, tag):
    mk = {}
    for s in STEPS:
        p = os.path.join(D, ".chain.%s.ok" % s)
        if os.path.exists(p):
            mk[s] = os.path.getmtime(p)
    mk["CHAIN_DONE"] = os.path.exists(os.path.join(D, "CHAIN_DONE"))
    mk["STOP"] = os.path.exists(os.path.join(D, "STOP")) or os.path.exists(os.path.join(os.path.dirname(D), tag + "_STOP"))
    try:
        mk["_log_mtime"] = os.path.getmtime(os.path.join(D, LOG_NAME.format(tag=tag)))
    except OSError:
        mk["_log_mtime"] = None
    try:
        with open(os.path.join(D, "runner.log"), "rb") as f:
            for ln in f:
                m = re.match(rb"REBAKE start \S+ pass1\S* (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)", ln)
                if m:
                    mk["_start"] = box_epoch(m.group(1).decode()); break
    except OSError:
        pass
    return mk


def count_dir(d):
    try:
        with os.scandir(d) as it:
            return sum(1 for _ in it)
    except OSError:
        return 0


def run_once(tag, root, scan, mem, M, history=True, now=None):
    D = os.path.join(root, "bake", tag)
    scan.update(os.path.join(D, LOG_NAME.format(tag=tag)))
    mem.update()
    mk = read_markers(D, tag)
    now = now or time.time()
    ren = count_dir(os.path.join(root, BAKES.format(tag=tag), "Renders")) if mk.get("pass1") else 0
    cur, detail, pct, res, extra = stage_ranges(scan, mem, now, M, mk, ren)
    note = ""
    if mk["CHAIN_DONE"]:
        note = "CHAIN_DONE marker present: the chain finished."
    elif mk["STOP"]:
        note = "STOP marker present: the chain is halted (see the STOP file); restart this tool after the operator clears it."
    # 11-10: a log that stopped growing is STALLED, not a projection (k3e4k hung 11-09 08:48 PST and the old tool kept projecting for 9 h)
    lm = mk.get("_log_mtime")
    if lm and not mk["CHAIN_DONE"] and not mk["STOP"] and cur in ("pass1", "pass2") and now - lm > STALL_S:
        txt = ("RB BAKE ETA %s   updated %s PST   (tool v%s)\nSTALLED: %s log has not grown for %s (last write %s PST). NO projection while stalled.\n"
               "Check the box: D-state blender (/proc/<pid>/stat), STALL_ALERT file, memgpu.csv last line. A D-state pid cannot be killed: owner reboot.\n"
               % (tag, pst(now, "%a %Y-%m-%d %H:%M"), VERSION, cur, dur(now - lm), pst(lm, "%a %m-%d %H:%M")))
        res = []
    else:
        txt = fmt_eta(tag, now, cur, detail, pct, res, extra, M, note)
    with open(os.path.join(D, "ETA.txt.tmp"), "w") as f:
        f.write(txt)
    os.replace(os.path.join(D, "ETA.txt.tmp"), os.path.join(D, "ETA.txt"))
    if history and res:   # no history rows while STALLED
        hp = os.path.join(D, "ETA_HISTORY.csv")
        new = not os.path.exists(hp)
        d = {s: (lo, mid, hi) for (s, lo, mid, hi) in res}
        p1 = d.get("pass1", (None,) * 3); cd = d.get("check2", (None,) * 3)
        f2 = lambda v: "" if v is None else pst(v, "%Y-%m-%d %H:%M")
        with open(hp, "a") as f:
            if new:
                f.write("timestamp_pst,stage,progress_pct,pass1_done_lo,pass1_done_hi,chain_done_lo,chain_done_hi,pass1_done_mid,chain_done_mid,rho2,rho3\n")
            f.write("%s,%s,%.2f,%s,%s,%s,%s,%s,%s,%s,%s\n" % (
                pst(now, "%Y-%m-%d %H:%M"), (cur or "done") + (":" + extra["phase"] if extra.get("phase") else ""), pct,
                f2(p1[0]), f2(p1[2]), f2(cd[0]), f2(cd[2]), f2(p1[1]), f2(cd[1]),
                "" if extra.get("rho2") is None else "%.2f" % extra["rho2"], "" if extra.get("rho3") is None else "%.2f" % extra["rho3"]))
    return mk, txt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tag")
    ap.add_argument("--loop", type=int, default=0)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--root", default=os.getcwd())
    ap.add_argument("--print", action="store_true", dest="pr")
    ap.add_argument("--no-history", action="store_true")
    ap.add_argument("--log-name", default=None)
    ap.add_argument("--bakes", default=None)
    a = ap.parse_args()
    global LOG_NAME, BAKES
    LOG_NAME, BAKES = a.log_name or LOG_NAME, a.bakes or BAKES
    if not MODEL:
        sys.exit("no MODEL embedded (run bake_eta_build.py on the Mac)")
    D = os.path.join(a.root, "bake", a.tag)
    if not os.path.isdir(D):
        sys.exit("no such dir " + D)
    print("[eta] config: dir %s log %s bakes %s%s" % (D, LOG_NAME.format(tag=a.tag), BAKES.format(tag=a.tag),
          "" if os.path.exists(os.path.join(D, LOG_NAME.format(tag=a.tag))) else "  (NO SUCH LOG YET: check --log-name)"), flush=True)
    scan = Scan(); mem = Mem(os.path.join(D, "memgpu.csv"))
    while True:
        mk = {}
        try:
            mk, txt = run_once(a.tag, a.root, scan, mem, MODEL, history=not a.no_history)
            if a.pr or a.once:
                sys.stdout.write(txt)
            print("[eta %s] ok" % pst(time.time(), "%m-%d %H:%M"), flush=True)
        except Exception as e:
            print("[eta] error: %r" % (e,), flush=True)
        if a.once or not a.loop:
            break
        if mk.get("CHAIN_DONE") or mk.get("STOP"):
            print("[eta] CHAIN_DONE/STOP marker: exiting", flush=True)
            break
        time.sleep(a.loop)


if __name__ == "__main__":
    main()
