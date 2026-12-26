#ifndef WOZMOD_TRUE_RATE_H
#define WOZMOD_TRUE_RATE_H

#ifndef TR_U8
typedef unsigned char tr_u8;
typedef unsigned int tr_u32;
#else
typedef u8 tr_u8;
typedef u32 tr_u32;
#endif

/** The battle's clock at rate ticks a second. A stock tick is 1/60 s: tick60 is 1 on the ticks that complete one,
    step is the share of one a tick covers, n (nf) how many the call being made covers, once whether a stock call
    would fall in it, and lod its length in ticks. frame60 is 1 when the pass, or a skipped frame's stand-in,
    completes one. frame_dt is the game time in seconds a drawn frame covers: its ticks, or a frame's own length on a
    screen that runs none. limit is the most presents a second. */
struct tr_clock {
    tr_u32 rate;
    tr_u32 phase;
    tr_u32 tick60;
    tr_u32 ticks;
    float step;
    double step_d;
    tr_u32 periods;
    tr_u32 ring[8];
    tr_u32 n, once;
    float nf, lod;
    double fphase;
    tr_u32 frame60, owed;
    tr_u32 limit;
    tr_u32 frame_ticks;
    float frame_dt;
};

static void tr_set_rate(struct tr_clock *c, tr_u32 rate)
{
    tr_u32 i;
    c->rate = rate < 60 ? 60 : rate;
    c->phase = 0;
    c->tick60 = 1;
    c->ticks = 0;
    c->periods = 0;
    for (i = 0; i < 8; i++)
        c->ring[i] = 0;
    c->n = c->once = 1;
    c->nf = c->lod = 1.0f;
    c->fphase = 0;
    c->frame60 = 1;
    c->owed = 0;
    c->frame_ticks = 0;
    c->frame_dt = 1.0f / c->rate;
    c->limit = c->rate;
    c->step_d = 60.0 / c->rate;
    c->step = (float)c->step_d;
}

/** Earliest submission on the limiter's clock. Reserve the final eighth of the period for Present and the
    game's remaining wait. A stale stamp or a frame already past that point needs no wait. */
static inline long long tr_submit_at(unsigned rate, int smooth, int vsync, long long hz, long long waited, long long ready)
{
    if (!smooth || vsync || rate < 240 || waited <= 0 || waited > ready)
        return ready;
    long long due = waited + hz * 7 / (8 * rate);
    return due > ready ? due : ready;
}

static void tr_tick(struct tr_clock *c)
{
    c->phase += 60;
    c->tick60 = c->phase >= c->rate;
    if (c->tick60)
        c->phase -= c->rate, c->periods++;
    c->ticks++;
    c->ring[c->ticks & 7] = c->periods;
    c->n = c->once = c->tick60;
    c->nf = (float)c->n;
    c->frame_ticks++;
    c->frame_dt = (float)c->frame_ticks / c->rate;
}

/** Starts the next frame's time. Call once a present. */
static void tr_present(struct tr_clock *c)
{
    c->frame_ticks = 0;
    c->frame_dt = 1.0f / c->rate;
}

/** Call in a pass of a running battle that has no tick: its frame repeats the last one, and covers no time. */
static void tr_repeat(struct tr_clock *c)
{
    c->frame_dt = 0.0f;
}

/** Call instead of tr_present above 60 Hz, with the real seconds since the previous present. It sets frame60 for the
    pass, and leaves the further 1/60 s periods it covers to tr_skipped. */
static void tr_frame(struct tr_clock *c, double seconds)
{
    int n;
    tr_present(c);
    c->fphase += seconds * 60;
    n = (int)c->fphase;
    c->fphase -= n;
    c->frame60 = n > 0;
    c->owed = n > 0 ? (tr_u32)n - 1 : 0;
}

/** Call for each frame the catch-up skips: frame60 is then 1 while the pass still owes a period. */
static void tr_skipped(struct tr_clock *c)
{
    c->frame60 = c->owed > 0;
    c->owed -= c->frame60;
}

/** Sets n, nf, once and lod for a call that covers the last k ticks (1 <= k <= 7). */
static void tr_window(struct tr_clock *c, tr_u32 k)
{
    c->lod = (float)k;
    tr_u32 before = c->ticks >= k ? c->ring[(c->ticks - k) & 7] : 0;
    c->n = c->periods - before;
    c->once = c->periods / k - before / k;
    c->nf = (float)c->n;
}

