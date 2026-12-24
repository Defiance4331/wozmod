static u16 figure_pose[CAP];

/** Asks for the pose of model at a frame of a motion, on the way there from the one in blend. A seated model is a rider,
    and his horse's request the last one. pixel is its size at the model's distance: the pose comes from the two at whole
    steps around it where that is right to a pixel, and is exact where not, or for 0. Returns 0 when the game has none. */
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

static int upload_poses(void *dev)
{
    typedef long(__stdcall * com9)(void *, u32, u32, u32, u32, u32, u32, u32, u32);
    static unsigned made, refused;
    plan_rows();
    if (pe_tex && made != pe_rows)
        drop_gpu(&pe_tex);
    while (!pe_tex) {
        long result = RC(dev, 23, 9)(dev, PE_W, pe_rows, 1, 0, 116, 1, (u32)&pe_tex, 0);
        if (result >= 0) {
            made = pe_rows, refused = 0;
            break;
        }
        if (refused != pe_rows)
            note_value("distant soldiers: Direct3D refused a pose texture of this height:", pe_rows);
        refused = pe_rows, pe_tex = 0;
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
    int ok = RC(pe_tex, 19, 5)(pe_tex, 0, (u32)&lock, (u32)&rect, 0) >= 0;
    if (ok) {
        for (unsigned i = 0; i < missing_count; i++) {
            const struct pose *p = &missing[i]->pose;
            unsigned row = (unsigned)(missing[i] - atlas);
            const float *root = p->seated ? pe_identity : (const float *)0x140a2f0;
            unsigned bones = pe_eval_at(&draw_pose, p->model, p->set, p->entry, p->clip, p->frame, &p->from, root);
            if (!bones) {
                ok = 0;
                break;
            }
            if (p->model == HORSE_MODEL) {
                int joint = pe_local(pe_skeleton(RP(0x8b6b3c, 188 * p->model)), 5);
                if ((unsigned)joint >= bones) {
                    ok = 0;
                    break;
                }
                memcpy(saddle[row], draw_pose.mats[joint], 64);
            }
            const u8 *inv = RP(RP(0x8b6b3c, 188 * p->model), 64);
            pe_skin_row(pe_models + p->model, inv, (float *)(lock.bits + (row - first) * lock.pitch), lock.pitch / 4);
        }
        if (RC(pe_tex, 20, 2)(pe_tex, 0) < 0)
            ok = 0;
    }
    if (!ok)
        empty_atlas();
    return ok;
}
/** Binds the pose texture to vertex sampler 0. Returns nonzero when the device refuses it. */
static int pe_bind(void *dev)
{
    float c5[4];
    if (!pe_tex)
        return 0;
    shader_constants(c5);
    if (RC(dev, 65, 3)(dev, 257, (u32)pe_tex) < 0)
        return 1;
    for (u32 t = 5; t <= 7; t++)
        RC(dev, 69, 4)(dev, 257, t, t == 7 ? 0 : 1);
    RC(dev, 69, 4)(dev, 257, 1, 3), RC(dev, 69, 4)(dev, 257, 2, 3);
    return RC(dev, 94, 4)(dev, 5, (u32)c5, 1) < 0;
}
