#include "soldier_slide.h"

/* ---- Push-apart on walkers ----------------------------
   push_characters_apart 0x422200 and its yield rule 0x420EF0
   on every walker of every squad walk_tick moves,
   bodies included (stock takes officers like soldiers), once a tick after the
   steps (stock: after the character step and the pose, before the stage
   collision 0x423A10):
   - A in order (squad, then walker index; stock: record index), its centre
     frozen for its neighbour loop; B read fresh, so earlier pushes count;
   - neighbours B whose position lies in A's box: A.pos +- (rA + 22.0) (f64
     0x6CE6C0; stock queries the grid 0x9CC040 for that box);
   - radius r = type record +0x88 (50.0), half-height h = +0x84 * 0.5 (f64
     0x6CE260); the type record is 0x460A50(type = cast record +6, actor+0xEEE);
   - overlap: dx^2 + dz^2 <= (rA + rB)^2 and |dy| <= hA + hB, centres at y + h;
   - one of the pair moves by the full penetration rA + rB - dist along the xz
     line; within 1.1920929e-5 (0x6CECF0) the direction is not normalised;
   - who moves (0x420EF0, for two non-player humanoids without the motion keys:
     walker motions 0-5 carry none, inferred): the higher class byte chr+0x1826
     moves (7, or min(squad+0x7A, 3) with unit flag 0x200: 0x461BC0), then the
     lower unit+0x7B (init_squad_member 0x44050C-0x4405BA), then the larger
     chr+0xEF0, and on a tie A.
   chr+0xEF0 (rank_characters_for_draw 0x505D00, 0x5064A5-0x50652E) is the xz
   distance squared, +0x40 to +0x40, to the nearer active player (records 0
   and 1 with +0x17E8 & 2), 0 with none: the same formula on the walker's
   position, which no camera enters. Stock takes part only once a character
   has a model (the camera's ranking); walkers all take part (the
   camera-independent rule). No LCG: the special contact branches (0x420A20,
   0x420B30, 0x420C70, 0x420D70) need attack or horse states walkers lack.
   A body that yields keeps the push as an offset from its squad position
   (kept.pox/poz). Mounted walkers contribute the horse footprint after the worker join.
   */
struct pusher {
    struct kept_member *m;
    struct kept *k;
    float x, z, yc, r, h, ef0, x0, z0, ox, oz;
    int cx, cz;
    u16 npush, bucket;
    u8 cls, lvl, body, live, keeps, hold, horse;
    float yaw;
};
#define PUSH_CAP (SQUADS * 13 + 255)
#define PUSH_SIDE 256u /* 128 KiB of bucket heads. Aliases are rejected by full cell coordinates. */
#define PUSH_HASH (PUSH_SIDE * PUSH_SIDE)
_Static_assert(PUSH_HASH - 1 <= 0xffffu, "contact bucket must fit in u16");
static struct pusher pushers[PUSH_CAP];
static u16 push_head[PUSH_HASH], push_next[PUSH_CAP];
static unsigned push_ai_eee = 0xff;
static const u8 *type_record(u32 type, u32 eee)
{
    const u8 *r;
    __asm__ volatile("call *%1" : "=a"(r) : "r"(0x460a50), "a"(type), "c"(eee) : "edx", "cc", "memory");
    return r;
}
/* init_squad_member 0x44050C-0x4405BA: unit+0x7B for a non-player member. */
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
/* Planning has finished. Squad and model tables stay read-only until
   the join. Each job owns one squad and its slice of the contact list.
   Busy poses participate in contact even when their step is frozen. */