/** How a stock constant x changes for a tick of s = 60 / rate stock ticks: a step (SCALE), a factor applied a tick
    (POW), an easing share (EASE), a count of ticks (INVERSE), and the step of a speed that decays by x a stock tick
    (DECAY_SUM). */
enum { TR_SCALE = 1,
       TR_POW = 2,
       TR_EASE = 3,
       TR_INVERSE = 4,
       TR_DECAY_SUM = 5 };

static double tr_pow(double x, double y)
{
    double l = 0, t, term, sum;
    int k, n = 0;
    if (x <= 0)
        return 0;
    while (x > 1.5)
        x /= 2.718281828459045, n++;
    while (x < 0.5)
        x *= 2.718281828459045, n--;
    t = (x - 1) / (x + 1);
    for (k = 1, term = t; k < 200; k += 2, term *= t * t)
        l += term / k;
    l = 2 * l + n;
    t = y * l;
    for (k = 1, term = 1, sum = 1; k < 200 && (term > 1e-18 || term < -1e-18); k++)
        term *= t / k, sum += term;
    return sum;
}

static double tr_transform(int kind, double x, double s)
{
    switch (kind) {
    case TR_SCALE:
        return x * s;
    case TR_POW:
        return x < 0 ? -tr_pow(-x, s) : tr_pow(x, s);
    case TR_EASE:
        return 1 - tr_pow(1 - x, s);
    case TR_INVERSE:
        return x / s;
    case TR_DECAY_SUM:
        return x == 1 ? 1 : (1 - tr_pow(x, s)) / ((1 - x) * s);
    }
    return x;
}

#define TR_TOUCH_OBJECTS 512  /* a stock contact set has 0x40 bytes a slot (0x4C2A30) */

/** When each slot (players 1 and 2 on foot, then on horse) last touched each stage object. The caller adds one to
    clock each tick. The last entry is for every object without an index (0xFFFF, 0x4CD3B4). */
struct tr_touch {
    tr_u32 clock;
    tr_u32 last[4][TR_TOUCH_OBJECTS + 1];
};

static void tr_touch_clear(struct tr_touch *t)
{
    tr_u32 i, k;
    t->clock = 0;
    for (i = 0; i < 4; i++)
        for (k = 0; k <= TR_TOUCH_OBJECTS; k++)
            t->last[i][k] = 0;
}

/** The least ticks from one contact to the next that can hit, ceil(rate / 60) + 1: stock wants one tick between them
    without contact (0x4C2A30), so this wants at least 1/60 s without. */
static inline tr_u32 tr_touch_gap(tr_u32 rate)
{
    return (rate + 119) / 60;
}

/** Records slot's contact with object i at rate ticks a second. Returns 1 when it comes too soon after the last for
    a hit. */
static tr_u32 tr_touch(struct tr_touch *t, tr_u32 rate, tr_u32 slot, tr_u32 i)
{
    tr_u32 *last = &t->last[slot & 3][i < TR_TOUCH_OBJECTS ? i : TR_TOUCH_OBJECTS];
    tr_u32 now = t->clock + 1, recent = *last && now - *last < tr_touch_gap(rate);
    *last = now;
    return recent;
}

/** Press edges by player. Each refresh of the pads replaces the last one's (0x5ADE90), so a pass that runs no tick
    keeps its own, and the next tick has them in due. */
struct tr_press {
    tr_u32 kept[2];
    tr_u32 due[2];
};

static void tr_press_clear(struct tr_press *p)
{
    p->kept[0] = p->kept[1] = p->due[0] = p->due[1] = 0;
}

/** Call on a pass that runs no tick, with its refresh's press edges for players 1 and 2. */
static void tr_press_keep(struct tr_press *p, tr_u32 press0, tr_u32 press1)
{
    p->kept[0] |= press0, p->kept[1] |= press1;
}

/** Call as a tick starts. The tick's readers then take due beside the refresh's own edges. */
static void tr_press_tick(struct tr_press *p)
{
    p->due[0] = p->kept[0], p->due[1] = p->kept[1];
    p->kept[0] = p->kept[1] = 0;
}

/** Catalogue code is a stream of records: TR_BYTES n, then n bytes to copy; TR_ABS k, the 4-byte address of symbol
    k; TR_REL va, a rel32 to the absolute va; TR_END. */
