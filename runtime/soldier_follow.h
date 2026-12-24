/* A slot can reach 13: 0x44C210 swaps 12 for it. */
/** Where the followers of one leader go. Bit n of ready marks aim[n] as computed, and bit 0 the plan itself. */
struct follow_plan {
    u32 ready, generation, leader, troop, size, lead_n;
    float root[3], anchor[4], yaw;
    float aim[14][2];
};

/** The point of the body at the hip, which 0x44C7F0 and 0x44C8D0 plan from. Arrival and steering use the root, x and
    z. */
static void posed_position(const struct kept_member *m, float out[4])
{
    out[0] = m->x + m->pivot_x, out[1] = m->y + m->pivot_y, out[2] = m->z + m->pivot_z, out[3] = 1;
}
/** Fixes the place and facing of the leader that follow_target uses, until his feet move or he turns. Call it before
    step_body moves him. */
static void plan_followers(struct follow_plan *p, const u8 *s, const struct kept_member *leader, float yaw, u32 gen)
{
    float root[3] = {leader->x, leader->y, leader->z};
    u32 lead_n = *(const u16 *)(s + 0x4e);
    if (p->ready && !memcmp(p->root, root, sizeof root) && p->yaw == yaw && p->leader == RWORD(s, 8) &&
        p->troop == RWORD(s, 12) && p->size == s[0x74] && p->lead_n == lead_n && p->generation == gen)
        return;
    p->ready = 1;
    p->generation = gen;
    p->leader = RWORD(s, 8);
    p->troop = RWORD(s, 12);
    p->size = s[0x74];
    p->lead_n = lead_n;
    memcpy(p->root, root, sizeof root);
    posed_position(leader, p->anchor);
    p->yaw = yaw;
}

/** The world x and z a follower in slot goes to. Call it inside a query batch (begin_batch), after any slot swap. */
static const float *follow_target(struct follow_plan *p, const u8 *s, unsigned slot)
{
    unsigned bit = 1u << slot;
    if (!(p->ready & bit)) {
        float v[4];
        memcpy(v, p->anchor, sizeof v);
        place_follower(s, slot, v, p->yaw);
        p->aim[slot][0] = v[0];
        p->aim[slot][1] = v[2];
        p->ready |= bit;
    }
    return p->aim[slot];
}