struct walk_job {
    unsigned squad, first, moving;
    struct facing lead, guard;
    int engaged;
    float opponent;
};
struct walk_batch {
    struct walk_job jobs[SQUADS];
    unsigned count, contacts, np;
    const float *pl[2];
};
static void advance_walker(struct walk_scratch *scratch, const struct walk_job *job, unsigned j)
{
    unsigned i = job->squad, now = *(u32 *)0x9d12d4;
    const u8 *s = SQUAD(i);
    struct kept_member *m = kept[i].m + j;
    float dt = tr.step;
    if (job->engaged && !m->path && !m->input && !m->state) {
        /* Face the actual target as a group while standing. No synthetic attack. */
        m->yaw = job->opponent;
    } else
        unit_turn(s, m, &job->lead, &job->guard, dt);
    step_member(scratch, m, dt, m->body);
    if (m->busy.active && m->state) { /* a walk from an idle variant: the run start takes over */
        const u8 *cast = member_cast(s, j);
        pe_busy_finish(&m->busy, PE_BUSY_WALK);
        m->frame_off = cast ? -idle_frame(now, i, j) : 0;
    }
}
static void walk_range(const struct walk_batch *batch, unsigned lane, unsigned lanes)
{
    struct walk_scratch *scratch = walkers + lane;
    for (unsigned at = lane; at < batch->count; at += lanes) {
        const struct walk_job *job = batch->jobs + at;
        unsigned i = job->squad, n = job->first;
        const u8 *s = SQUAD(i);
        struct kept *k = kept + i;
        /* Member 0 and members 1..n share two records (member_record), so their
           type record, radius, height and level are read once a squad. */
        float rr2[2] = {0, 0}, hh2[2] = {0, 0};
        u8 lv2[2] = {0, 0}, have[2] = {0, 0};
        const u8 *pc2[2] = {NULL, NULL};
        unsigned idle_length[2] = {1, 1};
        unsigned pm2[2] = {0, 0}, ps2[2] = {0, 0};
        unsigned now = *(u32 *)0x9d12d4;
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
            q->m = m, q->k = k, q->body = m->body, q->npush = 0;
            {
                /* One pose after movement supplies contact, then the next tick's
                   planning origin and turn pivot. Contact translates root and body
                   together, so the offset survives the push. */
                float c[4] = {m->x, m->y, m->z, 1}, base[4] = {m->x, m->y, m->z, 1}, angles[4] = {0, m->yaw, 0, 0};
                struct spot at = walker_spot(k, j);
                unsigned motion = at.busy || at.running ? at.motion : 0;
                const u8 *e = pc2[w] ? pe_entry_of(ps2[w], motion) : NULL;
                float frame = motion ? at.mframe : member_idle(at.frame_off, now, i, j, idle_length[w]);
                if (e)
                    pe_body_point(scratch, pm2[w], ps2[w], motion, frame, angles, base, c);
                m->pivot_x = c[0] - m->x, m->pivot_z = c[2] - m->z;
                m->motion_flags = e ? RWORD(e, 0x1c) : 0;
                q->horse = 0, q->live = 0, q->keeps = 0, q->hold = 0;
                q->hold = e && (RWORD(e, 0x1c) & 0x20) &&
                          (RWORD(e, 0x1c) & 0x800); /* 0x4207D0: the motion holds its ground */
                q->ox = c[0] - m->x, q->oz = c[2] - m->z;
                q->x = q->x0 = c[0], q->z = q->z0 = c[2];
                q->r = rr2[w], q->h = hh2[w], q->yc = c[1] + q->h, q->lvl = lv2[w];
            }
            q->cls = (m->uflags & 0x200) ? (s[0x7a] < 4 ? s[0x7a] : 3) : 7;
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

/* 0x42262D and 0x42266B measure the angle to the other body in
   horse space. 0x421070 supplies the directional radius (45 to 140).
   Only private infantry can yield to a mount in this pass. */
static void horse_contact(struct pusher *q, float x, float y, float z, float yaw, float height)
{
    *q = (struct pusher){.x = x,
                         .z = z,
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
        const struct kept *k = kept + batch->jobs[at].squad;
        for (unsigned j = 0; j < k->n; j++) {
            const struct kept_member *m = k->m + j;
            if (m->mounted) {
                const u8 *type = type_record(HORSE_MODEL, push_ai_eee);
                horse_contact(pushers + n++, m->x, m->y, m->z, m->yaw, *(const float *)(type + 0x84) * .5f);
            }
        }
    }
    /* Live characters take part as stock's pass 1 admits them (0x422246-0x42229D: record active, motion entry without
       0x200, not carried, +0x17EC & 0x008008C0 clear), without its model test (the camera). A live character never
       moves here: stock has no walker to push it, and when the squad spawns stock's own push settles that pair.
       Count each horse once, omitting its linked rider. */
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
        q->m = NULL, q->k = NULL, q->body = 0, q->npush = 0;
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
    /* Index the original roots. Prepend in reverse so each cell still
       visits soldiers in ascending order. Zero denotes the end of a chain. */
    memset(push_head, 0, sizeof push_head);
    for (unsigned a = n; a-- > 0;) {
        if (pushers[a].horse)
            continue; /* Only the horse-led visit can resolve this pair. */
        unsigned cell = pushers[a].bucket;
        push_next[a] = push_head[cell];
        push_head[cell] = (u16)(a + 1);
    }
    for (unsigned a = 0; a < n; a++) {
        struct pusher *A = pushers + a;
        float ax = A->x, ay = A->yc, az = A->z;
        /* Stock's query box is around A's +0x40 at A's turn (0x42234D), and the tree walk 0x42F6B0 visits every node
           whose quadrant (0x42F560), widened by the node's radius (type +0x88, 50: 0x506D0C), meets the box: every B
           within rA + 22 + 50 = 122 a side, a superset of every overlap (rA + rB = 100). No B is dropped by its centre
           (0x422200 tests only the circle and the height), so A's cell is where A stands now and the 3x3 cells (128
           a side) cover every overlap. */
        int acx = push_coord(ax - A->ox),
            acz = push_coord(az - A->oz); /* +0x40 */
        /* A horse reaches 140 + 50 across 128-unit cells. Visit the
           pair from the horse side so ordinary queries stay 3 by 3. */
        int reach = A->horse ? 2 : 1;
        for (int gx = -reach; gx <= reach; gx++)
            for (int gz = -reach; gz <= reach; gz++) {
                unsigned c = push_cell(acx + gx, acz + gz);
                for (unsigned q = push_head[c]; q; q = push_next[q - 1]) {
                    unsigned b = q - 1;
                    struct pusher *B = pushers + b;
                    if (b == a || (A->live && B->live) || B->cx != acx + gx || B->cz != acz + gz)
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
                        nx = dx / dist, nz = dz / dist; /* f64 -/+1.1920929e-5 */
                    /* push_apart_yield_compare 0x420EF0 (1 = B moves): objects, +0x17F0 & 1, +0x17E8 & 0x800 and
                       players never move (keeps); then a motion that holds its ground (0x4207D0), the class byte,
                       unit+0x7B, EF0. */
                    int b_moves = A->keeps           ? 1
                                  : B->keeps         ? 0
                                  : A->hold          ? 1
                                  : B->hold          ? 0
                                  : A->cls != B->cls ? B->cls > A->cls
                                  : A->lvl != B->lvl ? B->lvl < A->lvl
                                                     : B->ef0 > A->ef0;
                    if ((b_moves ? B : A)->live) {
                        continue;
                    } /* stock would move the live one: at the spawn */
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
        if (!P->npush && m->before[0] == m->x && m->before[2] == m->z)
            continue;
        if (!(m->busy.active && m->busy.airborne)) {
            float y = m->before[1] - (float)*(const double *)0x6ce508;
            float from[4] = {m->before[0], y, m->before[2], 1};
            float to[4] = {P->x - P->ox, y, P->z - P->oz, 1};
            walk_slide(from, to, P->r, (const float *)0xc257e8);
            m->x = to[0], m->z = to[2];
            m->y = ground_at(m->x, m->z);
        } else
            m->x = P->x - P->ox, m->z = P->z - P->oz;
        if (P->npush)
            m->moved = 1;
        if (P->body) { /* Carry the resolved offset into the next squad step. */
            P->k->pox += m->x + P->ox - P->x0;
            P->k->poz += m->z + P->oz - P->z0;
        }
    }
}
