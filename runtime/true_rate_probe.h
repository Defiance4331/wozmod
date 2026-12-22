#ifndef WOZMOD_TRUE_RATE_PROBE_H
#define WOZMOD_TRUE_RATE_PROBE_H
/** Test builds only (ENRT_TEST), as all of this file: a host outside the game finds a block by its magic and its fields
    by their offsets, sets its command and reads its state. A block that could not start has PROBE_FAILED. */
#define PROBE_START 1
#define PROBE_STOP 2
#define PROBE_IDLE 0
#define PROBE_RUNNING 1
#define PROBE_STOPPED 2
#define PROBE_FAILED 3

/** Which functions run. The host writes wozmod/cover.bin (u32 count, then the entry VAs, ascending). PROBE_STOP writes
    wozmod/cover-hits.bin, a cover_hit an entry, order 0 for one that never ran. */
#define COVER_MAX 12000
static struct {
    char magic[16];
    volatile u32 command, state, count, hits, phase;
} cover = {"ENRT-COVER-BLK"};
static u32 cover_va[COVER_MAX];
static u8 cover_byte[COVER_MAX];
static struct { u32 order, caller; u8 scene, phase, spare[2]; } cover_hit[COVER_MAX];

static int cover_find(u32 at)
{
    int lo = 0, hi = (int)cover.count - 1;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (cover_va[mid] == at)
            return mid;
        if (cover_va[mid] < at)
            lo = mid + 1;
        else
            hi = mid - 1;
    }
    return -1;
}

static LONG CALLBACK cover_trap(EXCEPTION_POINTERS *e)
{
    u32 at = (u32)e->ExceptionRecord->ExceptionAddress;
    int i;
    if (e->ExceptionRecord->ExceptionCode != EXCEPTION_BREAKPOINT || cover.state != PROBE_RUNNING)
        return EXCEPTION_CONTINUE_SEARCH;
    if ((i = cover_find(at)) < 0 && (i = cover_find(at - 1)) >= 0)
        at -= 1;
    if (i < 0 || *(volatile u8 *)at != 0xCC)
        return EXCEPTION_CONTINUE_SEARCH;
    *(volatile u8 *)at = cover_byte[i];
    FlushInstructionCache(GetCurrentProcess(), (void *)at, 1);
    cover_hit[i].order = ++cover.hits;
    cover_hit[i].caller = *(const u32 *)e->ContextRecord->Esp;
    cover_hit[i].scene = (u8)SCENE;
    cover_hit[i].phase = (u8)cover.phase;
    e->ContextRecord->Eip = at;
    return EXCEPTION_CONTINUE_EXECUTION;
}

static void cover_pump(void)
{
    WCHAR name[MAX_PATH];
    HANDLE file;
    DWORD got, old;
    u32 i, n;
    if (cover.command == PROBE_START && cover.state == PROBE_IDLE) {
        cover.state = PROBE_FAILED;
        file = CreateFileW(path(name, L"cover.bin"), GENERIC_READ, FILE_SHARE_READ, 0, OPEN_EXISTING, 0, 0);
        if (file == INVALID_HANDLE_VALUE)
            return;
        if (ReadFile(file, &n, 4, &got, 0) && got == 4 && n <= COVER_MAX
            && ReadFile(file, cover_va, 4 * n, &got, 0) && got == 4 * n) {
            cover.count = n;
            VirtualProtect((void *)0x401000, 0x2CB000, PAGE_EXECUTE_READWRITE, &old);
            AddVectoredExceptionHandler(1, cover_trap);
            for (i = 0; i < n; i++)
                cover_byte[i] = *(const u8 *)cover_va[i];
            cover.state = PROBE_RUNNING;
            for (i = 0; i < n; i++)
                *(volatile u8 *)cover_va[i] = 0xCC;
            FlushInstructionCache(GetCurrentProcess(), 0, 0);
        }
        CloseHandle(file);
    } else if (cover.command == PROBE_STOP && cover.state == PROBE_RUNNING) {
        for (i = 0; i < cover.count; i++)
            if (!cover_hit[i].order && *(volatile u8 *)cover_va[i] == 0xCC)
                *(volatile u8 *)cover_va[i] = cover_byte[i];
        FlushInstructionCache(GetCurrentProcess(), 0, 0);
        cover.state = PROBE_STOPPED;
        file = CreateFileW(path(name, L"cover-hits.bin"), GENERIC_WRITE, 0, 0, CREATE_ALWAYS, 0, 0);
        if (file != INVALID_HANDLE_VALUE) {
            WriteFile(file, cover_hit, sizeof *cover_hit * cover.count, &got, 0);
            CloseHandle(file);
        }
    }
}

