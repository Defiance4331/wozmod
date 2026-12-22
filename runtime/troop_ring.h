#ifndef WOZMOD_TROOP_RING_H
#define WOZMOD_TROOP_RING_H

/** The distance between neighbouring spots and between rings, in world units. */
#define TROOP_SPACING 120
/** No spot lies farther than this past the nearest ring, so a squad beyond it can be despawned to make room. */
#define TROOP_KEEP 3000.0f

/** Where troop j goes, relative to the player: on square rings, the first inner units out in x or z, the larger. */
static inline void troop_spot(unsigned int j, float inner, float *dx, float *dz)
{
    const float spacing = TROOP_SPACING;
    float half = inner, t;
    unsigned int n;
    for (;;) {
        n = (unsigned int)(8 * half / spacing);
        if (j < n)
            break;
        j -= n, half += spacing;
    }
    t = j * (8 * half / n);
    if (t < 2 * half)
        *dx = -half + t, *dz = -half;
    else if (t < 4 * half)
        *dx = half, *dz = -half + (t - 2 * half);
    else if (t < 6 * half)
        *dx = half - (t - 4 * half), *dz = half;
    else
        *dx = -half, *dz = half - (t - 6 * half);
}

/** The next spot from *spot on around the player at me that on_map accepts, into at (x, y, z, with the player's y).
    *spot moves past every spot tried, and *refused counts those on_map refused. Returns 0 when none is left. */
static inline int troop_next_spot(unsigned int *spot, float inner, const float *me, int (*on_map)(const float *at),
                                  float *at, unsigned int *refused)
{
    float dx, dz;
    for (;;) {
        troop_spot(*spot, inner, &dx, &dz);
        if ((dx < 0 ? -dx : dx) >= inner + TROOP_KEEP || (dz < 0 ? -dz : dz) >= inner + TROOP_KEEP)
            return 0;
        ++*spot;
        at[0] = me[0] + dx, at[1] = me[1], at[2] = me[2] + dz;
        if (on_map(at))
            return 1;
        ++*refused;
    }
}

#endif
