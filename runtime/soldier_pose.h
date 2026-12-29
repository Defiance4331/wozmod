#include <emmintrin.h>
#include "soldier_mesh.h"
#include "soldier_motion.h"
#define PE_BONES 256
typedef void(__attribute__((thiscall)) * pe_fill_fn)(void *pose);
typedef void(__attribute__((thiscall)) * pe_sample_fn)(void *pose, int sub, u32 clip, float seconds);
typedef void(__attribute__((thiscall)) * pe_tree_fn)(void *pose, const float *root, const float *scales);
typedef float(__cdecl *pe_secs_fn)(float frame);
typedef int(__cdecl *pe_len_fn)(u32 clip);

/* What 0x41C1D0 reads of a character: the motion entry at +0x18CC, the set at +0xE98, the model at +0xEA0 and the pose
   at +0x160, whose vtable is 0x6D3E8C. */
struct pose_scratch {
    u8 chr[0x2200] __attribute__((aligned(16)));
    float mats[PE_BONES][16] __attribute__((aligned(16)));
    float scales[PE_BONES][4] __attribute__((aligned(16)));
};
static struct pose_scratch draw_pose;
static const float pe_identity[16] __attribute__((aligned(16))) = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1};

/** A palette entry. slot is the inverse bind, or -1 for the raw joint matrix (a weapon bone). joint is -1 when the
    skeleton lacks it. */
struct pe_entry {
    short slot, joint;
};
struct pe_model {
    u8 built, err;
    u16 n, bones;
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

#include "soldier_blend.h"
/** The last frame of a motion, as 0x4031A0 returns it while it plays; -1 for a missing one. */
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
    int frames = ((pe_len_fn)0x4be400)(clip) - 1;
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

/** Fills a character's pose, at +0x160, on the way from one clip to another, as 0x41CB40 does: 0x41C9F0 blends every
    bone's turn, place and size, and 0x41DBF0 has the hip stand where the new clip has it. */
static void blend_locals(u8 *chr, const struct pose_source *from, u32 clip, float frame, float *hip)
{
    const struct {
        u32 clip;
        float from, to, left, total;
    } arguments = {from->clip, from->frame, frame, from->left, from->total};
    const void *at = &arguments;
    u32 function = 0x41c9f0;
    __asm__ volatile("push 16(%0)\n\tpush 12(%0)\n\tpush 8(%0)\n\tpush 4(%0)\n\tpush (%0)\n\tcall *%1\n\t"
                     "add $20, %%esp"
                     : "+a"(at), "+c"(function)
                     : "b"(clip), "S"(chr), "D"(chr + 0x160)
                     : "st", GAME_CALL_CLOBBERS);
    if (hip)
        hip[12] = *(const float *)(chr + 0xe80), hip[14] = *(const float *)(chr + 0xe88);
}
/** The bones 0x41C9F0 has room for. */
enum { BLEND_BONES = 0x1800 / 0x30 };

/** Poses model at a frame of motion entry e into scratch->mats, on the way there from another pose if from has a clip,
    with the game's own functions. root places it; the game's own is at 0x140A2F0. With NULL the joints stay local, and
    only the root and the hip are sure to be filled. Returns the bone count, or 0. */
static unsigned pe_eval_at(struct pose_scratch *scratch, unsigned model, unsigned set, const u8 *e, u32 clip,
                           float frame, const struct pose_source *from, const float *root)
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
    /* The order of 0x41CBA0, then of 0x41D8D0 for a character neither linked nor riding. */
    int b1 = pe_local(skel, 1);
    if (from && from->clip && bones <= BLEND_BONES)
        blend_locals(pe_chr, from, clip, frame, b1 >= 0 ? pe_mats[b1] : NULL);
    else {
        ((pe_fill_fn)0x6202d0)(pose);
        float t = ((pe_secs_fn)0x4be0e0)(frame);
        ((pe_sample_fn)0x621580)(pose, 0, clip, t);
    }
    *(const u8 **)(pose + 0xc) = md;
    {
        u8 *c = pe_chr;
        __asm__ volatile("call *%1" : "+a"(c) : "r"(0x41c1d0) : "ecx", "st", GAME_CALL_CLOBBERS);
    }
    /* The bones 0x41D8D0 copies for these models (0x403A30). */
    if (model < 0x30 || model - 0x51 < 2) {
        static const u8 copy[8][2] = {{0x42, 0x36}, {0x43, 0x37}, {0x45, 0x36}, {0x46, 0x37},
                                      {0x4b, 0x3c}, {0x4c, 0x3d}, {0x4e, 0x3c}, {0x4f, 0x3d}};
        for (int i = 0; i < 8; i++) {
            int to = pe_local(skel, copy[i][0]), from = pe_local(skel, copy[i][1]);
            if (to >= 0 && from >= 0)
                memcpy(pe_mats[to], pe_mats[from], 64);
        }
    }
    /* 0x41DC96 scales bone 1 by the model's height, with these x87 roundings. */
    {
        const double *by = (RWORD(e, 0x20) & 0x40000000) ? (const double *)0x6cebd8
                           : set - 0x60u < 0xc           ? (const double *)0x6cebd0
                                                         : NULL;
        if (by && b1 >= 0) {
            u32 rec = model;
            __asm__ volatile("call *%1" : "+a"(rec) : "r"(0x460ae0) : "ecx", "st", GAME_CALL_CLOBBERS);
            float h = *(const float *)(rec + 0x80), k;
            __asm__ volatile("flds %1\n\tfdivl %2\n\tfstps %0" : "=m"(k) : "m"(h), "m"(*by));
            __asm__ volatile("flds %1\n\tfmuls %2\n\tfstps %0" : "=m"(pe_mats[b1][13]) : "m"(k), "m"(pe_mats[b1][13]));
        }
    }
    if (!root)
        return bones;
    for (unsigned b = 0; b < bones; b++)
        pe_scales[b][0] = pe_scales[b][1] = pe_scales[b][2] = 1, pe_scales[b][3] = 0;
    ((pe_tree_fn)0x622960)(pose, root, &pe_scales[0][0]);
    return bones;
}

