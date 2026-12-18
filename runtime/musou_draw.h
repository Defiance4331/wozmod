#ifndef WOZMOD_MUSOU_DRAW_H
#define WOZMOD_MUSOU_DRAW_H
#include "club_fit.h"

/* Gyuki's fist has no separately weighted fingers. Two of his handles
   need a fitted cross section. A replacement vertex buffer lives only
   while that club is being drawn. Neither the original mesh nor the
   buffer shared by other instances is ever written. */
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
        COM(s->copy, 8, 1)(s->copy);
        COM(s->source, 8, 1)(s->source);
        s->copy = s->source = s->device = NULL;
    }
}

/* Retire the action as soon as this player changes character, leaves
   the battle or switches moves. Paused frames may reuse the same pose. */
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

/* IDirect3DVertexBuffer9::Lock, Unlock. Validate the positions, not
   just the draw size, before applying any vertex-indexed edits. */
static int grip_copy(struct grip_stream *s, void *device, void *vb)
{
    u32 *src, bytes = s->count * 36, hash = 2166136261u;
    float *dst;
    void *copy = NULL;
    grip_create_fn create = (grip_create_fn)(*(void ***)device)[26];
    if (s->device == device && s->source == vb)
        return 1;
    grip_drop(s);
    if (COM(vb, 44, 5)(vb, 0, bytes, (u32)&src, 16) < 0)
        return 0;
    for (u32 i = 0; i < s->count; i++)
        for (u32 j = 0; j < 3; j++)
            hash = (hash ^ src[9*i+j]) * 16777619u;
    if (hash == s->hash && create(device, bytes, 8, 0, 0, &copy, NULL) >= 0) {
        if (COM(copy, 44, 5)(copy, 0, bytes, (u32)&dst, 0) >= 0) {
            memcpy(dst, src, bytes);
            for (u32 i = 0; i < s->changes; i++) {
                const struct grip_edit *edit = s->edits + i;
                for (u32 j = 0; j < 3; j++)
                    dst[9*edit->vertex+j] += edit->offset[j];
            }
            if (COM(copy, 48, 1)(copy) >= 0) {
                COM(vb, 4, 1)(vb);
                s->source = vb, s->device = device, s->copy = copy;
            }
        }
        if (!s->copy)
            COM(copy, 8, 1)(copy);
    }
    COM(vb, 48, 1)(vb);
    return s->copy != NULL;
}

/* A player can be fighting another copy of the same officer. Match the
   exact socket matrix in the vertex shader, including world position. */
static int grip_owner(void *device, u32 tier)
{
    for (u32 player = 0; player < 2; player++) {
        const u8 *actor = GRIP_PLAYER(player);
        u32 constants[12], j;
        if (!grip_active(player) || *(const u16 *)(actor+0x1994) != 427 + tier)
            continue;
        const u32 *bones = *(const u32 **)(actor+0x170);
        if (!bones || COM(device, 95*4, 4)(device, 0, (u32)constants, 3) < 0)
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
    grip_draw_fn draw = REAL(grip_draw_fn, d, 82);
    if (type == 5 && !base && !first && !start && (grip_actions[0] || grip_actions[1])) {
        for (u32 i = 0; i < 3; i++) {
            struct grip_stream *s = grip_streams + i;
            u32 offset, stride;
            void *vb = NULL;
            if (count != s->count || prim != s->primitives || !grip_owner(d, s->tier))
                continue;
            if (COM(d, 101*4, 5)(d, 0, (u32)&vb, (u32)&offset, (u32)&stride) < 0 || !vb)
                break;
            if (!offset && stride == 36 && grip_copy(s, d, vb)
                && COM(d, 100*4, 5)(d, 0, (u32)s->copy, 0, stride) >= 0) {
                long result = draw(d, type, base, first, count, start, prim);
                long restore = COM(d, 100*4, 5)(d, 0, (u32)vb, 0, stride);
#ifdef ENRT_TEST
                if (!s->used)
                    note("True Musou fitted stream", count);
#endif
                s->used = 1;
                COM(vb, 8, 1)(vb);
                return restore < 0 ? restore : result;
            }
            COM(vb, 8, 1)(vb);
            break;
        }
    }
    return draw(d, type, base, first, count, start, prim);
}
#endif
