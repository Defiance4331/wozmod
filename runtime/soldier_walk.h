/** The place in the round of decisions, which are 0x140A388 of the game's 255 units a 60 Hz period
    (0x4482C0). */
static unsigned decision_round;
/** Whether member j of squad i decides in this step where it goes. */
static int decides(unsigned i, unsigned j)
{
    return (i * 13 + j + 255 - decision_round) % 255 < RWORD(0x140a388, 0);
}
/** Whether squad s was placed elsewhere since the last step, by any of the game's ways to (0x43ADF0, 0x4F2A30,
    0x434E90): no march goes that far. */
static int placed_elsewhere(const u8 *s, const struct kept *k)
{
    float x = *(const float *)(s + 0x30) - (k->body_seen ? k->pax : k->ax);
    float z = *(const float *)(s + 0x34) - (k->body_seen ? k->paz : k->az);
    return (k->body_seen || !k->seeded) && x * x + z * z > 500.f * 500.f;
}
/** Has the men of squad i, which wakes, set off from where the last step's breath has their bodies. */
static void rise(unsigned i)
{
    struct walk_job last = {.squad = i, .now = step.was};
    walk_men(&batch, &last, walkers);
}
/** Takes the rider m, man j of the squad k of a job, one step on, and round what is in his way. */
static void ride_on(const struct walk_job *job, struct kept *k, struct kept_member *m, unsigned j)
{
    advance_walker(&walkers[0], job, j, NULL, 0);
    if (m->x == m->before[0] && m->z == m->before[2])
        return;
    float x = m->x, z = m->z, r = *(const float *)(type_record(HORSE_MODEL, push_ai_eee) + 0x88);
    int hit = go_round(SQUAD(job->squad), m, x, z, r);
    if (m->body)
        leash_leader(k, m, x, z, hit);
}
/** Steps squad i up to what its men do on their own, which its new job is. */
static void walk_squad(unsigned i)
{
    const u8 *s = SQUAD(i);
    struct kept *k = kept + i;
    lose_squad(i);
    if (k->tick && (!(SQUAD_FLAGS(s) & 1) || placed_elsewhere(s, k)))
        retire_squad(s, WALK_REPLACED);
    if (!drawn_off_field(s)) {
        if (stepped[i])
            forget_squad(i);
        return;
    }
    if (!kept_for(i, k))
        reseed(i, k, battle_tick);
    int rested = stepped[i] != walked[i];
    stepped[i] = step.clock;
    if (rests_on(i))
        return;
    walked[i] = step.clock;
    struct walk_job *job = &batch.jobs[batch.count++];
    *job = (struct walk_job){.squad = i, .now = step.now};
    if (rested)
        rise(i);
    unsigned last = s[0x74] < 12 ? s[0x74] : 12;
    float lead_yaw = *(const float *)(s + 0x20);
    lose_men(i, last + 1);
    if (k->n <= last) {
        int changed;
        const struct spot *tg = squad_targets(i, &changed);
        for (; k->n <= last; k->n++)
            seed_member(i, k->n, k->m + k->n, tg + k->n), rests[i].slot[k->n] = NO_SLOT;
    }
    for (unsigned j = 0; j <= last; j++)
        if (k->m[j].body)
            lead_yaw = k->m[j].yaw;
    struct facing lead = facing_of(lead_yaw), guard = {0};
    /* The game swaps slots only while the leader has not reached its own target (0x44C87E). */
    const struct kept_member *leader = k->m;
    float root[3] = {leader->x, leader->y, leader->z}, goal[3] = {leader->tx, 0, leader->tz};
    int lead_away = leader->body && !reached(root, goal, leader->radius2);
    struct fight *fight = update_fight(i);
    struct foe foes[13];
    unsigned foe_count = fight->target ? foes_of(s, foes) : 0;
    unsigned engaged = 0;
    int mixed = fight->target && (SQUAD_FLAGS(SQUAD(fight->target)) & SQUAD_ON_FIELD);
    if (mixed) {
        float dx = *(const float *)(s + 0x30) - k->pax, dz = *(const float *)(s + 0x34) - k->paz;
        if (dx * k->drawn[0] + dz * k->drawn[1] < 0)
            foe_count = 0;
    }
    for (unsigned j = 0; foe_count && j <= last; j++) {
        struct kept_member *m = k->m + j;
        if ((!mixed || m->bout.fights) && (!m->busy.active || in_bout(m)) && takes_part(i, j, m) &&
            engage(m, s, member_cast(s, j), fight->target, foes, foe_count))
            engaged |= 1u << j;
    }
    if (mixed && !engaged)
        *fight = (struct fight){0};
    draw_closer(i, k, fight);
    if (fight->on || k->drawn[0] || k->drawn[1])
        lead_away = k->drifts && !fight->on;
    lead_yaw = line_yaw(i, fight, lead_yaw);
    plan_followers(&tgt_cache[i].follow, s, k->m, lead_yaw, stage_generation());
    if (s[0x79] == 3 || s[0x79] == 4)
        guard = facing_of(*(const float *)(s + 0x20));
    job->lead = lead;
    job->guard = guard;
    for (unsigned j = 0; j <= last; j++) {
        struct kept_member *m = k->m + j;
        if (m->body && m->bout.fights)
            hold_in_checks(i, m);
        m->before[0] = m->x, m->before[1] = m->y, m->before[2] = m->z;
        m->moved_root = 0;
        int free = !m->busy.active || in_bout(m);
        if (engaged & (1u << j)) {
            if (m->body)
                stay_behind(i, m);
            fight_on(i, j, m, fight->target, m->bout.foe - 1u, foes[m->bout.foe - 1u].unit, decides(i, j));
            if (m->mounted)
                ride_on(job, k, m, j);
            else if (!m->busy.active)
                step_blend(&m->blend, 1), job->moving |= 1u << j;
            continue;
        }
        leave_fight(m);
        int struck = m->bout.struck && free && !m->mounted && takes_part(i, j, m);
        m->bout.struck = 0;
        if (struck && begin_motion(i, j, m, STRUCK + (step.clock & 1))) {
            if (m->body)
                stay_behind(i, m);
            continue;
        }
        if (in_bout(m)) {
            const u8 *e = pe_entry_of(m->busy.set, m->busy.motion);
            m->busy.plays_on = e && RP(e, 0x18);
            if (holds_on(m->busy.motion))
                end_motion(i, j, m);
            else
                play_bout(i, j, m);
            if (m->busy.active) {
                if (m->body)
                    stay_behind(i, m);
                continue;
            }
        } else if (m->busy.active) {
            pe_busy_step(&m->busy, &m->blend);
            m->y = m->busy.y;
            if (m->busy.active && !pe_idle_motion(m->busy.motion))
                continue;
            if (!m->busy.active)
                stand_after(i, j, m, m->busy.set, m->busy.motion, m->busy.frame, step.shown);
        } else if (!m->mounted)
            step_blend(&m->blend, 1);
        if (m->body) {
            step_body(i, k, m, step.clock);
            job->pace = __builtin_sqrtf(k->march[0] * k->march[0] + k->march[1] * k->march[1]);
            if (m->astray)
                job->pace *= CATCH_UP;
        }
        if (decides(i, j)) {
            struct spot t = {.y = m->y};
            float at[4];
            m->along = m->in_step = 0;
            int astray = m->body && m->astray && rejoin_squad(k, m, step.clock);
            if (!m->body && m->slot) {
                if (lead_away)
                    swap_member(s, m, j, lead_yaw);
                const float *aim = follow_target(&tgt_cache[i].follow, s, m->slot);
                t.x = aim[0], t.z = aim[1];
                follow_squad(k, m, &t, step.clock);
            } else if (!astray && m->body && k->drifts) {
                head_for(m, m->x + k->ahead[0], m->z + k->ahead[1]);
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
        if (m->mounted)
            ride_on(job, k, m, j);
        else
            job->moving |= 1u << j;
    }
}
/** Has the men of the jobs that walk_squad added take their own steps. */
static void walk_jobs(void)
{
    walk_parallel(&batch);
    batch.todo = batch.count;
}
/** Starts the step of the 60 Hz period that this tick begins. */
static void begin_step(void)
{
    unsigned part = 60;
    while (tr.rate % part || 60 % part)
        part--;
    step.clock++, step.open = 1, step.at = 2, step.awake_before = batch.count;
    step.was = step.now, step.now = (struct moment){battle_tick, (float)tr.phase / tr.rate}, step.part = part;
    step.breath = battle_tick * 60 - tr.phase - step.clock * tr.rate;
    step.shown = battle_tick + (2 * tr.rate - 60 - part - tr.phase) / 60;
    batch.count = batch.todo = batch.np = 0;
    for (unsigned r = 0; r < 2; r++)
        if (*(const u8 *)(0x9de420 + 0x2200 * r + 0x17e8) & 2)
            batch.pl[batch.np++] = (const float *)(0x9de420 + 0x2200 * r + 0x40);
    search_left = SEARCH_MOST;
    update_stage_generation();
    if (step.clock % 60 == 1)
        update_checks();
}
/** Walks the next squads of the step, until as many are awake in it as due. */
static void walk_some(unsigned due)
{
    for (; step.at < SQUADS && batch.count < due; step.at++)
        walk_squad(step.at);
    walk_jobs();
}
static void show_squad_job(unsigned index, unsigned lane, void *ctx)
{
    (void)lane;
    show_squad(((const u16 *)ctx)[index]);
}

/** Does what is left of the step, with the squads that left the field after their turn, and has it seen from now on. */
static void end_step(void)
{
    walk_some(SQUADS);
    for (unsigned i = 2; i < SQUADS; i++)
        if (stepped[i] != step.clock)
            walk_squad(i);
    walk_jobs();
    if (push_ai_eee != 0xff) {
        gather_bodies();
        push_apart();
        settle_bodies();
    }
    step_fallen();
    u16 awake[SQUADS];
    unsigned nawake = 0;
    for (unsigned i = 2; i < SQUADS; i++)
        if (walked[i] == step.clock)
            awake[nawake++] = (u16)i;
    int showing = tr.rate != 60 && work_begin(show_squad_job, awake, nawake, 32);
    for (unsigned k = 0; k < nawake; k++)
        note_rest(awake[k]);
    if (showing)
        work_join();
    if (tr.rate == 60)
        memset(shown_men, 0, sizeof shown_men);
    decision_round = (decision_round + RWORD(0x140a388, 0)) % 255;
    step.open = 0;
}
/** How many jobs are due by the tick after which the clock's phase is next. The jobs are about two thirds of the step's
    work, and end_step does the last third. */
static unsigned jobs_due(unsigned next)
{
    return step.awake_before * next * 3 / (tr.rate * 2);
}
/** The walkers' share of a tick. They step once a 60 Hz period, as what they go by changes no more often (0x439983), and
    the frames in between show them on their way from the step before (soldier_shown.h). */
static void walk_tick(void)
{
    unsigned next = tr.phase + 60, ended = 0;
    begin_batch();
    if (tr.tick60) {
        if (step.open)
            end_step(), ended = 1;
        begin_step();
    }
    if (next >= tr.rate) {
        next -= tr.rate;
        if (step.open)
            end_step(), ended = 1;
    } else if (step.open)
        walk_some(jobs_due(next));
    end_batch();
    float left = 1 - (float)(next + step.part) / tr.rate;
    left = left < 0 ? 0 : left;
    step.left = ended || left < step.left ? left : step.left;
}
