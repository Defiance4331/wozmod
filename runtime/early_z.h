#ifndef WOZMOD_EARLY_Z_H
#define WOZMOD_EARLY_Z_H

/** Exact lossless Early-Z, no-blend, and 0x5BF600 Pass-2 draw elimination. Proves oC0.a == 1.0f for every pixel from:
    1. FNV-1a 32-bit hash of the bound pixel shader (verified against LINKDATA1.BIN LHSK4110 packs 0..35).
    2. Bound texture 0 opacity scanned once on UnlockRect (DXT1/DXT3/DXT5/A8R8G8B8/A8B8G8R8/A1R5G5B5/A4R4G4B4) or
       alpha-less D3DFORMAT (R5G6B5/X8R8G8B8/G16R16/R32F).
    3. Bound vertex declaration + stream 0 VB COLOR0.a == 0xFF scan on Unlock (or ground Layer 0 emission proof).
    4. Tracked PS/VS constant registers (cDiff.w >= 1.0f and vSAMap.y + vSAMap.z >= 1.0f). */

enum {
    EZ_TEX_CAP = 4096,
    EZ_VB_CAP = 4096,
    EZ_PS_CAP = 256,
    EZ_VS_CAP = 256,
    EZ_DECL_CAP = 256,
    EZ_LOCK_CAP = 16,
    EZ_RS_MAX = 210
};

enum { EZ_TEX_UNKNOWN = 0, EZ_TEX_OPAQUE = 1, EZ_TEX_ALPHA = 2 };
enum { EZ_PS_UNKNOWN = 0, EZ_PS_SAFE = 1 };

struct ez_tex {
    void *tex;
    u32 fmt, mip_opaque, mip_seen;
    u16 w, h;
    u8 levels, auto_mip, state;
};

struct ez_tex_lock {
    void *tex;
    u8 *bits;
    int pitch;
    u32 level;
    u8 full;
};

struct ez_vb {
    void *vb;
    u32 size;
    u8 mask;
};

struct ez_vb_lock {
    void *vb;
    u8 *bits;
    u32 size;
    u8 full;
};

struct ez_ps {
    void *ps;
    void *nokill_ps;
    u8 rule, needs_tex0, needs_v0, vspmap, shadow_kill;
    signed char vsamap_reg, cdiff_reg, lmtrans_reg;
};

struct ez_vs {
    void *vs;
    short cdiff_reg;
    u8 known;
};

struct ez_decl {
    void *decl;
    u16 color0_off;
    u8 has_color0, color0_stream, color0_d3dcolor;
};

static struct ez_tex ez_tex_tab[EZ_TEX_CAP];
static struct ez_tex_lock ez_tex_locks[EZ_LOCK_CAP];
static struct ez_vb ez_vb_tab[EZ_VB_CAP];
static struct ez_vb_lock ez_vb_locks[EZ_LOCK_CAP];
static struct ez_ps ez_ps_tab[EZ_PS_CAP];
static struct ez_vs ez_vs_tab[EZ_VS_CAP];
static struct ez_decl ez_decl_tab[EZ_DECL_CAP];

typedef u32(__stdcall *ez_release_fn)(void *);
typedef long(__stdcall *ez_tex_lock_fn)(void *, u32, void *, const void *, u32);
typedef long(__stdcall *ez_tex_unlock_fn)(void *, u32);
typedef long(__stdcall *ez_tex_surf_fn)(void *, u32, void **);
typedef long(__stdcall *ez_vb_lock_fn)(void *, u32, u32, void **, u32);
typedef long(__stdcall *ez_vb_unlock_fn)(void *);
typedef long(__stdcall *ez_create_tex_fn)(void *, u32, u32, u32, u32, u32, u32, void **, void *);
typedef long(__stdcall *ez_create_vb_fn)(void *, u32, u32, u32, u32, void **, void *);
typedef long(__stdcall *ez_update_tex_fn)(void *, void *, void *);
typedef long(__stdcall *ez_set_rs_fn)(void *, u32, u32);
typedef long(__stdcall *ez_get_rs_fn)(void *, u32, u32 *);
typedef long(__stdcall *ez_create_obj_fn)(void *, const void *, void **);
typedef long(__stdcall *ez_set_obj_fn)(void *, void *);
typedef long(__stdcall *ez_get_obj_fn)(void *, void **);
typedef long(__stdcall *ez_set_stream_fn)(void *, u32, void *, u32, u32);
typedef long(__stdcall *ez_set_fvf_fn)(void *, u32);
typedef long(__stdcall *ez_clear_fn)(void *, u32, const void *, u32, u32, float, u32);
typedef long(__stdcall *ez_dp_fn)(void *, u32, u32, u32);
typedef long(__stdcall *ez_dpup_fn)(void *, u32, u32, const void *, u32);
typedef long(__stdcall *ez_dipup_fn)(void *, u32, u32, u32, u32, const void *, u32, const void *, u32);
typedef long(__stdcall *ez_create_sb_fn)(void *, u32, void **);
typedef long(__stdcall *ez_begin_sb_fn)(void *);
typedef long(__stdcall *ez_end_sb_fn)(void *, void **);
typedef long(__stdcall *ez_sb_op_fn)(void *);

struct ez_stream_slot {
    void *vb;
    u32 off, stride;
    u8 valid;
};

static volatile LONG ez_tex_spin;
static void *ez_dev;
static ez_set_rs_fn ez_real_rs;
static ez_get_rs_fn ez_real_get_rs;
static ez_set_stream_fn ez_real_stream;
static ez_set_obj_fn ez_real_vdecl, ez_real_vs, ez_real_ps;
static ez_get_obj_fn ez_real_get_ps;
static ez_set_fvf_fn ez_real_fvf;
static ez_clear_fn ez_real_clear;
static ez_dp_fn ez_real_dp;
static ez_dpup_fn ez_real_dpup;
static ez_dipup_fn ez_real_dipup;
static ez_create_sb_fn ez_real_create_sb;
static ez_begin_sb_fn ez_real_begin_sb;
static ez_end_sb_fn ez_real_end_sb;
static u32 ez_rt_gen;
static struct ez_ps *ez_cur_ps_e;
static struct ez_vs *ez_cur_vs_e;
static struct ez_decl *ez_cur_decl_e;
static struct ez_vb *ez_cur_vb0_e;
static void *ez_cur_ps, *ez_hw_ps, *ez_cur_vs, *ez_cur_decl, *ez_cur_vb0;
static u8 ez_cur_ps_valid, ez_hw_ps_valid, ez_cur_vs_valid, ez_cur_decl_valid;
static struct ez_stream_slot ez_streams[16];
static u32 ez_cur_stride0;
static u32 ez_rs_log[EZ_RS_MAX], ez_rs_hw[EZ_RS_MAX];
static u8 ez_rs_log_valid[EZ_RS_MAX], ez_rs_hw_valid[EZ_RS_MAX];
static unsigned long long ez_rs_dirty[4];
static int ez_in_distant;
static int ez_ground_opaque;
static u32 ez_stat_skip2, ez_stat_earlyz, ez_stat_total;

static inline void ez_spin_lock(volatile LONG *l)
{
    while (InterlockedExchange(l, 1))
        YieldProcessor();
}
static inline void ez_spin_unlock(volatile LONG *l)
{
    InterlockedExchange(l, 0);
}

static inline u32 ez_ptr_hash(const void *p, u32 mask)
{
    u32 v = (u32)p;
    v = (v ^ (v >> 16)) * 0x45d9f3bu;
    return (v ^ (v >> 16)) & mask;
}

