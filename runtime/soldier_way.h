/** A grid over the ground, WAY_STEP units apart, and whether a man can walk between the middles of two places next to
    each other, there and back, as far as anyone has asked. It is kept in blocks of 4 by 4 places, each until the stage
    objects change (generation), as when a gate opens. ways holds an enum ground for each of the first four
    way_turns. */
#define WAY_STEP 250.f
static struct way_block {
    short x, z;
    u32 generation;
    u8 ways[16];
} way_blocks[64][64];
static const signed char way_turns[8][2] = {{1, 0}, {1, 1}, {0, 1}, {-1, 1}, {-1, 0}, {-1, -1}, {0, -1}, {1, -1}};
enum ground { GROUND_UNKNOWN, GROUND_CLEAR, GROUND_WALL, GROUND_OBJECT };

/** Whether a man walks straight from one world position to another, both at his feet. He steps over what is lower than
    STEP_UP. Nothing stops him on his way out of an object: a face stops only what comes towards it (0x520DD0). It
    writes the query workspace. */
static int walks_straight(const float from[3], const float to[3])
{
    float rise = STEP_UP + 45.f;
    return sweep_clear((float[]){from[0], from[1] - rise, from[2], 1}, (float[]){to[0], to[1] - rise, to[2], 1}, 45.f);
}

/** How near a man comes to the way he goes by first before he looks for the next. A rider turns in a circle this
    wide. */
#define AT_WAY 125.f
static int way_place(float at)
{
    float place = at / WAY_STEP;
    int whole = (int)place;
    return whole - (place < whole);
}
static void way_middle(const int place[2], float at[3])
{
    at[0] = (place[0] + .5f) * WAY_STEP, at[2] = (place[1] + .5f) * WAY_STEP;
    at[1] = ground_at(at[0], at[2]);
}
static int reaches_place(const float from[3], const int place[2])
{
    float middle[3];
    way_middle(place, middle);
    return walks_straight(from, middle);
}
/** What is between two world positions, both ways. */
static enum ground ground_from(const float from[3], const float to[3])
{
    if (walks_straight(from, to) && walks_straight(to, from))
        return GROUND_CLEAR;
    return object_hit() ? GROUND_OBJECT : GROUND_WALL;
}
/** What is between place x, z and the next along turn, as far as it is known, after noting it. */
static enum ground ground_along(int x, int z, unsigned turn, enum ground note)
{
    if (turn > 3)
        x += way_turns[turn][0], z += way_turns[turn][1];
    struct way_block *b = &way_blocks[z >> 2 & 63][x >> 2 & 63];
    if (b->x != x >> 2 || b->z != z >> 2 || b->generation != stage_generation())
        *b = (struct way_block){.x = (short)(x >> 2), .z = (short)(z >> 2), .generation = stage_generation()};
    u8 *ways = b->ways + (z & 3) * 4 + (x & 3);
    *ways |= note << (turn & 3) * 2;
    return *ways >> (turn & 3) * 2 & 3;
}

/** The search: costs are in fifths of WAY_STEP, so 40 are 2,000 units. A diagonal is 7. It covers WAY_SIDE places each
    way, and ways that cost up to WAY_LATE more than straight. way_tolls is what going through something costs, so a man
    goes round what is in his way unless the way round is that much longer. */
#define WAY_SIDE 64
#define WAY_LATE 200
#define WAY_OPEN 8192
static const u8 way_tolls[4] = {[GROUND_WALL] = 40, [GROUND_OBJECT] = 60};
static struct {
    u16 cost[WAY_SIDE * WAY_SIDE], place[WAY_OPEN], next[WAY_OPEN], first[WAY_LATE + 1];
    u8 turn[WAY_SIDE * WAY_SIDE], done[WAY_SIDE * WAY_SIDE];
} search;
/** How many places the searches of this tick may still look at, SEARCH_MOST at its start. */
#define SEARCH_MOST 6000
static int search_left;

static unsigned way_least(int dx, int dz)
{
    unsigned x = (unsigned)(dx < 0 ? -dx : dx), z = (unsigned)(dz < 0 ? -dz : dz);
    return x < z ? 5 * z + 2 * x : 5 * x + 2 * z;
}
/** The way from place a to place b that costs least as far as the ground is known, into path from b back to a (A*).
    Returns its length in places, or 0 when there is none. */
