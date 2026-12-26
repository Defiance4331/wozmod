#include "ground_batch.h"
#include "ground_set.h"

/* 0x523FD0 fills two of these rings for each of three terrain layers, after the water, which may already occupy one. */
struct ground_ring {
    void *buffer;
    u8 *base, *end, *last, *next;
    struct ground_command *commands, *limit, *cursor;
};
_Static_assert(sizeof(struct ground_ring) == 32, "terrain ring stride");
_Static_assert(sizeof(struct ground_command) == 16, "terrain command stride");
#define GROUND_CELLS (GROUND_SIDE * GROUND_SIDE)
#define GROUND_QUAD_BYTES (4 * 36)
#define GROUND_SETS 3

#include "terrain_emit.h"

#define GROUND_SCENE ((u8 *)0xC884E8)
#define GROUND_BOUNDS (GROUND_SCENE + 0x5384)
/** The set of six rings the game fills now. A draw steps it on to the next one (0x5B4C94). */
#define GROUND_SET (*(u32 *)(GROUND_SCENE + 0x5140))

_Static_assert(VISIBILITY_LIMITS >= VISIBILITY_GRID + 2 * sizeof(((struct ground_key *)0)->grid),
               "the limits lie past both views' grids");
static struct ground_set ground_sets[GROUND_SETS];
/** ground_open: the open rings hold the tiles of their set's key and nothing else. */
static int ground_extended, ground_layers_done, ground_open;
static void *ground_ib, *ground_ibs[18], *ground_device;
static u32 ground_ring_gen[18], ground_ib_gen[18];
static unsigned ground_ib_count[18];
static u8 ground_ring_opaque[18];

/** CPU copy of the latest terrain_emit vertices so the other two rotating sets copy without re-emitting or re-sorting. */
static u8 *ground_shadow[6];
static unsigned ground_shadow_cap[6], ground_shadow_count[6];
static int ground_shadow_set = -1;

typedef u32 (__stdcall *ground_release_fn)(void *);
typedef long (__stdcall *ground_create_fn)(void *, u32, u32, u32, u32, void **, void *);
typedef long (__stdcall *ground_set_fn)(void *, void *);
typedef long (__stdcall *ground_get_fn)(void *, void **);
typedef long (__stdcall *ground_draw_fn)(void *, u32, int, u32, u32, u32, u32);

static void *ring_resize(void *old, unsigned size)
{
    return old ? HeapReAlloc(GetProcessHeap(), 0, old, size) : HeapAlloc(GetProcessHeap(), 0, size);
}
static struct ring_upload rings = {ring_resize, GROUND_RING_ROOM};
/** The engine's record of a ring's vertex buffer, one field before the ring's base. It locks size bytes, takes the
    ring's end from size after the Lock (0x5B3FA7), and makes the buffer again at size after a Reset. */
struct ground_buffer {
    u32 stock[3];
    void *buffer;
    u32 more, size;
};
#define GROUND_BUFFER(field) (((struct ground_buffer **)(field))[-1])

static struct ground_ring *ground_ring(unsigned set, unsigned index);

/** A larger buffer for an open ring that holds used bytes, in place of the one it had. */
static void ring_grow(struct ru_slot *s, u32 used)
{
    typedef long(__stdcall *create_fn)(void *, u32, u32, u32, u32, void **, void *);
    static int noted;
    struct ground_buffer *g = GROUND_BUFFER(s->field);
    u32 desc[6] = {0}, size = (used + used / 4 + 0xFFFF) & ~0xFFFFu;
    void *device = 0, *larger = 0;
    long result;
    COM(s->buffer, RU_DESC, 2)(s->buffer, (u32)desc);
    g->size = desc[4];
    if (used <= desc[4] || COM(s->buffer, BUFFER_GET_DEVICE, 2)(s->buffer, (u32)&device) < 0)
        return;
    size = size < GROUND_RING_ROOM ? size : GROUND_RING_ROOM;
    result = ((create_fn)(*(void ***)device)[DEVICE_CREATE_VERTEX_BUFFER])(device, size, desc[2], desc[5], desc[3],
                                                                           &larger, 0);
    COM(device, UNKNOWN_RELEASE, 1)(device);
    if (result < 0) {
        if (!noted)
            noted = 1, note_value("ground ring: not grown, part of the ground is missing", (u32)result);
        return;
    }
    COM(s->buffer, UNKNOWN_RELEASE, 1)(s->buffer);
    g->buffer = s->buffer = larger, g->size = size;
}

