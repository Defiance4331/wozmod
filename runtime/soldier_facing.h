/** A man another could fight: where he stands, in world x and z, and his place in the formation, 0 for the leader. */
struct foe {
    float x, z;
    u8 slot;
    const u8 *unit;
    unsigned identity;
};
/** The one of foes, a leader first, that a man of slot who stands at x, z fights (0x44B730): the leader for one who
    seeks him, else the man of the paired slot, else the nearest, where a man of a slot above 3 passes over the leader.
    NULL when there is none. */
static const struct foe *chosen_foe(const struct foe *foes, unsigned n, unsigned slot, int seeks_leader, float x,
                                    float z)
{
    unsigned pair = slot & 1 ? slot + 1 : slot - 1;
    float nearest = 125000.f * 125000.f;
    const struct foe *found = NULL;
    if (n && seeks_leader && !foes->slot)
        return foes;
    for (unsigned i = 0; i < n; i++) {
        const struct foe *foe = foes + i;
        if (slot && foe->slot == pair)
            return foe;
        float dx = x - foe->x, dz = z - foe->z, away = dx * dx + dz * dz;
        if (away < nearest && (foe->slot || slot <= 3))
            nearest = away, found = foe;
    }
    return found;
}
