/* Distant figures posed from the game's own motion data.

   A pose is (model, motion set, motion, frame). It is evaluated by the stock pose functions on a scratch
   character that no actor owns: bind fill 0x6202D0, sampler 0x621580 at t = 0x4BE0E0(frame), the common-motion
   overrides 0x41C1D0, then what evaluate_character_pose 0x41D8D0 adds for a character that is neither linked nor
   riding (the eight bone copies of 0x403A30's models, bone 1's height scale), then the hierarchy 0x622960 with an
   identity root and unit scales: model-space joints, which the figure's own position and facing place.
*/
#include "soldier_rows.h"
#define PE_BONES 256
typedef void(__attribute__((thiscall)) * pe_fill_fn)(void *pose);
typedef void(__attribute__((thiscall)) * pe_sample_fn)(void *pose, int sub, u32 clip, float seconds);
typedef void(__attribute__((thiscall)) * pe_tree_fn)(void *pose, const float *root, const float *scales);
typedef float(__cdecl *pe_secs_fn)(float frame);
typedef int(__cdecl *pe_len_fn)(u32 clip);

/* The scratch character: what 0x41C1D0 reads (+0x18CC entry, +0xE98 set, +0xEA0 model, the pose object at
   +0x160 whose vtable 0x6D3E8C slot 5 maps a bone id), and its joint buffer (pose+0x10 = chr+0x170). */
struct pose_scratch {
    u8 chr[0x2200] __attribute__((aligned(16)));
    float mats[PE_BONES][16] __attribute__((aligned(16)));
    float scales[PE_BONES][4] __attribute__((aligned(16)));
};
static struct pose_scratch draw_pose;
static const float pe_identity[16] __attribute__((aligned(16))) = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1};

struct pe_entry {
    short slot, joint;
}; /* slot -1: the raw joint matrix (a weapon bone); joint -1: unmapped */
struct pe_model {
    u8 built, err;
    u16 n;
    struct pe_entry e[PE_ENTRIES];
};
static struct pe_model pe_models[PE_BODIES];

static void *pe_tex;
static unsigned pe_model_of(unsigned m)
{
    if (m >= 146 || RWORD(0x8b6b8c, 188 * m) || (m >= 0x93 && m <= 0x9d))
        return m;
    for (unsigned k = 0x67; 0x8b6b8c + 188 * k < 0x8bd6c4; k++)
        if (RWORD(0x8b6b8c, 188 * k)) {
            m = k;
            break;
        }
    if (!RWORD(0x8b6b8c, 188 * m))
        for (unsigned k = 0; k < 0x67; k++)
            if (RWORD(0x8b6b8c, 188 * k)) {
                m = k;
                break;
            }
    return m;
}
static unsigned pe_set_of(unsigned set)
{
    if (!(RWORD(0x8f3058 + set * 0x14d8, 0) & 1))
        set = 0x61 | ((*(const u8 *)0x973fe0 & 1) << 1);
    return set;
}
static void pe_resolve(const u8 *cast, unsigned *model, unsigned *set)
{
    *model = pe_model_of(cast[6]), *set = pe_set_of(cast[7]);
}

/* The motion entry (36 bytes) and its clip (get_character_motion_data 0x41C0B0). */
static const u8 *pe_entry_of(unsigned set, unsigned motion)
{
    const u8 *table = set < 256 ? RP(0x8f3048 + set * 0x14d8, 8) : NULL;
    return table && motion < 1024 ? table + 36 * motion : NULL;
}
static u32 pe_clip_of(unsigned set, const u8 *e)
{
    u32 f = RWORD(e, 0x20), idx = *(const u16 *)(e + 2);
    return (f & 0x40000000)   ? RWORD(0x9abfe8, 4 * idx)
           : (f & 0x80000000) ? RWORD(0x8f40d8, 4 * (set * 0x536 + idx))
                              : RWORD(0x8f30d8, 4 * (set * 0x536 + idx));
}
/* get_motion_last_frame 0x4031A0 while `motion` is current. */
static float pe_last_frame(unsigned set, unsigned motion)
{
    const u8 *e = pe_entry_of(set, motion), *sub;
    if (!e)
        return -1;
    sub = RP(e, 0x18);
    if (sub && (RWORD(sub, 0x30) & 0x800000))
        return sub[6];
    u32 clip = pe_clip_of(set, e);
    if (!clip || !RP(clip, 0xc))
        return -1;
    int frames = ((pe_len_fn)0x4be400)(clip)-1;
    return (float)(e[0x10] != 0xff && e[0x10] < frames ? e[0x10] : frames);
}

