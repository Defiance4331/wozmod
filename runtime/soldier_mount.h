/** The game rolls the idle motions, but a horse off the field must not touch its random sequence. This is the same
    sequence on a seed of its own (0x40D5EF, 0x41A197). */
static u32 idle_roll;
static u32 roll(void)
{
    idle_roll = idle_roll * 0x41c64e6d + 0x3039;
    return idle_roll >> 16;
}

static void turn_member(struct walk_scratch *scratch, struct kept_member *m, float goal, float rate, float dt,
                        int fixed);
static void displace_member(struct kept_member *m, float dt, float pace, float mvx, float mvz);

/** Finds the posed body again after the horse turned or its frame changed. A leader is carried by his body, so his root
    gives way instead. */
static void pose_horse(struct walk_scratch *scratch, struct kept_member *m, int carried)
{
    float root[4] = {m->x, m->y, m->z, 1}, angles[4] = {0, m->yaw, 0, 0}, body[4];
    if (pe_body_point(scratch, HORSE_MODEL, HORSE_SET, m->ride.gait, m->ride.gait_frame, angles, root, body))
        return;
    float x = body[0] - m->x, z = body[2] - m->z;
    if (carried)
        m->x += m->pivot_x - x, m->z += m->pivot_z - z;
    m->pivot_x = x, m->pivot_y = body[1] - m->y, m->pivot_z = z;
}

/** Starts a motion of the horse as 0x4089E0 does: from the posed body, and turned at once where its clip begins turned
    back. */
static void start_gait(struct kept_member *m, unsigned gait, int going, int carried)
{
    const u8 *entry = pe_entry_of(HORSE_SET, gait);
    float yaw = m->yaw;
    if (!entry)
        return;
    if (gait >= 1 && gait <= 4 && going)
        yaw = atan2_x87(m->mvx, m->mvz);
    else if (RWORD(entry, 0x1c) & 0x4000)
        yaw += *(const float *)0x6ce600;
    else if (RWORD(entry, 0x1c) & 0x8000)
        yaw += *(const float *)0x6ce5fc;
    else if (RWORD(entry, 0x1c) & 0x10000)
        yaw += *(const float *)0x6ce564;
    if (yaw > (float)*(const double *)0x6ce440)
        yaw -= (float)*(const double *)0x6ce448;
    else if (yaw <= (float)*(const double *)0x6ce450)
        yaw += (float)*(const double *)0x6ce448;
    if (!carried)
        m->x += m->pivot_x, m->z += m->pivot_z, m->pivot_x = m->pivot_z = 0;
    start_blend(&m->ride.change, HORSE_SET, m->ride.gait, m->ride.gait_frame, gait, 0);
    m->yaw = yaw, m->ride.gait = gait, m->ride.gait_frame = 0;
}

/** Steps a horse and its rider by dt as the game does (0x412280): the horse picks its motion, plays it, turns and
    moves, at its own speed or by pace, whichever is farther. The squad carries a leader, who only turns and
    animates. */
static void step_ride(struct walk_scratch *scratch, struct kept_member *m, unsigned set, float dt, float pace,
                      int carried)
{
    struct ride *r = &m->ride;
    u32 sector = 0;
    step_seat(r, &m->blend, set, dt);
    if (m->input && (!carried || m->marches)) {
        *(float *)(scratch->actor + 0x54) = m->yaw;
        RWORD(scratch->actor, 0xedc) = 0;
        ((void (*)(u8 *, const float *))0x408110)(scratch->actor, (float[]){m->mvx, 0, m->mvz, 0});
        sector = RWORD(scratch->actor, 0xedc) & 0x3c000000;
    }
    unsigned next = next_gait(r->gait, sector);
    if (next != r->gait) {
        start_gait(m, next == ANY_IDLE ? roll() % 3 : next, !!sector, carried);
        pose_horse(scratch, m, carried);
        return;
    }
    const u8 *entry = pe_entry_of(HORSE_SET, r->gait);
    if (!entry)
        return;
    float last = pe_last_frame(HORSE_SET, r->gait);
    if (!step_blend(&r->change, dt))
        r->gait_frame += dt;
    if (ended(r->gait_frame, last)) {
        unsigned after = *(const u16 *)(entry + 4), dice;
        if (after && after == r->gait)
            r->gait_frame = dt > last ? 0 : r->gait_frame - (last + 1);
        else {
            if (!after)
                dice = roll() % 100, after = dice < 50 ? 0 : dice < 75 ? 1 : 2;
            start_gait(m, after, !!sector, carried);
            entry = pe_entry_of(HORSE_SET, r->gait);
        }
    } else if (sector) {
        m->motion_flags = RWORD(entry, 0x1c);
        turn_member(scratch, m, atan2_x87(m->mvx, m->mvz), r->gait <= 4 ? *(const float *)0x6ce72c : r->turn, dt,
                    carried);
    }
    if (sector && !carried && (RWORD(entry, 0x1c) & 0x80))
        displace_member(m, dt, pace, m->mvx, m->mvz);
    pose_horse(scratch, m, carried);
}

/** A horse's turn in a 60 Hz period, in radians, from degrees (0x403D10). */
static float horse_turn(short degrees)
{
    return degrees * (float)*(const double *)0x6ce440 / (float)*(const double *)0x6ce4b0;
}

/** Takes over a horse of the game's and its rider a, with the horse's own place, yaw, speed (0x401DA0) and turn. */
static void take_ride(struct kept_member *m, const u8 *a, const u8 *horse)
{
    const u8 *unit = UNIT(*(const short *)(horse + 0xf24));
    m->x = *(const float *)(horse + 0x40), m->y = *(const float *)(horse + 0x44), m->z = *(const float *)(horse + 0x48);
    m->yaw = *(const float *)(horse + 0x54);
    m->pivot_x = *(const float *)(horse + 0x80), m->pivot_y = *(const float *)(horse + 0x84);
    m->pivot_z = *(const float *)(horse + 0x88);
    m->speed = ((float(__fastcall *)(const u8 *))0x401da0)(unit);
    m->ride = (struct ride){.gait = motion_index(horse),
                            .seat = motion_index(a),
                            .gait_frame = *(const float *)(horse + 0x18d8),
                            .seat_frame = *(const float *)(a + 0x18d8),
                            .turn = horse_turn(*(const short *)(unit + 0x8e)),
                            .change = blend_of(horse)};
}

/** Gives a member without a horse of the game's the one the spawn would: mount is his record's number for it, and the
    horse's own record has its speed and turn (0x43FE13). */
static void seed_ride(struct kept_member *m, unsigned mount)
{
    const u8 *horse = RP(0x9c8fd0, 0) + (mount * 9 + 0x1e33) * 4;
    m->speed = unit_speed(*(const short *)(horse + 0x16) * *(const double *)0x6ce890);
    m->ride = (struct ride){.seat = SEAT_IDLE, .turn = horse_turn(*(const short *)(horse + 0x14))};
}
