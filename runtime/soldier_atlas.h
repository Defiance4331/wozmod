static u16 figure_pose[CAP];

/** Asks for the pose of model at a frame of a motion, on the way there from the one in blend. A seated model is a rider,
    and his horse's request the last one. pixel is its size at the model's distance: the pose comes from the two at whole
    steps around it where that is right to a pixel, and is exact where not, or for 0. Returns 0 when the game has none. */
__attribute__((target("sse2,fpmath=sse")))
static int queue_pose(unsigned model, unsigned set, unsigned motion, float frame, const struct pose_blend *blend,
                      int seated, float pixel)
{
    set = pe_set_of(set);
    const u8 *entry = pe_entry_of(set, motion);
    if (!entry || model >= PE_BODIES || !(frame >= 0))
        return 0;
    unsigned clip = pe_clip_of(set, entry);
    if (!clip) {
        const u8 *idle = pe_entry_of(set, 0);
        if (idle)
            clip = pe_clip_of(set, idle);
    }
    if (!clip || !RP(clip, 12) || !pe_model_entries(model) || !RP(RP(0x8b6b3c, 188 * model), 64))
        return 0;
    unsigned lines = (pe_models[model].n + PE_LINE - 1) / PE_LINE;
    struct pose_source from = {0};
    if (blend && blend->left > 0 && pe_entry_of(set, blend->motion)) {
        from = (struct pose_source){pe_clip_of(set, pe_entry_of(set, blend->motion)), blend->frame, blend->left,
                                    blend->total};
        /* A change leads to frame 0, whichever frame the motion then starts at (0x405B8B). */
        if (from.clip)
            frame = 0;
        else
            from = (struct pose_source){0};
    }
    struct pose_request *r = requests + pose_count++;
    *r = (struct pose_request){{{model, set, lines, seated, clip, entry, frame, from}}};
    float error = blend_error(model == HORSE_MODEL, motion);
    if (from.clip)
        error = change_error(blend_error(0, blend->motion), error, from.total);
    float step = pose_step(pixel, error);
    /* At the end of a clip itself, 0x623770 reads past the last piece of a track. */
    if (step && (from.clip || frame != (int)frame))
        show_between(r, step, ((pe_len_fn)0x4be400)(clip) - .001f);
    return 1;
}

static void pe_clear(void)
{
    drop_gpu(&pe_tex);
    empty_atlas();
    most_rows = PE_H;
    memset(pe_models, 0, sizeof pe_models);
}

static int work_begin(void (*fn)(unsigned, unsigned, void *), void *ctx, unsigned count, unsigned least);
static void work_join(void);

struct pose_upload_batch {
    u8 *bits;
    int pitch;
    unsigned first;
    const struct pose_slot *const *slots;
    volatile LONG err;
};

static void upload_pose_entry(const struct pose_slot *slot, struct pose_scratch *scratch, u8 *bits, int pitch,
                              unsigned first, volatile LONG *err)
{
    const struct pose *p = &slot->pose;
    unsigned row = (unsigned)(slot - atlas);
    const float *root = p->seated ? pe_identity : (const float *)0x140a2f0;
    unsigned bones = pe_eval_at(scratch, p->model, p->set, p->entry, p->clip, p->frame, &p->from, root);
    if (!bones) {
        InterlockedCompareExchange(err, 1, 0);
        return;
    }
    if (p->model == HORSE_MODEL) {
        int joint = pe_local(pe_skeleton(RP(0x8b6b3c, 188 * p->model)), 5);
        if ((unsigned)joint >= bones) {
            InterlockedCompareExchange(err, 2, 0);
            return;
        }
        memcpy(saddle[row], scratch->mats[joint], 64);
    }
    const u8 *inv = RP(RP(0x8b6b3c, 188 * p->model), 64);
    pe_skin_row(scratch, pe_models + p->model, inv, (float *)(bits + (int)(row - first) * pitch), pitch / 4);
}

static void upload_pose_worker(unsigned index, unsigned lane, void *ctx)
{
    struct pose_upload_batch *b = (struct pose_upload_batch *)ctx;
    if (b->err)
        return;
    struct pose_scratch *scratch = lane ? &walkers[lane].pose : &draw_pose;
    upload_pose_entry(b->slots[index], scratch, b->bits, b->pitch, b->first, &b->err);
}

static int upload_poses(void *dev)
{
    typedef long(__stdcall * com9)(void *, u32, u32, u32, u32, u32, u32, u32, u32);
    static unsigned made;
    plan_rows();
    if (pe_tex && made != pe_rows)
        drop_gpu(&pe_tex);
    while (!pe_tex) {
        long result = RC(dev, 23, 9)(dev, PE_W, pe_rows, 1, 0, 116, 1, (u32)&pe_tex, 0);
        note_pose_rows(pe_rows, result);
        if (result >= 0) {
            made = pe_rows;
            break;
        }
        pe_tex = 0;
        if (!plan_lower()) {
            empty_atlas();
            return 0;
        }
        plan_rows();
    }
    if (!missing_count)
        return 1;
    struct {
        int pitch;
        u8 *bits;
    } lock;
    const struct pose_slot *last = missing[missing_count - 1];
    unsigned first = (unsigned)(missing[0] - atlas);
    RECT rect = {0, first, PE_W, (unsigned)(last - atlas) + last->pose.lines};
    long result = RC(pe_tex, 19, 5)(pe_tex, 0, (u32)&lock, (u32)&rect, 0);
    int ok = result >= 0;
    if (!ok)
        soldier_problem("distant soldiers: not drawn, their pose texture did not open", result);
    else {
        volatile LONG err = 0;
        if (missing_count >= 8) {
            const struct pose_slot *par[PE_H], *ser[PE_H];
            unsigned par_n = 0, ser_n = 0;
            for (unsigned i = 0; i < missing_count; i++) {
                if (missing[i]->pose.from.clip)
                    ser[ser_n++] = missing[i];
                else
                    par[par_n++] = missing[i];
            }
            struct pose_upload_batch batch = {lock.bits, lock.pitch, first, par, 0};
            int active = work_begin(upload_pose_worker, &batch, par_n, 8);
            for (unsigned i = 0; i < ser_n && !batch.err; i++)
                upload_pose_entry(ser[i], &draw_pose, lock.bits, lock.pitch, first, &batch.err);
            if (active)
                work_join();
            err = batch.err;
        } else {
            for (unsigned i = 0; i < missing_count && !err; i++)
                upload_pose_entry(missing[i], &draw_pose, lock.bits, lock.pitch, first, &err);
        }
        if (err) {
            soldier_problem(err == 2 ? "distant soldiers: not drawn, a horse has no saddle"
                               : "distant soldiers: not drawn, the game gave no pose for a model",
                      0);
            ok = 0;
        }
        if ((result = RC(pe_tex, 20, 2)(pe_tex, 0)) < 0) {
            soldier_problem("distant soldiers: not drawn, their pose texture did not close", result);
            ok = 0;
        }
    }
    if (!ok)
        empty_atlas();
    return ok;
}
