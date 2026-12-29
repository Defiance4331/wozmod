/* The height lookup 0x4AC3C0 and the sweep 0x51F790 write only these query workspaces. */
#define SAVE_A 0xC252B0u
#define SAVE_A_END 0xC25870u
#define SAVE_B 0x9B4280u
#define SAVE_B_END 0x9B4780u
static u8 saved_a[SAVE_A_END - SAVE_A], saved_b[SAVE_B_END - SAVE_B];

/** Saves the game's query workspaces, for restore_query. Inside a batch both do nothing: begin_batch saved them, and
    end_batch restores them. */
static int query_batch;
static void save_query(void)
{
    if (query_batch)
        return;
    memcpy(saved_a, (void *)SAVE_A, sizeof saved_a);
    memcpy(saved_b, (void *)SAVE_B, sizeof saved_b);
}
static void restore_query(void)
{
    if (query_batch)
        return;
    memcpy((void *)SAVE_A, saved_a, sizeof saved_a);
    memcpy((void *)SAVE_B, saved_b, sizeof saved_b);
}

/* The path planner (0x4AA1A0, 0x4AA4E0, 0x4AA220) also writes the field map's direct-line cache (0x4AAD70): 64 entries
   of 0x20 bytes at +0x108, the hash buckets at +0x10C, and +0x110 and +0x111. */
#define CACHE_BYTES 0x800
#define BUCKET_BYTES 0x57
static u8 saved_cache[CACHE_BYTES], saved_buckets[BUCKET_BYTES], saved_lru[2];
static u8 *saved_map;
static void save_paths(void)
{
    if (query_batch)
        return;
    save_query();
    saved_map = RP(0x89ac70, 0);
    if (!saved_map || !RP(saved_map, 0x108) || !RP(saved_map, 0x10c)) {
        saved_map = NULL;
        return;
    }
    memcpy(saved_cache, RP(saved_map, 0x108), CACHE_BYTES);
    memcpy(saved_buckets, RP(saved_map, 0x10c), BUCKET_BYTES);
    memcpy(saved_lru, saved_map + 0x110, 2);
}
static void restore_paths(void)
{
    if (query_batch)
        return;
    restore_query();
    if (!saved_map)
        return;
    memcpy(RP(saved_map, 0x108), saved_cache, CACHE_BYTES);
    memcpy(RP(saved_map, 0x10c), saved_buckets, BUCKET_BYTES);
    memcpy(saved_map + 0x110, saved_lru, 2);
}
static void begin_batch(void)
{
    if (query_batch)
        return;
    save_paths();
    query_batch = 1;
}
static void end_batch(void)
{
    if (!query_batch)
        return;
    query_batch = 0;
    restore_paths();
}

/** The map x, z of a world position (0x4AC400). */
static void to_map(float *map, const float *world)
{
    ((void (*)(float *, const float *))0x4ac400)(map, world);
}
/** The world position, height included, of a map x, z (0x4AC3C0). It writes the query workspace. */
static void to_world(float *world, const float *map)
{
    ((void (*)(float *, const float *))0x4ac3c0)(world, map);
}
static void sin_cos(float angle, float *s, float *c)
{
    ((void (*)(float, float *, float *))0x412cb0)(angle, s, c);
}
/** atan2(y, x) with the x87's rounding, as the game's 0x69C9DA computes it. */
static float atan2_x87(float y, float x)
{
    float r;
    __asm__("fpatan" : "=t"(r) : "0"(x), "u"(y) : "st(1)");
    return r;
}

/** Nonzero when a sphere moves between two world positions without a hit (0x51F790). It writes the query workspace,
    with the contact at 0xC257E8. */
static int sweep_clear(const float *from, const float *to, float radius)
{
    int r;
    u32 bits;
    memcpy(&bits, &radius, 4);
    __asm__ volatile("push $0\n\tpush %3\n\tcall *%4\n\tadd $8, %%esp"
                     : "=a"(r)
                     : "S"(from), "b"(to), "r"(bits), "r"(0x51f790)
                     : "ecx", "st", GAME_CALL_CLOBBERS);
    return r;
}
/** Nonzero when an object was in the way of the last sweep_clear (0x4C51B0 sets the bit). */
static u32 object_hit(void)
{
    return *(const u32 *)0xc257e0 & 0x10;
}

/** Nonzero when men can walk in the cell of a map position (0x4AE3A0). */
static int cell_open(const float *map)
{
    return ((int (*)(const float *))0x4ae3a0)(map);
}

#include "soldier_gait.h"

/** Where a member is and what it plays. A mounted one plays motion at mframe, on a horse that plays gait at gait_frame.
    flags are the unit flags 0x44C210 reads. stood: y already is its height. sx, sz is the game's own spot, before
    refused_spot. frame_off is added to the idle clock. motion and mframe hold while running or busy, and mframe of
    motion 5 is unwrapped. blend is the change he is in. drawn: motion is one of a drawn fight. */
struct spot {
    float x, y, z;
    u32 flags;
    u8 rejected;
    u8 mounted;
    u8 running;
    u8 placed_off;
    u8 stood;
    float yaw;
    float frame_off;
    float sx, sz;
    u16 motion;
    u8 busy, drawn;
    float mframe;
    u16 gait;
    float gait_frame;
    struct pose_blend blend;
};

/** The cast record the spawn (0x440850) takes for member j, and the unit flags that choose its formation: 0x2000,
    0x1000. */
static const u8 *member_record(const u8 *s, unsigned j, u32 *flags)
{
    const u8 *leader = RP(s, 8);
    short with_leader = *(const short *)(s + 0x4e);
    unsigned count = s[0x74] + 1u;
    if (count > 13)
        count = 13;
    int large = 0;
    if (with_leader >= 1 && (RWORD(leader, 0x20) & 0xfc)) {
        int index = ((int)leader - (int)RWORD(0x9c8fd0, 0)) / 0x24, size;
        __asm__ volatile("call *%1" : "=a"(size) : "r"(0x43d380), "a"(index) : "ecx", "st", GAME_CALL_CLOBBERS);
        large = (unsigned)(size * 4 / 5) <= count;
    }
    const u8 *record = member_cast(s, j);
    u32 f = 0;
    if ((RWORD(record, 0x20) & 0xfc) && large)
        f |= 0x2000;
    if (record[0x19] == 1)
        f |= 0x1000;
    *flags = f;
    return record;
}

/** Where the squad spawns, map x, z: +0x30, which moves continuously. +0x28 holds the last walkable point
    (0x436520). */
static void spawn_anchor(const u8 *s, float *x, float *z)
{
    *x = *(const float *)(s + 0x30), *z = *(const float *)(s + 0x34);
}

/** The free spot nearest to slot for member j, whom the game would leave on the anchor: within the arrival radius of
    the anchor (0x44BB20) and clear of the members in prior, 0 to j - 1. Returns 0 when there is none. */
