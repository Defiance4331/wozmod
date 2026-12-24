/** The scenery cut's switches and counters, in --test builds. prop_mode: 0 stock, 1 cut, 2 a frame of each in turn,
    3 the cut, then every prop left out drawn unseen inside an occlusion query. */
static volatile u32 prop_mode __attribute__((used)) = 1;
static volatile u32 prop_recheck __attribute__((used));
static u32 prop_answers[PROP_ANSWERS] __attribute__((used));
struct prop_frame_row { u32 arm, props, drawn, test, all; };
static struct prop_frame_row prop_frames[4096] __attribute__((used));
static volatile u32 prop_frame_at __attribute__((used));
static u32 prop_samples __attribute__((used)), prop_asked __attribute__((used)), prop_failed __attribute__((used));
static u32 prop_changed __attribute__((used)), prop_checked __attribute__((used));
static float prop_order[2] __attribute__((used));
static struct prop_entry prop_out[PROP_LIST];

static u32 prop_arm(void)
{
    return prop_mode == 2 ? hfr_stats.presents & 1 : prop_mode;
}

/** Adds one list to its frame's row. Times are in ticks. */
static void prop_row(u32 arm, u32 props, u32 drawn, unsigned long long test, unsigned long long all)
{
    static u32 last;
    if (last != hfr_stats.presents)
        last = hfr_stats.presents, prop_frames[++prop_frame_at % 4096] = (struct prop_frame_row){arm};
    struct prop_frame_row *r = &prop_frames[prop_frame_at % 4096];
    r->props += props, r->drawn += drawn, r->test += test, r->all += all;
}

static void prop_left_out(u32 at, const struct prop_entry *e)
{
    prop_out[at] = *e;
}

/** Measures every known buffer again and counts those whose box is no longer the one we keep. */
static void prop_recheck_all(void)
{
    for (u32 i = 0; i < PROP_BUCKETS; i++)
        for (struct prop_bounds *b = prop_buckets[i]; b; b = b->next) {
            struct extent now;
            if (b->known && b->refs && (prop_checked++, !prop_measure(b->buffer, &now) || memcmp(&now, &b->box, sizeof now)))
                prop_changed++;
        }
}

static void prop_gates(void *renderer, u32 drawn, u32 out, void *context, u32 reverse)
{
    typedef long (__stdcall *constant_fn)(void *, u32, float *, u32);
    typedef long (__stdcall *create_query_fn)(void *, u32, void **);
    typedef long (__stdcall *issue_fn)(void *, u32);
    typedef long (__stdcall *data_fn)(void *, void *, u32, u32);
    typedef long (__stdcall *state_fn)(void *, u32, u32);
    typedef long (__stdcall *read_fn)(void *, u32, u32 *);
    static const u32 states[] = {7, 14, 15, 27, 168};
    static void *query;
    u32 was[5], samples = 0;
    void *device = *(void **)(*(u8 **)((u8 *)renderer + 0x1c) + 0xc8);
    if (prop_recheck)
        prop_recheck = 0, prop_recheck_all();
    if (prop_mode != 3)
        return;
    float seen[4][4];
    const float (*ours)[4] = (const float (*)[4])((u8 *)renderer + 0x328);
    if (drawn && RU_METHOD(constant_fn, device, 95)(device, 0, &seen[0][0], 4) >= 0)
        for (int i = 0; i < 4; i++)
            for (int j = 0; j < 4; j++) {
                float same = __builtin_fabsf(seen[i][j] - ours[i][j]), turned = __builtin_fabsf(seen[i][j] - ours[j][i]);
                prop_order[0] = same > prop_order[0] ? same : prop_order[0];
                prop_order[1] = turned > prop_order[1] ? turned : prop_order[1];
            }
    if (!out)
        return;
    if (!query && RU_METHOD(create_query_fn, device, 118)(device, 9, &query) < 0) {
        prop_failed++;
        return;
    }
    for (int i = 0; i < 5; i++)
        RU_METHOD(read_fn, device, 58)(device, states[i], &was[i]), RU_METHOD(state_fn, device, 57)(device, states[i], 0);
    RU_METHOD(issue_fn, query, 6)(query, 2);
    ((mesh_list_fn)DRAW_MESH_LIST)(renderer, out, prop_out, context, reverse);
    RU_METHOD(issue_fn, query, 6)(query, 1);
    for (int i = 0; i < 5; i++)
        RU_METHOD(state_fn, device, 57)(device, states[i], was[i]);
    long got;
    while ((got = RU_METHOD(data_fn, query, 7)(query, &samples, 4, 1)) == 1)
        SwitchToThread();
    prop_asked += out, prop_failed += got != 0, prop_samples += samples;
}