/** Which instructions write [at, at + len), and how often. The host sets at, len and hardware. hardware 1 uses a
    debug register (len 1, 2 or 4, aligned) and gives the instruction after the write; 0 faults every write to the
    page, which is slow. */
#define WATCH_EIPS 512
static struct {
    char magic[16];
    volatile u32 command, state, at, len, faults, hits;
    u32 eip[WATCH_EIPS], count[WATCH_EIPS];
    volatile u32 hardware;
} watch = {"ENRT-WATCH-BLK"};
static u32 watch_page;
static DWORD watch_old;
static volatile LONG watch_stepping;

static LONG CALLBACK watch_trap(EXCEPTION_POINTERS *e)
{
    DWORD code = e->ExceptionRecord->ExceptionCode, old;
    if (code == EXCEPTION_SINGLE_STEP && watch.hardware && watch.state == PROBE_RUNNING
        && (e->ContextRecord->Dr6 & 1)) {
        u32 ip = e->ContextRecord->Eip, i;
        watch.hits++;
        for (i = 0; i < WATCH_EIPS && watch.eip[i] && watch.eip[i] != ip; i++)
            ;
        if (i < WATCH_EIPS)
            watch.eip[i] = ip, watch.count[i]++;
        e->ContextRecord->Dr6 = 0;
        return EXCEPTION_CONTINUE_EXECUTION;
    }
    if (code == EXCEPTION_SINGLE_STEP && watch_stepping) {
        watch_stepping = 0;
        if (watch.state == PROBE_RUNNING)
            VirtualProtect((void *)watch_page, 4096, PAGE_READONLY, &old);
        return EXCEPTION_CONTINUE_EXECUTION;
    }
    if (code == EXCEPTION_ACCESS_VIOLATION && watch.state == PROBE_RUNNING && e->ExceptionRecord->NumberParameters >= 2
        && e->ExceptionRecord->ExceptionInformation[0] == 1
        && (e->ExceptionRecord->ExceptionInformation[1] & ~0xFFFu) == watch_page) {
        u32 a = e->ExceptionRecord->ExceptionInformation[1], ip = e->ContextRecord->Eip, i;
        watch.faults++;
        if (a + 4 > watch.at && a < watch.at + watch.len) {
            watch.hits++;
            for (i = 0; i < WATCH_EIPS && watch.eip[i] && watch.eip[i] != ip; i++)
                ;
            if (i < WATCH_EIPS)
                watch.eip[i] = ip, watch.count[i]++;
        }
        VirtualProtect((void *)watch_page, 4096, PAGE_READWRITE, &old);
        watch_stepping = 1;
        e->ContextRecord->EFlags |= 0x100;
        return EXCEPTION_CONTINUE_EXECUTION;
    }
    return EXCEPTION_CONTINUE_SEARCH;
}

