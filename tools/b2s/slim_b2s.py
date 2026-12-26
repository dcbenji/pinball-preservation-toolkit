#!/usr/bin/env python3
# Backglass slim for releases (TE 2026-11-15, TableE/share/b2s_slim/; Table E 56.2 -> 16.8 MB at f 0.512, 5000 -> 2560 px wide).
# usage: slim_b2s.py IN.directb2s OUT.directb2s FACTOR
# Scales the backglass image AND every Bulb (lamp layer) image + LocX/LocY/Width/Height by one factor, crops each lamp layer to its
# alpha bbox first (most lamp PNGs are mostly transparent full-glass canvases), scales GrillHeight, re-encodes PNG optimize.
# An opaque RGBA backglass is stored RGB. Check with comp.py (lit composite diff < 1/255 mean) before shipping.
import re,base64,io,sys
from PIL import Image
src,dst,f=sys.argv[1],sys.argv[2],float(sys.argv[3])
s=open(src,encoding='utf-8').read()
def png(im):
    b=io.BytesIO(); im.save(b,'PNG',optimize=True); return b.getvalue()
def dec(v): return Image.open(io.BytesIO(base64.b64decode(v))).copy()
def bulb(m):
    t=m.group(0); a=dict(re.findall(r'(\w+)="([^"]*)"',t))
    im=dec(a['Image']).convert('RGBA'); W,H=int(a['Width']),int(a['Height'])
    sx,sy=im.width/W, im.height/H
    bb=im.getchannel('A').getbbox()
    if bb: im=im.crop(bb)
    else: bb=(0,0,im.width,im.height)
    lx=int(a['LocX'])+bb[0]/sx; ly=int(a['LocY'])+bb[1]/sy; w=(bb[2]-bb[0])/sx; h=(bb[3]-bb[1])/sy
    nl=(round(lx*f),round(ly*f),max(1,round(w*f)),max(1,round(h*f)))
    im=im.resize(nl[2:],Image.LANCZOS)
    for k,v in zip(('LocX','LocY','Width','Height'),nl): t=re.sub(r'\b%s="[^"]*"'%k,'%s="%d"'%(k,v),t)
    t=re.sub(r'Image="[^"]*"','Image="%s"'%base64.b64encode(png(im)).decode(),t)
    print('bulb',a['Name'],(W,H),'->',nl); return t
s=re.sub(r'<Bulb [^>]*/>',bulb,s)
def bg(m):
    im=dec(m.group(1)); print('bg',im.size,im.mode)
    if im.mode=='RGBA' and im.getchannel('A').getextrema()==(255,255): im=im.convert('RGB')
    im=im.resize((round(im.width*f),round(im.height*f)),Image.LANCZOS); print(' ->',im.size,im.mode)
    return '<BackglassImage Value="%s"'%base64.b64encode(png(im)).decode()
s=re.sub(r'<BackglassImage Value="([^"]*)"',bg,s)
g=re.search(r'<GrillHeight Value="(\d+)"',s); s=s.replace(g.group(0),'<GrillHeight Value="%d"'%round(int(g.group(1))*f))
open(dst,'w',encoding='utf-8',newline='').write(s)
