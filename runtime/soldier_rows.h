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
/** A pose in the atlas. parent is the row of its horse's pose + 1, or 0 for a pose with a root of its own. */
struct pose_slot {
    struct pose_request pose;
    unsigned row, parent;
};
static struct pose_slot atlas[2 * PE_H];
_Static_assert(sizeof atlas / sizeof *atlas > PE_H, "place_poses must reach an empty slot");
static unsigned atlas_rows;
static struct pose_slot *missing[FIGURE_LIMIT];
static unsigned missing_count;
/** The pose texture's height: twice what the largest frame so far needed, or more. pose_v stays in units of PE_H. */
#define PE_ROWS_FIRST 1024
static unsigned pe_rows = PE_ROWS_FIRST;

static void empty_atlas(void)
{
    memset(atlas, 0, sizeof atlas);
    atlas_rows = 0;
}

static int place_poses(void)
{
    missing_count = 0;
    for (unsigned i = 0; i < pose_count; ++i) {
        struct pose_request p = requests[i];
        unsigned parent = p.riding ? (unsigned)(pose_v[i - 1] * PE_H) + 1 : 0;
        unsigned bits, from[2];
        memcpy(&bits, &p.frame, sizeof bits);
        memcpy(from, &p.from.frame, sizeof from);
        bits ^= (from[0] * 31 + from[1]) * 40503u;
        unsigned key =
            ((bits ^ (bits >> 16) ^ (p.clip >> 4) ^ p.model ^ parent) * 2654435761u) >> (32 - __builtin_ctz(2 * PE_H));
        struct pose_slot *slot = atlas + key;
        while (slot->pose.clip) {
            struct pose_request *q = &slot->pose;
            if (q->clip == p.clip && q->model == p.model && q->entry == p.entry && q->frame == p.frame &&
                q->set == p.set && slot->parent == parent && !memcmp(&q->from, &p.from, sizeof p.from))
                break;
            key = (key + 1) % (2 * PE_H);
            slot = atlas + key;
        }
        if (!slot->pose.clip) {
            unsigned lines = p.lines;
            if (atlas_rows + lines > pe_rows)
                return 0;
            *slot = (struct pose_slot){p, atlas_rows, parent};
            atlas_rows += lines;
            missing[missing_count++] = slot;
        }
        pose_v[i] = (slot->row + .5f) / PE_H;
    }
    return 1;
}

/** Gives every request its row, in pose_v, and returns the first row to upload. A full atlas starts over from row 0,
    in a texture twice as high when this frame alone fills more than half of it. */
static unsigned plan_rows(void)
{
    unsigned first = atlas_rows;
    if (place_poses())
        return first;
    empty_atlas();
    while ((!place_poses() || atlas_rows > pe_rows / 2) && pe_rows < PE_H)
        empty_atlas(), pe_rows *= 2;
    return 0;
}
