# DLSS viewport capture test. Never saves the blend.
import bpy, time, os, sys, json
from mathutils import Vector
OUT=os.path.expanduser("~/blender-render/dlss_test/out"); os.makedirs(OUT,exist_ok=True)
DENOISER=os.environ.get("DN","DLSS"); UPSCALE=os.environ.get("UP","NONE"); SAMPLES=int(os.environ.get("SPP","64"))
TAG=os.environ.get("TAG","dlss"); WAITS=[float(x) for x in os.environ.get("WAITS","2,6,15").split(",")]
FIRST=[float(x) for x in os.environ.get("FIRST","10,25,45,70").split(",")]
log=open(os.path.join(OUT,TAG+"_log.txt"),"w")
def L(*a):
    log.write(" ".join(str(x) for x in a)+"\n"); log.flush()
st={"step":0,"view":0,"shot":0,"t0":0}
def ctx():
    win=bpy.context.window_manager.windows[0]
    area=max((a for a in win.screen.areas if a.type=="VIEW_3D"),key=lambda a:a.width*a.height)
    region=[r for r in area.regions if r.type=="WINDOW"][0]
    return win,area,region
def bbox():
    mn=Vector((1e9,)*3); mx=Vector((-1e9,)*3)
    for o in bpy.data.collections["Playfield"].all_objects:
        if o.type!="MESH": continue
        for c in o.bound_box:
            w=o.matrix_world@Vector(c)
            for i in range(3): mn[i]=min(mn[i],w[i]); mx[i]=max(mx[i],w[i])
    return mn,mx
def views():
    mn,mx=bbox(); c=(mn+mx)/2; W=mx.x-mn.x; Ln=mx.y-mn.y
    L("bbox",tuple(mn),tuple(mx))
    v=json.loads(os.environ["VIEWS"]) if os.environ.get("VIEWS") else [
      ["hero",[0.0,0.05,0.0],[-0.9,-1.25,1.0],35],
      ["player",[0.0,0.1,0.0],[0.0,-1.15,0.85],28],
      ["top",[0.0,0.0,0.0],[0.0,-0.05,1.9],35],
      ["upper",[0.0,0.3,0.05],[0.55,-0.25,0.45],50],
      ["lower",[0.0,-0.3,0.02],[-0.35,-0.75,0.35],50]]
    out=[]
    for n,t,e,lens in v:  # target/eye in units of table length, relative to centre
        out.append((n,c+Vector(t)*Ln,c+Vector(e)*Ln,lens))
    return out
def setview(v):
    win,area,region=ctx(); sp=area.spaces.active; rv=sp.region_3d
    n,t,e,lens=v
    rv.view_perspective="PERSP"; sp.lens=lens; sp.clip_start=0.01; sp.clip_end=1000
    rv.view_location=t; rv.view_rotation=(e-t).to_track_quat("Z","Y"); rv.view_distance=(e-t).length
def shot(name):
    win,area,region=ctx()
    p=os.path.join(OUT,name+".png")
    with bpy.context.temp_override(window=win,area=area,region=region):
        bpy.ops.screen.screenshot(filepath=p)
    L("shot",name,"region",region.width,region.height,"t",round(time.time()-st["t0"],1))
def tick():
    try:
        s=st["step"]
        if s==0:
            win,area,region=ctx(); sc=bpy.context.scene
            pr=bpy.context.preferences.addons["cycles"].preferences
            pr.compute_device_type="OPTIX"; pr.get_devices()
            for d in pr.devices: d.use=(d.type=="OPTIX")
            c=sc.cycles; c.device="GPU"; c.preview_samples=SAMPLES; c.use_preview_denoising=True
            c.preview_denoiser=DENOISER
            if DENOISER=="DLSS": c.preview_denoising_upscale_quality=UPSCALE
            sc.render.film_transparent=False
            c.preview_denoising_start_sample=1; sc.render.preview_pixel_size="1"
            for cn in os.environ.get("HIDE","F").split(","):
                if cn in bpy.data.collections: bpy.data.collections[cn].hide_viewport=True
            sp=area.spaces.active
            sp.overlay.show_overlays=False; sp.show_gizmo=False
            if not os.environ.get("DEBUG"):
                sp.show_region_header=False
            sp.show_region_toolbar=False; sp.show_region_ui=False
            if hasattr(sp,"show_region_tool_header"): sp.show_region_tool_header=False
            with bpy.context.temp_override(window=win,area=area,region=region):
                bpy.ops.screen.screen_full_area(use_hide_panels=True)
            st["views"]=views(); st["step"]=1; return 1.0
        if s==1:
            setview(st["views"][0]); win,area,region=ctx()
            area.spaces.active.shading.type="RENDERED"
            st["t0"]=time.time(); st["step"]=2; st["shot"]=0; L("rendered on",DENOISER,UPSCALE,SAMPLES); return FIRST[0]
        if s==2:
            v=st["views"][st["view"]]; w=FIRST if st["view"]==0 else WAITS
            i=st["shot"]; shot("%s_%s_%02ds"%(TAG,v[0],round(w[i])))
            if i+1<len(w): st["shot"]=i+1; return w[i+1]-w[i]
            st["view"]+=1; st["shot"]=0
            if st["view"]>=len(st["views"]): st["step"]=3; return 0.5
            setview(st["views"][st["view"]]); st["t0"]=time.time(); return WAITS[0]
        if s==3:
            L("done"); log.close(); bpy.ops.wm.quit_blender(); return None
    except Exception as ex:
        import traceback; L("ERR",traceback.format_exc()); log.close(); bpy.ops.wm.quit_blender(); return None
bpy.app.timers.register(tick,first_interval=3.0)
