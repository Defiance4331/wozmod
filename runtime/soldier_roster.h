/** Whether member j is cast from the officer's record. Once the officer is lost, 0x440850 casts slot 0 from the troop
    record. */
static int officer_slot(const u8 *s, unsigned j)
{
    return !j && *(const short *)(s + 0x4e) >= 1;
}
/** Whether the spawn asks for a horse: for cavalry (0x440721), and for an officer on squad flag 0x80000 (0x44074B). */
static int requests_mount(const u8 *s, unsigned j, unsigned record_flags, unsigned battle_flags)
{
    return (record_flags & 4) ||
           (officer_slot(s, j) && (*(const unsigned *)(s + 0x80) & 0x80000) && !(battle_flags & 4));
}

/** The member behind a live unit. member keeps its number when a turn swaps the formation slot (unit+0x7F). identity
    tells soldiers apart, as unit, squad and member are all reused after a loss. */
struct binding {
    unsigned squad, member, identity;
};
enum { NO_MEMBER = 13 };
static struct binding bindings[222];
static unsigned last_identity;
static unsigned new_identity(void)
{
    if (!++last_identity)
        ++last_identity;
    return last_identity;
}

enum { MAN = 1, HORSE = 2 };
/** The opacity (128 is full) of a body that takes over from the extra pass: full until the game's fade is through.
    entering holds the bodies still in their fade, since the game fades a man and his horse apart (0x46A9D0). */
static unsigned entering_alpha(unsigned *entering, unsigned body, unsigned alpha)
{
    if (alpha == 128)
        *entering &= ~body;
    return *entering & body ? 128 : alpha;
}

static unsigned bound_member(unsigned unit, unsigned squad)
{
    if (unit >= 222 || !squad || bindings[unit].squad != squad)
        return NO_MEMBER;
    return bindings[unit].member;
}

/** Whether the game would drop the route (0x44C080): the goal changed and lies over 1000 from the route's
    destination. */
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
