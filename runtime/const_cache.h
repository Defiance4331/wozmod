#ifndef WOZMOD_CONST_CACHE_H
#define WOZMOD_CONST_CACHE_H
#include <emmintrin.h>

/** Shadows Direct3D 9 shader constants, textures, sampler states, index buffer, and stream frequencies to elide
    redundant calls and coalesce per-draw constant uploads into contiguous spans. Invalidated on Reset, device change,
    and IDirect3DStateBlock9::Apply. */

enum {
    VS_CONST_SLOTS = 256,
    PS_CONST_SLOTS = 224,
    VS_CI_SLOTS = 16,
    TEX_CACHE_SLOTS = 17,
    SAMP_STAGES = 16,
    SAMP_TYPES = 14,
    SFREQ_SLOTS = 16
};

typedef long(__stdcall *set_const_f_fn)(void *, u32, const float *, u32);
typedef long(__stdcall *get_const_f_fn)(void *, u32, float *, u32);
typedef long(__stdcall *set_const_i_fn)(void *, u32, const int *, u32);
typedef long(__stdcall *set_texture_fn)(void *, u32, void *);
typedef long(__stdcall *set_sampler_fn)(void *, u32, u32, u32);
typedef long(__stdcall *set_sfreq_fn)(void *, u32, u32);
typedef long(__stdcall *set_ib_fn)(void *, void *);
typedef long(__stdcall *create_ib_fn)(void *, u32, u32, u32, u32, void **, void *);
typedef long(__stdcall *create_cube_fn)(void *, u32, u32, u32, u32, u32, void **, void *);
typedef long(__stdcall *create_vol_fn)(void *, u32, u32, u32, u32, u32, u32, u32, void **, void *);

static void *const_cache_device;
static set_const_f_fn const_cache_real_vs, const_cache_real_ps;
static get_const_f_fn const_cache_real_get_vs, const_cache_real_get_ps;
static set_const_i_fn const_cache_real_vsi;
static set_texture_fn const_cache_real_tex;
static set_sampler_fn const_cache_real_samp;
static set_sfreq_fn const_cache_real_sfreq;
static set_ib_fn const_cache_real_ib;
static create_ib_fn const_cache_real_create_ib;
static create_cube_fn const_cache_real_create_cube;
static create_vol_fn const_cache_real_create_vol;
static int const_cache_recording;
static volatile LONG const_cache_tex_spin;

static u32 vs_const_shadow[VS_CONST_SLOTS][4] __attribute__((aligned(16)));
static u8 vs_const_valid[VS_CONST_SLOTS];
static unsigned long long vs_const_dirty[4];
static u32 ps_const_shadow[PS_CONST_SLOTS][4] __attribute__((aligned(16)));
static u8 ps_const_valid[PS_CONST_SLOTS];
static unsigned long long ps_const_dirty[4];

static int vs_ci_shadow[VS_CI_SLOTS][4];
static u8 vs_ci_valid[VS_CI_SLOTS];

static void *tex_cache_shadow[TEX_CACHE_SLOTS];
static u8 tex_cache_valid[TEX_CACHE_SLOTS];

static u32 samp_cache_shadow[SAMP_STAGES][SAMP_TYPES];
static u8 samp_cache_valid[SAMP_STAGES][SAMP_TYPES];

static u32 sfreq_cache_shadow[SFREQ_SLOTS];
static u8 sfreq_cache_valid[SFREQ_SLOTS];

static void *ib_cache_shadow;
static u8 ib_cache_valid;

static inline void const_cache_tex_lock(void)
{
    while (InterlockedExchange(&const_cache_tex_spin, 1))
        YieldProcessor();
}
static inline void const_cache_tex_unlock(void)
{
    InterlockedExchange(&const_cache_tex_spin, 0);
}

static void const_cache_invalidate(void)
{
    memset(vs_const_valid, 0, sizeof vs_const_valid);
    memset(vs_const_dirty, 0, sizeof vs_const_dirty);
    memset(ps_const_valid, 0, sizeof ps_const_valid);
    memset(ps_const_dirty, 0, sizeof ps_const_dirty);
    memset(vs_ci_valid, 0, sizeof vs_ci_valid);
    const_cache_tex_lock();
    memset(tex_cache_valid, 0, sizeof tex_cache_valid);
    const_cache_tex_unlock();
    memset(samp_cache_valid, 0, sizeof samp_cache_valid);
    memset(sfreq_cache_valid, 0, sizeof sfreq_cache_valid);
    ib_cache_shadow = NULL;
    ib_cache_valid = 0;
}