enum { TR_END = 0, TR_BYTES = 1, TR_ABS = 2, TR_REL = 3 };
/** The symbols catalogue code can name, each a variable. These hold a cdecl function pointer: TOUCH (slot, object
    index; returns 1 for a contact too recent to hit), TOUCH_RESET, PRESS_KEEP (a pass ran no tick), CHARACTER (float
    lod) and FRAME (1 before a skipped frame's stand-ins, 0 after). */
enum { TR_SYM_STEP, TR_SYM_TICK60, TR_SYM_STEP_D, TR_SYM_N, TR_SYM_ONCE, TR_SYM_NF, TR_SYM_CHARACTER,
       TR_SYM_RATE, TR_SYM_FRAME60, TR_SYM_LOD, TR_SYM_FRAME, TR_SYM_LIMIT, TR_SYM_FRAME_DT, TR_SYM_TOUCH,
       TR_SYM_TOUCH_RESET, TR_SYM_TOUCH_CLOCK, TR_SYM_PRESS_KEEP, TR_SYM_PRESS_DUE, TR_SYM_SLOT };

static tr_u32 tr_get32(const tr_u8 *p)
{
    return p[0] | p[1] << 8 | p[2] << 16 | (tr_u32)p[3] << 24;
}

static void tr_put32(tr_u8 *p, tr_u32 v)
{
    p[0] = (tr_u8)v, p[1] = (tr_u8)(v >> 8), p[2] = (tr_u8)(v >> 16), p[3] = (tr_u8)(v >> 24);
}

/** Writes code's records at out, to run at address at. sym[k] is the address of symbol k. Returns the bytes written,
    or 0 for a bad record. */
static tr_u32 tr_emit(tr_u8 *out, tr_u32 at, const tr_u8 *code, const tr_u32 *sym, tr_u32 syms)
{
    tr_u32 n = 0, i, len;
    for (;;) {
        switch (*code++) {
        case TR_END:
            return n;
        case TR_BYTES:
            len = *code++;
            for (i = 0; i < len; i++)
                out[n++] = *code++;
            break;
        case TR_ABS:
            if (*code >= syms)
                return 0;
            tr_put32(out + n, sym[*code++]);
            n += 4;
            break;
        case TR_REL:
            tr_put32(out + n, tr_get32(code) - (at + n + 4));
            code += 4, n += 4;
            break;
        default:
            return 0;
        }
    }
}

/** The length of a gate's test of its symbol. Its code starts there. */
#define TR_GATE_TEST_BYTES 13

/** Writes a gate at out, to run at address at: code while symbol cond is not 0, alt while it is, then a jump to
    back. Returns its length, or 0 for a bad record. */
static tr_u32 tr_gate(tr_u8 *out, tr_u32 at, tr_u32 cond, const tr_u8 *code, const tr_u8 *alt, tr_u32 back,
                      const tr_u32 *sym, tr_u32 syms)
{
    tr_u32 n = 0, k, m;
    if (cond >= syms)
        return 0;
    out[n++] = 0x80, out[n++] = 0x3D;
    tr_put32(out + n, sym[cond]), n += 4;
    out[n++] = 0x00;
    out[n++] = 0x0F, out[n++] = 0x84;
    k = n = TR_GATE_TEST_BYTES;
    if (!(m = tr_emit(out + n, at + n, code, sym, syms)) && *code != TR_END)
        return 0;
    n += m;
    out[n++] = 0xE9, tr_put32(out + n, back - (at + n + 4)), n += 4;
    tr_put32(out + k - 4, n - k);
    if (!(m = tr_emit(out + n, at + n, alt, sym, syms)) && *alt != TR_END)
        return 0;
    n += m;
    out[n++] = 0xE9, tr_put32(out + n, back - (at + n + 4)), n += 4;
    return n;
}

/** Writes a patch at out, to run at address at: code, then a jump to back. Returns its length, or 0 for a bad
    record. */
static tr_u32 tr_patch(tr_u8 *out, tr_u32 at, const tr_u8 *code, tr_u32 back, const tr_u32 *sym, tr_u32 syms)
{
    tr_u32 n = tr_emit(out, at, code, sym, syms);
    if (!n && *code != TR_END)
        return 0;
    out[n++] = 0xE9, tr_put32(out + n, back - (at + n + 4)), n += 4;
    return n;
}
#endif
