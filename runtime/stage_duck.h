#ifndef WOZMOD_STAGE_DUCK_H
#define WOZMOD_STAGE_DUCK_H

/** The depths for stage_duck_gain, in 1/65536: 11/15 for music, and 12/15 less 4 dB for effects. */
#define STAGE_DUCK_MUSIC 48060u
#define STAGE_DUCK_EFFECTS 33080u

/** Whether a spoken window holds a duck. RELEASED: let go this tick with no restore, and no line has taken over yet. */
enum stage_duck_state {
    STAGE_DUCK_NONE,
    STAGE_DUCK_HELD,
    STAGE_DUCK_RELEASED,
};

struct stage_duck {
    unsigned char state;
};

/** Call as a spoken line starts, before its two setter calls (0x4F4FD5). voiced: it has a take to play. */
static inline void stage_duck_line(struct stage_duck *d, int voiced)
{
    d->state = voiced ? STAGE_DUCK_HELD : STAGE_DUCK_NONE;
}

/** The gain for one of the line's two setter calls: gain (at most 0x3FFF), at depth when the line is voiced. */
static inline unsigned stage_duck_gain(const struct stage_duck *d, unsigned gain, unsigned depth)
{
    return d->state == STAGE_DUCK_HELD ? (gain * depth + 0x8000) >> 16 : gain;
}

/** Call as the window closes (0x4F5108), where stock restores both levels. */
static inline void stage_duck_close(struct stage_duck *d)
{
    d->state = STAGE_DUCK_NONE;
}

/** Call as a window is released with no restore (0x4F5146). spoken: 0 for the notice box. */
static inline void stage_duck_release(struct stage_duck *d, int spoken)
{
    if (spoken && d->state == STAGE_DUCK_HELD)
        d->state = STAGE_DUCK_RELEASED;
}

/** Call when the tick's window commands are done (0x4ED6D0). Returns 1 when the caller must restore both levels. */
static inline int stage_duck_tick_end(struct stage_duck *d)
{
    if (d->state != STAGE_DUCK_RELEASED)
        return 0;
    d->state = STAGE_DUCK_NONE;
    return 1;
}

/** Call at each tick of a decided battle, whose window stock no longer steps (0x4EF4F0). Returns 1 when the caller
    must restore both levels. */
static inline int stage_duck_decided(struct stage_duck *d)
{
    if (d->state == STAGE_DUCK_NONE)
        return 0;
    d->state = STAGE_DUCK_NONE;
    return 1;
}

#endif
