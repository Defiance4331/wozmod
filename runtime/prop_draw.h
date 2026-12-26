#ifndef WOZMOD_PROP_DRAW_H
#define WOZMOD_PROP_DRAW_H
#include "prop_view.h"
#pragma GCC push_options
#pragma GCC target("sse2,fpmath=sse")
/** The stock game picks what to draw by 5,000-unit map cells and never tests the object. These lists leave out the
    props that lie wholly outside the picture. */

#define DRAW_MESH_LIST 0x5BC030

/** The layouts are the stock game's, read by 0x5BC030, 0x5B90C0, 0x5C01E0, 0x5BFB20 and 0x5BF4D0. */
struct prop_node {
    u32 unknown;
    short shader, kind;
    u32 cull, unused;
    u32 parts, part[];
};
struct prop_part {
    u32 flags, streams, palette, colours, morphs;
};
struct prop_object {
    u32 unknown[3];
    const u8 *model;
    u32 unused[6];
    const void *palette;
};
struct prop_record {
    const float (*world)[4][4];
    u32 unknown[7];
    const struct prop_object *object;
};
struct prop_entry {
    const struct prop_node *node;
    const struct prop_record *record;
};

typedef void (__thiscall *mesh_list_fn)(void *, u32, const struct prop_entry *, void *, u32);

/** A vertex buffer's box. The buffer owns it as private data, so it goes when the buffer does. */
struct prop_bounds {
    void **vtable;
    volatile LONG refs;
    void *buffer;
    struct prop_bounds *next, *dead;
    int known;
    struct extent box;
};

enum { PROP_BUCKETS = 1024, PROP_LOCKS = 8, PROP_LIST = 4096, PROP_STRIDE = 36, PROP_AHEAD = 4 };
static struct prop_bounds *prop_buckets[PROP_BUCKETS];
static struct prop_bounds *volatile prop_dead;
static u32 prop_frame, prop_locks;

enum prop_answer {
    PROP_OUT, PROP_SEEN, PROP_EMPTY, PROP_POSED, PROP_KIND, PROP_BONES, PROP_MORPHS, PROP_STREAMS, PROP_UNMEASURED,
    PROP_ANSWERS
};

static struct prop_bounds **prop_bucket(const void *buffer)
{
    return &prop_buckets[((u32)buffer >> 4) * 2654435761u >> 22];
}

static long __stdcall prop_query(void *self, const void *iid, void **out)
{
    (void)self, (void)iid;
    *out = NULL;
    return 0x80004002;
}

static u32 __stdcall prop_hold(struct prop_bounds *b)
{
    return InterlockedIncrement(&b->refs);
}

static u32 __stdcall prop_drop(struct prop_bounds *b)
{
    u32 left = InterlockedDecrement(&b->refs);
    if (!left)
        do
            b->dead = prop_dead;
        while (InterlockedCompareExchangePointer((void *volatile *)&prop_dead, b, b->dead) != b->dead);
    return left;
}

struct prop_fast {
    void *buffer;
    u32 known;
    struct extent box;
};
static struct prop_fast prop_fast[PROP_BUCKETS];

/** Forgets the boxes of buffers that have died, before their addresses can come back in a list. */
static void prop_forget(void)
{
    struct prop_bounds *b = InterlockedExchangePointer((void *volatile *)&prop_dead, NULL), *dead;
    for (; b; b = dead) {
        struct prop_bounds **at = prop_bucket(b->buffer);
        unsigned h = (unsigned)(at - prop_buckets);
        if (prop_fast[h].buffer == b->buffer)
            prop_fast[h].buffer = NULL;
        dead = b->dead;
        while (*at != b)
            at = &(*at)->next;
        *at = b->next;
        HeapFree(GetProcessHeap(), 0, b);
    }
}