static unsigned least_way(const int a[2], const int b[2], int path[][2], unsigned most)
{
    int x0 = (a[0] + b[0]) / 2 - WAY_SIDE / 2, z0 = (a[1] + b[1]) / 2 - WAY_SIDE / 2;
    int start = (a[1] - z0) * WAY_SIDE + a[0] - x0, goal = (b[1] - z0) * WAY_SIDE + b[0] - x0;
    unsigned straight = way_least(b[0] - a[0], b[1] - a[1]), used = 2;
    if ((unsigned)(a[0] - x0) >= WAY_SIDE || (unsigned)(a[1] - z0) >= WAY_SIDE || (unsigned)(b[0] - x0) >= WAY_SIDE ||
        (unsigned)(b[1] - z0) >= WAY_SIDE)
        return 0;
    memset(search.cost, 0xff, sizeof search.cost);
    memset(search.done, 0, sizeof search.done);
    memset(search.first, 0, sizeof search.first);
    search.cost[start] = 0, search.first[0] = 1, search.place[1] = (u16)start, search.next[1] = 0;
    for (unsigned at_late = 0; at_late <= WAY_LATE && !search.done[goal];) {
        unsigned entry = search.first[at_late];
        if (!entry) {
            at_late++;
            continue;
        }
        search.first[at_late] = search.next[entry];
        int at = search.place[entry], x = at % WAY_SIDE, z = at / WAY_SIDE;
        if (search.done[at])
            continue;
        search.done[at] = 1, search_left--;
        for (unsigned turn = 0; turn < 8; turn++) {
            int nx = x + way_turns[turn][0], nz = z + way_turns[turn][1], to = nz * WAY_SIDE + nx;
            unsigned cost = search.cost[at] + (turn & 1 ? 7u : 5u) +
                            way_tolls[ground_along(x + x0, z + z0, turn, GROUND_UNKNOWN)];
            unsigned later = cost + way_least(b[0] - x0 - nx, b[1] - z0 - nz) - straight;
            if ((unsigned)nx >= WAY_SIDE || (unsigned)nz >= WAY_SIDE || later > WAY_LATE || used == WAY_OPEN ||
                cost >= search.cost[to])
                continue;
            search.cost[to] = (u16)cost, search.turn[to] = (u8)turn;
            search.place[used] = (u16)to, search.next[used] = search.first[later];
            search.first[later] = (u16)used++;
        }
    }
    if (!search.done[goal])
        return 0;
    unsigned n = 0;
    for (int at = goal; n < most; at -= way_turns[search.turn[at]][1] * WAY_SIDE + way_turns[search.turn[at]][0]) {
        path[n][0] = at % WAY_SIDE + x0, path[n++][1] = at / WAY_SIDE + z0;
        if (at == start)
            return n;
    }
    return 0;
}
static enum ground ground_between(const int at[2], const int to[2], enum ground note)
{
    unsigned turn = 0;
    while (at[0] + way_turns[turn][0] != to[0] || at[1] + way_turns[turn][1] != to[1])
        turn++;
    return ground_along(at[0], at[1], turn, note);
}
static enum ground sweep_between(const int at[2], const int to[2])
{
    float from[3], next[3];
    way_middle(at, from), way_middle(to, next);
    return ground_between(at, to, ground_from(from, next));
}
/** Whether a man gets from a place to any other next to it, and back. */
static int leads_on(const int place[2])
{
    for (unsigned turn = 0; turn < 8; turn++) {
        int to[2] = {place[0] + way_turns[turn][0], place[1] + way_turns[turn][1]};
        enum ground known = ground_along(place[0], place[1], turn, GROUND_UNKNOWN);
        if ((known ? known : sweep_between(place, to)) == GROUND_CLEAR)
            return 1;
    }
    return 0;
}
/** What came of trying a way: it is as least_way took it to be; something nobody knew of is on it; or nobody gets to
    its end. */
enum trial { TRIAL_HOLDS, TRIAL_LEARNED, TRIAL_ENDS_SHUT };
/** Tries what nobody has tried of path, from its end on, up to the first thing found there. Nobody gets to an end
    inside an object or closed on all sides. outside becomes the first place on path that is outside such an end. */
