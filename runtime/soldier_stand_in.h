/** Runs the game's own fight rules for a man who has no character of his own. They get stand-ins for him and for his foe,
    each a unit and an actor outside the game's tables, and what they decide for him is kept between steps. What the
    rules share with the battle is borrowed for the time of a call (struct loan). Call it on the main thread, inside a
    batch. */
struct stand_in {
    u8 unit[0xd0] __attribute__((aligned(16)));
    u8 actor[0x2200] __attribute__((aligned(16)));
    u8 horse_unit[0xd0] __attribute__((aligned(16)));
    u8 horse[0x2200] __attribute__((aligned(16)));
};
static struct stand_in self_stand_in, foe_stand_in;
/** What the rules keep of a man from one step to the next. clock is the last step they had him in. loops counts the
    rounds of his run: they let him strike out of it only after three (0x419260). glide and glide_way carry him through a
    jump (+0x18E4, +0x18BC). queued is a rider's next blow, + 1. */
struct fighter {
    unsigned identity, random;
    u16 queued;
    u32 clock, command, loops;
    float way[4], run_frame, glide, glide_way[4];
    u8 unit[0xd0];
};
static struct fighter fighters[SQUADS][13];

#define GAME_RANDOM RWORD(0x140a38c, 0)
/** The root of the character grid, by which the rules count the men in the way (0x42F800). */
#define GRID_ROOT RWORD(0x9d5cdc, 0)
/** The number of the stand-ins among the characters, +0xEEE, and that character's four effects (0x497600). */
enum { STAND_IN = 2, EFFECTS = 4, NOT_FREE = 0x30 };
#define EFFECT_START RWORD(0x140a2b4, 0)
/** The most that a unit's gauge holds, and what it does. */
#define GAUGE(u) RWORD(u, 0x86)
enum { EMPTY_GAUGE = 1 };
#define EFFECT(n) RWORD(0x85df40 + 0x340 * STAND_IN, 0xd0 * (n))
/** What a call borrows from the battle: the random number, the root of the grid, the flags of the man's squad, which a
    rider changes where no horse may go (0x453C80), and the effects: a character whose four are all in use gets no
    more, and none of them is one that the rules would end (0x493480). The rules also set how the next effect starts
    (0x44E8EB), and ask for the Musou gauge of the stand-ins' unit, number 0 (0x42FE50), which is a player's. They run as
    in a tick of the stock game (tr_stock_tick). */
struct loan {
    u32 random, root, squad_flags, effects[EFFECTS], effect_start, gauge;
};
static struct loan borrow(const u8 *s, unsigned random)
{
    struct loan l = {GAME_RANDOM, GRID_ROOT, SQUAD_FLAGS(s), .effect_start = EFFECT_START, .gauge = GAUGE(UNIT(0))};
    GAME_RANDOM = random, GAUGE(UNIT(0)) = EMPTY_GAUGE;
    tr_stock_tick(1);
    for (unsigned n = 0; n < EFFECTS; n++)
        l.effects[n] = EFFECT(n), EFFECT(n) = NOT_FREE;
    return l;
}
/** Gives back what l borrowed, and returns the random number that the rules have come to. */
static unsigned give_back(u8 *s, const struct loan *l)
{
    unsigned random = GAME_RANDOM;
    tr_stock_tick(0);
    EFFECT_START = l->effect_start, GAUGE(UNIT(0)) = l->gauge;
    GAME_RANDOM = l->random, GRID_ROOT = l->root, SQUAD_FLAGS(s) = l->squad_flags;
    for (unsigned n = 0; n < EFFECTS; n++)
        EFFECT(n) = l->effects[n];
    return random;
}

/* The count reads of a character no more than its place, +0x40, and bit 2 of +0x17E8 (0x423AB0). In a row of 64 bytes
   each, the flags of one lie in the row 0x17A8 / 64 after his place. */
struct bystander {
    float at[4];
    u32 unread[6], flags, unread_too[5];
};
enum { CROWD_MOST = 300, FLAGS_AFTER = 0x17a8 / sizeof(struct bystander) };
_Static_assert(0x17a8 % sizeof(struct bystander) == __builtin_offsetof(struct bystander, flags), "row of bystanders");
static struct bystander crowd[CROWD_MOST + FLAGS_AFTER + 1] __attribute__((aligned(16)));
/* A node of the grid (0x42F6B0): its middle, reach and character, and its four quarters, the last of which goes on. */
static struct {
    float x, unread, z, unread_too, reach;
    u32 character, unread_three[2], quarters[4];
} crowd_nodes[CROWD_MOST];

