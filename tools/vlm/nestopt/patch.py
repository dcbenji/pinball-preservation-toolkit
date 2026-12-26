"""nestopt runtime patch for vlm_nest (add-on md5 6658d4d5). WIP, not reviewed.

Gate: env VLMX_NEST_OPT (or a marker file whose one line holds the same value) = comma list of levers.
Unset / empty: nothing is imported; if an earlier apply() in this process had patched vlm_nest, nestopt's own replacements are removed.
  placer   perform_nesting's placement loop in C (exact: identical places, targets, heights, UVs and logs as stock).
           If the compiled library for this platform is missing, fails to load or fails its self-test, the stock function stays.
  reuse    (with placer) exact prefix reuse across single-page retries. Identical results; measured ~5 %, not recommended.
  ffd      (with placer) pack-once page selection, nestopt/ffd.py: first-fit-decreasing blocks, no overflow retries. CHANGES the
           layout (different page contents).
Order with the other runtime patches (VLMX_NEST_START / STEP, VLMX_NEST_RETRY_CAP, which re-define vlm_nest.nest from the file's text):
  placer / reuse only swap vlm_nest.perform_nesting and never touch nest: any order works.
  ffd re-defines nest itself, so it cannot be combined with them: apply() refuses if they are already on, and if one of them is applied
  AFTER ffd it silently replaces the ffd nest (the result is then placer + that patch). live(NM) reports what is really installed.
apply() only ever removes or replaces the objects nestopt itself installed. The add-on tree is never edited.
"""
import os
import sys

ENV = 'VLMX_NEST_OPT'
LEVERS = ('placer', 'reuse', 'ffd')
_KEYS = ('_RB_NO_FAST_PN', '_RB_NO_ORIG_PN', '_RB_NO_FFD_NEST', '_RB_NO_ORIG_NEST', '_RB_NO_SELECT')


def _read(env, marker):
    v = (env.get(ENV) or '').strip()
    src = 'env'
    if not v and marker and os.path.exists(marker):
        v = open(marker).read().strip()
        src = f'file {marker}'
        if not v:
            raise RuntimeError(f'nestopt marker {marker} is empty')
    return v, src


def _restore(NM):
    """Take nestopt's own objects out again. Someone else's re-definition (or a reloaded add-on's fresh functions) is left alone."""
    d = NM.__dict__
    had = any(k in d for k in _KEYS)
    if d.get('_RB_NO_FAST_PN') is not None and NM.perform_nesting is d['_RB_NO_FAST_PN']:
        NM.perform_nesting = d['_RB_NO_ORIG_PN']
    if d.get('_RB_NO_FFD_NEST') is not None and NM.nest is d['_RB_NO_FFD_NEST']:
        NM.nest = d['_RB_NO_ORIG_NEST']
    for k in _KEYS:
        d.pop(k, None)
    return had


def live(NM=None):
    """What is installed right now (call it right before the nest step to log the truth)."""
    NM = NM or sys.modules.get('vpx_lightmapper.vlm_nest')
    if NM is None:
        return 'vlm_nest not imported'
    d = NM.__dict__
    pn = d.get('_RB_NO_FAST_PN') is not None and NM.perform_nesting is d['_RB_NO_FAST_PN']
    ne = d.get('_RB_NO_FFD_NEST') is not None and NM.nest is d['_RB_NO_FFD_NEST']
    return f"placer {'on' if pn else 'off'}, ffd {'on' if ne else 'off'}"


def apply(env, marker=None):
    """Patch vlm_nest per VLMX_NEST_OPT. Idempotent: first removes whatever an earlier apply() installed. Returns a status string."""
    v, src = _read(env, marker)
    if not v:
        NM = sys.modules.get('vpx_lightmapper.vlm_nest')
        if NM is not None and _restore(NM):
            return f'off ({ENV} unset; earlier nestopt patch removed)'
        return f'off ({ENV} unset)'
    want = [x.strip() for x in v.split(',') if x.strip()]
    bad = [x for x in want if x not in LEVERS]
    if bad or not want:
        raise RuntimeError(f'{ENV}={v!r}: unknown or empty lever list {bad} (known: {", ".join(LEVERS)})')
    if ('reuse' in want or 'ffd' in want) and 'placer' not in want:
        raise RuntimeError(f'{ENV}={v!r}: reuse / ffd need placer')
    import vpx_lightmapper.vlm_nest as NM                           # noqa: E402
    _restore(NM)
    orig_pn, orig_nest = NM.perform_nesting, NM.nest               # whatever is live now (stock, or another patch's nest)
    if 'ffd' in want and (getattr(NM, '_RB_NEST_PATCHED', None) or getattr(NM, '_RB_NEST_RETRY_CAP', None) or
                          (getattr(NM, '_RB_NEST_ORIG', None) is not None and orig_nest is not NM._RB_NEST_ORIG)):
        raise RuntimeError(f'{ENV}=ffd: vlm_nest.nest was already re-defined (VLMX_NEST_START/STEP or VLMX_NEST_RETRY_CAP); unset those with ffd')
    from . import placer
    L, why = placer.load_lib()
    if L is None:
        return f'nestopt ({src}): placer OFF: {why}; everything stays stock'
    if env.get('VLMX_NEST_OPT_SELFTEST', '1') != '0':
        bad = placer.self_test(NM, L, orig_pn)
        if bad:
            return f'nestopt ({src}): placer OFF: {bad}; everything stays stock'
        tested = 'self-test vs stock passed'
    else:
        tested = 'self-test SKIPPED (VLMX_NEST_OPT_SELFTEST=0)'
    layout = {} if 'ffd' in want else None
    fast = placer.make_perform_nesting(NM, L, reuse='reuse' in want, layout=layout, stock_pn=orig_pn)
    NM._RB_NO_ORIG_PN, NM._RB_NO_FAST_PN = orig_pn, fast
    NM.perform_nesting = fast
    out = [f'placer on ({why}; {tested})']
    if 'reuse' in want:
        out.append('reuse on')
    if layout is not None:
        from . import ffd
        import inspect
        nsrc = inspect.getsource(orig_nest)
        tag, old, new = ffd.EDIT
        if nsrc.count(old) != 1:
            _restore(NM)
            raise RuntimeError(f"nestopt ffd edit '{tag}': expected 1 match in vlm_nest.nest, found {nsrc.count(old)} (add-on changed?)")
        NM._RB_NO_SELECT = ffd.make_select(NM, L, placer, layout)
        first = orig_nest.__code__.co_firstlineno
        exec(compile('\n' * (first - 1) + nsrc.replace(old, new), NM.__file__, 'exec'), NM.__dict__)
        NM._RB_NO_ORIG_NEST, NM._RB_NO_FFD_NEST = orig_nest, NM.nest
        out.append('ffd on (pack-once page selection; layouts differ from stock)')
    return f'nestopt ({src}): ' + '; '.join(out)
