#ifndef WOZMOD_GROUND_BATCH_H
#define WOZMOD_GROUND_BATCH_H

/** One draw command of the game's ground ring, for a tile's four-vertex strip. */
struct ground_command {
    unsigned texture, reserved, type;
    unsigned short first, count;
};

/** Writes six indices a command into out: the two triangles of each strip, in the strip's order and winding. Returns 0
    when a command is no four-vertex strip or its vertices do not fit 16 bits. */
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

/** How many of the n (at least 1) commands from the first share its texture. Their vertices are low up to, not
    including, high. */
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
