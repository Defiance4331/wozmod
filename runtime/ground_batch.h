#ifndef WOZMOD_GROUND_BATCH_H
#define WOZMOD_GROUND_BATCH_H

/* The ground ring holds one four-vertex strip per tile, already sorted by
   texture. Preserve the order and winding of both triangles in every strip. */
struct ground_command {
    unsigned texture, reserved, type;
    unsigned short first, count;
};

static int ground_indices(const struct ground_command *commands, unsigned n, unsigned short *out)
{
    for (unsigned i = 0; i < n; i++, out += 6) {
        unsigned v = commands[i].first;
        if (commands[i].type != 4 || commands[i].count != 4 || v > 65532)
            return 0;
        out[0] = v;
        out[1] = out[3] = v + 1;
        out[2] = out[5] = v + 2;
        out[4] = v + 3;
    }
    return 1;
}

static unsigned ground_run(const struct ground_command *commands, unsigned n, unsigned *low, unsigned *high)
{
    unsigned i;
    *low = *high = commands->first;
    for (i = 1; i < n && commands[i].texture == commands->texture; i++) {
        unsigned v = commands[i].first;
        if (v < *low) *low = v;
        if (v > *high) *high = v;
    }
    *high += 4;
    return i;
}
#endif
