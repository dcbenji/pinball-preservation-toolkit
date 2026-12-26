/* no_place.c: exact C replica of vlm_nest.perform_nesting's placement loop (add-on md5 6658d4d5, l.1302-1366). WIP, not reviewed.
 *
 * Freestanding: no libc headers, no malloc. Every buffer is owned by the Python caller (ctypes + numpy), so the same source builds as a
 * macOS arm64 dylib and a Linux x86_64 .so with no runtime dependency.
 *
 * Target model = the stock one: per page, per column, a sorted list of free spans (start, end); len = end - start + 1.
 * Search, per island (callers pass them already sorted by pixcount, descending, as stock does):
 *   page n = 0; for rot in rot_order; for x = 0, 1, ... while (x == 0 || x + w < tex_w):
 *     y = minimal y >= 0 such that every island span (col, s, e) satisfies the stock column test against column x + col:
 *         the FIRST free span with len >= L and end >= y + e also has start <= y + s.
 *     The stock loop finds exactly this y by cycling the columns and raising y (each raise is the minimal y' >= y for that one span,
 *     so it never overshoots the common minimum; a column with no such free span means no y exists at this x -> x + 1).
 *   no position on any rotation -> next page (or, single-page mode, fail fast with place = (n + 1, 0, 0, rot_order[3])).
 * Update, per column, per island span in column order: the first free span with len >= L and end >= y + e is popped and replaced by
 *   (start, y + s) if start < y + s, and (y + e, end) if y + e < end: the stock tuple surgery, including its kept span-end pixels.
 */

typedef int i32;
typedef long long i64;

/* Column storage: page p, column c has cnt[p*W + c] spans at seg[((p*W + c) * cap + k) * 2 + {0,1}], k < cnt. */
typedef struct {
    i32 W, H, cap, max_pages, npages, overflow;
    i32 *cnt;   /* max_pages * W */
    i32 *seg;   /* max_pages * W * cap * 2 */
    i32 *mx;    /* max_pages * W: longest free span length per column (pruning only; never changes a result) */
} ctx_t;

#ifdef NO_STATS
i64 ST[8];
i64 *no_stats(void) { return ST; }
#define STAT(i) (ST[i]++)
#else
#define STAT(i) ((void)0)
#endif

static void col_max(ctx_t *c, i64 b) {
    const i32 *tg = c->seg + b * c->cap * 2;
    i32 n = c->cnt[b], m = 0;
    for (i32 k = 0; k < n; k++) { i32 l = tg[2 * k + 1] - tg[2 * k] + 1; if (l > m) m = l; }
    c->mx[b] = m;
}

static void page_init(ctx_t *c, i32 p) {
    for (i32 col = 0; col < c->W; col++) {
        i64 b = (i64)p * c->W + col;
        c->cnt[b] = 1;
        c->seg[b * c->cap * 2 + 0] = 0;
        c->seg[b * c->cap * 2 + 1] = c->H - 1;
        c->mx[b] = c->H;
    }
}

/* first free span index with len >= L and end >= ye (the stock predicate), or -1 */
static inline i32 find_span(const i32 *s, i32 n, i32 L, i32 ye) {
    /* ends are strictly increasing except shared endpoints (non-decreasing): binary search the first end >= ye, then scan for len */
    i32 lo = 0, hi = n;
    while (lo < hi) { i32 m = (lo + hi) >> 1; if (s[2 * m + 1] < ye) lo = m + 1; else hi = m; }
    for (i32 k = lo; k < n; k++)
        if (s[2 * k + 1] - s[2 * k] + 1 >= L) return k;
    return -1;
}

/* Island rotation blob: [w, nspans, hot, colptr[0..w], lmax[0..w-1], (s, e) * nspans]; lmax = longest span per island column,
 * hot = the column with the largest lmax. Returns minimal y at x, or -1. */
#define B_COLPTR(b) ((b) + 3)
#define B_LMAX(b) ((b) + 4 + (b)[0])
#define B_SPANS(b) ((b) + 4 + 2 * (b)[0])
static i32 fit_at(ctx_t *c, i32 p, const i32 *blob, i32 x) {
    i32 w = blob[0];
    const i32 *colptr = B_COLPTR(blob);
    const i32 *sp = B_SPANS(blob);
    const i32 *lmax = B_LMAX(blob);
    const i32 *mx = c->mx + (i64)p * c->W + x;
    STAT(0);
    /* exact pruning: a column whose longest free span is shorter than the island column's longest span can host it at no y,
     * so the stock search would fail at this x too */
    if (mx[blob[2]] < lmax[blob[2]]) { STAT(5); return -1; }
    for (i32 k = 0; k < w; k++) if (mx[k] < lmax[k]) { STAT(6); return -1; }
    i32 y = 0;
    i32 ok = 0, col = 0;
    /* cycle the columns until w consecutive columns accept the same y */
    while (ok < w) {
        const i32 *tg = c->seg + (((i64)p * c->W + x + col) * c->cap) * 2;
        i32 n = c->cnt[(i64)p * c->W + x + col];
        i32 raised = 0;
        for (i32 k = colptr[col]; k < colptr[col + 1]; k++) {
            i32 s0 = sp[2 * k], s1 = sp[2 * k + 1];
            i32 j = find_span(tg, n, s1 - s0 + 1, y + s1); STAT(2);
            if (j < 0) { STAT(4); return -1; }
            if (tg[2 * j] > y + s0) { y = tg[2 * j] - s0; raised = 1; }
        }
        STAT(1); if (raised) STAT(3);
        ok = raised ? 0 : ok + 1;   /* stock: a raise resets the success count; the raising column is re-verified on a later lap */
        col = (col + 1 == w) ? 0 : col + 1;
    }
    return y;
}