static long __stdcall ring_lock(void *buffer, u32 offset, u32 size, void **out, u32 flags)
{
    static int noted;
    u32 used;
    long r = ru_lock(&rings, buffer, size, out, flags);
    /* All six ring Locks push offset 0 (0x5B3F99 to 0x5B42ED). */
    (void)offset;
    ground_open = 0;
    if (rings.full && !noted)
        noted = 1, note_value("ground rings: a ring locked in place, with no room for its copy", rings.full);
    if (r >= 0 && ru_open(&rings, buffer, &used))
        GROUND_BUFFER(out)->size = GROUND_RING_ROOM;
    else if (GROUND_SET < GROUND_SETS)
        ground_sets[GROUND_SET].valid = 0;
    return r;
}

static long __stdcall ring_unlock(void *buffer)
{
    u32 used;
    long result;
    struct ru_slot *s = ru_open(&rings, buffer, &used);
    if (!s) {
        u32 at = GROUND_SET;
        if (at < GROUND_SETS) {
            for (unsigned i = 0; i < 6; i++)
                if (ground_ring(at, i)->buffer && *(void **)((u8 *)ground_ring(at, i)->buffer + 0xc) == buffer) {
                    ground_ring_gen[at + 3 * i]++;
                    break;
                }
        }
        return ru_unlock(&rings, buffer);
    }
    struct ground_buffer *g = GROUND_BUFFER(s->field);
    ring_grow(s, used);
    result = ru_unlock(&rings, s->buffer);
    if (used) {
        u32 at = GROUND_SET;
        if (at < GROUND_SETS) {
            for (unsigned i = 0; i < 6; i++)
                if (ground_ring(at, i)->buffer == g) {
                    ground_ring_gen[at + 3 * i]++;
                    break;
                }
            ground_open &= result >= 0 && used <= g->size;
            ground_sets[at].valid = ground_open;
            if (!ground_open && ground_shadow_set == (int)at)
                ground_shadow_set = -1;
        }
    }
    return result;
}

static void ground_forget(void)
{
    for (unsigned i = 0; i < GROUND_SETS; i++)
        ground_sets[i].valid = 0;
    ground_shadow_set = -1;
    memset(ground_ring_opaque, 0, sizeof ground_ring_opaque);
    for (unsigned i = 0; i < 18; i++)
        ground_ring_gen[i]++;
}

/** Call before a device Reset, which drops what the buffers hold. */
static void ground_release(void)
{
    ground_forget();
    if (ground_ib)
        RU_METHOD(ground_release_fn, ground_ib, 2)(ground_ib);
    for (unsigned i = 0; i < 18; i++) {
        if (ground_ibs[i])
            RU_METHOD(ground_release_fn, ground_ibs[i], 2)(ground_ibs[i]);
        ground_ibs[i] = NULL;
        ground_ib_gen[i] = 0;
        ground_ib_count[i] = 0;
    }
    ground_ib = ground_device = NULL;
}

/** Call when a stage loads: the stage's cells, tiles and colours change only there (0x5245C0, 0x523830). */
static void ground_stage(int extended)
{
    ground_extended = extended;
    ground_layers_done = 0;
    ground_forget();
}

static struct ground_ring *ground_ring(unsigned set, unsigned index)
{
    return (struct ground_ring *)(GROUND_SCENE + 0x5144) + set + 3 * index;
}

/** The texture 0x522190 leaves out on this stage. */
static unsigned ground_skipped(void)
{
    if (*(u32 *)0xC25878)
        return *(u32 *)0xC25878;
    switch (*(u32 *)0x801AA4) {
    case 3: case 0x1c: return 0xb;
    case 5: case 0x1e: return 0xe;
    case 0xb: case 0xf: case 0x4e: return 9;
    case 0x39: return 0xd;
    case 0x4c: return 10;
    }
    return 0;
}

