"""Example hooks module for vlm_bake_driver.py (config key "hooks"). Copy it into the table's master dir and keep only what the table needs:
every function is optional. This is where one table's fixes live, so the driver stays table-neutral.

Each hook gets `ctx`: bpy, cfg (the config dict), layout (paths: root, copy, state, log, bakes, renders, vpx ...), flags (the parsed driver
flags), prep (a dict saved as '<copy> - prep.json': put your results in it), say(msg), die(msg), VP (vlm_patch), BB (vlm_batchbake), tools,
root, dry (True in a --dry run: change nothing on disk), renames (the export-name map applied on the copy).

Order in a run:  open the copy -> export names -> after_open -> [--scope-set] -> switches (render_baker_patches) -> settings -> guards
(extra_guards) -> [--dry: dry_report, exit] -> before_render -> scoped_setup (scoped runs) -> bake -> name check -> export -> after_export.

Rules: work on the COPY only (bpy.data is the copy; never open or save the main file). Never re-execute an add-on module from a hook
(exec of inspect.getsource): it silently undoes the driver's bake-copy fixes. Return text edits from render_baker_patches instead.
"""

# Extra flags the table wants on the command line: {flag: number of values}. They appear in ctx.flags like the driver's own.
FLAGS = {}


def after_open(ctx):
    """Table fixes on the copy, before any switch or guard. May edit ctx.flags (they are re-validated afterwards).
    Example (Table E fix A): fill a light's vpx_object from the table's own map."""
    D = ctx.bpy.data
    fixed = []
    # for name, vpx in MY_MAP.items():
    #     L = D.objects.get(name)
    #     if L is not None and L.type == "LIGHT" and L.vlmSettings.vpx_object != vpx:
    #         L.vlmSettings.vpx_object = vpx
    #         fixed.append(name)
    ctx.prep["table_fixes"] = fixed
    ctx.say(f"table fixes: {len(fixed)} lights filled ({len(D.objects)} objects in the copy)")


def render_baker_patches(ctx):
    """[(tag, old, new)] text edits of functions in vlm_render_baker / vlm_batch_bake. The driver applies them together with its own
    bake-copy fixes in ONE pass per function and refuses when an edit matches nowhere or more than once. Native build only."""
    return []


def extra_guards(ctx):
    """Return a list of problems; any entry refuses the run (exit 2, nothing baked)."""
    return []


def dry_report(ctx):
    """--dry only: the table's gate-0 numbers. Print them, store them in ctx.prep, return the list of FAILs (empty = pass)."""
    bake = ctx.bpy.data.collections["VLM.Bake"]
    n = sum(1 for o in bake.all_objects if o.vlmSettings.use_bake)
    ctx.say(f"GATE0 use_bake objects {n}")
    return []


def before_render(ctx):
    """After '<copy> - prep.json' is written and before anything renders (ctx.renders / ctx.masks = the copy's Renders / Object Masks
    folders). A partial re-bake deletes its stale EXRs here."""


def scoped_setup(ctx, objects, group_objects):
    """Scoped (micro) runs only, after the driver set use_bake / indirect_only for the scope. Example (Table A): blank vpx_object on
    out-of-scope objects so the export removes only the micro's own items."""


def after_export(ctx):
    """After the export and the depth-mask pass, before 'DRYRUN done' (ctx.layout['vpx'] = the exported table)."""
