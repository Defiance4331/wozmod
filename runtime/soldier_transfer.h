/** Where the members of squad i stand, by member number: one the game has added since the squad's last step, in his place
    of the formation. The array is valid until the next call. */
static const struct spot *squad_spots(unsigned i)
{
    static struct spot at[13];
    const u8 *s = SQUAD(i);
    const struct kept *k = kept_for(i, kept + i);

    const unsigned men = s[0x74] < 12 ? s[0x74] + 1 : 13, kept_men = k ? k->n : 0;
    if (kept_men < men)
        formation_upto(i, men - 1, at);
    for (unsigned j = 0; j < men && j < kept_men; j++)
        at[j] = seen_spot(i, j);
    return at;
}
/** Takes member j of squad s at world out of a wall, within reach of his leader, whom the middle of the squad's last
    open cell (0x440658) reaches. */
static void place_in_reach(const u8 *s, const struct kept *k, unsigned j, float *world)
{
    float middle[4], leader[3] = {k->m[0].x, k->m[0].y, k->m[0].z};
    save_query();
    cell_middle(s, middle);
    leave_wall(middle, leader);
    leave_wall(j ? leader : middle, world);
    restore_query();
}
/** Hook at 0x4406DF: after the formation placement, before set_actor_position. */
static void note_spawn(struct frame *f)
{
    u8 *s = (u8 *)f->ebp, *u = (u8 *)f->esi, *a = (u8 *)f->edi;
    unsigned i = (unsigned)(s - SQUAD(0)) / 0x88, j = u[0x7f], k = (unsigned)(u - UNIT(0)) / 0xd0;
    if (i >= SQUADS || i != initializing || j >= 13 || k >= 222)
        return;
    float *pos = (float *)(f->esp + 0x2c);
    const struct kept *kk = kept_for(i, kept + i);
    const struct kept_member *member = kk && j < kk->n ? kk->m + j : NULL;
    struct spot seen = member ? seen_spot(i, j) : (struct spot){0};
    bindings[k] = (struct binding){i, j, member ? member->identity : new_identity()};
    push_ai_eee = a[0xeee];
    if (member) {
        pos[0] = seen.x, pos[1] = seen.y, pos[2] = seen.z;
        if (!comes(i, j))
            met_before(a, pos[0], pos[2]);
        place_in_reach(s, kk, j, pos);
        *(float *)(a + 0x54) = *(float *)(a + 0x18f4) = seen.yaw;
        if (member->path)
            u[0x7d] = 1;
        u[0x7f] = member->slot;
    } else if (j) {
        struct spot form[13];
        formation_upto(i, j, form);
        if (form[j].placed_off)
            pos[0] = form[j].x, pos[2] = form[j].z;
    }
    /* The spawn writes only the yaw, but the followers' first think (0x447080) reads the forward vector, which the
       character step writes later (0x411D7A). */
    sin_cos(*(float *)(a + 0x54), (float *)(a + 0x70), (float *)(a + 0x78));
    *(float *)(a + 0x74) = 0;
}
/** Has actor a play a motion of its set from a frame, facing as it does. */
static void play_from(u8 *a, unsigned motion, float frame)
{
    *(u8 **)(a + 0x18d0) = RP(a, 0x18cc);
    *(u8 **)(a + 0x18cc) = RP(RP(a, 0xe98), 8) + motion * 0x24;
    *(float *)(a + 0x18d8) = frame;
    *(u32 *)(a + 0x18dc) = 0;
    *(float *)(a + 0x18ec) = 0;
    *(float *)(a + 0x18f4) = *(const float *)(a + 0x54);
    *(u32 *)(a + 0x1938) &= ~0x40u;
}
/** Lays actor a's body where m's is. The game moves the root there when the next motion starts (0x405670). */
static void lay_body(u8 *a, const struct kept_member *m)
{
    *(float *)(a + 0x80) = m->pivot_x, *(float *)(a + 0x88) = m->pivot_z;
    *(float *)(a + 0xc0) = *(const float *)(a + 0x40) + m->pivot_x;
    *(float *)(a + 0xc8) = *(const float *)(a + 0x48) + m->pivot_z;
}
/** The change of motion that an actor came back in, as it stands after tick. It waits for his model, which the game
    gives him only after his first step (0x507961). unit and identity are the man's, for his horse too. Until the change
    is over, the actor stays at frame of the motion at entry. */