static void const_cache_drop_tex(void *tex)
{
    if (!tex)
        return;
    const_cache_tex_lock();
    for (u32 i = 0; i < TEX_CACHE_SLOTS; i++)
        if (tex_cache_valid[i] && tex_cache_shadow[i] == tex)
            tex_cache_valid[i] = 0, tex_cache_shadow[i] = NULL;
    const_cache_tex_unlock();
}

static void const_cache_bind_device(void *d)
{
    const_cache_device = d;
    const_cache_real_vs = REAL(set_const_f_fn, d, DEVICE_SET_VERTEX_SHADER_CONSTANT_F);
    const_cache_real_get_vs = REAL(get_const_f_fn, d, 95);
    const_cache_real_ps = REAL(set_const_f_fn, d, DEVICE_SET_PIXEL_SHADER_CONSTANT_F);
    const_cache_real_get_ps = REAL(get_const_f_fn, d, 110);
    const_cache_real_vsi = REAL(set_const_i_fn, d, 96);
    const_cache_real_tex = REAL(set_texture_fn, d, DEVICE_SET_TEXTURE);
    const_cache_real_samp = REAL(set_sampler_fn, d, 69);
    const_cache_real_sfreq = REAL(set_sfreq_fn, d, 102);
    const_cache_real_ib = REAL(set_ib_fn, d, 104);
    const_cache_real_create_ib = REAL(create_ib_fn, d, 27);
    const_cache_real_create_cube = REAL(create_cube_fn, d, 24);
    const_cache_real_create_vol = REAL(create_vol_fn, d, 25);
    const_cache_invalidate();
}

static void const_cache_flush_bank(void *d, set_const_f_fn fn, u32 (*shadow)[4], unsigned long long dirty[4])
{
    if (!(dirty[0] | dirty[1] | dirty[2] | dirty[3]))
        return;
    for (u32 w = 0; w < 4; w++) {
        unsigned long long m = dirty[w];
        if (!m)
            continue;
        dirty[w] = 0;
        u32 base = w << 6;
        while (m) {
            u32 lo = (u32)__builtin_ctzll(m);
            unsigned long long shifted = m >> lo;
            unsigned long long inv = ~shifted;
            u32 len = inv ? (u32)__builtin_ctzll(inv) : (64u - lo);
            if (lo + len > 64u)
                len = 64u - lo;
            if (lo + len == 64u) {
                u32 total = len, nw = w;
                while (nw + 1 < 4 && (dirty[nw + 1] & 1ULL)) {
                    unsigned long long nxt = dirty[++nw];
                    unsigned long long inv2 = ~nxt;
                    u32 ext = inv2 ? (u32)__builtin_ctzll(inv2) : 64u;
                    total += ext;
                    if (ext == 64u) {
                        dirty[nw] = 0;
                        continue;
                    }
                    dirty[nw] = nxt & ~((1ULL << ext) - 1ULL);
                    break;
                }
                fn(d, base + lo, (const float *)shadow[base + lo], total);
                break;
            }
            fn(d, base + lo, (const float *)shadow[base + lo], len);
            m &= ~(((1ULL << len) - 1ULL) << lo);
        }
    }
}

static inline void const_cache_flush_constants(void *d)
{
    if (__builtin_expect(d != const_cache_device, 0))
        return;
    if (__builtin_expect((vs_const_dirty[0] | vs_const_dirty[1] | vs_const_dirty[2] | vs_const_dirty[3]) != 0, 1))
        const_cache_flush_bank(d, const_cache_real_vs, vs_const_shadow, vs_const_dirty);
    if (__builtin_expect((ps_const_dirty[0] | ps_const_dirty[1] | ps_const_dirty[2] | ps_const_dirty[3]) != 0, 1))
        const_cache_flush_bank(d, const_cache_real_ps, ps_const_shadow, ps_const_dirty);
}

