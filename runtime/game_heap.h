/** The game's heap past its fixed block: a request the block has no room for gets a block of the process heap, and a
    free tells the two apart by address. The includer defines note_value, which logs a line with a number. */
#ifndef WOZMOD_GAME_HEAP_H
#define WOZMOD_GAME_HEAP_H

#include <windows.h>

/** The game's free (0x5D3550) past its null check, with the heap in ecx and the block in edx. */
#define GAME_HEAP_FREE_BODY 0x5D355C
/** What the game's allocator adds to a request (0x5D3510), which leaves at least 15 spare bytes behind each block. */
#define GAME_HEAP_SPARE 0x1E

/** The requests the fixed block had no room for, the bytes of them held now, and the most held at once. */
static volatile LONG heap_requests, heap_bytes, heap_most;

/** Counts a block of the process heap that the game got. Any thread may call it. */
static void heap_count(unsigned size)
{
    LONG now = InterlockedExchangeAdd(&heap_bytes, size) + size, most = heap_most, seen;
    InterlockedIncrement(&heap_requests);
    for (; now > most && (seen = InterlockedCompareExchange(&heap_most, now, most)) != most; most = seen)
        ;
}

/** The log line of the session's requests outside the fixed block, written into line. */
static const char *heap_line(char line[96])
{
    wsprintfA(line, "game heap: %u requests outside its fixed block, at most %u KB at once", (unsigned)heap_requests,
              ((unsigned)heap_most + 1023) >> 10);
    return line;
}

/** A zeroed block of the process heap, or 0 after logging that the process has no memory left. The word before the
    block holds where HeapAlloc put it, and the one before that its size. */
static void *__stdcall heap_overflow(unsigned align, unsigned size)
{
    char *start = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, size + align + GAME_HEAP_SPARE), *block;
    if (!start) {
        note_value("out of memory: the game asked for bytes:", size);
        return 0;
    }
    block = start + 2 * sizeof start;
    block += (align - (unsigned)block % align) % align;
    ((char **)block)[-1] = start, ((unsigned *)block)[-2] = size;
    heap_count(size);
    return block;
}

#define GAME_HEAP_TEXT_(x) #x
#define GAME_HEAP_TEXT(x) GAME_HEAP_TEXT_(x)
__asm__(".text\ngame_heap_free_body:\n\tmovl 4(%esp), %edx\n\tmovl $" GAME_HEAP_TEXT(GAME_HEAP_FREE_BODY)
        ", %eax\n\tjmp *%eax\n");
extern void __attribute__((thiscall)) game_heap_free_body(const unsigned *heap, char *block)
    __asm__("game_heap_free_body");

/** Replaces the game's free (0x5D3550). The heap's first two words are its fixed block's address and size. */
static void __attribute__((thiscall)) game_heap_free(const unsigned *heap, char *block)
{
    if ((unsigned)block - heap[0] < heap[1])
        game_heap_free_body(heap, block);
    else if (block) {
        InterlockedExchangeAdd(&heap_bytes, -((LONG *)block)[-2]);
        HeapFree(GetProcessHeap(), 0, ((char **)block)[-1]);
    }
}

#endif