static int refused_spot(const u8 *s, const float *anchor, const float *slot, const struct spot *prior, unsigned j,
                        float *out)
{
    float R = (SQUAD_FLAGS(s) & 0x8000) ? 100.f : 300.f;
    float dx = slot[0] - anchor[0], dz = slot[2] - anchor[2], dist = __builtin_sqrtf(dx * dx + dz * dz);
    float dmax = dist < R - 1 ? dist : R - 1;
    if (dmax < 101)
        return 0;
    float bearing = atan2_x87(dz, dx);
    struct cand {
        float x, z, d2;
        unsigned order;
    } c[13 * 9];
    unsigned n = 0;
    for (float d = dmax; d >= 101 && n + 13 <= 13 * 9; d -= 25)
        for (unsigned k = 0; k < 13; k++) {
            int step = (k + 1) / 2 * ((k & 1) ? 1 : -1);
            float sn, cs;
            sin_cos(bearing + step * 0.2617993877991494f, &sn, &cs);
            float x = anchor[0] + d * cs, z = anchor[2] + d * sn;
            c[n++] = (struct cand){x, z, (x - slot[0]) * (x - slot[0]) + (z - slot[2]) * (z - slot[2]), k};
        }
    for (unsigned a = 1; a < n; a++)
        for (unsigned b = a; b && (c[b].d2 < c[b - 1].d2 || (c[b].d2 == c[b - 1].d2 && c[b].order < c[b - 1].order));
             b--) {
            struct cand t = c[b];
            c[b] = c[b - 1];
            c[b - 1] = t;
        }
    for (unsigned a = 0; a < n; a++) {
        float p[4] = {c[a].x, anchor[1], c[a].z, 1};
        float ox = c[a].x - prior[0].x, oz = c[a].z - prior[0].z, o2 = ox * ox + oz * oz;
        if (!(o2 < R * R))
            continue;
        int apart = o2 > 100.f * 100.f;
        for (unsigned m = 1; m < j && apart; m++) {
            float ax = c[a].x - prior[m].x, az = c[a].z - prior[m].z;
            apart = ax * ax + az * az > 100.f * 100.f;
        }
        if (!apart)
            continue;
        if (!sweep_clear(anchor, p, 50.f))
            continue;
        out[0] = c[a].x, out[1] = c[a].z;
        return 1;
    }
    return 0;
}

/** Where the game would spawn member j, or a free spot near it. prior holds this function's results for 0 to j - 1. */
static struct spot member_spot(unsigned i, unsigned j, const struct spot *prior)
{
    const u8 *s = SQUAD(i);
    struct spot r = {0};
    u8 unit[0xd0] = {0};
    float anchor[2], pos[4];
    const u8 *record = member_record(s, j, &r.flags);
    spawn_anchor(s, anchor, anchor + 1);
    save_query();
    to_world(pos, anchor);
    float base[4] = {pos[0], pos[1], pos[2], pos[3]};
    unit[0x7f] = (u8)j;
    *(u32 *)(unit + 0xbc) = r.flags;
    *(const u8 **)(unit + 0x68) = record;
    float yaw = *(const float *)(s + 0x20);
    ((void (*)(u8 *, float *, float, int))0x44c210)(unit, pos, yaw, 0);
    r.x = r.sx = pos[0], r.y = pos[1], r.z = r.sz = pos[2];
    r.yaw = yaw;
    if (j) {
        u32 kind = (r.flags & 0x2000) ? 0 : (r.flags >> 12) & 1;
        if (r.flags & 0x2000) {
            u32 f = RWORD(record, 0x20);
            kind = (f & 4) ? 3 : (f & 0x20) ? 5 : ((f & 0x80) | 0x100) >> 6;
        }
        const float *o = ((const float *(*)(int, int))0x442a40)(kind, j - 1);
        r.rejected = (o[0] || o[1]) && pos[0] == base[0] && pos[2] == base[2];
        if (r.rejected) {
            /* The slot as 0x44C210 rotates and clamps it. */
            float sn, cs, slot[4], at[2];
            sin_cos(yaw, &sn, &cs);
            slot[0] = cs * o[0] + base[0] + sn * o[1], slot[1] = base[1], slot[2] = base[2] + o[1] * cs - sn * o[0];
            if (slot[0] < 0)
                slot[0] = 5.f;
            if (slot[2] < 0)
                slot[2] = 5.f;
            if (refused_spot(s, base, slot, prior, j, at))
                r.x = at[0], r.z = at[1], r.placed_off = 1;
        }
    }
    /* The spawn refuses a horse on a cell with flag 8 (0x43FDB4). */
    if (requests_mount(s, j, RWORD(record, 0x20), BATTLE_FLAGS)) {
        float placed[4] = {r.x, pos[1], r.z, 1};
        r.mounted = !CELL_FLAG(placed, 8);
        r.motion = r.mounted ? SEAT_IDLE : 0;
    }
    restore_query();
    return r;
}

static void formation_upto(unsigned i, unsigned last, struct spot *out)
{
    for (unsigned j = 0; j <= last && j < 13; j++)
        out[j] = member_spot(i, j, out);
}

/** A man's part in a drawn fight. foe: which man of squad target he fights, from 1, or 0. fights: the game's rules lead
    him (soldier_stand_in.h). struck: a blow has met him. landed: his own has met his foe. */
struct bout {
    unsigned opponent;
    u16 target;
    u8 foe, fights, struck, landed;
};
/** A squad's fight: whom it has as its target, which its men fight, and for how many steps it has fought. on: it is drawn
    closer. held: for how many more steps it stays where it is, as something was in its way. yaw: how its line stands. */
struct fight {
    unsigned target, steady, held;
    int on;
    float yaw;
};
/** A circle round the men of a squad, as of step clock. */
struct spread {
    u32 clock;
    float x, z, reach;
};
/** A member of a squad off the field. slot is its formation slot, which a swap changes, not its index. Positions are
    world units, but requested, wpx and wpz are map x, z. state is 0 standing, 1 in a run start, 2 running. L holds the
    last frame of motions 1 to 5, or -1. pivot is the posed body from the root. frame_off is added to the idle clock.
    blend is the change of motion he is in, and steps the motion of 1 to 5 he was last seen in, or 0, at steps_frame.
    along: follow_squad has it going to its place in the squad. found: how (enum way), as of step looked. It waits while
    WAY_SHUT and its place is at way. blocked: something was in its way. held: for how many steps that has stopped it,
    less a quarter of those since. marches: the squad's march carries the leader. astray: he left its line for something
    in the way, and walks back to it. in_step: a follower goes the way and at the pace of the squad's march. moved_root:
    a motion of his fight began or ended in this step, and his root went to where his body was. */
struct kept_member {
    unsigned identity;
    float x, y, z, yaw, frame_off;
    u8 body, state, motion, marches, input, bit2, bit8, along, blocked, found, astray, in_step;
    u32 looked, way_generation;
    float held, way[2];
    float L[6];
    float start_frame, speed, radius2, mvx, mvz, tx, tz;
    float before[3];
    float pivot_x, pivot_y, pivot_z;
    u32 motion_flags;
    float raw_x, raw_z;
    float requested[2];
    u8 refresh, mounted;
    float wpx, wpz;
    u8 rec[0x30];
    u32 uflags;
    u32 body_move;
    u8 path;
    u32 c0;
    float ivx, ivz;
    u8 slot;
    float run_frame;
    struct ride ride;
    struct pose_blend blend;
    u16 steps;
    float steps_frame;

    struct pe_busy busy;
    struct bout bout;
    u8 moved_root;
};
/** A squad off the field; tick is 0 when it has no record. ax, az is squad+0x30 at the despawn in map x, z, wx, wz the
    same in world units, and pax, paz where the body last saw it. bx, by, bz is where the leader stood, place where the
    squad position has him now, and pox, poz how far pushes and walls hold him from there, at most his arrival radius
    unless he is astray. march is how far it goes in a step in world x and z, over the last steps. drawn is how far from its
    record the squad is drawn in map x, z (soldier_fight.h), and ahead how far that took it in this step, if it drifts. */
