/** What the threads that walk a batch share. left counts the jobs of batch that nobody has taken yet, unfinished those
    that are not done: batch stays as it is until unfinished is 0. A thread with nothing to do sleeps on batches, which
    counts the batches shared so far. */
static struct {
    const struct walk_batch *batch;
    volatile LONG left, unfinished, batches;
    unsigned short control;
    unsigned mxcsr;
} walk_share;

/** Walks jobs of the batch, one at a time, until all are taken. */
static void walk_lane(unsigned lane)
{
    LONG left;
    while ((left = walk_share.left) > 0) {
        if (InterlockedCompareExchange(&walk_share.left, left - 1, left) != left)
            continue;
        const struct walk_batch *batch = walk_share.batch;
        /* The x87 and SSE rounding and precision belong to each thread. Direct3D 9 sets the game thread's x87 to single
           precision: https://learn.microsoft.com/en-us/windows/win32/direct3d9/d3dcreate */
        if (lane)
            __asm__ volatile("fnclex; fldcw %0; ldmxcsr %1"
                             : : "m"(walk_share.control), "m"(walk_share.mxcsr) : "memory");
        walk_men(batch, batch->jobs + (batch->count - (unsigned)left), walkers + lane);
        if (!InterlockedDecrement(&walk_share.unfinished) && lane)
            WakeByAddressSingle((void *)&walk_share.unfinished);
    }
}
/** One of our threads, for as long as the game runs. The system ends it with the process, asleep or not. */
static DWORD WINAPI __attribute__((force_align_arg_pointer)) walk_worker(void *lane)
{
    for (;;) {
        LONG seen = walk_share.batches;
        walk_lane((unsigned)lane);
        WaitOnAddress(&walk_share.batches, &seen, sizeof seen, INFINITE);
    }
    return 0;
}
/** Starts our threads, in the first battle large enough to need them, and tells them of a batch. */
static void call_workers(void)
{
    static unsigned started;
    for (; started < WALK_LANES - 1; started++) {
        HANDLE thread = CreateThread(NULL, 0, walk_worker, (void *)(started + 1), 0, NULL);
        if (!thread)
            break;
        CloseHandle(thread);
    }
    InterlockedIncrement(&walk_share.batches);
    WakeByAddressAll((void *)&walk_share.batches);
}

/** With fewer jobs than this, one thread is done before the others have woken. A job takes a few microseconds, less than
    it takes to sleep and wake, so the game thread looks SHORT_WAIT times for the end of the last ones before it sleeps. */
enum { SHARED_LEAST = 48, SHORT_WAIT = 200 };
/** Runs what a batch has still to do and returns when all of it is done. Our threads take part as soon as they run: one
    that the system wakes late has nothing left to do, and nobody waits for it. */
static void walk_parallel(const struct walk_batch *batch)
{
    LONG todo = (LONG)(batch->count - batch->todo);
    if (todo <= 0)
        return;
    walk_share.batch = batch;
    walk_share.unfinished = todo;
    __asm__ volatile("fnstcw %0; stmxcsr %1" : "=m"(walk_share.control), "=m"(walk_share.mxcsr));
    InterlockedExchange(&walk_share.left, todo);
    if (todo >= SHARED_LEAST)
        call_workers();
    walk_lane(0);
    LONG unfinished;
    for (unsigned looks = 0; (unfinished = walk_share.unfinished); looks++)
        if (looks < SHORT_WAIT)
            YieldProcessor();
        else
            WaitOnAddress(&walk_share.unfinished, &unfinished, sizeof unfinished, INFINITE);
}
