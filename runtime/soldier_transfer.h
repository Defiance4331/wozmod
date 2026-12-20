/* A stationary squad facing its opponent has one source of heading.
   Writing a second yaw after unit_turn continually restarted turns. */
static int battle_facing(const u8 *s, const struct kept_member *leader, struct facing *out)
{
    if (s[120] != 2)
        return 0;
    const u8 *enemy = RP(s, 24);
    unsigned diff = (unsigned)(enemy - SQUAD(0));
    if (diff >= 136 * SQUADS || diff % 136 || !(SQUAD_FLAGS(enemy) & 1) || (enemy[119] == 1) == (s[119] == 1))
        return 0;
    float pos[4];
    to_world(pos, (const float *)(enemy + 0x30));
    float x = pos[0] - leader->x, z = pos[2] - leader->z;
    if (x == 0 && z == 0)
        return 0;
    *out = facing_of(atan2_x87(x, z));
    return 1;
}

static void walk_tick(void)
{
    unsigned now = *(u32 *)0x9d12d4;
    int think = !!tr.tick60;
    float dt = tr.step;
    kept_epoch(now);
    update_stage_generation();
    begin_batch();
    for (unsigned i = 2; i < SQUADS; i++) {
        const u8 *s = SQUAD(i);
        struct kept *k = kept + i;
        if (!(SQUAD_FLAGS(s) & 1) && k->tick)
            retire_squad(s, WALK_REPLACED);
        if (!drawn_off_field(s))
            continue;
        int changed;
        if (!kept_for(i, k))
            reseed(i, k, now);
        unsigned last = s[0x74] < 12 ? s[0x74] : 12;
        const float (*aim)[2] = NULL;
        float lead_yaw = *(const float *)(s + 0x20); /* no body: the squad heading */
        /* Anonymous losses retire the tail. Growth always seeds new motion. */
        if (k->n > last + 1)
            k->n = last + 1;
        if (k->n <= last) { /* members without walker state: seeded where the spawn would put them */
            const struct spot *tg = squad_targets(i, &changed);
            for (; k->n <= last; k->n++)
                seed_member(i, k->n, k->m + k->n, tg + k->n);
        }
        for (unsigned j = 0; j <= last; j++)
            if (k->m[j].body)
                lead_yaw = k->m[j].yaw; /* before this tick's step */
        struct facing lead = facing_of(lead_yaw), guard = {0}, opponent;
        int engaged = battle_facing(s, k->m, &opponent);
        /* Formation swaps depend on arrival, even when the march is blocked. */
        const struct kept_member *leader = k->m;
        float root[3] = {leader->x, leader->y, leader->z}, goal[3] = {leader->tx, 0, leader->tz};
        int lead_away = leader->body && !reached(root, goal, leader->radius2);
        /* Every decision sees the same leader, before this tick's movement. */
        if (think && last)
            aim = follow_targets(i, lead_yaw, k);
        if (s[0x79] == 3 || s[0x79] == 4)
            guard = facing_of(*(const float *)(s + 0x20));
        for (unsigned j = 0; j <= last; j++) {
            struct kept_member *m = k->m + j;
            m->before[0] = m->x, m->before[1] = m->y, m->before[2] = m->z;
            if (m->busy.active) {
                /* Busy at the despawn: it holds where it stood (the arc aside) and neither thinks nor steps until the
                   motion has played out; then it idles on from where the replay ended (motion 0's frame, else 0). */
                unsigned bm;
                float bf, by;
                int on = pe_busy_at(&m->busy, now, &bm, &bf, &by);
                m->y = by;
                /* The idle variants 0x73-0x75 are the chooser's own idle set ({0, 0x73, 0x74, 0x75}, 0x6CE998): the
                   member thinks and walks as an idle one, and the variant plays only while it stands. */
                if (on && !pe_idle_motion(bm)) {
                    continue;
                }
                if (!on) {
                    const u8 *cast = RP(s, j ? 12 : 8);
                    m->frame_off = cast ? (bm == 0 ? bf : 0) - idle_frame(now, i, j) : 0;
                }
            }
            if (m->body)
                step_body(i, k, m, dt, now);
            if (think) {
                float st[2];
                int rule = member_rule(s, m, st);
                struct spot t = {0};
                t.y = m->y;
                if (rule == 1 && !m->slot)
                    rule = 0; /* slot zero is the formation anchor */
                if (rule == 1) {
                    if (!aim)
                        aim = follow_targets(i, lead_yaw, k);
                    if (lead_away)
                        swap_member(s, m, j, lead_yaw);
                    t.x = aim[m->slot][0], t.z = aim[m->slot][1];
                } else if (rule == 2) {
                    float w[4];
                    to_world(w, st);
                    t.x = w[0], t.z = w[2];
                }
                if (rule && area_stop(s, m))
                    rule = 0;
                /* Every stand writes unit+0x7D = 0: 0x447DA0 with nothing to engage, and
                   0x447E30's exit at 0x447F24 (no target, or the area check). */
                if (!rule)
                    m->input = 0, m->path = 0;
                /* A fresh formation plan that would be discarded on arrival
                   cannot affect steering. Re-test reach even after a push. */
                else if (rule == 1 && m->arrived && !m->bit2 &&
                         reached((float[]){m->x, m->y, m->z}, (float[]){t.x, t.y, t.z}, m->radius2)) {
                    m->input = m->path = m->refresh = m->bit8 = 0;
                    m->tx = t.x, m->tz = t.z;
                    to_map(m->requested, (float[]){t.x, t.y, t.z, 1});
                } else {
                    float body[4];
                    posed_position(m, body);
                    decide_route(m, &t, body, rule == 1, now);
                }
            }
            if (engaged && !m->path && !m->input && !m->state) {
                /* Face the actual target as a group while standing. No synthetic attack. */
                m->yaw = opponent.target;
            } else
                unit_turn(s, m, &lead, &guard, dt);
            step_member(m, dt, m->body);
            /* Mounted followers do not enter the foot-soldier contact pass. */
            if ((m->uflags & 0x800) && !m->body && (m->x != m->before[0] || m->z != m->before[2]))
                m->y = ground_at(m->x, m->z);
            if (m->busy.active && m->state) { /* a walk from an idle variant: the run start takes over */
                const u8 *cast = RP(s, j ? 12 : 8);
                pe_busy_finish(&m->busy, PE_BUSY_WALK);
                m->frame_off = cast ? -idle_frame(now, i, j) : 0;
            }
        }
    }
    walk_push();
    end_batch();
}
/* A formation may be drawn before its first movement tick. */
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
/* 4406DF, after formation placement and before set_actor_position. */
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
        *(float *)(a + 0x54) = *(float *)(a + 0x18f4) = member->yaw;
        /* Keep the path through the first think and retain any slot swaps. */
        if (member->path)
            u[0x7d] = 1;
        u[0x7f] = member->slot;
    } else if (j) {
        struct spot form[13];
        formation_upto(i, j, form);
        if (form[j].placed_off)
            pos[0] = form[j].x, pos[2] = form[j].z;
    }
    /* The forward vector actor+0x70/+0x78: the
       spawn writes only the yaw, so the reused actor kept its last occupant's
       vector until its first character step, and the followers' first think
       (0x447080) turned and pushed them along it. Write it from the yaw as
       move_character_with_partner 0x411BA0 does (0x411D7A-0x411D9C). */
    sin_cos(*(float *)(a + 0x54), (float *)(a + 0x70), (float *)(a + 0x78));
    *(float *)(a + 0x74) = 0;
}
/* 44071B, after the game initialized the route and waypoint. Restore the
   direction only once the actor has its final yaw. The mount owns its motion. */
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
    if (RWORD(u, 0xbc) & 0x800) {
        return;
    }
    /* The body is drawn running only while the squad position carries it
       (step_body); a body its think steers but the march holds stays as drawn. */
    if (m->body && !m->moved)
        return;
    int impulse = !m->input && (m->c0 & 0x30);
    if (m->input || impulse) {
        u32 c0 = RWORD(u, 0xc0) & ~0x3bu; /* bits 0x1, 0x2, 0x8, 0x10, 0x20 */
        float v[4] = {impulse ? m->ivx : m->raw_x, 0, impulse ? m->ivz : m->raw_z, 0};
        if (m->input && m->path) {
            /* 44C080 compares the next goal with the previous request at +18.
               The spawn's cell is unrelated to the route we are restoring. */
            memcpy(u + 0x18, m->requested, sizeof m->requested);
            /* A different stock roll requires a fresh plan. */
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
        unsigned id = m->state == 1 ? m->motion : 5;
        *(u8 **)(a + 0x18d0) = RP(a, 0x18cc);
        *(u8 **)(a + 0x18cc) = RP(RP(a, 0xe98), 8) + id * 0x24;
        *(float *)(a + 0x18d8) = m->state == 1 ? m->start_frame : m->run_frame;
        *(u32 *)(a + 0x18dc) = 0;
        *(float *)(a + 0x18ec) = 0;
        *(float *)(a + 0x18f4) = *(const float *)(a + 0x54);
        *(u32 *)(a + 0x1938) &= ~0x40u;
    }
}
static int seed_busy(u8 *a, const struct pe_busy *saved)
{
    struct pe_busy sample = *saved, *b = &sample;
    unsigned motion;
    float frame, y;
    if (!pe_busy_at(b, *(u32 *)0x9d12d4, &motion, &frame, &y) || RP(a, 0xe98)[0x1c] != b->set)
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

    return 1;
}
static void seed_idle(struct frame *f)
{
    u8 *a = (u8 *)f->edi, *s = (u8 *)f->ebp, *u = (u8 *)f->esi;
    unsigned i = (unsigned)(s - SQUAD(0)) / 0x88, j = u[0x7f];
    if (i >= SQUADS || initializing != i || j >= 13 || !RP(a, 0xe98) || !RP(a, 0x18cc) || motion_index(a) != 0)
        return;
    u32 last;
    /* get_motion_last_frame 0x4031A0: eax = motion entry, ecx = actor. */
    u8 *self = a;
    __asm__ volatile("call *%2" : "=a"(last), "+c"(self) : "r"(0x4031a0), "a"(RP(a, 0x18cc)) : "edx", "cc", "memory");
    struct spot p = {0};
    const struct kept *k = kept_for(i, kept + i);
    if (k && j < k->n)
        p.frame_off = k->m[j].frame_off;
    if (k && j < k->n && k->m[j].busy.active && seed_busy(a, &k->m[j].busy))
        return;
    float frame = spot_frame(&p, *(u32 *)0x9d12d4, i, j);
    while (frame >= last + 1.f)
        frame -= last + 1.f;
    *(float *)(a + 0x18d8) = frame;
}