static int prop_measure(void *buffer, struct extent *box)
{
    enum { D3DUSAGE_WRITEONLY = 8, D3DUSAGE_DYNAMIC = 0x200, D3DPOOL_MANAGED = 1, D3DLOCK_READONLY = 0x10 };
    u32 d[6];
    void *bytes;
    if (RU_METHOD(ru_desc_fn, buffer, RU_DESC)(buffer, d) < 0 || d[3] != D3DPOOL_MANAGED
        || d[2] & (D3DUSAGE_WRITEONLY | D3DUSAGE_DYNAMIC)
        || RU_METHOD(ru_lock_fn, buffer, RU_LOCK)(buffer, 0, 0, &bytes, D3DLOCK_READONLY) < 0)
        return 0;
    int known = box_of(bytes, d[4] / PROP_STRIDE, PROP_STRIDE, box);
    RU_METHOD(ru_unlock_fn, buffer, RU_UNLOCK)(buffer);
    return known;
}

static const struct extent *prop_box(void *buffer)
{
    typedef long (__stdcall *attach_fn)(void *, const void *, const void *, u32, u32);
    static void *vtable[3] = {(void *)prop_query, (void *)prop_hold, (void *)prop_drop};
    static const GUID ours = {0x6b1f7a52, 0x3c0d, 0x4e8e, {0x9a, 0x61, 0x57, 0x4f, 0x5a, 0x4d, 0x4f, 0x44}};
    struct prop_bounds **bucket = prop_bucket(buffer), *b;
    struct prop_fast *fast = prop_fast + (unsigned)(bucket - prop_buckets);
    if (__builtin_expect(fast->buffer == buffer, 1))
        return fast->known ? &fast->box : NULL;
    for (b = *bucket; b; b = b->next)
        if (b->buffer == buffer) {
            fast->buffer = buffer, fast->known = b->known, fast->box = b->box;
            return b->known ? &fast->box : NULL;
        }
    if (prop_locks == PROP_LOCKS || !(b = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof *b)))
        return NULL;
    prop_locks++;
    b->vtable = vtable, b->refs = 1, b->buffer = buffer, b->next = *bucket, *bucket = b;
    if (RU_METHOD(attach_fn, buffer, 4)(buffer, &ours, b, sizeof b, 1) >= 0)
        b->known = prop_measure(buffer, &b->box);
    prop_drop(b);
    fast->buffer = buffer, fast->known = b->known, fast->box = b->box;
    return b->known ? &fast->box : NULL;
}

/** The view of one list, and the last object's planes and vertex buffer: an object's parts follow each other. */
struct prop_view {
    struct planes planes, object;
    const void *world;
    void *last_vb;
    const struct extent *last_box;
};

#ifdef ENRT_TEST
static float prop_shrink __attribute__((used)) = 1;
#endif

static enum prop_answer prop_answer(struct prop_view *view, const struct prop_entry *e)
{
    const struct prop_record *r = e->record;
    if (!r || !r->object || !r->world || !r->object->model)
        return PROP_EMPTY;
    if (r->object->palette)
        return PROP_POSED;
    if ((e->node->kind != 0 && e->node->kind != 2) || !e->node->parts)
        return PROP_KIND;
    const u8 *model = r->object->model;
    const struct prop_part *const *parts = (const struct prop_part *const *)(*(u32 *)(model + 0x54) + 4);
    const int *const *palettes = (const int *const *)(*(u32 *)(model + 0x44) + 4);
    const u32 *const *stream_lists = (const u32 *const *)(*(u32 *)(model + 0x3c) + 4);
    const u32 stream_base = *(u32 *)(model + 0x38);
    unsigned beyond = (1u << VIEW_PLANES) - 1;
    for (u32 i = 0; i < e->node->parts && beyond; i++) {
        const struct prop_part *part = parts[e->node->part[i]];
        if (part->morphs)
            return PROP_MORPHS;
        const int *bones = palettes[part->palette];
        if (bones[0] != 1 || bones[2] != bones[3] || bones[2] < 0)
            return PROP_BONES;
        const u32 *streams = stream_lists[part->streams];
        const u32 *stream = (const u32 *)(stream_base + 8 * streams[2]);
        if (streams[1] != 1 || stream[1] != PROP_STRIDE || !stream[2])
            return PROP_STREAMS;
        void *vb = ((void **)stream[2])[3];
        const struct extent *box = vb == view->last_vb ? view->last_box : (view->last_vb = vb, view->last_box = prop_box(vb));
        if (!box)
            return PROP_UNMEASURED;
        const float (*world)[4] = r->world[bones[2]];
        if (view->world != world)
            object_planes(&view->planes, world, &view->object), view->world = world;
#ifdef ENRT_TEST
        struct extent shrunk = *box;
        for (int k = 0; k < 3; k++)
            shrunk.half[k] *= prop_shrink;
        box = &shrunk;
#endif
        beyond &= planes_beyond(&view->object, box);
    }
    return beyond ? PROP_OUT : PROP_SEEN;
}