struct kept {
    u32 tick, leader, troop, n;
    float ax, az, yaw;
    float wx, wz;
    u32 seeded;
    float bx, by, bz;
    float pax, paz;
    u32 body_seen;
    float place[3], march[2], pox, poz;
    float drawn[2], ahead[2];
    int drifts;
    struct fight fight;
    struct spread spread;
    struct kept_member m[13];
};

/** The speed a spawn gives a unit for a record's speed v, within the game's limits (0x4400DC, 0x43FE13). */
static float unit_speed(double v)
{
    float f = (float)v;
    return f < 1.f ? 1.f : f > *(const float *)0x6ce83c ? *(const float *)0x6ce83c : f;
}

#include "soldier_mount.h"

static struct kept kept[SQUADS];
static u32 initializing = ~0u;
/** The battle's ticks, from 1. The game's own count, 0x9D12D4, goes back to 0 in mid battle: when a Musou starts
    (0x4045E0) or ends (0x404920), and in every tick of a slow camera (0x429790). */
static u32 battle_tick = 1;
/** The beginning of a 60 Hz period: its first battle tick, and the share of a period that this comes after it. */
struct moment {
    u32 tick;
    float late;
};
/** The walkers' step of one 60 Hz period, which its ticks share out (walk_tick). clock counts the steps, from 1. open:
    it is not done yet. at is the next squad, and awake_before how many jobs the step before had. It began at now, and
    the one before at was. shown is the battle tick after which a frame first shows it whole. left is how much of the
    way from the step before to the last one done the frame has yet to show, and part the least that the clock's phase
    moves by. breath is the same for as long as each step moves every man on by one frame of his breath: a scene's ticks
    move the clock's phase, but not the battle's ticks. */
static struct {
    struct moment now, was;
    u32 clock, shown, breath;
    unsigned open, at, awake_before, part;
    float left;
} step;
/** The step that last had squad i in it, awake or at rest, and the last it was awake in. */
static u32 stepped[SQUADS], walked[SQUADS];
enum { WALK_SPAWNED, WALK_REPLACED };

/** Drops all private motion and ownership. Call it for a new stage and for a restored battle. */
static void clear_owners(void);
static void forget_targets(void);
static void forget_squad(unsigned i);
static void show_squad(unsigned i);
static void forget_fallen(void);
static void note_field(unsigned i, unsigned j, const u8 *a);
static void forget_kept(void)
{
    memset(kept, 0, sizeof kept);
    forget_body_samples();
    memset(bindings, 0, sizeof bindings);
    clear_owners();
    initializing = ~0u, battle_tick = 1;
    memset(&step, 0, sizeof step);
    for (unsigned i = 0; i < SQUADS; i++)
        forget_squad(i);
    forget_targets(), forget_fallen();
}

/** unit+0x90 as the spawn sets it (0x4400DC), in world units per 60 Hz period. */
static float walk_speed(const u8 *record, u32 flags)
{
    short s16 = *(const short *)(record + 0x16);
    double v;
    if (!(flags & 0x208000))
        v = (double)((record[6] == 0x50 ? s16 : s16 / 3) + 0x50) * *(const double *)0x6ce890;
    else
        v = (double)s16 * *(const double *)0x6ce890;
    return unit_speed(v);
}

/** unit+0x94, the speed a jump begins with, as the spawn sets it (0x4400DC). */
static float jump_speed(const u8 *record, u32 flags)
{
    short s16 = *(const short *)(record + 0x16);
    float v = (float)((flags & 0x208000 ? s16 : s16 / 3 + 0x50) * *(const double *)0x6ce890);
    const float most = *(const float *)0x6ce85c;
    return v > most ? most : v < 1 ? 1 : v;
}

/** The square of the distance at which a unit has arrived (0x44BB20). */
static float arrival_radius2(const u8 *u)
{
    u32 f = RWORD(u, 0xbc);
    if (f & 0x400) {
        float r = (RWORD(u, 0xc0) & 0x800000) ? *(const float *)0x6d1c38 : *(const float *)0x6ce608;
        return r * r;
    }
    if (RWORD(u, 0xc))
        return *(const float *)0x6d1c34;
    return (f & 0x8000) ? *(const float *)0x6cf028 : *(const float *)0x6cf9d0;
}

/** The last frame of motions 1 to 5 of a set, into L[1] to L[5], as 0x4031A0 returns it; -1 for a missing one. */
static void motion_lengths(unsigned set, float *L)
{
    const u8 *table = set < 256 ? RP(0x8f3048 + set * 0x14d8, 8) : NULL;
    for (unsigned mo = 1; mo < 6; mo++) {
        L[mo] = -1;
        if (!table)
            continue;
        const u8 *e = table + 36 * mo, *sub = RP(e, 0x18);
        if (sub && (RWORD(sub, 0x30) & 0x800000)) {
            L[mo] = sub[6];
            continue;
        }
        u32 f = RWORD(e, 0x20), idx = *(const u16 *)(e + 2);
        u32 clip = (f & 0x40000000)   ? RWORD(0x9abfe8, 4 * idx)
                   : (f & 0x80000000) ? RWORD(0x8f40d8, 4 * (set * 0x536 + idx))
                                      : RWORD(0x8f30d8, 4 * (set * 0x536 + idx));
        if (!clip || !RP(clip, 0xc))
            continue;
        int frames = ((int (*)(u32))0x4be400)(clip)-1;
        L[mo] = (float)(e[0x10] != 0xff && e[0x10] < frames ? e[0x10] : frames);
    }
}
/** The frame_off with which man j of squad i, who stands, shows frame in tick now, and on until the change he is in is
    over. */
