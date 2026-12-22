#ifndef WOZMOD_SE_CUTOFF_H
#define WOZMOD_SE_CUTOFF_H

/* The stock poll, once a game tick, frees the first of 240 sound slots that no longer plays and returns what the free
   returns, or 1 (0x5D5E30). A slot is 0x14 bytes from +0x1E0C: handle, bank, group, index, channel (0x5D5580). */
#define SE_SLOTS 240u
#define SE_MAP_AT 0x801AA4u
#define SE_SLOT(m, i) ((const unsigned int *)((m) + 0x1E0C + 0x14 * (i)))
#define SE_CUT_BANK 10u
#define SE_CUT_INDEX 20u
#define SE_CUT_MAP 115u
#define SE_CUT_POLLS 180u

/** Per sound slot, the polls that found the falling-rock sound playing on its map, and the slot as its last playing
    poll saw it. Zero it to start. */
struct se_cutoff {
    unsigned short polls[SE_SLOTS];
    unsigned int seen[SE_SLOTS][5];
};

/** The stock routines the poll calls, each given the manager: whether a handle plays (0x670730), the stop by a slot's
    ids (0x5D5D80), and the free of slot i (0x5D5DC0). */
struct se_stock {
    int (*playing)(unsigned char *m, unsigned int handle);
    void (*stop)(unsigned char *m, const unsigned int *slot);
    unsigned int (*release)(unsigned char *m, unsigned int i);
};

/** Call for each poll that finds slot i playing. Returns 1 when its sound must be stopped now. A slot that holds
    another sound than at its last playing poll counts from zero. */
static inline int se_cutoff_due(struct se_cutoff *c, unsigned int i, const unsigned int *slot, unsigned int map)
{
    unsigned int k, same = 1;
    for (k = 0; k < 5; k++)
        same &= c->seen[i][k] == slot[k], c->seen[i][k] = slot[k];
    if (!same)
        c->polls[i] = 0;
    if (slot[3] != SE_CUT_INDEX || slot[1] != SE_CUT_BANK || map != SE_CUT_MAP)
        return 0;
    return ++c->polls[i] >= SE_CUT_POLLS;
}

/** Takes the place of the stock poll (0x5D5E30), with version 1.01's stop of a falling-rock sound that can loop to the
    end of the battle. *cut gets the slot whose sound it stopped, or SE_SLOTS. */
static inline unsigned int se_poll(struct se_cutoff *c, unsigned char *m, unsigned int map, const struct se_stock *s,
                                   unsigned int *cut)
{
    unsigned int i;
    const unsigned int *slot;
    *cut = SE_SLOTS;
    for (i = 0; i < SE_SLOTS; i++) {
        slot = SE_SLOT(m, i);
        if (!slot[0])
            continue;
        if (s->playing(m, slot[0])) {
            if (!se_cutoff_due(c, i, slot, map))
                continue;
            s->stop(m, slot);
            *cut = i;
        }
        c->polls[i] = 0;
        return s->release(m, i);
    }
    return 1;
}

#endif