/** The bones weapon parts attach to. They are the first PE_WBONES entries of every model's palette. */
static const u8 pe_wbone[PE_WBONES] = {37, 39, 30, 31, 3, 17, 33, 35, 1};
/** The index in pe_wbone of a weapon record's bone byte, where 0xFF means bone 1, or -1. */
static int pe_weapon_slot(unsigned byte)
{
    if (byte == 0xff)
        byte = 1;
    for (int i = 0; i < PE_WBONES; i++)
        if (pe_wbone[i] == byte)
            return i;
    return -1;
}

/** Finds the cloth that part t of model shows, by the model's draw lists. Returns 0 when the part cannot be hung from
    its bones. */
static int find_cloth(const u8 *model, u32 t, struct hung_cloth *out)
{
    const u8 *lists = RP(model, 48), *cloths = RP(model, 96), *maps = RP(model, 68);
    const struct cloth *cloth = NULL;
    for (u32 i = 0; lists && cloths && i < RWORD(lists, 4); i++) {
        const u8 *list = RP(RP(lists, 12), 4 * i);
        for (u32 j = 0; j < RWORD(list, 8) + RWORD(list, 12); j++) {
            const u8 *item = RP(list, 36 + 4 * j);
            const short kind = *(const short *)(item + 6), index = *(const short *)(item + 10);
            for (u32 n = 0; kind == 1 && index >= 0 && (u32)index < RWORD(cloths, 0) && n < RWORD(item, 16); n++)
                if (RWORD(item, 20 + 4 * n) == t)
                    cloth = (const struct cloth *)(cloths + 4) + index;
        }
    }
    const struct model_part *part = (const struct model_part *)RP(RP(model, 84), 4 + 4 * t);
    if (!cloth || !cloth->rest || !cloth->holds || cloth->palette >= RWORD(maps, 0) || part->palette >= RWORD(maps, 0))
        return 0;
    const u32 *own = (const u32 *)RP(maps, 4 + 4 * cloth->palette),
              *whole = (const u32 *)RP(maps, 4 + 4 * part->palette);
    if (own[0] > CLOTH_BONES || whole[0] > CLOTH_BONES)
        return 0;
    *out = (struct hung_cloth){cloth, (const float(*)[4])cloth->rest, (const struct cloth_hold *)cloth->holds};
    for (u32 j = 0; j < own[0]; j++) {
        u32 same = 0;
        while (same < whole[0] && memcmp(whole + 1 + 3 * same, own + 1 + 3 * j, 12))
            same++;
        if (same == whole[0])
            return 0;
        out->row[j] = same;
    }
    for (u32 p = 0; p < cloth->driven; p++)
        for (u32 m = 0; m < (out->holds[p].count ? out->holds[p].count : 1); m++)
            if (m >= 4 || out->holds[p].row[m] >= own[0])
                return 0;
    return 1;
}
/** The format of part t of model, or PART_LEFT_OUT, also when its buffers or its cloth are not there. */
static int format_of(const u8 *model, u32 t)
{
    const u8 *vertices = RP(model, 56);
    const struct model_part *part = (const struct model_part *)RP(RP(model, 84), 4 + 4 * t);
    if (part->vertex_buffer >= RWORD(vertices, 0) || part->index_buffer >= RWORD(RP(model, 52), 0))
        return PART_LEFT_OUT;
    int format = part_format(part->type, RWORD(vertices, 4 + 8 * part->vertex_buffer));
    struct hung_cloth hung;
    return format == PART_CLOTH && !find_cloth(model, t, &hung) ? PART_LEFT_OUT : format;
}