static float idle_offset(float frame, const struct pose_blend *blend, unsigned now, unsigned i, unsigned j)
{
    unsigned steps = blend->left > 0 ? (unsigned)__builtin_ceilf((blend->left - BLEND_OVER) / tr.step) : 0;
    return frame - idle_frame(now + steps, i, j);
}
/** Hook at despawn_squad's entry (0x43EA70), while the members still have actors. */
static void note_leave(struct frame *f)
{
    u8 *s = *(u8 **)(f->esp + 4);
    unsigned off = (unsigned)(s - SQUAD(0)), i = off / 0x88, now = battle_tick;
    if (off % 0x88 || i >= SQUADS)
        return;
    struct kept *k = kept + i;
    unsigned leader = RWORD(s, 0x14), steps = 0;
    if (leader >= 222 || !RP(UNIT(leader), 0x14))
        return;
    forget_squad(i);
    *k = (struct kept){now, RWORD(s, 8), RWORD(s, 12), 0};
    float anchor[2], pos[4];
    to_map(anchor, (const float *)(RP(UNIT(leader), 0x14) + 0xc0));
    k->ax = anchor[0], k->az = anchor[1];
    k->yaw = *(const float *)(s + 0x20);
    memcpy(saved_b, (void *)SAVE_B, sizeof saved_b);
    to_world(pos, anchor);
    memcpy((void *)SAVE_B, saved_b, sizeof saved_b);
    k->wx = pos[0], k->wz = pos[2];
    u8 *by_order[13];
    unsigned nb = 0;
    for (u8 *u = leader < 222 ? UNIT(leader) : NULL; u && steps < 32 && nb < 13; u = RP(u, 4), steps++)
        if (u[0x7f] < 14 && RP(u, 0x14)) {
            unsigned at = nb;
            nb++;
            while (at && by_order[at - 1] != UNIT(leader) && unit_index(by_order[at - 1], i) > unit_index(u, i)) {
                by_order[at] = by_order[at - 1];
                at--;
            }
            by_order[at] = u;
        }
    for (unsigned q = 0; q < nb; q++) {
        u8 *u = by_order[q], *a = RP(u, 0x14);
        const u8 *cast;
        unsigned nj = k->n++;
        struct kept_member *m = k->m + nj;
        m->x = *(const float *)(a + 0x40), m->y = *(const float *)(a + 0x44), m->z = *(const float *)(a + 0x48);
        m->yaw = *(const float *)(a + 0x54);
        m->pivot_x = *(float *)(a + 0x80), m->pivot_y = *(float *)(a + 0x84), m->pivot_z = *(float *)(a + 0x88);
        m->slot = u[0x7f];
        cast = member_cast(s, nj);
        int idle = cast && RP(a, 0xe98) && RP(a, 0x18cc) && motion_index(a) == 0;
        m->motion_flags = RP(a, 0x18cc) ? RWORD(RP(a, 0x18cc), 0x1c) : 0;
        float frame = *(const float *)(a + 0x18d8);
        m->blend = blend_of(a);
        m->frame_off = idle ? idle_offset(frame, &m->blend, now, i, nj) : 0;
        const u8 *horse = linked_horse(a);
        m->mounted = horse != NULL;
        if (!horse)
            pe_busy_capture(a, &m->busy);
        unsigned id = unit_index(u, i);
        m->identity = id < NO_MEMBER ? bindings[(u - UNIT(0)) / 0xd0].identity : new_identity();
        if (RP(a, 0xe98) && RP(a, 0x18cc)) {
            unsigned motion = motion_index(a);
            if (motion >= 1 && motion <= 5) {
                m->state = motion == 5 ? 2 : 1;
                m->motion = motion;
                m->start_frame = m->run_frame = frame;
                m->steps = motion, m->steps_frame = frame;
            }
        }
        m->body = u == UNIT(leader);
        m->tx = *(float *)(u + 0x20), m->tz = *(float *)(u + 0x28);
        m->speed = *(const float *)(u + 0x90);
        if (horse)
            take_ride(m, a, horse);
        m->radius2 = arrival_radius2(u);
        m->uflags = RWORD(u, 0xbc);
        memcpy(m->requested, u + 0x18, sizeof m->requested);
        m->refresh = !!(RWORD(u, 0xc0) & 4);
        memcpy(m->rec, u + 0x38, sizeof m->rec);
        m->wpx = *(const float *)(u + 0x30), m->wpz = *(const float *)(u + 0x34);
        m->bit2 = !!(RWORD(u, 0xc0) & 2), m->bit8 = !!(RWORD(u, 0xc0) & 8);
        m->input = u[0x7d] == 1 && RWORD(a, 0xedc) != 0;
        m->mvx = *(float *)(a + 0x188c), m->mvz = *(float *)(a + 0x1894);
        m->raw_x = m->mvx, m->raw_z = m->mvz;
        m->path = u[0x7d] == 1, m->c0 = RWORD(u, 0xc0) & 0x30;
        m->ivx = *(const float *)(a + 0x188c), m->ivz = *(const float *)(a + 0x1894);
        if (RP(a, 0xe98))
            motion_lengths(RP(a, 0xe98)[0x1c], m->L);
        else
            for (unsigned mo = 1; mo < 6; mo++)
                m->L[mo] = -1;
        note_field(i, nj, a);
        if (m->body) {
            k->bx = m->x, k->by = m->y, k->bz = m->z;
            if (horse)
                k->bx += m->pivot_x, k->bz += m->pivot_z;
        }
    }
    if (tr.rate != 60)
        show_squad(i);
}

/** Whether the private movement and the extra pass can stand in for the squad. The rest keep the game's activation. */
static int formation_supported(const u8 *s)
{
    const u8 *leader = RP(s, 8), *troop = RP(s, 12);
    return s[116] <= 12 && s[119] <= 2 && !(RWORD(s, 132) & 0x20000) && leader && leader[6] < 146 &&
           ((!s[116] && *(const short *)(s + 0x4e) >= 1) || (troop && troop[6] < 146));
}

/** Hook at 0x440964, once every reservation of a spawn succeeded. caller is the return address of 0x440850. */
static void begin_spawn(const u8 *s, u32 caller)
{
    /* The saved-battle loader (0x4415F0) moves the leader after its spawn. */
    initializing = caller != 0x4419c9 && formation_supported(s) ? (unsigned)(s - SQUAD(0)) / 0x88 : ~0u;
}
static void retire_squad(const u8 *s, unsigned reason)
{
    unsigned i = (unsigned)(s - SQUAD(0)) / 0x88;
    if (i >= SQUADS)
        return;
    struct kept *k = kept + i;
    k->tick = k->n = 0;
    forget_squad(i);
    if (i == initializing)
        initializing = ~0u;
    if (reason != WALK_SPAWNED)
        owners[i] = (struct owner){0};
}
static const struct kept *kept_for(unsigned i, const struct kept *k)
{
    const u8 *s = SQUAD(i);
    return k->tick && k->leader == RWORD(s, 8) && k->troop == RWORD(s, 12) ? k : NULL;
}

/** The frame of a clip of length frames that repeats, at any count of frames. */
static float frame_in(float frame, unsigned length)
{
    while (frame >= length)
        frame -= length;
    while (frame < 0)
        frame += length;
    return frame;
}
static float member_idle(float offset, unsigned now, unsigned i, unsigned j, unsigned length)
{
    return frame_in(idle_at_length(now, i, j, length) + offset, length);
}

/** The idle frame of member j of squad i at p. length is his clip's. */
static float spot_frame(const struct spot *p, unsigned now, unsigned i, unsigned j, unsigned length)
{
    return p->blend.left > 0 ? 0 : member_idle(p->frame_off, now, i, j, length);
}

static int reached(const float *p, const float *g, float r2)
{
    float dx = p[0] - g[0], dz = p[2] - g[2];
    return dx * dx + dz * dz < r2;
}
static int on_grid(const float *map)
{
    return map[0] > 0 && map[1] > 0 && map[0] < 160000.f && map[1] < 160000.f;
}

/** Moves v from the leader's position to a follower's slot, or leaves it there when 0x44C210 refuses the slot. It
    writes the query workspace. */
static void place_follower(const u8 *s, unsigned slot, float v[4], float yaw)
{
    u8 unit[0xd0] = {0};
    u32 flags;
    const u8 *record = member_record(s, slot < 13 ? slot : 12, &flags);
    unit[0x7f] = (u8)slot;
    *(u32 *)(unit + 0xbc) = flags;
    *(const u8 **)(unit + 0x68) = record;
    ((void (*)(u8 *, float *, float, int))0x44c210)(unit, v, yaw, 0);
}
#include "soldier_follow.h"