static enum trial try_way(int path[][2], unsigned n, int outside[2])
{
    for (unsigned i = n - 1, left = 0; i; i--) {
        float last[3], next[3];
        way_middle(path[i], last), way_middle(path[i - 1], next);
        enum ground known = ground_between(path[i], path[i - 1], GROUND_UNKNOWN);
        enum ground ground = known ? known : sweep_between(path[i], path[i - 1]);
        int inside = ground == GROUND_OBJECT && !left && walks_straight(last, next);
        if (ground != GROUND_CLEAR && !known && !inside)
            return TRIAL_LEARNED;
        if (inside || (ground != GROUND_CLEAR && !left && !leads_on(path[i]))) {
            memcpy(outside, path[i - 1], sizeof path[0]);
            return TRIAL_ENDS_SHUT;
        }
        left |= ground != GROUND_CLEAR;
    }
    return TRIAL_HOLDS;
}
/** The place of the grid to start from at world position at, or to end there (ends): the nearest to toward and at
    together of those around that a man walks straight to from at, and for an end back too. Returns 0 when there is
    none. */
static int open_place(const float at[3], const float toward[3], int ends, int place[2])
{
    float least = 1e9f;
    for (int i = 0; i < 9; i++) {
        int around[2] = {way_place(at[0]) + i % 3 - 1, way_place(at[2]) + i / 3 - 1};
        float middle[3];
        way_middle(around, middle);
        float x = middle[0] - at[0], z = middle[2] - at[2], tx = toward[0] - middle[0], tz = toward[2] - middle[2];
        float length = __builtin_sqrtf(x * x + z * z) + __builtin_sqrtf(tx * tx + tz * tz);
        if (length < least && walks_straight(at, middle) && (!ends || walks_straight(middle, at)))
            least = length, memcpy(place, around, sizeof around);
    }
    return least < 1e9f;
}

/** How near a man waits to the place that is as near as anyone gets. A leader has arrived at this distance
    (0x44BB20). */
#define WAIT_WITHIN 300.f
/** How a man gets to where he goes: straight; straight for now, as he has to look again; by way first; not at all, as
    nobody gets there and he is as near as he can be; through what is between him and way; or straight through what he
    stands in. */
enum way { WAY_STRAIGHT, WAY_UNSURE, WAY_ROUND, WAY_SHUT, WAY_THROUGH, WAY_INSIDE };
/** Looks for the way of a man at from to to, both at the feet in world units. way is to unless he goes by it first. It
    writes the query workspace. */
static enum way look_for_way(const float from[3], const float to[3], float way[2])
{
    int a[2], b[2] = {way_place(to[0]), way_place(to[2])}, path[4 * WAY_SIDE][2];
    way[0] = to[0], way[1] = to[2];
    if (walks_straight(from, to))
        return WAY_STRAIGHT;
    int open = open_place(to, from, 1, b);
    if (!open_place(from, to, 0, a))
        return WAY_INSIDE;
    for (unsigned tries = 0; tries < 8 && search_left > 0; tries++) {
        float bx = (b[0] + .5f) * WAY_STEP - from[0], bz = (b[1] + .5f) * WAY_STEP - from[2];
        if (!open && bx * bx + bz * bz < WAIT_WITHIN * WAIT_WITHIN)
            return WAY_SHUT;
        unsigned n = least_way(b, a, path, 4 * WAY_SIDE), clear = 1;
        if (!n)
            return WAY_INSIDE;
        enum trial trial = try_way(path, n, b);
        if (trial == TRIAL_ENDS_SHUT)
            open = 0;
        if (trial != TRIAL_HOLDS)
            continue;
        while (clear < n && ground_between(path[clear - 1], path[clear], GROUND_UNKNOWN) == GROUND_CLEAR)
            clear++;
        unsigned i = clear - 1;
        while (i && !reaches_place(from, path[i]))
            i -= 1 + i / 4;
        while (i + 1 < clear && reaches_place(from, path[i + 1]))
            i++;
        float dx = (path[i][0] + .5f) * WAY_STEP - from[0], dz = (path[i][1] + .5f) * WAY_STEP - from[2];
        int through = i + 1 == clear && clear < n && dx * dx + dz * dz < AT_WAY * AT_WAY;
        if (through)
            while (++i + 1 < n && ground_between(path[i], path[i + 1], GROUND_UNKNOWN) != GROUND_CLEAR)
                ;
        way[0] = (path[i][0] + .5f) * WAY_STEP, way[1] = (path[i][1] + .5f) * WAY_STEP;
        return through ? WAY_THROUGH : WAY_ROUND;
    }
    return WAY_UNSURE;
}