static void ez_invalidate_device_state(void)
{
    memset(ez_rs_log_valid, 0, sizeof ez_rs_log_valid);
    memset(ez_rs_hw_valid, 0, sizeof ez_rs_hw_valid);
    memset(ez_rs_dirty, 0, sizeof ez_rs_dirty);
    memset(ez_streams, 0, sizeof ez_streams);
    ez_cur_ps = ez_hw_ps = ez_cur_vs = ez_cur_decl = ez_cur_vb0 = NULL;
    ez_cur_ps_valid = ez_hw_ps_valid = ez_cur_vs_valid = ez_cur_decl_valid = 0;
    ez_cur_ps_e = NULL, ez_cur_vs_e = NULL, ez_cur_decl_e = NULL, ez_cur_vb0_e = NULL;
    ez_cur_stride0 = 0;
}

static struct ez_tex *ez_tex_find(void *tex)
{
    if (!tex)
        return NULL;
    u32 idx = ez_ptr_hash(tex, EZ_TEX_CAP - 1);
    for (u32 n = 0; n < EZ_TEX_CAP; n++) {
        struct ez_tex *e = ez_tex_tab + ((idx + n) & (EZ_TEX_CAP - 1));
        if (e->tex == tex)
            return e;
        if (!e->tex)
            return NULL;
    }
    return NULL;
}

static struct ez_tex *ez_tex_insert(void *tex)
{
    u32 idx = ez_ptr_hash(tex, EZ_TEX_CAP - 1);
    struct ez_tex *tomb = NULL;
    for (u32 n = 0; n < EZ_TEX_CAP; n++) {
        struct ez_tex *e = ez_tex_tab + ((idx + n) & (EZ_TEX_CAP - 1));
        if (e->tex == tex)
            return e;
        if (e->tex == (void *)1 && !tomb)
            tomb = e;
        if (!e->tex)
            return tomb ? tomb : e;
    }
    return tomb;
}

static struct ez_vb *ez_vb_find(void *vb)
{
    if (!vb)
        return NULL;
    u32 idx = ez_ptr_hash(vb, EZ_VB_CAP - 1);
    for (u32 n = 0; n < EZ_VB_CAP; n++) {
        struct ez_vb *e = ez_vb_tab + ((idx + n) & (EZ_VB_CAP - 1));
        if (e->vb == vb)
            return e;
        if (!e->vb)
            return NULL;
    }
    return NULL;
}

static struct ez_vb *ez_vb_insert(void *vb)
{
    u32 idx = ez_ptr_hash(vb, EZ_VB_CAP - 1);
    struct ez_vb *tomb = NULL;
    for (u32 n = 0; n < EZ_VB_CAP; n++) {
        struct ez_vb *e = ez_vb_tab + ((idx + n) & (EZ_VB_CAP - 1));
        if (e->vb == vb)
            return e;
        if (e->vb == (void *)1 && !tomb)
            tomb = e;
        if (!e->vb)
            return tomb ? tomb : e;
    }
    return tomb;
}

static struct ez_ps *ez_ps_find(void *ps)
{
    if (!ps)
        return NULL;
    u32 idx = ez_ptr_hash(ps, EZ_PS_CAP - 1);
    for (u32 n = 0; n < EZ_PS_CAP; n++) {
        struct ez_ps *e = ez_ps_tab + ((idx + n) & (EZ_PS_CAP - 1));
        if (e->ps == ps)
            return e;
        if (!e->ps)
            return NULL;
    }
    return NULL;
}

static struct ez_ps *ez_ps_insert(void *ps)
{
    u32 idx = ez_ptr_hash(ps, EZ_PS_CAP - 1);
    struct ez_ps *tomb = NULL;
    for (u32 n = 0; n < EZ_PS_CAP; n++) {
        struct ez_ps *e = ez_ps_tab + ((idx + n) & (EZ_PS_CAP - 1));
        if (e->ps == ps)
            return e;
        if (e->ps == (void *)1 && !tomb)
            tomb = e;
        if (!e->ps)
            return tomb ? tomb : e;
    }
    return tomb;
}

static struct ez_vs *ez_vs_find(void *vs)
{
    if (!vs)
        return NULL;
    u32 idx = ez_ptr_hash(vs, EZ_VS_CAP - 1);
    for (u32 n = 0; n < EZ_VS_CAP; n++) {
        struct ez_vs *e = ez_vs_tab + ((idx + n) & (EZ_VS_CAP - 1));
        if (e->vs == vs)
            return e;
        if (!e->vs)
            return NULL;
    }
    return NULL;
}

static struct ez_vs *ez_vs_insert(void *vs)
{
    u32 idx = ez_ptr_hash(vs, EZ_VS_CAP - 1);
    struct ez_vs *tomb = NULL;
    for (u32 n = 0; n < EZ_VS_CAP; n++) {
        struct ez_vs *e = ez_vs_tab + ((idx + n) & (EZ_VS_CAP - 1));
        if (e->vs == vs)
            return e;
        if (e->vs == (void *)1 && !tomb)
            tomb = e;
        if (!e->vs)
            return tomb ? tomb : e;
    }
    return tomb;
}

static struct ez_decl *ez_decl_find(void *decl)
{
    if (!decl)
        return NULL;
    u32 idx = ez_ptr_hash(decl, EZ_DECL_CAP - 1);
    for (u32 n = 0; n < EZ_DECL_CAP; n++) {
        struct ez_decl *e = ez_decl_tab + ((idx + n) & (EZ_DECL_CAP - 1));
        if (e->decl == decl)
            return e;
        if (!e->decl)
            return NULL;
    }
    return NULL;
}

static struct ez_decl *ez_decl_insert(void *decl)
{
    u32 idx = ez_ptr_hash(decl, EZ_DECL_CAP - 1);
    struct ez_decl *tomb = NULL;
    for (u32 n = 0; n < EZ_DECL_CAP; n++) {
        struct ez_decl *e = ez_decl_tab + ((idx + n) & (EZ_DECL_CAP - 1));
        if (e->decl == decl)
            return e;
        if (e->decl == (void *)1 && !tomb)
            tomb = e;
        if (!e->decl)
            return tomb ? tomb : e;
    }
    return tomb;
}

