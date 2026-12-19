#ifndef WOZMOD_GROUND_CACHE_H
#define WOZMOD_GROUND_CACHE_H

#include <string.h>

#define GROUND_SIDE 96
#define GROUND_CELLS (GROUND_SIDE * GROUND_SIDE)
#define GROUND_QUAD_BYTES (4 * 36)
#define GROUND_COMMAND_BYTES 16

struct ground_pass {
    unsigned rect, filter, stage, width;
    unsigned lighting[6];
    unsigned char grid[GROUND_SIDE * 16], mask[0x1e90];
};
struct ground_cache {
    struct ground_pass pass;
    int valid;
    unsigned bounds[8], initial[8], count[6], source_size;
    unsigned char geometry[3 * GROUND_CELLS * (GROUND_QUAD_BYTES + GROUND_COMMAND_BYTES)];
    unsigned char source[];
};

/* Never replay a partial layer, even if the next camera sees the same cells. */
static int ground_matches(const struct ground_cache *cache, const struct ground_pass *pass,
                          const void *bounds, const void *source, unsigned size)
{
    return cache->valid && size == cache->source_size
        && !memcmp(pass, &cache->pass, sizeof *pass)
        && !memcmp(bounds, cache->initial, sizeof cache->initial)
        && !memcmp(source, cache->source, size);
}
#endif
