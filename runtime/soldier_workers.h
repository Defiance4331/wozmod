struct walk_group {
    const struct walk_batch *batch;
    unsigned lanes;
    volatile LONG started;
    unsigned short control;
    unsigned mxcsr;
};

static void CALLBACK __attribute__((force_align_arg_pointer))
walk_worker(PTP_CALLBACK_INSTANCE instance, void *context, PTP_WORK work)
{
    struct walk_group *group = context;
    unsigned lane = InterlockedIncrement(&group->started);
    /* The x87 and SSE rounding and precision belong to each thread. Direct3D 9 sets the game thread's x87 to single
       precision: https://learn.microsoft.com/en-us/windows/win32/direct3d9/d3dcreate */
    unsigned env[7], mxcsr;
    __asm__ volatile("fnstenv %0; stmxcsr %1" : "=m"(env), "=m"(mxcsr) : : "memory");
    __asm__ volatile("fnclex; fldcw %0; ldmxcsr %1" : : "m"(group->control), "m"(group->mxcsr) : "memory");
    walk_range(group->batch, lane, group->lanes);
    __asm__ volatile("fldenv %0; ldmxcsr %1" : : "m"(env), "m"(mxcsr) : "memory");
}

/** Runs the batch on up to WALK_LANES threads, this one included, and returns when all of it is done. */
static void walk_parallel(const struct walk_batch *batch)
{
    struct walk_group group = {.batch = batch, .lanes = WALK_LANES};
    PTP_WORK work = batch->count >= WALK_LANES ? CreateThreadpoolWork(walk_worker, &group, NULL) : NULL;
    if (!work) {
        walk_range(batch, 0, 1);
        return;
    }
    __asm__ volatile("fnstcw %0; stmxcsr %1" : "=m"(group.control), "=m"(group.mxcsr));
    for (unsigned lane = 1; lane < group.lanes; lane++)
        SubmitThreadpoolWork(work);
    walk_range(batch, 0, group.lanes);
    WaitForThreadpoolWorkCallbacks(work, FALSE);
    CloseThreadpoolWork(work);
}