/** Exact alpha == 255 scan for a single mip level of a D3D9 texture. Early-exits on the first non-opaque texel. */
static int ez_mip_is_opaque(u32 fmt, const u8 *bits, int pitch, u32 w, u32 h)
{
    if (!bits || !w || !h || pitch < 0)
        return 0;
    if (fmt == 0x31545844u) {
        u32 bw = (w + 3u) >> 2, bh = (h + 3u) >> 2;
        for (u32 y = 0; y < bh; y++) {
            const u8 *p = bits + y * pitch;
            for (u32 x = 0; x < bw; x++, p += 8) {
                u16 c0 = *(const u16 *)p, c1 = *(const u16 *)(p + 2);
                if (c0 <= c1) {
                    u32 idx = *(const u32 *)(p + 4);
                    if (((idx & (idx >> 1)) & 0x55555555u) != 0)
                        return 0;
                }
            }
        }
        return 1;
    }
    if (fmt == 0x33545844u) {
        u32 bw = (w + 3u) >> 2, bh = (h + 3u) >> 2;
        for (u32 y = 0; y < bh; y++) {
            const u8 *p = bits + y * pitch;
            for (u32 x = 0; x < bw; x++, p += 16)
                if (*(const u32 *)p != 0xffffffffu || *(const u32 *)(p + 4) != 0xffffffffu)
                    return 0;
        }
        return 1;
    }
    if (fmt == 0x35545844u) {
        u32 bw = (w + 3u) >> 2, bh = (h + 3u) >> 2;
        for (u32 y = 0; y < bh; y++) {
            const u8 *p = bits + y * pitch;
            for (u32 x = 0; x < bw; x++, p += 16) {
                u8 a0 = p[0], a1 = p[1];
                unsigned long long idx = (unsigned long long)*(const u32 *)(p + 2)
                                         | ((unsigned long long)*(const u16 *)(p + 6) << 32);
                if (a0 == 255 && a1 == 255) {
                    for (int k = 0; k < 16; k++, idx >>= 3)
                        if ((idx & 7u) == 6u)
                            return 0;
                    continue;
                }
                u8 lut[8];
                lut[0] = a0, lut[1] = a1;
                if (a0 > a1) {
                    for (int k = 1; k <= 6; k++)
                        lut[k + 1] = (u8)(((7 - k) * a0 + k * a1) / 7);
                } else {
                    for (int k = 1; k <= 4; k++)
                        lut[k + 1] = (u8)(((5 - k) * a0 + k * a1) / 5);
                    lut[6] = 0, lut[7] = 255;
                }
                for (int k = 0; k < 16; k++, idx >>= 3)
                    if (lut[idx & 7u] != 255)
                        return 0;
            }
        }
        return 1;
    }
    if (fmt == 21u || fmt == 32u) {
        for (u32 y = 0; y < h; y++) {
            const u32 *p = (const u32 *)(bits + y * pitch);
            for (u32 x = 0; x < w; x++)
                if ((p[x] & 0xff000000u) != 0xff000000u)
                    return 0;
        }
        return 1;
    }
    if (fmt == 25u) {
        for (u32 y = 0; y < h; y++) {
            const u16 *p = (const u16 *)(bits + y * pitch);
            for (u32 x = 0; x < w; x++)
                if (!(p[x] & 0x8000u))
                    return 0;
        }
        return 1;
    }
    if (fmt == 26u) {
        for (u32 y = 0; y < h; y++) {
            const u16 *p = (const u16 *)(bits + y * pitch);
            for (u32 x = 0; x < w; x++)
                if ((p[x] & 0xf000u) != 0xf000u)
                    return 0;
        }
        return 1;
    }
    return 0;
}

static u8 ez_scan_vb_color0(const u8 *bits, u32 size)
{
    static const u8 strides[5] = {36, 44, 48, 52, 108};
    static const u8 alpha_offs[5] = {27, 35, 39, 43, 35};
    if (!bits || !size || size > 4u * 1024u * 1024u)
        return 0;
    u8 mask = 0;
    for (int k = 0; k < 5; k++) {
        u32 st = strides[k], off = alpha_offs[k];
        if (size % st != 0)
            continue;
        int ok = 1;
        for (u32 p = off; p < size; p += st)
            if (bits[p] != 0xff) {
                ok = 0;
                break;
            }
        if (ok)
            mask |= (u8)(1u << k);
    }
    return mask;
}

/** Hashes a D3D9 shader token stream (version token through 0x0000FFFF inclusive, skipping comment payloads). */
static u32 ez_hash_shader(const u32 *tokens, u32 *out_dwords)
{
    u32 h = 0x811c9dc5u, i = 0;
    for (; i < 4096; i++) {
        u32 tok = tokens[i];
        u32 span = (i > 0 && (tok & 0xffffu) == 0xfffeu) ? (1u + ((tok >> 16) & 0x7fffu)) : 1u;
        if (i + span > 4096)
            return 0;
        const u8 *b = (const u8 *)(tokens + i);
        for (u32 j = 0; j < span * 4u; j++) {
            h ^= b[j];
            h *= 0x01000193u;
        }
        if (span > 1) {
            i += span - 1;
            continue;
        }
        if (i > 0 && tok == 0x0000ffffu) {
            *out_dwords = i + 1;
            return h;
        }
    }
    return 0;
}

/** Extracts cDiff's float4 register index from a vertex shader's CTAB comment, or -1 if absent. Returns 1 if CTAB ok. */
static int ez_vs_ctab_cdiff(const u32 *tokens, u32 dwords, short *out_reg)
{
    *out_reg = -1;
    for (u32 i = 1; i < dwords; i++) {
        u32 tok = tokens[i];
        if ((tok & 0xffffu) != 0xfffeu)
            continue;
        u32 cnt = (tok >> 16) & 0x7fffu;
        if (cnt >= 8 && i + 1 + cnt <= dwords && tokens[i + 1] == 0x42415443u) {
            const u8 *ct = (const u8 *)(tokens + i + 2);
            u32 cbytes = (cnt - 1u) * 4u;
            u32 nconst = *(const u32 *)(ct + 12);
            u32 info_off = *(const u32 *)(ct + 16);
            if (nconst > cbytes / 20u || info_off > cbytes - nconst * 20u)
                return 0;
            for (u32 c = 0; c < nconst; c++) {
                const u8 *ci = ct + info_off + c * 20u;
                u32 name_off = *(const u32 *)ci;
                u16 reg_set = *(const u16 *)(ci + 4);
                u16 reg_idx = *(const u16 *)(ci + 6);
                if (cbytes >= 6u && name_off <= cbytes - 6u && memcmp(ct + name_off, "cDiff", 6) == 0) {
                    if (reg_set != 2 || reg_idx >= VS_CONST_SLOTS)
                        return 0;
                    *out_reg = (short)reg_idx;
                }
            }
            return 1;
        }
        i += cnt;
    }
    return 0;
}

static void ez_classify_ps(u32 hash, struct ez_ps *e)
{
    e->nokill_ps = NULL;
    e->rule = EZ_PS_UNKNOWN;
    e->needs_tex0 = e->needs_v0 = e->vspmap = e->shadow_kill = 0;
    e->vsamap_reg = e->cdiff_reg = e->lmtrans_reg = -1;
    switch (hash) {
    case 0xe0c86fd2u:
    case 0x0fff8651u:
        e->shadow_kill = 1;
        return;
    case 0x98cef61du:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 1, e->needs_v0 = 1, e->vsamap_reg = 10, e->cdiff_reg = 7;
        return;
    case 0x972287d7u:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 1, e->needs_v0 = 0, e->cdiff_reg = 13;
        return;
    case 0xfd82ee1bu:
    case 0xfd20600eu:
    case 0x1c60130cu:
    case 0x3c983daeu:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 1, e->needs_v0 = 1, e->vsamap_reg = 0;
        return;
    case 0x797c32aeu:
    case 0x6e49f830u:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 1, e->needs_v0 = 1, e->vsamap_reg = 0, e->lmtrans_reg = 3;
        return;
    case 0x06f7ef8fu:
    case 0xe7db2261u:
    case 0xdb9ad84fu:
    case 0xca600a2au:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 1, e->needs_v0 = 1, e->vsamap_reg = 0, e->lmtrans_reg = 1;
        return;
    case 0x72b5e056u:
    case 0xca1a9b21u:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 1, e->needs_v0 = 1, e->vspmap = 1, e->vsamap_reg = 0, e->lmtrans_reg = 3;
        return;
    case 0x6c490addu:
    case 0x3143f10fu:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 1, e->needs_v0 = 1, e->vspmap = 1, e->vsamap_reg = 0, e->lmtrans_reg = 1;
        return;
    case 0xbdc958dcu:
    case 0xbbfab670u:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 0, e->needs_v0 = 0, e->lmtrans_reg = 2;
        return;
    case 0x97d8424au:
    case 0xa7c3d373u:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 0, e->needs_v0 = 0, e->lmtrans_reg = 0;
        return;
    case 0xa754906fu:
    case 0x31bdec1cu:
    case 0x5f40bf61u:
    case 0x6ae4f0c1u:
    case 0xf3cf4923u:
    case 0x21fee29eu:
    case 0xd4cf4409u:
    case 0x9d30e952u:
    case 0x8cf17e42u:
    case 0xbee5bca5u:
    case 0x46a1a150u:
    case 0xa0a8ddbcu:
    case 0xeec5a97cu:
    case 0xd44ea4b4u:
    case 0x0e237398u:
    case 0x134188acu:
    case 0x48c42e93u:
    case 0x07fc32e5u:
    case 0xe107c257u:
    case 0x44311869u:
    case 0x9c50a7d4u:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 1, e->needs_v0 = 1;
        return;
    case 0xfd399642u:
    case 0x69d53b9au:
    case 0x4c7813f6u:
    case 0x58c92cc3u:
        e->rule = EZ_PS_SAFE, e->needs_tex0 = 0, e->needs_v0 = 1;
        return;
    }
}