struct targets {
    u32 valid, leader, troop, size, lead_n, sflags, gen;
    float ax, az, yaw;
    struct spot at[13];
    struct follow_plan follow;
};
static struct targets tgt_cache[SQUADS];
static void forget_targets(void)
{
    memset(tgt_cache, 0, sizeof tgt_cache);
}
static u32 stage_gen;
/* The stage objects the sweep tests: active (+0x65 & 1), of type 1, 2 or 5, and skipped while +0x69 & 2 (0x4C5A00).
   Their boxes are at [0x9B4274]. */
static u32 stage_hash_last;
static void update_stage_generation(void)
{
    const u8 *obj = RP(0x9b4270, 0), *box = RP(0x9b4274, 0);
    u32 n = RWORD(0x9b3780, 0), nb = RWORD(0x9b3788, 0), h = 0x811c9dc5u;
    if (obj && n < 100000)
        for (u32 o = 0; o < n; o++) {
            const u8 *b = obj + 0x74 * o;
            if ((b[0x65] & 1) && (b[0x66] == 1 || b[0x66] == 2 || b[0x66] == 5))
                h = (h ^ (o << 1) ^ (b[0x69] & 2)) * 0x01000193u;
        }
    if (box && nb < 1000000)
        for (u32 q = 0; q < nb; q++) {
            const u32 *w = (const u32 *)(box + 32 * q);
            h = (h ^ w[0]) * 0x01000193u, h = (h ^ w[2]) * 0x01000193u, h = (h ^ w[4]) * 0x01000193u,
            h = (h ^ w[6]) * 0x01000193u;
        }
    if (h != stage_hash_last)
        stage_hash_last = h, stage_gen++;
}
static u32 stage_generation(void)
{
    return stage_gen;
}
/** The formation spots of squad i, computed again only when an input changed, which *changed tells. An input that
    member_spot reads must be in struct targets. */
static const struct spot *squad_targets(unsigned i, int *changed)
{
    const u8 *s = SQUAD(i);
    struct targets *c = tgt_cache + i;
    float ax, az, yaw = *(const float *)(s + 0x20);
    spawn_anchor(s, &ax, &az);
    u32 lead_n = *(const u16 *)(s + 0x4e), sflags = SQUAD_FLAGS(s) & 0x88000, gen = stage_generation();
    if (c->valid && c->ax == ax && c->az == az && c->yaw == yaw && c->leader == RWORD(s, 8) &&
        c->troop == RWORD(s, 12) && c->size == s[0x74] && c->lead_n == lead_n && c->sflags == sflags && c->gen == gen) {
        *changed = 0;
        return c->at;
    }
    *c = (struct targets){1, RWORD(s, 8), RWORD(s, 12), s[0x74], lead_n, sflags, gen, ax, az, yaw};
    formation_upto(i, s[0x74] < 12 ? s[0x74] : 12, c->at);
    *changed = 1;
    return c->at;
}

/** The formation of a unit, the first argument of 0x442A40. */
static u32 formation_kind(u32 flags, const u8 *record)
{
    if (!(flags & 0x2000))
        return (flags >> 12) & 1;
    u32 f = RWORD(record, 0x20);
    return (f & 4) ? 3 : (f & 0x20) ? 5 : ((f & 0x80) | 0x100) >> 6;
}
/** The slot 0x44C2C2 swaps slot for. */
static u8 swapped_slot(u32 kind, u8 slot)
{
    if (kind == 3 || kind == 5)
        return slot <= 1 ? slot : (slot & 1) ? slot - 1 : slot + 1;
    if (kind == 6)
        return slot < 5 ? ((slot & 1) ? slot + 1 : slot - 1) : slot == 5 ? 5 : ((slot & 1) ? slot - 1 : slot + 1);
    return (slot & 1) ? (slot < 12 ? slot + 1 : slot) : slot - 1;
}
/** Swaps the slot of a member that faces away from the leader (0x44C28C). Call it only while the leader has not reached
    its own target. */
static void swap_member(const u8 *s, struct kept_member *m, unsigned j, float lead_yaw)
{
    if (!m->slot)
        return;
    float fx, fz, ls, lc;
    sin_cos(m->yaw, &fx, &fz);
    sin_cos(lead_yaw, &ls, &lc);
    if (!(fx * ls + fz * lc < *(const float *)0x6ce3b0))
        return;
    u32 flags;
    const u8 *record = member_record(s, j < 13 ? j : 12, &flags);
    m->slot = swapped_slot(formation_kind(flags, record), m->slot);
}

/** Where the leader's think sends him (0x447E30, 0x44C080), out in map x, z. Returns 0 when he stands. The thinks that
    can fight, 0x45AA50 and mode 2's 0x447DA0, are not modelled: he stands. */
static int leader_goal(const u8 *s, const struct kept_member *m, float out[2])
{
    if ((RWORD(s, 0x84) & 0x200) || s[0x78] == 2)
        return 0;
    if (!(m->uflags & 0xc5ec) && !(SQUAD_FLAGS(s) & 0x4000000) && s[0x78] <= 1)
        return 0;
    const u8 *t = RP(s, 0x18), *f = RP(s, 0x1c);
    const float *p = t ? (const float *)(t + (RWORD(t, 0x80) & 0x20000 ? 0x30 : 0x28))
                     : *(const float *)(s + 0x38) != 0.0f ? (const float *)(s + 0x38)
                     : f ? (const float *)(f + (RWORD(f, 0x80) & 0x20000 ? 0x30 : 0x28))
                         : NULL;
    if (!p)
        return 0;
    out[0] = p[0], out[1] = p[1];
    return 1;
}
/** Whether the leader stops because his waypoint lies in an area closed to him (0x447E92, 0x4A79E0). */
static int area_stop(const u8 *s, const struct kept_member *m)
{
    if (!((SQUAD_FLAGS(s) & 0x4000000) || (m->uflags & 0x180)) || s[0x77] || (SQUAD_FLAGS(s) & 0x800) || s[0x78] == 3)
        return 0;
    u8 cell[2] = {(u8)((int)m->wpx / 5000), (u8)((int)m->wpz / 5000)};
    if ((cell[0] | cell[1] << 8) == *(const u16 *)(s + 0x40))
        return 0;
    const u8 *map = *(u8 **)0x89ac70, *rec;
    if (cell[0] > 0x1f || cell[1] > 0x1f || !(rec = ((u8 **)RP(map, 4))[cell[1] * 0x20 + cell[0]]) || rec[8] > 5 ||
        *(const u16 *)(rec + 0xc) >= 0x3c)
        return 1;
    return 0;
}

static int drawn_off_field(const u8 *s)
{
    u32 flags = SQUAD_FLAGS(s);
    return (flags & 1) && !(flags & SQUAD_ON_FIELD) && !(flags & DISTANT_EXCLUDED) && formation_supported(s);
}

/** Whether a leader's steps wait: his squad carries him, but it stands, and he does not turn to a side (0x447080). */
static int steps_wait(const struct kept_member *m)
{
    return m->body && !m->marches && !(m->c0 & 0x30);
}
/** The motion of 1 to 5 that m is seen in, or 0 while he stands. */
static unsigned steps_of(const struct kept_member *m)
{
    return !m->state || steps_wait(m) ? 0 : m->state == 1 ? m->motion : 5;
}
/** Has man j of squad i stand from the next frame on, which is that of tick now + 1, after a motion of his set at a
    frame. */