static const u8 *pe_skeleton(const u8 *md)
{
    const u8 *a = md ? RP(md, 0x30) : NULL, *b = a ? RP(a, 0xc) : NULL;
    return b ? RP(b, 0) : NULL;
}
static int pe_local(const u8 *skel, unsigned id)
{
    const u8 *h = RP(skel, 0);
    return (int)id < *(const short *)(h + 6) ? *(const short *)(h + 0xc + 2 * id) : -1;
}

/* One pose into pe_mats: the stock calls on the scratch character, 0x41D8D0's additions, the hierarchy.
   Returns the bone count, 0 on failure. */
/* Root is G for the bake, G x E for a placed character, or the sampled saddle for a rider. */
static unsigned pe_eval_at(struct pose_scratch *scratch, unsigned model, unsigned set, const u8 *e, u32 clip,
                           float frame, const float *root)
{
    const u8 *md = RP(0x8b6b3c, 188 * model), *skel = pe_skeleton(md);
    if (!skel || !RP(skel, 0) || !RP(skel, 4))
        return 0;
    unsigned bones = *(const u16 *)(RP(skel, 0) + 0xa);
    if (!bones || bones > PE_BONES)
        return 0;
    u8 *pe_chr = scratch->chr;
    float (*pe_mats)[16] = scratch->mats, (*pe_scales)[4] = scratch->scales;
    u8 *pose = pe_chr + 0x160;
    *(u32 *)(pose + 0) = 0x6d3e8c, *(u32 *)(pose + 4) = 0, *(const u8 **)(pose + 0xc) = md;
    *(float **)(pose + 0x10) = &pe_mats[0][0], *(u32 *)(pose + 0x14) = 0, *(u32 *)(pose + 0x34) = 0;
    *(const u8 **)(pe_chr + 0x18cc) = e, *(u32 *)(pe_chr + 0xe98) = 0x8f3048 + set * 0x14d8;
    *(u32 *)(pe_chr + 0xea0) = model, *(float *)(pe_chr + 0x18d8) = frame;
    /* Contact only consumes the root and hip locals. Give the stock bind
       and track samplers a private two-bone view when IDs 0 and 1 own
       those slots exclusively. Other skeletons and drawing use all tracks. */
    short header[8];
    const void *pair[] = {header, RP(skel, 4)};
    const void *list[] = {pair};
    const void *group[4] = {[3] = list};
    const void *view[13] = {[12] = group};
    if (!root && bones >= 2 && pe_local(skel, 0) == 0 && pe_local(skel, 1) == 1) {
        const short *source = (const short *)RP(skel, 0);
        int id = 2;
        while (id < source[3] && (u16)source[6 + id] > 1)
            id++;
        if (id == source[3]) {
            memcpy(header, source, sizeof header);
            header[3] = header[5] = 2;
            *(const void **)(pose + 0xc) = view;
        }
    }
    /* sample_motion_into_pose 0x41CBA0. */
    ((pe_fill_fn)0x6202d0)(pose);
    float t = ((pe_secs_fn)0x4be0e0)(frame);
    ((pe_sample_fn)0x621580)(pose, 0, clip, t);
    *(const u8 **)(pose + 0xc) = md;
    /* evaluate_character_pose 0x41D8D0, unlinked and not riding: 0x41C1D0 (sets 0x1D-0x5F in a common motion). */
    {
        u8 *c = pe_chr;
        __asm__ volatile("call *%1" : "+a"(c) : "r"(0x41c1d0) : "ecx", "edx", "cc", "memory");
    }
    /* model < 0x30 or 0x51-0x52 (0x403A30): bone-id copies, each when the skeleton maps both. */
    if (model < 0x30 || model - 0x51 < 2) {
        static const u8 copy[8][2] = {{0x42, 0x36}, {0x43, 0x37}, {0x45, 0x36}, {0x46, 0x37},
                                      {0x4b, 0x3c}, {0x4c, 0x3d}, {0x4e, 0x3c}, {0x4f, 0x3d}};
        for (int i = 0; i < 8; i++) {
            int to = pe_local(skel, copy[i][0]), from = pe_local(skel, copy[i][1]);
            if (to >= 0 && from >= 0)
                memcpy(pe_mats[to], pe_mats[from], 64);
        }
    }
    /* Bone 1's y times the height record's +0x80 over 117.468 (common motions) or 115.119 (sets 0x60-0x6B):
       0x41DC96-0x41DD02, in the same x87 steps. chr+0xE9C = 0x460AE0(model) for an unlinked character. */
    {
        const double *by = (RWORD(e, 0x20) & 0x40000000) ? (const double *)0x6cebd8
                           : set - 0x60u < 0xc           ? (const double *)0x6cebd0
                                                         : NULL;
        int b1 = pe_local(skel, 1);
        if (by && b1 >= 0) {
            u32 rec = model;
            __asm__ volatile("call *%1" : "+a"(rec) : "r"(0x460ae0) : "ecx", "edx", "cc", "memory");
            float h = *(const float *)(rec + 0x80), k;
            __asm__ volatile("flds %1\n\tfdivl %2\n\tfstps %0" : "=m"(k) : "m"(h), "m"(*by));
            __asm__ volatile("flds %1\n\tfmuls %2\n\tfstps %0" : "=m"(pe_mats[b1][13]) : "m"(k), "m"(pe_mats[b1][13]));
        }
    }
    if (!root)
        return bones; /* Cache the local transforms before hierarchy placement. */
    for (unsigned b = 0; b < bones; b++)
        pe_scales[b][0] = pe_scales[b][1] = pe_scales[b][2] = 1, pe_scales[b][3] = 0;
    /* The root without the figure's own placement: G = 0x140A2F0 (a turn of pi about z, written once by
       init_math_constants 0x5E0590), which 0x41D8D0 puts on the left of euler@position. */
    ((pe_tree_fn)0x622960)(pose, root, &pe_scales[0][0]);
    return bones;
}

