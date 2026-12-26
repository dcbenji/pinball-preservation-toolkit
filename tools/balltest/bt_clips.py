#!/usr/bin/env python3
"""bt_clips.py - cut two bt_rec.sh recordings into phone clips: BASELINE vs NEW, real time and slow motion.

    python3 bt_clips.py --baseline <rec dir> --test <rec dir> --out <dir>
        [--label-a BASELINE] [--label-b NEW] [--prefix BT] [--crop x,y,w,h] [--slow 0.25] [--max-mb 20]
        [--lead 0.6] [--tail 0.5] [--ffmpeg /path/to/ffmpeg]

Writes <out>/realtime.mp4 (test run, real time), slow.mp4 (test run, slow motion) and side_by_side.mp4 (baseline | test,
slow motion, each from its own first trial START).  H.264 yuv420p +faststart, no audio, re-encoded at rising CRF (then
scaled down) until each file is under --max-mb.  Encodes run one at a time (never parallel; on home-server run the whole
script under `nice -n 19`).

Each clip is trimmed to first trial START - lead .. last trial END + tail.  Video time 0 = `capture_start` in times.txt
(bt_rec.sh writes it just after vpxrec.sh returns: gsr's first frame lags it by a fraction of a second, so keep --lead
>= 0.5); log lines are `<date> <time>.mmm ... Script.Print '<P> START trial=N ... gt=<ms>'` (and END), stamped in the
host's local time, whose UTC offset times.txt carries (`tz_offset_s`; Pacific if missing).

--crop x,y,w,h is in capture pixels, shared by both recordings (default: the full frame).  Pick it from
check_frame.jpg: open it, find the part's box (x,y = top-left, w,h = size) and add ~5% margin.  Both captures must be the
same size (re-record otherwise).  No camera projection (--path/--view): make_clips.py had none, so none here.

Labels are PNG overlays drawn with Pillow, so ffmpeg needs no drawtext/freetype (Homebrew's lacks it).  The Mac's
Homebrew ffmpeg may be broken (missing libx265): check `ffmpeg -version`; if it fails, copy the two recording folders to
home-server, run there with `--ffmpeg /usr/bin/ffmpeg` (python3 + Pillow are installed), and copy the clips back.
"""
import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FF, FP = "ffmpeg", "ffprobe"


def run(cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True)
    if r.returncode:
        sys.exit(f"{' '.join(map(str, cmd))}\nfailed: {r.stderr.decode(errors='replace')[-1500:]}")
    return r.stdout.decode()


def probe(path):
    p = json.loads(run([FP, "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,pix_fmt:format=duration,size", "-of", "json", path]))
    return p["streams"][0], float(p["format"]["duration"]), int(p["format"]["size"])


def rec_info(d, prefix):
    """Trial span of one recording in video seconds, plus capture size and length."""
    d = Path(d)
    times = (d / "times.txt").read_text()
    m = re.search(r"^capture_start wall=([0-9.]+)", times, re.M)
    if not m:
        sys.exit(f"{d}/times.txt has no capture_start line")
    t0 = float(m.group(1))
    m = re.search(r"^tz_offset_s=(-?\d+)", times, re.M)
    tz = dt.timezone(dt.timedelta(seconds=int(m.group(1)) if m else -8 * 3600))
    pat = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3})\b.*Script\.Print '" + re.escape(prefix) + r" (START|END) ")
    ev = {"START": [], "END": []}
    for line in (d / "vpinball.log").read_text(errors="replace").splitlines():
        m = pat.match(line)
        if m:
            wall = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=tz).timestamp()
            ev[m.group(2)].append(wall - t0)
    if not ev["START"] or not ev["END"]:
        sys.exit(f"{d}/vpinball.log: no '{prefix} START' / '{prefix} END' lines")
    st, dur, _ = probe(d / "capture.mp4")
    if min(ev["START"]) < 0:
        print(f"WARNING {d.name}: a trial START is before the capture began (clip starts at 0)", file=sys.stderr)
    return dict(dir=d, start=min(ev["START"]), end=max(ev["END"]), n=len(ev["START"]), dur=dur,
                size=(st["width"], st["height"]))


