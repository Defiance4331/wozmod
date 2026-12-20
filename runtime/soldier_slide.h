/* The grid extends across zero. Truncation alone would put the
   negative strip next to the origin in the wrong bucket. */
static int push_coord(float position)
{
    float cell = position / 128.f;
    int whole = (int)cell;
    return whole - (cell < whole);
}

/* 0x422F90 slides a grounded move along the first contact plane and
   casts that segment again. Use the read-only stock sphere sweep: the
   live actor cast can also damage breakables. The sweep record starts
   at 0xC257C8, with its contact at +32 and normal at +48. */
static void walk_slide(const float *from, float *to, float radius, const float *hit)
{
    if (sweep_clear(from, to, radius))
        return;
    const float *n = hit + 4;
    float length2 = n[0] * n[0] + n[1] * n[1] + n[2] * n[2];
    float distance = (hit[0] - to[0]) * n[0] + (hit[1] - to[1]) * n[1] + (hit[2] - to[2]) * n[2];
    float slide = distance * 1.05f / length2; /* 0x6CEE20 */
    for (int i = 0; i < 3; i++)
        to[i] += slide * n[i];
    if (!sweep_clear(from, to, radius))
        memcpy(to, hit, 3 * sizeof(float));
}