/* The bones a rigid weapon part attaches to: the weapon record's bone byte, a global
   id (0xFF: bone 1). Entries 0..PE_WBONES-1 of every model row are these bones' raw world matrices (a weapon
   model's inverse bind is identity). */
#define PE_WBONES 9
static const u8 pe_wbone[PE_WBONES] = {37, 39, 30, 31, 3, 17, 33, 35, 1};
static int pe_weapon_slot(unsigned byte)
{
    if (byte == 0xff)
        byte = 1;
    for (int i = 0; i < PE_WBONES; i++)
        if (pe_wbone[i] == byte)
            return i;
    return -1;
}

/* A model's palette entries, from its mesh parts as bake_type reads them: entry 0 the weapon bone, then each
   distinct (inverse-bind slot, joint) a part's palette names. */
static struct pe_model *pe_model_entries(unsigned k)
{
    struct pe_model *pm = pe_models + k;
    if (pm->built)
        return pm->err ? NULL : pm;
    pm->built = 1, pm->err = 1;
    const u8 *md = RP(0x8b6b3c, 188 * k), *skel = pe_skeleton(md);
    if (!md || !skel)
        return NULL;
    u8 *parts = RP(md, 84), *maps = RP(md, 68), *inv = RP(md, 64);
    if (!parts || !maps || !inv)
        return NULL;
    unsigned bones = *(const u16 *)(RP(skel, 0) + 0xa);
    pm->n = PE_WBONES;
    for (int i = 0; i < PE_WBONES; i++) {
        int l = pe_local(skel, pe_wbone[i]);
        pm->e[i] = (struct pe_entry){-1, (short)(l >= 0 && l < (int)bones ? l : -1)};
    }
    for (u32 t = 0; t < RWORD(parts, 0); t++) {
        u32 *part = (u32 *)RP(parts, 4 + 4 * t);
        if (part[1] || part[7] || part[0] != 53)
            continue;
        if (part[2] >= RWORD(maps, 0))
            return NULL;
        u32 *pal = (u32 *)RP(maps, 4 + 4 * part[2]);
        for (u32 j = 0; j < pal[0]; j++) {
            u32 slot = pal[1 + j * 3], joint = pal[3 + j * 3] & 65535, n;
            if (slot >= RWORD(inv, 0) || joint >= bones)
                return NULL;
            for (n = PE_WBONES; n < pm->n; n++)
                if (pm->e[n].slot == (short)slot && pm->e[n].joint == (short)joint)
                    break;
            if (n == pm->n) {
                if (pm->n >= PE_ENTRIES) {
                    pm->err = 2;
                    return NULL;
                }
                pm->e[pm->n++] = (struct pe_entry){(short)slot, (short)joint};
            }
        }
    }
    pm->err = 0;
    return pm;
}
static int pe_entry_index(const struct pe_model *pm, u32 slot, u32 joint)
{
    for (int n = PE_WBONES; n < pm->n; n++)
        if (pm->e[n].slot == (short)slot && pm->e[n].joint == (short)joint)
            return n;
    return -1;
}

#pragma GCC push_options
#pragma GCC target("sse2,fpmath=sse")
/* One pose: entry n's texels are the columns of inv[slot] x joint (row-vector convention, as bake_type), at
   line n / PE_LINE (`pitch` floats a line), texel 3 (n % PE_LINE). */