struct raised_change {
    unsigned unit, identity, tick;
    const u8 *entry;
    float frame;
    struct pose_blend blend;
};
static struct raised_change raised_changes[255];
/** Has actor a, who comes back as m with a unit, go on with a change. */
static void keep_change(const u8 *a, unsigned unit, const struct kept_member *m, struct pose_blend blend, unsigned tick)
{
    raised_changes[((u32)a - 0x9de420) / 8704] =
        (struct raised_change){unit, m->identity, tick, RP(a, 0x18cc), *(const float *)(a + 0x18d8), blend};
}
/** The change that actor a is in, with a model or still without one. */
static struct pose_blend change_of(const u8 *a)
{
    return RP(a, 0xea4) ? blend_of(a) : raised_changes[((u32)a - 0x9de420) / 8704].blend;
}
/** Hook at 0x507979: the game has given out this tick's models (0x505D00), and poses them next (0x41D820). Fills the
    model of a raised actor as 0x405930 does at a change. */
static void hand_over_changes(void)
{
    for (unsigned k = 0; k < 255; k++) {
        struct raised_change *c = raised_changes + k;
        if (!(c->blend.left > 0))
            continue;
        u8 *a = (u8 *)(0x9de420 + 8704 * k), *man = RP(UNIT(c->unit), 0x14), *slot = RP(a, 0xea4);
        if (c->identity != bindings[c->unit].identity || (man != a && (!man || linked_horse(man) != a)) ||
            RP(a, 0x18cc) != c->entry) {
            c->blend = (struct pose_blend){0};
            continue;
        }
        if (c->tick != battle_tick)
            c->tick = battle_tick, step_blend(&c->blend, tr.step);
        *(float *)(a + 0x18d8) = c->frame;
        if (!slot)
            continue;
        *(float *)(slot + 0x17c) = c->blend.left, *(float *)(slot + 0x180) = c->blend.total;
        *(float *)(slot + 0x18c) = c->blend.frame, *(u32 *)(slot + 0x190) = c->blend.motion;
        *(float *)(slot + 0x194) = 0, *(u32 *)(slot + 0x198) = *(const u16 *)c->entry;
        c->blend = (struct pose_blend){0};
    }
}
/** Hook at 0x44071B: the game has set up the route and waypoint, and the actor has its final yaw. */
static void handover(struct frame *f)
{
    u8 *u = (u8 *)f->esi, *a = (u8 *)f->edi;
    unsigned k = (unsigned)(u - UNIT(0)) / 0xd0;
    unsigned j = bound_member(k, initializing);
    if (initializing >= SQUADS || j == NO_MEMBER)
        return;
    const struct kept *kk = kept_for(initializing, kept + initializing);
    if (!kk || j >= kk->n)
        return;
    const struct kept_member *m = kk->m + j;
    if (steps_wait(m))
        return;
    int impulse = !m->input && (m->c0 & 0x30);
    if (m->input || impulse) {
        u32 c0 = RWORD(u, 0xc0) & ~0x3bu;
        float v[4] = {impulse ? m->ivx : m->raw_x, 0, impulse ? m->ivz : m->raw_z, 0};
        if (m->input && m->path) {
            /* 0x44C080 compares the next goal with the request at unit+0x18. */
            memcpy(u + 0x18, m->requested, sizeof m->requested);
            /* The spawn rolls rec+0x20 (0x440396), and a plan depends on it (0x4AA1A0). */
            int compatible = RWORD(u, 0x58) == RWORD(m->rec, 0x20);
            if (compatible)
                memcpy(u + 0x38, m->rec, sizeof m->rec);
            *(float *)(u + 0x30) = m->wpx, *(float *)(u + 0x34) = m->wpz;
            if (compatible)
                c0 |= (m->bit2 ? 2u : 0) | (m->bit8 ? 8u : 0);
            if (!compatible || m->refresh || !m->bit2)
                c0 |= 4;
            u[0x7d] = 1;
        } else if (impulse) {
            c0 |= m->c0 & 0x30;
        }
        *(u32 *)(u + 0xc0) = c0;
        *(u32 *)(a + 0xedc) = 0;
        ((void (*)(u8 *, float *))0x408110)(a, v);
    }
    struct spot seen = seen_spot(initializing, j);
    if (seen.running && RP(a, 0xe98) && RP(RP(a, 0xe98), 8)) {
        play_from(a, seen.motion, seen.mframe);
        lay_body(a, m);
    }
}
/** Hands each rider of squad s his horse as it was: the spawn turns it to the squad (0x43FF57), lays that on the rider
    (0x46A730), and starts both from their first motion. first is the number of the leader's unit. */
