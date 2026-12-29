#include "soldier_slide.h"
#include "soldier_facing.h"
#include "soldier_yield.h"
#include "soldier_pairs.h"

/** How much faster than his squad's march an astray leader and his men walk. */
#define CATCH_UP 1.15f
static unsigned push_ai_eee = 0xff;
static const u8 *type_record(u32 type, u32 eee)
{
    const u8 *r;
    __asm__ volatile("call *%2" : "=a"(r), "+c"(eee) : "r"(0x460a50), "a"(type) : "st", GAME_CALL_CLOBBERS);
    return r;
}
/** The level the spawn gives a member, unit+0x7B (0x44050C). */
static u8 unit_level(const u8 *s, const u8 *record)
{
    int edi = record[0x1a];
    u32 o = RWORD(s, 0x10);
    int eax = (o < 0x70 ? (int)RWORD(0x7dad3c + o * 0x6c, 0) : 1) - 1, ecx = eax > 0 ? eax : 0;
    ecx = *(const u8 *)0x8014b1 == 3 ? ecx / 250 : ecx / 200 - 2;
    eax = ecx + (int)RWORD(0x801ec0, 0) / 3 - 2;
    if (eax >= 4)
        eax = 4;
    else if (eax <= -4)
        eax = -4;
    eax += edi;
    if (eax <= 0)
        return 0;
    return (u8)eax >= 0x13 ? 0x13 : (u8)eax;
}
/** One squad's share of a step. Bit j of moving: member j steps in walk_men. pace is how far the leader went. They
    breathe as at now. */
struct walk_job {
    unsigned squad, moving;
    struct moment now;
    struct facing lead, guard;
    float pace;
};
/** The jobs of a step so far, of which walk_parallel has yet to do those from todo on. A squad that left the field after
    its turn has two. pl are the np players. */