__attribute__((target("sse2")))
static long set_const_f_cached(void *d, set_const_f_fn fn, u32 max_slots, u32 (*shadow)[4], u8 *valid,
                               unsigned long long dirty[4], u32 start, const float *data, u32 count)
{
    if (const_cache_recording || !data || !count || start >= max_slots || count > max_slots - start)
        return fn(d, start, data, count);
    const u32 (*src)[4] = (const u32 (*)[4])data;
    for (u32 i = 0; i < count; i++) {
        u32 slot = start + i;
        __m128i vb = _mm_loadu_si128((const __m128i *)src[i]);
        if (valid[slot]) {
            __m128i va = _mm_load_si128((const __m128i *)shadow[slot]);
            if (_mm_movemask_epi8(_mm_cmpeq_epi32(va, vb)) == 0xffff)
                continue;
        }
        _mm_store_si128((__m128i *)shadow[slot], vb);
        valid[slot] = 1;
        dirty[slot >> 6] |= 1ULL << (slot & 63u);
    }
    return 0;
}

static long __stdcall cached_set_vs_const_f(void *d, u32 start, const float *data, u32 count)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    return set_const_f_cached(d, const_cache_real_vs, VS_CONST_SLOTS, vs_const_shadow, vs_const_valid, vs_const_dirty,
                              start, data, count);
}

static long __stdcall cached_get_vs_const_f(void *d, u32 start, float *data, u32 count)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    if (data && count && start < VS_CONST_SLOTS && count <= VS_CONST_SLOTS - start) {
        u32 i = 0;
        while (i < count && vs_const_valid[start + i])
            i++;
        if (i == count) {
            memcpy(data, vs_const_shadow[start], count * 16u);
            return 0;
        }
    }
    const_cache_flush_constants(d);
    return const_cache_real_get_vs(d, start, data, count);
}

static long __stdcall cached_set_ps_const_f(void *d, u32 start, const float *data, u32 count)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    return set_const_f_cached(d, const_cache_real_ps, PS_CONST_SLOTS, ps_const_shadow, ps_const_valid, ps_const_dirty,
                              start, data, count);
}

static long __stdcall cached_get_ps_const_f(void *d, u32 start, float *data, u32 count)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    if (data && count && start < PS_CONST_SLOTS && count <= PS_CONST_SLOTS - start) {
        u32 i = 0;
        while (i < count && ps_const_valid[start + i])
            i++;
        if (i == count) {
            memcpy(data, ps_const_shadow[start], count * 16u);
            return 0;
        }
    }
    const_cache_flush_constants(d);
    return const_cache_real_get_ps(d, start, data, count);
}

static long __stdcall cached_set_vs_const_i(void *d, u32 start, const int *data, u32 count)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    if (const_cache_recording || !data || !count || start >= VS_CI_SLOTS || count > VS_CI_SLOTS - start)
        return const_cache_real_vsi(d, start, data, count);
    const int (*src)[4] = (const int (*)[4])data;
    u32 lo = 0, hi = count;
    while (lo < hi && vs_ci_valid[start + lo]
           && vs_ci_shadow[start + lo][0] == src[lo][0] && vs_ci_shadow[start + lo][1] == src[lo][1]
           && vs_ci_shadow[start + lo][2] == src[lo][2] && vs_ci_shadow[start + lo][3] == src[lo][3])
        lo++;
    while (hi > lo && vs_ci_valid[start + hi - 1]
           && vs_ci_shadow[start + hi - 1][0] == src[hi - 1][0] && vs_ci_shadow[start + hi - 1][1] == src[hi - 1][1]
           && vs_ci_shadow[start + hi - 1][2] == src[hi - 1][2] && vs_ci_shadow[start + hi - 1][3] == src[hi - 1][3])
        hi--;
    if (lo == hi)
        return 0;
    long res = const_cache_real_vsi(d, start + lo, (const int *)(src + lo), hi - lo);
    if (res >= 0) {
        for (u32 i = lo; i < hi; i++) {
            vs_ci_shadow[start + i][0] = src[i][0];
            vs_ci_shadow[start + i][1] = src[i][1];
            vs_ci_shadow[start + i][2] = src[i][2];
            vs_ci_shadow[start + i][3] = src[i][3];
            vs_ci_valid[start + i] = 1;
        }
    }
    return res;
}

