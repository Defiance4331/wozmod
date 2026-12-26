/** Where a step left a man, and how far behind that the step before had him: x, y, z, yaw, the frames of his motion and
    of his horse's, and those left of a change. A clip that began again since is wrap or gait_wrap frames long. pivot is
    his posed body from the root. */
struct shown {
    struct spot at;
    float x, y, z, yaw, frame, wrap, gait_frame, gait_wrap, change;
    float pivot_x, pivot_z;
};
static struct shown shown[SQUADS][13];
/** What a man was busy in where the last step left him, while shown has him busy. */
static struct pe_busy shown_busy[SQUADS][13];
/** How many men of a squad have a place in shown. The rest are seen where their last step left them. */
static u8 shown_men[SQUADS];

/** How many frames to comes after from, in a clip that starts again after frame last. */
static float frames_since(float from, float to, float last)
{
    return to >= from ? to - from : last < 0 ? 0 : to + last + 1 - from;
}
static float frame_before(float frame, float behind, float wrap)
{
    return frame - behind < 0 ? frame - behind + wrap : frame - behind;
}
/** Has the frames from now on lead from where a frame last showed man j of squad i whole to where he is now. A man's
    steps and a horse's gaits each begin where the body was (change_origin), but the squad carries a leader. */
static void show_man(unsigned i, unsigned j)
{
    const struct kept_member *m = kept[i].m + j;
    struct shown *w = &shown[i][j], was = *w;
    struct spot at = walker_spot(kept + i, j), from = j < shown_men[i] ? was.at : at;
    if (at.busy)
        shown_busy[i][j] = m->busy;
    int same_gait = from.mounted == at.mounted && from.gait == at.gait;
    int same = same_gait && from.motion == at.motion && from.busy == at.busy && from.running == at.running;
    if (!(m->body && !m->astray) && (at.mounted ? !same_gait : !same && !from.busy && !at.busy))
        from.x += was.pivot_x, from.z += was.pivot_z;
    *w = (struct shown){.at = at, .x = at.x - from.x, .y = at.y - from.y, .z = at.z - from.z,
                        .pivot_x = m->pivot_x, .pivot_z = m->pivot_z};
    if (at.mounted ? same_gait : same) {
        float pi = (float)*(const double *)0x6ce440;
        w->yaw = at.yaw - from.yaw;
        w->yaw += w->yaw > pi ? -2 * pi : w->yaw < -pi ? 2 * pi : 0;
    }
    if (same && at.motion) {
        if (at.mframe >= from.mframe)
            w->frame = at.mframe - from.mframe;
        else {
            const u8 *cast = member_cast(SQUAD(i), j);
            float last = at.running ? m->L[at.motion] : cast ? pe_last_frame(pe_set_of(cast[7]), at.motion) : -1;
            w->frame = frames_since(from.mframe, at.mframe, last), w->wrap = last + 1;
        }
    }
    if (at.mounted && same_gait) {
        if (at.gait_frame >= from.gait_frame)
            w->gait_frame = at.gait_frame - from.gait_frame;
        else {
            float last = pe_last_frame(HORSE_SET, at.gait);
            w->gait_frame = frames_since(from.gait_frame, at.gait_frame, last), w->gait_wrap = last + 1;
        }
    }
    if (same && from.blend.left > at.blend.left)
        w->at.blend = from.blend, w->at.blend.left = at.blend.left, w->change = from.blend.left - at.blend.left;
}
static void show_squad(unsigned i)
{
    for (unsigned j = 0; j < kept[i].n; j++)
        show_man(i, j);
    shown_men[i] = (u8)kept[i].n;
}
/** Where man j of squad i is seen, with part left of the way from the step before to the last one. */
static struct spot spot_before(unsigned i, unsigned j, float left)
{
    if (j >= shown_men[i])
        return walker_spot(kept + i, j);
    const struct shown *w = &shown[i][j];
    struct spot at = w->at;
    at.x -= left * w->x, at.y -= left * w->y, at.z -= left * w->z, at.yaw -= left * w->yaw;
    at.mframe = frame_before(at.mframe, left * w->frame, w->wrap);
    at.gait_frame = frame_before(at.gait_frame, left * w->gait_frame, w->gait_wrap);
    at.blend.left += left * w->change;
    return at;
}
/** What man j of squad i was busy in after the last step that is done. The one under way may have taken him on. */
static const struct pe_busy *seen_busy(unsigned i, unsigned j)
{
    return j < shown_men[i] && shown[i][j].at.busy ? &shown_busy[i][j] : &kept[i].m[j].busy;
}
static struct spot seen_spot(unsigned i, unsigned j)
{
    return spot_before(i, j, step.left);
}
