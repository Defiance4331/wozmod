#ifndef WOZMOD_RENDER_FAST_H
#define WOZMOD_RENDER_FAST_H

/** Lossless GPU/CPU pass cleanups for sky (0x515900) and bloom/glare (0x663960, 0x6679E0, 0x663530, 0x665DE0):
    disables depth reads on the ZFUNC=ALWAYS/ZWRITE=0 sky quad, unbinds the full-res depth surface during Z-off bloom,
    elides redundant per-frame clears and alpha blending on first-draw bloom passes, and caches CStar_Base::Render
    pow(0.95, exp) weights bit-exactly. */

static void *bloom_cleared_rts[16];
static unsigned bloom_cleared_count;
static void *bloom_saved_ds;

static void render_fast_reset(void)
{
    bloom_cleared_count = 0;
    if (bloom_saved_ds) {
        COM(bloom_saved_ds, UNKNOWN_RELEASE, 1)(bloom_saved_ds);
        bloom_saved_ds = NULL;
    }
}

static inline void renderer_set_rs_u8(u8 *r, u32 cache_off, u32 mirror_off, u32 rs, u8 value)
{
    if (r[cache_off] == value)
        return;
    if (*(u32 *)(r + 0x94))
        ((void(__thiscall *)(void *))0x607580)(r);
    r[cache_off] = value;
    if (mirror_off)
        r[mirror_off] = value;
    void *dev = *(void **)(r + 0xc8);
    COM(dev, 57, 3)(dev, rs, value);
}

/** Wraps 0x515380 inside sky pass 0x515900: disables ZENABLE around the ZFUNC=ALWAYS, ZWRITE=0 fullscreen quad. */
CALLED_BY_GAME static void __thiscall sky_draw_no_z(void *sky)
{
    u8 *r = *(u8 **)0x140d644;
    u8 was_z = r[0x19e];
    if (was_z)
        renderer_set_rs_u8(r, 0x19e, 0x514, 7, 0);
    ((void(__thiscall *)(void *))0x515380)(sky);
    if (was_z)
        renderer_set_rs_u8(r, 0x19e, 0x514, 7, 1);
}

/** Wraps 0x6628B0 at bloom start (0x6639A9): unbinds the full-res depth surface when stencil is off. */
CALLED_BY_GAME static void __thiscall bloom_begin_ds(void *self, u8 *r)
{
    void *dev = *(void **)(r + 0xc8);
    u32 stencil = 1;
    if (COM(dev, DEVICE_GET_RENDER_STATE, 3)(dev, 52, (u32)&stencil) >= 0 && !stencil) {
        void *ds = NULL;
        if (COM(dev, 40, 2)(dev, (u32)&ds) >= 0) {
            if (bloom_saved_ds)
                COM(bloom_saved_ds, UNKNOWN_RELEASE, 1)(bloom_saved_ds);
            bloom_saved_ds = ds;
            COM(dev, 39, 2)(dev, 0);
        }
    }
    ((void(__thiscall *)(void *, void *))0x6628b0)(self, r);
}

/** Wraps 0x662980 at bloom composite (0x663A31): restores the scene depth surface after the Z-off composite. */
CALLED_BY_GAME static void __thiscall bloom_end_ds(void *self, u8 *r, u32 b, u32 c, u32 d)
{
    ((void(__thiscall *)(void *, void *, u32, u32, u32))0x662980)(self, r, b, c, d);
    if (bloom_saved_ds) {
        void *dev = *(void **)(r + 0xc8);
        COM(dev, 39, 2)(dev, (u32)bloom_saved_ds);
        COM(bloom_saved_ds, UNKNOWN_RELEASE, 1)(bloom_saved_ds);
        bloom_saved_ds = NULL;
    }
}

static int bloom_rt_already_cleared(void *rt)
{
#ifdef WOZMOD_EARLY_Z_H
    static u32 seen_rt_gen;
    if (seen_rt_gen != ez_rt_gen)
        bloom_cleared_count = 0, seen_rt_gen = ez_rt_gen;
#endif
    for (unsigned i = 0; i < bloom_cleared_count; i++)
        if (bloom_cleared_rts[i] == rt)
            return 1;
    if (bloom_cleared_count < sizeof bloom_cleared_rts / sizeof *bloom_cleared_rts)
        bloom_cleared_rts[bloom_cleared_count++] = rt;
    return 0;
}

