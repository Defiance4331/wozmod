#ifndef WOZMOD_MUSOU_DRAW_H
#define WOZMOD_MUSOU_DRAW_H
#include "club_fit.h"

typedef long (__stdcall *grip_draw_fn)(void *, u32, u32, u32, u32, u32, u32);
typedef long (__stdcall *grip_create_fn)(void *, u32, u32, u32, u32, void **, void *);
struct grip_stream {
    u32 count, primitives, tier, hash, changes;
    const struct grip_edit *edits;
    void *device, *source, *copy;
    int used;
};

#define GRIP_STREAM(n, faces, tier) {n, faces, tier, GRIP_HASH_##n, \
    sizeof grip_edits_##n / sizeof *grip_edits_##n, grip_edits_##n, NULL, NULL, NULL, 0}
static struct grip_stream grip_streams[] = {
    GRIP_STREAM(178, 394, 2), GRIP_STREAM(632, 944, 2), GRIP_STREAM(665, 1356, 4)
};
#undef GRIP_STREAM

static void grip_drop(struct grip_stream *s)
{
    if (s->copy) {
        COM(s->copy, UNKNOWN_RELEASE, 1)(s->copy);
        COM(s->source, UNKNOWN_RELEASE, 1)(s->source);
        s->copy = s->source = s->device = NULL;
    }
}

static int grip_active(u32 player)
{
    const u8 *actor = GRIP_PLAYER(player);
    return grip_actions[player] && (actor[0x17e8] & 2) && *(const u32 *)(actor+0xea0) == 93
        && *(const u32 *)(actor+0x18cc) == grip_actions[player];
}

static void grip_frame(void *device, int reset)
{
    for (u32 p = 0; p < 2; p++)
        if (!grip_active(p))
            grip_actions[p] = 0;
    for (u32 i = 0; i < 3; i++) {
        struct grip_stream *s = grip_streams + i;
        if (s->device == device) {
            if (reset || !s->used)
                grip_drop(s);
            s->used = 0;
        }
    }
}

/** Points s->copy at a fitted copy of vb, without writing vb, which other instances share. Returns 0 when vb does not
    hold the club s has edits for. */
static int grip_copy(struct grip_stream *s, void *device, void *vb)
{
    u32 *src, bytes = s->count * 36, hash = 2166136261u;
    float *dst;
    void *copy = NULL;
    grip_create_fn create = (grip_create_fn)(*(void ***)device)[DEVICE_CREATE_VERTEX_BUFFER];
    if (s->device == device && s->source == vb)
        return 1;
    grip_drop(s);
    if (COM(vb, BUFFER_LOCK, 5)(vb, 0, bytes, (u32)&src, 16) < 0)
        return 0;
    for (u32 i = 0; i < s->count; i++)
        for (u32 j = 0; j < 3; j++)
            hash = (hash ^ src[9*i+j]) * 16777619u;
    if (hash == s->hash && create(device, bytes, 8, 0, 0, &copy, NULL) >= 0) {
        if (COM(copy, BUFFER_LOCK, 5)(copy, 0, bytes, (u32)&dst, 0) >= 0) {
            memcpy(dst, src, bytes);
            for (u32 i = 0; i < s->changes; i++) {
                const struct grip_edit *edit = s->edits + i;
                for (u32 j = 0; j < 3; j++)
                    dst[9*edit->vertex+j] += edit->offset[j];
            }
            if (COM(copy, BUFFER_UNLOCK, 1)(copy) >= 0) {
                COM(vb, UNKNOWN_ADD_REF, 1)(vb);
                s->source = vb, s->device = device, s->copy = copy;
            }
        }
        if (!s->copy)
            COM(copy, UNKNOWN_RELEASE, 1)(copy);
    }
    COM(vb, BUFFER_UNLOCK, 1)(vb);
    return s->copy != NULL;
}

/** Whether the draw now set up is a player's own club. Another copy of the same officer can fight beside the player, so
    the vertex shader's c0 to c2 must equal the player's socket matrix. */
static int grip_owner(void *device, u32 tier)
{
    for (u32 player = 0; player < 2; player++) {
        const u8 *actor = GRIP_PLAYER(player);
        u32 constants[12], j;
        if (!grip_active(player) || *(const u16 *)(actor+0x1994) != 427 + tier)
            continue;
        const u32 *bones = *(const u32 **)(actor+0x170);
        if (!bones || COM(device, DEVICE_GET_VERTEX_SHADER_CONSTANT_F, 4)(device, 0, (u32)constants, 3) < 0)
            continue;
        for (j = 0; j < 12; j++)
            if (constants[j] != bones[37*16 + (j%4)*4 + j/4])
                break;
        if (j == 12)
            return 1;
    }
    return 0;
}

static long __stdcall grip_draw(void *d, u32 type, u32 base, u32 first, u32 count, u32 start, u32 prim)
{
    grip_draw_fn draw = REAL(grip_draw_fn, d, DEVICE_DRAW_INDEXED_PRIMITIVE);
    if (type == 5 && !base && !first && !start && (grip_actions[0] || grip_actions[1])) {
        for (u32 i = 0; i < 3; i++) {
            struct grip_stream *s = grip_streams + i;
            u32 offset, stride;
            void *vb = NULL;
            if (count != s->count || prim != s->primitives || !grip_owner(d, s->tier))
                continue;
            if (COM(d, DEVICE_GET_STREAM_SOURCE, 5)(d, 0, (u32)&vb, (u32)&offset, (u32)&stride) < 0 || !vb)
                break;
            if (!offset && stride == 36 && grip_copy(s, d, vb)
                && COM(d, DEVICE_SET_STREAM_SOURCE, 5)(d, 0, (u32)s->copy, 0, stride) >= 0) {
#ifdef WOZMOD_EARLY_Z_H
                ez_flush_rs(d, 0, 0);
                if (ez_cur_ps_valid)
                    ez_flush_ps(d, ez_cur_ps);
#endif
#ifdef WOZMOD_CONST_CACHE_H
                const_cache_flush_constants(d);
#endif
                long result = draw(d, type, base, first, count, start, prim);
                long restore = COM(d, DEVICE_SET_STREAM_SOURCE, 5)(d, 0, (u32)vb, 0, stride);
#ifdef ENRT_TEST
                if (!s->used)
                    note_value("True Musou fitted stream", count);
#endif
                s->used = 1;
                COM(vb, UNKNOWN_RELEASE, 1)(vb);
                return restore < 0 ? restore : result;
            }
            COM(vb, UNKNOWN_RELEASE, 1)(vb);
            break;
        }
    }
    return ez_draw_indexed(d, (ez_dip_fn)draw, type, (int)base, first, count, start, prim);
}
#endif
