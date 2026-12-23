/** The motion a man changes from, as the game notes it at a change (0x405930): its number in his set, the frame it
    stood at, and how many frames of the change are left of how many. While any are left, the frame of his new motion
    holds (0x40D3A0). */
struct pose_blend {
    unsigned motion;
    float frame, left, total;
};
/** Begins the change from a motion of a set at a frame to another. It ends the last one, and the game cuts where the
    new entry has no frames for a change (0x4095FC). fall is his +0x18E0. */
static void start_blend(struct pose_blend *b, unsigned set, unsigned from, float frame, unsigned to, float fall)
{
    const u8 *old = pe_entry_of(set, from), *entry = pe_entry_of(set, to);
    *b = (struct pose_blend){0};
    if (!old || !entry || *(const short *)(entry + 6) <= 0 || pe_clip_of(set, old) == pe_clip_of(set, entry) ||
        (*(const u16 *)(old + 4) == to && (RWORD(old, 0x1c) & 0x80000)))
        return;
    /* A jump takes as long as it rises (0x405720). */
    float total = from == 0xb && to == 0xc ? fall : *(const short *)(entry + 6);
    if (total > 0)
        *b = (struct pose_blend){from, frame, total, total};
}
/** A change with fewer frames left is over (0x6CE45C). */
#define BLEND_OVER 1e-5f
/** One step of a change by frames. Returns whether it held the frame of the new motion. */
static int step_blend(struct pose_blend *b, float frames)
{
    if (b->left <= 0)
        return 0;
    b->left -= frames;
    if (b->left < BLEND_OVER)
        *b = (struct pose_blend){0};
    return 1;
}