static u32 __stdcall ez_tex_release(void *tex)
{
    u32 rc = REAL(ez_release_fn, tex, 2)(tex);
    if (rc == 0) {
        const_cache_drop_tex(tex);
        ez_spin_lock(&ez_tex_spin);
        struct ez_tex *e = ez_tex_find(tex);
        if (e)
            e->tex = (void *)1;
        for (int i = 0; i < EZ_LOCK_CAP; i++)
            if (ez_tex_locks[i].tex == tex)
                ez_tex_locks[i].tex = NULL;
        ez_spin_unlock(&ez_tex_spin);
    }
    return rc;
}

static long __stdcall ez_tex_get_surface(void *tex, u32 level, void **surf)
{
    long res = REAL(ez_tex_surf_fn, tex, 18)(tex, level, surf);
    if (res >= 0) {
        ez_spin_lock(&ez_tex_spin);
        struct ez_tex *e = ez_tex_find(tex);
        if (e)
            e->state = EZ_TEX_ALPHA;
        ez_spin_unlock(&ez_tex_spin);
    }
    return res;
}

static long __stdcall ez_tex_lock(void *tex, u32 level, void *locked, const void *rect, u32 flags)
{
    long res = REAL(ez_tex_lock_fn, tex, 19)(tex, level, locked, rect, flags);
    if (res >= 0 && !(flags & 0x10u)) {
        ez_spin_lock(&ez_tex_spin);
        struct ez_tex *e = ez_tex_find(tex);
        if (e) {
            e->state = EZ_TEX_UNKNOWN;
            if (level < 32)
                e->mip_opaque &= ~(1u << level);
            for (int i = 0; i < EZ_LOCK_CAP; i++)
                if (!ez_tex_locks[i].tex || (ez_tex_locks[i].tex == tex && ez_tex_locks[i].level == level)) {
                    const u32 *lr = (const u32 *)locked;
                    ez_tex_locks[i] = (struct ez_tex_lock){tex, (u8 *)lr[1], (int)lr[0], level, rect == NULL};
                    break;
                }
        }
        ez_spin_unlock(&ez_tex_spin);
    }
    return res;
}

static long __stdcall ez_tex_unlock(void *tex, u32 level)
{
    struct ez_tex_lock lk = {0};
    u32 fmt = 0, mw = 0, mh = 0;
    int do_scan = 0;
    ez_spin_lock(&ez_tex_spin);
    struct ez_tex *e = ez_tex_find(tex);
    for (int i = 0; i < EZ_LOCK_CAP; i++)
        if (ez_tex_locks[i].tex == tex && ez_tex_locks[i].level == level) {
            lk = ez_tex_locks[i];
            ez_tex_locks[i].tex = NULL;
            break;
        }
    if (e && lk.tex && lk.full && level < 32 && e->state != EZ_TEX_ALPHA) {
        fmt = e->fmt;
        mw = e->w >> level;
        mh = e->h >> level;
        if (!mw) mw = 1;
        if (!mh) mh = 1;
        do_scan = 1;
    }
    ez_spin_unlock(&ez_tex_spin);

    int opaque = do_scan ? ez_mip_is_opaque(fmt, lk.bits, lk.pitch, mw, mh) : -1;
    if (opaque >= 0) {
        ez_spin_lock(&ez_tex_spin);
        e = ez_tex_find(tex);
        if (e && e->state != EZ_TEX_ALPHA) {
            e->mip_seen |= 1u << level;
            if (opaque) {
                e->mip_opaque |= 1u << level;
                u32 need = e->auto_mip ? 1u : (e->levels >= 32 ? ~0u : (1u << e->levels) - 1u);
                if ((e->mip_opaque & need) == need)
                    e->state = EZ_TEX_OPAQUE;
            } else {
                e->state = EZ_TEX_ALPHA;
            }
        }
        ez_spin_unlock(&ez_tex_spin);
    }
    return REAL(ez_tex_unlock_fn, tex, 20)(tex, level);
}

static void ez_drop_vb_from_streams(void *vb)
{
    for (int i = 0; i < 16; i++)
        if (ez_streams[i].valid && ez_streams[i].vb == vb)
            ez_streams[i].valid = 0, ez_streams[i].vb = NULL;
    if (ez_cur_vb0 == vb)
        ez_cur_vb0 = NULL, ez_cur_vb0_e = NULL;
}

static u32 __stdcall ez_vb_release(void *vb)
{
    u32 rc = REAL(ez_release_fn, vb, 2)(vb);
    if (rc == 0) {
        struct ez_vb *e = ez_vb_find(vb);
        if (e)
            e->vb = (void *)1;
        for (int i = 0; i < EZ_LOCK_CAP; i++)
            if (ez_vb_locks[i].vb == vb)
                ez_vb_locks[i].vb = NULL;
        ez_drop_vb_from_streams(vb);
    }
    return rc;
}

static long __stdcall ez_vb_lock(void *vb, u32 off, u32 size, void **data, u32 flags)
{
    long res = REAL(ez_vb_lock_fn, vb, 11)(vb, off, size, data, flags);
    if (res >= 0 && !(flags & 0x10u)) {
        struct ez_vb *e = ez_vb_find(vb);
        if (e) {
            e->mask = 0;
            u32 len = size ? size : e->size;
            for (int i = 0; i < EZ_LOCK_CAP; i++)
                if (!ez_vb_locks[i].vb || ez_vb_locks[i].vb == vb) {
                    ez_vb_locks[i] = (struct ez_vb_lock){vb, (u8 *)*data, len, off == 0 && len == e->size};
                    break;
                }
        }
    }
    return res;
}

static long __stdcall ez_vb_unlock(void *vb)
{
    struct ez_vb_lock lk = {0};
    for (int i = 0; i < EZ_LOCK_CAP; i++)
        if (ez_vb_locks[i].vb == vb) {
            lk = ez_vb_locks[i];
            ez_vb_locks[i].vb = NULL;
            break;
        }
    if (lk.vb && lk.full) {
        struct ez_vb *e = ez_vb_find(vb);
        if (e)
            e->mask = ez_scan_vb_color0(lk.bits, lk.size);
    }
    return REAL(ez_vb_unlock_fn, vb, 12)(vb);
}

static u32 __stdcall ez_ps_release(void *ps)
{
    u32 rc = REAL(ez_release_fn, ps, 2)(ps);
    if (rc == 0) {
        struct ez_ps *e = ez_ps_find(ps);
        void *nk = NULL;
        if (e) {
            nk = e->nokill_ps;
            e->nokill_ps = NULL;
            e->ps = (void *)1;
        }
        if (ez_cur_ps == ps)
            ez_cur_ps = NULL, ez_cur_ps_valid = 0, ez_cur_ps_e = NULL;
        if (ez_hw_ps == ps || (nk && ez_hw_ps == nk))
            ez_hw_ps = NULL, ez_hw_ps_valid = 0;
        if (nk)
            REAL(ez_release_fn, nk, 2)(nk);
    }
    return rc;
}

