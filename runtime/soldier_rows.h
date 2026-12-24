#define PE_ENTRIES 256
#define PE_LINE ((PE_ENTRIES + 2) / 3)
#define PE_W (3 * PE_LINE)
#define PE_H 16384
#define PE_LINES ((PE_ENTRIES + PE_LINE - 1) / PE_LINE)
/** The most men and horses that one draw can ever show. */
#define FIGURE_LIMIT (PE_H / (2 * PE_LINES))
_Static_assert(FIGURE_LIMIT * 2 * PE_LINES <= PE_H, "an empty pose texture must fit both poses of all of them");
/** The pose another one comes from in a change of motion: a clip at a frame, or clip 0 for none, and how many frames of
    the change are left of how many. */
struct pose_source {
    unsigned clip;
    float frame, left, total;
};
/** A pose of a model, in lines rows of the texture. seated: it is a rider's, seen from his saddle. */
struct pose {
    u8 model, set, lines, seated;
    unsigned clip;
    const u8 *entry;
    float frame;
    struct pose_source from;
};
/** What a man or a horse shows: the first pose, and part of the way from there to the second one. A rider's request
    follows his horse's. */
struct pose_request {
    struct pose pose[2];
    float part;
};
static struct pose_request requests[FIGURE_LIMIT];
static unsigned pose_count;
/** The first row of each pose of a request. */
static unsigned pose_row[FIGURE_LIMIT][2];
/** A pose in the texture, at the index of its first row. used is the last frame that asked for it, and next the one
    after it in its chain. */
struct pose_slot {
    struct pose pose;
    unsigned used;
    struct pose_slot *next;
};
static struct pose_slot atlas[PE_H];
static struct pose_slot *chains[2 * PE_H];
static struct pose_slot *missing[2 * FIGURE_LIMIT];
static unsigned missing_count;
/** The pose texture's height: twice what the largest frame so far needed, or more. */
#define PE_ROWS_FIRST 4096
#define PE_ROWS_LEAST 512
static unsigned pe_rows = PE_ROWS_FIRST;
/** The greatest height to ask of Direct3D: less than PE_H once it has refused a pose texture. Cards of Direct3D 10 end at
    8,192 (https://learn.microsoft.com/windows/win32/direct3d11/overviews-direct3d-11-devices-downlevel-intro). */
static unsigned most_rows = PE_H;
/** The most men and horses that one draw shows. A battle with more takes several. */
static unsigned draw_limit(void)
{
    return most_rows / (2 * PE_LINES);
}
/** The row where the next pose goes, the number of this frame, and how many rows it asks for. */
static unsigned next_row, pose_frame = 1, frame_rows;

static void empty_atlas(void)
{
    memset(atlas, 0, sizeof atlas);
    memset(chains, 0, sizeof chains);
    next_row = frame_rows = 0;
}

/** How far a blend of two poses a whole frame apart is at most from the pose between them, in units, for a man or a horse
    in a motion of his set: what the game's own clips come to, with weapons. Of poses half a frame apart it is at most .4
    of that. Infinite for a motion not listed, as some blows cut within a frame. */
static float blend_error(int horse, unsigned motion)
{
    static const u8 man[] = {3, 16, 6, 8, 7, 3, 3, 4, 4, 3, 4}, mount[] = {3, 3, 3, 15, 15, 5, 5, 5, 15, 5};
    if (horse)
        return motion < sizeof mount ? mount[motion] : __builtin_inff();
    if (motion < sizeof man)
        return man[motion];
    return motion - 0x57 < 4 ? 7 : motion - 0x73 < 3 ? 4 : __builtin_inff();
}
/** The same for a change between motions of these errors that takes so many frames. */
static float change_error(float from, float to, float frames)
{
    return from + to < __builtin_inff() ? 700 / (frames * frames) : __builtin_inff();
}
/** The step between two poses to blend, in frames, that is right to a pixel, or 0 where only the pose itself is. pixel is
    its size at the figure's distance, and error the blend_error or change_error. */
static float pose_step(float pixel, float error)
{
    return pixel >= error ? 1 : pixel >= .4f * error ? .5f : 0;
}
/** Has r, whose first pose is the one to show, show instead the two around it that lie at whole steps of the clip, or of
    the change of motion: those come again, and stay in the texture. last is the last frame of the clip with a pose. */
static void show_between(struct pose_request *r, float step, float last)
{
    struct pose *a = r->pose, *b = a + 1;
    int changing = a->from.clip != 0;
    float at = changing ? a->from.left : a->frame, end = changing ? a->from.total : last;
    float low = (int)(at / step) * step, high = low + step < end ? low + step : end;
    if (at == low || at >= high)
        return;
    *b = *a;
    if (changing)
        a->from.left = high, b->from.left = low;
    else
        a->frame = low, b->frame = high;
    r->part = (changing ? high - at : at - low) / (high - low);
}