struct walk_batch {
    struct walk_job jobs[2 * SQUADS];
    unsigned count, todo, np;
    const float *pl[2];
};
static struct walk_batch batch;
/** The men of the squad that s battles, on the field or off it. */
static unsigned foes_of(const u8 *s, struct foe foes[13])
{
    const u8 *target = RP(s, 0x18);
    unsigned offset = (unsigned)(target - SQUAD(0)), i = offset / 0x88, n = 0;
    if ((s[0x78] != 2 && !(s[0x78] == 1 && kept[(s - SQUAD(0)) / 0x88].fight.target == i)) ||
        offset % 0x88 || i >= SQUADS || !(SQUAD_FLAGS(target) & 1) ||
        (target[0x77] == 1) == (s[0x77] == 1))
        return 0;
    if (SQUAD_FLAGS(target) & SQUAD_ON_FIELD) {
        unsigned first = RWORD(target, 0x14);
        unsigned visited = 0;
        for (const u8 *u = first < 222 ? UNIT(first) : NULL; u && visited++ < 13; u = RP(u, 4)) {
            unsigned off = (unsigned)(u - UNIT(0)), index = off / 0xd0;
            if (index >= 222 || off % 0xd0)
                break;
            if (!(RWORD(u, 0xbc) & 2) && RP(u, 0x14) && RP(u, 0x68) && RP(u, 0x10) == target)
                foes[n++] = (struct foe){*(const float *)(RP(u, 0x14) + 0x40), *(const float *)(RP(u, 0x14) + 0x48),
                                         u[0x7f], u, bindings[index].squad == i ? bindings[index].identity : 0};
        }
    } else if (drawn_off_field(target)) {
        const struct kept *k = kept_for(i, kept + i);
        for (; k && n < k->n; n++)
            foes[n] = (struct foe){k->m[n].before[0], k->m[n].before[2], k->m[n].slot, NULL, k->m[n].identity};
    }
    return n;
}
/** The class of m of squad s in push-apart, chr+0x1826: 7 for a man of the ranks, less for an officer. */
static u8 push_class(const u8 *s, const struct kept_member *m)
{
    return (m->uflags & 0x200) ? (s[0x7a] < 4 ? s[0x7a] : 3) : 7;
}
/** The one of the n foes of his squad that m of squad s fights, or NULL. */
static const struct foe *opponent_of(const u8 *s, const struct kept_member *m, const struct foe *foes, unsigned n)
{
    int seeks_leader = n && ((SQUAD_FLAGS(RP(s, 0x18)) & 0x30) || (m->uflags & 0x180) || (SQUAD_FLAGS(s) & 0x180));
    return chosen_foe(foes, n, m->slot, seeks_leader, m->x, m->z);
}
/** Which way m of squad s faces his opponent among the n foes of his squad. Returns 0 when he has none. */
static int facing_opponent(const u8 *s, const struct kept_member *m, const struct foe *foes, unsigned n,
                           struct facing *out)
{
    const struct foe *foe = opponent_of(s, m, foes, n);
    if (!foe)
        return 0;
    *out = facing_of(atan2_x87(foe->x - m->x, foe->z - m->z));
    return 1;
}
/** Steps member j of a job on his own, by one 60 Hz period. foes are the n men of his opponent. */
static void advance_walker(struct walk_scratch *scratch, const struct walk_job *job, unsigned j, const struct foe *foes,
                           unsigned n)
{
    unsigned i = job->squad;
    const u8 *s = SQUAD(i);
    struct kept_member *m = kept[i].m + j;
    if (m->mounted) {
        const u8 *rider = member_cast(s, j);
        if (rider)
            step_ride(scratch, m, pe_set_of(rider[7]), m->along ? job->pace : 0, m->body && !m->astray);
        return;
    }
    struct facing opponent;
    int engaged = !m->path && facing_opponent(s, m, foes, n, &opponent);
    unit_turn(s, m, engaged ? &opponent : NULL, &job->lead, &job->guard);
    step_member(scratch, m, m->along ? job->pace : 0, m->body && !m->astray);
    if (m->busy.active && m->state)
        pe_busy_finish(&m->busy, PE_BUSY_WALK);
    unsigned steps = steps_of(m);
    const u8 *cast = member_cast(s, j);
    if (m->steps && !steps && cast)
        stand_after(i, j, m, pe_set_of(cast[7]), m->steps, m->steps_frame, step.shown);
    else if (steps)
        /* The game cuts to motions 1 to 5: their entries in every set have 0 frames for a change, at +6 (0x405720). */
        m->blend = (struct pose_blend){0};
    m->steps = steps, m->steps_frame = m->state == 1 ? m->start_frame : pe_wrap(m->run_frame, m->L[5]);
}
/** The idle frame of member j of squad i at p in a step. It counts the clock in whole frames, one a step at every rate,
    so that many men share a frame (sample_body), and two who breathe side by side stay as many frames apart. */
static float step_frame(const struct spot *p, struct moment now, unsigned i, unsigned j, unsigned length)
{
    float clock = __builtin_floorf(idle_at_length(now.tick, i, j, length) - now.late + 1 / 1024.f);
    return p->blend.left > 0 ? 0 : frame_in(clock + p->frame_off, length);
}
/** Poses m of a model and set in a motion, with his root where it is. Puts the middle of his body into world body, its way
    from the root into his pivot, and returns the motion's entry, or NULL when the set lacks it. */
static const u8 *lay_out(struct walk_scratch *scratch, struct kept_member *m, unsigned model, unsigned set,
                         unsigned motion, float frame, float body[4])
{
    float base[4] = {m->x, m->y, m->z, 1}, angles[4] = {0, m->yaw, 0, 0};
    const u8 *e = pe_entry_of(set, motion);
    memcpy(body, base, sizeof base);
    if (e)
        pe_body_point(scratch, model, set, motion, frame, angles, base, body);
    m->pivot_x = body[0] - m->x, m->pivot_y = body[1] - m->y, m->pivot_z = body[2] - m->z;
    m->motion_flags = e ? RWORD(e, 0x1c) : 0;
    return e;
}
/** Steps the men of a job, and lays their bodies out in pushers. The threads of soldier_workers.h run it too, so it
    writes only its own squad and slots, and must not query the stage: the query workspace is shared. */