static const struct spread *spread_of(unsigned i)
{
    struct kept *k = kept + i;
    struct spread *p = &k->spread;
    if (p->clock == step.clock)
        return p;
    float low[2] = {k->m[0].x, k->m[0].z}, high[2] = {k->m[0].x, k->m[0].z};
    for (unsigned j = 1; j < k->n; j++) {
        const float at[2] = {k->m[j].x, k->m[j].z};
        for (unsigned d = 0; d < 2; d++)
            low[d] = at[d] < low[d] ? at[d] : low[d], high[d] = at[d] > high[d] ? at[d] : high[d];
    }
    float x = high[0] - low[0], z = high[1] - low[1];
    *p = (struct spread){step.clock, (low[0] + high[0]) / 2, (low[1] + high[1]) / 2, __builtin_sqrtf(x * x + z * z) / 2};
    return p;
}
/** Lists the drawn men who can be in the way from m to a place gap from him, before those of the game's grid. Returns
    the root that has them all. The game asks for the box that lies half the gap to every side of the middle of the way
    (0x423AB0), and no corner of that is farther from m than 1.21 gaps. */
static u32 crowd_root(const struct kept_member *m, float gap)
{
    float far_off = 1.21f * gap, near2 = far_off * far_off;
    unsigned n = 0;
    for (unsigned i = 2; i < SQUADS && n < CROWD_MOST; i++) {
        const struct kept *k = kept + i;
        if (!k->tick || !k->n || step.clock - stepped[i] > 1)
            continue;
        const struct spread *p = spread_of(i);
        float x = p->x - m->x, z = p->z - m->z, reach = far_off + p->reach;
        if (x * x + z * z > reach * reach)
            continue;
        for (unsigned j = 0; j < k->n && n < CROWD_MOST; j++) {
            const struct kept_member *by = k->m + j;
            x = by->x - m->x, z = by->z - m->z;
            if (x * x + z * z > near2 || by == m)
                continue;
            crowd[n].at[0] = by->x, crowd[n].at[1] = by->y, crowd[n].at[2] = by->z;
            crowd_nodes[n].quarters[3] = (u32)(crowd_nodes + n + 1);
            n++;
        }
    }
    if (!n)
        return GRID_ROOT;
    crowd_nodes[n - 1].quarters[3] = GRID_ROOT;
    return (u32)crowd_nodes;
}
static void prepare_stand_ins(void)
{
    if (crowd_nodes[0].character)
        return;
    for (unsigned n = 0; n < sizeof crowd / sizeof *crowd; n++)
        crowd[n].at[3] = 1, crowd[n].flags = 2;
    for (unsigned n = 0; n < CROWD_MOST; n++)
        crowd_nodes[n].reach = 1e9f, crowd_nodes[n].character = (u32)(crowd + n) - 0x40;
    struct stand_in *both[] = {&self_stand_in, &foe_stand_in};
    for (unsigned k = 0; k < 2; k++) {
        u8 *a = both[k]->actor;
        *(u8 **)(both[k]->unit + 0x14) = a;
        *(float *)(a + 0x60) = 1, a[0xeee] = STAND_IN;
        *(float *)(a + 0x4c) = *(float *)(a + 0xcc) = 1;
        *(float *)(a + 0x18f0) = *(float *)(a + 0x1904) = *(float *)(a + 0x1908) = *(float *)(a + 0x1914) = 1;
        *(int *)(a + 0x1934) = -1;
        a[0x1931] = a[0x1932] = 0xff;
        *(short *)(a + 0x1918) = -1;
    }
}
/** The motion that man m is in, with its frame. */
static unsigned motion_now(const struct kept_member *m, float *frame)
{
    if (m->busy.active) {
        *frame = m->busy.frame;
        return m->busy.motion;
    }
    if (m->mounted) {
        *frame = m->ride.seat_frame;
        return m->ride.seat;
    }
    *frame = m->state == 1 ? m->start_frame : m->state ? m->run_frame : 0;
    return m->state == 1 ? m->motion : m->state ? 5 : 0;
}
/** The rows that the rules go by for a man of class (0x440463). */
static u8 rules_of(unsigned class)
{
    return class >= 9 && class <= 11 ? class - 8 : class == 12 ? 5 : 0;
}
/** Has b be man m of squad s, whose record is cast. */
static void stand_in_for(struct stand_in *b, const u8 *s, const struct kept_member *m, const u8 *cast)
{
    u8 *u = b->unit, *a = b->actor;
    unsigned model, set;
    float frame;
    pe_resolve(cast, &model, &set);
    unsigned motion = motion_now(m, &frame);
    const u8 *e = pe_entry_of(set, motion);
    *(const u8 **)(u + 0x10) = s, *(const u8 **)(u + 0x68) = cast;
    *(u32 *)(u + 0xbc) = m->uflags | 1;
    u[0x7f] = m->slot, u[0x7a] = rules_of(cast[0x19]);
    *(u8 **)(u + 0xc) = m->mounted ? b->horse_unit : NULL, *(u8 **)(a + 0x1944) = m->mounted ? b->horse : NULL;
    if (m->mounted)
        *(const u8 **)(b->horse + 0x18cc) = pe_entry_of(HORSE_SET, m->ride.gait);
    float *at = (float *)(a + 0x40), *body = (float *)(a + 0xc0), *pivot = (float *)(a + 0x80);
    int airborne = m->busy.active && m->busy.airborne;
    at[0] = m->x, at[1] = airborne ? m->busy.y : m->y, at[2] = m->z;
    *(u32 *)(a + 0x1938) = airborne ? 2 : 0, *(float *)(a + 0x18e0) = m->busy.active ? m->busy.v : 0;
    *(float *)(a + 0x130) = m->y;
    pivot[0] = m->pivot_x, pivot[1] = m->pivot_y, pivot[2] = m->pivot_z;
    body[0] = m->x + m->pivot_x, body[1] = at[1] + m->pivot_y, body[2] = m->z + m->pivot_z;
    *(float *)(a + 0x54) = m->yaw;
    sin_cos(m->yaw, (float *)(a + 0x70), (float *)(a + 0x78));
    *(u32 *)(a + 0xe98) = 0x8f3048 + set * 0x14d8;
    *(const u8 **)(a + 0xe9c) = type_record(model, push_ai_eee);
    *(u32 *)(a + 0xea0) = model;
    *(const u8 **)(a + 0x18cc) = e ? e : pe_entry_of(set, 0);
    *(float *)(a + 0x18d8) = frame;
}

