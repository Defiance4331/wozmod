#ifndef WOZMOD_PATCH_GROUP_H
#define WOZMOD_PATCH_GROUP_H

/** Stage changes at a quiescent point. Acquire every page before writing, then verify bytes and restore permissions.
    Overlapping edits apply in order. Undo visits them in reverse order. */
struct patch_edit {
    struct patch_edit *next, *previous;
    BYTE *target;
    DWORD size, category;
    BYTE data[];
};

struct patch_page {
    struct patch_page *next;
    BYTE *base;
    DWORD original, category;
    int writable;
};

enum patch_result { PATCH_OK, PATCH_MEMORY, PATCH_ACCESS, PATCH_VERIFY, PATCH_FLUSH, PATCH_PROTECTION, PATCH_UNSAFE };

struct patch_group {
    struct patch_edit *first, *last;
    struct patch_page *pages[128];
    DWORD page_size, error, category;
    enum patch_result result;
    int executable;
};

static int patch_stage(struct patch_group *g, void *target, const void *value, DWORD size)
{
    if (g->result)
        return 0;
    if (!target || !size || size > (MAXDWORD - sizeof(struct patch_edit)) / 2 || (ULONG_PTR)target > MAXDWORD - size) {
        g->result = PATCH_ACCESS;
        return 0;
    }
    struct patch_edit *e = HeapAlloc(GetProcessHeap(), 0, sizeof *e + size * 2);
    if (!e) {
        g->result = PATCH_MEMORY;
        return 0;
    }
    e->next = NULL;
    e->previous = g->last;
    if (g->last)
        g->last->next = e;
    else
        g->first = e;
    g->last = e;
    e->target = target;
    e->size = size;
    e->category = g->category;
    memcpy(e->data, value, size);
    return 1;
}

static int patch_prepare(struct patch_group *g)
{
    SYSTEM_INFO system;
    GetSystemInfo(&system);
    g->page_size = system.dwPageSize;
    for (struct patch_edit *e = g->first; e; e = e->next) {
        g->category = e->category;
        DWORD first = (ULONG_PTR)e->target / g->page_size;
        DWORD last = ((ULONG_PTR)e->target + e->size - 1) / g->page_size;
        for (DWORD i = first; i <= last; i++) {
            struct patch_page **bucket = &g->pages[i % 128];
            BYTE *base = (BYTE *)(ULONG_PTR)(i * g->page_size);
            struct patch_page *page = *bucket;
            while (page && page->base != base)
                page = page->next;
            if (page)
                continue;
            page = HeapAlloc(GetProcessHeap(), 0, sizeof *page);
            if (!page)
                return PATCH_MEMORY;
            page->base = base;
            page->category = e->category;
            if (!VirtualProtect(base, g->page_size, g->executable ? PAGE_EXECUTE_READWRITE : PAGE_READWRITE,
                                &page->original)) {
                g->error = GetLastError();
                HeapFree(GetProcessHeap(), 0, page);
                return PATCH_ACCESS;
            }
            page->writable = 1;
            page->next = *bucket;
            *bucket = page;
            if (page->original & (PAGE_NOACCESS | PAGE_GUARD))
                return PATCH_ACCESS;
        }
    }
    return PATCH_OK;
}

static int patch_permissions(struct patch_group *g, int writable)
{
    int ok = 1;
    for (unsigned i = 0; i < 128; i++)
        for (struct patch_page *page = g->pages[i]; page; page = page->next) {
            if (page->writable == writable)
                continue;
            DWORD old, flags = writable ? (g->executable ? PAGE_EXECUTE_READWRITE : PAGE_READWRITE) : page->original;
            if (VirtualProtect(page->base, g->page_size, flags, &old))
                page->writable = writable;
            else {
                if (!g->error) {
                    g->category = page->category;
                    g->error = GetLastError();
                }
                ok = 0;
            }
        }
    return ok;
}

static int patch_copy(struct patch_edit *e, int undo)
{
    BYTE *original = e->data + e->size;
    if (!undo)
        memcpy(original, e->target, e->size);
    BYTE *value = undo ? original : e->data;
    if (e->size == sizeof(DWORD) && !((ULONG_PTR)e->target % sizeof(DWORD)))
        InterlockedExchange((LONG *)e->target, *(LONG *)value);
    else
        memcpy(e->target, value, e->size);
    const volatile BYTE *actual = e->target;
    for (DWORD i = 0; i < e->size; i++)
        if (actual[i] != value[i])
            return 0;
    return 1;
}

static enum patch_result patch_finish(struct patch_group *g, int commit)
{
    struct patch_edit *written = NULL;
    if (!g->first && !g->result)
        return PATCH_OK;
    if (commit && !g->result)
        g->result = patch_prepare(g);
    if (commit && !g->result) {
        for (struct patch_edit *e = g->first; e; e = e->next) {
            written = e;
            if (!patch_copy(e, 0)) {
                g->category = e->category;
                g->result = PATCH_VERIFY;
                break;
            }
        }
        if (!g->result && g->executable && !FlushInstructionCache(GetCurrentProcess(), NULL, 0)) {
            g->error = GetLastError();
            g->result = PATCH_FLUSH;
        }
    }
    if (!g->result && !patch_permissions(g, 0))
        g->result = PATCH_PROTECTION;
    if (g->result) {
        if (written) {
            if (patch_permissions(g, 1)) {
                for (; written; written = written->previous)
                    if (!patch_copy(written, 1))
                        g->result = PATCH_UNSAFE;
                if (g->executable && !FlushInstructionCache(GetCurrentProcess(), NULL, 0))
                    g->result = PATCH_UNSAFE;
            } else
                g->result = PATCH_UNSAFE;
        }
        if (!patch_permissions(g, 0))
            g->result = PATCH_UNSAFE;
    }
    while (g->first) {
        struct patch_edit *e = g->first;
        g->first = e->next;
        HeapFree(GetProcessHeap(), 0, e);
    }
    for (unsigned i = 0; i < 128; i++)
        while (g->pages[i]) {
            struct patch_page *page = g->pages[i];
            g->pages[i] = page->next;
            HeapFree(GetProcessHeap(), 0, page);
        }
    enum patch_result result = g->result;
    g->last = NULL;
    g->result = PATCH_OK;
    return result;
}
#endif