static void pe_skin_row(const struct pe_model *pm, const u8 *inv, float *pose, int pitch)
{
    for (int n = 0; n < pm->n; n++) {
        float *row = pose + pitch * (n / PE_LINE) - 12 * (n / PE_LINE * PE_LINE);
        if (pm->e[n].joint < 0) {
            memset(row + 12 * n, 0, 48);
            continue;
        }
        const float *p = draw_pose.mats[pm->e[n].joint],
                    *a = pm->e[n].slot < 0 ? pe_identity : (const float *)(inv + 16 + 64 * pm->e[n].slot);
        float m[4][3];
        for (int r = 0; r < 4; r++)
            for (int c = 0; c < 3; c++) {
                float s = 0;
                for (int l = 0; l < 4; l++)
                    s += a[4 * r + l] * p[4 * l + c];
                m[r][c] = s;
            }
        for (int c = 0; c < 3; c++)
            for (int r = 0; r < 4; r++)
                row[(3 * n + c) * 4 + r] = m[r][c];
    }
}
#pragma GCC pop_options

struct pe_vertex {
    float x, y, z, u, v;
    u32 color;
    float normal[3], at[4], weight[4], dv[4];
}; /* dv: entry's line */
/* The stock body renderer selects the material's texture through the
   texture list at +16. Horses and weapons use the separate array at +20. */