static void walk_men(const struct walk_batch *batch, const struct walk_job *job, struct walk_scratch *scratch)
{
    unsigned i = job->squad;
    const u8 *s = SQUAD(i);
    struct kept *k = kept + i;
    struct foe foes[13];
    unsigned foe_count = foes_of(s, foes);
    float rr2[2] = {0, 0}, hh2[2] = {0, 0};
    u8 lv2[2] = {0, 0}, have[2] = {0, 0};
    unsigned idle_length[2] = {1, 1};
    unsigned pm2[2] = {0, 0}, ps2[2] = {0, 0};
    for (unsigned j = 0; j < k->n; j++) {
        struct kept_member *m = k->m + j;
        if (job->moving & (1u << j))
            advance_walker(scratch, job, j, foes, foe_count);
        if (push_ai_eee == 0xff || m->mounted)
            continue;
        unsigned w = j != 0;
        if (!have[w]) {
            u32 fl;
            const u8 *record = member_record(s, j, &fl), *tr = type_record(record[6], push_ai_eee);
            rr2[w] = *(const float *)(tr + 0x88),
            hh2[w] = *(const float *)(tr + 0x84) * (float)*(const double *)0x6ce260;
            lv2[w] = unit_level(s, record), have[w] = 1;
            if (record) {
                pe_resolve(record, &pm2[w], &ps2[w]);
                idle_length[w] = pe_idle_length(i, j);
            }
        }
        struct pusher *q = pushers + 13 * i + j;
        int pushed = q->npush > 0;
        q->m = m, q->k = k, q->body = m->body && !m->bout.fights, q->runs = m->along, q->npush = 0;
        {
            float c[4];
            struct spot at = walker_spot(k, j);
            unsigned motion = at.busy || at.running ? at.motion : 0;
            float frame = motion ? at.mframe : step_frame(&at, job->now, i, j, idle_length[w]);
            const u8 *e = lay_out(scratch, m, pm2[w], ps2[w], motion, frame, c);
            q->horse = 0, q->live = 0, q->keeps = 0, q->rests = 0, q->drifts = 0;
            q->breath = (u16)idle_length[w];
            q->moves = pushed || !stands(i, j);
            /* A motion with both flags holds its ground (0x4207D0). */
            q->hold = e && (RWORD(e, 0x1c) & 0x20) && (RWORD(e, 0x1c) & 0x800);
            q->ox = c[0] - m->x, q->oz = c[2] - m->z;
            q->x = q->x0 = c[0], q->z = q->z0 = c[2];
            q->r = rr2[w], q->h = hh2[w], q->yc = c[1] + q->h, q->lvl = lv2[w];
        }
        q->cls = push_class(s, m);
        q->ef0 = 0;
        for (unsigned r = 0; r < batch->np; r++) {
            float dx = batch->pl[r][0] - m->x, dz = batch->pl[r][2] - m->z, d = dx * dx + dz * dz;
            if (!r || d < q->ef0)
                q->ef0 = d;
        }
        q->cx = push_coord(m->x), q->cz = push_coord(m->z);
    }
}
#include "soldier_workers.h"

/** Fills q with a horse. Its radius depends on the direction, so the horse side resolves every pair with one. */
static void horse_contact(struct pusher *q, float x, float y, float z, float yaw, float height)
{
    *q = (struct pusher){.x = x,
                         .z = z,
                         .x0 = x,
                         .z0 = z,
                         .yc = y + height,
                         .h = height,
                         .live = 1,
                         .keeps = 1,
                         .horse = 1,
                         .moves = 1,
                         .yaw = yaw,
                         .cx = push_coord(x),
                         .cz = push_coord(z)};
}

/** Steps m of squad s from where it stood to world x, z, along what is in the way, or through it. Returns nonzero when
    something was. The game sweeps a man 50 above his feet and a horse 100 (0x422F90). One on his way steps over what is
    lower than STEP_UP, and up a slope. */
