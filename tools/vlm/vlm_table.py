"""Table config for the VPX->VLM conversion pathway (G01, `recipes/vpx-conversion.md`). Reads a `<t>_table.json`
(schema in use since TableF' `tf_table.json`: table, prefix, root, vpx_path, source_md5, privacy, rom,
edition, bake_target, size_ceiling_mb, gemini_budget_usd) and re-hashes the source `.vpx` against `source_md5` --
the recipe's step 0.1 acceptance requires "every later phase re-hashes".

Pure Python 3, no bpy: safe to import or run standalone before Blender is even launched (this is what
`vlm_locked_run.sh` does, to fail fast on a changed source file or a GUI hold before paying for a Blender start).

CLI:
    python3 vlm_table.py check-source <t>_table.json      # re-hash the source .vpx; exit 1 on mismatch
    python3 vlm_table.py load <t>_table.json              # print the resolved config (root expanded) as JSON
    python3 vlm_table.py blend-path <t>_table.json        # print <root>/blender/<table>-VLM.blend

From a Blender-side script:
    sys.path.insert(0, os.path.expanduser("~/pinball/pinball-rebuild/tools/vlm"))
    import vlm_table
    cfg = vlm_table.load_table(argv[0])      # argv = sys.argv after "--"; the table.json is always argv[0]
    vlm_table.check_source(cfg)
"""
import hashlib
import json
import os
import sys


def load_table(path):
    """Read a <t>_table.json, expanding `root` (~ and $VARS) so every other path in the config can be joined onto
    it as-is. Adds `_table_json` (the config's own absolute path) for error messages."""
    with open(path) as f:
        cfg = json.load(f)
    cfg["root"] = os.path.expanduser(os.path.expandvars(cfg["root"]))
    cfg["_table_json"] = os.path.abspath(path)
    return cfg


def source_vpx_path(cfg):
    return os.path.join(cfg["root"], cfg["vpx_path"])


def blend_path(cfg):
    """<root>/blender/<table>-VLM.blend (TC convention: <root>/blender/TableC-VLM.blend), or <root>/<cfg["blend"]> when the
    config names one (optional key, Table E 2026-10-29: `blender/_master/TableE-VLM.blend`)."""
    if cfg.get("blend"):
        return os.path.join(cfg["root"], cfg["blend"])
    return os.path.join(cfg["root"], "blender", f"{cfg['table']}-VLM.blend")


def backups_dir(cfg):
    if cfg.get("backups"):
        return os.path.join(cfg["root"], cfg["backups"])
    return os.path.join(cfg["root"], "blender", "_backups")


def md5(path, chunk_size=1 << 20):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk_size), b""):
            h.update(block)
    return h.hexdigest()


def check_source(cfg):
    """Re-hash the table's source .vpx and assert it still matches `source_md5` in the config. Raises SystemExit
    with a clear message (not a bare AssertionError) on a missing file, a missing source_md5, or a mismatch --
    callers that just want a nonzero exit code can let it propagate; `_main` below turns it into one."""
    vpx = source_vpx_path(cfg)
    if not os.path.exists(vpx):
        raise SystemExit(f"REFUSED: source .vpx missing: {vpx}")
    want = cfg.get("source_md5")
    if not want:
        raise SystemExit(f"REFUSED: {cfg.get('_table_json', '<config>')} has no source_md5 recorded")
    got = md5(vpx)
    if got != want:
        raise SystemExit(
            f"REFUSED: source .vpx changed since it was fingerprinted!\n"
            f"  path:     {vpx}\n  expected: {want}\n  got:      {got}"
        )
    print(f"[vlm_table] check-source PASS {vpx} md5={got}")
    return got


def _main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    cmd, table_json = argv[0], argv[1]
    cfg = load_table(table_json)
    if cmd == "check-source":
        check_source(cfg)
    elif cmd == "load":
        print(json.dumps(cfg, indent=2))
    elif cmd == "blend-path":
        print(blend_path(cfg))
    else:
        raise SystemExit(f"unknown command {cmd!r}; use check-source | load | blend-path")


if __name__ == "__main__":
    _main(sys.argv[1:])
