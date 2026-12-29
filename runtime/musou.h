#ifndef WOZMOD_MUSOU_H
#define WOZMOD_MUSOU_H

/** A private clip for one set of worn attachments. A part is the weapon model's id | its socket << 16, and the parts
    stand in the order the game binds them. */
struct grip_fit {
    unsigned short clip, count;
    unsigned int parts[4];
};
struct grip_officer {
    unsigned short key, action, count, follow, stride;
    struct grip_fit fits[4];
};
static const struct grip_officer grip_roster[96] = { MUSOU_INDEX };

static int grip_entry(unsigned int key)
{
    for (unsigned int i = 0; i < 96; i++)
        if (key && grip_roster[i].key == key)
            return 1;
    return 0;
}

/** The clip to play for action with the attachments in parts (four records of 192 bytes), or 0 for the stock clip. Play
    it for this actor only: other actors share the action table. */
static unsigned int grip_clip(const struct grip_officer *officer, unsigned int action,
                              const unsigned char *parts, int closeup)
{
    unsigned int worn[4], n = 0;
    int follow = closeup && officer->follow && action == officer->follow;
    if (!officer->key || (action != officer->action && !follow))
        return 0;
    for (unsigned int i = 0; i < 4; i++, parts += 192)
        if (*(const unsigned int *)parts)
            worn[n++] = *(const unsigned short *)(parts + 4) | (unsigned int)parts[9] << 16;
    if (!n)
        return 0;
    for (unsigned int t = 0; t < 4; t++) {
        const struct grip_fit *fit = officer->fits + t;
        unsigned int j = 0;
        if (fit->count != n)
            continue;
        while (j < n && fit->parts[j] == worn[j])
            j++;
        if (j == n)
            return fit->clip + (follow ? officer->stride : 0);
    }
    return 0;
}
#endif