static void stand_after(unsigned i, unsigned j, struct kept_member *m, unsigned set, unsigned motion, float frame,
                        unsigned now)
{
    if (motion)
        start_blend(&m->blend, set, motion, frame, 0, 0), frame = 0;
    m->frame_off = idle_offset(frame, &m->blend, now + 1, i, j);
}
/** The height m is at: in the air, or on his ground. */
static float height_of(const struct kept_member *m)
{
    return m->busy.active && m->busy.airborne ? m->busy.y : m->y;
}
static struct spot spot_of(const struct kept_member *m)
{
    struct spot r = {0};
    r.x = m->x, r.y = height_of(m), r.z = m->z, r.yaw = m->yaw;
    r.mounted = m->mounted;
    r.stood = 1, r.frame_off = m->frame_off;
    r.motion = steps_of(m), r.running = r.motion != 0, r.blend = m->blend;
    r.mframe = m->state == 1 ? m->start_frame : m->run_frame;
    if (m->mounted)
        r.running = 0, r.motion = m->ride.seat, r.drawn = m->ride.drawn,
        r.mframe = m->ride.seat_frame, r.gait = m->ride.gait, r.gait_frame = m->ride.gait_frame;
    if (m->busy.active)
        r.busy = 1, r.drawn = m->busy.drawn, r.running = 0, r.motion = m->busy.motion, r.mframe = m->busy.frame;
    return r;
}
static struct spot walker_spot(const struct kept *k, unsigned j)
{
    return spot_of(k->m + j);
}
/** Whether m left the field in the air, and falls to the ground that was under him there. */
static int thrown(const struct kept_member *m)
{
    return m->busy.active && m->busy.airborne && !m->busy.plays_on;
}

/** How far up a man steps in one tick of the game's own walk (0x6CE508). Up is towards smaller y. */
#define STEP_UP ((float)*(const double *)0x6ce508)
#include "soldier_ground.h"
#include "soldier_way.h"

/** unit+0xBC as the spawn (0x440850, 0x440340) would set it for member j. flags come from member_record. */
static u32 seed_unit_flags(const u8 *s, unsigned j, u32 flags)
{
    const u8 *record = member_cast(s, j);
    u32 sf = SQUAD_FLAGS(s);
    if (officer_slot(s, j)) {
        flags |= sf & 0x400 ? 0x280 : 0x80;
        if (sf & 0x800)
            flags |= 0x100000;
        if (s[0x77] == 1 &&
            ((sf & 0x200) || ((sf & 0x400) && (u32)((int)record - (int)RWORD(0x9c8fd0, 0)) / 0x24 < 0x60)) &&
            !(RWORD(s, 0x84) & 0x2000000))
            flags |= 0x80000;
    }
    if (sf & 0x20000000)
        flags |= 0x200000;
    if (sf & 0x200000)
        flags |= 0x10000;
    if (sf & 0x8000)
        flags |= 0x8000;
    if (record && (RWORD(record, 0x20) & 4))
        flags |= 0x800;
    return flags;
}
/** arrival_radius2 for a member that has no unit yet. */
static float seed_radius2(const struct kept_member *m)
{
    if (m->mounted)
        return *(const float *)0x6d1c34;
    return (m->uflags & 0x8000) ? *(const float *)0x6cf028 : *(const float *)0x6cf9d0;
}
/** An empty path record. The game rolls rec+0x20, 0 or 1 (0x440396). This must not touch its random sequence, so the
    member's number decides. */
static void seed_record(const u8 *s, unsigned j, u8 *rec)
{
    memset(rec, 0, 0x30);
    *(float *)(rec + 0x20) = (SQUAD_FLAGS(s) & 0x8000) ? 0.f : (j & 1) ? 1.f : 0.f;
}

/** Finds the posed body of a member that has not stepped yet. */
static void pose_seed(struct kept_member *m, const u8 *record)
{
    float root[4] = {m->x, m->y, m->z, 1}, angles[4] = {0, m->yaw, 0, 0}, body[4];
    unsigned model, set;
    pe_resolve(record, &model, &set);
    if (m->mounted)
        pose_horse(walkers, m, 0);
    else if (!pe_body_point(walkers, model, set, 0, 0, angles, root, body))
        m->pivot_x = body[0] - m->x, m->pivot_y = body[1] - m->y, m->pivot_z = body[2] - m->z;
}
static void seed_member(unsigned i, unsigned j, struct kept_member *m, const struct spot *t)
{
    const u8 *s = SQUAD(i);
    u32 flags;
    const u8 *record = member_record(s, j, &flags);
    memset(m, 0, sizeof *m);
    m->identity = new_identity();
    m->x = t->x, m->z = t->z, m->y = ground_at(t->x, t->z), m->yaw = t->yaw;
    m->slot = (u8)j, m->body = j == 0;
    m->uflags = seed_unit_flags(s, j, flags);
    m->speed = walk_speed(record, m->uflags);
    m->mounted = t->mounted;
    if (m->mounted)
        seed_ride(m, record[8]);
    pose_seed(m, record);
    m->radius2 = seed_radius2(m);
    seed_record(s, j, m->rec);
    motion_lengths(pe_set_of(record[7]), m->L);
    m->tx = t->sx, m->tz = t->sz;
    {
        float w[4] = {m->x, m->y, m->z, 1}, mp[2];
        to_map(mp, w);
        memcpy(m->requested, mp, sizeof mp);
        m->wpx = mp[0], m->wpz = mp[1];
    }
}

/** Sets m walking toward a world x, z. */
static void head_for(struct kept_member *m, float x, float z)
{
    float direction[4] = {x - m->x, 0, z - m->z, 0}, normalized[4];
    ((void (*)(float *, float *))0x4130a0)(normalized, direction);
    m->input = m->path = 1;
    /* handover passes these to 0x408110, which normalizes them itself. */
    m->raw_x = direction[0], m->raw_z = direction[2];
    m->mvx = normalized[0], m->mvz = normalized[2];
}

/** The path step of a think (0x44C8D0) toward t: sets the route, the waypoint and the move vector. body is the posed
    position. Call it inside a query batch, as the planner writes the game's caches. */
static void decide_route(struct kept_member *m, const struct spot *t, const float *body)
{
    float p[4] = {m->x, m->y, m->z, 1}, tw[4] = {t->x, t->y, t->z, 1}, g[4] = {t->x, t->y, t->z, 1};
    float pm[2], tm[2];
    m->input = 0, m->tx = t->x, m->tz = t->z;
    u8 prior_path = m->path;
    m->path = 0;
    to_map(pm, body), to_map(tm, tw);
    float destination[2];
    memcpy(destination, m->rec, sizeof destination);
    if (invalidated(m->requested, tm, destination))
        m->bit2 = 0;
    m->refresh |= m->requested[0] != tm[0] || m->requested[1] != tm[1];
    memcpy(m->requested, tm, sizeof tm);
    if (!on_grid(pm) || !on_grid(tm)) {
        return;
    }
    if (m->refresh && !m->bit2) {
        if (!((int (*)(u8 *, float *, float *))0x4aa1a0)(m->rec, pm, tm)) {
            return;
        }
        m->bit2 = 1, m->bit8 = 0;
    } else if (m->refresh && !((int (*)(u8 *, float *))0x4aa4e0)(m->rec, tm)) {
        /* 0x44C8D0 returns here before it writes unit+0x7D. */
        m->path = prior_path;
        m->bit2 = 0;
        return;
    }
    m->refresh = 0;
    if (reached(p, tw, m->radius2)) {
        m->bit2 = 0;
        return;
    }
    if (tm[0] == m->wpx && tm[1] == m->wpz)
        m->bit8 = 0;
    else {
        float wp[2] = {m->wpx, m->wpz};
        to_world(g, wp);
        if (!m->bit8 || reached(p, g, m->radius2)) {
            float out[2] = {0, 0};
            if (!((int (*)(u8 *, float *))0x4aa220)(m->rec, out))
                m->bit2 = 0, m->refresh = 1;
            else {
                m->bit8 = 1;
                if (out[0] != 0 && out[1] != 0) {
                    m->wpx = out[0], m->wpz = out[1];
                    to_world(g, out);
                }
            }
            if (reached(p, g, m->radius2)) {
                return;
            }
        }
    }
    head_for(m, g[0], g[2]);
}