static void watch_pump(void)
{
    static int handler;
    DWORD old;
    if (watch.command == PROBE_START && watch.state != PROBE_RUNNING) {
        if (!handler)
            AddVectoredExceptionHandler(1, watch_trap), handler = 1;
        ZeroMemory(watch.eip, sizeof watch.eip), ZeroMemory(watch.count, sizeof watch.count);
        watch.faults = watch.hits = 0;
        watch_page = watch.at & ~0xFFFu;
        watch.state = PROBE_RUNNING;
        if (watch.hardware) {
            CONTEXT c;
            ZeroMemory(&c, sizeof c);
            c.ContextFlags = CONTEXT_DEBUG_REGISTERS;
            c.Dr0 = watch.at;
            c.Dr7 = 1 | 1u << 16 | (watch.len == 4 ? 3u : watch.len == 2 ? 1u : 0u) << 18;
            if (!SetThreadContext(GetCurrentThread(), &c))
                watch.state = PROBE_FAILED;
        } else
            VirtualProtect((void *)watch_page, 4096, PAGE_READONLY, &watch_old);
    } else if (watch.command == PROBE_STOP && watch.state == PROBE_RUNNING) {
        watch.state = PROBE_STOPPED;
        if (watch.hardware) {
            CONTEXT c;
            ZeroMemory(&c, sizeof c);
            c.ContextFlags = CONTEXT_DEBUG_REGISTERS;
            SetThreadContext(GetCurrentThread(), &c);
        } else
            VirtualProtect((void *)watch_page, 4096, PAGE_READWRITE, &old);
    }
}

/** Each run of up to 16 code addresses: the host sets va and count. rec is a ring, written at next % TRACE_RING, of
    the performance counter, the address, its return address, its first four stack arguments and ecx. */
#define TRACE_VAS 16
#define TRACE_RING 4096
static struct {
    char magic[16];
    volatile u32 command, state, count, next;
    u32 va[TRACE_VAS];
    struct { long long at; u32 va, ret, arg[4], ecx, pad; } rec[TRACE_RING];
} calls = {"ENRT-CALLS-BLK"};
static u8 calls_byte[TRACE_VAS];
static volatile u32 calls_rearm;

static LONG CALLBACK calls_trap(EXCEPTION_POINTERS *e)
{
    DWORD code = e->ExceptionRecord->ExceptionCode;
    u32 at = (u32)e->ExceptionRecord->ExceptionAddress, i, n;
    LARGE_INTEGER now;
    if (code == EXCEPTION_SINGLE_STEP && calls_rearm) {
        i = calls_rearm - 1, calls_rearm = 0;
        if (calls.state == PROBE_RUNNING)
            *(volatile u8 *)calls.va[i] = 0xCC, FlushInstructionCache(GetCurrentProcess(), (void *)calls.va[i], 1);
        return EXCEPTION_CONTINUE_EXECUTION;
    }
    if (code != EXCEPTION_BREAKPOINT || calls.state != PROBE_RUNNING)
        return EXCEPTION_CONTINUE_SEARCH;
    for (i = 0; i < calls.count && calls.va[i] != at && calls.va[i] != at - 1; i++)
        ;
    if (i == calls.count)
        return EXCEPTION_CONTINUE_SEARCH;
    at = calls.va[i];
    QueryPerformanceCounter(&now);
    n = calls.next++ % TRACE_RING;
    calls.rec[n].at = now.QuadPart, calls.rec[n].va = at, calls.rec[n].ecx = e->ContextRecord->Ecx;
    calls.rec[n].ret = ((const u32 *)e->ContextRecord->Esp)[0];
    calls.rec[n].arg[0] = ((const u32 *)e->ContextRecord->Esp)[1], calls.rec[n].arg[1] = ((const u32 *)e->ContextRecord->Esp)[2];
    calls.rec[n].arg[2] = ((const u32 *)e->ContextRecord->Esp)[3], calls.rec[n].arg[3] = ((const u32 *)e->ContextRecord->Esp)[4];
    *(volatile u8 *)at = calls_byte[i];
    FlushInstructionCache(GetCurrentProcess(), (void *)at, 1);
    calls_rearm = i + 1;
    e->ContextRecord->Eip = at;
    e->ContextRecord->EFlags |= 0x100;
    return EXCEPTION_CONTINUE_EXECUTION;
}