static u32 __stdcall ez_vs_release(void *vs)
{
    u32 rc = REAL(ez_release_fn, vs, 2)(vs);
    if (rc == 0) {
        struct ez_vs *e = ez_vs_find(vs);
        if (e)
            e->vs = (void *)1;
        if (ez_cur_vs == vs)
            ez_cur_vs = NULL, ez_cur_vs_valid = 0, ez_cur_vs_e = NULL;
    }
    return rc;
}

static u32 __stdcall ez_decl_release(void *decl)
{
    u32 rc = REAL(ez_release_fn, decl, 2)(decl);
    if (rc == 0) {
        struct ez_decl *e = ez_decl_find(decl);
        if (e)
            e->decl = (void *)1;
        if (ez_cur_decl == decl)
            ez_cur_decl = NULL, ez_cur_decl_valid = 0, ez_cur_decl_e = NULL;
    }
    return rc;
}

static long __stdcall ez_create_texture(void *d, u32 w, u32 h, u32 levels, u32 usage, u32 fmt, u32 pool, void **out,
                                        void *share)
{
#ifdef ENRT_LOG
    if (usage & 3)
        note_value(usage & 1 ? "display: render target texture" : "display: depth texture", w << 16 | h);
#endif
    long res = REAL(ez_create_tex_fn, d, DEVICE_CREATE_TEXTURE)(d, w, h, levels, usage, fmt, pool, out, share);
    if (res >= 0 && out && *out) {
        const_cache_drop_tex(*out);
        if (usage & 1u)
            ez_rt_gen++;
        if (!(usage & 0x201u)) {
            u32 real_levels = levels;
            if (!real_levels) {
                u32 m = w > h ? w : h;
                real_levels = 1;
                while (m > 1)
                    m >>= 1, real_levels++;
            }
            int always_opaque = (fmt == 22u || fmt == 23u || fmt == 34u || fmt == 114u);
            ez_spin_lock(&ez_tex_spin);
            struct ez_tex *e = ez_tex_insert(*out);
            if (e)
                *e = (struct ez_tex){*out, fmt, 0, 0, (u16)w, (u16)h, (u8)(real_levels > 31 ? 31 : real_levels),
                                     (u8)((usage & 0x400u) != 0),
                                     (u8)(always_opaque ? EZ_TEX_OPAQUE : EZ_TEX_UNKNOWN)};
            ez_spin_unlock(&ez_tex_spin);
            methods_begin(&hooks, *out);
            stage_method(*out, 2, (void *)ez_tex_release);
            stage_method(*out, 18, (void *)ez_tex_get_surface);
            stage_method(*out, 19, (void *)ez_tex_lock);
            stage_method(*out, 20, (void *)ez_tex_unlock);
            graphics_end();
        }
    }
    return res;
}

static long __stdcall ez_update_texture(void *d, void *src, void *dst)
{
    long res = REAL(ez_update_tex_fn, d, DEVICE_UPDATE_TEXTURE)(d, src, dst);
    if (res >= 0) {
        ez_spin_lock(&ez_tex_spin);
        struct ez_tex *es = ez_tex_find(src), *ed = ez_tex_find(dst);
        if (ed)
            ed->state = (es && es->state == EZ_TEX_OPAQUE) ? EZ_TEX_OPAQUE : EZ_TEX_ALPHA;
        ez_spin_unlock(&ez_tex_spin);
    }
    return res;
}

static long __stdcall ez_create_vb(void *d, u32 len, u32 usage, u32 fvf, u32 pool, void **out, void *share)
{
    long res = REAL(ez_create_vb_fn, d, DEVICE_CREATE_VERTEX_BUFFER)(d, len, usage, fvf, pool, out, share);
    if (res >= 0 && out && *out) {
        ez_drop_vb_from_streams(*out);
        if (!(usage & 0x200u)) {
            struct ez_vb *e = ez_vb_insert(*out);
            if (e)
                *e = (struct ez_vb){*out, len, 0};
            methods_begin(&hooks, *out);
            stage_method(*out, 2, (void *)ez_vb_release);
            stage_method(*out, 11, (void *)ez_vb_lock);
            stage_method(*out, 12, (void *)ez_vb_unlock);
            graphics_end();
        }
    }
    return res;
}

static long __stdcall ez_create_vdecl(void *d, const void *elems, void **out)
{
    long res = REAL(ez_create_obj_fn, d, 86)(d, elems, out);
    if (res >= 0 && out && *out) {
        if (ez_cur_decl == *out)
            ez_cur_decl_valid = 0, ez_cur_decl = NULL, ez_cur_decl_e = NULL;
        if (elems) {
            struct ez_decl info = {*out, 0, 0, 0, 0};
            const u8 *p = (const u8 *)elems;
            for (int i = 0; i < 64; i++, p += 8) {
                u16 stream = *(const u16 *)p;
                if (stream == 0xff)
                    break;
                if (p[6] == 10 && p[7] == 0) {
                    info.has_color0 = 1;
                    info.color0_stream = (u8)stream;
                    info.color0_off = *(const u16 *)(p + 2);
                    info.color0_d3dcolor = (u8)(p[4] == 4);
                    break;
                }
            }
            struct ez_decl *e = ez_decl_insert(*out);
            if (e)
                *e = info;
            hook_slot(*out, 2, (void *)ez_decl_release);
        }
    }
    return res;
}

static long __stdcall ez_set_vdecl(void *d, void *decl)
{
    if (__builtin_expect(d != ez_dev, 0))
        return REAL(ez_set_obj_fn, d, 87)(d, decl);
    if (!const_cache_recording && ez_cur_decl_valid && ez_cur_decl == decl)
        return 0;
    long res = ez_real_vdecl(d, decl);
    if (res >= 0 && !const_cache_recording)
        ez_cur_decl = decl, ez_cur_decl_valid = 1, ez_cur_decl_e = ez_decl_find(decl);
    return res;
}

static long __stdcall ez_set_fvf(void *d, u32 fvf)
{
    if (__builtin_expect(d != ez_dev, 0))
        return REAL(ez_set_fvf_fn, d, 89)(d, fvf);
    long res = ez_real_fvf(d, fvf);
    if (res >= 0 && !const_cache_recording)
        ez_cur_decl_valid = 0, ez_cur_decl = NULL, ez_cur_decl_e = NULL;
    return res;
}

static long __stdcall ez_create_vs(void *d, const void *func, void **out)
{
    long res = REAL(ez_create_obj_fn, d, 91)(d, func, out);
    if (res >= 0 && out && *out) {
        if (ez_cur_vs == *out)
            ez_cur_vs_valid = 0, ez_cur_vs = NULL, ez_cur_vs_e = NULL;
        if (func) {
            u32 dwords = 0;
            u32 h = ez_hash_shader((const u32 *)func, &dwords);
            short cdiff_reg = -1;
            int ok = h && ez_vs_ctab_cdiff((const u32 *)func, dwords, &cdiff_reg);
            struct ez_vs *e = ez_vs_insert(*out);
            if (e)
                *e = (struct ez_vs){*out, cdiff_reg, (u8)ok};
            hook_slot(*out, 2, (void *)ez_vs_release);
        }
    }
    return res;
}

