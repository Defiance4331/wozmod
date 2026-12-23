/** A body in push-apart. x, z is its centre as pushed so far, x0, z0 before, ox, oz from the root; yc is its height, h
    half the body's. ef0 is the squared distance to the nearer player. keeps: it never yields. hold: its motion holds
    its ground. runs: it is on its way to its place in the squad. live: a character of the game's, which never moves
    here. */
struct pusher {
    struct kept_member *m;
    struct kept *k;
    float x, z, yc, r, h, ef0, x0, z0, ox, oz;
    int cx, cz;
    u16 npush, bucket;
    u8 cls, lvl, body, runs, live, keeps, hold, horse;
    float yaw;
};

/** Whether b steps aside for a, by the game's order (0x420EF0): who never yields, who holds its ground, the class, the
    level, the distance to a player. A man on his way also passes those of his class who stand, and their horses. Far
    from the player the last rule never changes its mind, and a man who stood would stop him for good. */
static int steps_aside(const struct pusher *b, const struct pusher *a)
{
    if (a->keeps || b->keeps)
        return a->keeps;
    if (a->cls == b->cls && a->runs != b->runs)
        return a->runs;
    if (a->hold || b->hold)
        return a->hold;
    if (a->cls != b->cls)
        return a->cls < b->cls;
    if (a->lvl != b->lvl)
        return a->lvl > b->lvl;
    return a->ef0 < b->ef0;
}
