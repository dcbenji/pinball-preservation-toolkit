#!/usr/bin/env python3
"""Size pass for a finished VLM table: re-encode the nestmap pages of an exported .vpx. Post-export table pass, no bake, no Blender.
Runs after the export + vpx_pose_snap (+ script embed / prune; the order among those does not matter). the author, 2026-10-08.
Evidence: TableC/blender/ladder/SIZE-AUDIT.md, HDR-WEBP-TEST.md, SIZE-PASS.md.

Steps (each switchable; the input is never modified):
 1 --bm-q Q    BM pages (VLM writes lossless WebP RGBA) -> lossy WebP at quality Q. ALPHA STAYS BIT-EXACT (libwebp alpha plane
               lossless, alpha_quality 100; checked after decode, the pass aborts if any alpha texel differs). exact=True keeps the RGB
               under alpha 0 (VPX blends non-premultiplied: a bilinear tap on a transparent neighbour uses its RGB).
 2 --lm-q Q    LDR LM pages (lossless WebP RGB) -> lossy WebP at quality Q.
 3 --hdr on    HDR LM pages (EXR, half float, linear) -> 8-bit sRGB WebP of linear/s, with each LM on the page at Opacity x sqrt(s)
               (VPX draws an additive LM as tex * a premultiplied, blended SRC_ALPHA/ONE: brightness ~ (Opacity/100)^2, HDR-WEBP-TEST.md;
               the light sync multiplies Opacity by the light state, so fades stay exact: (sqrt(s) * state)^2 * tex/s = state^2 * tex).
               Per LM: rasterise its UV triangles (OBJ vt) on the page, measure the lit texels (max channel > 0.0031) -> p99.9 (--hdr-pct)
               and the fraction that clips at s. A PAGE converts only if ALL its LMs qualify (whole page or nothing):
                 - measured p99.9 <= --hdr-max (10 = proven in VPX; the bake_hdr_range label is NOT trusted),
                 - VPX fades it (light_map names a VPX Light): a script-faded LM's Opacity is rewritten by the script (x sqrt(s) lost),
                 - its BL_ array / name is not referenced in the script outside the VLM array definitions (a script that drives
                   VLMArr("BL_x") / LM_x.Opacity owns its Opacity), and it does not match --exclude-lm (name-pattern drivers, e.g. TC's
                   turntable pose crossfade writes Opacity = 100 * weight on every pose LM).
               s = max p99.9 over the page's LMs (one scale per page: no per-texel ownership guess at island borders). Why whole pages and
               not a split into extra pages: an extra page per mixed EXR page adds a full RGBA8 texture each (4k: ~85 MB VRAM with mips,
               x30 pages) and VRAM is the 4k risk (a design review); a whole-page swap only lowers VRAM (RGBA16F -> RGBA8) and touches no
               mesh / UV. Converted pages are encoded --hdr-enc (lossless = the proven HDR-WEBP-TEST encoding, or 'lm' = --lm-q).
 4 sounds      report only: stereo WAVs and what mono would save (nothing is changed).
Output: OUT.vpx (vpxtool assemble + verify) and OUT.sizepass.json (per page / per LM numbers, bytes per step).

usage: vpx_size_pass.py IN.vpx OUT.vpx [--bm-q 95|off] [--lm-q 90|off] [--hdr on|off] [--hdr-max 10] [--hdr-pct 99.9]
                        [--hdr-enc lossless|lm] [--exclude-lm REGEX] [--prefix VLM.Nestmap] [--method 6] [--measure-only] [--keep DIR]
  --measure-only: no OUT written; prints what each step would do (bytes from real encodes).  --keep DIR: keep the edited extract.
  TC: --exclude-lm '_(TT|TB|PA|QA|CA|PB|QB|CB)_'   (TableC/blender/scripts/tc_size_pass.sh)
Needs: vpxtool (~/.local/bin/vpxtool), numpy, scipy, Pillow (libwebp), OpenEXR (render-pc: ~/.venvs/vlm-tools/bin/python).
"""
import io, json, os, re, shutil, subprocess, sys, tempfile, time, wave
import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

