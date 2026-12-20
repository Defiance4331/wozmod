/* A live follower can retain a high slot after casualties. A swap can
   select slot 13, and two followers can select the same slot. */
struct follow_plan {
    u32 ready, generation, leader, troop, size, lead_n;
    float anchor[4], yaw;
    float aim[14][2];
};

/* Freeze the original formation key before step_body moves the leader.
   Keep the sweep height from that snapshot even for a slot first used
   later. Bit zero denotes the anchor, which needs no slot query. */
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

/* Called inside walk_tick's query batch, after any slot swap. */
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
