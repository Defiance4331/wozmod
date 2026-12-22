#include "ground_batch.h"

#include "ground_cache.h"

/* 0x523FD0 fills two of these rings for each of three terrain layers, after the water, which may already occupy one. */
struct ground_ring {
    void *buffer;
    u8 *base, *end, *last, *next;
    struct ground_command *commands, *limit, *cursor;
};
_Static_assert(sizeof(struct ground_ring) == 32, "terrain ring stride");
_Static_assert(sizeof(struct ground_command) == GROUND_COMMAND_BYTES, "terrain command stride");
_Static_assert(VISIBILITY_LIMITS >= VISIBILITY_GRID + 2 * sizeof(((struct ground_pass *)0)->grid),
               "the limits lie past both views' grids");

#define GROUND_SCENE ((u8 *)0xC884E8)
#define GROUND_BOUNDS (GROUND_SCENE + 0x5384)
static struct ground_cache *terrain;
static int ground_extended, replay, recording;
static void *ground_ib, *ground_device;

typedef u32 (__stdcall *ground_release_fn)(void *);
typedef long (__stdcall *ground_create_fn)(void *, u32, u32, u32, u32, void **, void *);
typedef long (__stdcall *ground_set_fn)(void *, void *);
typedef long (__stdcall *ground_get_fn)(void *, void **);
typedef long (__stdcall *ground_draw_fn)(void *, u32, int, u32, u32, u32, u32);

static void ground_release(void)
{
    if (ground_ib)
        RU_METHOD(ground_release_fn, ground_ib, 2)(ground_ib);
    ground_ib = ground_device = NULL;
}

static void ground_stage(int extended)
{
    ground_extended = extended;
    replay = recording = 0;
    if (terrain)
        VirtualFree(terrain, 0, MEM_RELEASE);
    terrain = NULL;
}

static struct ground_ring *ground_ring(unsigned index)
{
    unsigned slot = *(u32 *)(GROUND_SCENE + 0x5140) + 3 * index;
    return (struct ground_ring *)(GROUND_SCENE + 0x5144) + slot;
}

/** Hook at a terrain layer's emitter (0x5225D0). Returns 1 when the layer's output was replayed and the game must skip
    it. Layer 0 decides for all three. */