/** Which of the three scales at 0x79A8C8 and biases at 0x79A8BC 0x522635 picks for the stage's kind. */
static unsigned ground_light(void)
{
    switch ((*(const u8 **)0x9C8FC4)[*(u32 *)0x801AA0 * 0x26 + 2]) {
    case 0x25: case 0x7a: return 1;
    case 0x24: case 0x35: case 0x79: case 0x8a: return 2;
    }
    return 0;
}

/** Closes the open, empty rings of a set and gives it back the tiles its buffers and commands still hold. The engine
    passes over a ring without a base, so it neither uploads nor sorts them again (0x5B77B0). */
static void ground_keep(unsigned at)
{
    for (unsigned i = 0; i < 6; i++) {
        struct ground_ring *r = ground_ring(at, i);
        ring_unlock(*(void **)((u8 *)r->buffer + 0xc));
        r->base = r->end = r->last = r->next = NULL;
        r->cursor = r->commands + ground_sets[at].count[i];
    }
}

/** Saves the emitted vertex bytes of set at so the other rotating sets can reuse them without re-running terrain_emit
    when the view stays unchanged. */
static void ground_save_shadow(unsigned at)
{
    ground_shadow_set = -1;
    for (unsigned i = 0; i < 6; i++) {
        const struct ground_ring *r = ground_ring(at, i);
        unsigned n = (unsigned)(r->cursor - r->commands);
        unsigned bytes = n * GROUND_QUAD_BYTES;
        if (bytes > ground_shadow_cap[i]) {
            u8 *next = ring_resize(ground_shadow[i], bytes);
            if (!next)
                return;
            ground_shadow[i] = next;
            ground_shadow_cap[i] = bytes;
        }
        if (bytes)
            memcpy(ground_shadow[i], r->base, bytes);
        ground_shadow_count[i] = n;
    }
    ground_shadow_set = (int)at;
}

/** Copies the saved vertices and already-sorted commands from ground_shadow_set into set at when every ring fits. */
static int ground_copy_shadow(unsigned at)
{
    unsigned src = (unsigned)ground_shadow_set;
    for (unsigned i = 0; i < 6; i++) {
        const struct ground_ring *r = ground_ring(at, i);
        const struct ground_ring *s = ground_ring(src, i);
        unsigned n = ground_shadow_count[i];
        if (s->base || (unsigned)(s->cursor - s->commands) != n)
            return 0;
        if ((u32)(r->end - r->base) < n * GROUND_QUAD_BYTES || (unsigned)(r->limit - r->commands) < n)
            return 0;
    }
    struct ground_set *dst = ground_sets + at;
    memcpy(dst->box, ground_sets[src].box, sizeof dst->box);
    dst->key = ground_sets[src].key;
    dst->valid = 0;
    ground_open = 1;
    int all_ok = 1;
    for (unsigned i = 0; i < 6; i++)
        ground_ring_opaque[at + 3 * i] = ground_ring_opaque[src + 3 * i];
    for (unsigned i = 0; i < 6; i++) {
        struct ground_ring *r = ground_ring(at, i);
        const struct ground_ring *s = ground_ring(src, i);
        unsigned n = ground_shadow_count[i], bytes = n * GROUND_QUAD_BYTES;
        if (bytes) {
            memcpy(r->base, ground_shadow[i], bytes);
            memcpy(r->commands, s->commands, n * sizeof *r->commands);
        }
        r->next = r->base + bytes;
        r->last = bytes ? r->next - GROUND_QUAD_BYTES : NULL;
        dst->count[i] = n;
        long hr = ring_unlock(*(void **)((u8 *)r->buffer + 0xc));
        all_ok &= hr >= 0;
        r->base = r->end = r->last = r->next = NULL;
        r->cursor = r->commands + n;
        ground_ring_gen[at + 3 * i]++;
    }
    dst->valid = all_ok && ground_open;
    return 1;
}

