"""Exact compiled replacement for vlm_nest.perform_nesting (add-on md5 6658d4d5). WIP, not reviewed.

make_perform_nesting(NM, L, stock_pn=...) returns a function with perform_nesting's signature and output: same island sort, same places
(n, x, y, rot), same offender mark and log lines on a single-page failure, same NestMap (targets as lists of (start, end, len) tuples,
same crop, same target heights), same 'UVMap Nested' writes. Only the placement loop runs in C (no_place.c, through ctypes).
Exact for the inputs prepare_nesting produces: square pages, 4 non-empty rotations per island, spans (s, e, e - s + 1) sorted with a gap
between them. Anything else (non-square page, an empty rotation, an inconsistent or touching span) is handed to the stock function
unchanged, so the result is stock's by construction.

The compiled library is looked up next to this file: libno_place.<platform>.<so|dylib>. If it is missing or fails to load,
load_lib() returns None and the caller must keep the stock perform_nesting (no fallback is silently swapped in here).
"""
import ctypes, os, platform, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
LIB_VERSION = 4
_BLOB = '_no_blob5'      # per-island cache: (id(masks), int32 blob, offsets[4], rot_first, standard); masks never change after prepare


def lib_name():
    m = platform.machine().lower()
    m = {'amd64': 'x86_64', 'arm64': 'arm64', 'aarch64': 'arm64'}.get(m, m)
    if sys.platform == 'darwin':
        return f'libno_place.darwin-{m}.dylib'
    return f'libno_place.{sys.platform}-{m}.so'


def load_lib(path=None):
    path = path or os.path.join(HERE, lib_name())
    if not os.path.exists(path):
        return None, f'no compiled placer for this platform ({os.path.basename(path)} missing)'
    try:
        L = ctypes.CDLL(path)
        if L.no_version() != LIB_VERSION:
            return None, f'{os.path.basename(path)} version {L.no_version()} != {LIB_VERSION}'
        P = ctypes.POINTER
        L.no_place.restype = ctypes.c_int32
        L.no_place.argtypes = [ctypes.c_int32] * 4 + [P(ctypes.c_int32)] * 4 + [ctypes.c_int32, P(ctypes.c_int32), P(ctypes.c_int64),
                                                                                P(ctypes.c_int32), ctypes.c_int32, P(ctypes.c_int32)]
        return L, f'compiled placer {os.path.basename(path)}'
    except Exception as e:  # noqa: BLE001
        return None, f'compiled placer failed to load: {e}'


def island_blob(island):
    masks = island['masks']
    c = island.get(_BLOB)
    if c is not None and c[0] == id(masks):
        return c
    parts, offs, o = [], [], 0
    std = len(masks) == 4
    for m in masks[:4]:
        w = len(m)
        std = std and w > 0
        colptr = np.zeros(w + 1, np.int32)
        flat = []
        for ci, spans in enumerate(m):
            prev = -2
            for s in spans:
                # the stock search compares the STORED length s[2]; C recomputes it, and its binary search needs sorted, separated spans
                if s[0] > s[1] or s[2] != s[1] - s[0] + 1 or s[0] <= prev or s[0] < 0:
                    std = False
                prev = s[1]
                flat.append(s[0]); flat.append(s[1])
            colptr[ci + 1] = colptr[ci] + len(spans)
        lmax = np.array([max((s[1] - s[0] + 1 for s in spans), default=0) for spans in m], np.int32)
        hot = int(np.argmax(lmax)) if w else 0
        b = np.concatenate([np.array([w, int(colptr[-1]), hot], np.int32), colptr, lmax, np.array(flat, np.int32)])
        offs.append(o); o += len(b); parts.append(b)
    if len(masks) < 4:
        c = (id(masks), np.zeros(1, np.int32), [0, 0, 0, 0], 0, False)
    else:
        c = (id(masks), np.concatenate(parts), offs, 1 if len(masks[0]) <= len(masks[1]) else 0, std)
    island[_BLOB] = c
    return c


def _ptr(a, t):
    return a.ctypes.data_as(ctypes.POINTER(t))


def _pack(placeable):
    blobs, offs, rf, base = [], [], [], 0
    for I in placeable:
        _, b, o, r, _std = island_blob(I)
        blobs.append(b); offs.extend(base + x for x in o); rf.append(r); base += len(b)
    blob = np.concatenate(blobs) if blobs else np.zeros(1, np.int32)
    return blob, np.asarray(offs if offs else [0, 0, 0, 0], np.int64), np.asarray(rf if rf else [0], np.int32)