VPXTOOL = os.path.expanduser("~/.local/bin/vpxtool")
LIT = 0.0031                                     # linear value counted as visibly lit (SIZE-AUDIT)
A = sys.argv[1:]


def opt(k, d=None):
    """last occurrence wins (a wrapper's defaults can be overridden by appended args)"""
    return A[len(A) - 1 - A[::-1].index(k) + 1] if k in A else d


def sh(*cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"failed: {' '.join(cmd)}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
    return r.stdout + r.stderr


def qarg(k, d):
    v = opt(k, d)
    return None if v in (None, "off") else int(v)


def webp(arr, mode, q=None, method=6):
    b = io.BytesIO()
    im = Image.fromarray(arr, mode)
    if q is None:
        im.save(b, format="WebP", lossless=True, exact=True, method=method)
    else:
        im.save(b, format="WebP", quality=q, alpha_quality=100, method=method, exact=True)
    return b.getvalue()


def dec(data, mode):
    return np.asarray(Image.open(io.BytesIO(data)).convert(mode))


def srgb_enc(x):
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.power(np.maximum(x, 0.0031308), 1 / 2.4) - 0.055)


def psnr(a, b, m=None):
    d = (a.astype(np.float64) - b.astype(np.float64)) ** 2
    if m is not None:
        d = d[m]
    mse = d.mean() if d.size else 0.0
    return 99.0 if mse == 0 else round(10 * np.log10(255.0 ** 2 / mse), 2)


def quality(src, out):
    """8-bit RGB src vs out: PSNR over covered texels, mean / p99 |err| over dark covered texels (1..63, where additive gradients band)"""
    s, o = src[..., :3].astype(np.int16), out[..., :3].astype(np.int16)
    mx = s.max(-1)
    cov = mx > 0
    if src.shape[-1] == 4:
        cov &= src[..., 3] > 0
    dark = cov & (mx < 64)
    e = np.abs(s - o).max(-1)
    return dict(psnr_cov=psnr(s, o, cov), dark_err_mean=round(float(e[dark].mean()), 2) if dark.any() else 0,
                dark_err_p99=int(np.percentile(e[dark], 99)) if dark.any() else 0, err_max=int(e[cov].max()) if cov.any() else 0)


# ---------------------------------------------------------------- table model
class Table:
    def __init__(self, d):
        self.d = d
        self.images = json.load(open(f"{d}/images.json"))
        self.files = {os.path.splitext(f)[0]: f for f in os.listdir(f"{d}/images")}
        self.prims, self.lights = {}, set()
        for f in os.listdir(f"{d}/gameitems"):
            if f.startswith("Primitive.") and f.endswith(".json"):
                self.prims[f[10:-5]] = json.load(open(f"{d}/gameitems/{f}"))["Primitive"]
            elif f.startswith("Light.") and f.endswith(".json"):
                self.lights.add(f[6:-5])
        self.script = open(f"{d}/script.vbs", newline="", errors="replace").read()

    def pages(self, prefix):
        users = {}
        for n, p in self.prims.items():
            users.setdefault(p.get("image") or "", []).append(n)
        out = []
        for e in self.images:
            nm = e["name"]
            if nm.startswith(prefix) and nm in users and nm in self.files:
                u = users[nm]
                kind = "bm" if any(not x.startswith("LM_") for x in u) else ("hdr" if self.files[nm].lower().endswith(".exr") else "lm")
                out.append(dict(name=nm, file=self.files[nm], kind=kind, prims=sorted(u)))
        return out

    def script_refs(self):
        """names referenced in the script outside VLM's array definitions: LM_x identifiers and BL_/BS_ array names (bare or quoted)"""
        body, arrays = [], {}
        lines = self.script.replace("\r\n", "\n").split("\n")
        i = 0
        while i < len(lines):
            l = lines[i]
            m = re.match(r"\s*Dim\s+(B[A-Z]_\w+)\s*:\s*\1\s*=\s*Array\(", l)
            if m:
                txt = l
                while txt.rstrip().endswith("_") and i + 1 < len(lines):
                    i += 1
                    txt = txt.rstrip()[:-1] + lines[i]
                arrays[m.group(1)] = re.findall(r"\b(LM_\w+)", txt)
            else:
                body.append(re.sub(r"'.*$", "", l) if '"' not in l else l)
            i += 1
        toks = set(re.findall(r"\b(\w+)\b", "\n".join(body)))
        return toks, arrays


