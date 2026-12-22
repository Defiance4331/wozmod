#ifndef WOZMOD_DEVICE_HOOKS_H
#define WOZMOD_DEVICE_HOOKS_H

/** COM method hooks, kept per vtable. Objects of one interface can have different vtables, so hook every object. */
#define HOOK_VTABLES 16
#define HOOK_SLOTS 120

struct hooked_vtable {
    void **vtable;
    void *real[HOOK_SLOTS];
};

struct hooks {
    unsigned int count;
    struct hooked_vtable table[HOOK_VTABLES];
};

static inline struct hooked_vtable *hook_vtable(struct hooks *h, void **vtable)
{
    unsigned int i;
    for (i = 0; i < h->count; i++)
        if (h->table[i].vtable == vtable)
            return &h->table[i];
    return 0;
}

/** The original of a hooked slot in the object's own vtable, or 0. */
static inline void *hook_real(struct hooks *h, const void *object, unsigned int slot)
{
    struct hooked_vtable *e = hook_vtable(h, *(void **const *)object);
    return e ? e->real[slot] : 0;
}

/** Puts fn in the slot of the object's vtable and keeps the original; a slot that already holds fn keeps the original
    it had. write stores a pointer in the read-only vtable and returns 0 on failure. Returns 0 when not hooked. */
static inline int hook_put(struct hooks *h, void *object, unsigned int slot, void *fn, int (*write)(void **at, void *value))
{
    void **vtable = *(void ***)object;
    struct hooked_vtable *e = hook_vtable(h, vtable);
    if (slot >= HOOK_SLOTS)
        return 0;
    if (!e) {
        if (h->count == HOOK_VTABLES)
            return 0;
        e = &h->table[h->count++], e->vtable = vtable;
    }
    if (vtable[slot] == fn)
        return 1;
    e->real[slot] = vtable[slot];
    return write(vtable + slot, fn);
}

#endif