/** Hook at a terrain layer's emitter (0x5225D0). Returns 1 when the game must skip it: layer 0 stands for all three. */
static int ground_layers(struct frame *f)
{
    if (f->arg[0])
        return ground_layers_done;
    unsigned view = *(u32 *)0xC0F7EC, at = GROUND_SET;
    ground_layers_done = 0;
    if (at >= GROUND_SETS || view >= 2)
        return 0;
    int alone = 1;
    for (unsigned i = 0; i < 6; i++) {
        const struct ground_ring *r = ground_ring(at, i);
        u32 used;
        if (!r->base)
            return 0;
        alone &= r->next == r->base && r->cursor == r->commands
              && ru_open(&rings, *(void **)((u8 *)r->buffer + 0xc), &used);
    }
    struct ground_set *set = ground_sets + at;
    unsigned rect = ((u32 *)0xC0FAF0)[view], skipped = ground_skipped(), light = ground_light();
    const u8 *tints = (const u8 *)0xC0F970 + view * sizeof set->key.tints;
    const u8 *grid = (const u8 *)VISIBILITY_GRID + view * sizeof set->key.grid;
    const u8 *mask = (const u8 *)0xC0FB10 + view * 5 * sizeof set->key.mask;
    /* The fade that ends the battle scene draws a set a frame, in turn, without a gather (state 8 of 0x4B0600). So a set
       always holds the tiles of its own last gather, and never lends them to another. */
    if (ground_matches(set, rect, skipped, light, tints, grid, mask, alone))
        ground_keep(at);
    else if (ground_shadow_set >= 0 && ground_shadow_set != (int)at
             && ground_matches(ground_sets + ground_shadow_set, rect, skipped, light, tints, grid, mask, alone)
             && ground_copy_shadow(at))
        ;
    else {
        set->key.rect = rect, set->key.skipped = skipped, set->key.light = light;
        memcpy(set->key.tints, tints, sizeof set->key.tints);
        memcpy(set->key.grid, grid, sizeof set->key.grid);
        memcpy(set->key.mask, mask, sizeof set->key.mask);
        const struct terrain_in in = {
            *(void **)0xC25910, *(void **)0xC25928, *(void **)0xC2592C, *(void **)0xC25930, set->key.tints,
            set->key.grid, set->key.mask, (u8 *)&set->key.rect, *(u8 *)0xC25960, set->key.skipped,
            ((float *)0x79A8C8)[set->key.light], ((float *)0x79A8BC)[set->key.light],
        };
        static const float empty[8] = {1e30f, 1e30f, 1e30f, 1, -1e30f, -1e30f, -1e30f, 1};
        memcpy(set->box, empty, sizeof empty);
        terrain_emit(&in, ground_ring(at, 0), set->box);
        for (unsigned i = 0; i < 6; i++)
            ground_ring_opaque[at + 3 * i] = alone && terrain_ring_opaque[i];
        int full = 0;
        for (unsigned i = 0; i < 6; i++) {
            const struct ground_ring *r = ground_ring(at, i);
            set->count[i] = r->cursor - r->commands;
            ground_ring_gen[at + 3 * i]++;
            if (r->end <= r->next + GROUND_QUAD_BYTES || r->cursor >= r->limit)
                full = 1;
        }
        set->valid = 0, ground_open = alone;
        if (alone && !full)
            ground_save_shadow(at);
        else if (ground_shadow_set == (int)at)
            ground_shadow_set = -1;
    }
    float *box = (float *)GROUND_BOUNDS;
    for (unsigned i = 0; i < 3; i++) {
        box[i] = set->box[i] < box[i] ? set->box[i] : box[i];
        box[i + 4] = set->box[i + 4] > box[i + 4] ? set->box[i + 4] : box[i + 4];
    }
    return ground_layers_done = 1;
}