def lm_guard(T, toks, arrays, excl):
    """LM name -> reason it must stay as it is ('' = VPX alone drives its Opacity)"""
    owner = {}
    # TE hook14d guard fix (2026-11-10, SIZE_AUDIT_HOOK14C_1110 s.2): a BG_/BP_ array handed to an Opacity-writing sub (TE RBOpac
    # BP_VariTarget, every Vari frame) drives its LMs' Opacity too; skip only the groups that appear on no line mentioning 'Opac'.
    opac_lines = [l for l in T.script.split("\n") if re.search(r"opac", re.sub(r"'.*$", "", l), re.I)]
    opac_arrays = {a for a in arrays if any(re.search(r"\b%s\b" % re.escape(a), l) for l in opac_lines)}
    for a, lms in arrays.items():
        if (a.startswith("BG_") or a.startswith("BP_")) and a not in opac_arrays:   # all-items / movable-part groups: visibility + transforms
            continue
        for lm in lms:
            owner.setdefault(lm, []).append(a)
    why = {}
    for n, p in T.prims.items():
        if not n.startswith("LM_"):
            continue
        r = ""
        if (p.get("light_map") or "") not in T.lights:
            r = f"light_map '{p.get('light_map') or ''}' is not a VPX Light (script-faded)"
        elif n in toks:
            r = "named in the script"
        elif any(a in toks for a in owner.get(n, [])):
            r = "its array " + ",".join(a for a in owner[n] if a in toks) + " is driven by the script"
        elif excl and re.search(excl, n):
            r = f"--exclude-lm {excl}"
        why[n] = r
    return why


# ---------------------------------------------------------------- HDR measurement
def read_exr(path):
    import OpenEXR
    f = OpenEXR.File(path)
    ch = f.channels()
    if "RGB" in ch:
        return ch["RGB"].pixels.astype(np.float32)
    return np.stack([ch[c].pixels for c in ("R", "G", "B")], -1).astype(np.float32)


def uv_tris(objpath):
    vt, tri = [], []
    for l in open(objpath):
        if l.startswith("vt "):
            t = l.split()
            vt.append((float(t[1]), float(t[2])))
        elif l.startswith("f "):
            tri.append([int(x.split("/")[1]) - 1 for x in l.split()[1:4]])
    return np.asarray(vt, np.float64), np.asarray(tri, np.int64)


def raster(uv, tri, w, h, flip):
    im = Image.new("L", (w, h), 0)
    dr = ImageDraw.Draw(im)
    x = uv[:, 0] * w
    y = (1.0 - uv[:, 1]) * h if flip else uv[:, 1] * h
    P = np.stack([x, y], -1)
    for t in tri:
        dr.polygon([tuple(P[t[0]]), tuple(P[t[1]]), tuple(P[t[2]])], fill=1, outline=1)
    return ndimage.binary_dilation(np.asarray(im, bool), iterations=1)


def uv_flip(T, hdr_pages):
    """OBJ v axis vs page rows, decided on the HDR page with the fewest LMs: the share of its lit texels inside the rasterised islands
    (TC build017 p32: 0.98 flipped vs 0.85 not)"""
    pg = min(hdr_pages, key=lambda p: len(p["prims"]))
    rgb = read_exr(f"{T.d}/images/{pg['file']}")
    lit = rgb.max(-1) > LIT
    h, w = lit.shape
    r = []
    for f in (False, True):
        m = np.zeros((h, w), bool)
        for n in pg["prims"]:
            m |= raster(*uv_tris(f"{T.d}/gameitems/Primitive.{n}.obj"), w, h, f)
        r.append((lit & m).sum() / max(lit.sum(), 1))
    print(f"  OBJ vt orientation on {pg['name']}: lit texels inside islands {r[0]:.3f} as-is / {r[1]:.3f} flipped")
    assert max(r) > 0.9 and abs(r[1] - r[0]) > 0.05, "cannot tell the UV orientation: check the OBJ export"
    return bool(r[1] > r[0])


