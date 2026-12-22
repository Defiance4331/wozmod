#ifndef WOZMOD_RING_UPLOAD_H
#define WOZMOD_RING_UPLOAD_H
/** Gives the engine system memory in place of a DYNAMIC vertex buffer, and copies what it wrote into the buffer at
    Unlock. Call only from the thread that draws. */
/* The engine reads its ground vertices back from the ring it is writing (0x5B7A00). A driver may keep a write-only
   buffer where only writes are fast: https://learn.microsoft.com/en-us/windows/win32/direct3d9/d3dusage */

#ifdef __i386__
#define RU_CALL __attribute__((stdcall))
#else
#define RU_CALL
#endif
#define RU_SLOTS 64
#define RU_DYNAMIC 0x200
#define RU_DISCARD 0x2000
#define RU_LOCK 11
#define RU_UNLOCK 12
#define RU_DESC 13
#define RU_CURSOR_FIELD 3

typedef long (RU_CALL *ru_lock_fn)(void *, unsigned, unsigned, void **, unsigned);
typedef long (RU_CALL *ru_unlock_fn)(void *);
typedef long (RU_CALL *ru_desc_fn)(void *, unsigned *);

/** One ring: the engine's slot field for its base (0: free), and the vertex buffer last locked for it, which a device
    Reset replaces. */
struct ru_slot {
    void **field;
    void *buffer;
    char *copy;
    unsigned size, locked;
};

/** Zero it and set resize, which grows old (0 at first) to size bytes, or returns 0. full counts the locks that found
    no slot or memory and went to the buffer itself. */
struct ring_upload {
    void *(*resize)(void *old, unsigned size);
    unsigned full;
    struct ru_slot slot[RU_SLOTS];
};

#define RU_METHOD(type, buffer, slot) ((type)(*(void ***)(buffer))[slot])

/** Call in place of the buffer's Lock, for a lock from offset 0. out must be the engine's own slot field: ru_unlock
    reads the write cursor beside it. */
static long ru_lock(struct ring_upload *u, void *buffer, unsigned size, void **out, unsigned flags)
{
    unsigned desc[6] = {0}, i;
    struct ru_slot *s = 0, *free = 0;
    void *grown;
    for (i = 0; i < RU_SLOTS && !s; i++)
        if (u->slot[i].field == out)
            s = &u->slot[i];
        else if (!u->slot[i].field && !free)
            free = &u->slot[i];
    if (RU_METHOD(ru_desc_fn, buffer, RU_DESC)(buffer, desc) < 0 || !(desc[2] & RU_DYNAMIC))
        return RU_METHOD(ru_lock_fn, buffer, RU_LOCK)(buffer, 0, size, out, flags);
    if (!s && (s = free))
        s->field = out;
    size = size ? size : desc[4];
    if (s && s->size < size && (grown = u->resize(s->copy, size)))
        s->copy = grown, s->size = size;
    if (!s || s->size < size)
        return u->full++, RU_METHOD(ru_lock_fn, buffer, RU_LOCK)(buffer, 0, size, out, flags);
    s->buffer = buffer, s->locked = 1;
    *out = s->copy;
    return 0;
}

/** Call in place of the buffer's Unlock. */
/* The slot's write cursor is RU_CURSOR_FIELD fields past its base, and the engine clears it only after the Unlock
   (0x5B7600).
   Each pass starts its rings again from the base (0x5B3E00), so DISCARD drops nothing still to be drawn. */
static long ru_unlock(struct ring_upload *u, void *buffer)
{
    struct ru_slot *s = 0;
    unsigned i, used;
    void *to;
    long r;
    for (i = 0; i < RU_SLOTS && !s; i++)
        if (u->slot[i].locked && u->slot[i].buffer == buffer)
            s = &u->slot[i];
    if (!s)
        return RU_METHOD(ru_unlock_fn, buffer, RU_UNLOCK)(buffer);
    s->locked = 0;
    if (!(used = (unsigned)((char *)s->field[RU_CURSOR_FIELD] - s->copy)))
        return 0;
    if ((r = RU_METHOD(ru_lock_fn, buffer, RU_LOCK)(buffer, 0, used, &to, RU_DISCARD)) < 0)
        return r;
    __builtin_memcpy(to, s->copy, used);
    return RU_METHOD(ru_unlock_fn, buffer, RU_UNLOCK)(buffer);
}
#endif