/** Has the game think for the stand-in, as it does for a unit at its turn (0x4482C0). */
static void game_think(u8 *unit)
{
    u8 *actor = RP(unit, 0x14);
    if (unit[0x7d] >= 3)
        return;
    if (!(RWORD(unit, 0xbc) & 0xb000) && !(RWORD(unit, 0xc0) & 0x200) && !unit[0x7d])
        __asm__ volatile("call *%1" : "+a"(actor) : "r"(0x446360) : "ecx", "st", GAME_CALL_CLOBBERS);
    u32 eax = 0x447c10, rides = RWORD(unit, 0xc) != 0;
    __asm__ volatile("pushl %2; call *%0; add $4, %%esp"
                     : "+a"(eax)
                     : "b"(unit), "m"(rides)
                     : "ecx", "st", GAME_CALL_CLOBBERS);
}
/** Has the game choose the stand-in's next motion, as choose does at each step (0x40D300). Returns the motion that begins
    now, or that it is in. *queued is the one that waits for the present one to reach its mark, + 1, or 0. */
static unsigned game_motion(u8 *actor, unsigned now, float frame, u16 *queued)
{
    const u8 *e = RP(actor, 0x18cc), *hit = RP(e, 0x18), *table = RP(RP(actor, 0xe98), 8);
    int mark = hit ? *(const short *)(hit + 0x26) : 0, before = mark > 0 && frame + 1 < mark;
    if (before && (hit[0x20] & 1))
        return now;
    int begins_queued = !before && mark > 0 && !(hit[0x20] & 1);
    u32 waits = before || begins_queued ? *queued : 0, at_once = 0;
    *(const u8 **)(actor + 0x18d4) = waits ? table + 36 * (waits - 1) : NULL;
    /* The choice of 0x40D200, for a model below 0x92. It takes no new command when one waits already (0x40D380). */
    u32 choose = RWORD(e, 0x1c) & 0x8000000 ? 0x419700 : 0x41a790;
    unsigned chosen = (u16)((u32(__cdecl *)(u8 *, u32 *, u32))choose)(actor, &at_once, begins_queued);
    if (chosen != now)
        waits = chosen + 1;
    *queued = before && !(at_once && chosen != now) ? (u16)waits : 0;
    return before && !(at_once && chosen != now) ? now : waits ? waits - 1 : now;
}
/** Moves the stand-in as the game does in its motion (0x411DA2): on through the air, in steps with the eyes on the foe, or
    where he runs to. */