static long __stdcall ez_set_vs(void *d, void *vs)
{
    if (__builtin_expect(d != ez_dev, 0))
        return REAL(ez_set_obj_fn, d, 92)(d, vs);
    if (!const_cache_recording && ez_cur_vs_valid && ez_cur_vs == vs)
        return 0;
    long res = ez_real_vs(d, vs);
    if (res >= 0 && !const_cache_recording)
        ez_cur_vs = vs, ez_cur_vs_valid = 1, ez_cur_vs_e = ez_vs_find(vs);
    return res;
}

/** Copies a D3D9 shader token stream omitting texkill (0x0041) instructions. Returns new dword count, or 0. */
static u32 ez_strip_texkill(const u32 *src, u32 dwords, u32 *dst, u32 cap)
{
    if (!dwords || dwords > cap)
        return 0;
    u32 out = 0, stripped = 0;
    dst[out++] = src[0];
    for (u32 i = 1; i < dwords;) {
        u32 tok = src[i];
        u32 op = tok & 0xffffu;
        if (op == 0xfffeu) {
            u32 span = 1u + ((tok >> 16) & 0x7fffu);
            if (i + span > dwords || out + span > cap)
                return 0;
            memcpy(dst + out, src + i, span * 4u);
            out += span, i += span;
            continue;
        }
        if (op == 0xffffu) {
            if (out >= cap)
                return 0;
            dst[out++] = tok;
            return stripped ? out : 0;
        }
        u32 span = 1u + ((tok >> 24) & 0xfu);
        if (i + span > dwords)
            return 0;
        if (op == 0x0041u) {
            stripped++;
            i += span;
            continue;
        }
        if (out + span > cap)
            return 0;
        memcpy(dst + out, src + i, span * 4u);
        out += span, i += span;
    }
    return 0;
}

static long __stdcall ez_create_ps(void *d, const void *func, void **out)
{
    long res = REAL(ez_create_obj_fn, d, 106)(d, func, out);
    if (res >= 0 && out && *out) {
        if (ez_cur_ps == *out)
            ez_cur_ps_valid = 0, ez_cur_ps = NULL, ez_cur_ps_e = NULL;
        if (ez_hw_ps == *out)
            ez_hw_ps_valid = 0, ez_hw_ps = NULL;
        if (func) {
            u32 dwords = 0;
            u32 h = ez_hash_shader((const u32 *)func, &dwords);
            struct ez_ps *e = ez_ps_insert(*out);
            if (e) {
                e->ps = *out;
                ez_classify_ps(h, e);
                if (e->shadow_kill && dwords <= 256u) {
                    u32 stripped[256];
                    if (ez_strip_texkill((const u32 *)func, dwords, stripped, 256u)) {
                        void *nk = NULL;
                        if (REAL(ez_create_obj_fn, d, 106)(d, stripped, &nk) >= 0 && nk)
                            e->nokill_ps = nk;
                    }
                }
            }
            hook_slot(*out, 2, (void *)ez_ps_release);
        }
    }
    return res;
}

static void ez_flush_ps(void *d, void *want)
{
    if (ez_hw_ps_valid && ez_hw_ps == want)
        return;
    ez_set_obj_fn fn = __builtin_expect(d == ez_dev, 1) ? ez_real_ps : REAL(ez_set_obj_fn, d, 107);
    if (fn(d, want) >= 0)
        ez_hw_ps = want, ez_hw_ps_valid = 1;
}

static long __stdcall ez_set_ps(void *d, void *ps)
{
    if (__builtin_expect(d != ez_dev, 0))
        return REAL(ez_set_obj_fn, d, 107)(d, ps);
    if (const_cache_recording)
        return ez_real_ps(d, ps);
    if (ez_cur_ps_valid && ez_cur_ps == ps)
        return 0;
    ez_cur_ps = ps, ez_cur_ps_valid = 1, ez_cur_ps_e = ez_ps_find(ps);
    return 0;
}

static long __stdcall ez_get_ps(void *d, void **out)
{
    if (__builtin_expect(d != ez_dev, 0))
        return REAL(ez_get_obj_fn, d, 108)(d, out);
    if (out && ez_cur_ps_valid) {
        *out = ez_cur_ps;
        if (ez_cur_ps)
            ((u32(__stdcall *)(void *))(*(void ***)ez_cur_ps)[1])(ez_cur_ps);
        return 0;
    }
    return ez_real_get_ps(d, out);
}

static long __stdcall ez_set_stream(void *d, u32 stream, void *vb, u32 off, u32 stride)
{
    if (__builtin_expect(d != ez_dev, 0))
        return REAL(ez_set_stream_fn, d, 100)(d, stream, vb, off, stride);
    if (!const_cache_recording && stream < 16u && ez_streams[stream].valid && ez_streams[stream].vb == vb
        && ez_streams[stream].off == off && ez_streams[stream].stride == stride)
        return 0;
    long res = ez_real_stream(d, stream, vb, off, stride);
    if (res >= 0 && !const_cache_recording && stream < 16u) {
        ez_streams[stream] = (struct ez_stream_slot){vb, off, stride, 1};
        if (stream == 0)
            ez_cur_vb0 = vb, ez_cur_vb0_e = ez_vb_find(vb), ez_cur_stride0 = stride;
    }
    return res;
}

static long __stdcall ez_set_rs(void *d, u32 state, u32 value)
{
    if (__builtin_expect(d != ez_dev, 0))
        return REAL(ez_set_rs_fn, d, 57)(d, state, value);
    if (const_cache_recording || state >= EZ_RS_MAX)
        return ez_real_rs(d, state, value);
    if (ez_rs_log_valid[state] && ez_rs_log[state] == value)
        return 0;
    ez_rs_log[state] = value;
    ez_rs_log_valid[state] = 1;
    if (ez_rs_hw_valid[state] && ez_rs_hw[state] == value)
        ez_rs_dirty[state >> 6] &= ~(1ULL << (state & 63u));
    else
        ez_rs_dirty[state >> 6] |= 1ULL << (state & 63u);
    return 0;
}

static long __stdcall ez_get_rs(void *d, u32 state, u32 *out)
{
    if (__builtin_expect(d != ez_dev, 0))
        return REAL(ez_get_rs_fn, d, 58)(d, state, out);
    if (out && state < EZ_RS_MAX && ez_rs_log_valid[state]) {
        *out = ez_rs_log[state];
        return 0;
    }
    return ez_real_get_rs(d, state, out);
}

static void ez_flush_rs(void *d, int drop_at, int drop_ab)
{
    if (__builtin_expect(d != ez_dev, 0))
        return;
    ez_set_rs_fn set_rs = ez_real_rs;
    if (ez_rs_dirty[0] | ez_rs_dirty[1] | ez_rs_dirty[2] | ez_rs_dirty[3]) {
        for (u32 w = 0; w < 4; w++) {
            unsigned long long m = ez_rs_dirty[w];
            if (!m)
                continue;
            ez_rs_dirty[w] = 0;
            u32 base = w << 6;
            while (m) {
                u32 bit = (u32)__builtin_ctzll(m);
                m &= m - 1ULL;
                u32 st = base + bit;
                if (st == 15u || st == 27u)
                    continue;
                u32 v = ez_rs_log[st];
                if (!ez_rs_hw_valid[st] || ez_rs_hw[st] != v) {
                    if (set_rs(d, st, v) >= 0)
                        ez_rs_hw[st] = v, ez_rs_hw_valid[st] = 1;
                }
            }
        }
    }
    if (drop_at || ez_rs_log_valid[15]) {
        u32 want15 = drop_at ? 0u : ez_rs_log[15];
        if (!ez_rs_hw_valid[15] || ez_rs_hw[15] != want15) {
            if (set_rs(d, 15u, want15) >= 0)
                ez_rs_hw[15] = want15, ez_rs_hw_valid[15] = 1;
        }
    }
    if (drop_ab || ez_rs_log_valid[27]) {
        u32 want27 = drop_ab ? 0u : ez_rs_log[27];
        if (!ez_rs_hw_valid[27] || ez_rs_hw[27] != want27) {
            if (set_rs(d, 27u, want27) >= 0)
                ez_rs_hw[27] = want27, ez_rs_hw_valid[27] = 1;
        }
    }
    if (ez_cur_ps_valid && (!ez_cur_ps_e || !ez_cur_ps_e->nokill_ps))
        ez_flush_ps(d, ez_cur_ps);
}