/** Starts reading what prop_answer needs of two entries further on: far's record, and what near's record points at. */
static void prop_fetch(const struct prop_entry *near_by, const struct prop_entry *far_off)
{
    __builtin_prefetch(far_off->record);
    __builtin_prefetch(far_off->node);
    if (near_by->record) {
        __builtin_prefetch(near_by->record->object);
        __builtin_prefetch(near_by->record->world);
        if (near_by->record->object)
            __builtin_prefetch(near_by->record->object->model + 0x40);
    }
}

#ifdef ENRT_TEST
#include "prop_test.h"
#endif

/** In place of the calls of 0x5BC030 at 0x5BD277 and 0x5BD2C2, for the front and the back half of a scenery queue. */
CALLED_BY_GAME static void draw_props(void *renderer, u32 count, const struct prop_entry *entries, void *context,
                                               u32 reverse)
{
    static struct prop_entry kept[PROP_LIST];
    const mesh_list_fn draw = (mesh_list_fn)DRAW_MESH_LIST;
    struct prop_view view;
    u32 n = 0;
#ifdef ENRT_TEST
    u32 arm = prop_arm();
    unsigned long long from = __builtin_ia32_rdtsc();
    if (!arm) {
        draw(renderer, count, entries, context, reverse);
        prop_row(0, count, count, 0, __builtin_ia32_rdtsc() - from);
        return;
    }
#endif
    if (count > PROP_LIST) {
        draw(renderer, count, entries, context, reverse);
        return;
    }
    if (prop_frame != hfr_stats.presents)
        prop_frame = hfr_stats.presents, prop_locks = 0;
    if (prop_dead)
        prop_forget();
    view_planes((const float (*)[4])((u8 *)renderer + 0x328), &view.planes), view.world = NULL;
    view.last_vb = NULL, view.last_box = NULL;
    for (u32 i = 0; i < count; i++) {
        if (i + 2 * PROP_AHEAD < count)
            prop_fetch(&entries[i + PROP_AHEAD], &entries[i + 2 * PROP_AHEAD]);
        enum prop_answer a = prop_answer(&view, &entries[i]);
#ifdef ENRT_TEST
        prop_answers[a]++;
        if (a == PROP_OUT)
            prop_left_out(i - n, &entries[i]);
#endif
        if (a != PROP_OUT)
            kept[n++] = entries[i];
    }
#ifdef ENRT_TEST
    unsigned long long tested = __builtin_ia32_rdtsc() - from;
#endif
    if (n)
        draw(renderer, n, kept, context, reverse);
#ifdef ENRT_TEST
    prop_row(1, count, n, tested, __builtin_ia32_rdtsc() - from);
    prop_gates(renderer, n, count - n, context, reverse);
#endif
}

static int props_install(void)
{
    static const u32 calls[] = {0x5BD277, 0x5BD2C2};
    for (int i = 0; i < 2; i++) {
        u32 to = (u32)draw_props - (calls[i] + 5);
        if (!write_at(calls[i] + 1, (const u8 *)&to, 4))
            return note_value("failed: could not write", calls[i]), 0;
    }
    return 1;
}
#pragma GCC pop_options
#endif