static void game_moves(struct stand_in *b)
{
    u8 *a = b->actor;
    u32 flags = RWORD(RP(a, 0x18cc), 0x1c);
    if ((flags & 0x820) == 0x20)
        ((int(__attribute__((thiscall)) *)(u8 *, float))0x405250)(a, 1);
    else
        *(float *)(a + 0x18e4) = 0;
    if (!(flags & 0x180))
        return;
    float speed = ((float(__attribute__((fastcall)) *)(const u8 *))0x401da0)(b->unit);
    if (flags & 0x100)
        speed = (float)(speed * *(const double *)0x6ce5b8);
    else if (flags & 0x10000000)
        speed = (float)(speed * *(const double *)0x6ce720);
    ((int(__attribute__((thiscall)) *)(u8 *, float, float, int))0x408660)(a, 1, speed, !(flags & 0x10000100));
}
/** Turns the stand-in to where it strikes, as the game does during a blow (0x411BA0). */
static void game_turns(u8 *actor)
{
    const u8 *hit = RP(RP(actor, 0x18cc), 0x18);
    if (!hit || (RWORD(hit, 0x30) & 0x100))
        return;
    const float rate = *(const float *)0x6ce55c, periods = 1;
    __asm__ volatile("pushl %0; call *%1; add $4, %%esp"
                     :
                     : "m"(rate), "r"(0x405100), "S"(actor)
                     : "eax", "ecx", "st", GAME_CALL_CLOBBERS);
    __asm__ volatile("pushl %0; call *%1; add $4, %%esp"
                     :
                     : "m"(periods), "r"(0x407230), "S"(actor)
                     : "eax", "ecx", "st", GAME_CALL_CLOBBERS);
}

/** Has the stand-in give up a special attack that he sets out for, as 0x45A010 has him do in a battle without them: it would
    change the battle. Their bits are those of the actions of 0x446F40 but for a blow and the steps round a foe. */
static void no_special_attack(u8 *unit)
{
    if ((RWORD(unit, 0xc0) & 0xc00201c0) || (RWORD(unit, 0xc4) & 0x3f))
        ((void(__cdecl *)(u8 *))0x44b3a0)(unit);
}
/** Whether the game may count who is in the way of the stand-in, gap from his foe: when he is free to go on (0x447C10),
    and not at arm's length (0x45A630). */
static int counts_the_crowd(const u8 *unit, float gap)
{
    return gap > 150 && unit[0x7d] != 2 && !*(const u16 *)(unit + 0x78);
}
/** One step of the rules for man j of squad i against man f of squad other. thinks: it is his turn to. Returns the motion he
    goes on in, 1 to 5 with his way in m, and *queued as game_motion does. */