static inline float ez_u32_to_float(u32 bits)
{
    float f;
    memcpy(&f, &bits, 4);
    return f;
}

static int ez_vb_color0_opaque(void)
{
    if (ez_ground_opaque)
        return 1;
    struct ez_decl *decl = ez_cur_decl_e;
    if (!decl)
        return 0;
    if (!decl->has_color0)
        return 1;
    if (decl->color0_stream != 0 || !decl->color0_d3dcolor)
        return 0;
    struct ez_vb *vb = ez_cur_vb0_e;
    if (!vb || !vb->mask)
        return 0;
    static const u8 strides[5] = {36, 44, 48, 52, 108};
    static const u8 offs[5] = {24, 32, 36, 40, 32};
    for (int k = 0; k < 5; k++)
        if (ez_cur_stride0 == strides[k] && decl->color0_off == offs[k])
            return (vb->mask >> k) & 1;
    return 0;
}

static int ez_tex_is_opaque_locked(u32 stage)
{
    const_cache_tex_lock();
    void *tex = tex_cache_valid[stage] ? tex_cache_shadow[stage] : NULL;
    const_cache_tex_unlock();
    if (!tex)
        return 0;
    ez_spin_lock(&ez_tex_spin);
    struct ez_tex *t = ez_tex_find(tex);
    int ok = t && t->state == EZ_TEX_OPAQUE;
    ez_spin_unlock(&ez_tex_spin);
    return ok;
}

/** Returns 1 iff every pixel of the current draw is mathematically proven to output oC0.a == 1.0f. */
static int ez_prove_opaque_alpha(void)
{
    struct ez_ps *ps = ez_cur_ps_e;
    if (!ps || ps->rule != EZ_PS_SAFE)
        return 0;
    if (ps->lmtrans_reg >= 0) {
        u32 r = (u32)ps->lmtrans_reg;
        if (!ps_const_valid[r])
            return 0;
        if (ez_u32_to_float(ps_const_shadow[r][1]) != 0.f || !(ez_u32_to_float(ps_const_shadow[r][0]) >= 1.f))
            return 0;
    }
    int need_tex0 = ps->needs_tex0;
    if (ps->vsamap_reg >= 0) {
        u32 r = (u32)ps->vsamap_reg;
        if (!ps_const_valid[r])
            return 0;
        float sc = ez_u32_to_float(ps_const_shadow[r][ps->vspmap ? 2 : 1]);
        float bi = ez_u32_to_float(ps_const_shadow[r][ps->vspmap ? 1 : 2]);
        if (sc == 0.f && bi >= 1.f)
            need_tex0 = 0;
        else if (!(sc + bi >= 1.f))
            return 0;
    }
    if (need_tex0 && !ez_tex_is_opaque_locked(0))
        return 0;
    if (ps->cdiff_reg >= 0) {
        u32 r = (u32)ps->cdiff_reg;
        if (!ps_const_valid[r] || !(ez_u32_to_float(ps_const_shadow[r][3]) >= 1.f))
            return 0;
    }
    if (ps->needs_v0) {
        struct ez_vs *vs = ez_cur_vs_e;
        if (!vs || !vs->known)
            return 0;
        if (vs->cdiff_reg >= 0) {
            u32 r = (u32)vs->cdiff_reg;
            if (!vs_const_valid[r] || !(ez_u32_to_float(vs_const_shadow[r][3]) >= 1.f))
                return 0;
        }
        if (!ez_vb_color0_opaque())
            return 0;
    }
    return 1;
}

/** Returns 1 iff shadow-caster texkill (0xe0c86fd2 / 0x0fff8651) is proven never to discard any pixel. */
static int ez_prove_shadow_nokill(void)
{
    if (!ps_const_valid[0])
        return 0;
    float stages = ez_u32_to_float(ps_const_shadow[0][0]);
    if (!(stages == stages))
        return 0;
    if (stages <= 0.f)
        return 1;
    if (!ps_const_valid[1] || !ps_const_valid[2])
        return 0;
    float a = ez_u32_to_float(ps_const_shadow[1][1]) + ez_u32_to_float(ps_const_shadow[1][2]);
    float ref = ez_u32_to_float(ps_const_shadow[2][3]);
    if (!(ref <= 1.f && a >= ref))
        return 0;
    if (!ez_tex_is_opaque_locked(0))
        return 0;
    if (!(stages <= 1.f) && !ez_tex_is_opaque_locked(1))
        return 0;
    return 1;
}

typedef long(__stdcall *ez_dip_fn)(void *, u32, int, u32, u32, u32, u32);

static long ez_draw_indexed(void *d, ez_dip_fn real_dip, u32 type, int base, u32 first, u32 count, u32 start, u32 prim)
{
    if (__builtin_expect(d != ez_dev, 0))
        return real_dip(d, type, base, first, count, start, prim);
    if (ez_in_distant) {
        ez_flush_rs(d, 0, 0);
        if (ez_cur_ps_valid)
            ez_flush_ps(d, ez_cur_ps);
        const_cache_flush_constants(d);
        return real_dip(d, type, base, first, count, start, prim);
    }
    int at_on = ez_rs_log_valid[15] && ez_rs_log[15] != 0;
    int ab_on = ez_rs_log_valid[27] && ez_rs_log[27] != 0;
    int drop_at = 0, drop_ab = 0;
    if (at_on && ez_rs_log_valid[25] && ez_rs_log[25] == 8u)
        drop_at = 1;
    if ((at_on && !drop_at) || ab_on) {
        ez_stat_total++;
        if (ez_prove_opaque_alpha()) {
            if (at_on && ez_rs_log_valid[25] && ez_rs_log_valid[24] && ez_rs_log[25] == 4u && ez_rs_log[24] < 255u) {
                ez_stat_skip2++;
                return 0;
            }
            if (at_on && !drop_at && ez_rs_log_valid[25] && ez_rs_log_valid[24]
                && ((ez_rs_log[25] == 5u && ez_rs_log[24] < 255u) || (ez_rs_log[25] == 7u && ez_rs_log[24] <= 255u)))
                drop_at = 1;
            if (ab_on && ez_rs_log_valid[19] && ez_rs_log_valid[20] && ez_rs_log[19] == 5u && ez_rs_log[20] == 6u
                && (!ez_rs_log_valid[171] || ez_rs_log[171] == 1u) && (!ez_rs_log_valid[206] || ez_rs_log[206] == 0u))
                drop_ab = 1;
        }
    }
    if (drop_at || drop_ab)
        ez_stat_earlyz++;
    ez_flush_rs(d, drop_at, drop_ab);
    if (ez_cur_ps_valid && ez_cur_ps_e && ez_cur_ps_e->nokill_ps)
        ez_flush_ps(d, ez_prove_shadow_nokill() ? ez_cur_ps_e->nokill_ps : ez_cur_ps);
    const_cache_flush_constants(d);
    return real_dip(d, type, base, first, count, start, prim);
}

