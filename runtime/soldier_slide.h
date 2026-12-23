static int push_coord(float position)
{
    float cell = position / 128.f;
    int whole = (int)cell;
    return whole - (cell < whole);
}

/** Slides to along the plane the last sweep hit, as 0x422F90 does for a grounded character, or stops it at the hit. hit
    is the sweep's contact point, with the normal 4 floats on (0xC257E8). Returns nonzero when something was hit. */
static int walk_slide(const float *from, float *to, float radius, const float *hit)
{
    /* The game's own cast here, 0x51E970, also hits breakable objects (0x4C67B0). This sweep only tests. */
    if (sweep_clear(from, to, radius))
        return 0;
    const float *n = hit + 4;
    float length2 = n[0] * n[0] + n[1] * n[1] + n[2] * n[2];
    float distance = (hit[0] - to[0]) * n[0] + (hit[1] - to[1]) * n[1] + (hit[2] - to[2]) * n[2];
    float slide = distance * 1.05f / length2;
    for (int i = 0; i < 3; i++)
        to[i] += slide * n[i];
    if (!sweep_clear(from, to, radius))
        memcpy(to, hit, 3 * sizeof(float));
    return 1;
}

/** Shortens the offset *x, *z to a radius, given squared. Returns nonzero when it was longer. */
static int hold_within(float *x, float *z, float radius2)
{
    float length2 = *x * *x + *z * *z;
    if (length2 <= radius2)
        return 0;
    float part = __builtin_sqrtf(radius2 / length2);
    *x *= part, *z *= part;
    return 1;
}
