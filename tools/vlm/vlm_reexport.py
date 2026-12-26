"""Re-export a FINISHED bake copy into its table_file without the batch (no render / meshes / nestmaps). Skill copy, canonical from 2026-10-06
(source TableC/blender/bake2k/p4/p4_reexport.py). Never saves the blend.

    blender -b <table>-VLM-<run>.blend --python vlm_reexport.py -- <out name>.vpx [--depth-mask-config cfg.json] [--depth-mask-on A,B]

VLM writes '//<table> - VLM.vpx' next to the blend; it is renamed to <out>. Applies the export-side runtime patches (vlm_patch.apply_post():
5 colour-attr-strip, 6 flasher-height) first: without them baked flashers keep VPX's default height (no FHEI -2800).
Optional Depth Mask pass (per-table look choice; VLM writes ZMSK off for every non-opaque collection): --depth-mask-config {"depth_mask_on": [...]}
and/or --depth-mask-on BM_Overlay,... run vpx_depthmask.py on the exported file (system python3 + olefile), exit != 0 if a name is missing.
Use this, not a runner's '--export-only' that re-syncs the live blend over the bake copy (TC: that would lose VLM.Result).
Needs: the bake copy's 'Bakes' folder next to it, and table_file at the exact path the bake signed."""
import bpy, os, sys, shutil
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]
import vlm_patch as VP
print("re-export post patches:", VP.apply_post())
A = sys.argv[sys.argv.index("--") + 1:]
out = A[0]
def opt(k): return A[A.index(k) + 1] if k in A else None
v = bpy.context.scene.vlmSettings
print("table_file", v.table_file, os.path.getsize(bpy.path.abspath(v.table_file)))
src = bpy.path.abspath(f"//{os.path.splitext(os.path.basename(bpy.path.abspath(v.table_file)))[0]} - VLM.vpx")
assert not os.path.exists(src), f"{src} exists: move it away first"
r = bpy.ops.vlm.export_vpx_operator()
print("export", r)
assert r == {"FINISHED"} and os.path.exists(src)
shutil.move(src, bpy.path.abspath("//" + out))
print("wrote", out, os.path.getsize(bpy.path.abspath("//" + out)))
dm = [x for k, f in (("--depth-mask-config", "--config"), ("--depth-mask-on", "--on")) if opt(k) for x in (f, opt(k))]
if dm:  # Depth Mask pass on the exported file; Blender's python has no olefile, so run the system one
    import subprocess
    subprocess.check_call([shutil.which("python3") or "python3", os.path.join(os.path.dirname(os.path.abspath(__file__)), "vpx_depthmask.py"),
                           bpy.path.abspath("//" + out)] + dm)