static void calls_pump(void)
{
    static int handler;
    DWORD old;
    u32 i;
    if (calls.command == PROBE_START && calls.state != PROBE_RUNNING && calls.count <= TRACE_VAS) {
        if (!handler)
            AddVectoredExceptionHandler(1, calls_trap), handler = 1;
        VirtualProtect((void *)0x401000, 0x2CB000, PAGE_EXECUTE_READWRITE, &old);
        for (i = 0; i < calls.count; i++)
            calls_byte[i] = *(const u8 *)calls.va[i];
        calls.state = PROBE_RUNNING;
        for (i = 0; i < calls.count; i++)
            *(volatile u8 *)calls.va[i] = 0xCC;
        FlushInstructionCache(GetCurrentProcess(), 0, 0);
    } else if (calls.command == PROBE_STOP && calls.state == PROBE_RUNNING) {
        calls.state = PROBE_STOPPED;
        for (i = 0; i < calls.count; i++)
            *(volatile u8 *)calls.va[i] = calls_byte[i];
        FlushInstructionCache(GetCurrentProcess(), 0, 0);
    }
}

/** How often each listed instruction runs in a stock tick (1/60 s), for tools/frame_tie_oracle.py. That host writes
    wozmod/rates.bin: u32 count, then per site, ascending: u32 va, u8 length, u8 base, u8 index, u8 scale, u32
    displacement, 16 stock bytes. base and index are registers 0 to 7 as eax to edi, 8 none; base 9: no memory
    operand.

    A window is one tick. Of a pair, [0] is at 60 ticks a second and [1] above. A site counts the windows it was
    armed in, the stock ticks they completed (periods) and the windows it ran in (hits); stack and heap count its
    writes. */
#define RATES_MAX 60000
enum { SITE_OUT = 0, SITE_ARMED = 1, SITE_NOT_STOCK = 3 };
struct rate_site {
    u32 va, at, windows[2], periods[2], hits[2], stack, heap, last;
    u32 disp;
    u8 len, base, index, scale, orig, state, hit, ran, bytes[15], thunked;
};
static struct {
    char magic[16];
    volatile u32 command, state, count, per_window, windows[2], periods[2], rotating, cursor, armings, skipped;
    struct rate_site *site;
    u32 size;
} rates = {"ENRT-RATES-BLK", 0, 0, 0, 256};
static struct rate_site rate_site[RATES_MAX];
static u32 rate_rot[RATES_MAX], rate_sub[RATES_MAX], rate_first[RATES_MAX], rate_thunked[TR_SITES + 1];
static u32 rate_nsub, rate_nfirst, rate_nthunked, rate_open, rate_wr, rate_wtick, rate_rearm, rate_seed = 2463534242u;

static int rate_find(u32 at)
{
    int lo = 0, hi = (int)rates.count - 1;
    u32 k;
    if (at < 0x401000 || at >= 0x6CC000) {
        for (k = 0; k < rate_nthunked; k++)
            if (rate_site[rate_thunked[k]].at == at)
                return (int)rate_thunked[k];
        return -1;
    }
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (rate_site[mid].va == at)
            return rate_site[mid].at == at ? mid : -1;
        if (rate_site[mid].va < at)
            lo = mid + 1;
        else
            hi = mid - 1;
    }
    return -1;
}

static u32 rate_reg(const CONTEXT *c, u8 r)
{
    switch (r) {
    case 0: return c->Eax;
    case 1: return c->Ecx;
    case 2: return c->Edx;
    case 3: return c->Ebx;
    case 4: return c->Esp;
    case 5: return c->Ebp;
    case 6: return c->Esi;
    case 7: return c->Edi;
    }
    return 0;
}

/** Whether site s's int3 at at, which just trapped here, is out again: another thread hit it first or closed its
    window. The instruction must then run as it is, for no other handler knows this breakpoint. */
#define RATE_TAKEN_BY_ANOTHER_THREAD(s, at) ((s)->state != SITE_ARMED || *(volatile u8 *)(at) != 0xCC)