/** Turns m toward goal with the game's 0x407230, on a private actor. fixed: turns in place, not about the body. */
static void turn_member(struct walk_scratch *scratch, struct kept_member *m, float goal, float rate, int fixed)
{
    u8 *actor = scratch->actor, *entry = scratch->entry;
    RWORD(entry, 0x1c) = m->motion_flags;
    RP(actor, 0x18cc) = entry;
    *(float *)(actor + 0x40) = m->x;
    *(float *)(actor + 0x48) = m->z;
    *(float *)(actor + 0x54) = m->yaw;
    *(float *)(actor + 0x80) = fixed ? 0 : m->pivot_x;
    *(float *)(actor + 0x88) = fixed ? 0 : m->pivot_z;
    *(float *)(actor + 0x18f4) = goal;
    *(float *)(actor + 0x18ec) = rate;
    const float periods = 1;
    __asm__ volatile("pushl %0; call *%1; add $4, %%esp"
                     :
                     : "m"(periods), "r"(0x407230), "S"(actor)
                     : "eax", "ecx", "st", GAME_CALL_CLOBBERS);
    m->yaw = *(float *)(actor + 0x54);
    m->x = *(float *)(actor + 0x40);
    m->z = *(float *)(actor + 0x48);
}

/* 0x4089E0 first moves the root to the posed body (0x405670). */
static void change_origin(struct kept_member *m, int fixed)
{
    if (fixed)
        return;
    m->x += m->pivot_x;
    m->z += m->pivot_z;
}

static void displace_member(struct kept_member *m, float pace, float mvx, float mvz)
{
    float fs, fc, dx, dz, own = m->in_step ? 0 : m->speed, step = own > pace ? own : pace;
    sin_cos(m->yaw, &fs, &fc);
    /* 0x408660 moves along the facing until that matches the move vector. */
    float dot = mvx * fs + mvz * fc;
    if (__builtin_fabs(dot) < *(const double *)0x6ce5e8)
        dx = fs, dz = fc;
    else
        dx = mvx, dz = mvz;
    m->x += dx * step, m->z += dz * step;
}
/** The forward vector of a yaw, and the yaw 0x447080 reads back from it. */
struct facing {
    float fx, fz, target;
};
static struct facing facing_of(float yaw)
{
    struct facing f;
    sin_cos(yaw, &f.fx, &f.fz);
    f.target = atan2_x87(f.fx, f.fz);
    return f;
}
/** The turn of a member that stands (0x447080): after the think, before the step. One with an opponent turns to him,
    another follower to lead, another officer to guard. */
static void unit_turn(const u8 *s, struct kept_member *m, const struct facing *opponent, const struct facing *lead,
                      const struct facing *guard)
{
    /* The turn's impulse lasts one step more (0x4486D0). */
    if (m->c0 & 0x10)
        m->c0 = (m->c0 & ~0x10u) | 0x20;
    else if (m->c0 & 0x20)
        m->c0 &= ~0x20u, m->input = 0;
    if (m->mounted || m->uflags & (0x8400 | 0x2000 | 0x200000 | 0x800) || m->path)
        return;
    const struct facing *f = opponent ? opponent : lead;
    if (!opponent && m->uflags & 0x180) {
        /* An officer turns only under the guard orders 3 and 4 (0x447080). */
        if ((s[0x79] != 3 && s[0x79] != 4) || !m->body)
            return;
        f = guard;
    }
    float fx = f->fx, fz = f->fz;
    float target = f->target, yaw = m->yaw, twopi = (float)*(const double *)0x6ce448;
    float d = target - yaw;
    if (d > (float)*(const double *)0x6ce440)
        d -= twopi;
    else if (d < (float)*(const double *)0x6ce450)
        d += twopi;
    float a = __builtin_fabsf(d), st = (float)*(const double *)0x6d1af0, turned = target;
    if (st < a) {
        turned = yaw + (d > 0 ? st : -st);
        if (turned > (float)*(const double *)0x6ce440)
            turned -= twopi;
        else if (turned <= (float)*(const double *)0x6ce450)
            turned += twopi;
    }
    if (a <= (float)*(const double *)0x6ce520) {
        m->yaw = turned;
        return;
    }
    m->ivx = fx, m->ivz = fz, m->c0 |= 0x10;
}
/** Steps m, at its own speed or by pace, whichever is farther. fixed: it only turns and animates. */
static void step_member(struct walk_scratch *scratch, struct kept_member *m, float pace, int fixed)
{
    int impulse = !m->input && (m->c0 & 0x30);
    float mvx = impulse ? m->ivx : m->mvx, mvz = impulse ? m->ivz : m->mvz;
    if (!m->input && !impulse) {
        if (m->state) {
            change_origin(m, fixed);
            m->state = 0;
        }
        return;
    }
    float goal = atan2_x87(mvx, mvz);
    if (!m->state) {
        /* The chooser (0x41A790) picks the run start by the angle, and 0x4089E0 turns to the move vector at once
           (0x40915D). The step itself is skipped (0x412280). */
        double a = ((float (*)(float, float))0x402850)(goal, m->yaw), fa = __builtin_fabs(a);
        m->motion = fa <= *(const double *)0x6ce4c8 ? 1 : fa <= *(const double *)0x6ce4c0 ? (a < 0 ? 3 : 4) : 2;
        change_origin(m, fixed);
        float yaw = m->yaw + (float)a;
        if (yaw > (float)*(const double *)0x6ce440)
            yaw -= (float)*(const double *)0x6ce448;
        else if (yaw <= (float)*(const double *)0x6ce450)
            yaw += (float)*(const double *)0x6ce448;
        m->yaw = yaw;
        m->state = 1, m->start_frame = 0;
        return;
    }
    if (m->state == 1) {

        /* Past the last frame the run starts at frame 0 (0x40D3A0) and moves in the same step, without the turn. */
        m->start_frame++;
        float L = m->L[m->motion];
        if (L < 0 || (float)(int)(m->start_frame + 1 / 1024.f) > L) {
            change_origin(m, fixed);
            m->state = 2, m->run_frame = 0;
            if (!fixed)
                displace_member(m, pace, mvx, mvz);
        } else
            turn_member(scratch, m, goal, *(const float *)0x6ce72c, fixed);
        return;
    }
    turn_member(scratch, m, goal, *(const float *)0x6ce558, fixed);
    if (!fixed)
        displace_member(m, pace, mvx, mvz);
    /* The run loops to frame - (last + 1), or to 0 when a step is longer than the clip (0x40D3A0). */
    if (m->L[5] >= 0) {
        m->run_frame++;
        if ((float)(int)(m->run_frame + 1 / 1024.f) > m->L[5])
            m->run_frame = m->L[5] < 1 ? 0 : m->run_frame - (m->L[5] + 1);
    }
}

