/** The four sides of the picture that the view-projection rows m show, as planes that are 0 on the side and grow by
    one per world unit into the picture. */
static void view_sides(const float *m, float side[4][4])
{
    for (int i = 0; i < 4; i++) {
        const float *axis = m + 4 * (i >> 1), sign = i & 1 ? -1.f : 1.f;
        for (int j = 0; j < 4; j++)
            side[i][j] = m[12 + j] + sign * axis[j];
        const float *n = side[i];
        float length = __builtin_sqrtf(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
        for (int j = 0; j < 4; j++)
            side[i][j] /= length;
    }
}
/** How many units a pixel of a picture 1080 high shows at a depth of one unit, by the view-projection rows m. */
static float pixel_size(const float *m)
{
    return 1 / (540 * __builtin_sqrtf(m[4] * m[4] + m[5] * m[5] + m[6] * m[6]));
}
/** No part of a figure is farther than this from the ground under it: the size boxes of the game's models (model+0x10 to
    +0x2C) end at most 448 from the feet and 340 from a weapon's grip. */
#define FIGURE_REACH 800.f
/** Whether a figure that stands at x, y, z can show between those sides. */
static int figure_in_view(const float side[4][4], float x, float y, float z)
{
    for (int i = 0; i < 4; i++)
        if (x * side[i][0] + y * side[i][1] + z * side[i][2] + side[i][3] < -FIGURE_REACH)
            return 0;
    return 1;
}