def label_png(path, size, text, tag=None):
    """Transparent pane-sized PNG: label bottom-left, optional tag top-right, both on a dark box."""
    w, h = size
    fs = max(14, h // 22)
    font = ImageFont.load_default(size=fs)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    pad = fs // 3
    for txt, corner in ((text, "bl"), (tag, "tr")):
        if not txt:
            continue
        x0, y0, x1, y1 = dr.textbbox((0, 0), txt, font=font)
        bw, bh = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
        bx = pad if corner == "bl" else w - bw - pad
        by = h - bh - pad if corner == "bl" else pad
        dr.rectangle([bx, by, bx + bw, by + bh], fill=(0, 0, 0, 160))
        dr.text((bx + pad - x0, by + pad - y0), txt, font=font, fill=(255, 255, 255, 255))
    im.save(path)


def encode(inputs, fc, out, cap_mb):
    """inputs: [(ss, t, file)...]; fc: filter_complex ending in [o] built from the labelled `{S}` scale slot."""
    for crf, sc in ((18, 1), (22, 1), (26, 1), (30, 1), (32, .75), (34, .5)):
        scale = f",scale=trunc(iw*{sc}/2)*2:-2" if sc != 1 else ""
        cmd = [FF, "-v", "error", "-y"]
        for ss, t, f in inputs:
            cmd += (["-ss", f"{ss:.3f}", "-t", f"{t:.3f}"] if ss is not None else []) + ["-i", f]
        cmd += ["-filter_complex", fc.replace("{S}", scale), "-map", "[o]", "-c:v", "libx264", "-preset", "medium",
                "-crf", crf, "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", out]
        run(cmd)
        mb = out.stat().st_size / 1e6
        if mb <= cap_mb:
            return crf, sc, mb
    sys.exit(f"{out.name} still {mb:.1f} MB at crf 34, 0.5x scale")


def main():
    global FF, FP
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--test", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--label-a", default="BASELINE")
    ap.add_argument("--label-b", default="NEW")
    ap.add_argument("--prefix", default="BT")
    ap.add_argument("--crop", help="x,y,w,h in capture pixels (default full frame)")
    ap.add_argument("--slow", type=float, default=0.25)
    ap.add_argument("--max-mb", type=float, default=20)
    ap.add_argument("--lead", type=float, default=0.6)
    ap.add_argument("--tail", type=float, default=0.5)
    ap.add_argument("--ffmpeg", default="ffmpeg")
    a = ap.parse_args()
    FF = a.ffmpeg
    FP = str(Path(FF).with_name("ffprobe")) if "/" in FF else "ffprobe"
    B, T = rec_info(a.baseline, a.prefix), rec_info(a.test, a.prefix)
    if B["size"] != T["size"]:
        sys.exit(f"capture sizes differ ({B['size']} vs {T['size']}): re-record at the same display size")
    W, H = B["size"]
    x, y, w, h = ([int(v) for v in a.crop.split(",")] if a.crop else [0, 0, W, H])
    w, h = w // 2 * 2, h // 2 * 2
    if x < 0 or y < 0 or x + w > W or y + h > H or w < 16 or h < 16:
        sys.exit(f"crop {x},{y},{w},{h} outside the {W}x{H} capture")
    crop, F = f"crop={w}:{h}:{x}:{y}", 1 / a.slow
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    def span(r):
        s = max(0.0, r["start"] - a.lead)
        return s, min(r["dur"], r["end"] + a.tail) - s

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        tag = f"{a.slow:g}x slow motion"
        label_png(tmp / "rt.png", (w, h), a.label_b, "real time")
        label_png(tmp / "sl.png", (w, h), a.label_b, tag)
        label_png(tmp / "la.png", (w, h), a.label_a)
        label_png(tmp / "lb.png", (w, h), a.label_b, tag)
        ts, td = span(T)
        bs, bd = span(B)
        slow = f"setpts={F}*(PTS-STARTPTS),fps=30"
        jobs = [
            ("realtime.mp4", [(ts, td, T["dir"] / "capture.mp4"), (None, None, tmp / "rt.png")],
             f"[0:v]{crop},fps=60[v];[v][1:v]overlay=0:0{{S}},format=yuv420p[o]"),
            ("slow.mp4", [(ts, td, T["dir"] / "capture.mp4"), (None, None, tmp / "sl.png")],
             f"[0:v]{crop},{slow}[v];[v][1:v]overlay=0:0{{S}},format=yuv420p[o]"),
            ("side_by_side.mp4", [(bs, bd, B["dir"] / "capture.mp4"), (ts, td, T["dir"] / "capture.mp4"),
                                  (None, None, tmp / "la.png"), (None, None, tmp / "lb.png")],
             f"[0:v]{crop},{slow}[a0];[a0][2:v]overlay=0:0[a];[1:v]{crop},{slow}[b0];[b0][3:v]overlay=0:0[b];"
             f"[a][b]hstack=inputs=2{{S}},format=yuv420p[o]"),
        ]
        for name, inputs, fc in jobs:           # one encode at a time
            crf, sc, mb = encode(inputs, fc, out / name, a.max_mb)
            st, d, _ = probe(out / name)
            print(f"{out / name}: {d:.2f} s, {mb:.2f} MB, {st['width']}x{st['height']} {st['pix_fmt']} (crf {crf}, scale {sc})")
    print(f"trials: baseline {B['n']} ({B['end'] - B['start']:.1f} s span), test {T['n']} ({T['end'] - T['start']:.1f} s span)")


if __name__ == "__main__":
    main()
