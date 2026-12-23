#include "soldier_slide.h"
#include "soldier_facing.h"
#include "soldier_yield.h"

/** How much faster than his squad's march an astray leader and his men walk. */
#define CATCH_UP 1.15f
#define PUSH_CAP (SQUADS * 13 + 255)
#define PUSH_SIDE 256u
#define PUSH_HASH (PUSH_SIDE * PUSH_SIDE)
_Static_assert(PUSH_HASH - 1 <= 0xffffu, "contact bucket must fit in u16");
static struct pusher pushers[PUSH_CAP];
/** A cell's chain, from push_head[cell] along push_next, of links to pushers (PUSH_LINKED), up to PUSH_END. */
static u16 push_head[PUSH_HASH], push_next[PUSH_CAP];
#define PUSH_END 0
#define PUSH_LINK(a) ((u16)((a) + 1))
#define PUSH_LINKED(link) ((link) - 1)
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
static unsigned push_cell(int cx, int cz)
{
    return ((unsigned)cx * PUSH_SIDE + (unsigned)cz) & (PUSH_HASH - 1);
}
/** One squad's share of a tick. Bit j of moving: member j steps on the worker. pace is how far the leader went. */
struct walk_job {
    unsigned squad, first, moving;
    struct facing lead, guard;
    float pace;
};
struct walk_batch {
    struct walk_job jobs[SQUADS];
    unsigned count, contacts, np;
    const float *pl[2];
};
/** The men of the squad that s battles, on the field or off it. */
static unsigned foes_of(const u8 *s, struct foe foes[13])
{
    const u8 *target = RP(s, 0x18);
    unsigned offset = (unsigned)(target - SQUAD(0)), i = offset / 0x88, n = 0;
    if (s[0x78] != 2 || offset % 0x88 || i >= SQUADS || !(SQUAD_FLAGS(target) & 1) ||
        (target[0x77] == 1) == (s[0x77] == 1))
        return 0;
    if (SQUAD_FLAGS(target) & SQUAD_ON_FIELD) {
        unsigned first = RWORD(target, 0x14);
        for (const u8 *u = first < 222 ? UNIT(first) : NULL; u && n < 13; u = RP(u, 4))
            if (!(RWORD(u, 0xbc) & 2) && RP(u, 0x14))
                foes[n++] = (struct foe){*(const float *)(RP(u, 0x14) + 0x40), *(const float *)(RP(u, 0x14) + 0x48),
                                         u[0x7f]};
    } else if (drawn_off_field(target)) {
        const struct kept *k = kept_for(i, kept + i);
        for (; k && n < k->n; n++)
            foes[n] = (struct foe){k->m[n].before[0], k->m[n].before[2], k->m[n].slot};
    }
    return n;
}
/** The class of m of squad s in push-apart, chr+0x1826: 7 for a man of the ranks, less for an officer. */
static u8 push_class(const u8 *s, const struct kept_member *m)
{
    return (m->uflags & 0x200) ? (s[0x7a] < 4 ? s[0x7a] : 3) : 7;
}
/** Which way m of squad s faces his opponent. Returns 0 when he has none. */
static int facing_opponent(const u8 *s, const struct kept_member *m, struct facing *out)
{
    struct foe foes[13];
    unsigned n = foes_of(s, foes);
    int seeks_leader = n && ((SQUAD_FLAGS(RP(s, 0x18)) & 0x30) || (m->uflags & 0x180) || (SQUAD_FLAGS(s) & 0x180));
    const struct foe *foe = chosen_foe(foes, n, m->slot, seeks_leader, m->x, m->z);
    if (!foe)
        return 0;
    *out = facing_of(atan2_x87(foe->x - m->x, foe->z - m->z));
    return 1;
}
static void advance_walker(struct walk_scratch *scratch, const struct walk_job *job, unsigned j)
{
    unsigned i = job->squad, now = battle_tick;
    const u8 *s = SQUAD(i);
    struct kept_member *m = kept[i].m + j;
    float dt = tr.step;
    if (m->mounted) {
        const u8 *rider = member_cast(s, j);
        if (rider)
            step_ride(scratch, m, pe_set_of(rider[7]), dt, m->along ? job->pace : 0, m->body && !m->astray);
        return;
    }
    struct facing opponent;
    int engaged = !m->path && facing_opponent(s, m, &opponent);
    unit_turn(s, m, engaged ? &opponent : NULL, &job->lead, &job->guard, dt);
    step_member(scratch, m, dt, m->along ? job->pace : 0, m->body && !m->astray);
    if (m->busy.active && m->state)
        pe_busy_finish(&m->busy, PE_BUSY_WALK);
    unsigned steps = steps_of(m);
    const u8 *cast = member_cast(s, j);
    if (m->steps && !steps && cast)
        stand_after(i, j, m, pe_set_of(cast[7]), m->steps, m->steps_frame, now);
    else if (steps)
        /* The game cuts to motions 1 to 5: their entries in every set have 0 frames for a change, at +6 (0x405720). */
        m->blend = (struct pose_blend){0};
    m->steps = steps, m->steps_frame = m->state == 1 ? m->start_frame : pe_wrap(m->run_frame, m->L[5]);
}
/** Steps every lanes-th job from lane on, and fills its slice of pushers. It runs on the pool threads, so it writes
    only its own squads and slice, and must not query the stage: the query workspace is shared. */
