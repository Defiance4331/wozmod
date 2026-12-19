/* Both graphics rows count down from 2 to 0 in the save. Only Custom quality
   can step past 0. Leave presets, split screen and the save format alone. */
enum crowd_step { CROWD_STOCK, CROWD_FULL, CROWD_ALL, CROWD_WRAP_IN, CROWD_WRAP_OUT };

/* English runs from 2 to 0 and stops at the ends. Japanese runs from
   0 to 2 and wraps. Insert the new value between 2 and 0 on that cycle,
   leaving the game to update its cached value whenever the byte changes. */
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

/* A rank row has a sort key, actor index and two more words used by the game.
   Only ordinary foot soldiers use the general model allocator. Players,
   riders, linked actors and special models have their own acquisition rules. */
#define CROWD_ACTORS 255
struct crowd_row {
    unsigned key, actor, data[2];
};

static int crowd_infantry(const unsigned char *c)
{
    unsigned kind = *(const unsigned *)(c + 0xEA0);
    return kind >= 103 && kind < 146 && c[0xEEE] >= 2 && *(const unsigned short *)(c + 0xF24) < 222 &&
           (c[0x17E8] & 2) && !(c[0x17EF] & 1) && !*(const unsigned *)(c + 0x1940) && !*(const unsigned *)(c + 0x1948);
}
