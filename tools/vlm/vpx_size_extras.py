#!/usr/bin/env python3
"""Size extras after vpx_size_pass.py (recipes/vlm-bake/5-size-release.md step 3 "Extras"; TE hook14d 2026-11-10: 456.2 -> 358.2 MB, flasher A/B frames identical).
Works on a vpxtool EXTRACT of the size-passed build (work on a copy), then re-assemble + verify. Generalised from
TableE/vpx-work/shots/hook14d_1110/raw/tools/te_size_d.py; evidence TableE/vpx-work/bake/k3e/HOOK14D_SIZE_1110.md.

usage: vpx_size_extras.py EXTRACT [--strip-unused a,b] [--strip-hidden c,d] [--strip-bulb e] [--webp-q 92] [--relossy name=q,...]
                          [--exr-dwaa 100|off] [--apply]
 1 strip (names come from a size audit; every one is re-checked here): an image is refused if a script string literal names it.
     --strip-unused: must have NO reference in any gameitem / other JSON string field (images.json excluded).
     --strip-hidden: may be referenced only by INVISIBLE items; those fields are cleared to "".
     --strip-bulb:   may be referenced only by bulb-mode lights (is_bulb_light, not is_image_mode); cleared to "".
     Audits miss Eval-built names (TE bsrtx8: Eval("RtxBallShadow" & i)), so grep the script for the item family by hand too.
 2 small images: every non-nestmap PNG/JPG/BMP (no size floor) -> WebP q (--webp-q, default 92) when >= 10 % smaller; alpha must
     decode bit-exact. --relossy name=q re-encodes a named lossless WebP lossy (TE bladebake_on_diff 8.6 -> 3.6 MB at q90).
 3 EXR re-encode: every .exr (nestmap pages included) stays EXR, re-saved DWAA at --exr-dwaa level (default 100; Blender writes 45)
     with exrmetrics (OpenEXR >= 3.3 tools: Mac `brew install openexr`; tar the EXRs over when the box lacks it). TE: 30 nestmap
     pages 278.0 -> 195.6 MB, no visible loss in flasher / dome / dark-ramp frames (DWAA 45 would give 242.7).
Without --apply nothing is written (steps 1-2 print what they would do; step 3 is skipped).
Then: vpxtool assemble -f EXTRACT OUT.vpx && vpxtool verify OUT.vpx; load check + lamps-on/off frames as in recipes/vlm-bake/5-size-release.md steps 5-6.
"""
import io, json, os, re, shutil, subprocess, sys
from PIL import Image

A = sys.argv[1:]
d = A[0]; apply = "--apply" in A
def opt(k, dflt=None):
    return A[A.index(k) + 1] if k in A else dflt
def lst(k):
    return [x for x in (opt(k, "") or "").split(",") if x]
UNUSED, HIDDEN, STALE = lst("--strip-unused"), lst("--strip-hidden"), lst("--strip-bulb")
WEBP_Q = int(opt("--webp-q", "92"))
RELOSSY = {k: int(v) for k, v in (x.split("=") for x in lst("--relossy"))}
DWAA = opt("--exr-dwaa", "100")

imgs = json.load(open(f"{d}/images.json"))
files = {os.path.splitext(f)[0]: f for f in os.listdir(f"{d}/images")}
script = open(f"{d}/script.vbs", errors="replace").read()
lits = set()
for l in script.split("\n"):
    code = re.sub(r"'[^\"]*$", "", l)
    lits.update(m.lower() for m in re.findall(r'"([^"]*)"', code))
refs = {}
def walk(o, f, path):
    if isinstance(o, dict):
        for k, v in o.items():
            walk(v, f, path + [k])
    elif isinstance(o, list):
        for i, v in enumerate(o):
            walk(v, f, path + [i])
    elif isinstance(o, str) and path and path[-1] != "name":
        refs.setdefault(o.lower(), []).append((f, path))
for root, _, fs in os.walk(d):
    for f in fs:
        p = os.path.join(root, f)
        if f.endswith(".json") and p != f"{d}/images.json":
            walk(json.load(open(p)), p, [])
def set_path(o, path, v):
    for k in path[:-1]:
        o = o[k]
    o[path[-1]] = v

