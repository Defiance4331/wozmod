/** Everything a squad that stands without an opponent heeds: its own record, where its leader is sent, whether he may
    go there, the stage, and the ticks a second and the breath of the step, which place each man in his own breath
    (idle_at_length). Two of them that are equal have every man stand as he did. */
struct heed {
    u32 squad[0x88 / 4], sent, stopped, stage, rate, breath;
    float goal[2];
};
/** Where the men of squad i faced in the last step and which slots they had, what the squad heeded when all of them last
    stood, and for how many steps none of it has changed. */
static struct rest {
    struct heed heed;
    float yaw[13];
    u8 slot[13];
    unsigned calm;
    int resting;
} rests[SQUADS];
/** For how many steps squad i stands before it rests: every man has thought at least once in 6 of them (decides), and
    breathed once in and out, which moves his body into those beside him. */
static unsigned rests_after(unsigned i)
{
    unsigned leader = pe_idle_length(i, 0), man = pe_idle_length(i, 1), most = leader > man ? leader : man;
    return most > 6 ? most : 6;
}
static struct heed heed_of(unsigned i)
{
    const u8 *s = SQUAD(i);
    struct heed heed;
    memset(&heed, 0, sizeof heed);
    memcpy(heed.squad, s, sizeof heed.squad);
    /* The game counts ticks here (0x434CA0) and stamps its last pass over the squad (0x439A11). */
    memset(heed.squad + 0x64 / 4, 0, 3 * sizeof *heed.squad);
    heed.stage = stage_generation(), heed.rate = tr.rate, heed.breath = step.breath;
    heed.sent = leader_goal(s, kept[i].m, heed.goal);
    heed.stopped = heed.sent && area_stop(s, kept[i].m);
    return heed;
}
/** Wakes the squad of p, whose men meet the others in this step if their turn is still to come. Those who rested have not
    breathed since: their bodies are laid out anew, and the step ends for them as for all who are awake. */
static void wake(const struct pusher *p)
{
    unsigned i = (unsigned)(p->k - kept);
    if (rests[i].resting)
        walk_men(&batch, &(struct walk_job){.squad = i, .now = step.now}, walkers), walked[i] = step.clock;
    rests[i].calm = rests[i].resting = 0;
    for (unsigned j = 0; j < kept[i].n; j++) {
        struct pusher *q = pushers + 13 * i + j;
        if (q->calm && calm_count)
            calm_count--;
        if (q->rests && rest_count)
            rest_count--;
        q->rests = q->calm = 0;
        unsigned at = pair_place[13 * i + j];
        pair_id[at] &= (u16)~PAIR_CALM;
        pair_r[at] = q->r + SWAY;
        move_pair(q);
    }
}
/** Whether squad i rests on in this step. */
static int rests_on(unsigned i)
{
    struct rest *r = rests + i;
    if (r->resting) {
        struct heed heed = heed_of(i);
        int struck = 0;
        for (unsigned j = 0; j < kept[i].n; j++)
            struck |= kept[i].m[j].bout.struck;
        if (struck || memcmp(&heed, &r->heed, sizeof heed))
            r->calm = r->resting = 0;
    }
    return r->resting;
}
/** Whether man j of squad i is where he was a step ago, and faces as he did. */
static int stays(unsigned i, unsigned j)
{
    const struct kept_member *m = kept[i].m + j;
    return m->x == m->before[0] && m->z == m->before[2] && m->yaw == rests[i].yaw[j] && m->slot == rests[i].slot[j];
}
/** Whether man j of squad i stays and does nothing that shows but breathe. A leader whose steps wait does. */
static int stands(unsigned i, unsigned j)
{
    const struct kept_member *m = kept[i].m + j;
    return stays(i, j) && !m->mounted && (steps_wait(m) || (!m->input && !m->state)) && !m->steps && !m->astray &&
           !(m->blend.left > 0) && !m->busy.active && !(m->c0 & 0x30);
}
/** Whether the leader has arrived where he is sent, or is on his way there and waits for his squad's march. */
static int leader_there(const struct heed *heed, const struct kept_member *m)
{
    float goal[4], at[3] = {m->x, m->y, m->z};
    if (!heed->sent || heed->stopped || m->input)
        return 1;
    to_world(goal, heed->goal);
    return reached(at, goal, m->radius2);
}
/** Notes after a step of squad i whether it stands, and puts it to rest once it has for long enough. */
static void note_rest(unsigned i)
{
    struct rest *r = rests + i;
    const struct kept *k = kept + i;
    int calm = SQUAD(i)[0x78] != 2 && push_ai_eee != 0xff && !k->drawn[0] && !k->drawn[1];
    for (unsigned j = 0; j < k->n; j++) {
        calm = calm && stands(i, j) && !pushers[13 * i + j].npush && !pushers[13 * i + j].drifts;
        r->yaw[j] = k->m[j].yaw, r->slot[j] = k->m[j].slot;
    }
    if (calm) {
        struct heed heed = heed_of(i);
        calm = !memcmp(&heed, &r->heed, sizeof heed) && leader_there(&heed, k->m);
        r->heed = heed;
    }
    r->calm = calm ? r->calm + 1 : 0;
    r->resting = calm && r->calm >= rests_after(i);
    for (unsigned j = 0; j < k->n; j++) {
        struct pusher *p = pushers + 13 * i + j;
        p->calm = r->calm > 0, p->rests = (u8)r->resting, p->moves = p->moves && !r->resting;
    }
}
/** A slot that no man has, for one who has yet to end his first step, and for one who does so where a step met him on the
    field. */
enum { NO_SLOT = 0xff, FIELD_SLOT = 0xfe };
/** Whether man j of squad i was nowhere a step ago. */
static int comes(unsigned i, unsigned j)
{
    return rests[i].slot[j] == NO_SLOT;
}
/** Notes that man j of squad i takes over from actor a, who leaves the field. */
static void note_field(unsigned i, unsigned j, const u8 *a)
{
    if (was_met(a, kept[i].m[j].x, kept[i].m[j].z))
        rests[i].slot[j] = FIELD_SLOT;
}
/** Has squad i begin anew, as its record does: all its men move in their first step (stays). */
static void forget_squad(unsigned i)
{
    rests[i].calm = rests[i].resting = shown_men[i] = 0, stepped[i] = walked[i] = 0;
    memset(rests[i].slot, NO_SLOT, sizeof rests[i].slot);
    for (unsigned j = 0; j < 13; j++)
        pushers[13 * i + j].calm = pushers[13 * i + j].rests = 0;
}
