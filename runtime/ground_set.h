#ifndef WOZMOD_GROUND_SET_H
#define WOZMOD_GROUND_SET_H

#include <string.h>

#define GROUND_SIDE 96

/** What the tiles of one ring set were built from, and what the scene needs of them again. While valid, the set's
    vertex buffers hold those tiles and its commands are sorted. */
struct ground_set {
    struct ground_key {
        unsigned rect, skipped, light;
        float tints[10][4];
        unsigned grid[GROUND_SIDE][4];
        unsigned char mask[0x1e90];
    } key;
    int valid;
    unsigned count[6];
    float box[8];
};

/** Whether the set already holds the tiles of now. alone: nothing else, like water, has written to its open rings. */
static inline int ground_holds(const struct ground_set *set, const struct ground_key *now, int alone)
{
    return alone && set->valid && !memcmp(now, &set->key, sizeof *now);
}

/** Same check without copying 9.5 KB into a temporary ground_key first. */
static inline int ground_matches(const struct ground_set *set, unsigned rect, unsigned skipped, unsigned light,
                          const void *tints, const void *grid, const void *mask, int alone)
{
    return alone && set->valid && set->key.rect == rect && set->key.skipped == skipped && set->key.light == light
           && !memcmp(tints, set->key.tints, sizeof set->key.tints)
           && !memcmp(grid, set->key.grid, sizeof set->key.grid)
           && !memcmp(mask, set->key.mask, sizeof set->key.mask);
}
#endif
