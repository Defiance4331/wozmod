/* One binding for each live unit. A slot changes on a formation turn.
   A member number remains fixed until the live roster is retired. */
struct binding {
    unsigned squad, member, identity;
};
enum { NO_MEMBER = 13 };
static struct binding bindings[222];
/* The same unit, squad and array position can all be reused after a loss.
   Only a surviving member keeps its identity through roster compaction. */
static unsigned last_identity;
static unsigned new_identity(void)
{
    if (!++last_identity)
        ++last_identity;
    return last_identity;
}

static unsigned bound_member(unsigned unit, unsigned squad)
{
    if (unit >= 222 || !squad || bindings[unit].squad != squad)
        return NO_MEMBER;
    return bindings[unit].member;
}

/* 44C080 compares the previous requested goal for a change, then the
   stored route destination for distance. Exactly 1000 is still eligible. */
static int invalidated(const float previous[2], const float goal[2], const float destination[2])
{
    if (previous[0] == goal[0] && previous[1] == goal[1])
        return 0;
    float dx = destination[0] - goal[0], dz = destination[1] - goal[1];
    return dx * dx + dz * dz > 1000.f * 1000.f;
}

static unsigned unit_index(const u8 *u, unsigned i)
{
    return bound_member((unsigned)(u - UNIT(0)) / 0xd0, i);
}
static void release_binding(const u8 *u)
{
    unsigned index = (unsigned)(u - UNIT(0)) / 0xd0;
    if (index < 222)
        bindings[index] = (struct binding){0};
}