static void hand_over_horses(const u8 *s, unsigned first)
{
    unsigned i = (unsigned)(s - SQUAD(0)) / 0x88, steps = 0;
    const struct kept *k = kept_for(i, kept + i);
    if (!k || first >= 222)
        return;
    for (const u8 *u = UNIT(first); u && steps < 13; u = RP(u, 4), steps++) {
        unsigned unit = (unsigned)(u - UNIT(0)) / 0xd0, j = bound_member(unit, i);
        u8 *a = RP(u, 0x14), *horse = a ? linked_horse(a) : NULL;
        if (j >= k->n || !horse || !k->m[j].mounted)
            continue;
        const struct kept_member *m = k->m + j;
        struct spot seen = seen_spot(i, j);
        *(float *)(a + 0x54) = *(float *)(horse + 0x54) = seen.yaw;
        sin_cos(seen.yaw, (float *)(horse + 0x70), (float *)(horse + 0x78));
        *(float *)(horse + 0x74) = 0;
        play_from(horse, seen.gait, seen.gait_frame);
        lay_body(horse, m);
        if (!comes(i, j))
            met_before(horse, seen.x, seen.z);
        play_from(a, seen.motion, seen.mframe);
        keep_change(horse, unit, m, m->ride.change, battle_tick);
        keep_change(a, unit, m, seen.blend, battle_tick);
    }
}
/** Has actor a, with a unit, go on as man j of squad i, one tick after he was last seen in a motion he is busy in. Returns
    0 when that is over then, or not of the actor's set. */
static int seed_busy(u8 *a, unsigned unit, unsigned i, unsigned j)
{
    const struct kept_member *m = kept[i].m + j;
    struct pe_busy sample = *seen_busy(i, j), *b = &sample;
    float left = step.left - tr.step;
    struct spot seen = spot_before(i, j, left > 0 ? left : 0);
    if (left < 0) {
        b->dt *= -left;
        pe_busy_step(b, &seen.blend);
        seen.motion = b->motion, seen.mframe = b->frame, seen.y = b->y;
    }
    if (!b->active || RP(a, 0xe98)[0x1c] != b->set)
        return 0;
    ((void(__cdecl *)(u8 *, u32, u32))0x4089e0)(a, seen.motion, 0);
    *(float *)(a + 0x18d8) = seen.mframe, *(u32 *)(a + 0x18dc) = b->loops;
    if (b->queued)
        *(const u8 **)(a + 0x18d4) = pe_entry_of(b->set, b->queued - 1u);
    if (b->airborne)
        *(float *)(a + 0x44) = seen.y, *(float *)(a + 0x18e0) = b->v, *(float *)(a + 0x18e8) = b->thrown,
                       *(u32 *)(a + 0x1938) |= 2;
    u8 *slot = RP(a, 0xea4);
    if (slot && *(const float *)(slot + 0x180) > 0)
        *(float *)(slot + 0x17c) = 0, *(float *)(slot + 0x180) = 0;
    keep_change(a, unit, m, seen.blend, battle_tick + 1);
    return 1;
}
static void seed_idle(struct frame *f)
{
    u8 *a = (u8 *)f->edi, *s = (u8 *)f->ebp, *u = (u8 *)f->esi;
    unsigned i = (unsigned)(s - SQUAD(0)) / 0x88, j = u[0x7f];
    if (i >= SQUADS || initializing != i || j >= 13 || !RP(a, 0xe98) || !RP(a, 0x18cc) || motion_index(a) != 0)
        return;
    u32 last;
    /* 0x4031A0 takes the motion entry in eax and the actor in ecx. */
    u8 *self = a;
    __asm__ volatile("call *%2"
                     : "=a"(last), "+c"(self)
                     : "r"(0x4031a0), "a"(RP(a, 0x18cc))
                     : "st", GAME_CALL_CLOBBERS);
    const struct kept *k = kept_for(i, kept + i);
    const struct kept_member *m = k && j < k->n ? k->m + j : NULL;
    unsigned unit = (unsigned)(u - UNIT(0)) / 0xd0;
    if (m && seen_busy(i, j)->active && seed_busy(a, unit, i, j))
        return;
    struct spot p = m ? seen_spot(i, j) : (struct spot){0};
    if (p.busy)
        p = walker_spot(k, j);
    float frame = spot_frame(&p, battle_tick, i, j, pe_idle_length(i, j));
    while (frame >= last + 1.f)
        frame -= last + 1.f;
    *(float *)(a + 0x18d8) = frame;
    if (m)
        keep_change(a, unit, m, p.blend, battle_tick);
}