/** Where the leader's root is now, world units: moved from where it stood by as much as the squad's drawn position
    moved. */
static void body_position(unsigned i, const struct kept *k, float *out)
{
    const u8 *s = SQUAD(i);
    float ax = *(const float *)(s + 0x30) + k->drawn[0], az = *(const float *)(s + 0x34) + k->drawn[1];
    if (k->seeded) {
        float anchor[2] = {ax, az}, pos[4];
        to_world(pos, anchor);
        out[0] = pos[0], out[1] = pos[1], out[2] = pos[2];
        return;
    }
    float anchor[2] = {ax, az}, pos[4];
    to_world(pos, anchor);
    out[0] = k->bx + (pos[0] - k->wx);
    out[2] = k->bz + (pos[2] - k->wz);
    out[1] = ax == k->ax && az == k->az ? k->by : ground_at(out[0], out[2]);
}
/** Drops m's plan, with its waypoint on map point p, as a spawn there does (0x440340): the next think plans from p. A
    waypoint kept from before the body moved could lie behind it and turn it backward. */
static inline void restart_route_at(struct kept_member *m, const float *p)
{
    m->wpx = p[0], m->wpz = p[1], m->bit2 = 0, m->bit8 = 0;
}
/** For how many steps something that his way does not allow for holds a man up before he waits for a change. */
#define HELD_UP 60.f
/** Keeps member m of k with his squad: he stands within his arrival radius of his spot t, and past it goes there round
    what is in the way. */
static void follow_squad(const struct kept *k, struct kept_member *m, const struct spot *t, unsigned now)
{
    float here[2], at[3] = {m->x, m->y, m->z}, spot[3] = {t->x, t->y, t->z};
    const float *mover = m->found == WAY_SHUT ? spot : at;
    float x = m->way[0] - mover[0], z = m->way[1] - mover[2];
    int arrived = reached(at, spot, m->radius2), look = 0;
    to_map(here, at);
    restart_route_at(m, here);
    m->tx = t->x, m->tz = t->z;
    to_map(m->requested, spot);
    if (arrived)
        m->held = m->blocked = m->found = 0;
    /* The squad marches slower than its men run (0x439820): one who has caught up would stop and start all the time. */
    m->in_step = !m->body && arrived && m->input && m->state &&
                 k->march[0] * k->march[0] + k->march[1] * k->march[1] > 1.f;
    if (m->found == WAY_STRAIGHT)
        look = m->blocked;
    else if (m->found == WAY_SHUT)
        look = m->way_generation != stage_generation() || x * x + z * z > 200.f * 200.f;
    else
        look = m->found == WAY_UNSURE || now - m->looked >= (x * x + z * z < AT_WAY * AT_WAY ? 4 : 32);
    if (m->held > HELD_UP) {
        m->way[0] = t->x, m->way[1] = t->z;
        m->found = WAY_SHUT, m->held = 0, m->way_generation = stage_generation();
    } else if (look) {
        spot[1] = ground_at(t->x, t->z);
        m->found = look_for_way(at, spot, m->way), m->looked = now, m->blocked = 0;
        m->way_generation = stage_generation();
    }
    m->along = m->in_step || (!arrived && (m->found == WAY_STRAIGHT || m->found == WAY_ROUND));
    m->input = m->path = m->refresh = m->along;
    if (m->in_step)
        head_for(m, m->x + k->march[0], m->z + k->march[1]);
    else if (m->along && m->found == WAY_STRAIGHT)
        head_for(m, t->x, t->z);
    else if (m->along)
        head_for(m, m->way[0], m->way[1]);
}
/** If the march is crossing a closed cell, aim for the next open ground within one script sector (0x4EA6B0).
    The route to it still has to pass the ground sweeps. */
static int ahead_of_squad(const struct kept *k, struct spot *place)
{
    float dx = k->march[0], dz = k->march[1], speed = __builtin_sqrtf(dx * dx + dz * dz);
    float map[2], point[4] = {place->x, place->y, place->z, 1};
    if (speed <= 1)
        return 0;
    to_map(map, point);
    if (cell_open(map))
        return 0;
    for (float ahead = WAY_STEP; ahead <= 5000.f; ahead += WAY_STEP) {
        point[0] = place->x + dx * (ahead / speed), point[2] = place->z + dz * (ahead / speed);
        to_map(map, point);
        if (cell_open(map)) {
            place->x = point[0], place->z = point[2];
            return 1;
        }
    }
    return 0;
}
/** Walks an astray leader back to the squad position. Returns 0 when he is there. */
static int rejoin_squad(struct kept *k, struct kept_member *m, unsigned now)
{
    struct spot place = {.x = k->place[0], .y = m->y, .z = k->place[2]};
    int ahead = ahead_of_squad(k, &place);
    follow_squad(k, m, &place, now);
    if (ahead || m->along || m->found != WAY_STRAIGHT)
        return 1;
    m->astray = 0, k->pox = m->x - place.x, k->poz = m->z - place.z;
    return 0;
}
/** Brings a squad's march up to date after a step in which it went x, z. */
static void march_on(struct kept *k, float x, float z)
{
    k->march[0] += (x - k->march[0]) / 8, k->march[1] += (z - k->march[1]) / 8;
}
/** Puts the leader on the squad position, plus its push-apart offset, and sets marches while the march carries it. Its
    own steering only turns it, unless it is astray. */
static void step_body(unsigned i, struct kept *k, struct kept_member *m, unsigned now)
{
    const u8 *s = SQUAD(i);
    float ax = *(const float *)(s + 0x30), az = *(const float *)(s + 0x34), moved[2] = {0, 0};
    if (!k->body_seen || ax != k->pax || az != k->paz || k->drifts) {
        float p[3];
        body_position(i, k, p);
        if (m->mounted)
            p[0] -= m->pivot_x, p[2] -= m->pivot_z;
        if (k->body_seen)
            moved[0] = p[0] - k->place[0], moved[1] = p[2] - k->place[2];
        k->body_seen = 1, k->pax = ax, k->paz = az;
        memcpy(k->place, p, sizeof p);
        p[0] += k->pox, p[2] += k->poz;
        if (!m->astray) {
            if (__builtin_fabsf(p[0] - m->x) > .01f || __builtin_fabsf(p[2] - m->z) > .01f) {
                float w[4] = {p[0], p[1], p[2], 1}, mp[2];
                to_map(mp, w);
                restart_route_at(m, mp);
                m->body_move = now;
            }
            m->x = p[0], m->z = p[2];
            m->y = wall_top(s, p[0], m->before[1], p[2], p[1]) ? m->before[1] : p[1];
        }
    }
    m->marches = m->astray || (m->body_move && now - m->body_move <= 1);
    march_on(k, moved[0], moved[1]);
}

static void reseed(unsigned i, struct kept *k, unsigned now)
{
    const u8 *s = SQUAD(i);
    memset(k, 0, sizeof *k);
    forget_squad(i);
    k->tick = now, k->leader = RWORD(s, 8), k->troop = RWORD(s, 12), k->seeded = 1;
}
