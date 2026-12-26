#ifndef WOZMOD_PROP_VIEW_H
#define WOZMOD_PROP_VIEW_H
#include <emmintrin.h>
/** Whether a box can reach the picture. Matrices multiply row vectors: clip = position * world * view_projection. */

enum { VIEW_PLANES = 5, PLANE_LANES = 8 };

struct extent {
    float centre[3], half[3];
};

/** Plane p is at[0..3][p]: lanes 0..3 are left, right, bottom, top, lane 4 is near. */
struct planes {
    float at[4][PLANE_LANES] __attribute__((aligned(16)));
};

/** The left, right, bottom, top and near planes of a view, each at or above 0 on the picture's side. */
static void view_planes(const float m[4][4], struct planes *out)
{
    for (int i = 0; i < 4; i++) {
        out->at[i][0] = m[i][3] + m[i][0];
        out->at[i][1] = m[i][3] - m[i][0];
        out->at[i][2] = m[i][3] + m[i][1];
        out->at[i][3] = m[i][3] - m[i][1];
        out->at[i][4] = m[i][2];
    }
}

/** A world's planes seen from inside an object placed by world. */
__attribute__((target("sse2")))
static void object_planes(const struct planes *restrict view, const float world[4][4], struct planes *restrict out)
{
    const __m128 v0 = _mm_loadu_ps(view->at[0]), v1 = _mm_loadu_ps(view->at[1]),
                 v2 = _mm_loadu_ps(view->at[2]), v3 = _mm_loadu_ps(view->at[3]);
    const __m128 n0 = _mm_load_ss(&view->at[0][4]), n1 = _mm_load_ss(&view->at[1][4]),
                 n2 = _mm_load_ss(&view->at[2][4]), n3 = _mm_load_ss(&view->at[3][4]);
    for (int i = 0; i < 4; i++) {
        const __m128 wr = _mm_loadu_ps(world[i]);
        const __m128 wx = _mm_shuffle_ps(wr, wr, 0x00), wy = _mm_shuffle_ps(wr, wr, 0x55),
                     wz = _mm_shuffle_ps(wr, wr, 0xaa), ww = _mm_shuffle_ps(wr, wr, 0xff);
        __m128 r = _mm_add_ps(_mm_add_ps(_mm_add_ps(_mm_mul_ps(wx, v0), _mm_mul_ps(wy, v1)), _mm_mul_ps(wz, v2)),
                              _mm_mul_ps(ww, v3));
        _mm_storeu_ps(out->at[i], r);
        __m128 nr = _mm_add_ss(_mm_add_ss(_mm_add_ss(_mm_mul_ss(wx, n0), _mm_mul_ss(wy, n1)), _mm_mul_ss(wz, n2)),
                               _mm_mul_ss(ww, n3));
        _mm_store_ss(&out->at[i][4], nr);
    }
}

/** The planes the whole box lies clearly beyond, a bit each: past one by over a unit and a ten-thousandth of the terms
    that cancel. A number that is not finite sets no bit. */
__attribute__((target("sse2")))
static unsigned planes_beyond(const struct planes *planes, const struct extent *box)
{
    const float (*n)[PLANE_LANES] = planes->at;
    const __m128 abs_mask = _mm_castsi128_ps(_mm_set1_epi32(0x7fffffff));
    const __m128 neg_one = _mm_castsi128_ps(_mm_set1_epi32((int)0xbf800000u));
    const __m128 eps = _mm_castsi128_ps(_mm_set1_epi32(0x38d1b717));
    const __m128 cx = _mm_shuffle_ps(_mm_load_ss(&box->centre[0]), _mm_load_ss(&box->centre[0]), 0);
    const __m128 cy = _mm_shuffle_ps(_mm_load_ss(&box->centre[1]), _mm_load_ss(&box->centre[1]), 0);
    const __m128 cz = _mm_shuffle_ps(_mm_load_ss(&box->centre[2]), _mm_load_ss(&box->centre[2]), 0);
    const __m128 hx = _mm_shuffle_ps(_mm_load_ss(&box->half[0]), _mm_load_ss(&box->half[0]), 0);
    const __m128 hy = _mm_shuffle_ps(_mm_load_ss(&box->half[1]), _mm_load_ss(&box->half[1]), 0);
    const __m128 hz = _mm_shuffle_ps(_mm_load_ss(&box->half[2]), _mm_load_ss(&box->half[2]), 0);

    const __m128 nx = _mm_loadu_ps(n[0]), ny = _mm_loadu_ps(n[1]), nz = _mm_loadu_ps(n[2]), nw = _mm_loadu_ps(n[3]);
    const __m128 tx = _mm_mul_ps(nx, cx), ty = _mm_mul_ps(ny, cy), tz = _mm_mul_ps(nz, cz);
    const __m128 nearest = _mm_add_ps(
        _mm_add_ps(_mm_add_ps(_mm_add_ps(_mm_add_ps(_mm_add_ps(tx, ty), tz), nw),
                              _mm_mul_ps(_mm_and_ps(nx, abs_mask), hx)),
                   _mm_mul_ps(_mm_and_ps(ny, abs_mask), hy)),
        _mm_mul_ps(_mm_and_ps(nz, abs_mask), hz));
    const __m128 mag = _mm_add_ps(_mm_add_ps(_mm_add_ps(_mm_and_ps(tx, abs_mask), _mm_and_ps(ty, abs_mask)),
                                             _mm_and_ps(tz, abs_mask)),
                                  _mm_and_ps(nw, abs_mask));
    const __m128 slack = _mm_sub_ps(neg_one, _mm_mul_ps(eps, mag));
    unsigned beyond = (unsigned)_mm_movemask_ps(_mm_cmplt_ps(nearest, slack));

    const __m128 mnx = _mm_load_ss(&n[0][4]), mny = _mm_load_ss(&n[1][4]),
                 mnz = _mm_load_ss(&n[2][4]), mnw = _mm_load_ss(&n[3][4]);
    const __m128 ntx = _mm_mul_ss(mnx, cx), nty = _mm_mul_ss(mny, cy), ntz = _mm_mul_ss(mnz, cz);
    const __m128 near_n = _mm_add_ss(
        _mm_add_ss(_mm_add_ss(_mm_add_ss(_mm_add_ss(_mm_add_ss(ntx, nty), ntz), mnw),
                              _mm_mul_ss(_mm_and_ps(mnx, abs_mask), hx)),
                   _mm_mul_ss(_mm_and_ps(mny, abs_mask), hy)),
        _mm_mul_ss(_mm_and_ps(mnz, abs_mask), hz));
    const __m128 near_m = _mm_add_ss(_mm_add_ss(_mm_add_ss(_mm_and_ps(ntx, abs_mask), _mm_and_ps(nty, abs_mask)),
                                                _mm_and_ps(ntz, abs_mask)),
                                     _mm_and_ps(mnw, abs_mask));
    const __m128 near_s = _mm_sub_ss(neg_one, _mm_mul_ss(eps, near_m));
    return beyond | ((unsigned)(_mm_movemask_ps(_mm_cmplt_ss(near_n, near_s)) & 1) << 4);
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