/** Hook at 0x5B2F1B: draws one ring's tiles in batches. Returns 0, having drawn nothing, for the game to draw them. */
static int ground_draw(struct frame *f)
{
    const struct ground_ring *ring = (const struct ground_ring *)f->esi;
    const struct ground_command *cmd = ring->commands;
    if (!cmd || cmd == ring->cursor)
        return 1;
    unsigned n = ring->cursor - cmd;
    u8 *wrap = (u8 *)f->ebx, *scene = (u8 *)f->ebp;
    void *device = *(void **)(wrap + 0xc8), *shader = (void *)f->edi;
    void *textures = *(void **)(f->esp + 0x18), *old = NULL, *indices, *ib;
    if (!device || n > GROUND_CELLS)
        return 0;
    if (device != ground_device)
        ground_release();
    const struct ground_ring *base = (const struct ground_ring *)(GROUND_SCENE + 0x5144);
    u32 diff = (u32)((const u8 *)ring - (const u8 *)base);
    int idx = (diff < 18 * sizeof *ring && diff % sizeof *ring == 0) ? (int)(diff / sizeof *ring) : -1;
    if (idx >= 0) {
        if (!ground_ibs[idx]) {
            if (RU_METHOD(ground_create_fn, device, 27)(device, GROUND_CELLS * 12, 0x208, 101, 0, &ground_ibs[idx],
                                                        NULL) < 0)
                return 0;
            ground_device = device;
            ground_ib_gen[idx] = ground_ring_gen[idx] - 1;
        }
        ib = ground_ibs[idx];
        if (ground_ib_gen[idx] != ground_ring_gen[idx] || ground_ib_count[idx] != n) {
            if (RU_METHOD(ru_lock_fn, ib, RU_LOCK)(ib, 0, n * 12, &indices, RU_DISCARD) < 0)
                return 0;
            int valid = ground_indices(cmd, n, indices);
            if (RU_METHOD(ru_unlock_fn, ib, RU_UNLOCK)(ib) < 0 || !valid)
                return 0;
            ground_ib_gen[idx] = ground_ring_gen[idx];
            ground_ib_count[idx] = n;
        }
    } else {
        if (!ground_ib) {
            if (RU_METHOD(ground_create_fn, device, 27)(device, GROUND_CELLS * 12, 0x208, 101, 0, &ground_ib, NULL) < 0)
                return 0;
            ground_device = device;
        }
        ib = ground_ib;
        if (RU_METHOD(ru_lock_fn, ib, RU_LOCK)(ib, 0, n * 12, &indices, RU_DISCARD) < 0)
            return 0;
        int valid = ground_indices(cmd, n, indices);
        if (RU_METHOD(ru_unlock_fn, ib, RU_UNLOCK)(ib) < 0 || !valid)
            return 0;
    }
    if (wrap[0x65])
        ((void (__thiscall *)(void *))0x606000)(wrap);
    ((void (__thiscall *)(void *))0x6057E0)(wrap);
    if (RU_METHOD(ground_get_fn, device, 105)(device, &old) < 0)
        return 0;
    ground_set_fn bind = RU_METHOD(ground_set_fn, device, 104);
    int bound = bind(device, ib) >= 0;
    if (bound) {
        for (unsigned i = 0, run; i < n; i += run) {
            unsigned low, high;
            run = ground_run(cmd + i, n - i, &low, &high);
            *(u16 *)(scene + 0x53b8) = 0;
            *(u16 *)(scene + 0x53c2) = 2;
            *(u16 *)(scene + 0x53bc) = cmd[i].texture;
            ((void (__thiscall *)(void *, void *, void *, u32))0x5B8040)(shader, scene + 0x53b4, textures, 0);
            ((void (__thiscall *)(void *))(*(void ***)shader)[16])(shader);
#ifdef WOZMOD_EARLY_Z_H
            ez_ground_opaque = (idx >= 0 && idx < 18 && ground_ring_opaque[idx]);
#endif
            long dr = RU_METHOD(ground_draw_fn, device, 82)(device, 4, 0, low, high - low, i * 6, run * 2);
#ifdef WOZMOD_EARLY_Z_H
            ez_ground_opaque = 0;
#endif
            if (dr < 0) {
                for (unsigned j = i; j < i + run; j++)
                    ((void (__thiscall *)(void *, u32, u32, u32))0x607380)(wrap, 4, cmd[j].first, 4);
            } else
                (*(u32 *)(wrap + 0xcc))++;
        }
        bind(device, old);
    }
    if (old)
        RU_METHOD(ground_release_fn, old, 2)(old);
    return bound;
}
