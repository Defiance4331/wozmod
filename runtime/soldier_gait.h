/** What a horse and its rider play, by the motion numbers of their sets. turn is the most the horse turns in a 60 Hz
    period. change is the horse's change of gait: it holds the frame, but the game does not blend a horse (0x41D050).
    drawn: the seat is a blow of a drawn fight, which no real rider may go on with. */
struct ride {
    u16 gait, seat;
    float gait_frame, seat_frame, turn;
    struct pose_blend change;
    u8 drawn;
};
enum { GAIT_START = 3, GAIT_STOP = 8, ANY_IDLE = 0xffff, SEAT_IDLE = 0x57 };

/** The rider's motion on a horse in this gait (0x419700), or 0 where the gait does not decide it. */
static unsigned seat_for(unsigned gait)
{
    switch (gait) {
    case 0 ... 2:
    case 8:
    case 0x14:
    case 0x18 ... 0x1b:
        return SEAT_IDLE;
    case 3 ... 7:
    case 0xf ... 0x13:
    case 0x1c ... 0x1d:
    case 0x98 ... 0x9a:
        return 0x58;
    case 9:
    case 0xe:
    case 0x97:
        return 0x5c;
    case 10 ... 13:
        return 0x5a;
    case 0x15:
        return 0x59;
    case 0x16:
        return 0x5e;
    case 0x17:
        return 0x5f;
    }
    return 0;
}

/** What the horse does next when its rider wants to go (sector: the direction bits of 0x403D90) or, at 0, to stand, as
    0x419D10 picks it. */
static unsigned next_gait(unsigned gait, u32 sector)
{
    switch (gait) {
    case 0 ... 2:
        return sector & 0x4000000    ? GAIT_START
               : sector & 0x8000000  ? 4
               : sector & 0x10000000 ? 5
               : sector & 0x20000000 ? 6
                                     : gait;
    case 3 ... 6:
        return sector ? gait : ANY_IDLE;
    case 7:
    case 0x13:
    case 0x1c:
        return sector ? gait : GAIT_STOP;
    case 10 ... 13:
    case 0x15:
        return ANY_IDLE;
    }
    return gait;
}

/** Whether a clip has played past its last frame (0x40D3A0). */
static int ended(float frame, float last)
{
    return (float)(int)(frame + 1 / 1024.f) > last;
}

/** One step of the rider's motion, before the horse's (0x506BC0 steps riders first). set is his motion set, and blend
    the change he is in. */
static void step_seat(struct ride *r, struct pose_blend *blend, unsigned set)
{
    const u8 *entry = pe_entry_of(set, r->seat);
    unsigned wanted = seat_for(r->gait);
    if (!entry)
        return;
    if (wanted && wanted != r->seat && !RP(entry, 0x18) && !(RWORD(entry, 0x1c) & 0x800) && r->seat != 0x5d) {
        start_blend(blend, set, r->seat, r->seat_frame, wanted, 0);
        r->seat = wanted, r->seat_frame = 0;
        return;
    }
    if (step_blend(blend, 1))
        return;
    float last = pe_last_frame(set, r->seat);
    int after = *(const short *)(entry + 4);
    const u8 *follows = after < 0 ? NULL : pe_entry_of(set, after);
    r->seat_frame++;
    if (!ended(r->seat_frame, last))
        return;
    if (!follows)
        r->seat_frame = last < 0 ? 0 : last;
    else if (after == r->seat)
        r->seat_frame = last >= 1 ? r->seat_frame - (last + 1) : 0;
    else {
        start_blend(blend, set, r->seat, last, after, 0);
        r->seat_frame = 0, r->seat = after;
        r->drawn = r->drawn && RP(follows, 0x18);
    }
}
