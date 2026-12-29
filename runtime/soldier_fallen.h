/** The men whom their squads lost off the field. There the game only lowers a count (0x4388F0), or takes the last man's
    squad away with him (0x438EE7). Each falls where he was drawn, by the motions of a character who dies near the
    player, and fades out as he lies. Call these on the main thread. */

/** How many can lie at a time. The next one takes the place of the first. */
#define FALLEN_MOST 128
/** For how many steps a man lies before he is gone, and in how many of them he fades (0x42FD10, 0x467C92). */
enum { LIES = 32, FADES = 16 };
/** left: the steps for which he still lies, or 0 for none. side: of his squad, +0x7D. */
static struct fallen {
    struct kept_member m;
    struct shown seen;
    const u8 *cast;
    u8 side, left;
} fallen[FALLEN_MOST];
static unsigned fallen_next;

static void forget_fallen(void)
{
    memset(fallen, 0, sizeof fallen);
}
/** Has man j of squad i, of a cast, fall where the last step left him, by one of the four motions of 0x40EBA0. A rider goes
    without a fall. */
static void fall(unsigned i, unsigned j, const u8 *cast)
{
    const struct kept_member *m = kept[i].m + j;
    if (push_ai_eee == 0xff || m->mounted || !cast || cast[6] >= 0x92)
        return;
    struct fallen *f = fallen + fallen_next++ % FALLEN_MOST;
    struct spot at = walker_spot(kept + i, j);
    float frame = at.motion ? at.mframe : step_frame(&at, step.was, i, j, pe_idle_length(i, j));
    *f = (struct fallen){.m = *m, .seen = shown[i][j], .cast = cast, .side = SQUAD(i)[0x7d]};
    if (j >= shown_men[i])
        f->seen = (struct shown){.at = at, .pivot_x = m->pivot_x, .pivot_z = m->pivot_z};
    f->m.busy.airborne = f->m.body = 0;
    unsigned motion = ((const u16 *)0x78e25c)[m->identity * 2654435761u >> 30];
    f->left = go_to_motion(&f->m, cast, at.motion, frame, motion) ? LIES : 0;
}
/** Takes them all one step on. */
static void step_fallen(void)
{
    for (struct fallen *f = fallen; f < fallen + FALLEN_MOST; f++) {
        struct kept_member *m = &f->m;
        if (!f->left)
            continue;
        unsigned motion = m->busy.motion;
        pe_busy_step(&m->busy, &m->blend);
        const u8 *e = pe_entry_of(m->busy.set, m->busy.motion);
        if (!m->busy.active || !e) {
            f->left = 0;
            continue;
        }
        if (m->busy.motion != motion)
            change_origin(m, 0), m->moved_root = 1;
        float body[4];
        lay_out(&walkers[0], m, m->busy.model, m->busy.set, m->busy.motion, m->busy.frame, body);
        /* He is dead once his motion has him lie (0x4303A0). */
        if (RWORD(e, 0x1c) & 0x40)
            f->left--;
        show_man_at(&f->seen, m, spot_of(m), 1, f->cast);
        m->moved_root = 0;
    }
}
/** The opacity of f with part left of the way from the step before. */
static float opacity_of(const struct fallen *f, float left)
{
    float shows = f->left < LIES ? (f->left + left) / FADES : 1;
    return shows < 1 ? shows : 1;
}

/** Whether squad s is gone because its last man fell, and not because the script took it (0x43BE20). */
static int wiped_out(const u8 *s)
{
    u32 flags = SQUAD_FLAGS(s);
    return !(flags & SQUAD_ON_FIELD) && (!(flags & 1) || (flags & 2)) && !s[0x74] && *(const short *)(s + 0x4e) < 1;
}
/** Which man squad i loses next, but its leader: he whose foe is nearest or has just struck him, or else the last. */
static unsigned next_to_fall(unsigned i)
{
    const struct kept *k = kept + i, *foes = kept + kept[i].fight.target;
    unsigned next = k->n - 1;
    if (k->fight.target && (SQUAD_FLAGS(SQUAD(k->fight.target)) & SQUAD_ON_FIELD))
        return next;
    float nearest = 1e30f;
    for (unsigned j = 1; kept[i].fight.target && j < k->n; j++) {
        const struct kept_member *m = k->m + j;
        if (m->mounted || !m->bout.fights || !m->bout.foe || m->bout.foe > foes->n)
            continue;
        const struct kept_member *foe = foes->m + m->bout.foe - 1;
        float x = foe->x - m->x, z = foe->z - m->z, gap = x * x + z * z;
        if (m->bout.struck || (in_bout(m) && (m->busy.motion == STRUCK || m->busy.motion == STRUCK + 1)))
            gap = 0;
        if (gap < nearest)
            nearest = gap, next = j;
    }
    return next;
}
/** Has the last man of squad i go by the number j from now on, as the game numbers its men without a gap. */
static void renumber_last(unsigned i, unsigned j)
{
    struct kept *k = kept + i;
    unsigned last = k->n - 1;
    k->m[last].frame_off += idle_frame(step.was.tick, i, last) - idle_frame(step.was.tick, i, j);
    k->m[j] = k->m[last], fighters[i][j] = fighters[i][last];
    shown[i][j] = shown[i][last], shown_busy[i][j] = shown_busy[i][last];
    rests[i].yaw[j] = rests[i].yaw[last], rests[i].slot[j] = rests[i].slot[last];
}
/** Has squad i lose men until it has as many as it is to. */
static void lose_men(unsigned i, unsigned men)
{
    struct kept *k = kept + i;
    while (k->n > men) {
        unsigned j = next_to_fall(i), last = k->n - 1, slot = k->m[j].slot;
        fall(i, j, member_cast(SQUAD(i), j));
        if (j != last)
            renumber_last(i, j);
        k->n = last;
        if (shown_men[i] > last)
            shown_men[i] = (u8)last;
        for (unsigned n = 1; n < last; n++)
            if (k->m[n].slot >= last && slot < last)
                k->m[n].slot = (u8)slot, slot = last;
        for (unsigned n = 2; n < SQUADS; n++)
            for (unsigned by = 0; kept[n].fight.target == i && by < kept[n].n; by++) {
                struct bout *b = &kept[n].m[by].bout;
                b->foe = b->foe == j + 1 ? 0 : b->foe == last + 1 ? (u8)(j + 1) : b->foe;
            }
    }
}
/** Has the men fall with whom squad i was wiped out since the last step. */
static void lose_squad(unsigned i)
{
    const struct kept *k = kept + i;
    if (!k->tick || !stepped[i] || !wiped_out(SQUAD(i)))
        return;
    for (unsigned j = 0; j < k->n; j++)
        fall(i, j, (const u8 *)(!j && tgt_cache[i].follow.lead_n ? k->leader : k->troop));
}
