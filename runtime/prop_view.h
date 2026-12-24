#ifndef WOZMOD_PROP_VIEW_H
#define WOZMOD_PROP_VIEW_H
/** Whether a box can reach the picture. Matrices multiply row vectors: clip = position * world * view_projection. */

enum { VIEW_PLANES = 5, PLANE_LANES = 8 };

struct extent {
    float centre[3], half[3];
};

/** Plane p is at[0..3][p]. The lanes past the last plane are 0, which nothing lies beyond. */
struct planes {
    float at[4][PLANE_LANES];
};

/** The left, right, bottom, top and near planes of a view, each at or above 0 on the picture's side. */
static void view_planes(const float m[4][4], struct planes *out)
{
    for (int i = 0; i < 4; i++) {
        const float lanes[PLANE_LANES] = {m[i][3] + m[i][0], m[i][3] - m[i][0], m[i][3] + m[i][1], m[i][3] - m[i][1],
                                          m[i][2]};
        for (int p = 0; p < PLANE_LANES; p++)
            out->at[i][p] = lanes[p];
    }
}

/** A world's planes seen from inside an object placed by world. */
static void object_planes(const struct planes *restrict view, const float world[4][4], struct planes *restrict out)
{
    for (int i = 0; i < 4; i++) {
        const float x = world[i][0], y = world[i][1], z = world[i][2], w = world[i][3];
        for (int p = 0; p < PLANE_LANES; p++)
            out->at[i][p] = x * view->at[0][p] + y * view->at[1][p] + z * view->at[2][p] + w * view->at[3][p];
    }
}

/** The planes the whole box lies clearly beyond, a bit each: past one by over a unit and a ten-thousandth of the terms
    that cancel. A number that is not finite sets no bit. */
static unsigned planes_beyond(const struct planes *planes, const struct extent *box)
{
    const float (*n)[PLANE_LANES] = planes->at;
    const float cx = box->centre[0], cy = box->centre[1], cz = box->centre[2];
    const float hx = box->half[0], hy = box->half[1], hz = box->half[2];
    float nearest[PLANE_LANES], slack[PLANE_LANES];
    for (int p = 0; p < PLANE_LANES; p++) {
        nearest[p] = n[0][p] * cx + n[1][p] * cy + n[2][p] * cz + n[3][p] + __builtin_fabsf(n[0][p]) * hx
            + __builtin_fabsf(n[1][p]) * hy + __builtin_fabsf(n[2][p]) * hz;
        slack[p] = -1 - 1e-4f * (__builtin_fabsf(n[0][p] * cx) + __builtin_fabsf(n[1][p] * cy)
                                 + __builtin_fabsf(n[2][p] * cz) + __builtin_fabsf(n[3][p]));
    }
    unsigned beyond = 0;
    for (int p = 0; p < VIEW_PLANES; p++)
        beyond |= (unsigned)(nearest[p] < slack[p]) << p;
    return beyond;
}

/** The box of n positions, each three floats at the start of stride bytes. Returns 0 when there is none or one is not
    a finite number. */
static int box_of(const void *vertices, unsigned n, unsigned stride, struct extent *out)
{
    const char *at = vertices;
    float low[3], high[3];
    for (unsigned v = 0; v < n; v++, at += stride)
        for (int i = 0; i < 3; i++) {
            float value = ((const float *)at)[i];
            if (!(value > -1e9f && value < 1e9f))
                return 0;
            if (!v || value < low[i]) low[i] = value;
            if (!v || value > high[i]) high[i] = value;
        }
    for (int i = 0; n && i < 3; i++) {
        out->centre[i] = (low[i] + high[i]) / 2;
        out->half[i] = (high[i] - low[i]) / 2;
    }
    return n != 0;
}
#endif