def measure_hdr(T, pg, pct, flip_cache):
    rgb = read_exr(f"{T.d}/images/{pg['file']}")
    h, w = rgb.shape[:2]
    mx = rgb.max(-1)
    lit = mx > LIT
    lms, cover = {}, np.zeros((h, w), bool)
    for n in pg["prims"]:
        uv, tri = uv_tris(f"{T.d}/gameitems/Primitive.{n}.obj")
        m = raster(uv, tri, w, h, flip_cache["flip"])
        cover |= m
        v = mx[m & lit]
        lms[n] = dict(lit=int(v.size), max=float(v.max()) if v.size else 0.0,
                      p99=float(np.percentile(v, 99)) if v.size else 0.0,
                      pct=float(np.percentile(v, pct)) if v.size else 0.0, gt1=float((v > 1).mean()) if v.size else 0.0)
    outside = lit & ~cover
    return rgb, lms, dict(w=w, h=h, lit=int(lit.sum()), lit_outside_islands=int(outside.sum()),
                          max_outside=float(mx[outside].max()) if outside.any() else 0.0)


# ---------------------------------------------------------------- main
def main():
    if len(A) < 2 or A[0].startswith("-"):
        sys.exit(__doc__)
    src, dst = os.path.abspath(A[0]), os.path.abspath(A[1])
    bm_q, lm_q = qarg("--bm-q", "95"), qarg("--lm-q", "90")
    hdr = opt("--hdr", "on") == "on"
    hdr_max, pct = float(opt("--hdr-max", "10")), float(opt("--hdr-pct", "99.9"))
    hdr_enc = opt("--hdr-enc", "lossless")
    excl = opt("--exclude-lm")
    prefix = opt("--prefix", "VLM.Nestmap")
    method = int(opt("--method", "6"))
    measure = "--measure-only" in A
    assert src != dst, "OUT must differ from IN"
    t0 = time.time()
    work = tempfile.mkdtemp(prefix="sizepass_", dir=os.path.dirname(dst))
    ex = os.path.join(work, "x")
    sh(VPXTOOL, "extract", "-f", "-o", ex, src)
    T = Table(ex)
    pages = T.pages(prefix)
    R = dict(input=src, input_bytes=os.path.getsize(src), args=A[2:], steps={}, pages=[], lms={})
    print(f"{os.path.basename(src)}: {len(pages)} nestmap pages ({sum(p['kind'] == 'bm' for p in pages)} BM, "
          f"{sum(p['kind'] == 'lm' for p in pages)} LDR LM, {sum(p['kind'] == 'hdr' for p in pages)} HDR LM)")
    new_files, renames, alpha_scale = {}, {}, {}

    def step(name, kind, q, lossy_mode):
        before = after = 0
        for pg in [p for p in pages if p["kind"] == kind]:
            path = f"{ex}/images/{pg['file']}"
            data = open(path, "rb").read()
            a = dec(data, lossy_mode)
            out = webp(a, lossy_mode, q, method)
            b = dec(out, lossy_mode)
            rec = dict(page=pg["name"], kind=kind, size=f"{a.shape[1]}x{a.shape[0]}", bytes_in=len(data), bytes_out=len(out), q=q, **quality(a, b))
            if lossy_mode == "RGBA":
                al = a[..., 3]
                rec.update(alpha_exact=bool((al == b[..., 3]).all()), alpha_0=round(float((al == 0).mean()), 4),
                           alpha_255=round(float((al == 255).mean()), 4), alpha_mid=round(float(((al > 0) & (al < 255)).mean()), 4))
                if not rec["alpha_exact"]:
                    sys.exit(f"{pg['name']}: alpha changed by the encode, refusing")
            if len(out) < len(data):
                new_files[pg["file"]] = out
            else:
                rec["kept"] = "lossy not smaller"
            before += len(data)
            after += min(len(out), len(data))
            R["pages"].append(rec)
            print(f"  {pg['name']:16s} {rec['size']:>9s} {len(data):>10,} -> {len(out):>10,}  PSNR {rec['psnr_cov']:5.1f}  dark err "
                  f"{rec['dark_err_mean']:.2f}/{rec['dark_err_p99']}" + (f"  alpha 0/255/mid {rec['alpha_0']}/{rec['alpha_255']}/{rec['alpha_mid']}" if lossy_mode == "RGBA" else ""))
        R["steps"][name] = dict(bytes_before=before, bytes_after=after, saved=before - after)
        print(f"  step {name}: {before:,} -> {after:,} B (saved {(before - after) / 2**20:.2f} MiB)")

    if bm_q is not None:
        print(f"step 1: BM pages -> lossy WebP q{bm_q} (alpha lossless)")
        step("bm", "bm", bm_q, "RGBA")
    if lm_q is not None:
        print(f"step 2: LDR LM pages -> lossy WebP q{lm_q}")
        step("lm", "lm", lm_q, "RGB")
    if hdr:
        print(f"step 3: HDR LM pages: measured p{pct} <= {hdr_max} (whole page) -> 8-bit WebP x s, Opacity x sqrt(s); encoding {hdr_enc}")
        toks, arrays = T.script_refs()
        why = lm_guard(T, toks, arrays, excl)
        flip = {"flip": uv_flip(T, [p for p in pages if p["kind"] == "hdr"])}
        before = after = 0
        conv = keep = 0
        for pg in [p for p in pages if p["kind"] == "hdr"]:
            path = f"{ex}/images/{pg['file']}"
            nbytes = os.path.getsize(path)
            rgb, lms, pinfo = measure_hdr(T, pg, pct, flip)
            s = max([v["pct"] for v in lms.values()] + [1 / 64])
            s = float(np.float32(np.ceil(s * 1024) / 1024))   # round up to 1/1024: exact in float32 and in the JSON
            bad = []
            for n, v in lms.items():
                v.update(page=pg["name"], guard=why.get(n, ""), clip_frac=0.0)
                if v["pct"] > hdr_max:
                    bad.append(f"{n} p{pct} {v['pct']:.1f}")
                elif v["guard"]:
                    bad.append(f"{n}: {v['guard']}")
                R["lms"][n] = v
            rec = dict(page=pg["name"], kind="hdr", size=f"{pinfo['w']}x{pinfo['h']}", n_lm=len(lms), bytes_in=nbytes, s=s, **pinfo)
            if not bad:
                x = np.clip(rgb / s, 0.0, 1.0)
                q8 = np.round(srgb_enc(x) * 255).astype(np.uint8)
                out = webp(q8, "RGB", None if hdr_enc == "lossless" else lm_q, method)
                mx = rgb.max(-1)
                for n, v in lms.items():               # clipped fraction of each LM's lit texels at this s
                    uv, tri = uv_tris(f"{ex}/gameitems/Primitive.{n}.obj")
                    m = raster(uv, tri, pinfo["w"], pinfo["h"], flip["flip"]) & (mx > LIT)
                    v["clip_frac"] = float((mx[m] > s).mean()) if m.any() else 0.0
                lin = np.where(q8 / 255.0 <= 0.04045, q8 / 255.0 / 12.92, ((q8 / 255.0 + 0.055) / 1.055) ** 2.4) * s
                d = dec(out, "RGB")
                lin2 = np.where(d / 255.0 <= 0.04045, d / 255.0 / 12.92, ((d / 255.0 + 0.055) / 1.055) ** 2.4) * s
                litm = mx > LIT
                err = np.abs(np.minimum(rgb, s) - lin2).max(-1)[litm]
                rec.update(converted=True, bytes_out=len(out), clip_frac_page=float((mx[litm] > s).mean()),
                           abs_err_mean=float(err.mean()), abs_err_p99=float(np.percentile(err, 99)),
                           rel_err_p50=float(np.percentile(err / np.maximum(np.minimum(mx[litm], s), 1e-6), 50)))
                del lin
                newname = os.path.splitext(pg["file"])[0] + ".webp"
                new_files[newname] = out
                renames[pg["file"]] = newname
                for n in lms:
                    alpha_scale[n] = float(np.sqrt(s))
                before += nbytes
                after += len(out)
                conv += 1
                print(f"  {pg['name']:16s} CONVERT  s {s:7.3f}  {len(lms):3d} LMs  {nbytes:>10,} -> {len(out):>10,}  clip {rec['clip_frac_page'] * 100:.3f}%  "
                      f"err mean {rec['abs_err_mean']:.5f}")
            else:
                rec.update(converted=False, why=bad[:6] + ([f"... +{len(bad) - 6}"] if len(bad) > 6 else []), bytes_out=nbytes)
                keep += 1
                print(f"  {pg['name']:16s} keep EXR {len(lms):3d} LMs  ({len(bad)} blocking; first: {bad[0]})")
            R["pages"].append(rec)
        R["steps"]["hdr"] = dict(bytes_before=before, bytes_after=after, saved=before - after, pages_converted=conv, pages_kept_exr=keep,
                                 opacity_lines_in_script=len(re.findall(r"\.Opacity\s*=", T.script)))
        print(f"  step hdr: {conv} pages converted, {keep} kept as EXR; {before:,} -> {after:,} B (saved {(before - after) / 2**20:.2f} MiB)")
    # step 4: sounds, report only
    st, mono_save = [], 0
    sj = {s_.get("name"): s_ for s_ in json.load(open(f"{ex}/sounds.json"))} if os.path.exists(f"{ex}/sounds.json") else {}
    for f in sorted(os.listdir(f"{ex}/sounds")) if os.path.isdir(f"{ex}/sounds") else []:
        try:
            with wave.open(f"{ex}/sounds/{f}") as w_:
                if w_.getnchannels() == 2:
                    sz = os.path.getsize(f"{ex}/sounds/{f}")
                    st.append((f, sz, w_.getframerate()))
                    mono_save += sz // 2
        except (wave.Error, EOFError):
            pass
    R["steps"]["sounds_report"] = dict(stereo_files=[f for f, _, _ in st], stereo_bytes=sum(s_ for _, s_, _ in st), mono_would_save=mono_save)
    print(f"step 4 (report only): {len(st)} stereo WAVs, {sum(s_ for _, s_, _ in st):,} B; mono would save ~{mono_save:,} B")

    if measure:
        R["measure_only"] = True
        json.dump(R, open(os.path.splitext(dst)[0] + ".sizepass.json", "w"), indent=1)
        shutil.rmtree(work)
        print(f"measure only: report {os.path.splitext(dst)[0]}.sizepass.json ({time.time() - t0:.0f} s)")
        return
    # write the edits into the extract
    for f, data in new_files.items():
        open(f"{ex}/images/{f}", "wb").write(data)
    for old, new in renames.items():
        os.remove(f"{ex}/images/{old}")
    if renames:
        oldn = {os.path.splitext(o)[0] for o in renames}
        for e in T.images:
            if e["name"] in oldn:
                e["path"] = os.path.splitext(e["path"])[0] + ".webp"
        json.dump(T.images, open(f"{ex}/images.json", "w"), indent=2)
    for n, k in alpha_scale.items():
        fn = f"{ex}/gameitems/Primitive.{n}.json"
        j = json.load(open(fn))
        a0 = float(j["Primitive"].get("alpha", 100.0))
        j["Primitive"]["alpha"] = round(a0 * k, 4)
        json.dump(j, open(fn, "w"), indent=2)
        R["lms"][n]["opacity"] = j["Primitive"]["alpha"]
    if os.path.exists(dst):
        os.remove(dst)
    sh(VPXTOOL, "assemble", ex, dst)
    v = sh(VPXTOOL, "verify", dst)
    R.update(output=dst, output_bytes=os.path.getsize(dst), verify=v.strip()[-300:], seconds=round(time.time() - t0))
    json.dump(R, open(os.path.splitext(dst)[0] + ".sizepass.json", "w"), indent=1)
    if opt("--keep"):
        shutil.move(ex, opt("--keep"))
    shutil.rmtree(work, ignore_errors=True)
    print(f"{os.path.basename(dst)}: {R['input_bytes']:,} -> {R['output_bytes']:,} B ({(R['input_bytes'] - R['output_bytes']) / 2**20:.1f} MiB saved), "
          f"verify: {v.strip().splitlines()[-1] if v.strip() else 'ok'}; {R['seconds']} s")


if __name__ == "__main__":
    main()