static long __stdcall ez_clear(void *d, u32 count, const void *rects, u32 flags, u32 color, float z, u32 stencil)
{
    if (!const_cache_recording)
        ez_flush_rs(d, 0, 0);
    ez_clear_fn fn = __builtin_expect(d == ez_dev, 1) ? ez_real_clear : REAL(ez_clear_fn, d, 43);
    return fn(d, count, rects, flags, color, z, stencil);
}

static long __stdcall ez_draw_primitive(void *d, u32 type, u32 start, u32 prim)
{
    if (!const_cache_recording) {
        ez_flush_rs(d, 0, 0);
        if (ez_cur_ps_valid)
            ez_flush_ps(d, ez_cur_ps);
        const_cache_flush_constants(d);
    }
    ez_dp_fn fn = __builtin_expect(d == ez_dev, 1) ? ez_real_dp : REAL(ez_dp_fn, d, 81);
    return fn(d, type, start, prim);
}

static long __stdcall ez_draw_primitive_up(void *d, u32 type, u32 prim, const void *data, u32 stride)
{
    if (!const_cache_recording) {
        ez_flush_rs(d, 0, 0);
        if (ez_cur_ps_valid)
            ez_flush_ps(d, ez_cur_ps);
        const_cache_flush_constants(d);
    }
    ez_dpup_fn fn = __builtin_expect(d == ez_dev, 1) ? ez_real_dpup : REAL(ez_dpup_fn, d, 83);
    return fn(d, type, prim, data, stride);
}

static long __stdcall ez_draw_indexed_primitive_up(void *d, u32 type, u32 min_v, u32 num_v, u32 prim, const void *idx,
                                                   u32 idx_fmt, const void *data, u32 stride)
{
    if (!const_cache_recording) {
        ez_flush_rs(d, 0, 0);
        if (ez_cur_ps_valid)
            ez_flush_ps(d, ez_cur_ps);
        const_cache_flush_constants(d);
    }
    ez_dipup_fn fn = __builtin_expect(d == ez_dev, 1) ? ez_real_dipup : REAL(ez_dipup_fn, d, 84);
    return fn(d, type, min_v, num_v, prim, idx, idx_fmt, data, stride);
}

static long __stdcall ez_sb_capture(void *sb)
{
    if (ez_dev) {
        ez_flush_rs(ez_dev, 0, 0);
        if (ez_cur_ps_valid)
            ez_flush_ps(ez_dev, ez_cur_ps);
        const_cache_flush_constants(ez_dev);
    }
    return REAL(ez_sb_op_fn, sb, 4)(sb);
}

static long __stdcall ez_sb_apply(void *sb)
{
    long res = REAL(ez_sb_op_fn, sb, 5)(sb);
    const_cache_invalidate();
    ez_invalidate_device_state();
    return res;
}

static long __stdcall ez_create_sb(void *d, u32 type, void **out)
{
    if (d == ez_dev) {
        ez_flush_rs(d, 0, 0);
        if (ez_cur_ps_valid)
            ez_flush_ps(d, ez_cur_ps);
        const_cache_flush_constants(d);
    }
    ez_create_sb_fn fn = __builtin_expect(d == ez_dev, 1) ? ez_real_create_sb : REAL(ez_create_sb_fn, d, 59);
    long res = fn(d, type, out);
    if (res >= 0 && out && *out) {
        methods_begin(&hooks, *out);
        stage_method(*out, 4, (void *)ez_sb_capture);
        stage_method(*out, 5, (void *)ez_sb_apply);
        graphics_end();
    }
    return res;
}

static long __stdcall ez_begin_sb(void *d)
{
    if (d == ez_dev) {
        ez_flush_rs(d, 0, 0);
        if (ez_cur_ps_valid)
            ez_flush_ps(d, ez_cur_ps);
        const_cache_flush_constants(d);
    }
    ez_begin_sb_fn fn = __builtin_expect(d == ez_dev, 1) ? ez_real_begin_sb : REAL(ez_begin_sb_fn, d, 60);
    long res = fn(d);
    if (res >= 0 && d == ez_dev)
        const_cache_recording = 1;
    return res;
}

static long __stdcall ez_end_sb(void *d, void **out)
{
    if (d == ez_dev)
        const_cache_recording = 0;
    ez_end_sb_fn fn = __builtin_expect(d == ez_dev, 1) ? ez_real_end_sb : REAL(ez_end_sb_fn, d, 61);
    long res = fn(d, out);
    if (res >= 0 && out && *out) {
        methods_begin(&hooks, *out);
        stage_method(*out, 4, (void *)ez_sb_capture);
        stage_method(*out, 5, (void *)ez_sb_apply);
        graphics_end();
    }
    return res;
}

static void ez_hook_device(void *dev)
{
    stage_method(dev, DEVICE_CREATE_TEXTURE, (void *)ez_create_texture);
    stage_method(dev, DEVICE_CREATE_VERTEX_BUFFER, (void *)ez_create_vb);
    stage_method(dev, DEVICE_UPDATE_TEXTURE, (void *)ez_update_texture);
    stage_method(dev, 43, (void *)ez_clear);
    stage_method(dev, 57, (void *)ez_set_rs);
    stage_method(dev, 58, (void *)ez_get_rs);
    stage_method(dev, 59, (void *)ez_create_sb);
    stage_method(dev, 60, (void *)ez_begin_sb);
    stage_method(dev, 61, (void *)ez_end_sb);
    stage_method(dev, 81, (void *)ez_draw_primitive);
    stage_method(dev, 83, (void *)ez_draw_primitive_up);
    stage_method(dev, 84, (void *)ez_draw_indexed_primitive_up);
    stage_method(dev, 86, (void *)ez_create_vdecl);
    stage_method(dev, 87, (void *)ez_set_vdecl);
    stage_method(dev, 89, (void *)ez_set_fvf);
    stage_method(dev, 91, (void *)ez_create_vs);
    stage_method(dev, 92, (void *)ez_set_vs);
    stage_method(dev, 100, (void *)ez_set_stream);
    stage_method(dev, 106, (void *)ez_create_ps);
    stage_method(dev, 107, (void *)ez_set_ps);
    stage_method(dev, 108, (void *)ez_get_ps);
}

static void ez_bind_device(void *dev)
{
    ez_dev = dev;
    ez_real_clear = REAL(ez_clear_fn, dev, 43);
    ez_real_rs = REAL(ez_set_rs_fn, dev, 57);
    ez_real_get_rs = REAL(ez_get_rs_fn, dev, 58);
    ez_real_create_sb = REAL(ez_create_sb_fn, dev, 59);
    ez_real_begin_sb = REAL(ez_begin_sb_fn, dev, 60);
    ez_real_end_sb = REAL(ez_end_sb_fn, dev, 61);
    ez_real_dp = REAL(ez_dp_fn, dev, 81);
    ez_real_dpup = REAL(ez_dpup_fn, dev, 83);
    ez_real_dipup = REAL(ez_dipup_fn, dev, 84);
    ez_real_vdecl = REAL(ez_set_obj_fn, dev, 87);
    ez_real_fvf = REAL(ez_set_fvf_fn, dev, 89);
    ez_real_vs = REAL(ez_set_obj_fn, dev, 92);
    ez_real_stream = REAL(ez_set_stream_fn, dev, 100);
    ez_real_ps = REAL(ez_set_obj_fn, dev, 107);
    ez_real_get_ps = REAL(ez_get_obj_fn, dev, 108);
    ez_invalidate_device_state();
}

#endif
