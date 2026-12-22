#ifndef WOZMOD_PAD_OWNER_H
#define WOZMOD_PAD_OWNER_H

#include "pad_map.h"

/** The actions a removal took off a player's pad (bit n of mask: action n), and the index that pad had. */
/* The stock constructors leave a binding's direction and button index unset (0x5E42A0, 0x5E42D0), so on a binding
   with no pad (device 10) they are residue: only this mask can tell that a pad's removal parked it. */
struct pad_park {
    unsigned int mask;
    unsigned int pad;
};

/** Updates one player's map and joy as the pad at index leaves the game's vector. Its bindings become device 10 and
    go into park, a joy on it becomes 10, and later pads move down one. Returns 1 when joy was that pad. */
static inline int pad_index_removed(unsigned char *map, unsigned int *joy, unsigned int index, struct pad_park *park)
{
    unsigned int i, device, gone, first;
    if (index >= 8)
        return 0;
    gone = *joy == index;
    first = !park->mask;
    for (i = 0; i < PAD_MAP_ACTIONS; i++) {
        device = PAD_MAP_DEVICE(map, i);
        if (device == index)
            PAD_MAP_DEVICE(map, i) = 10, park->mask |= 1u << i;
        else if (device > index && device < 8)
            PAD_MAP_DEVICE(map, i) = device - 1;
    }
    if (park->mask && (gone || first))
        park->pad = index;
    if (*joy == index)
        *joy = 10;
    else if (*joy > index && *joy < 8)
        *joy -= 1;
    return gone;
}

/** Points every binding on pad from at pad to. Returns how many moved. */
static inline unsigned int pad_bindings_move(unsigned char *map, unsigned int from, unsigned int to)
{
    unsigned int i, moved = 0;
    if (from >= 8 || to >= 8 || from == to)
        return 0;
    for (i = 0; i < PAD_MAP_ACTIONS; i++)
        if (PAD_MAP_DEVICE(map, i) == from)
            PAD_MAP_DEVICE(map, i) = to, moved++;
    return moved;
}

/** Puts the parked actions that are still on no pad on pad to, and empties park. Returns how many went back. */
static inline unsigned int pad_parked_back(unsigned char *map, struct pad_park *park, unsigned int to)
{
    unsigned int i, back = 0;
    if (to >= 8)
        return 0;
    for (i = 0; i < PAD_MAP_ACTIONS; i++)
        if ((park->mask >> i & 1) && PAD_MAP_DEVICE(map, i) == 10)
            PAD_MAP_DEVICE(map, i) = to, back++;
    park->mask = 0, park->pad = 0;
    return back;
}

static inline int pad_map_on(const unsigned char *map, unsigned int joy)
{
    unsigned int i;
    if (joy >= 8)
        return 0;
    for (i = 0; i < PAD_MAP_ACTIONS; i++)
        if (PAD_MAP_DEVICE(map, i) == joy)
            return 1;
    return 0;
}

/** What a poll decided for one player: their joy now, how many bindings moved or came back to it, and whether the
    caller must ask the game for its default bindings. */
struct pad_claim {
    unsigned int joy;
    unsigned int moved;
    unsigned int restored;
    int defaults;
};

/** Gives the pad a poll read (acting) to a player whose own joy is no longer live (own_live 0). other is the other
    player's joy, or 10: that pad is never taken. */
static inline struct pad_claim pad_claim(unsigned char *map, unsigned int joy, unsigned int other,
                                         unsigned int acting, int own_live, struct pad_park *park)
{
    struct pad_claim c;
    c.joy = joy;
    c.moved = 0;
    c.restored = 0;
    c.defaults = 0;
    if (own_live || acting >= 8 || acting == other)
        return c;
    if (joy < 8 && joy != acting)
        c.moved = pad_bindings_move(map, joy, acting);
    if (!c.moved)
        c.restored = pad_parked_back(map, park, acting);
    c.defaults = !c.moved && !c.restored && !pad_map_on(map, acting);
    c.joy = acting;
    return c;
}

/** What pad_file_begin changed, for pad_file_end to put back. The game's map writer (0x5E2290) saves maps and joys
    as they are in memory, so call begin just before it, which puts parked bindings on their old pad, and end just
    after. */
struct pad_undo {
    int active;
    unsigned int joy[2];
    unsigned int changed[2];
};

static inline int pad_parked_now(const struct pad_park *park, unsigned int joy)
{
    return joy == 10 && park->mask && park->pad < 8;
}

/** The joy to save for player p: the pad a parked player had, or the lowest other index when the other player's file
    holds that one. */
static inline unsigned int pad_file_joy(const struct pad_park park[2], const unsigned int joy[2], unsigned int p)
{
    int mine_parked = pad_parked_now(&park[p], joy[p]), theirs_parked = pad_parked_now(&park[p ^ 1], joy[p ^ 1]);
    unsigned int mine = mine_parked ? park[p].pad : joy[p];
    unsigned int theirs = theirs_parked ? park[p ^ 1].pad : joy[p ^ 1];
    if (mine_parked && mine == theirs && (!theirs_parked || p == 1))
        for (mine = 0; mine == theirs; mine++)
            ;
    return mine;
}

static inline void pad_file_begin(unsigned char *const maps[2], unsigned int joy[2], const struct pad_park park[2],
                                  struct pad_undo *undo)
{
    unsigned int p, i, file[2];
    undo->active = 1;
    undo->changed[0] = undo->changed[1] = 0;
    for (p = 0; p < 2; p++)
        undo->joy[p] = joy[p], file[p] = pad_file_joy(park, joy, p);
    for (p = 0; p < 2; p++) {
        if (!maps[p] || !pad_parked_now(&park[p], joy[p]))
            continue;
        for (i = 0; i < PAD_MAP_ACTIONS; i++)
            if ((park[p].mask >> i & 1) && PAD_MAP_DEVICE(maps[p], i) == 10)
                PAD_MAP_DEVICE(maps[p], i) = file[p], undo->changed[p] |= 1u << i;
    }
    joy[0] = file[0], joy[1] = file[1];
}

static inline void pad_file_end(unsigned char *const maps[2], unsigned int joy[2], struct pad_undo *undo)
{
    unsigned int p, i;
    if (!undo->active)
        return;
    undo->active = 0;
    for (p = 0; p < 2; p++) {
        for (i = 0; i < PAD_MAP_ACTIONS; i++)
            if (maps[p] && (undo->changed[p] >> i & 1))
                PAD_MAP_DEVICE(maps[p], i) = 10;
        joy[p] = undo->joy[p];
    }
}

#endif
