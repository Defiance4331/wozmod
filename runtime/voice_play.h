#ifndef WOZMOD_VOICE_PLAY_H
#define WOZMOD_VOICE_PLAY_H

/* The game's voice manager ([0xE00404]) has two clip buffers. Its play starts only a loaded one (0x5D7BF0), and a
   load for a buffer that still plays waits until it is quiet (0x5D8590). A line start plays one buffer and loads the
   next line into the other, but does nothing while the archive reader is busy (0x513720). */
#define VOICE_SIZE(m, slot) (*(volatile unsigned int *)((m) + 0xC + 0x40 * (slot) + 4))
#define VOICE_ID(m, slot) (*(volatile unsigned int *)((m) + 0xC + 0x40 * (slot) + 0x10))
#define VOICE_FLAGS(m, slot) (*(volatile unsigned int *)((m) + 0xC + 0x40 * (slot) + 0x1C))
#define VOICE_WAITING(m) (*(volatile unsigned int *)((m) + 0xB0))
#define VOICE_WAITING_ID(m) (*(volatile unsigned int *)((m) + 0xB4))
#define VOICE_LOADED 0x8u
#define VOICE_STARTED 0x4u
#define VOICE_NONE 2u

/** A line start: the line to play and the line to load next, each at or above the voice mode's end marker for none,
    and the voice frame it first waited at. */
struct voice_start {
    unsigned int play, next, since;
};

/** What waits: a play whose clip is not loaded (slot, its id and arguments), a load held back from this frame
    (held), and line starts, oldest first (at most one kept for its load, then the newest). slot and held are
    VOICE_NONE for none, and must start so. */
struct voice_play {
    unsigned int slot, id, arg[3];
    unsigned int held, held_id;
    struct voice_start wait[2];
    unsigned int waits, frame;
};

/** The stock routines, and the runtime log. idle: whether the archive reader is free (0x5D0D20). start: 0, with
    nothing done, while it is busy (0x513720). */
struct voice_stock {
    int (*idle)(void);
    int (*start)(unsigned int play, unsigned int next);
    void (*note)(const char *what, const struct voice_start *s, unsigned int frames);
};

/** Call in place of the game's line start (0x513720), and tell the game it started: it starts, or waits for the
    reader. end is the voice mode's end marker. */
static inline void voice_start(struct voice_play *v, unsigned int play, unsigned int next, unsigned int end,
                               const struct voice_stock *stock)
{
    if (!v->waits) {
        if (stock->start(play, next))
            return;
    } else {
        const struct voice_start *last = &v->wait[v->waits - 1];
        if (last->play < end)
            stock->note("voice start dropped for a newer one while waiting for the archive reader,", last,
                        v->frame - last->since);
        v->wait[0].play = end, v->wait[0].next = last->next, v->wait[0].since = last->since, v->waits = 1;
    }
    v->wait[v->waits].play = play, v->wait[v->waits].next = next, v->wait[v->waits].since = v->frame;
    v->waits++;
}

#define VOICE_NO_ID 0xFFFFFFFFu
/** Fills ids with the voice id whose play waits on each buffer, or VOICE_NO_ID. current is the buffer the next start
    plays ([0xC0E594]), base the id of line 0, and end the voice mode's end marker. */
static inline void voice_waits(const struct voice_play *v, unsigned int current, unsigned int base, unsigned int end,
                               unsigned int ids[2])
{
    unsigned int i;
    ids[0] = ids[1] = VOICE_NO_ID;
    if (v->slot != VOICE_NONE)
        ids[v->slot] = v->id;
    for (i = 0; i < v->waits; i++)
        if (v->wait[i].play < end)
            ids[(current ^ i) & 1] = base + v->wait[i].play;
}

/** Call at play on slot. A load keeps the started bit of the clip it replaced (0x5D8160), and the voice frame clears
    the id of a quiet buffer that has it (0x5D8590). This drops the bit, so the new clip keeps its id. */
static inline void voice_fresh(unsigned char *m, unsigned int slot)
{
    if (slot <= 1 && VOICE_FLAGS(m, slot) & VOICE_LOADED)
        VOICE_FLAGS(m, slot) &= ~VOICE_STARTED;
}

/** Call at play on slot, with its three arguments: a play whose clip still waits to be loaded is kept for
    voice_frame. */
static inline void voice_keep(struct voice_play *kept, unsigned char *m, unsigned int slot, const unsigned int *arg)
{
    if (slot <= 1 && !(VOICE_FLAGS(m, slot) & VOICE_LOADED) && (VOICE_WAITING(m) == slot || kept->held == slot)) {
        kept->slot = slot, kept->id = VOICE_WAITING(m) == slot ? VOICE_WAITING_ID(m) : kept->held_id;
        kept->arg[0] = arg[0], kept->arg[1] = arg[1], kept->arg[2] = arg[2];
    }
}

/** Call as a voice frame starts. Returns 1 when the caller must make the kept play now, and then set slot to
    VOICE_NONE. */
static inline int voice_frame(struct voice_play *kept, unsigned char *m, const struct voice_stock *stock)
{
    int due = 0;
    kept->frame++;
    if (kept->waits && stock->start(kept->wait[0].play, kept->wait[0].next)) {
        stock->note("voice start made once the archive reader was free, after", &kept->wait[0],
                    kept->frame - kept->wait[0].since);
        kept->wait[0] = kept->wait[1], kept->waits--;
    }
    if (kept->held != VOICE_NONE && VOICE_WAITING(m) == VOICE_NONE)
        VOICE_WAITING(m) = kept->held, VOICE_WAITING_ID(m) = kept->held_id;
    kept->held = VOICE_NONE;
    if (kept->slot != VOICE_NONE && VOICE_WAITING(m) != kept->slot) {
        due = VOICE_FLAGS(m, kept->slot) & VOICE_LOADED && VOICE_ID(m, kept->slot) == kept->id;
        if (!due)
            kept->slot = VOICE_NONE;
    }
    if (VOICE_WAITING(m) != VOICE_NONE && !stock->idle()) {
        kept->held = VOICE_WAITING(m), kept->held_id = VOICE_WAITING_ID(m);
        VOICE_WAITING(m) = VOICE_NONE;
    }
    return due;
}

/** Call at the voice stop (0x5D82A0): drops what waits to play. A waiting load stays, as in stock. */
static inline void voice_stop(struct voice_play *kept, unsigned int end, const struct voice_stock *stock)
{
    unsigned int i;
    for (i = 0; i < kept->waits; i++)
        if (kept->wait[i].play < end)
            stock->note("voice start dropped as the voice stopped while it waited for the archive reader,",
                        &kept->wait[i], kept->frame - kept->wait[i].since);
    kept->waits = 0;
    kept->slot = VOICE_NONE;
}

#endif
