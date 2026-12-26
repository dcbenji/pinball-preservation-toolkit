#!/usr/bin/env python3
# Check a slimmed backglass: composite backglass + every lamp layer lit ("all on") for both files at one width, print the mean / max
# abs diff and write a side-by-side JPG. Pass = mean abs diff < 1/255 per channel and no visible change in the sheet.
# usage: comp.py ORIG.directb2s SLIM.directb2s [OUT.jpg] [--width 1280]   (TE 2026-11-15, TableE/share/b2s_slim/comp.py)
import re, base64, io, sys
from PIL import Image, ImageChops, ImageStat
args = [a for a in sys.argv[1:] if not a.startswith("--")]
W = int(sys.argv[sys.argv.index("--width") + 1]) if "--width" in sys.argv else 1280
if "--width" in sys.argv: args.remove(str(W))
def render(p, out_w=W):
    s = open(p, encoding='utf-8').read()
    bg = Image.open(io.BytesIO(base64.b64decode(re.search(r'<BackglassImage Value="([^"]*)"', s).group(1)))).convert('RGBA')
    for t in re.findall(r'<Bulb [^>]*/>', s):
        a = dict(re.findall(r'(\w+)="([^"]*)"', t))
        im = Image.open(io.BytesIO(base64.b64decode(a['Image']))).convert('RGBA').resize((int(a['Width']), int(a['Height'])), Image.LANCZOS)
        bg.alpha_composite(im, (int(a['LocX']), int(a['LocY'])))
    return bg.resize((out_w, round(bg.height * out_w / bg.width)), Image.LANCZOS).convert('RGB')
a = render(args[0]); b = render(args[1]); out = args[2] if len(args) > 2 else 'compare_orig_vs_slim.jpg'
d = ImageChops.difference(a, b.resize(a.size)); print(a.size, b.size); print('mean abs diff', ImageStat.Stat(d).mean, 'max', d.getextrema())
side = Image.new('RGB', (a.width * 2 + 20, a.height), (30, 30, 30)); side.paste(a, (0, 0)); side.paste(b.resize(a.size), (a.width + 20, 0)); side.save(out, quality=85)