static unsigned fight_step(unsigned i, unsigned j, struct kept_member *m, unsigned other, unsigned f, const u8 *live,
                           int thinks, u16 *queued)
{
    struct fighter *w = &fighters[i][j];
    u8 *s = SQUAD(i);
    const u8 *cast = member_cast(s, j);
    struct kept_member sample;
    const struct kept_member *foe = kept[other].m + f;
    const u8 *opponent = live ? RP(live, 0x68) : member_cast(SQUAD(other), f);
    if (live) {
        const u8 *actor = RP(live, 0x14);
        sample = (struct kept_member){.x = *(float *)(actor + 0x40), .y = *(float *)(actor + 0x44),
            .z = *(float *)(actor + 0x48), .yaw = *(float *)(actor + 0x54), .slot = live[0x7f],
            .mounted = linked_horse(actor) != NULL, .uflags = RWORD(live, 0xbc)};
        foe = &sample;
    }
    struct stand_in *self = &self_stand_in, *him = &foe_stand_in;
    u8 *u = self->unit, *a = self->actor;
    int begins = w->identity != m->identity || step.clock - w->clock != 1;
    prepare_stand_ins();
    if (begins) {
        *w = (struct fighter){.identity = m->identity, .random = (m->identity + 1) * 2654435761u};
        memcpy(w->unit + 0x18, m->requested, sizeof m->requested);
        memcpy(w->unit + 0x30, m->requested, sizeof m->requested);
        seed_record(s, j, w->unit + 0x38);
        w->unit[0x7b] = unit_level(s, cast);
        *(u16 *)(w->unit + 0x80) = *(u16 *)(w->unit + 0x82) = *(u16 *)(w->unit + 0x84) = 1;
        *(int *)(w->unit + 0x74) = -1;
        /* A full Musou gauge would start one (0x45A010). */
        *(u16 *)(w->unit + 0x86) = 1;
        w->unit[0xc0] = 4;
        m->bit2 = m->bit8 = 0;
    }
    w->clock = step.clock;
    memcpy(u, w->unit, sizeof w->unit);
    *(u8 **)(u + 0x14) = a, *(u8 **)(u + 8) = him->unit;
    *(float *)(u + 0x90) = m->speed;
    stand_in_for(self, s, m, cast);
    stand_in_for(him, SQUAD(other), foe, opponent);
    float frame;
    unsigned now = motion_now(m, &frame);
    w->loops = m->busy.active ? m->busy.loops : now != 5 ? 0 : w->loops + (frame < w->run_frame);
    w->run_frame = frame;
    *(u32 *)(a + 0xedc) = w->command, *(u32 *)(a + 0x18dc) = w->loops;
    memcpy(a + 0x188c, w->way, sizeof w->way);
    *(u16 *)(a + 0xf46) = (u16)m->held;
    *(float *)(a + 0x18f4) = m->yaw, *(float *)(a + 0x18ec) = 0;
    *(float *)(a + 0x18e4) = w->glide, *(u32 *)(a + 0x190c) = 0;
    memcpy(a + 0x18bc, w->glide_way, sizeof w->glide_way);

    struct loan loan = borrow(s, w->random);
    if (begins)
        ((void(__cdecl *)(u8 *))0x44b3a0)(u);
    if (thinks) {
        float x = foe->x - m->x, z = foe->z - m->z, gap = __builtin_sqrtf(x * x + z * z);
        if (counts_the_crowd(u, gap))
            GRID_ROOT = crowd_root(m, gap + 150);
        u[0x7c] = 2;
        game_think(u);
        no_special_attack(u);
        GRID_ROOT = loan.root;
    }
    ((void(__cdecl *)(u8 *))0x4486d0)(u);
    unsigned next = game_motion(a, now, frame, queued);
    if (next == now && m->busy.active)
        game_moves(self);
    if (next == now && m->busy.active && !(now >= 6 && now <= 10))
        game_turns(a);
    m->busy.airborne = !!(RWORD(a, 0x1938) & 2), m->busy.v = *(float *)(a + 0x18e0), m->busy.y = *(float *)(a + 0x44);
    /* A jump (0x0b) is off the ground from its first step, and keeps its speed while the button is held (0x40F950). */
    if (next == 0xb && (next != now || (RWORD(a, 0xedc) & 0x100000)))
        m->busy.airborne = 1, m->busy.v = jump_speed(cast, m->uflags);
    memcpy(w->glide_way, a + (next == 0xb && next != now ? 0x188c : 0x18bc), sizeof w->glide_way);
    w->glide = *(float *)(a + 0x18e4);
    w->random = give_back(s, &loan);

    if (!*(u16 *)(a + 0xf46))
        m->held = 0;
    m->x = *(float *)(a + 0x40), m->z = *(float *)(a + 0x48), m->yaw = *(float *)(a + 0x54);
    /* The game lets go of the attack buttons after each step of a character (0x506FD1). */
    w->command = RWORD(a, 0xedc) & 0x3cff8000;
    memcpy(w->way, a + 0x188c, sizeof w->way);
    memcpy(w->unit, u, sizeof w->unit);
    m->mvx = m->raw_x = w->way[0], m->mvz = m->raw_z = w->way[2];
    return next;
}
