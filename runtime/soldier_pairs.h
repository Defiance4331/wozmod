#include <emmintrin.h>

/** The bodies of a step in the order the game resolves them: a man of squad i, member j is pushers[13 * i + j], then the
    horses and the game's own characters follow from MEN on. */
enum { MEN = SQUADS * 13, PUSH_CAP = 2 * MEN + 255 };
static struct pusher pushers[PUSH_CAP];
static u16 bodies[PUSH_CAP];
static unsigned body_count;
/** Those who were not near their place a step ago, whom nobody at rest could wake for. */
static u16 comers[PUSH_CAP];
static unsigned comer_count;
/** Lists body id in the step. comes: it was not near its place a step ago. */
static void list_body(unsigned id, int comes)
{
    bodies[body_count++] = (u16)id;
    if (comes)
        comers[comer_count++] = (u16)id;
}

/** All bodies but the horses, sorted by cell and then as in bodies, so that each cell's are visited in that order. The
    cells repeat every PAIR_SIDE; two bodies whose cells only look alike are thousands of units apart. pair_place finds a
    body's place here by its number in pushers. */
enum { PAIR_SIDE = 64, PAIR_CELLS = PAIR_SIDE * PAIR_SIDE, PAIR_ID_MASK = 0x3fff, PAIR_CALM = 0x4000,
       PAIR_LIVE = 0x8000 };
_Static_assert(PUSH_CAP <= PAIR_ID_MASK + 1, "pair_id flags fit above PUSH_CAP");
static u16 pair_first[PAIR_CELLS + 1], pair_id[PUSH_CAP], pair_place[PUSH_CAP], body_cell[PUSH_CAP];
static unsigned long long calm_cells[PAIR_CELLS / 64], rest_cells[PAIR_CELLS / 64];
static unsigned calm_count, rest_count;
static float pair_x[PUSH_CAP + 3], pair_z[PUSH_CAP + 3], pair_yc[PUSH_CAP + 3], pair_r[PUSH_CAP + 3],
    pair_h[PUSH_CAP + 3];
/** How near something that moves comes to a man who stands before his squad wakes or stands anew: farther than a man or
    a horse goes in a 60 Hz period, so that they meet with both awake. */
#define WAKE_REACH 40.f
/** How far a man who stands may lean out and back as he breathes. */
#define SWAY 8.f

/** The farthest that a horse reaches, straight ahead (0x421070). */
#define HORSE_REACH 140.f

static unsigned pair_cell(int cx, int cz)
{
    return (unsigned)cx % PAIR_SIDE * PAIR_SIDE + (unsigned)cz % PAIR_SIDE;
}
static void sort_pairs(void)
{
    memset(pair_first, 0, sizeof pair_first);
    memset(calm_cells, 0, sizeof calm_cells);
    memset(rest_cells, 0, sizeof rest_cells);
    calm_count = rest_count = 0;
    for (unsigned n = 0; n < body_count; n++) {
        const struct pusher *p = pushers + bodies[n];
        if (p->horse) {
            body_cell[n] = PAIR_CELLS;
            continue;
        }
        unsigned c = pair_cell(p->cx, p->cz);
        body_cell[n] = (u16)c;
        pair_first[c]++;
        if (p->calm)
            calm_cells[c >> 6] |= 1ull << (c & 63), calm_count++;
        if (p->rests)
            rest_cells[c >> 6] |= 1ull << (c & 63), rest_count++;
    }
    unsigned end = 0;
    for (unsigned c = 0; c <= PAIR_CELLS; c++)
        end += pair_first[c], pair_first[c] = (u16)end;
    for (unsigned n = body_count; n-- > 0;) {
        unsigned c = body_cell[n];
        if (c == PAIR_CELLS)
            continue;
        const struct pusher *p = pushers + bodies[n];
        unsigned at = --pair_first[c];
        u16 flags = (u16)((p->calm ? PAIR_CALM : 0) | (p->live ? PAIR_LIVE : 0));
        pair_id[at] = (u16)(bodies[n] | flags), pair_place[bodies[n]] = (u16)at;
        pair_x[at] = p->x, pair_z[at] = p->z, pair_yc[at] = p->yc, pair_h[at] = p->h;
        pair_r[at] = p->r + (p->calm ? WAKE_REACH : SWAY);
    }
}