static void *pe_body_texture(u8 *textures, unsigned offset)
{
    u8 **list = (u8 **)RP(textures, 16);
    return list && list[offset] ? RP(list[offset], 0) : 0;
}
#pragma GCC push_options
#pragma GCC target("sse2,fpmath=sse")
static int pe_mesh(void *dev, int k, struct resident *b)
{
    int weapon = k >= PE_BODIES;
    u8 *model, *textures;
    struct pe_model *pm = NULL;
    if (weapon) {
        u8 *slot = (u8 *)0x8ac958 + 44 * weapon_ids[k];
        model = RP(slot, 8);
        textures = RP(slot, 0) ? RP(RP(slot, 0), 0) : 0;
    } else {
        model = RP(0x8b6b3c, 188 * k);
        textures = RP(0x8b6b24, 188 * k);
        if (!(pm = pe_model_entries(k)))
            return 30;
    }
    if (!model || !textures || !RWORD(textures, 8) || (k >= HORSE_MODEL && !RP(textures, 20)))
        return 5;
    b->texture = k < HORSE_MODEL ? pe_body_texture(textures, 0) : RP(RP(textures, 20), 0);
    if (!b->texture)
        return 6;
    u8 *vb = RP(model, 56), *ib = RP(model, 52), *parts = RP(model, 84), *maps = RP(model, 68);
    if (!vb || !ib || !maps || !parts || !RWORD(vb, 0) || !RWORD(ib, 0))
        return 7;
    u32 stride = RWORD(vb, 4);
    if (weapon ? stride != 36 : (stride != 44 && stride != 48 && stride != 52))
        return 8;
    u8 *bv = RP(vb, 8), *bi = RP(ib, 4);
    if (!bv || !bi)
        return 9;
    void *v = RP(bv, 12), *i = RP(bi, 12);
    u32 nv = RWORD(bv, 20) / stride, ni = RWORD(bi, 24);
    if (!nv || !ni || nv > 20000 || ni > 60000 || !v || !i)
        return 9;
    u8 *src = 0;
    u16 *ix = 0, *idx = 0;
    struct pe_vertex *out = 0;
    int err = 10;
    if (R7(dev, 26)(dev, nv * sizeof(*out), 8, 0, 1, (u32)&b->vb, 0) < 0 ||
        R7(dev, 27)(dev, ni * 6, 8, 101, 1, (u32)&b->ib, 0) < 0)
        goto end;
    err = 11;
    if (RC(v, 11, 5)(v, 0, 0, (u32)&src, 16) < 0 || RC(i, 11, 5)(i, 0, 0, (u32)&ix, 16) < 0 ||
        RC(b->vb, 11, 5)(b->vb, 0, 0, (u32)&out, 0) < 0 || RC(b->ib, 11, 5)(b->ib, 0, 0, (u32)&idx, 0) < 0)
        goto end;
    memset(out, 0, nv * sizeof(*out));
    b->vertices = nv, b->parts = 0, b->indices = 0;
    for (u32 t = 0; t < RWORD(parts, 0); t++) {
        u32 *part = (u32 *)RP(parts, 4 + 4 * t);
        if (part[1] || part[7] || (!weapon && part[0] != 53))
            continue;
        err = 12;
        if (part[2] >= RWORD(maps, 0) || part[10] + part[11] > nv || part[12] + part[13] > ni)
            goto end;
        u32 *pal = (u32 *)RP(maps, 4 + 4 * part[2]);
        u8 *colors = RP(model, 72);
        if (!colors || part[3] >= RWORD(colors, 0) || b->parts >= 32)
            goto end;
        struct surface *surface = b->range + b->parts++;
        *surface = (struct surface){part[12], b->indices, 0, (float *)(colors + 16 + 64 * part[3])};
        for (u32 j = 2; j < part[13]; j++) {
            u16 *z = ix + part[12] + j - 2;
            if (z[0] == z[1] || z[1] == z[2] || z[0] == z[2])
                continue;
            if (z[0] >= nv || z[1] >= nv || z[2] >= nv || b->indices + 3 > ni * 3) {
                err = 13;
                goto end;
            }
            idx[b->indices++] = z[j & 1];
            idx[b->indices++] = z[1 - (j & 1)];
            idx[b->indices++] = z[2];
        }
        surface->length = b->indices - surface->index;
        const float first = (3 * (weapon ? rig_ids[k] : 0) + 0.5f) / PE_W;
        if (weapon) {
            for (u32 j = part[10]; j < part[10] + part[11]; j++) {
                float *s = (float *)(src + j * stride);
                out[j] = (struct pe_vertex){s[0],
                                            s[1],
                                            s[2],
                                            s[7],
                                            s[8],
                                            RWORD(s, 24),
                                            {s[3], s[4], s[5]},
                                            {first, first, first, first},
                                            {1, 0, 0, 0},
                                            {0, 0, 0, 0}};
            }
            continue;
        }
        int entry[32];
        if (pal[0] > 32) {
            err = 14;
            goto end;
        }
        for (u32 j = 0; j < pal[0]; j++)
            if ((entry[j] = pe_entry_index(pm, pal[1 + j * 3], pal[3 + j * 3] & 65535)) < 0) {
                err = 15;
                goto end;
            }
        for (u32 j = part[10]; j < part[10] + part[11]; j++) {
            float *s = (float *)(src + j * stride);
            int weights = (stride - 40) / 4;
            u8 *bones = (u8 *)(s + 3 + weights);
            float *n = (float *)(bones + 4), rest = 1;
            struct pe_vertex *o = out + j;
            *o = (struct pe_vertex){s[0],
                                    s[1],
                                    s[2],
                                    n[4],
                                    n[5],
                                    RWORD(n, 12),
                                    {n[0], n[1], n[2]},
                                    {first, first, first, first},
                                    {0, 0, 0, 0},
                                    {0, 0, 0, 0}};
            for (int m = 0; m <= weights; m++) {
                float wt = m == weights ? rest : s[3 + m];
                rest -= wt;
                if (wt <= 0)
                    continue;
                if (bones[m] % 3 || bones[m] / 3 >= pal[0]) {
                    err = 17;
                    goto end;
                }
                int en = entry[bones[m] / 3];
                o->at[m] = (3 * (en % PE_LINE) + 0.5f) / PE_W, o->dv[m] = (float)(en / PE_LINE) / PE_H,
                o->weight[m] = wt;
            }
        }
    }
    err = b->indices ? 0 : 19;
end:
    if (src)
        RC(v, 12, 1)(v);
    if (ix)
        RC(i, 12, 1)(i);
    if (out)
        RC(b->vb, 12, 1)(b->vb);
    if (idx)
        RC(b->ib, 12, 1)(b->ib);
    if (err)
        drop_gpu(&b->vb), drop_gpu(&b->ib);
    return err;
}
#pragma GCC pop_options
struct body_sample {
    unsigned model, set, clip;
    const u8 *entry, *skeleton;
    float frame;
    float local[2][16] __attribute__((aligned(16)));
};
/* The game thread takes one share. Keep a private two-way cache per
   share so neither a cache fill nor eviction touches another thread's pose.
   A miss always evaluates the requested frame. */
