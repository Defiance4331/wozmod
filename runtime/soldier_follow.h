/* A slot can reach 13: 0x44C210 swaps 12 for it. */
/** Where the followers of one leader go. Bit n of ready marks aim[n] as computed, and bit 0 the plan itself. */
struct follow_plan {
    u32 ready, generation, leader, troop, size, lead_n;
    float anchor[4], yaw;
    float aim[14][2];
};

/** Fixes the leader position (base) and facing that follow_target uses. Call it before step_body moves the leader. */
static void plan_followers(struct follow_plan *p, const u8 *s, const float base[4], float yaw, u32 gen)
{
    u32 lead_n = *(const u16 *)(s + 0x4e);
    if (p->ready && p->anchor[0] == base[0] && p->anchor[2] == base[2] && p->yaw == yaw &&
        p->leader == RWORD(s, 8) && p->troop == RWORD(s, 12) && p->size == s[0x74] &&
        p->lead_n == lead_n && p->generation == gen)
        return;
    p->ready = 1;
    p->generation = gen;
    p->leader = RWORD(s, 8);
    p->troop = RWORD(s, 12);
    p->size = s[0x74];
    p->lead_n = lead_n;
    memcpy(p->anchor, base, sizeof p->anchor);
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