static i32 place_update(ctx_t *c, i32 p, const i32 *blob, i32 x, i32 y) {
    i32 w = blob[0];
    const i32 *colptr = B_COLPTR(blob);
    const i32 *sp = B_SPANS(blob);
    for (i32 col = 0; col < w; col++) {
        i64 b = (i64)p * c->W + x + col;
        i32 *tg = c->seg + b * c->cap * 2;
        for (i32 k = colptr[col]; k < colptr[col + 1]; k++) {
            i32 s0 = y + sp[2 * k], s1 = y + sp[2 * k + 1];
            i32 n = c->cnt[b];
            i32 j = find_span(tg, n, s1 - s0 + 1, s1);
            if (j < 0) continue;  /* stock: for/else with no hit leaves the column unchanged */
            i32 a = tg[2 * j], d = tg[2 * j + 1];
            i32 nn = (a < s0) + (s1 < d);
            if (n - 1 + nn > c->cap) { c->overflow = 1; return -1; }
            /* replace entry j by nn entries */
            if (nn == 0) {
                for (i32 m = j; m < n - 1; m++) { tg[2 * m] = tg[2 * m + 2]; tg[2 * m + 1] = tg[2 * m + 3]; }
            } else if (nn == 2) {
                for (i32 m = n - 1; m > j; m--) { tg[2 * m + 2] = tg[2 * m]; tg[2 * m + 3] = tg[2 * m + 1]; }
                tg[2 * j] = a; tg[2 * j + 1] = s0;
                tg[2 * j + 2] = s1; tg[2 * j + 3] = d;
            } else if (a < s0) {
                tg[2 * j] = a; tg[2 * j + 1] = s0;
            } else {
                tg[2 * j] = s1; tg[2 * j + 1] = d;
            }
            c->cnt[b] = n - 1 + nn;
        }
        col_max(c, b);
    }
    return 0;
}

/* ctx memory layout is caller-provided: hdr i32[8], cnt i32[max_pages*W], seg i32[max_pages*W*cap*2] */
i32 no_version(void) { return 4; }

/* Place islands [0, n_isl) in order. blobs: concatenated rotation blobs; offs[i*4 + r] = offset of island i rotation r.
 * rot_first[i] = 1 if island_w <= island_h (rot_order 0,2,1,3) else 0 (1,3,0,2). out_place[i*4..] = (n, x, y, rot).
 * Returns: -1 all placed; >= 0 index of the single-page failure; -2 page budget exceeded; -3 span capacity exceeded. */
i32 no_place(i32 W, i32 H, i32 cap, i32 max_pages, i32 *cnt, i32 *seg, i32 *mx, i32 *npages_io,
             i32 n_isl, const i32 *blobs, const i64 *offs, const i32 *rot_first, i32 only_one_page, i32 *out_place) {
    ctx_t c;
    c.W = W; c.H = H; c.cap = cap; c.max_pages = max_pages; c.npages = *npages_io; c.overflow = 0; c.cnt = cnt; c.seg = seg; c.mx = mx;
    static const i32 order_a[4] = {0, 2, 1, 3}, order_b[4] = {1, 3, 0, 2};
    for (i32 i = 0; i < n_isl; i++) {
        const i32 *ord = rot_first[i] ? order_a : order_b;
        i32 n = 0;
        for (;;) {
            if (n >= c.npages) {
                if (n >= max_pages) { *npages_io = c.npages; return -2; }
                page_init(&c, n); c.npages = n + 1;
            }
            i32 placed = 0;
            for (i32 ri = 0; ri < 4 && !placed; ri++) {
                const i32 *blob = blobs + offs[i * 4 + ord[ri]];
                i32 w = blob[0];
                for (i32 x = 0; x == 0 || x + w < W; x++) {
                    if (x + w > W) break;  /* unreachable for callers that pre-filter island_w <= tex_w */
                    i32 y = fit_at(&c, n, blob, x);
                    if (y >= 0) {
                        if (place_update(&c, n, blob, x, y) < 0) { *npages_io = c.npages; return -3; }
                        out_place[i * 4 + 0] = n; out_place[i * 4 + 1] = x; out_place[i * 4 + 2] = y; out_place[i * 4 + 3] = ord[ri];
                        placed = 1;
                        break;
                    }
                }
            }
            if (placed) break;
            n++;
            if (only_one_page) {
                out_place[i * 4 + 0] = n; out_place[i * 4 + 1] = 0; out_place[i * 4 + 2] = 0; out_place[i * 4 + 3] = ord[3];
                *npages_io = c.npages;
                return i;
            }
        }
    }
    *npages_io = c.npages;
    return -1;
}