log = []; tot = {"strip": 0, "webp_in": 0, "webp_out": 0, "exr_in": 0, "exr_out": 0}
edits = {}
for n in UNUSED + HIDDEN + STALE:
    if n not in files:
        sys.exit(f"{n}: no such image file in {d}/images")
    r = refs.get(n.lower(), [])
    if n.lower() in lits:
        sys.exit(f"{n}: named in a script string literal, refusing")
    if n in UNUSED and r:
        sys.exit(f"{n}: expected unreferenced, found {[(os.path.basename(a), b) for a, b in r]}")
    for f, path in r:
        j = edits.setdefault(f, json.load(open(f)))
        top = next(iter(j.values())) if isinstance(j, dict) and len(j) == 1 and isinstance(next(iter(j.values())), dict) else j
        if n in HIDDEN and top.get("is_visible", False):
            sys.exit(f"{n}: {os.path.basename(f)} is visible, refusing")
        if n in STALE and not (top.get("is_bulb_light") and not top.get("is_image_mode")):
            sys.exit(f"{n}: {os.path.basename(f)} is not a bulb light, refusing")
        set_path(j, path, "")
    fn = files[n]; s0 = os.path.getsize(f"{d}/images/{fn}"); tot["strip"] += s0
    log.append(("STRIP", fn, s0, 0, ";".join(f"{os.path.basename(a)}.{b[-1]}" for a, b in r) or "no refs"))
    if apply:
        os.remove(f"{d}/images/{fn}")
        imgs = [e for e in imgs if e["name"] != n]
if apply:
    for f, j in edits.items():
        json.dump(j, open(f, "w"), indent=2)

stripped = set(UNUSED + HIDDEN + STALE)
for e in imgs:
    n = e["name"]
    if n.startswith("VLM.Nestmap") or n in stripped or n not in files:
        continue
    fn = files[n]; p = f"{d}/images/{fn}"; ext = os.path.splitext(fn)[1].lower(); s0 = os.path.getsize(p)
    if ext in (".exr", ".hdr"):
        continue
    if ext == ".webp":
        if n not in RELOSSY:
            continue
        q = RELOSSY[n]
    else:
        q = WEBP_Q
    im = Image.open(p); has_a = "A" in im.getbands() or "transparency" in im.info
    im = im.convert("RGBA" if has_a else "RGB")
    b = io.BytesIO(); im.save(b, "WEBP", quality=q, method=6, exact=True, alpha_quality=100); s1 = b.tell()
    if has_a and im.getchannel("A").tobytes() != Image.open(io.BytesIO(b.getvalue())).convert("RGBA").getchannel("A").tobytes():
        log.append(("keep (alpha changed)", fn, s0, s1, "")); continue
    if s1 >= s0 * 0.9:
        log.append(("keep (<10% gain)", fn, s0, s1, "")); continue
    log.append((f"webp q{q}", fn, s0, s1, "")); tot["webp_in"] += s0; tot["webp_out"] += s1
    if apply:
        newp = f"{d}/images/{n}.webp"
        if os.path.exists(newp) and newp != p:
            sys.exit(f"{newp} exists")
        os.remove(p); open(newp, "wb").write(b.getvalue())
        e["path"] = re.sub(r"\.[A-Za-z0-9]+$", ".webp", e["path"]) if "." in os.path.basename(e["path"].replace("\\", "/")) else e["path"] + ".webp"
if apply:
    json.dump(imgs, open(f"{d}/images.json", "w"), indent=2)

if apply and DWAA != "off":
    exm = shutil.which("exrmetrics")
    if not exm:
        sys.exit("step 3: exrmetrics not on PATH (steps 1-2 were applied); run it where OpenEXR tools exist, or --exr-dwaa off")
    for fn in sorted(os.listdir(f"{d}/images")):
        if not fn.lower().endswith(".exr"):
            continue
        p = f"{d}/images/{fn}"; tmp = p + ".dwaa.exr"; s0 = os.path.getsize(p)
        subprocess.run(["nice", "-n", "10", exm, "--convert", "-z", "dwaa", "-l", DWAA, p, "-o", tmp], check=True, capture_output=True)
        s1 = os.path.getsize(tmp); os.replace(tmp, p)
        tot["exr_in"] += s0; tot["exr_out"] += s1; log.append((f"exr dwaa {DWAA}", fn, s0, s1, ""))
    for root, _, fs in os.walk(d):           # macOS AppleDouble files must not reach vpxtool assemble
        for f in fs:
            if f.startswith("._"):
                os.remove(os.path.join(root, f))

for l in log:
    print("%-22s %-36s %12s -> %12s  %s" % (l[0], l[1][:36], f"{l[2]:,}", f"{l[3]:,}", l[4][:110]))
print(f"strip {tot['strip']:,} B; webp {tot['webp_in']:,} -> {tot['webp_out']:,} B; exr {tot['exr_in']:,} -> {tot['exr_out']:,} B; "
      f"images left {len(imgs)}; apply={apply}")