/** Has a man of bodies met from now on where p has him. */
static void move_pair(const struct pusher *p)
{
    unsigned at = pair_place[p - pushers];
    pair_x[at] = p->x, pair_z[at] = p->z, pair_yc[at] = p->yc;
}
static void wake(const struct pusher *p);
static int stays(unsigned i, unsigned j);
static int stands(unsigned i, unsigned j);
static int comes(unsigned i, unsigned j);
/** Wakes the men in reach of p, whom a push has just moved: in their own turns they meet him where he is now. */
static void rouse(const struct pusher *p)
{
    if (!calm_count)
        return;
    int cx = push_coord(p->x - p->ox), cz = push_coord(p->z - p->oz);
    for (int x = cx - 1; x <= cx + 1; x++)
        for (int z = cz - 1; z <= cz + 1; z++) {
            unsigned c = pair_cell(x, z);
            if (!(calm_cells[c >> 6] & (1ull << (c & 63))))
                continue;
            for (unsigned at = pair_first[c]; at < pair_first[c + 1]; at++) {
                u16 entry = pair_id[at];
                if (!(entry & PAIR_CALM))
                    continue;
                const struct pusher *b = pushers + (entry & PAIR_ID_MASK);
                float dx = pair_x[at] - p->x, dz = pair_z[at] - p->z, reach = p->r + pair_r[at];
                if (b->calm && dx * dx + dz * dz <= reach * reach && __builtin_fabsf(b->yc - p->yc) <= p->h + b->h)
                    wake(b);
            }
        }
}
/** Pushes a and b apart, as the game does with two bodies dx, dz apart that touch within rr (0x422200). */
static void push_pair(struct pusher *a, struct pusher *b, float dx, float dz, float rr)
{
    float dist = __builtin_sqrtf(dx * dx + dz * dz), pen = rr - dist, nx = dx, nz = dz;
    if (dist < (float)*(const double *)0x6cecf8 || dist > (float)*(const double *)0x6cecf0)
        nx = dx / dist, nz = dz / dist;
    int b_moves = steps_aside(b, a);
    struct pusher *m = b_moves ? b : a;
    if (m->live)
        return;
    float sx = (b_moves ? pen : -pen) * nx, sz = (b_moves ? pen : -pen) * nz;
    m->x += sx, m->z += sz;
    m->npush++;
    if (!m->horse)
        move_pair(m), rouse(m);
}
/** How near the centres of a and b, dx, dz from it, touch. A horse's reach depends on the direction, 140 at the most
    (0x421070). */
static float touch(const struct pusher *a, const struct pusher *b, float dx, float dz)
{
    return (a->horse ? ((float(__cdecl *)(float))0x421070)(atan2_x87(dx, dz) - a->yaw) : a->r) + b->r;
}
/** Pushes a, whose turn found it at ax, az, and b apart if they touch. b wakes when a comes near, or drifts, and is met
    where that has him. */