def _call(L, tex_w, tex_h, cap, max_pages, cnt, seg, mx, npg, i, j, blob, offs, rf, only, out):
    return L.no_place(tex_w, tex_h, cap, max_pages, _ptr(cnt, ctypes.c_int32), _ptr(seg, ctypes.c_int32), _ptr(mx, ctypes.c_int32),
                      _ptr(npg, ctypes.c_int32), j - i, _ptr(blob, ctypes.c_int32), _ptr(offs[4 * i:], ctypes.c_int64),
                      _ptr(rf[i:], ctypes.c_int32), only, _ptr(out[i:], ctypes.c_int32))


def _targets(cnt, seg, npages, max_pages, tex_w, cap):
    targets = []
    cnt = cnt.reshape(max_pages, tex_w)
    seg = seg.reshape(max_pages, tex_w, cap, 2)
    for p in range(npages):
        page = []
        for col in range(tex_w):
            k = int(cnt[p, col])
            page.append([(int(a), int(b), int(b) - int(a) + 1) for a, b in seg[p, col, :k].tolist()])
        targets.append(page)
    return targets


def place(L, placeable, tex_w, tex_h, only_one_page, memo=None):
    """placeable: islands in stock order. Returns (ret, places (n x 4), per-page targets as lists of (s, e, len) tuples).
    memo (single-page mode only): exact prefix reuse, see _place_reuse."""
    if only_one_page and memo is not None:
        return _place_reuse(L, placeable, tex_w, tex_h, memo)
    if memo is not None:
        memo.clear()
    blob, offs, rf = _pack(placeable)
    n = len(placeable)
    out = np.zeros((max(n, 1), 4), np.int32)
    tot = sum(I['pixcount'] for I in placeable)
    max_pages = 1 if only_one_page else max(2, int(2 * tot / float(tex_w * tex_h)) + 3)
    cap = 64
    while True:
        cnt = np.zeros(max_pages * tex_w, np.int32)
        seg = np.zeros(max_pages * tex_w * cap * 2, np.int32)
        mx = np.zeros(max_pages * tex_w, np.int32)
        npg = np.zeros(1, np.int32)
        ret = _call(L, tex_w, tex_h, cap, max_pages, cnt, seg, mx, npg, 0, n, blob, offs, rf, 1 if only_one_page else 0, out)
        if ret == -3:
            cap *= 4                    # a column ran out of span slots: redo from scratch with more (deterministic, same result)
            continue
        if ret == -2:
            max_pages *= 2
            continue
        break
    targets = _targets(cnt, seg, int(npg[0]), max_pages, tex_w, cap) if ret == -1 else None
    return ret, out, targets