/** The palette entries of model k, built on first use, or NULL when it cannot be drawn. */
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
    pm->n = PE_WBONES, pm->bones = bones;
    for (int i = 0; i < PE_WBONES; i++) {
        int l = pe_local(skel, pe_wbone[i]);
        pm->e[i] = (struct pe_entry){-1, (short)(l >= 0 && l < (int)bones ? l : -1)};
    }
    for (u32 t = 0; t < RWORD(parts, 0); t++) {
        const struct model_part *part = (const struct model_part *)RP(parts, 4 + 4 * t);
        if (!format_of(md, t))
            continue;
        if (part->palette >= RWORD(maps, 0))
            return NULL;
        u32 *pal = (u32 *)RP(maps, 4 + 4 * part->palette);
        for (u32 j = 0; j < pal[0]; j++) {
            u32 slot, joint, n;
            palette_row(pal, j, bones, &slot, &joint);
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
/** Where mesh k comes from. palette is the pose row it moves with. bone is the palette entry a weapon hangs on, else
    -1. record is the static model's entry in the game's table, NULL for a body. */
struct mesh_source {
    const u8 *model, *textures, *record;
    u32 texture_stride;
    const struct pe_model *palette;
    int bone;
};
static struct mesh_source mesh_source(int k)
{
    if (k < PE_BODIES)
        return (struct mesh_source){RP(0x8b6b3c, 188 * k), RP(0x8b6b24, 188 * k), NULL, RWORD(0x8b6b40, 188 * k),
                                    pe_model_entries(k), -1};
    const u8 *record = static_models[k].record, *holder = RP(record, 0);
    int bone = static_models[k].bone;
    return (struct mesh_source){RP(record, 8), holder ? RP(holder, 0) : NULL, record, RWORD(record, 12),
                                bone < 0 ? pe_model_entries(HORSE_MODEL) : NULL, bone};
}
/** The palette entry of joint, with inverse bind slot, or with whichever is there for a slot below 0. */
static int pe_entry_index(const struct pe_model *pm, int slot, u32 joint)
{
    for (int n = PE_WBONES; n < pm->n; n++)
        if ((slot < 0 || pm->e[n].slot == (short)slot) && pm->e[n].joint == (short)joint)
            return n;
    return -1;
}

#pragma GCC push_options
#pragma GCC target("sse2")
/** Writes scratch's pose as palette matrices, three texels (columns) an entry and PE_LINE entries a line. inv is the
    model's block of inverse binds, and pitch the floats in a line. */
static void pe_skin_row(const struct pose_scratch *scratch, const struct pe_model *pm, const u8 *inv, float *pose,
                        int pitch)
{
    for (int n = 0; n < pm->n; n++) {
        float *dst = pose + pitch * (n / PE_LINE) + 12 * (n % PE_LINE);
        if (pm->e[n].joint < 0) {
            __m128 z = _mm_setzero_ps();
            _mm_storeu_ps(dst + 0, z);
            _mm_storeu_ps(dst + 4, z);
            _mm_storeu_ps(dst + 8, z);
            continue;
        }
        const float *p = scratch->mats[pm->e[n].joint];
        __m128 b0 = _mm_loadu_ps(p + 0);
        __m128 b1 = _mm_loadu_ps(p + 4);
        __m128 b2 = _mm_loadu_ps(p + 8);
        __m128 b3 = _mm_loadu_ps(p + 12);
        if (pm->e[n].slot < 0) {
            __m128 t0 = _mm_unpacklo_ps(b0, b1);
            __m128 t1 = _mm_unpacklo_ps(b2, b3);
            __m128 t2 = _mm_unpackhi_ps(b0, b1);
            __m128 t3 = _mm_unpackhi_ps(b2, b3);
            _mm_storeu_ps(dst + 0, _mm_movelh_ps(t0, t1));
            _mm_storeu_ps(dst + 4, _mm_movehl_ps(t1, t0));
            _mm_storeu_ps(dst + 8, _mm_movelh_ps(t2, t3));
            continue;
        }
        const float *a = (const float *)(inv + 16 + 64 * pm->e[n].slot);
        __m128 a0 = _mm_loadu_ps(a + 0);
        __m128 a1 = _mm_loadu_ps(a + 4);
        __m128 a2 = _mm_loadu_ps(a + 8);
        __m128 a3 = _mm_loadu_ps(a + 12);
        _MM_TRANSPOSE4_PS(a0, a1, a2, a3);
        __m128 c0 = _mm_add_ps(
            _mm_add_ps(_mm_add_ps(_mm_mul_ps(a0, _mm_shuffle_ps(b0, b0, 0x00)),
                                  _mm_mul_ps(a1, _mm_shuffle_ps(b1, b1, 0x00))),
                       _mm_mul_ps(a2, _mm_shuffle_ps(b2, b2, 0x00))),
            _mm_mul_ps(a3, _mm_shuffle_ps(b3, b3, 0x00)));
        __m128 c1 = _mm_add_ps(
            _mm_add_ps(_mm_add_ps(_mm_mul_ps(a0, _mm_shuffle_ps(b0, b0, 0x55)),
                                  _mm_mul_ps(a1, _mm_shuffle_ps(b1, b1, 0x55))),
                       _mm_mul_ps(a2, _mm_shuffle_ps(b2, b2, 0x55))),
            _mm_mul_ps(a3, _mm_shuffle_ps(b3, b3, 0x55)));
        __m128 c2 = _mm_add_ps(
            _mm_add_ps(_mm_add_ps(_mm_mul_ps(a0, _mm_shuffle_ps(b0, b0, 0xaa)),
                                  _mm_mul_ps(a1, _mm_shuffle_ps(b1, b1, 0xaa))),
                       _mm_mul_ps(a2, _mm_shuffle_ps(b2, b2, 0xaa))),
            _mm_mul_ps(a3, _mm_shuffle_ps(b3, b3, 0xaa)));
        _mm_storeu_ps(dst + 0, c0);
        _mm_storeu_ps(dst + 4, c1);
        _mm_storeu_ps(dst + 8, c2);
    }
}
#pragma GCC pop_options

#pragma GCC push_options
#pragma GCC target("sse2,fpmath=sse")
/** Finds the pose-row entry of every bone in a part's palette pal. A horse piece has the horse's inverse binds under
    numbers of its own, so its joints alone name the entry. */
static int find_entries(const struct mesh_source *from, const u32 *pal, int entry[PART_BONES])
{
    if (!pal[0] || pal[0] > PART_BONES)
        return 14;
    for (u32 j = 0; j < pal[0]; j++) {
        if (from->bone >= 0) {
            entry[j] = from->bone;
            continue;
        }
        u32 slot, joint;
        palette_row(pal, j, from->palette->bones, &slot, &joint);
        if ((entry[j] = pe_entry_index(from->palette, from->record ? -1 : (int)slot, joint)) < 0)
            return 15;
    }
    return 0;
}
/** Builds mesh k from every part the renderer can pose, the opaque ones first. Returns 0 or an error number. */
static int pe_mesh(void *dev, int k, struct resident *b)
{
    struct mesh_source from = mesh_source(k);
    const u8 *model = from.model;
    if (!from.palette && from.bone < 0)
        return 30;
    if (!model || !RP(model, 56) || !RP(model, 52) || !RP(model, 68) || !RP(model, 84) || !RP(model, 72))
        return 7;
    const u8 *vertices = RP(model, 56), *strips = RP(model, 52), *parts = RP(model, 84), *maps = RP(model, 68),
             *colors = RP(model, 72);
    u32 nv = 0, ni = 0;
    for (u32 t = 0; t < RWORD(parts, 0); t++) {
        const struct model_part *part = (const struct model_part *)RP(parts, 4 + 4 * t);
        int format = format_of(model, t);
        if (from.bone >= 0 && format > PART_RIGID)
            return 8;
        if (format)
            nv += part->corners, ni += 3 * part->indices;
    }
    if (!nv || nv > 65535 || ni > 200000)
        return 9;
    struct pe_vertex *out = 0;
    u16 *idx = 0;
    int err = 0;
    if (R7(dev, 26)(dev, nv * sizeof(*out), 8, 0, 1, (u32)&b->vb, 0) < 0 ||
        R7(dev, 27)(dev, ni * 2, 8, 101, 1, (u32)&b->ib, 0) < 0 ||
        RC(b->vb, 11, 5)(b->vb, 0, 0, (u32)&out, 0) < 0 || RC(b->ib, 11, 5)(b->ib, 0, 0, (u32)&idx, 0) < 0)
        err = 10;
    b->vertices = b->indices = b->parts = b->opaque = 0;
    for (int blended = 0; blended < 2 && !err; blended++) {
        u32 pass_start = b->parts;
        for (u32 t = 0; t < RWORD(parts, 0) && !err; t++) {
            const struct model_part *part = (const struct model_part *)RP(parts, 4 + 4 * t);
            const int format = format_of(model, t);
            if (!format || part_blends(part->type) != blended)
                continue;
            u32 stride = RWORD(vertices, 4 + 8 * part->vertex_buffer);
            const u8 *bv = RP(vertices, 8 + 8 * part->vertex_buffer), *bi = RP(strips, 4 + 4 * part->index_buffer);
            void *v = bv ? RP(bv, 12) : 0, *i = bi ? RP(bi, 12) : 0;
            if (!v || !i || part->palette >= RWORD(maps, 0) || part->material >= RWORD(colors, 0) ||
                (part->first_corner + part->corners) * stride > RWORD(bv, 20) ||
                part->first_index + part->indices > RWORD(bi, 24)) {
                err = 12;
                break;
            }
            const float *color = (const float *)(colors + 16 + 64 * part->material);
            struct surface *prev = b->parts > pass_start ? b->range + b->parts - 1 : NULL;
            int merge = prev && (color == prev->color || memcmp(color, prev->color, 48) == 0);
            if (!merge && b->parts >= sizeof b->range / sizeof *b->range) {
                err = 12;
                break;
            }
            const u8 *src = 0;
            const u16 *strip = 0;
            const u32 *pal = (const u32 *)RP(maps, 4 + 4 * part->palette);
            int entry[PART_BONES];
            err = find_entries(&from, pal, entry);
            if (!err && RC(v, 11, 5)(v, 0, 0, (u32)&src, 16) < 0)
                err = 11;
            else if (!err) {
                struct hung_cloth hung;
                if (format == PART_CLOTH && find_cloth(model, t, &hung))
                    err = copy_cloth(part, (const struct cloth_corner *)src, &hung, entry, pal[0], out + b->vertices);
                else
                    err = copy_corners(part, src, stride, entry, pal[0], out + b->vertices);
                RC(v, 12, 1)(v);
            }
            if (!err && RC(i, 11, 5)(i, 0, 0, (u32)&strip, 16) < 0)
                err = 11;
            else if (!err) {
                int added = copy_strip(part, strip, (int)b->vertices - (int)part->first_corner, idx + b->indices);
                RC(i, 12, 1)(i);
                if (added < 0)
                    err = 13;
                else if (added > 0) {
                    if (merge)
                        prev->length += added;
                    else
                        b->range[b->parts++] = (struct surface){b->indices, added, color};
                    b->indices += added;
                }
            }
            b->vertices += part->corners;
        }
        if (!blended)
            b->opaque = b->parts;
    }
    if (!err && !b->indices)
        err = 19;
    if (out)
        RC(b->vb, 12, 1)(b->vb);
    if (idx)
        RC(b->ib, 12, 1)(b->ib);
    if (err)
        drop_gpu(&b->vb), drop_gpu(&b->ib);
    return err;
}
#pragma GCC pop_options
/** The root of a model at a frame of a clip, and where its hip is from there. */
struct body_sample {
    float root[16] __attribute__((aligned(16)));
    float hip[3];
    unsigned model;
    const u8 *entry, *skeleton;
    u32 clip;
    float frame;
};
/** What one lane of the walk owns. Lane 0 is the game thread's. rotations holds upright bodies' rotations by yaw, for
    units anywhere: no position may go into one. */
enum { WALK_LANES = 3, BODY_BUCKETS = 2048, BODY_WAYS = 4 };
struct walk_scratch {
    struct pose_scratch pose;
    u8 actor[0x1948] __attribute__((aligned(16)));
    u8 entry[36];
    struct {
        float yaw;
        int valid;
        float rotation[16] __attribute__((aligned(16)));
    } rotations[256];
    struct {
        unsigned key[BODY_WAYS];
        struct body_sample body[BODY_WAYS];
    } samples[BODY_BUCKETS];
    u8 next[BODY_BUCKETS];
};
static struct walk_scratch walkers[WALK_LANES];
static void forget_body_samples(void)
{
    for (unsigned i = 0; i < WALK_LANES; i++)
        memset(walkers[i].samples, 0, sizeof walkers[i].samples);
}
/** The posed hip's world position, into out. Returns 0, or an error code with out unchanged. */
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
    unsigned angle;
    memcpy(&angle, euler + 1, 4);
    unsigned slot = (angle * 2654435761u) >> 24;
    int upright = euler[0] == 0 && euler[2] == 0 && pos[3] == 1;
    if (upright && scratch->rotations[slot].valid && scratch->rotations[slot].yaw == euler[1]) {
        memcpy(root, scratch->rotations[slot].rotation, 48);
    } else {
        const float rotation_only[4] = {0, 0, 0, 1};
        ((void (*)(float *, const float *, const float *))0x41e7c0)(root, euler, upright ? rotation_only : pos);
        mul(root, (const void *)0x140a2f0, root);
        if (upright) {
            scratch->rotations[slot].valid = 1;
            scratch->rotations[slot].yaw = euler[1];
            memcpy(scratch->rotations[slot].rotation, root, 48);
        }
    }
    if (upright)
        memcpy(root + 12, pos, 16);
    /* 0x622960 and 0x6206E0 multiply in this order, and another order rounds differently. Other skeletons need the
       whole hierarchy. */
    if (hip > 1 || (RWORD(RP(skel, 0), 0) & 0xfffe) || (hip && RWORD(RP(skel, 4), 0x3c))) {

        if (!pe_eval_at(&scratch->pose, model, set, e, clip, frame, NULL, root))
            return 3;
        memcpy(out, scratch->pose.mats[hip] + 12, 16);
        return 0;
    }
    unsigned bits;
    memcpy(&bits, &frame, sizeof bits);
    unsigned key = bits ^ (bits >> 16) ^ (bits >> 7) ^ (model * 65537u) ^ (clip >> 4);
    unsigned index = (key * 2654435761u) >> (32 - __builtin_ctz(BODY_BUCKETS));
    unsigned *keys = scratch->samples[index].key;
    struct body_sample *b = scratch->samples[index].body;
    for (unsigned w = 0; w < BODY_WAYS; w++, b++)
        if (keys[w] == key && b->entry == e && b->clip == clip && b->model == model && b->frame == frame &&
            b->skeleton == skel) {
            goto place;
        }
    {
        unsigned way = scratch->next[index]++ % BODY_WAYS;
        b = scratch->samples[index].body + way;
        if (!pe_eval_at(&scratch->pose, model, set, e, clip, frame, NULL, NULL))
            return 3;
        keys[way] = key;
        *b = (struct body_sample){.model = model, .entry = e, .skeleton = skel, .clip = clip, .frame = frame};
        memcpy(b->root, scratch->pose.mats[0], sizeof b->root);
        memcpy(b->hip, scratch->pose.mats[hip] + 12, sizeof b->hip);
    }
place:
    mul(root, b->root, root);
    if (hip) {
        const float place[16] __attribute__((aligned(16))) = {[12] = b->hip[0], b->hip[1], b->hip[2], 1};
        mul(root, place, root);
    }
    memcpy(out, root + 12, 16);
    return 0;
}
/** How many frames the idle clip of a squad's member has, at least 1. */
__attribute__((target("sse2,fpmath=sse")))
static unsigned pe_idle_length(unsigned squad, unsigned slot)
{
    const u8 *cast = member_cast(SQUAD(squad), slot);
    unsigned model, set;
    if (!cast)
        return 1;
    pe_resolve(cast, &model, &set);
    float last = pe_last_frame(set, 0);
    return last >= 0 ? (unsigned)(int)last + 1 : 1;
}

/** The frame of a clip that loops at last + 1; 0 for a negative last. */
static float pe_wrap(float frame, float last)
{
    return last < 0 ? 0 : __builtin_fmodf(frame, last + 1);
}

static int pe_body_point(struct walk_scratch *scratch, unsigned model, unsigned set, unsigned motion, float frame,
                         const float *euler, const float *pos, float *out)
{
    set = pe_set_of(set);
    const u8 *e = pe_entry_of(set, motion);
    if (!e || model > HORSE_MODEL)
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
/** The motion a soldier was busy in at the despawn, played on without its actor: the pose and the height move, x and z
    hold. It ends where the game would decide or roll the next motion, and never rolls. queued is a motion + 1, or 0, and
    dt how many 60 Hz periods a step takes him on. plays_on: something else decides for him, so he plays each motion to
    its last frame, and feet is how far below his root he reaches in a dive. drawn: a motion of a drawn
    fight, which no real character may go on with, as his blow would hit. */
struct pe_busy {
    u8 active, end, airborne, plays_on, drawn;
    u16 model, set, motion, queued;
    u32 loops;
    float frame, rate, dt;
    float y, v, ground, thrown, feet;
};
enum { PE_BUSY_IDLE = 1, PE_BUSY_DECISION, PE_BUSY_HOLD, PE_BUSY_BODYLAND, PE_BUSY_REFUSED, PE_BUSY_WALK };

/* The chooser's idle motions, 0x6CE998. */
static int pe_idle_motion(unsigned motion)
{
    return motion == 0 || motion - 0x73 < 3;
}
/* As 0x403930. */
static int pe_generic_set(unsigned set)
{
    return set < 0x30 || set == 0x4e || set == 0x5e || set - 0x60 < 0xc || set - 0x4f < 4;
}
/** Whether a set has the motion of entry e, and has it loaded (0x4089E0). */
static int pe_has_motion(unsigned set, const u8 *e)
{
    return e && *(const short *)(e + 2) != -1 &&
           (!(RWORD(e, 0x20) & 0x80000000) || (RWORD(0x8f3074 + set * 0x14d8, 0) & 1));
}
/** Starts a motion as 0x4089E0 does, with the change to it in blend. Returns 0 when the set lacks it. */
static int pe_busy_start(struct pe_busy *b, struct pose_blend *blend, unsigned motion)
{
    const u8 *e = pe_entry_of(b->set, motion), *from = pe_entry_of(b->set, b->motion), *r;
    if (!pe_has_motion(b->set, e))
        return 0;
    start_blend(blend, b->set, b->motion, b->frame, motion, b->v);
    r = RP(e, 0x18);
    /* A man thrown to the ground bounces: motions 0x34 to 0x37 leave it again (0x408D66). */
    if (motion - 0x34 < 4) {
        int hard = motion >= 0x36;
        b->airborne = 1, b->v = hard ? 7 : 5, b->thrown *= hard ? .75f : .5f;
    }
    /* A blow struck in the air stops his rise or halves it (0x405C00). */
    if (r && from && (RWORD(from, 0x1c) & 0x20) && (RWORD(r, 0x30) & 0x81))
        b->v = (RWORD(r, 0x30) & 1) || b->v <= 0 ? 0 : b->v * .5f;
    b->motion = (u16)motion, b->frame = r && (RWORD(r, 0x30) & 0x800000) ? (float)r[5] : 0, b->rate = 1, b->loops = 0;
    return 1;
}
/** The change that actor a is in. */
static struct pose_blend blend_of(const u8 *a)
{
    const u8 *slot = RP(a, 0xea4);
    if (!slot || !(*(const float *)(slot + 0x180) > 0))
        return (struct pose_blend){0};
    return (struct pose_blend){RWORD(slot, 0x190), *(const float *)(slot + 0x18c), *(const float *)(slot + 0x17c),
                               *(const float *)(slot + 0x180)};
}
/** Records the motion of actor a. Returns 0 when the walkers play it themselves (0 to 5). */
static int pe_busy_capture(const u8 *a, struct pe_busy *b)
{
    memset(b, 0, sizeof *b);
    if (!RP(a, 0xe98) || !RP(a, 0x18cc) || RWORD(a, 0xea0) >= 146)
        return 0;
    unsigned motion = motion_index(a);
    if (motion <= 5)
        return 0;
    const u8 *q = RP(a, 0x18d4);
    b->model = (u16)RWORD(a, 0xea0), b->set = RP(a, 0xe98)[0x1c], b->motion = (u16)motion;
    b->queued = q ? (u16)((q - RP(RP(a, 0xe98), 8)) / 36 + 1) : 0;
    b->frame = *(const float *)(a + 0x18d8), b->rate = *(const float *)(a + 0x18f0), b->loops = RWORD(a, 0x18dc);
    b->dt = 1;
    b->airborne = !!(RWORD(a, 0x1938) & 2);
    b->y = *(const float *)(a + 0x44), b->v = *(const float *)(a + 0x18e0), b->ground = *(const float *)(a + 0x130);
    b->thrown = *(const float *)(a + 0x18e8);
    b->active = 1;
    return 1;
}
static void pe_busy_finish(struct pe_busy *b, int why)
{
    b->active = 0, b->end = (u8)why;
}
/* The chooser with no commands (0x40D300), the frame step (0x40D3A0) and the fall (0x40F930). */
static void pe_busy_step(struct pe_busy *b, struct pose_blend *blend)
{
    const u8 *e = pe_entry_of(b->set, b->motion), *r;
    if (!e) {
        pe_busy_finish(b, PE_BUSY_REFUSED);
        return;
    }
    unsigned m = b->motion;
    r = RP(e, 0x18);
    if (r && *(const short *)(r + 0x26) > 0) {
        if (!b->plays_on && b->frame >= *(const short *)(r + 0x26)) {
            pe_busy_finish(b, PE_BUSY_DECISION);
            return;
        }
    } else if (!b->plays_on && ((m >= 1 && m <= 10) || (m >= 0x8d && m <= 0x8f) || m == 0x6d)) {
        pe_busy_finish(b, PE_BUSY_IDLE);
        return;
    } else if (!b->plays_on && (m == 0xb || (m >= 0x48 && m <= 0x4c) || (m == 0x24 && b->loops > 3) ||
                                ((m == 0x38 || m == 0x39) && b->loops >= 6))) {
        if (!pe_busy_start(b, blend, m == 0xb ? 0xc : m == 0x24 ? 0x3e : m == 0x38 ? 0x6f : m == 0x39 ? 0x71 : 0x4d))
            pe_busy_finish(b, PE_BUSY_REFUSED);
        return;
    }
    float s = b->rate * b->dt;
    if (!step_blend(blend, s)) {
        float last = pe_last_frame(b->set, m);
        unsigned next = *(const u16 *)(e + 4);
        b->frame += s;
        if (last >= 0 && (RWORD(e, 0x20) & 0x40)) {
            if (b->loops >= 4) {
                if (!pe_busy_start(b, blend, next))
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
                if (!pe_busy_start(b, blend, to))
                    pe_busy_finish(b, PE_BUSY_REFUSED);
            }
        }
    }
    if (b->airborne) {
        e = pe_entry_of(b->set, b->motion);
        int floats = e && (RWORD(e, 0x20) & 0x800);
        if (!e || (floats && !b->plays_on)) {
            pe_busy_finish(b, PE_BUSY_BODYLAND);
            return;
        }
        float g = floats ? 0 : *(const float *)(e + 0x14), dt = b->dt;
        b->y = b->y - dt * b->v;
        b->v = b->v - g * dt;
        int fast = floats;
        if (b->v < -25.0) {
            if (b->v <= -30.0)
                b->v = -30.0f;
            fast = 1;
        }
        /* In a dive his body comes down and not his root (0x40FA73). */
        if (floats ? b->y + b->feet > b->ground : b->v < -9.99999975e-6f && b->ground + 1e-5 < b->y) {
            float v = b->v;
            b->y = b->ground, b->airborne = 0, b->v = 0;
            if (!(RWORD(e, 0x1c) & 0x40)) {
                unsigned mm = b->motion, land;
                int generic = pe_generic_set(b->set), stays = 0;
                if (RWORD(e, 0x1c) & 0x800)
                    stays = mm == 0x76 || mm == 0x77,
                    land = b->thrown < 14.0 && v > -20.0f ? (mm == 0x34   ? 0x38
                                                             : mm == 0x35 ? 0x39
                                                                          : 0x34 | ((RWORD(e, 0x1c) >> 24) & 1))
                                                          : 0x36 | ((RWORD(e, 0x1c) >> 24) & 1);
                else
                    land = mm == 0x84                               ? 0x85
                           : generic && (mm == 0xa6 || mm == 0xa7)  ? 0xa8
                           : generic && mm == 0xd2                  ? 0xd3
                           : fast && b->model == 8 && mm == 0xd1    ? 0xd3
                           : !generic && (mm == 0xaf || mm == 0xb0) ? 0xb1
                           : mm == 0xb3                             ? 0xb4
                           : fast                                   ? 0xf
                                                                    : 0xe;
                if (!stays && !pe_busy_start(b, blend, land))
                    pe_busy_finish(b, PE_BUSY_REFUSED);
            }
        }
    }
    if (b->active && b->motion == 0)
        pe_busy_finish(b, PE_BUSY_IDLE);
}