static LONG CALLBACK rates_trap(EXCEPTION_POINTERS *e)
{
    u32 at = (u32)e->ExceptionRecord->ExceptionAddress, ea;
    int i;
    struct rate_site *s;
    NT_TIB *tib = (NT_TIB *)NtCurrentTeb();
    if (e->ExceptionRecord->ExceptionCode != EXCEPTION_BREAKPOINT || rates.state != PROBE_RUNNING)
        return EXCEPTION_CONTINUE_SEARCH;
    if ((i = rate_find(at)) < 0 && (i = rate_find(at - 1)) >= 0)
        at -= 1;
    if (i < 0)
        return EXCEPTION_CONTINUE_SEARCH;
    s = &rate_site[i];
    if (RATE_TAKEN_BY_ANOTHER_THREAD(s, at)) {
        e->ContextRecord->Eip = at;
        return EXCEPTION_CONTINUE_EXECUTION;
    }
    *(volatile u8 *)at = s->orig;
    FlushInstructionCache(GetCurrentProcess(), (void *)at, 1);
    s->state = SITE_OUT;
    if (!s->hit) {
        s->hit = 1;
        if (!s->ran)
            rate_first[rate_nfirst++] = (u32)i;
    }
    if (s->base != 9) {
        ea = rate_reg(e->ContextRecord, s->base) + rate_reg(e->ContextRecord, s->index) * s->scale + s->disp;
        if (ea >= (u32)tib->StackLimit && ea < (u32)tib->StackBase)
            s->stack++;
        else
            s->heap++, s->last = ea;
    }
    e->ContextRecord->Eip = at;
    return EXCEPTION_CONTINUE_EXECUTION;
}

/** Where a site is armed now: its own address, or inside its catalogue thunk when that is in place. */
static u32 rate_where(struct rate_site *s)
{
    u32 k;
    for (k = 0; k < TR_SITES; k++)
        if (tr_sites[k].va == s->va && tr_sites[k].kind != TR_OPERAND && tr_thunk[k] && *(const u8 *)s->va == 0xE9
            && *(const u32 *)(s->va + 1) == tr_thunk[k] - (s->va + 5))
            return tr_thunk[k] + (tr_sites[k].kind == TR_GATE ? TR_GATE_TEST_BYTES : 0);
    return s->va;
}

static int rate_arm(u32 i)
{
    struct rate_site *s = &rate_site[i];
    u32 k;
    if (s->state == SITE_ARMED)
        return 1;
    s->at = rate_where(s);
    if (s->at == s->va) {
        for (k = 0; k < s->len && ((const u8 *)s->va)[k] == s->bytes[k]; k++)
            ;
        if (k < s->len) {
            s->state = SITE_NOT_STOCK, rates.skipped++;
            return 0;
        }
    } else if (!s->thunked) {
        if (rate_nthunked > TR_SITES)
            return 0;
        s->thunked = 1;
        rate_thunked[rate_nthunked++] = i;
    }
    s->orig = *(const u8 *)s->at;
    s->state = SITE_ARMED;
    *(volatile u8 *)s->at = 0xCC;
    rates.armings++;
    return 1;
}

static void rate_disarm(u32 i)
{
    struct rate_site *s = &rate_site[i];
    if (s->state == SITE_ARMED && *(volatile u8 *)s->at == 0xCC)
        *(volatile u8 *)s->at = s->orig;
    if (s->state == SITE_ARMED)
        s->state = SITE_OUT;
}

/** Call before the catalogue's bytes are written: it takes every int3 out, and the next window arms them again. */
static void rates_disarm_all(void)
{
    u32 i;
    if (rates.state != PROBE_RUNNING)
        return;
    for (i = 0; i < rates.count; i++) {
        rate_disarm(i);
        if (rate_site[i].state == SITE_NOT_STOCK)
            rate_site[i].state = SITE_OUT;
    }
    FlushInstructionCache(GetCurrentProcess(), 0, 0);
    rate_open = 0, rate_nfirst = 0, rate_rearm = 1;
}

/** Moves the cursor to a random rotating site, where the next window starts. A fixed stride could arm a site on the
    same tick of every 1/60 s, and count it as running in each or in none. */
static inline void rates_start_at_random(void)
{
    rate_seed ^= rate_seed << 13, rate_seed ^= rate_seed >> 17, rate_seed ^= rate_seed << 5;
    rates.cursor = rates.rotating ? rate_seed % rates.rotating : 0;
}