static void meet(struct pusher *a, struct pusher *b, float ax, float az)
{
    float dx = b->x - ax, dz = b->z - az, rr = touch(a, b, dx, dz);
    if (a->breath && b->breath && a->breath != b->breath && dx * dx + dz * dz <= (rr + SWAY) * (rr + SWAY))
        a->drifts = b->drifts = 1;
    if (b->calm && (dx * dx + dz * dz <= rr * rr || a->moves || a->npush || b->drifts))
        wake(b), dx = b->x - ax, dz = b->z - az, rr = touch(a, b, dx, dz);
    if (dx * dx + dz * dz <= rr * rr)
        push_pair(a, b, dx, dz, rr);
}
/** Meets a with the bodies sorted from first to end. ax, az is where a was when its turn came. */
__attribute__((target("sse2"))) static void meet_men(struct pusher *a, float ax, float az, unsigned first, unsigned end)
{
    const __m128 x = _mm_shuffle_ps(_mm_load_ss(&ax), _mm_load_ss(&ax), 0),
                 y = _mm_shuffle_ps(_mm_load_ss(&a->yc), _mm_load_ss(&a->yc), 0),
                 z = _mm_shuffle_ps(_mm_load_ss(&az), _mm_load_ss(&az), 0),
                 r = _mm_shuffle_ps(_mm_load_ss(&a->r), _mm_load_ss(&a->r), 0),
                 h = _mm_shuffle_ps(_mm_load_ss(&a->h), _mm_load_ss(&a->h), 0),
                 sign = _mm_castsi128_ps(_mm_set1_epi32((int)0x80000000u));
    for (unsigned at = first; at < end; at += 4) {
        __m128 dx = _mm_sub_ps(_mm_loadu_ps(pair_x + at), x), dz = _mm_sub_ps(_mm_loadu_ps(pair_z + at), z);
        __m128 dy = _mm_andnot_ps(sign, _mm_sub_ps(_mm_loadu_ps(pair_yc + at), y));
        __m128 rr = _mm_add_ps(r, _mm_loadu_ps(pair_r + at)), hh = _mm_add_ps(h, _mm_loadu_ps(pair_h + at));
        __m128 apart = _mm_or_ps(
            _mm_cmpgt_ps(_mm_add_ps(_mm_mul_ps(dx, dx), _mm_mul_ps(dz, dz)), _mm_mul_ps(rr, rr)), _mm_cmpgt_ps(dy, hh));
        unsigned met = ~(unsigned)_mm_movemask_ps(apart) & 15;
        if (end - at < 4)
            met &= (1u << (end - at)) - 1;
        for (; met; met &= met - 1) {
            unsigned q = at + (unsigned)__builtin_ctz(met);
            u16 entry = pair_id[q];
            if (a->live && (entry & PAIR_LIVE))
                continue;
            struct pusher *b = pushers + (entry & PAIR_ID_MASK);
            if (b != a)
                meet(a, b, ax, az);
        }
    }
}
/** Meets horse a with the men of cell cx, cz. */
static void meet_horse(struct pusher *a, float ax, float az, int cx, int cz)
{
    unsigned c = pair_cell(cx, cz);
    for (unsigned q = pair_first[c]; q < pair_first[c + 1]; q++) {
        u16 entry = pair_id[q];
        if (entry & PAIR_LIVE)
            continue;
        struct pusher *b = pushers + (entry & PAIR_ID_MASK);
        float dx = pair_x[q] - ax, dz = pair_z[q] - az, most = HORSE_REACH + pair_r[q];
        if (dx * dx + dz * dz > most * most || __builtin_fabsf(b->yc - a->yc) > a->h + b->h)
            continue;
        meet(a, b, ax, az);
    }
}
/** Wakes the men at rest whom the comers touch, so that they take their own turns. Those a push then moves wake the rest
    (rouse). */
static void wake_for_comers(void)
{
    if (!rest_count)
        return;
    for (unsigned n = 0; n < comer_count; n++) {
        const struct pusher *a = pushers + comers[n];
        float reach = (a->horse ? HORSE_REACH : a->r) + SWAY;
        int cx = push_coord(a->x - a->ox), cz = push_coord(a->z - a->oz), cells = a->horse ? 2 : 1;
        for (int x = cx - cells; x <= cx + cells; x++)
            for (int z = cz - cells; z <= cz + cells; z++) {
                unsigned c = pair_cell(x, z);
                if (!(rest_cells[c >> 6] & (1ull << (c & 63))))
                    continue;
                for (unsigned q = pair_first[c]; q < pair_first[c + 1]; q++) {
                    u16 entry = pair_id[q];
                    if (!(entry & PAIR_CALM))
                        continue;
                    const struct pusher *b = pushers + (entry & PAIR_ID_MASK);
                    float dx = b->x - a->x, dz = b->z - a->z, most = reach + b->r;
                    if (b->rests && dx * dx + dz * dz <= most * most)
                        wake(b);
                }
            }
    }
}
/** The game's push-apart (0x422200). Pairs resolve in the order of bodies, and each sees the pushes before it. The men
    of a squad at rest are only met, by those who are awake. */
static void push_apart(void)
{
    sort_pairs();
    wake_for_comers();
    for (unsigned n = 0; n < body_count; n++) {
        struct pusher *a = pushers + bodies[n];
        if (a->rests)
            continue;
        float ax = a->x, az = a->z;
        /* A horse reaches up to 140 (0x421070) and a soldier 50, across cells of 128. */
        int cx = push_coord(ax - a->ox), cz = push_coord(az - a->oz), reach = a->horse ? 2 : 1;
        for (int x = cx - reach; x <= cx + reach; x++) {
            unsigned low = pair_cell(x, cz - 1), high = pair_cell(x, cz + 1);
            if (!a->horse && low < high)
                meet_men(a, ax, az, pair_first[low], pair_first[high + 1]);
            else
                for (int z = cz - reach; z <= cz + reach; z++)
                    if (a->horse)
                        meet_horse(a, ax, az, x, z);
                    else
                        meet_men(a, ax, az, pair_first[pair_cell(x, z)], pair_first[pair_cell(x, z) + 1]);
        }
    }
}
