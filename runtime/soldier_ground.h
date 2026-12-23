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

/** Puts pushed member m back at world x, z, his own step, when the push took him over a drop. */
static void keep_off_edge(const u8 *s, struct kept_member *m, float x, float z)
{
    float y = level_at(s, m, x, z);
    if (m->y > y + STEP_UP)
        m->x = x, m->y = y, m->z = z;
}
