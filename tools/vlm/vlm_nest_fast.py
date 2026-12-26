"""Fast nest placer switch for every VLM driver (2026-11-15; method in recipes/vlm-bake/3-bake-run.md step 9 "Nesting", evidence vlm-nest-opt/REPORT.md +
INTEGRATION_1115.md). Replaces vlm_nest.perform_nesting's pure-Python placement loop with the exact C replica in nestopt/ (ctypes, one
library per platform: darwin-arm64, linux-x86_64, linux-arm64). Same places, pages and UVs as stock; ~48x faster placement at 2048.

Call apply(os.environ) in every process that nests (the nestmaps step: bake pass 2, a re-nest), AFTER the add-on is imported and
after vlm_patch / the VLMX_NEST_START/STEP / retry-cap patches (placer swaps perform_nesting only, so any order works). Log the string.
  VLMX_NEST_OPT unset           -> 'placer' (the default since the 2026-11-15 Blender re-nest check)
  VLMX_NEST_OPT=off|stock|0     -> stock code, nothing imported (an earlier nestopt patch in this process is removed)
  VLMX_NEST_OPT=placer[,reuse]  -> as nestopt.patch ('ffd' changes layouts: not for production, see REPORT.md)
Fallback: if the library is missing, won't load, or fails its load-time self-test against stock (0.8 s), or anything raises, the stock
function stays and the returned line says 'placer OFF: <why>; everything stays stock'. Never fatal.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT = 'placer'


def apply(env=None):
    env = dict(os.environ if env is None else env)
    v = (env.get('VLMX_NEST_OPT') or '').strip()
    if v.lower() in ('off', 'stock', '0', 'none'):
        env['VLMX_NEST_OPT'] = ''
    elif not v:
        env['VLMX_NEST_OPT'] = DEFAULT
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    try:
        from nestopt import patch
        st = patch.apply(env)
        return st if env['VLMX_NEST_OPT'] else f'stock (VLMX_NEST_OPT={v}): {st}'
    except Exception as e:  # noqa: BLE001  never take a bake down over a speed patch
        return f'nestopt: placer OFF: {type(e).__name__}: {e}; everything stays stock'


def live():
    try:
        from nestopt import patch
        return patch.live()
    except Exception as e:  # noqa: BLE001
        return f'nestopt not loaded ({e})'
