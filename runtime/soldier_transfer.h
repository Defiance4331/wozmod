/** The place in the round of decisions, which are 0x140A388 of the game's 255 units a tick (0x4482C0). */
static unsigned decision_round;
/** Whether member j of squad i decides in this tick where it goes. */
static int decides(unsigned i, unsigned j)
{
    return (i * 13 + j + 255 - decision_round) % 255 < RWORD(0x140a388, 0);
}
/** Whether squad s was placed elsewhere since the last tick, by any of the game's ways to (0x43ADF0, 0x4F2A30,
    0x434E90): no march goes that far. */
static int placed_elsewhere(const u8 *s, const struct kept *k)
{
    float x = *(const float *)(s + 0x30) - (k->body_seen ? k->pax : k->ax);
    float z = *(const float *)(s + 0x34) - (k->body_seen ? k->paz : k->az);
    return (k->body_seen || !k->seeded) && x * x + z * z > 500.f * 500.f;
}
static void walk_tick(void)
{
    unsigned now = battle_tick;
    int think = !!tr.tick60;
    float dt = tr.step;
    update_stage_generation();
    begin_batch();
    struct walk_batch batch = {0};
    search_left = SEARCH_MOST;
    for (unsigned i = 2; i < SQUADS; i++) {
        const u8 *s = SQUAD(i);
        struct kept *k = kept + i;
        if (k->tick && (!(SQUAD_FLAGS(s) & 1) || placed_elsewhere(s, k)))
            retire_squad(s, WALK_REPLACED);
        if (!drawn_off_field(s))
            continue;
        int changed;
        if (!kept_for(i, k))
            reseed(i, k, now);
        unsigned last = s[0x74] < 12 ? s[0x74] : 12;
        float lead_yaw = *(const float *)(s + 0x20);
        if (k->n > last + 1)
            k->n = last + 1;
        if (k->n <= last) {
            const struct spot *tg = squad_targets(i, &changed);
            for (; k->n <= last; k->n++)
                seed_member(i, k->n, k->m + k->n, tg + k->n);
        }
        for (unsigned j = 0; j <= last; j++)
            if (k->m[j].body)
                lead_yaw = k->m[j].yaw;
        struct facing lead = facing_of(lead_yaw), guard = {0};
        /* The game swaps slots only while the leader has not reached its own target (0x44C87E). */
        const struct kept_member *leader = k->m;
        float root[3] = {leader->x, leader->y, leader->z}, goal[3] = {leader->tx, 0, leader->tz};
        int lead_away = leader->body && !reached(root, goal, leader->radius2);
        if (think)
            plan_followers(&tgt_cache[i].follow, s, k->m, lead_yaw, stage_generation());
        if (s[0x79] == 3 || s[0x79] == 4)
            guard = facing_of(*(const float *)(s + 0x20));
        struct walk_job *job = &batch.jobs[batch.count++];
        job->squad = i;
        job->lead = lead;
        job->guard = guard;
        job->first = batch.contacts;
        for (unsigned j = 0; j <= last; j++) {
            struct kept_member *m = k->m + j;
            m->before[0] = m->x, m->before[1] = m->y, m->before[2] = m->z;
            if (!m->mounted)
                batch.contacts++;
            if (m->busy.active) {
                unsigned bm;
                float bf, by;
                int on = pe_busy_at(&m->busy, &m->blend, now, &bm, &bf, &by);
                m->y = by;
                if (on && !pe_idle_motion(bm)) {
                    continue;
                }
                if (!on)
                    stand_after(i, j, m, m->busy.set, bm, bf, now);
            } else if (!m->mounted)
                step_blend(&m->blend, dt);
            if (m->body) {
                step_body(i, k, m, dt, now);
                job->pace = __builtin_sqrtf(k->march[0] * k->march[0] + k->march[1] * k->march[1]) * dt;
                if (m->astray)
                    job->pace *= CATCH_UP;
            }
            if (think && decides(i, j)) {
                struct spot t = {.y = m->y};
                float at[4];
                m->along = m->in_step = 0;
                int astray = m->body && m->astray && rejoin_squad(k, m, now);
                if (!m->body && m->slot) {
                    if (lead_away)
                        swap_member(s, m, j, lead_yaw);
                    const float *aim = follow_target(&tgt_cache[i].follow, s, m->slot);
                    t.x = aim[0], t.z = aim[1];
                    follow_squad(k, m, &t, now);
                } else if (!astray && m->body && leader_goal(s, m, at) && !area_stop(s, m)) {
                    float body[4];
                    to_world(at, (float[]){at[0], at[1]});
                    t.x = at[0], t.z = at[2];
                    posed_position(m, body);
                    decide_route(m, &t, body);
                } else if (!astray)
                    /* Every stand clears unit+0x7D: 0x447DA0 with nothing to engage, and 0x447E30's exit at 0x447F24. */
                    m->input = 0, m->path = 0;
            }
            if (m->mounted) {
                advance_walker(&walkers[0], job, j);
                if (m->x != m->before[0] || m->z != m->before[2]) {
                    float x = m->x, z = m->z;
                    int hit = go_round(s, m, x, z, *(const float *)(type_record(HORSE_MODEL, push_ai_eee) + 0x88));
                    if (m->body)
                        leash_leader(k, m, x, z, hit);
                }
            } else
                job->moving |= 1u << j;
        }
    }
    walk_push(&batch);
    end_batch();
    if (think)
        decision_round = (decision_round + RWORD(0x140a388, 0)) % 255;
}
/** Where the members of squad i stand, by member number. The array is valid until the next call. */
static const struct spot *squad_spots(unsigned i)
{
    static struct spot at[13];
    const u8 *s = SQUAD(i);
    const struct kept *k = kept_for(i, kept + i);

    if (!k || k->n <= (s[0x74] < 12 ? s[0x74] : 12)) {
        formation_upto(i, s[0x74] < 12 ? s[0x74] : 12, at);
        return at;
    }
    for (unsigned j = 0; j <= s[0x74] && j < 13; j++)
        at[j] = walker_spot(k, j);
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
    bindings[k] = (struct binding){i, j, member ? member->identity : new_identity()};
    push_ai_eee = a[0xeee];
    if (member) {
        pos[0] = member->x, pos[1] = member->y, pos[2] = member->z;
        place_in_reach(s, kk, j, pos);
        *(float *)(a + 0x54) = *(float *)(a + 0x18f4) = member->yaw;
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
    if (m->state && RP(a, 0xe98) && RP(RP(a, 0xe98), 8)) {
        int starting = m->state == 1;
        play_from(a, starting ? m->motion : 5, starting ? m->start_frame : m->run_frame);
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
        *(float *)(a + 0x54) = *(float *)(horse + 0x54) = m->yaw;
        sin_cos(m->yaw, (float *)(horse + 0x70), (float *)(horse + 0x78));
        *(float *)(horse + 0x74) = 0;
        play_from(horse, m->ride.gait, m->ride.gait_frame);
        lay_body(horse, m);
        play_from(a, m->ride.seat, m->ride.seat_frame);
        keep_change(horse, unit, m, m->ride.change, battle_tick);
        keep_change(a, unit, m, m->blend, battle_tick);
    }
}
static int seed_busy(u8 *a, unsigned unit, const struct kept_member *m)
{
    struct pe_busy sample = m->busy, *b = &sample;
    struct pose_blend blend = m->blend;
    unsigned motion;
    float frame, y;
    if (!pe_busy_at(b, &blend, battle_tick, &motion, &frame, &y) || RP(a, 0xe98)[0x1c] != b->set)
        return 0;
    ((void(__cdecl *)(u8 *, u32, u32))0x4089e0)(a, motion, 0);
    *(float *)(a + 0x18d8) = frame, *(u32 *)(a + 0x18dc) = b->loops;
    if (b->queued)
        *(const u8 **)(a + 0x18d4) = pe_entry_of(b->set, b->queued - 1u);
    if (b->airborne)
        *(float *)(a + 0x44) = y, *(float *)(a + 0x18e0) = b->v, *(float *)(a + 0x18e8) = b->thrown,
                       *(u32 *)(a + 0x1938) |= 2;
    u8 *slot = RP(a, 0xea4);
    if (slot && *(const float *)(slot + 0x180) > 0)
        *(float *)(slot + 0x17c) = 0, *(float *)(slot + 0x180) = 0;
    keep_change(a, unit, m, blend, battle_tick + 1);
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
    struct spot p = {0};
    const struct kept *k = kept_for(i, kept + i);
    const struct kept_member *m = k && j < k->n ? k->m + j : NULL;
    unsigned unit = (unsigned)(u - UNIT(0)) / 0xd0;
    if (m && m->busy.active && seed_busy(a, unit, m))
        return;
    if (m)
        p.frame_off = m->frame_off, p.blend = m->blend;
    float frame = spot_frame(&p, battle_tick, i, j, pe_idle_length(i, j));
    while (frame >= last + 1.f)
        frame -= last + 1.f;
    *(float *)(a + 0x18d8) = frame;
    if (m)
        keep_change(a, unit, m, m->blend, battle_tick);
}
