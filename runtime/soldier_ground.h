/** The height of the ground at a world x, z. It writes the query workspace. */
static float ground_at(float x, float z)
{
    float w[4] = {x, 0, z, 1}, map[2], out[4];
    to_map(map, w);
    to_world(out, map);
    return out[1];
}

/** Where stock's own spawn anchors squad s: the middle of its last open cell (0x440658), on the ground. */
static void cell_middle(const u8 *s, float *out)
{
    float middle[2] = {s[0x46] * 1000.f + 500.f, s[0x47] * 1000.f + 500.f};
    to_world(out, middle);
}

/** Whether the ground at world x, z is the top of a wall for a man of squad s at height y: more than STEP_UP
    above him and out of reach from the middle of his squad's cell. It writes the query workspace. */
static int wall_top(const u8 *s, float x, float y, float z, float ground)
{
    float from[4];
    if (ground >= y - STEP_UP)
        return 0;
    cell_middle(s, from);
    from[1] -= STEP_UP;
    return !sweep_clear(from, (float[]){x, ground - STEP_UP, z, 1}, 45.f);
}

/** The height of member m of squad s at world x, z: the ground, but his own height inside a wall. */
static float level_at(const u8 *s, const struct kept_member *m, float x, float z)
{
    float ground = ground_at(x, z);
    return wall_top(s, x, m->before[1], z, ground) ? m->before[1] : ground;
}

/** A foot soldier's path sweeps a sphere of this radius. */
#define WALK_RADIUS 45.f
/** Checks the ground at most a footprint apart. On a descent in a closed map cell the ground must also be within one
    step across the footprint, even when the man is moving nearly parallel to the bank. */
static int supported_walk(const float from[3], const float to[3])
{
    float dx = to[0] - from[0], dz = to[2] - from[2], y = from[1];
    float span = __builtin_sqrtf(dx * dx + dz * dz);
    unsigned parts = 1 + (unsigned)(span / (2 * WALK_RADIUS));
    for (unsigned n = 1; n <= parts; n++) {
        float x = from[0] + dx * n / parts, z = from[2] + dz * n / parts;
        float ground = n == parts ? to[1] : ground_at(x, z);
        if (__builtin_fabsf(ground - y) > STEP_UP)
            return 0;
        if (ground > y) {
            float map[2];
            to_map(map, (float[]){x, ground, z, 1});
            if (!cell_open(map) &&
                (__builtin_fabsf(ground_at(x + WALK_RADIUS, z) - ground_at(x - WALK_RADIUS, z)) > STEP_UP ||
                 __builtin_fabsf(ground_at(x, z + WALK_RADIUS) - ground_at(x, z - WALK_RADIUS)) > STEP_UP))
                return 0;
        }
        y = ground;
    }
    return 1;
}

/** Takes a man at world out of a wall, where the ground is more than STEP_UP above his feet: to the nearest open ground
    that a straight walk from from reaches, or to from itself when there is none within 1,600. Everywhere else he stays,
    in a closed cell too, as the game's own men do. It writes the query workspace. */
static void leave_wall(const float *from, float *world)
{
    if (ground_at(world[0], world[2]) >= world[1] - STEP_UP)
        return;
    float start[4] = {from[0], ground_at(from[0], from[2]) - STEP_UP, from[2], 1};
    for (float away = 40; away <= 1600; away += 40) {
        float x = 1, z = 0;
        for (int turn = 0; turn < 16; turn++) {
            float at[4] = {world[0] + away * x, 0, world[2] + away * z, 1}, map[2];
            to_map(map, at);
            at[1] = ground_at(at[0], at[2]) - STEP_UP;
            if (cell_open(map) && sweep_clear(start, at, 45.f)) {
                world[0] = at[0], world[1] = at[1] + STEP_UP, world[2] = at[2];
                return;
            }
            float turned = x * .92387953f - z * .38268343f;
            z = x * .38268343f + z * .92387953f, x = turned;
        }
    }
    world[0] = start[0], world[1] = start[1] + STEP_UP, world[2] = start[2];
}
