#include <emmintrin.h>

/** The cell of 128 units that a position is in, along one axis. */
__attribute__((target("sse2"))) static int push_coord(float position)
{
    __m128 cell = _mm_set_ss(position * (1 / 128.f));
    int whole = _mm_cvttss_si32(cell);
    return whole - _mm_comilt_ss(cell, _mm_cvtsi32_ss(cell, whole));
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
    if (!(length2 > 0)) {
        memcpy(to, from, 3 * sizeof(float));
        return 1;
    }
    float distance = (hit[0] - to[0]) * n[0] + (hit[1] - to[1]) * n[1] + (hit[2] - to[2]) * n[2];
    float slide = distance * 1.05f / length2;
    for (int i = 0; i < 3; i++)
        to[i] += slide * n[i];
    if (!sweep_clear(from, to, radius))
        memcpy(to, hit, 3 * sizeof(float));
    return 1;
}