static long __stdcall cached_set_texture(void *d, u32 stage, void *tex)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    u32 slot = stage < 16 ? stage : stage == 257 ? 16u : TEX_CACHE_SLOTS;
    if (const_cache_recording || slot >= TEX_CACHE_SLOTS)
        return const_cache_real_tex(d, stage, tex);
    const_cache_tex_lock();
    int hit = tex_cache_valid[slot] && tex_cache_shadow[slot] == tex;
    const_cache_tex_unlock();
    if (hit)
        return 0;
    long res = const_cache_real_tex(d, stage, tex);
    if (res >= 0) {
        const_cache_tex_lock();
        tex_cache_shadow[slot] = tex;
        tex_cache_valid[slot] = 1;
        const_cache_tex_unlock();
    }
    return res;
}

static long __stdcall cached_create_cube(void *d, u32 edge, u32 levels, u32 usage, u32 fmt, u32 pool, void **out,
                                         void *share)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    long res = const_cache_real_create_cube(d, edge, levels, usage, fmt, pool, out, share);
    if (res >= 0 && out && *out)
        const_cache_drop_tex(*out);
    return res;
}

static long __stdcall cached_create_vol(void *d, u32 w, u32 h, u32 depth, u32 levels, u32 usage, u32 fmt, u32 pool,
                                        void **out, void *share)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    long res = const_cache_real_create_vol(d, w, h, depth, levels, usage, fmt, pool, out, share);
    if (res >= 0 && out && *out)
        const_cache_drop_tex(*out);
    return res;
}

static long __stdcall cached_set_sampler_state(void *d, u32 stage, u32 type, u32 value)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    if (const_cache_recording || stage >= SAMP_STAGES || type >= SAMP_TYPES)
        return const_cache_real_samp(d, stage, type, value);
    if (samp_cache_valid[stage][type] && samp_cache_shadow[stage][type] == value)
        return 0;
    long res = const_cache_real_samp(d, stage, type, value);
    if (res >= 0) {
        samp_cache_shadow[stage][type] = value;
        samp_cache_valid[stage][type] = 1;
    }
    return res;
}

static long __stdcall cached_set_stream_freq(void *d, u32 stream, u32 freq)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    if (const_cache_recording || stream >= SFREQ_SLOTS)
        return const_cache_real_sfreq(d, stream, freq);
    if (sfreq_cache_valid[stream] && sfreq_cache_shadow[stream] == freq)
        return 0;
    long res = const_cache_real_sfreq(d, stream, freq);
    if (res >= 0) {
        sfreq_cache_shadow[stream] = freq;
        sfreq_cache_valid[stream] = 1;
    }
    return res;
}

static long __stdcall cached_create_ib(void *d, u32 len, u32 usage, u32 fmt, u32 pool, void **out, void *share)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    long res = const_cache_real_create_ib(d, len, usage, fmt, pool, out, share);
    if (res >= 0 && out && *out && ib_cache_valid && ib_cache_shadow == *out)
        ib_cache_valid = 0, ib_cache_shadow = NULL;
    return res;
}

static long __stdcall cached_set_indices(void *d, void *ib)
{
    if (__builtin_expect(d != const_cache_device, 0))
        const_cache_bind_device(d);
    if (const_cache_recording)
        return const_cache_real_ib(d, ib);
    if (ib_cache_valid && ib_cache_shadow == ib)
        return 0;
    long res = const_cache_real_ib(d, ib);
    if (res >= 0) {
        ib_cache_shadow = ib;
        ib_cache_valid = 1;
    }
    return res;
}

static void const_cache_hook_device(void *dev)
{
    stage_method(dev, 24, (void *)cached_create_cube);
    stage_method(dev, 25, (void *)cached_create_vol);
    stage_method(dev, 27, (void *)cached_create_ib);
    stage_method(dev, DEVICE_SET_TEXTURE, (void *)cached_set_texture);
    stage_method(dev, 69, (void *)cached_set_sampler_state);
    stage_method(dev, DEVICE_SET_VERTEX_SHADER_CONSTANT_F, (void *)cached_set_vs_const_f);
    stage_method(dev, 95, (void *)cached_get_vs_const_f);
    stage_method(dev, 96, (void *)cached_set_vs_const_i);
    stage_method(dev, 102, (void *)cached_set_stream_freq);
    stage_method(dev, 104, (void *)cached_set_indices);
    stage_method(dev, DEVICE_SET_PIXEL_SHADER_CONSTANT_F, (void *)cached_set_ps_const_f);
    stage_method(dev, 110, (void *)cached_get_ps_const_f);
}

#endif
