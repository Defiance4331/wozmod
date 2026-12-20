#define PE_ENTRIES 256
/* One texel per matrix column. Three lines hold all 256 entries.
   Weapons share their wearer's pose. Each batch fits even with unique poses. */
#define PE_LINE ((PE_ENTRIES + 2) / 3)
#define PE_W (3 * PE_LINE)
#define PE_H 16384
#define FIGURE_LIMIT (SQUADS * 13)
_Static_assert(FIGURE_LIMIT * 3 <= PE_H, "pose texture must fit every member");
/* Cache only frames that were actually drawn. The set of reachable fractional
   frames depends on the monitor rate. Baking them all up front overflows the
   texture at rates such as 144 Hz. Resolve a whole draw before uploading so
   replacing a full cache can never invalidate an earlier figure in that draw. */
struct pose_request {
    unsigned model, set, clip, lines;
    const u8 *entry;
    float frame;
    unsigned riding; /* The preceding request poses this rider's horse. */
};
static struct pose_request requests[FIGURE_LIMIT];
static unsigned pose_count;
static float pose_v[FIGURE_LIMIT];
struct pose_slot {
    struct pose_request pose;
    unsigned row, parent; /* saddle row + 1, zero for an independent pose */
};
static struct pose_slot atlas[2 * PE_H]; /* one or more rows per pose, at most half full */
static unsigned atlas_rows;
static struct pose_slot *missing[FIGURE_LIMIT];
static unsigned missing_count;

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
        /* Rows remain stable for the life of this atlas. Rebuild links on rollover. */
        unsigned parent = p.riding ? (unsigned)(pose_v[i - 1] * PE_H) + 1 : 0;
        unsigned bits;
        memcpy(&bits, &p.frame, sizeof bits);
        /* Multiplicative hash into the upper 15 bits, one slot per half row. */
        unsigned key =
            ((bits ^ (bits >> 16) ^ (p.clip >> 4) ^ p.model ^ parent) * 2654435761u) >> (32 - __builtin_ctz(2 * PE_H));
        struct pose_slot *slot = atlas + key;
        while (slot->pose.clip) {
            struct pose_request *q = &slot->pose;
            if (q->clip == p.clip && q->model == p.model && q->entry == p.entry && q->frame == p.frame &&
                q->set == p.set && slot->parent == parent)
                break;
            key = (key + 1) % (2 * PE_H);
            slot = atlas + key;
        }
        if (!slot->pose.clip) {
            unsigned lines = p.lines;
            if (atlas_rows + lines > PE_H)
                return 0;
            *slot = (struct pose_slot){p, atlas_rows, parent};
            atlas_rows += lines;
            missing[missing_count++] = slot;
        }
        pose_v[i] = (slot->row + .5f) / PE_H;
    }
    return 1;
}

/* Return the first row to upload. A full cache is replaced as a unit. */
static unsigned plan_rows(void)
{
    unsigned first = atlas_rows;
    if (place_poses())
        return first;
    empty_atlas();
    /* Even at maximum palette size each figure fits in three rows. */
    place_poses();
    return 0;
}
