/** What a press on a graphics row does. level is the saved byte, 2 (least) to 0 (Full), all whether the row stands past
    Full, wraps whether it cycles, as the Japanese row does. Only Custom quality (3) goes past Full. CROWD_STOCK leaves
    the press to the game, and on a wrap the game still changes the byte. */
enum crowd_step { CROWD_STOCK, CROWD_FULL, CROWD_ALL, CROWD_WRAP_IN, CROWD_WRAP_OUT };

static enum crowd_step crowd_step(unsigned quality, unsigned level, int all, int increase, int wraps)
{
    if (quality != 3)
        return CROWD_STOCK;
    if (wraps && level == 2 && increase)
        return CROWD_WRAP_IN;
    if (level || (increase && !all))
        return CROWD_STOCK;
    if (wraps && all && !increase)
        return CROWD_WRAP_OUT;
    return increase ? CROWD_FULL : CROWD_ALL;
}

static int crowd_selected(unsigned quality, unsigned level, int all, unsigned battle_flags)
{
    return quality == 3 && !level && all && !(battle_flags & 2);
}

#define CROWD_ACTORS 255
#define CROWD_CHR_BASE 0x9DE420u
#define CROWD_CHR_SIZE 0x2200u
struct crowd_row {
    unsigned key, actor, data[2];
};

/** The index (0 to 254) of the character record at victim, or CROWD_ACTORS for any other pointer. */
static unsigned hit_slot(unsigned victim)
{
    unsigned d = victim - CROWD_CHR_BASE;
    return d < CROWD_ACTORS * CROWD_CHR_SIZE && d % CROWD_CHR_SIZE == 0 ? d / CROWD_CHR_SIZE : CROWD_ACTORS;
}

/** Whether c is an ordinary foot soldier, the only kind the crowd pass may give a model. Players and models 0x93 to
    0x9D have allocators of their own (0x46A9D0), and a rider or a linked actor belongs to another record. */
static int crowd_infantry(const unsigned char *c)
{
    unsigned kind = *(const unsigned *)(c + 0xEA0);
    return kind >= 103 && kind < 146 && c[0xEEE] >= 2 && *(const unsigned short *)(c + 0xF24) < 222 &&
           (c[0x17E8] & 2) && !(c[0x17EF] & 1) && !*(const unsigned *)(c + 0x1940) && !*(const unsigned *)(c + 0x1948);
}
