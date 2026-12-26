/** What the worker threads share for one parallel batch. left counts the jobs nobody has taken yet, unfinished those
    not done: the batch context stays live until unfinished is 0. A thread with nothing to do spins briefly and then
    sleeps on batches, which counts the batches shared so far. */
typedef void (*work_item_fn)(unsigned index, unsigned lane, void *ctx);

static struct {
    work_item_fn fn;
    void *ctx;
    unsigned count;
    volatile LONG left, unfinished, batches;
    unsigned short control;
    unsigned mxcsr;
} work_share;

enum { WORKER_SPIN = 200, SHORT_WAIT = 400, SHARED_LEAST = 48 };

/** Takes jobs of the active batch, one at a time, until all are taken. */
static void work_lane(unsigned lane, LONG *last_batch)
{
    LONG left;
    while ((left = work_share.left) > 0) {
        if (InterlockedCompareExchange(&work_share.left, left - 1, left) != left)
            continue;
        /* The x87 and SSE rounding and precision belong to each thread. Direct3D 9 sets the game thread's x87 to single
           precision: https://learn.microsoft.com/en-us/windows/win32/direct3d9/d3dcreate */
        if (lane) {
            LONG batch = work_share.batches;
            if (*last_batch != batch) {
                __asm__ volatile("fnclex; fldcw %0; ldmxcsr %1"
                                 : : "m"(work_share.control), "m"(work_share.mxcsr) : "memory");
                *last_batch = batch;
            }
        }
        work_share.fn(work_share.count - (unsigned)left, lane, work_share.ctx);
        if (!InterlockedDecrement(&work_share.unfinished) && lane)
            WakeByAddressSingle((void *)&work_share.unfinished);
    }
}
/** One of our threads, for as long as the game runs. The system ends it with the process, asleep or not. */
static DWORD WINAPI __attribute__((force_align_arg_pointer)) walk_worker(void *lane)
{
    LONG last_batch = -1;
    for (;;) {
        LONG seen = work_share.batches;
        work_lane((unsigned)lane, &last_batch);
        for (unsigned spin = 0; spin < WORKER_SPIN && work_share.batches == seen; spin++)
            YieldProcessor();
        if (work_share.batches == seen)
            WaitOnAddress(&work_share.batches, &seen, sizeof seen, INFINITE);
    }
    return 0;
}
/** Finds the largest L3 cache group (with at least 8 logical CPUs) inside our process affinity mask so multi-CCD
    CPUs keep the game thread, workers, and DXVK on one shared L3 cache (picking V-Cache CCDs on X3D parts) without
    restricting single-CCD CPUs. */
static DWORD_PTR worker_l3_mask(void)
{
    DWORD_PTR proc_mask = 0, sys_mask = 0;
    if (!GetProcessAffinityMask(GetCurrentProcess(), &proc_mask, &sys_mask) || !proc_mask)
        return 0;
    typedef BOOL(WINAPI *glpi_ex_fn)(LOGICAL_PROCESSOR_RELATIONSHIP, PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX, PDWORD);
    HMODULE k32 = GetModuleHandleA("kernel32.dll");
    glpi_ex_fn glpi = k32 ? (glpi_ex_fn)(void *)GetProcAddress(k32, "GetLogicalProcessorInformationEx") : NULL;
    if (!glpi)
        return 0;
    DWORD len = 0;
    glpi(RelationCache, NULL, &len);
    if (!len || len > 65536u)
        return 0;
    unsigned char *buf = (unsigned char *)HeapAlloc(GetProcessHeap(), 0, len);
    if (!buf)
        return 0;
    DWORD_PTR found = 0;
    DWORD best_size = 0;
    if (glpi(RelationCache, (PSYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX)buf, &len)) {
        for (DWORD off = 0; off + sizeof(SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX) <= len;) {
            const SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX *info =
                (const SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX *)(buf + off);
            if (!info->Size)
                break;
            if (info->Relationship == RelationCache && info->Cache.Level == 3 && info->Cache.GroupMask.Group == 0) {
                DWORD_PTR mask = (DWORD_PTR)info->Cache.GroupMask.Mask & proc_mask;
                if (mask != proc_mask && __builtin_popcount((unsigned)mask) >= 8 && info->Cache.CacheSize > best_size) {
                    found = mask;
                    best_size = info->Cache.CacheSize;
                }
            }
            off += info->Size;
        }
    }
    HeapFree(GetProcessHeap(), 0, buf);
    return found;
}

static void pin_process_l3_ccd(void)
{
    static int done;
    if (done)
        return;
    done = 1;
    DWORD_PTR l3_mask = worker_l3_mask();
    if (l3_mask)
        SetProcessAffinityMask(GetCurrentProcess(), l3_mask);
}

/** Starts our threads, in the first battle large enough to need them, and wakes them for a batch. */
static void call_workers(void)
{
    static unsigned started, limit;
    if (!limit) {
        pin_process_l3_ccd();
        SYSTEM_INFO info;
        GetSystemInfo(&info);
        unsigned avail = info.dwNumberOfProcessors > 1 ? (unsigned)info.dwNumberOfProcessors - 1u : 1u;
        limit = avail < WALK_LANES - 1 ? avail : WALK_LANES - 1;
    }
    for (; started < limit; started++) {
        HANDLE thread = CreateThread(NULL, 0, walk_worker, (void *)(started + 1), 0, NULL);
        if (!thread)
            break;
        CloseHandle(thread);
    }
    WakeByAddressAll((void *)&work_share.batches);
}

/** Starts a batch on workers without running lane 0 yet, so the game thread can do serial work concurrently before
    calling work_join. When count < least, runs directly on lane 0 without publishing to workers. */
static int work_begin(work_item_fn fn, void *ctx, unsigned count, unsigned least)
{
    if (!count)
        return 0;
    if (count < least) {
        for (unsigned i = 0; i < count; i++)
            fn(i, 0, ctx);
        return 0;
    }
    work_share.fn = fn;
    work_share.ctx = ctx;
    work_share.count = count;
    work_share.unfinished = (LONG)count;
    __asm__ volatile("fnstcw %0; stmxcsr %1" : "=m"(work_share.control), "=m"(work_share.mxcsr));
    InterlockedIncrement(&work_share.batches);
    InterlockedExchange(&work_share.left, (LONG)count);
    call_workers();
    return 1;
}

/** Helps finish a batch started by work_begin and waits until all items are done. */
static void work_join(void)
{
    LONG unused = 0;
    work_lane(0, &unused);
    LONG unfinished;
    for (unsigned looks = 0; (unfinished = work_share.unfinished); looks++)
        if (looks < SHORT_WAIT)
            YieldProcessor();
        else
            WaitOnAddress(&work_share.unfinished, &unfinished, sizeof unfinished, INFINITE);
}

/** Runs fn(0..count-1, lane, ctx) across the game thread and workers and returns when all items are done. */
static void work_parallel(work_item_fn fn, void *ctx, unsigned count, unsigned least)
{
    if (work_begin(fn, ctx, count, least))
        work_join();
}

static void walk_one(unsigned index, unsigned lane, void *ctx)
{
    const struct walk_batch *batch = (const struct walk_batch *)ctx;
    walk_men(batch, batch->jobs + batch->todo + index, walkers + lane);
}

/** Runs what a batch has still to do and returns when all of it is done. */
static void walk_parallel(const struct walk_batch *batch)
{
    if (batch->count <= batch->todo)
        return;
    work_parallel(walk_one, (void *)batch, batch->count - batch->todo, SHARED_LEAST);
}
