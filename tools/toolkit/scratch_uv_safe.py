"""Make the toolkit's plastic scratches UV-independent (no sideways streaks on re-unwrapped UVs).

Cause: the `Scratches` node group stretches its brush noise 100x * `U Brush Factor` along the material UV.
Plastics at U Brush Factor 1.0 therefore streak in whatever direction a re-unwrapped / atlas UV happens to run.
Fix: U Brush Factor 0.01 -> stretch 1x -> isotropic scratch noise, direction-free. Metals are left alone (their
brushed grain is meant to follow the UV); instance values other than exactly 1.0 (e.g. Ball Guide 0.1) are left alone.

Run (any blend that holds toolkit materials; toolkit library files first, then any table-local copies):
  blender -b FILE.blend --python scratch_uv_safe.py -- [--apply] [--include-metal]
Dry run by default; --apply edits and saves FILE in place (back it up first). Idempotent. Linked data is skipped.
[the author 2026-10-08, the user: "this keeps cropping up"]"""
import bpy, sys
args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
APPLY, METAL = '--apply' in args, '--include-metal' in args
OLD, NEW = 1.0, 0.01
changed, kept = [], []

def scratch_nodes(tree):
    for n in tree.nodes:
        if n.bl_idname == 'ShaderNodeGroup' and n.node_tree and n.node_tree.name.startswith('Scratches'):
            yield n

def fix(owner_kind, owner_name, tree, is_metal):
    for n in scratch_nodes(tree):
        s = n.inputs.get('U Brush Factor')
        if s is None or s.is_linked: continue
        if is_metal and not METAL:
            kept.append((owner_kind, owner_name, 'metal', round(s.default_value, 3))); continue
        if abs(s.default_value - OLD) > 1e-6:
            kept.append((owner_kind, owner_name, 'custom', round(s.default_value, 3))); continue
        changed.append((owner_kind, owner_name))
        if APPLY: s.default_value = NEW

for m in bpy.data.materials:
    if m.library or not m.node_tree: continue
    fix('material', m.name, m.node_tree, m.name.startswith('Metal'))
for g in bpy.data.node_groups:
    if g.library or g.name.startswith('Scratches'): continue
    fix('group', g.name, g, False)

print(f"SCRATCH_UV_SAFE {bpy.data.filepath.split('/')[-1]}: {'APPLY' if APPLY else 'dry'} changed={len(changed)} kept={len(kept)}")
for c in changed: print("  CHG", *c)
for k in kept: print("  KEEP", *k)
if APPLY and changed:
    bpy.ops.wm.save_mainfile()
    print("  SAVED")