static int ground_reuse(struct frame *f)
{
    if (f->arg[0])
        return replay;
    recording = replay = 0;
    unsigned view = *(u32 *)0xC0F7EC;
    if (view >= 2)
        return 0;
    for (unsigned i = 0; i < 6; ++i) {
        struct ground_ring *r = ground_ring(i);
        if (!r->base || r->next != r->base || r->cursor != r->commands)
            return 0;
    }

    /* The grid map's vertices, materials, UVs and colours, as 0x5245C0 lays them out. */
    const u8 *source = *(const u8 **)0xC25910;
    const u8 *end = *(const u8 **)0xC25930 + 16 * *(u32 *)0xC2594C;
    if (end <= source || end > *(const u8 **)(*(u32 *)0xC0F7E0 + 8))
        return 0;
    u32 size = end - source;
    struct ground_pass pass;
    pass.rect = ((u32 *)0xC0FAF0)[view];
    pass.filter = *(u32 *)0xC25878;
    pass.stage = *(u32 *)0x801AA4;
    pass.width = *(u8 *)0xC25960;
    memcpy(pass.lighting, (void *)0x79A8BC, sizeof pass.lighting);
    memcpy(pass.grid, (u8 *)VISIBILITY_GRID + view * sizeof pass.grid, sizeof pass.grid);
    memcpy(pass.mask, (u8 *)0xC0FB10 + view * 5 * sizeof pass.mask, sizeof pass.mask);
    if (!terrain) {
        terrain = VirtualAlloc(NULL, sizeof *terrain + size, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
        if (!terrain)
            return 0;
        terrain->source_size = size;
    }
    if (size != terrain->source_size)
        return 0;
    if (!ground_matches(terrain, &pass, GROUND_BOUNDS, source, size)) {
        terrain->valid = 0;
        terrain->pass = pass;
        memcpy(terrain->initial, GROUND_BOUNDS, sizeof terrain->initial);
        memcpy(terrain->source, source, size);
        recording = 1;
        return 0;
    }
    for (unsigned i = 0; i < 6; i++) {
        struct ground_ring *r = ground_ring(i);
        if (r->limit - r->commands < terrain->count[i] || r->end - r->base <= terrain->count[i] * GROUND_QUAD_BYTES)
            return 0;
    }
    const u8 *p = terrain->geometry;
    for (unsigned i = 0; i < 6; i++) {
        struct ground_ring *r = ground_ring(i);
        unsigned n = terrain->count[i];
        if (!n)
            continue;
        memcpy(r->base, p, n * GROUND_QUAD_BYTES);
        p += n * GROUND_QUAD_BYTES;
        memcpy(r->commands, p, n * GROUND_COMMAND_BYTES);
        p += n * GROUND_COMMAND_BYTES;
        r->next = r->base + n * GROUND_QUAD_BYTES;
        r->last = r->next - GROUND_QUAD_BYTES;
        r->cursor = r->commands + n;
    }
    memcpy(GROUND_BOUNDS, terrain->bounds, sizeof terrain->bounds);
    replay = 1;
    return 1;
}

/** Hook at the end of layer 2 (0x522A11), while recording. */
static void ground_store(void)
{
    u8 *p = terrain->geometry;
    recording = 0;
    for (unsigned i = 0; i < 6; i++) {
        struct ground_ring *r = ground_ring(i);
        unsigned n = r->cursor - r->commands;
        if (n > GROUND_CELLS || r->next - r->base != n * GROUND_QUAD_BYTES
            || sizeof terrain->geometry - (p - terrain->geometry) < n * (GROUND_QUAD_BYTES + GROUND_COMMAND_BYTES)) {
            return;
        }
        terrain->count[i] = n;
        memcpy(p, r->base, n * GROUND_QUAD_BYTES);
        p += n * GROUND_QUAD_BYTES;
        memcpy(p, r->commands, n * GROUND_COMMAND_BYTES);
        p += n * GROUND_COMMAND_BYTES;
    }
    memcpy(terrain->bounds, GROUND_BOUNDS, sizeof terrain->bounds);
    terrain->valid = 1;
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
    void *textures = *(void **)(f->esp + 0x18), *old = NULL, *indices;
    if (!device || n > GROUND_CELLS)
        return 0;
    if (device != ground_device)
        ground_release();
    if (!ground_ib) {
        if (RU_METHOD(ground_create_fn, device, 27)(device, GROUND_CELLS * 12, 0x208, 101, 0, &ground_ib, NULL) < 0)
            return 0;
        ground_device = device;
    }
    if (RU_METHOD(ru_lock_fn, ground_ib, RU_LOCK)(ground_ib, 0, n * 12, &indices, RU_DISCARD) < 0)
        return 0;
    int valid = ground_indices(cmd, n, indices);
    if (RU_METHOD(ru_unlock_fn, ground_ib, RU_UNLOCK)(ground_ib) < 0 || !valid)
        return 0;
    if (wrap[0x65])
        ((void (__thiscall *)(void *))0x606000)(wrap);
    ((void (__thiscall *)(void *))0x6057E0)(wrap);
    if (RU_METHOD(ground_get_fn, device, 105)(device, &old) < 0)
        return 0;
    ground_set_fn bind = RU_METHOD(ground_set_fn, device, 104);
    int bound = bind(device, ground_ib) >= 0;
    if (bound) {
        for (unsigned i = 0, run; i < n; i += run) {
            unsigned low, high;
            run = ground_run(cmd + i, n - i, &low, &high);
            *(u16 *)(scene + 0x53b8) = 0;
            *(u16 *)(scene + 0x53c2) = 2;
            *(u16 *)(scene + 0x53bc) = cmd[i].texture;
            ((void (__thiscall *)(void *, void *, void *, u32))0x5B8040)(shader, scene + 0x53b4, textures, 0);
            ((void (__thiscall *)(void *))(*(void ***)shader)[16])(shader);
            if (RU_METHOD(ground_draw_fn, device, 82)(device, 4, 0, low, high - low, i * 6, run * 2) < 0) {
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