static void walk_range(const struct walk_batch *batch, unsigned lane, unsigned lanes)
{
    struct walk_scratch *scratch = walkers + lane;
    for (unsigned at = lane; at < batch->count; at += lanes) {
        const struct walk_job *job = batch->jobs + at;
        unsigned i = job->squad, n = job->first;
        const u8 *s = SQUAD(i);
        struct kept *k = kept + i;
        float rr2[2] = {0, 0}, hh2[2] = {0, 0};
        u8 lv2[2] = {0, 0}, have[2] = {0, 0};
        const u8 *pc2[2] = {NULL, NULL};
        unsigned idle_length[2] = {1, 1};
        unsigned pm2[2] = {0, 0}, ps2[2] = {0, 0};
        unsigned now = battle_tick;
        for (unsigned j = 0; j < k->n; j++) {
            struct kept_member *m = k->m + j;
            if (job->moving & (1u << j))
                advance_walker(scratch, job, j);
            if (push_ai_eee == 0xff || m->mounted)
                continue;
            unsigned w = j != 0;
            if (!have[w]) {
                u32 fl;
                const u8 *record = member_record(s, j, &fl), *tr = type_record(record[6], push_ai_eee);
                rr2[w] = *(const float *)(tr + 0x88),
                hh2[w] = *(const float *)(tr + 0x84) * (float)*(const double *)0x6ce260;
                lv2[w] = unit_level(s, record), have[w] = 1;
                pc2[w] = record;
                if (record) {
                    pe_resolve(record, &pm2[w], &ps2[w]);
                    idle_length[w] = pe_idle_length(i, j);
                }
            }
            struct pusher *q = pushers + n;
            q->m = m, q->k = k, q->body = m->body, q->runs = m->along, q->npush = 0;
            {
                float c[4] = {m->x, m->y, m->z, 1}, base[4] = {m->x, m->y, m->z, 1}, angles[4] = {0, m->yaw, 0, 0};
                struct spot at = walker_spot(k, j);
                unsigned motion = at.busy || at.running ? at.motion : 0;
                const u8 *e = pc2[w] ? pe_entry_of(ps2[w], motion) : NULL;
                float frame = motion ? at.mframe : spot_frame(&at, now, i, j, idle_length[w]);
                if (e)
                    pe_body_point(scratch, pm2[w], ps2[w], motion, frame, angles, base, c);
                m->pivot_x = c[0] - m->x, m->pivot_y = c[1] - m->y, m->pivot_z = c[2] - m->z;
                m->motion_flags = e ? RWORD(e, 0x1c) : 0;
                q->horse = 0, q->live = 0, q->keeps = 0, q->hold = 0;
                /* A motion with both flags holds its ground (0x4207D0). */
                q->hold = e && (RWORD(e, 0x1c) & 0x20) &&
                          (RWORD(e, 0x1c) & 0x800);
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
            q->bucket = (u16)push_cell(q->cx, q->cz);
            n++;
        }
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
                         .yaw = yaw,
                         .cx = push_coord(x),
                         .cz = push_coord(z)};
    q->bucket = push_cell(q->cx, q->cz);
}

/** Chains the first n pushers by cell, horses left out, so that each chain visits them in ascending order. */
static inline void index_cells_in_ascending_order(unsigned n)
{
    memset(push_head, PUSH_END, sizeof push_head);
    for (unsigned a = n; a-- > 0;) {
        if (pushers[a].horse)
            continue;
        unsigned cell = pushers[a].bucket;
        push_next[a] = push_head[cell];
        push_head[cell] = PUSH_LINK(a);
    }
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
        m->held += tr.step;
    else if (m->held > 0)
        m->held -= .25f * tr.step;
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
    if (!(m->busy.active && m->busy.airborne))
        m->y = level_at(SQUAD(k - kept), m, m->x, m->z);
}

/** The game's push-apart (0x422200) for a batch, once a tick after the steps. Pairs resolve in record order, and each
    sees the pushes before it, so the order of pushers and of each cell's chain decides the result. */
static void walk_push(struct walk_batch *batch)
{
    for (unsigned r = 0; r < 2; r++)
        if (*(const u8 *)(0x9de420 + 0x2200 * r + 0x17e8) & 2)
            batch->pl[batch->np++] = (const float *)(0x9de420 + 0x2200 * r + 0x40);
    walk_parallel(batch);
    if (push_ai_eee == 0xff)
        return;
    unsigned n = batch->contacts, np = batch->np;
    const float **pl = batch->pl;
    for (unsigned at = 0; at < batch->count; at++) {
        struct kept *k = kept + batch->jobs[at].squad;
        const u8 *s = SQUAD(batch->jobs[at].squad);
        for (unsigned j = 0; j < k->n; j++) {
            struct kept_member *m = k->m + j;
            if (m->mounted) {
                const u8 *type = type_record(HORSE_MODEL, push_ai_eee);
                struct pusher *q = pushers + n++;
                horse_contact(q, m->x, m->y, m->z, m->yaw, *(const float *)(type + 0x84) * .5f);
                q->m = m, q->k = k, q->body = m->body, q->r = *(const float *)(type + 0x88), q->cls = push_class(s, m);
                q->live = 0, q->hold = 1, q->keeps = q->runs = m->along;
            }
        }
    }
    /* The characters 0x422200 admits (0x422246 to 0x42229F), less its test for a model, which depends on the camera. */
    for (unsigned k = 0; k < 255 && n < PUSH_CAP; k++) {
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
        struct pusher *q = pushers + n;

        if (type == HORSE_MODEL) {
            const float *pos = (const float *)(la + 0x40);
            horse_contact(q, pos[0], pos[1], pos[2], *(float *)(la + 0x54), *(const float *)(tr + 0x84) * .5f);
            n++;
            continue;
        }
        if (k >= 222)
            continue;
        q->horse = 0;
        q->m = NULL, q->k = NULL, q->body = q->runs = 0, q->npush = 0;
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
        for (unsigned r = 0; r < np; r++) {
            float dx = pl[r][0] - *(const float *)(la + 0x40), dz = pl[r][2] - *(const float *)(la + 0x48),
                  d = dx * dx + dz * dz;
            if (!r || d < q->ef0)
                q->ef0 = d;
        }
        q->cx = push_coord(*(const float *)(la + 0x40)),
        q->cz = push_coord(*(const float *)(la + 0x48));
        q->bucket = (u16)push_cell(q->cx, q->cz);
        n++;
    }
    index_cells_in_ascending_order(n);
    for (unsigned a = 0; a < n; a++) {
        struct pusher *A = pushers + a;
        float ax = A->x, ay = A->yc, az = A->z;
        int acx = push_coord(ax - A->ox),
            acz = push_coord(az - A->oz);
        /* A horse reaches up to 140 (0x421070) and a soldier 50, across cells of 128. */
        int reach = A->horse ? 2 : 1;
        for (int gx = -reach; gx <= reach; gx++)
            for (int gz = -reach; gz <= reach; gz++) {
                unsigned c = push_cell(acx + gx, acz + gz);
                for (unsigned q = push_head[c]; q != PUSH_END; q = push_next[PUSH_LINKED(q)]) {
                    unsigned b = PUSH_LINKED(q);
                    struct pusher *B = pushers + b;
                    if (b == a || (B->live && (A->live || A->horse)) || B->cx != acx + gx || B->cz != acz + gz)
                        continue;
                    float dx = B->x - ax, dy = B->yc - ay, dz = B->z - az, rr = A->r + B->r;
                    if (A->horse) {
                        float relative = atan2_x87(dx, dz) - A->yaw;
                        rr = ((float(__cdecl *)(float))0x421070)(relative) + B->r;
                    }
                    if (dx * dx + dz * dz > rr * rr)
                        continue;
                    if (__builtin_fabsf(dy) > A->h + B->h) {
                        continue;
                    }
                    float dist = __builtin_sqrtf(dx * dx + dz * dz), pen = rr - dist, nx = dx, nz = dz;
                    if (dist < (float)*(const double *)0x6cecf8 || dist > (float)*(const double *)0x6cecf0)
                        nx = dx / dist, nz = dz / dist;
                    int b_moves = steps_aside(B, A);
                    if ((b_moves ? B : A)->live) {
                        continue;
                    }
                    struct pusher *M = b_moves ? B : A;
                    float sx = (b_moves ? pen : -pen) * nx, sz = (b_moves ? pen : -pen) * nz;
                    M->x += sx, M->z += sz;
                    M->npush++;
                }
            }
    }
    for (unsigned a = 0; a < n; a++) {
        struct pusher *P = pushers + a;
        if (P->live)
            continue;
        struct kept_member *m = P->m;
        if (!P->npush && (P->horse || (m->before[0] == m->x && m->before[2] == m->z)))
            continue;
        int hit = 0;
        if (!(m->busy.active && m->busy.airborne)) {
            hit = go_round(SQUAD(P->k - kept), m, P->x - P->ox, P->z - P->oz, P->r);
            if (P->npush && !P->body)
                keep_off_edge(SQUAD(P->k - kept), m, P->x0 - P->ox, P->z0 - P->oz);
        } else
            m->x = P->x - P->ox, m->z = P->z - P->oz;
        if (P->body)
            leash_leader(P->k, m, P->x0 - P->ox, P->z0 - P->oz, hit);
    }
}