static int go_round(const u8 *s, struct kept_member *m, float x, float z, float radius)
{
    float y = m->before[1] - (m->mounted ? 100.f : m->along || m->body ? STEP_UP + radius : STEP_UP);
    float from[4] = {m->before[0], y, m->before[2], 1}, to[4] = {x, y, z, 1};
    int hit = m->found < WAY_THROUGH && walk_slide(from, to, radius, (const float *)0xc257e8);
    float asked[2] = {x - from[0], z - from[2]}, got[2] = {to[0] - from[0], to[2] - from[2]};
    m->x = to[0], m->z = to[2];
    if (m->along && hit)
        m->blocked = 1;
    if (m->along && hit && got[0] * got[0] + got[1] * got[1] < .25f * (asked[0] * asked[0] + asked[1] * asked[1]))
        m->held++;
    else if (m->held > 0)
        m->held -= .25f;
    m->y = level_at(s, m, m->x, m->z);
    return hit;
}
/** Keeps leader m within his arrival radius of the squad's place, for a step that would have ended at world x, z. One
    whom something hit farther from it goes astray. */
static void leash_leader(struct kept *k, struct kept_member *m, float x, float z, int hit)
{
    if (m->astray)
        return;
    x -= k->pox, z -= k->poz;
    k->pox = m->x - x, k->poz = m->z - z;
    float pox = k->pox, poz = k->poz;
    if (!hold_within(&k->pox, &k->poz, m->radius2))
        return;
    if (hit) {
        k->pox = pox, k->poz = poz, m->astray = m->blocked = 1, m->found = WAY_STRAIGHT;
        return;
    }
    m->x = x + k->pox, m->z = z + k->poz;
    if (!thrown(m))
        m->y = level_at(SQUAD(k - kept), m, m->x, m->z);
}

