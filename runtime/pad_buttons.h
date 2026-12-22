#ifndef WOZMOD_PAD_BUTTONS_H
#define WOZMOD_PAD_BUTTONS_H

enum { PAD_PRESS = 1, PAD_RELEASE = 2 };

/** Fills held, press and release for count buttons from state (bit 7: down), was (the last call's held) and edges
    (the PAD_PRESS and PAD_RELEASE seen since), and clears edges. Returns 0x100 | the last active button, or 0. */
static inline unsigned pad_buttons_sync(float *held, float *press, float *release, const float *was,
                                        const volatile unsigned char *state, unsigned char *edges, unsigned count)
{
    unsigned active = 0;
    for (unsigned i = 0; i < count; i++) {
        int down = state[i] >> 7;
        held[i] = down;
        press[i] = (edges[i] & PAD_PRESS) || (down && !was[i]);
        release[i] = (edges[i] & PAD_RELEASE) || (!down && was[i]);
        edges[i] = 0;
        if (press[i] || down)
            active = 0x100 | i;
    }
    return active;
}

#endif
