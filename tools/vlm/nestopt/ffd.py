"""nestopt 'ffd' lever: pack-once page selection (block first-fit-decreasing, incremental compiled placement). WIP, not reviewed.

Replaces ONLY the page selection of vlm_nest.nest's group loop. One text edit, line count kept:
    l.240  '        retry_count = 0'  ->  '        retry_count = 0; selection = _RB_NO_SELECT(islands_to_pack, selection, tex_w, tex_h)'
_RB_NO_SELECT builds the page by first-fit-decreasing over the remaining blocks (order: largest island desc, then block px desc, then
name): each block's islands (pixcount desc) are placed onto the page's current state with the compiled placer; a block that does not fit
is rolled back and the next one is tried. The resulting layout is cached; the patched perform_nesting returns exactly that layout when
called on exactly that island set, so the stock code then succeeds first try and does everything else as stock: 'Trying to nest' log,
UV undo, render_nestmap, block removal, per-page checkpoint save, resume.
Fallbacks to the stock selection (unchanged behaviour for that page): a block holding a mask-less / over-page island, or the compiled
placer missing. A block that does not fit an EMPTY page alone is returned alone -> the stock single-block full nest + split path.
The thresholds (VLMX_NEST_START / STEP) and the retry cap have nothing left to act on; apply() refuses if nest was already re-defined.
"""
import numpy as np

EDIT = ('ffd-select', '        retry_count = 0\n',
        '        retry_count = 0; selection = _RB_NO_SELECT(islands_to_pack, selection, tex_w, tex_h)  # nestopt ffd (stock: retry_count = 0)\n')


def make_select(NM, L, placer, layout):
    logger = NM.logger
    grown = [64]        # free-span slots per column; kept across pages once a page needed more

    def select(pool, stock_selection, tex_w, tex_h):
        layout.clear()
        if tex_w != tex_h:
            return stock_selection
        blocks = []
        for b in pool:
            isl = sorted(b.islands, key=lambda p: p['pixcount'], reverse=True)
            if not isl or any((not I['masks']) or not placer.island_blob(I)[4] or len(I['masks'][0]) > tex_w or len(I['masks'][1]) > tex_h
                              for I in isl):
                logger.info(f'. nestopt ffd: {b.obj.name} has a mask-less, non-standard or over-page island: stock selection for this page')
                return stock_selection
            blocks.append((b, isl))
        blocks.sort(key=lambda t: (-t[1][0]['pixcount'], -t[0].pix_count, t[0].obj.name))
        cap = grown[0]
        while True:
            cnt = np.zeros(tex_w, np.int32); seg = np.zeros(tex_w * cap * 2, np.int32)
            mx = np.zeros(tex_w, np.int32); npg = np.zeros(1, np.int32)
            page, places, grow = [], {}, False
            for b, isl in blocks:
                blob, offs, rf = placer._pack(isl)
                out = np.zeros((len(isl), 4), np.int32)
                save = (cnt.copy(), seg.copy(), mx.copy(), npg.copy())
                r = placer._call(L, tex_w, tex_h, cap, 1, cnt, seg, mx, npg, 0, len(isl), blob, offs, rf, 1, out)
                if r == -3:
                    grow = True; break
                if r == -1:
                    page.append(b)
                    for I, p in zip(isl, out):
                        places[id(I)] = (I, tuple(int(v) for v in p))
                else:
                    cnt, seg, mx, npg = save
                    if not page:            # does not fit an empty page alone: stock full nest + split path for this block
                        logger.info(f'. nestopt ffd: {b.obj.name} does not fit an empty page alone: stock single-block nest')
                        return [b]
            if grow:
                cap *= 4; grown[0] = cap
                continue
            break
        px = sum(b.pix_count for b in page)
        logger.info(f'. nestopt ffd: page of {len(page)} blocks / {len(places)} islands ({px / float(tex_w * tex_h):.2%} fill) '
                    f'selected first-fit from {len(pool)} remaining blocks')
        layout.update(ids=frozenset(places), places=places, cnt=cnt, seg=seg, cap=cap, tex=(tex_w, tex_h))
        return page

    return select