def _place_reuse(L, placeable, tex_w, tex_h, memo):
    """Single-page mode with exact prefix reuse. The placement state after islands [0, k) is a pure function of that island sequence
    (and tex size), so a retry whose sorted island list starts with the same k islands (same objects, same masks) as the previous
    trial resumes from a snapshot of the state at k. Snapshots are taken every `stride` islands. Results are identical to a fresh run."""
    blob, offs, rf = _pack(placeable)
    n = len(placeable)
    out = np.zeros((max(n, 1), 4), np.int32)
    cap = memo.get('cap', 64)
    key = (tex_w, tex_h, cap)
    seq, seqb = (memo.get('seq'), memo.get('seqb')) if memo.get('key') == key else (None, None)
    P = 0
    if seq:
        m = min(len(seq), n)
        while P < m and seq[P] is placeable[P] and seqb[P] is placeable[P][_BLOB]:
            P += 1
    snaps = [s for s in (memo.get('snaps') or []) if s[0] <= P] if seq else []
    if snaps:
        k, c0, s0, m0 = snaps[-1]
        cnt, seg, mx = c0.copy(), s0.copy(), m0.copy()
        npg = np.ones(1, np.int32)
        out[:k] = memo['out'][:k]
        start = k
    else:
        cnt = np.zeros(tex_w, np.int32); seg = np.zeros(tex_w * cap * 2, np.int32); mx = np.zeros(tex_w, np.int32)
        npg = np.zeros(1, np.int32)
        start = 0
    stride = max(32, n // 16)
    i, ret = start, -1
    while i < n:
        j = min(n, (i // stride + 1) * stride)
        r = _call(L, tex_w, tex_h, cap, 1, cnt, seg, mx, npg, i, j, blob, offs, rf, 1, out)
        if r == -3:                     # span capacity: forget everything, redo fresh with 4x (identical result)
            memo.clear(); memo['cap'] = cap * 4
            return _place_reuse(L, placeable, tex_w, tex_h, memo)
        if r >= 0:
            ret = i + r
            break
        i = j
        if i < n:
            snaps.append((i, cnt.copy(), seg.copy(), mx.copy()))
            if len(snaps) > 32:         # bound the memory held (each snapshot = tex_w * (2 * cap + 2) int32): keep every other one
                del snaps[0::2]
    memo['reused'] = memo.get('reused', 0) + start
    memo['placed'] = memo.get('placed', 0) + (ret + 1 if ret >= 0 else n)
    if ret == -1:
        targets = _targets(cnt, seg, int(npg[0]), 1, tex_w, cap)
        st = {k_: memo[k_] for k_ in ('reused', 'placed', 'cap') if k_ in memo}
        memo.clear(); memo.update(st)   # page done: its islands never come back; drop the refs (no memory held past a success)
        return ret, out, targets
    memo.update(key=key, seq=list(placeable), seqb=[I[_BLOB] for I in placeable], snaps=snaps, out=out.copy(), cap=cap)
    return ret, out, None


def make_perform_nesting(NM, L, reuse=False, layout=None, stock_pn=None):
    """layout: optional dict filled by the ffd lever's page selection; used once, only for exactly the island set it was built for.
    stock_pn: the add-on's own perform_nesting, called unchanged for any input outside what the C replica is exact for."""
    logger, NestMap, round_for_mimpaps = NM.logger, NM.NestMap, NM.round_for_mimpaps
    memo = {} if reuse else None

    def perform_nesting(islands, uv_nest_name, tex_w, tex_h, padding, only_one_page=False):
        if stock_pn is not None and (tex_w != tex_h or any(I['masks'] and not island_blob(I)[4] for I in islands)):
            if memo is not None: memo.clear()
            if layout is not None: layout.clear()
            return stock_pn(islands, uv_nest_name, tex_w, tex_h, padding, only_one_page=only_one_page)
        # ---- stock l.1304-1316: sort, skip mask-less / over-page islands (same log line, same 1-based index)
        islands = sorted(islands, key=lambda p: p['pixcount'], reverse=True)
        placeable, pindex, skips = [], [], []
        for index, island in enumerate(islands, start=1):
            island_masks = island['masks']
            if not island_masks: continue
            island_w = len(island_masks[0])
            island_h = len(island_masks[1])
            if island_w > tex_w or island_h > tex_h:
                # stock logs this when it reaches the island; on a single-page failure it never reaches the ones after the offender
                skips.append((index, f'. Island #{index:>3}/{len(islands)} size is {island_w}x{island_h} and cannot be placed in a {tex_w}x{tex_h} texture, skipping island'))
                continue
            placeable.append(island); pindex.append(index)
        # ---- placement (C), or the ffd page layout precomputed for exactly this island set
        if layout and layout.get('tex') == (tex_w, tex_h) and len(placeable) == len(islands) == len(layout['ids']) and \
                frozenset(id(I) for I in placeable) == layout['ids']:
            out = np.array([layout['places'][id(I)][1] for I in placeable], np.int32).reshape(-1, 4)
            targets = _targets(layout['cnt'], layout['seg'], 1, 1, tex_w, layout['cap'])
            ret = -1
            layout.clear()
        else:
            ret, out, targets = place(L, placeable, tex_w, tex_h, only_one_page, memo)
        upto = len(placeable) if ret == -1 else ret
        for k in range(upto):
            placeable[k]['place'] = tuple(int(v) for v in out[k])
        for index, msg in skips:
            if ret < 0 or index < pindex[ret]:
                logger.info(msg)
        if ret >= 0:
            island = placeable[ret]
            island['place'] = tuple(int(v) for v in out[ret])
            logger.info(f'. Island #{pindex[ret]:>3}/{len(islands)} could not be placed (single page mode) pixcount:{island["pixcount"]:>7}px  from {island["source"][0].name}')
            return NestMap(padding, islands, [], [])
        # ---- stock l.1369-1388: crop targets
        target_heights = []
        for target in targets:
            while len(target) > 0 and len(target[-1]) == 1 and target[-1][0][2] == tex_h:
                target.pop()
            target_w = round_for_mimpaps(len(target))
            while len(target) < target_w:
                target.append([(0, tex_h - 1, tex_h)])
            ymax = 0
            for spans in target:
                if len(spans) > 0:
                    ymax = max(ymax, spans[-1][0] - 1)
                else:
                    ymax = tex_h
                    break
            target_h = round_for_mimpaps(ymax)
            target_heights.append(target_h)
        # ---- stock l.1390-1419: UV update
        for island in islands:
            obj, bm = island['source']
            uv_layer = bm.loops.layers.uv[uv_nest_name]
            n, x, y, rot = island['place']
            min_x, min_y = island['min_i']
            max_x, max_y = island['max_i']
            src_w = island['src_w']
            src_h = island['src_h']
            target_w = len(targets[n])
            target_h = target_heights[n]
            for face in island['faces']:
                for loop in face.loops:
                    uv = loop[uv_layer].uv
                    u0 = uv[0] * src_w - min_x
                    v0 = uv[1] * src_h - min_y
                    if rot == 0:
                        u = u0
                        v = v0
                    elif rot == 1:
                        u = (max_y - min_y) - v0
                        v = u0
                    elif rot == 2:
                        u = (max_x - min_x) - u0
                        v = v0
                    elif rot == 3:
                        u = v0
                        v = u0
                    loop[uv_layer].uv = ((x + padding + u) / float(target_w) + (n * 2), (y + padding + v) / float(target_h))
        return NestMap(padding, islands, targets, target_heights)

    perform_nesting._no_compiled = True
    perform_nesting._no_memo = memo
    perform_nesting._no_layout = layout
    return perform_nesting


# ---------------------------------------------------------------- load-time self-test (runs inside Blender before the patch goes live)
class _UV:
    def __getitem__(s, k): return None


class _Layers:
    uv = _UV()


class _Loops:
    layers = _Layers()


class _BM:
    loops = _Loops()


class _Obj:
    name = 'nestopt-selftest'


class _Quiet:
    def __init__(s): s.m = []
    def info(s, m): s.m.append(m)
    warning = info


def _masks_of(B):
    def cs(M):
        out = []
        for x in range(M.shape[1]):
            d = np.diff(np.concatenate([[0], M[:, x].astype(np.int8), [0]]))
            st, en = np.nonzero(d == 1)[0], np.nonzero(d == -1)[0]
            out.append([(int(a), int(b) - 1, int(b - a)) for a, b in zip(st, en)])
        return out
    return [cs(B), cs(B.T[::-1]), cs(B[:, ::-1]), cs(B.T)], int(B.sum())


def _rand_masks(rng, w, h, kind):
    yy, xx = np.mgrid[0:h, 0:w]
    if kind == 0:
        B = np.ones((h, w), bool)
    elif kind == 1:
        r = ((xx - (w - 1) / 2) / max(w / 2, .5)) ** 2 + ((yy - (h - 1) / 2) / max(h / 2, .5)) ** 2
        B = (r <= 1.0) & (r >= 0.3)
    else:
        B = rng.random((h, w)) < 0.6
    if not B.any(): B[0, 0] = True
    ys, xs = np.nonzero(B)
    return _masks_of(B[ys.min():ys.max() + 1, xs.min():xs.max() + 1])


def self_test(NM, L, stock_pn, n_cases=24, seed=20261112, **kw):
    """Stock vs compiled perform_nesting on deterministic islands. Returns None if every case is identical (places, targets, heights,
    log lines), else a description of the first difference. Covers: multi-page mode; single-page mode (success and fail-fast, which is
    what nest() uses for every multi-block trial); a comb island that pushes a column past the initial 64 free-span slots (capacity
    growth). The module logger is silenced for the duration, so no self-test line reaches the bake log. faces = [] (no UV writes)."""
    rng = np.random.default_rng(seed)
    src = (_Obj(), _BM())
    real_logger = NM.logger
    q = NM.logger = _Quiet()
    try:
        fast_pn = make_perform_nesting(NM, L, stock_pn=stock_pn, **kw)   # built here so it logs to the quiet logger, like stock
        cases = []
        for k in range(n_cases):
            tex = int(rng.choice([64, 96, 128]))
            isl = [_rand_masks(rng, int(rng.integers(1, 40)), int(rng.integers(1, 40)), int(rng.integers(0, 3)))
                   for _ in range(int(rng.integers(5, 60)))]
            cases.append((f'random {k}', tex, isl, k % 2 == 1))
        yy = np.mgrid[0:298, 0:6][0]
        comb = [_masks_of((yy % 4) < 2)] + [_masks_of(np.ones((int(rng.integers(1, 4)), int(rng.integers(1, 5))), bool)) for _ in range(40)]
        cases += [('comb multi-page', 320, comb, False), ('comb single-page', 320, comb, True)]
        for name, tex, isl, single in cases:
            proto = [{'masks': m, 'pixcount': px, 'faces': [], 'source': src, 'min_i': (0, 0), 'max_i': (1, 1), 'src_w': 1, 'src_h': 1,
                      '_k': i} for i, (m, px) in enumerate(isl)]
            a, b = [dict(I) for I in proto], [dict(I) for I in proto]
            del q.m[:]
            ra = stock_pn(a, 'UVMap Nested', tex, tex, 3, only_one_page=single); la = list(q.m); del q.m[:]
            rb = fast_pn(b, 'UVMap Nested', tex, tex, 3, only_one_page=single); lb = list(q.m)
            if ra.targets != rb.targets or ra.target_heights != rb.target_heights or la != lb or \
                    [(I['_k'], I.get('place')) for I in ra.islands] != [(I['_k'], I.get('place')) for I in rb.islands]:
                return f'self-test case {name} (tex {tex}, {len(isl)} islands, single-page {single}) differs from stock'
    finally:
        NM.logger = real_logger
    return None