typedef u8(__thiscall *push_rt_fn)(void *, void **, void *, u32, u32, u32, u32, float, u32);

/** Replaces 0x6679E0 (CDX9PostEffectBloomStarBase::PushRTAndClear): clears each bloom RT once after Reset to keep its
    1px scissor border black, then skips per-frame clears and disables alpha blending for the first draw. */
CALLED_BY_GAME static u8 __thiscall bloom_push_rt(void *self, u8 *r, void *rt)
{
    (void)self;
    renderer_set_rs_u8(r, 0x19f, 0, 27, 0);
    void *top = *(void **)(r + 0x50);
    void *ds = top ? *(void **)((u8 *)top + 8) : NULL;
    u32 clear_flags = bloom_rt_already_cleared(rt) ? 0u : 0xfu;
    void *rt_arr[1] = {rt};
    ((push_rt_fn)0x60a2c0)(r, rt_arr, ds, 1, 1, clear_flags, 0, 1.f, 0);
    return 1;
}

/** Wraps 0x667610 at 0x66382C: re-enables additive blending for the second draw into bloom RT +0x78. */
CALLED_BY_GAME static void __thiscall bloom_quad_additive(void *quad, void *rect)
{
    renderer_set_rs_u8(*(u8 **)0x140d644, 0x19f, 0, 27, 1);
    ((void(__thiscall *)(void *, void *))0x667610)(quad, rect);
}

/** Wraps 0x60A2C0 at 0x66645E and 0x6664E6 in CStar_Base::Render: non-bordered first draws need neither clear nor blend. */
CALLED_BY_GAME static u8 __thiscall star_push_first(u8 *r, void **rt_arr, void *ds, u32 a, u32 b, u32 clear_flags,
                                                    u32 color, float z, u32 stencil)
{
    (void)clear_flags;
    renderer_set_rs_u8(r, 0x19f, 0, 27, 0);
    return ((push_rt_fn)0x60a2c0)(r, rt_arr, ds, a, b, 0, color, z, stencil);
}

/** Wraps 0x60A2C0 at 0x666491 in CStar_Base::Render: additive glare directions 1..3 re-enable blending. */
CALLED_BY_GAME static u8 __thiscall star_push_accum(u8 *r, void **rt_arr, void *ds, u32 a, u32 b, u32 clear_flags,
                                                    u32 color, float z, u32 stencil)
{
    renderer_set_rs_u8(r, 0x19f, 0, 27, 1);
    return ((push_rt_fn)0x60a2c0)(r, rt_arr, ds, a, b, clear_flags, color, z, stencil);
}

struct pow_entry {
    unsigned long long base, exp;
    double value;
};
static struct pow_entry star_pow_cache[32];
static unsigned star_pow_count, star_pow_cursor;

static double __cdecl star_cached_pow(double base, double exp)
{
    unsigned long long bb, eb;
    memcpy(&bb, &base, 8);
    memcpy(&eb, &exp, 8);
    for (unsigned i = 0; i < star_pow_count; i++)
        if (star_pow_cache[i].base == bb && star_pow_cache[i].exp == eb)
            return star_pow_cache[i].value;
    double res;
    u32 fn = 0x69e6b0;
    __asm__ volatile("fldl %1\n\tfldl %2\n\tcall *%3\n\tfstpl %0"
                     : "=m"(res)
                     : "m"(base), "m"(exp), "r"(fn)
                     : "eax", "ecx", "st", GAME_CALL_CLOBBERS);
    unsigned slot = star_pow_count < 32 ? star_pow_count++ : (star_pow_cursor++ & 31u);
    star_pow_cache[slot] = (struct pow_entry){bb, eb, res};
    return res;
}

/** Replaces the __CIpow call at 0x6662DF (st(1)=base, st(0)=exp -> st(0)=pow(base, exp), preserving all GPRs). */
__attribute__((naked)) static void star_cipow_stub(void)
{
    __asm__ volatile("push %%eax\n\t"
                     "push %%ecx\n\t"
                     "push %%edx\n\t"
                     "sub $16, %%esp\n\t"
                     "fstpl 8(%%esp)\n\t"
                     "fstpl 0(%%esp)\n\t"
                     "call %P0\n\t"
                     "add $16, %%esp\n\t"
                     "pop %%edx\n\t"
                     "pop %%ecx\n\t"
                     "pop %%eax\n\t"
                     "ret"
                     :
                     : "i"(star_cached_pow));
}

#endif