/** Call as a tick starts, after tr_tick. */
static void rates_window(void)
{
    u32 j, i, r, n;
    if (rates.state != PROBE_RUNNING)
        return;
    if (rate_open) {
        r = rate_wr;
        rates.windows[r]++, rates.periods[r] += rate_wtick;
        for (j = 0; j < rate_nsub; j++) {
            struct rate_site *s = &rate_site[rate_sub[j]];
            s->windows[r]++, s->periods[r] += rate_wtick, s->hits[r] += s->hit;
            s->hit = 0;
            rate_disarm(rate_sub[j]);
        }
        for (j = 0; j < rate_nfirst; j++) {
            struct rate_site *s = &rate_site[rate_first[j]];
            s->windows[0] = rates.windows[0], s->windows[1] = rates.windows[1];
            s->periods[0] = rates.periods[0], s->periods[1] = rates.periods[1];
            s->hits[r] = 1, s->hit = 0, s->ran = 1;
            rate_rot[rates.rotating++] = rate_first[j];
        }
        rate_nfirst = 0;
    }
    if (rate_rearm) {
        for (i = 0; i < rates.count; i++)
            if (!rate_site[i].ran)
                rate_arm(i);
        rate_rearm = 0;
    }
    n = rates.rotating < rates.per_window ? rates.rotating : rates.per_window;
    rates_start_at_random();
    for (rate_nsub = j = 0; j < n; j++) {
        i = rate_rot[rates.cursor++ % rates.rotating];
        rate_site[i].hit = 0;
        if (rate_arm(i))
            rate_sub[rate_nsub++] = i;
    }
    FlushInstructionCache(GetCurrentProcess(), 0, 0);
    rate_wr = tr.rate == 60 ? 0 : 1, rate_wtick = tr.rate == 60 ? 1 : tr.tick60;
    rate_open = 1;
}

static void rates_pump(void)
{
    WCHAR name[MAX_PATH];
    HANDLE file;
    DWORD got, old;
    u32 i, n;
    static int handler;
    if (rates.command == PROBE_START && rates.state != PROBE_RUNNING) {
        rates.state = PROBE_FAILED;
        file = CreateFileW(path(name, L"rates.bin"), GENERIC_READ, FILE_SHARE_READ, 0, OPEN_EXISTING, 0, 0);
        if (file == INVALID_HANDLE_VALUE)
            return;
        if (ReadFile(file, &n, 4, &got, 0) && got == 4 && n <= RATES_MAX) {
            for (i = 0; i < n; i++) {
                u8 rec[28];
                struct rate_site *s = &rate_site[i];
                if (!ReadFile(file, rec, sizeof rec, &got, 0) || got != sizeof rec)
                    break;
                ZeroMemory(s, sizeof *s);
                s->va = rec[0] | rec[1] << 8 | rec[2] << 16 | (u32)rec[3] << 24;
                s->len = rec[4] > 15 ? 15 : rec[4], s->base = rec[5], s->index = rec[6], s->scale = rec[7];
                s->disp = rec[8] | rec[9] << 8 | rec[10] << 16 | (u32)rec[11] << 24;
                CopyMemory(s->bytes, rec + 12, 15);
            }
            if (i == n) {
                if (!handler)
                    AddVectoredExceptionHandler(1, rates_trap), handler = 1;
                VirtualProtect((void *)0x401000, 0x2CB000, PAGE_EXECUTE_READWRITE, &old);
                rates.count = n, rates.site = rate_site, rates.size = sizeof *rate_site;
                rates.rotating = rates.cursor = rates.armings = rates.skipped = 0;
                rates.windows[0] = rates.windows[1] = rates.periods[0] = rates.periods[1] = 0;
                rate_open = rate_nsub = rate_nfirst = rate_nthunked = 0, rate_rearm = 1;
                rates.state = PROBE_RUNNING;
            }
        }
        CloseHandle(file);
    } else if (rates.command == PROBE_STOP && rates.state == PROBE_RUNNING) {
        rates_disarm_all();
        rates.state = PROBE_STOPPED;
    }
}
#endif