enum { WALK_LANES = 3, BODY_BUCKETS = 8192 };
struct walk_scratch {
    struct pose_scratch pose;
    u8 actor[0x1948] __attribute__((aligned(16)));
    u8 entry[36];
    struct {
        float yaw;
        int valid;
        float rotation[16] __attribute__((aligned(16)));
    } rotations[256];
    struct body_sample samples[BODY_BUCKETS][2];
    u8 next[BODY_BUCKETS];
};
static struct walk_scratch walkers[WALK_LANES];
static void forget_body_samples(void)
{
    for (unsigned i = 0; i < WALK_LANES; i++)
        memset(walkers[i].samples, 0, sizeof walkers[i].samples);
}
static int sample_body(struct walk_scratch *scratch, unsigned model, unsigned set, const u8 *e, u32 clip,
                       float frame, const float *euler, const float *pos, float *out)
{
    const u8 *skel = pe_skeleton(RP(0x8b6b3c, 188 * model));
    if (!skel || !RP(skel, 0))
        return 3;
    int hip = pe_local(skel, 1);
    if (hip < 0 || hip >= *(const u16 *)(RP(skel, 0) + 10) || !RP(skel, 4))
        return 4;
    float root[16] __attribute__((aligned(16)));
    typedef void *(__stdcall * multiply)(float *, const void *, const void *);
    multiply mul = (multiply)0x5eb38e;
    /* G has no translation. Reuse the exact placed rotation for
       repeated yaw angles. Do not reassociate the two bone multiplies. */
    unsigned angle;
    memcpy(&angle, euler + 1, 4);
    unsigned slot = (angle * 2654435761u) >> 24;
    int upright = euler[0] == 0 && euler[2] == 0 && pos[3] == 1;
    if (upright && scratch->rotations[slot].valid && scratch->rotations[slot].yaw == euler[1]) {
        memcpy(root, scratch->rotations[slot].rotation, 48);
    } else {
        /* Compute the cached rotation at the origin. Multiplying the full
           placement would mix 0 * position into the rotation and let a
           non-finite coordinate affect other units with the same yaw. */
        const float origin[4] = {0, 0, 0, 1};
        ((void (*)(float *, const float *, const float *))0x41e7c0)(root, euler, upright ? origin : pos);
        mul(root, (const void *)0x140a2f0, root);
        if (upright) {
            scratch->rotations[slot].valid = 1;
            scratch->rotations[slot].yaw = euler[1];
            memcpy(scratch->rotations[slot].rotation, root, 48);
        }
    }
    if (upright)
        memcpy(root + 12, pos, 16);
    /* 622960 and 6206E0. Keep the original multiplication order and use
       the full hierarchy for any other skeleton. */
    if (hip > 1 || (RWORD(RP(skel, 0), 0) & 0xfffe) || (hip && RWORD(RP(skel, 4), 0x3c))) {

        if (!pe_eval_at(&scratch->pose, model, set, e, clip, frame, root))
            return 3;
        memcpy(out, scratch->pose.mats[hip] + 12, 16);
        return 0;
    }
    unsigned bits;
    memcpy(&bits, &frame, sizeof bits);
    unsigned key = bits ^ (bits >> 16) ^ (bits >> 7) ^ (model * 65537u) ^ (clip >> 4);
    unsigned index = (key * 2654435761u) >> (32 - __builtin_ctz(BODY_BUCKETS));
    struct body_sample *b = scratch->samples[index];
    for (unsigned w = 0; w < 2; w++, b++)
        if (b->entry == e && b->clip == clip && b->model == model && b->set == set && b->frame == frame &&
            b->skeleton == skel) {
            goto place;
        }
    {

        b = scratch->samples[index] + (scratch->next[index] ^= 1);
        if (!pe_eval_at(&scratch->pose, model, set, e, clip, frame, NULL))
            return 3;
        *b = (struct body_sample){model, set, clip, e, skel, frame};
        memcpy(b->local, scratch->pose.mats, (hip + 1) * 64);
    }
place:
    mul(root, b->local[0], root);
    if (hip)
        mul(root, b->local[1], root);
    memcpy(out, root + 12, 16);
    return 0;
}
/* The idle clip's length (soldier_transfer.h's idle clock): get_motion_last_frame + 1 of motion 0 for the member's
   model and set. */
static unsigned pe_idle_length(unsigned squad, unsigned slot)
{
    const u8 *cast = member_cast(SQUAD(squad), slot);
    unsigned model, set;
    if (!cast)
        return 1;
    pe_resolve(cast, &model, &set);
    float last = pe_last_frame(set, 0);
    return last >= 0 ? (unsigned)last + 1 : 1;
}

/* A looping clip's frame from its unwrapped frame: the clip loops at last + 1. */
static float pe_wrap(float frame, float last)
{
    return last < 0 ? 0 : __builtin_fmodf(frame, last + 1);
}

static int pe_body_point(struct walk_scratch *scratch, unsigned model, unsigned set, unsigned motion, float frame,
                         const float *euler, const float *pos, float *out)
{
    set = pe_set_of(set);
    const u8 *e = pe_entry_of(set, motion);
    if (!e || model >= 146)
        return 1;
    u32 clip = pe_clip_of(set, e);
    if (!clip) {
        const u8 *e0 = pe_entry_of(set, 0);
        clip = e0 ? pe_clip_of(set, e0) : 0;
    }
    if (!clip || !RP(clip, 0xc))
        return 2;
    return sample_body(scratch, model, set, e, clip, frame, euler, pos, out);
}
/* ---- A busy soldier's motion played out after a despawn -------------------- */
/* Display only: the pose plays, the position holds except the vertical arc. The motion follows entry+4 (loop,
   hold, chain; a queued motion first), stops (to idle) where the next motion would be an AI decision (an attack
   record with a string window, entry+0x18 and record+0x26 > 0, once the window opens), and turns to idle where
   the chooser with no commands would (motions 1-10 and 0x8D-0x8F, 0x6D: stock picks {0, 0x73, 0x74, 0x75} with the
   LCG; the replay takes 0 and rolls nothing). */