/** Where each of the game's characters was in the last step that met him. */
static struct {
    u32 clock;
    float x, z;
} met_at[255];
/** Notes that a step has met actor a at x, z, or the distant man or horse that he goes on for. */
static void met_before(const u8 *a, float x, float z)
{
    unsigned k = ((u32)a - 0x9de420) / 0x2200;
    met_at[k].clock = step.clock, met_at[k].x = x, met_at[k].z = z;
}
/** Whether the step before met actor a no farther from x, z than he could go since. */
static int was_met(const u8 *a, float x, float z)
{
    unsigned k = ((u32)a - 0x9de420) / 0x2200;
    float dx = x - met_at[k].x, dz = z - met_at[k].z;
    return step.clock - met_at[k].clock <= 1 && dx * dx + dz * dz <= WAKE_REACH * WAKE_REACH;
}
/** Whether actor a, whom the step meets as q, was not near there a step ago. */
static int appears(const u8 *a, const struct pusher *q)
{
    int met = was_met(a, q->x, q->z);
    met_before(a, q->x, q->z);
    return !met;
}
/** Lists the bodies of every squad that has a job in this step, and of the game's own characters. */
static void gather_bodies(void)
{
    unsigned next = MEN;
    body_count = comer_count = 0;
    for (unsigned i = 2; i < SQUADS; i++) {
        if (stepped[i] != step.clock)
            continue;
        for (unsigned j = 0; j < kept[i].n; j++)
            if (!kept[i].m[j].mounted)
                list_body(13 * i + j, comes(i, j));
    }
    const u8 *horse_type = NULL;
    for (unsigned i = 2; i < SQUADS; i++) {
        if (stepped[i] != step.clock)
            continue;
        for (unsigned j = 0; j < kept[i].n; j++) {
            struct kept_member *m = kept[i].m + j;
            if (!m->mounted)
                continue;
            if (!horse_type)
                horse_type = type_record(HORSE_MODEL, push_ai_eee);
            struct pusher *q = pushers + next;
            horse_contact(q, m->x, m->y, m->z, m->yaw, *(const float *)(horse_type + 0x84) * .5f);
            q->m = m, q->k = kept + i, q->body = m->body && !m->bout.fights, q->r = *(const float *)(horse_type + 0x88);
            q->cls = push_class(SQUAD(i), m), q->live = 0, q->hold = 1, q->keeps = q->runs = m->along;
            q->moves = !stays(i, j);
            list_body(next++, comes(i, j));
        }
    }
    /* The characters 0x422200 admits (0x422246 to 0x42229F), less its test for a model, which depends on the camera. */
    for (unsigned k = 0; k < 255; k++) {
        u8 *la = (u8 *)0x9de420 + 0x2200 * k;
        if (!(RWORD(la, 0x17e8) & 2) || !RP(la, 0x18cc) || !RP(la, 0xe9c))
            continue;
        u32 type = RWORD(la, 0xea0);
        if (RP(la, 0x1944) || (RWORD(RP(la, 0x18cc), 0x1c) & 0x200))
            continue;
        if (RWORD(la, 0x1940) && la[0x1931] != 0xff)
            continue;
        if (RWORD(la, 0x17ec) & 0x008008c0)
            continue;
        int obj = type - 0x93u <= 10;
        const u8 *tr = RP(la, 0xe9c);
        struct pusher *q = pushers + next;

        if (type == HORSE_MODEL) {
            const float *pos = (const float *)(la + 0x40);
            horse_contact(q, pos[0], pos[1], pos[2], *(float *)(la + 0x54), *(const float *)(tr + 0x84) * .5f);
            list_body(next++, appears(la, q));
            continue;
        }
        if (k >= 222)
            continue;
        q->horse = q->rests = 0, q->moves = 1;
        q->m = NULL, q->k = NULL, q->body = q->runs = 0, q->npush = q->breath = 0;
        q->live = 1, q->keeps = obj || (la[0x17f0] & 1) || (RWORD(la, 0x17e8) & 0x800) || la[0xeee] < 2;
        q->hold = (RWORD(RP(la, 0x18cc), 0x1c) & 0x20) && (RWORD(RP(la, 0x18cc), 0x1c) & 0x800);
        float h = *(const float *)(tr + 0x84);
        if (*(const float *)(la + 0x60) < *(const float *)0x6ce458)
            h *= (float)*(const double *)0x6ce260;
        h *= (float)*(const double *)0x6ce260;
        const float *cpos = (const float *)(la + (obj ? 0x40 : 0xc0));
        q->x = q->x0 = cpos[0], q->z = q->z0 = cpos[2], q->yc = obj ? cpos[1] : cpos[1] + h;
        q->ox = cpos[0] - *(const float *)(la + 0x40), q->oz = cpos[2] - *(const float *)(la + 0x48);
        q->r = *(const float *)(tr + 0x88), q->h = obj ? 0 : h;
        q->cls = la[0x1826];
        short ui = *(const short *)(la + 0xf24);
        q->lvl = ui >= 0 && ui < 222 ? *((const u8 *)UNIT(ui) + 0x7b) : 0;
        q->ef0 = 0;
        for (unsigned r = 0; r < batch.np; r++) {
            float dx = batch.pl[r][0] - *(const float *)(la + 0x40), dz = batch.pl[r][2] - *(const float *)(la + 0x48),
                  d = dx * dx + dz * dz;
            if (!r || d < q->ef0)
                q->ef0 = d;
        }
        q->cx = push_coord(*(const float *)(la + 0x40));
        q->cz = push_coord(*(const float *)(la + 0x48));
        list_body(next++, appears(la, q));
    }
}
/** Puts every man and horse of ours that moved or was pushed where the walls let it. */
static void settle_bodies(void)
{
    for (unsigned n = 0; n < body_count; n++) {
        struct pusher *p = pushers + bodies[n];
        if (p->live)
            continue;
        struct kept_member *m = p->m;
        if (!p->npush && (p->horse || (m->before[0] == m->x && m->before[2] == m->z)))
            continue;
        const u8 *s = SQUAD(p->k - kept);
        int hit = 0;
        if (!thrown(m)) {
            hit = go_round(s, m, p->x - p->ox, p->z - p->oz, p->r);
            if (p->npush && !p->body)
                keep_off_edge(s, m, p->x0 - p->ox, p->z0 - p->oz);
        } else
            m->x = p->x - p->ox, m->z = p->z - p->oz;
        if (p->body)
            leash_leader(p->k, m, p->x0 - p->ox, p->z0 - p->oz, hit);
    }
}
