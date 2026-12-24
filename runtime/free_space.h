#ifndef WOZMOD_FREE_SPACE_H
#define WOZMOD_FREE_SPACE_H

#include <windows.h>

/** The session's least free address space and the least its largest free block has been, in bytes. Both are the
    highest value until a first free_space_walk. */
static DWORD free_space_least = MAXDWORD, free_space_block = MAXDWORD;

/** GlobalMemoryStatusEx, or null where its free address space is not the real one. */
static BOOL (WINAPI *free_space_status)(MEMORYSTATUSEX *);

/** Call once, before the first free_space_frame. */
/* Wine subtracts the resident memory, the host's 64-bit libraries included, where Windows subtracts the reserved
   addresses: https://github.com/wine-mirror/wine/blob/wine-11.0/dlls/kernelbase/memory.c#L1440 */
static inline void free_space_watch(void)
{
    if (!GetProcAddress(GetModuleHandleW(L"ntdll.dll"), "wine_get_version"))
        free_space_status = GlobalMemoryStatusEx;
}

/** Reads every region of the address space. It takes milliseconds, so call it only where a late frame is no harm. */
static inline void free_space_walk(void)
{
    MEMORY_BASIC_INFORMATION region;
    DWORD at = 0, next, total = 0, block = 0;
    while (VirtualQuery((const void *)at, &region, sizeof region)) {
        if (region.State == MEM_FREE) {
            total += region.RegionSize;
            if (region.RegionSize > block)
                block = region.RegionSize;
        }
        next = (DWORD)region.BaseAddress + region.RegionSize;
        if (next <= at)
            break;
        at = next;
    }
    if (total < free_space_least)
        free_space_least = total;
    if (block < free_space_block)
        free_space_block = block;
}

/** Call on each Present with GetTickCount and the loading screen's frame counter, which stands still off that screen.
    Reads the free total at most once a second, and walks at most once a second, on a loading screen's frame only. */
static inline void free_space_frame(DWORD now, DWORD loading_frame)
{
    static DWORD read_at, walked_at, seen;
    MEMORYSTATUSEX status = {sizeof status};
    int loading = loading_frame && loading_frame != seen;
    seen = loading_frame;
    if (loading && now - walked_at >= 1000) {
        walked_at = now;
        free_space_walk();
    }
    if (free_space_status && now - read_at >= 1000) {
        read_at = now;
        if (free_space_status(&status) && status.ullAvailVirtual < free_space_least)
            free_space_least = (DWORD)status.ullAvailVirtual;
    }
}

/** The log line of the session's lows, which may be from different moments, written into line; null before a first
    walk. */
static inline const char *free_space_line(char line[96])
{
    if (free_space_block == MAXDWORD)
        return 0;
    wsprintfA(line, "memory: free address space fell to %u MB, its largest block to %u MB", free_space_least >> 20,
              free_space_block >> 20);
    return line;
}

#endif
