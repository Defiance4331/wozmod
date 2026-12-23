#define PE_ENTRIES 256
#define PE_LINE ((PE_ENTRIES + 2) / 3)
#define PE_W (3 * PE_LINE)
#define PE_H 16384
#define FIGURE_LIMIT (SQUADS * 13)
_Static_assert(FIGURE_LIMIT * 3 <= PE_H, "pose texture must fit every member");
/** The pose another one comes from in a change of motion: a clip at a frame, or clip 0 for none, and how many frames of
    the change are left of how many. */
struct pose_source {
    unsigned clip;
    float frame, left, total;
};
/** A pose to draw. riding: the request before it poses this rider's horse. */
struct pose_request {
    u8 model, set, lines, riding;
    unsigned clip;
    const u8 *entry;
    float frame;
    struct pose_source from;
};
static struct pose_request requests[FIGURE_LIMIT];
static unsigned pose_count;
static float pose_v[FIGURE_LIMIT];
/** A pose in the texture, at the index of its first row. horse is the pose of a rider's horse, in the row saddle, or
    none. used is the last frame that asked for it, and next the one after it in its chain. */
struct pose_slot {
    struct pose_request pose, horse;
    unsigned used, saddle;
    struct pose_slot *next;
};
static struct pose_slot atlas[PE_H];
static struct pose_slot *chains[2 * PE_H];
static struct pose_slot *missing[FIGURE_LIMIT];
static unsigned missing_count;
/** The pose texture's height: twice what the largest frame so far needed, or more. pose_v stays in units of PE_H. */
#define PE_ROWS_FIRST 1024
static unsigned pe_rows = PE_ROWS_FIRST;
/** The row where the next pose goes, the number of this frame, and how many rows it asks for. */
static unsigned next_row, pose_frame = 1, frame_rows;

static void empty_atlas(void)
{
    memset(atlas, 0, sizeof atlas);
    memset(chains, 0, sizeof chains);
    next_row = frame_rows = 0;
}

static int same_pose(const struct pose_request *a, const struct pose_request *b)
{
    return a->clip == b->clip && a->model == b->model && a->entry == b->entry && a->frame == b->frame &&
           a->set == b->set && !memcmp(&a->from, &b->from, sizeof a->from);
}
static struct pose_slot **chain_of(const struct pose_request *pose, const struct pose_request *horse)
{
    unsigned words[] = {0, 0, 0, 0, pose->clip >> 4, pose->model}, key = 0;
    memcpy(words, &pose->frame, 4), memcpy(words + 1, &pose->from.frame, 8), memcpy(words + 3, &horse->frame, 4);
    for (unsigned i = 0; i < sizeof words / sizeof *words; i++)
        key = (key ^ words[i] ^ words[i] >> 16) * 2654435761u;
    return chains + (key >> (32 - __builtin_ctz(2 * PE_H)));
}
/** Empties the rows of a pose. */
static void forget_pose(struct pose_slot *slot)
{
    struct pose_slot **at = chain_of(&slot->pose, &slot->horse);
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
/** Gives every request its row, in pose_v, and lists the new poses in the order of their rows. Returns 0, and lists
    none, when they do not fit between next_row and the end of the texture. */
static int place_poses(void)
{
    static const struct pose_request none;
    unsigned row = 0;
    missing_count = 0;
    for (unsigned i = 0; i < pose_count; ++i) {
        const struct pose_request *pose = requests + i, *horse = pose->riding ? pose - 1 : &none;
        struct pose_slot **chain = chain_of(pose, horse), *slot = *chain;
        while (slot && !(same_pose(&slot->pose, pose) && same_pose(&slot->horse, horse)))
            slot = slot->next;
        if (!slot) {
            slot = take_rows(pose->lines);
            if (!slot) {
                while (missing_count) {
                    slot = missing[--missing_count];
                    frame_rows -= slot->pose.lines;
                    forget_pose(slot);
                }
                return 0;
            }
            *slot = (struct pose_slot){*pose, *horse, 0, row, *chain};
            *chain = missing[missing_count++] = slot;
        }
        if (slot->used != pose_frame)
            frame_rows += pose->lines;
        for (unsigned line = 0; line < pose->lines; line++)
            slot[line].used = pose_frame;
        row = (unsigned)(slot - atlas);
        pose_v[i] = (row + .5f) / PE_H;
    }
    return 1;
}

/** Gives every request its row. New poses go round the texture over the oldest, and a frame's never lie at both its
    ends, as DXVK uploads all the rows between two that change
    (https://github.com/doitsujin/dxvk/blob/master/src/d3d9/d3d9_common_texture.h). When this frame alone fills more
    than half of the texture, it starts over in one twice as high. */
static void plan_rows(void)
{
    pose_frame++, frame_rows = 0;
    int placed = place_poses() || (next_row = 0, place_poses());
    while (!placed || (frame_rows > pe_rows / 2 && pe_rows < PE_H)) {
        empty_atlas();
        if (pe_rows < PE_H)
            pe_rows *= 2;
        placed = place_poses();
    }
}