static int same_pose(const struct pose *a, const struct pose *b)
{
    return a->clip == b->clip && a->model == b->model && a->entry == b->entry && a->frame == b->frame &&
           a->set == b->set && a->seated == b->seated && !memcmp(&a->from, &b->from, sizeof a->from);
}
static struct pose_slot **chain_of(const struct pose *pose)
{
    unsigned words[] = {0, 0, 0, pose->clip >> 4, pose->model}, key = 0;
    memcpy(words, &pose->frame, 4), memcpy(words + 1, &pose->from.frame, 8);
    for (unsigned i = 0; i < sizeof words / sizeof *words; i++)
        key = (key ^ words[i] ^ words[i] >> 16) * 2654435761u;
    return chains + (key >> (32 - __builtin_ctz(2 * PE_H)));
}
/** Empties the rows of a pose. */
static void forget_pose(struct pose_slot *slot)
{
    struct pose_slot **at = chain_of(&slot->pose);
    while (*at != slot)
        at = &(*at)->next;
    *at = slot->next;
    memset(slot, 0, slot->pose.lines * sizeof *slot);
}
/** Takes the next so many rows in a line that neither this frame nor the last one asked for. Returns NULL when there
    are none up to the end of the texture. */
static struct pose_slot *take_rows(unsigned lines)
{
    unsigned row = next_row;
    for (unsigned found = 0; found < lines; row++) {
        if (row == pe_rows)
            return NULL;
        found = atlas[row].used + 1 < pose_frame ? found + 1 : 0;
    }
    next_row = row;
    for (unsigned i = row - lines; i < row; i++)
        if (atlas[i].pose.clip)
            forget_pose(atlas + i);
    return atlas + row - lines;
}
/** Finds the rows of a pose, or takes some for it and lists it as new. Returns NULL when they do not fit between
    next_row and the end of the texture. */
static struct pose_slot *place_pose(const struct pose *pose)
{
    struct pose_slot **chain = chain_of(pose), *slot = *chain;
    while (slot && !same_pose(&slot->pose, pose))
        slot = slot->next;
    if (!slot) {
        slot = take_rows(pose->lines);
        if (!slot)
            return NULL;
        *slot = (struct pose_slot){*pose, 0, *chain};
        *chain = missing[missing_count++] = slot;
    }
    if (slot->used != pose_frame)
        frame_rows += pose->lines;
    for (unsigned line = 0; line < pose->lines; line++)
        slot[line].used = pose_frame;
    return slot;
}
/** Gives every request its rows, in pose_row, and lists the new poses in the order of their rows. Returns 0, and lists
    none, when they do not fit between next_row and the end of the texture. */
static int place_poses(void)
{
    missing_count = 0;
    for (unsigned i = 0; i < pose_count; ++i)
        for (unsigned k = 0; k < 2; k++) {
            if (k && !requests[i].part) {
                pose_row[i][1] = pose_row[i][0];
                break;
            }
            struct pose_slot *slot = place_pose(requests[i].pose + k);
            if (!slot) {
                while (missing_count) {
                    slot = missing[--missing_count];
                    frame_rows -= slot->pose.lines;
                    forget_pose(slot);
                }
                return 0;
            }
            pose_row[i][k] = (unsigned)(slot - atlas);
        }
    return 1;
}

/** Gives every request its rows. New poses go round the texture over the oldest, and a frame's never lie at both its
    ends, as DXVK uploads all the rows between two that change
    (https://github.com/doitsujin/dxvk/blob/master/src/d3d9/d3d9_common_texture.h). When this frame alone fills more
    than half of the texture, it starts over in one twice as high. */
static void plan_rows(void)
{
    pose_frame++, frame_rows = 0;
    int placed = place_poses() || (next_row = 0, place_poses());
    while (!placed || (frame_rows > pe_rows / 2 && pe_rows < most_rows)) {
        empty_atlas();
        if (pe_rows < most_rows)
            pe_rows *= 2;
        placed = place_poses();
    }
}

/** Settles for half the height, after Direct3D refused this one. Returns 0 when that is no use, or too little for the men
    already asked for, whom a later draw then shows. */
static int plan_lower(void)
{
    if (pe_rows <= PE_ROWS_LEAST)
        return 0;
    most_rows = pe_rows /= 2;
    empty_atlas();
    return pose_count <= draw_limit();
}

/** The posed joint 5 of the horse in a row, which is where its rider sits (0x41DD7B). */
static float saddle[PE_H][16] __attribute__((aligned(16)));
/** What the vertex shader gets for a figure that shows request i: where it stands, or the saddle it sits in. */
static struct res_item figure_item(const struct figure *f, unsigned i)
{
    const struct pose_request *r = requests + i;
    struct res_item item = {.alpha = f->alpha, .part = r->part};
    for (int k = 0; k < 2; k++)
        item.row[k] = (pose_row[i][k] + .5f) / PE_H;
    if (r->pose[0].seated)
        stand_in_saddle(&item, f, saddle[pose_row[i - 1][0]], saddle[pose_row[i - 1][1]], r[-1].part);
    else
        stand_on_ground(&item, f);
    return item;
}
/** The vertex shader's c5: the size of a texel, 0, the texture's share of its greatest height upside down, and 1. */
static void shader_constants(float c5[4])
{
    c5[0] = 1.f / PE_W, c5[1] = 0, c5[2] = (float)PE_H / pe_rows, c5[3] = 1;
}