struct pe_busy {
    u8 active, end, airborne, pad;
    u16 model, set, motion, queued; /* queued: chr+0x18D4's motion + 1, 0 = none */
    u32 tick, loops;
    float frame, rate, dt;      /* chr+0x18D8, +0x18F0, and +0x1914 without the far factor 6 */
    float blend;                /* the slot's blend left (slot+0x17C) while the blend-in holds the frame */
    float y, v, ground, thrown; /* chr+0x44, +0x18E0, +0x130, +0x18E8 */
};
enum { PE_BUSY_IDLE = 1, PE_BUSY_DECISION, PE_BUSY_HOLD, PE_BUSY_BODYLAND, PE_BUSY_REFUSED, PE_BUSY_WALK };

static int pe_idle_motion(unsigned motion)
{
    return motion == 0 || motion - 0x73 < 3;
} /* table 0x6CE998 */
static int pe_generic_set(unsigned set)
{ /* 0x403930 */
    return set < 0x30 || set == 0x4e || set == 0x5e || set - 0x60 < 0xc || set - 0x4f < 4;
}
static int pe_busy_start(struct pe_busy *b, unsigned motion)
{ /* set_character_motion 0x4089E0's start state */
    const u8 *e = pe_entry_of(b->set, motion), *r;
    if (!e || *(const short *)(e + 2) == -1)
        return 0;
    r = RP(e, 0x18);
    b->motion = (u16)motion, b->frame = r && (RWORD(r, 0x30) & 0x800000) ? (float)r[5] : 0, b->rate = 1, b->loops = 0;
    return 1;
}
/* What the despawn records (soldier_transfer.h note_leave, before the actor goes): returns 1 when the soldier is busy
   (a motion the walker does not play: not idle 0, not the run starts 1-4 or the run 5). */
static int pe_busy_capture(const u8 *a, struct pe_busy *b, unsigned now)
{
    memset(b, 0, sizeof *b);
    if (!RP(a, 0xe98) || !RP(a, 0x18cc) || RWORD(a, 0xea0) >= 146)
        return 0;
    unsigned motion = motion_index(a);
    if (motion <= 5)
        return 0;
    const u8 *e = RP(a, 0x18cc), *q = RP(a, 0x18d4), *slot = RP(a, 0xea4);
    b->model = (u16)RWORD(a, 0xea0), b->set = RP(a, 0xe98)[0x1c], b->motion = (u16)motion;
    b->queued = q ? (u16)((q - RP(RP(a, 0xe98), 8)) / 36 + 1) : 0;
    b->frame = *(const float *)(a + 0x18d8), b->rate = *(const float *)(a + 0x18f0), b->loops = RWORD(a, 0x18dc);
    /* 0x506E28-0x506EAE: a model-less actor without root flags steps 1 tick in 6 with dt x 6. */
    int distant = !slot && !(RWORD(e, 0x1c) & 0x40020);
    b->dt = *(const float *)(a + 0x1914) / (distant ? 6.f : 1.f);
    b->blend = slot && slot != (const u8 *)-0x17c && *(const float *)(slot + 0x180) > 0 && !(RWORD(a, 0x1938) & 0x20)
                   ? *(const float *)(slot + 0x17c)
                   : 0;
    b->airborne = !!(RWORD(a, 0x1938) & 2);
    b->y = *(const float *)(a + 0x44), b->v = *(const float *)(a + 0x18e0), b->ground = *(const float *)(a + 0x130);
    b->thrown = *(const float *)(a + 0x18e8);
    b->tick = now, b->active = 1;
    return 1;
}
static void pe_busy_finish(struct pe_busy *b, int why)
{
    b->active = 0, b->end = (u8)why;
}
/* One tick of the replay: the chooser with no commands, 0x40D3A0's step and end, 0x40F930's vertical step. */
static void pe_busy_tick(struct pe_busy *b)
{
    const u8 *e = pe_entry_of(b->set, b->motion), *r;
    if (!e) {
        pe_busy_finish(b, PE_BUSY_REFUSED);
        return;
    }
    unsigned m = b->motion;
    r = RP(e, 0x18);
    /* 0x40D300 with no commands. */
    if (r && *(const short *)(r + 0x26) > 0) {
        if (b->frame >= *(const short *)(r + 0x26)) {
            pe_busy_finish(b, PE_BUSY_DECISION);
            return;
        }
    } else if ((m >= 1 && m <= 10) || (m >= 0x8d && m <= 0x8f) || m == 0x6d) {
        pe_busy_finish(b, PE_BUSY_IDLE);
        return;
    } else if (m == 0xb || (m >= 0x48 && m <= 0x4c) || (m == 0x24 && b->loops > 3) ||
               ((m == 0x38 || m == 0x39) && b->loops >= 6)) {
        if (!pe_busy_start(b, m == 0xb ? 0xc : m == 0x24 ? 0x3e : m == 0x38 ? 0x6f : m == 0x39 ? 0x71 : 0x4d))
            pe_busy_finish(b, PE_BUSY_REFUSED);
        return;
    }
    float s = b->rate * b->dt;
    if (b->blend > 0) {
        b->blend -= s;
        if (b->blend < 1e-5f)
            b->blend = 0;
    } else {
        float last = pe_last_frame(b->set, m);
        unsigned next = *(const u16 *)(e + 4);
        b->frame += s;
        if (last >= 0 && (RWORD(e, 0x20) & 0x40)) {
            if (b->loops >= 4) {
                if (!pe_busy_start(b, next))
                    pe_busy_finish(b, PE_BUSY_REFUSED);
            } else if (last < b->frame)
                b->frame = s <= last ? b->frame - (last + 1) : 0, b->loops++;
        } else if (last >= 0 && last < b->frame) {
            if (next == 0xffff)
                b->frame = last;
            else if (next == m) {
                b->frame = s <= last ? b->frame - (last + 1) : 0;
                if (pe_generic_set(b->set) && (RWORD(e, 0x20) & 0x800))
                    b->frame = 0;
                b->loops++;
            } else {
                b->frame = last;
                unsigned to = b->queued ? b->queued - 1u : next;
                b->queued = 0;
                if (!pe_busy_start(b, to))
                    pe_busy_finish(b, PE_BUSY_REFUSED);
            }
        }
    }
    if (b->airborne) {
        e = pe_entry_of(b->set, b->motion);
        if (!e || (RWORD(e, 0x20) & 0x800)) {
            pe_busy_finish(b, PE_BUSY_BODYLAND);
            return;
        }
        float g = *(const float *)(e + 0x14), dt = b->dt;
        b->y = b->y - dt * b->v;
        b->v = b->v - g * dt;
        int fast = 0;
        if (b->v < -25.0) {
            if (b->v <= -30.0)
                b->v = -30.0f;
            fast = 1;
        }
        if (b->v < -9.99999975e-6f && b->ground + 1e-5 < b->y) {
            float v = b->v;
            b->y = b->ground, b->airborne = 0, b->v = 0;
            if (!(RWORD(e, 0x1c) & 0x40)) {
                unsigned mm = b->motion, land;
                int generic = pe_generic_set(b->set);
                if (RWORD(e, 0x1c) & 0x800)
                    land = mm == 0x76 || mm == 0x77         ? mm
                           : b->thrown < 14.0 && v > -20.0f ? (mm == 0x34   ? 0x38
                                                               : mm == 0x35 ? 0x39
                                                                            : 0x34 | ((RWORD(e, 0x1c) >> 24) & 1))
                                                            : 0x36 | ((RWORD(e, 0x1c) >> 24) & 1);
                else
                    land = mm == 0x84                               ? 0x85
                           : generic && (mm == 0xa6 || mm == 0xa7)  ? 0xa8
                           : generic && mm == 0xd2                  ? 0xd3
                           : !generic && (mm == 0xaf || mm == 0xb0) ? 0xb1
                           : mm == 0xb3                             ? 0xb4
                           : fast                                   ? 0xf
                                                                    : 0xe;
                if (land != mm && !pe_busy_start(b, land))
                    pe_busy_finish(b, PE_BUSY_REFUSED);
            }
        }
    }
    if (b->active && b->motion == 0)
        pe_busy_finish(b, PE_BUSY_IDLE);
}
/* The pose to draw at tick `now` (the replay advances to it): motion, frame and height. Returns 0 once the
   replay has ended: the figure is idle again (motion 0 at `frame` when it ended in the idle). */
static int pe_busy_at(struct pe_busy *b, unsigned now, unsigned *motion, float *frame, float *y)
{
    while (b->active && b->tick < now)
        b->tick++, pe_busy_tick(b);
    *motion = b->motion, *frame = b->frame, *y = b->y;
    return b->active;
}
