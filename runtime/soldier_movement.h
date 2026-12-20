/* Where the game will spawn each member of a dormant squad.

   spawn_squad 0x440850 gives each member a unit, sets its flags (0x440A..0x440BCA)
   and calls init_squad_member 0x440340, which anchors it (0x440658), takes the
   height there (get_stage_map_height 0x4AC3C0) and calls
   apply_formation_offset 0x44C210(unit, &pos, squad+0x20, 0). That function
   reads only the unit's slot (+0x7F), flags (+0xBC: 0x2000 and 0x1000) and cast
   record (+0x68), rotates the table offset (0x442A40), clamps negative
   coordinates to 5, and keeps the slot only when the cell test 0x4AE3A0 and the
   45-unit sweep 0x51FE80 from the anchor both pass; otherwise the member stays
   on the anchor. member_spot() builds those three unit fields the way the spawn
   would and runs the stock function itself, so the table, the rotation, the
   clamp and both tests are the game's own code.

   The height lookup 0x4AC3C0 and the sweep 0x51F790 write only their query
   workspace (the cell list and query record at 0xC252B0..0xC25868 and the
   visited-object bitmap 0x9B4280, 0x500 bytes). Those are saved and restored around each call, so the game's state
   after the call is the state before it.

   Anchor: stock places ordinary squads at their nav cell centre (squad+0x46,
   +0x47 times 1000 plus 500). Ordinary squads spawn at
   its exact position: squad+0x30, which is continuous (the leader's body on
   field, the off-field march's progress off field). squad+0x28 is not: it is
   committed only from a walkable cell and at the end of a long leg (0x436520,
   0x438F10). The hook at 440658 selects +0x30 for ordinary spawns. */

#define SAVE_A 0xC252B0u
#define SAVE_A_END 0xC25870u
#define SAVE_B 0x9B4280u
#define SAVE_B_END 0x9B4780u
static u8 saved_a[SAVE_A_END - SAVE_A], saved_b[SAVE_B_END - SAVE_B];

/* The query workspaces the height lookup and the sweeps write (above). Inside
   a batch (walk_tick: begin_batch .. end_batch) the batch saved them once and
   restores them once at its end, so the calls in between do nothing. */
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

/* The field path planner (find_field_path_and_step 0x4AA1A0, try_field_path
   0x4AA4E0, ai_path_follow_counter 0x4AA220; all cdecl on a 0x30-byte path
   record, unit+0x38 for a live unit) keeps its search on its own stack. Beyond
   the record and the query workspaces it writes only the field map's
   direct-line cache (test_direct_path 0x4AC9C0 with flags 3, through 0x4A7F70):
   64 entries of 0x20 bytes at [map+0x108], the 0x57-byte hash buckets at
   [map+0x10C] and the LRU bytes map+0x110/+0x111, map = [0x89AC70]. Those are
   saved and restored around every walk-back think (purity_test, modes 4/5). */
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

/* get_map_position_2d 0x4AC400 (map xz from a world vec) and
   get_stage_map_height 0x4AC3C0 (world vec4 from map xz). */
static void to_map(float *map, const float *world)
{
    ((void (*)(float *, const float *))0x4ac400)(map, world);
}
static void to_world(float *world, const float *map)
{
    ((void (*)(float *, const float *))0x4ac3c0)(world, map);
}
static void sin_cos(float angle, float *s, float *c)
{
    ((void (*)(float, float *, float *))0x412cb0)(angle, s, c);
}
/* atan2(y, x) on the x87 (fpatan), as the CRT's 0x69C9DA computes it. */
static float atan2_x87(float y, float x)
{
    float r;
    __asm__("fpatan" : "=t"(r) : "0"(x), "u"(y) : "st(1)");
    return r;
}

/* sweep_sphere_clear 0x51F790: esi = from, ebx = to (world vec4), cdecl
   (radius, mode); nonzero when clear. 0x51FE80 is this at 45.0, mode 0. */
static int sweep_clear(const float *from, const float *to, float radius)
{
    int r;
    u32 bits;
    memcpy(&bits, &radius, 4);
    __asm__ volatile("push $0\n\tpush %3\n\tcall *%4\n\tadd $8, %%esp"
                     : "=a"(r)
                     : "S"(from), "b"(to), "r"(bits), "r"(0x51f790)
                     : "ecx", "edx", "cc", "memory");
    return r;
}

struct spot {
    float x, y, z;
    u32 flags;       /* the unit flags 0x44C210 reads */
    u8 rejected;     /* the stock slot failed a test */
    u8 mounted;
    u8 running;      /* that walker is in its run start or run */
    u8 placed_off;   /* refused, placed on a candidate spot */
    u8 stood;        /* root already includes the sampled height */
    float yaw;       /* the member's facing: squad+0x20, or its kept facing */
    float frame_off; /* added to the idle clock: the kept idle frame */
    float sx, sz;    /* the stock 0x44C210 result, before looking for a nearby open spot */
    u16 motion;      /* a running walker's motion: 1-4 its run start, 5 the run; a busy member's own */
    u8 busy;         /* the member plays out the motion it had at the despawn (soldier_pose.h pe_busy) */
    float mframe;    /* and that motion's frame (motion 5: unwrapped, soldier_pose.h wraps it) */
};

/* spawn_squad: the record a member is cast from and the flags its unit gets
   that decide the formation kind. */
static const u8 *member_record(const u8 *s, unsigned j, u32 *flags)
{
    const u8 *leader = RP(s, 8);
    short with_leader = *(const short *)(s + 0x4e);
    unsigned count = s[0x74] + 1u;
    if (count > 13)
        count = 13;
    /* bVar8: only the leader's turn (with a leader record) can set it. */
    int large = 0;
    if (with_leader >= 1 && (RWORD(leader, 0x20) & 0xfc)) {
        int index = ((int)leader - (int)RWORD(0x9c8fd0, 0)) / 0x24, size;
        __asm__ volatile("call *%1" : "=a"(size) : "r"(0x43d380), "a"(index) : "ecx", "edx", "cc", "memory");
        large = (unsigned)(size * 4 / 5) <= count;
    }
    const u8 *record = member_cast(s, j);
    u32 f = 0;
    if ((RWORD(record, 0x20) & 0xfc) && large)
        f |= 0x2000;
    /* init_squad_member 0x4404CE: a 0x19 == 1 record sets bit 12 (no 0x60 unit). */
    if (record[0x19] == 1)
        f |= 0x1000;
    *flags = f;
    return record;
}

static void spawn_anchor(const u8 *s, float *x, float *z)
{
    *x = *(const float *)(s + 0x30), *z = *(const float *)(s + 0x34);
}

/* A refused member: the
   stock slot failed the cell bit or the 45-unit sweep, and stock would spawn
   him on the anchor, inside the officer. Candidates P = anchor + d (cos t,
   sin t): t the slot's bearing, then +-15 degrees up to +-90; d from
   min(|slot - anchor|, R - 1) down to 101 in steps of 25, R the arrival
   radius (0x44BB20: 300, 100 with unit flag 0x8000). Ordered by distance to
   the slot, ties in that t order. The first that passes the movement sweep
   (0x51F790 at radius 50, mode 0, from the anchor at the anchor's height),
   stands over 100 (two soldiers' radii, push_characters_apart 0x422200) from
   the officer and every member placed before him, and lies inside R of the
   officer. None: the anchor, as stock. The AI's own think (0x44C7F0) still
   refuses the slot and targets the officer, and he stands within R of it. */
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
            int step = (k + 1) / 2 * ((k & 1) ? 1 : -1); /* 0, +15, -15, +30, -30, ... */
            float sn, cs;
            sin_cos(bearing + step * 0.2617993877991494f, &sn, &cs);
            float x = anchor[0] + d * cs, z = anchor[2] + d * sn;
            c[n++] = (struct cand){x, z, (x - slot[0]) * (x - slot[0]) + (z - slot[2]) * (z - slot[2]), k};
        }
    for (unsigned a = 1; a < n; a++) /* stable: ties keep generation (t) order within one d */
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
            continue;                   /* (c) inside R of the officer */
        int apart = o2 > 100.f * 100.f; /* (b) */
        for (unsigned m = 1; m < j && apart; m++) {
            float ax = c[a].x - prior[m].x, az = c[a].z - prior[m].z;
            apart = ax * ax + az * az > 100.f * 100.f;
        }
        if (!apart)
            continue;
        if (!sweep_clear(anchor, p, 50.f))
            continue; /* (a) */
        out[0] = c[a].x, out[1] = c[a].z;
        return 1;
    }
    return 0;
}

/* Member j's formation spot. prior: members 0..j-1 of the same squad, from
   this function (the refused rule needs them). */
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
    /* Rejected: the table moves the member but the spawn keeps the anchor. */
    if (j) {
        u32 kind = (r.flags & 0x2000) ? 0 : (r.flags >> 12) & 1;
        if (r.flags & 0x2000) {
            u32 f = RWORD(record, 0x20);
            kind = (f & 4) ? 3 : (f & 0x20) ? 5 : ((f & 0x80) | 0x100) >> 6;
        }
        const float *o = ((const float *(*)(int, int))0x442a40)(kind, j - 1);
        r.rejected = (o[0] || o[1]) && pos[0] == base[0] && pos[2] == base[2];
        if (r.rejected) {
            /* The slot 0x44C210 tested (its rotation and clamp). */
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
    /* 0x43FDB4 refuses horses on flagged cells. Only stock reserves a horse. */
    if (requests_mount(s, j, RWORD(record, 0x20), BATTLE_FLAGS)) {
        float placed[4] = {r.x, pos[1], r.z, 1};
        r.mounted = !CELL_FLAG(placed, 8);
    }
    restore_query();
    return r;
}

/* Members 0..last of squad i, in slot order. */
static void formation_upto(unsigned i, unsigned last, struct spot *out)
{
    for (unsigned j = 0; j <= last && j < 13; j++)
        out[j] = member_spot(i, j, out);
}

/* ---- What a despawn keeps, and the walk back to formation ---------------- */
/* despawn_squad 0x43EA70 frees every member (0x4444A0) and keeps only the
   squad's own position and facing, so a respawn rebuilt each member on its
   formation slot, wherever the soldier stood. Keep each member's position,
   facing and idle frame instead, numbered in slot order the way spawn_squad
   numbers the respawned members (0, 1, ...). The distant figure and the next
   spawn read it through the same function, and the next spawn
   of the squad consumes it.

   The squad's body (the member that was its leader unit) is the squad: off
   field the squad's position squad+0x30 is the leader, moved only by the
   off-field march (0x438F10) or a warp (0x43ADF0). It keeps its offset from
   +0x30 (the root offset, actor+0x40 against +0xC0), with the stock slot
   tests and the squad position as the fallback, and faces the squad's heading
   once the squad moves.

   Every other member walks back by the stock follower's rule, advanced by walk_tick
   once per game tick from the army layer, never from the draw:
   - target: its formation spot (member_spot, from the squad's current
     position and heading), as set_formation_follow_target 0x44C7F0 targets
     the leader's body plus the slot;
   - think (each 60 Hz period; stock thinks every 1-4, the one non-stock
     choice): ai_follow_path_step 0x44C8D0 with the stock planner on the
     member's own kept path record: plan (0x4AA1A0), retarget (0x4AA4E0, which
     replans when the target leaves the old goal's cell or moves over 1000),
     waypoints (0x4AA220); no input when within the arrival radius of the
     target (0x44BB20: 300, 100 for 0x8000, 600 mounted) or of a fresh
     waypoint, or when no path is found;
   - step (each tick, distances times 60 / rate): from rest a frozen step,
     then the run start (motion 1, 2, 3 or 4 by the angle to the move vector,
     L + 1 frames with no displacement, turning 3 degrees a period), then the
     run (motion 5: turn 10 degrees a period, advance speed along the facing,
     or along the move vector within 0.99999); the stop is immediate;
   - speed: init_soldier_stats 0x440010 from the member's cast record.
   No LCG roll: on a stop stock rolls an idle variant (0x41B69E); the member
   keeps motion 0 and its kept idle frame offset, which the next spawn seeds. */
struct kept_member {
    unsigned identity;
    float x, y, z, yaw, frame_off;
    /* the walk back */
    u8 body, state, motion, moved, input, bit2, bit8, arrived;
    float L[6]; /* get_motion_last_frame of motions 1-5 (index 1-5); -1 unknown */
    float start_frame, speed, radius2, mvx, mvz, tx, tz;
    float before[3]; /* root before this tick's motion and pushes */
    float pivot_x, pivot_z; /* posed body relative to the root before the step */
    u32 motion_flags;
    float raw_x, raw_z;
    float requested[2]; /* previous goal in map coordinates, independent of path destination */
    u8 refresh, mounted;
    float wpx, wpz;  /* the waypoint, map xz (unit+0x30) */
    u8 rec[0x30];    /* the path record (unit+0x38) */
    u32 uflags;      /* unit+0xBC */
    u32 body_move;   /* the body: the tick the squad position last moved it */
    u8 path;         /* unit+0x7D == 1: its think left it on a path (ai_follow_path_step) */
    u32 c0;          /* unit+0xC0 bits 0x10/0x20: the follower turn's impulse (0x447080, 0x4486D0) */
    float ivx, ivz;  /* the impulse's move vector (+0x188C): the leader's forward */
    u8 slot;         /* unit+0x7F: its formation slot, as 0x44C210's swap leaves it */
    float run_frame; /* motion 5's frame +0x18D8 (advance_motion_frame 0x40D3A0), for the draw and the spawn */

    struct pe_busy busy; /* the motion it was busy in at the despawn, played out (soldier_pose.h) */
};
struct kept {
    u32 tick, leader, troop, n;
    float ax, az, yaw; /* squad+0x30 as the despawn writes it (map space), squad+0x20 */
    float wx, wz;      /* that position in world space (0x4AC3C0) */
    u32 seeded;        /* walkers seeded from the formation (no despawn record) */
    float bx, by, bz;  /* the body (leader) where it stood at the despawn */
    float pax, paz;    /* squad+0x30 when the body last looked; body_seen once it has */
    u32 body_seen;
    float pox, poz; /* the body's push-apart offset from body_position */
    struct kept_member m[13];
};

static struct kept kept[SQUADS];
static u32 initializing = ~0u, kept_last_tick;
enum { WALK_SPAWNED, WALK_REPLACED };

/* A new stage or a restored battle invalidates private motion and actor ownership. */
static void clear_owners(void);
static void forget_targets(void);
static void forget_kept(void)
{
    memset(kept, 0, sizeof kept);
    forget_body_samples();
    memset(bindings, 0, sizeof bindings);
    clear_owners();
    initializing = ~0u, kept_last_tick = 0;
    forget_targets();
}

static void kept_epoch(unsigned now)
{
    if (now < kept_last_tick)
        forget_kept();
    kept_last_tick = now;
}

/* init_soldier_stats 0x440010 (0x4400DC-0x44011C): unit+0x90. */
static float walk_speed(const u8 *record, u32 flags)
{
    short s16 = *(const short *)(record + 0x16);
    double v;
    if (!(flags & 0x208000))
        v = (double)((record[6] == 0x50 ? s16 : s16 / 3) + 0x50) * *(const double *)0x6ce890;
    else
        v = (double)s16 * *(const double *)0x6ce890;
    float f = (float)v;
    return f < 1.f ? 1.f : f > *(const float *)0x6ce83c ? *(const float *)0x6ce83c : f;
}

/* unit_reached_move_target 0x44BB20: the squared arrival radius. */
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

/* The last frame of motions 1-4 (the run starts) of motion set `set`, as
   get_motion_last_frame 0x4031A0 returns it while that motion is current
  : the set's table [0x8F3048 + set*0x14D8 + 8],
   36 bytes an entry; the subrecord's byte +6 when its flag 0x800000 is set,
   else the clip's frames (0x4BE400) - 1, capped by the entry's byte +0x10
   unless 0xFF. The clip: bit 30 of entry+0x20 -> 0x9ABFE8[idx], bit 31 ->
   0x8F40D8[set*0x536 + idx], else 0x8F30D8[set*0x536 + idx], idx = entry+2. */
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
/* Hook at despawn_squad's entry, while the members still have actors. */
static void note_leave(struct frame *f)
{
    u8 *s = *(u8 **)(f->esp + 4);
    unsigned off = (unsigned)(s - SQUAD(0)), i = off / 0x88, now = *(u32 *)0x9d12d4;
    if (off % 0x88 || i >= SQUADS)
        return;
    kept_epoch(now);
    struct kept *k = kept + i;
    unsigned leader = RWORD(s, 0x14), steps = 0;
    if (leader >= 222 || !RP(UNIT(leader), 0x14))
        return;
    *k = (struct kept){now, RWORD(s, 8), RWORD(s, 12), 0};
    float anchor[2], pos[4];
    to_map(anchor, (const float *)(RP(UNIT(leader), 0x14) + 0xc0));
    k->ax = anchor[0], k->az = anchor[1];
    k->yaw = *(const float *)(s + 0x20);
    memcpy(saved_b, (void *)SAVE_B, sizeof saved_b);
    to_world(pos, anchor);
    memcpy((void *)SAVE_B, saved_b, sizeof saved_b);
    k->wx = pos[0], k->wz = pos[2];
    /* Compact survivors in identity order. Preserve their current formation
       slots independently, including duplicate slots and gaps. */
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
        m->pivot_x = *(float *)(a + 0x80), m->pivot_z = *(float *)(a + 0x88);
        m->slot = u[0x7f]; /* the live slot, swaps and gaps included: the spawn hands it back */
        cast = member_cast(s, nj);
        int idle = cast && RP(a, 0xe98) && RP(a, 0x18cc) && motion_index(a) == 0;
        m->motion_flags = RP(a, 0x18cc) ? RWORD(RP(a, 0x18cc), 0x1c) : 0;
        float frame = *(const float *)(a + 0x18d8);
        m->frame_off = idle ? frame - idle_frame(now, i, nj) : 0;
        m->mounted = linked_horse(a) != NULL;
        if (!m->mounted)
            pe_busy_capture(a, &m->busy, now); /* busy: a motion past the run (> 5), played out to idle */
        unsigned id = unit_index(u, i);
        m->identity = id < NO_MEMBER ? bindings[(u - UNIT(0)) / 0xd0].identity : new_identity();
        if (RP(a, 0xe98) && RP(a, 0x18cc)) {
            unsigned motion = motion_index(a);
            if (motion >= 1 && motion <= 5) {
                m->state = motion == 5 ? 2 : 1;
                m->motion = motion;
                m->start_frame = m->run_frame = frame;
            }
        }
        /* The walk back: the live unit's own speed inputs, radius and path state. */
        m->body = u == UNIT(leader);
        m->tx = *(float *)(u + 0x20), m->tz = *(float *)(u + 0x28);
        m->speed = *(const float *)(u + 0x90);
        m->radius2 = arrival_radius2(u);
        m->uflags = RWORD(u, 0xbc);
        memcpy(m->requested, u + 0x18, sizeof m->requested);
        m->refresh = !!(RWORD(u, 0xc0) & 4);
        memcpy(m->rec, u + 0x38, sizeof m->rec);
        m->wpx = *(const float *)(u + 0x30), m->wpz = *(const float *)(u + 0x34);
        m->bit2 = !!(RWORD(u, 0xc0) & 2), m->bit8 = !!(RWORD(u, 0xc0) & 8);
        /* The follower turn's state: unit+0x7D, the impulse bits and their vector. */
        m->input = u[0x7d] == 1 && RWORD(a, 0xedc) != 0;
        m->mvx = *(float *)(a + 0x188c), m->mvz = *(float *)(a + 0x1894);
        m->raw_x = m->mvx, m->raw_z = m->mvz;
        m->path = u[0x7d] == 1, m->c0 = RWORD(u, 0xc0) & 0x30;
        m->ivx = *(const float *)(a + 0x188c), m->ivz = *(const float *)(a + 0x1894);
        /* The run-start lengths of the actor's motion set (actor+0xE98, +0x1C). */
        if (RP(a, 0xe98))
            motion_lengths(RP(a, 0xe98)[0x1c], m->L);
        else
            for (unsigned mo = 1; mo < 6; mo++)
                m->L[mo] = -1;
        if (m->body) {
            k->bx = m->x, k->by = m->y, k->bz = m->z;
        }
    }
}

/* Only ordinary formations have both the gameplay and rendering records
   needed by the private movement pass. Other units retain native activation. */
static int formation_supported(const u8 *s)
{
    const u8 *leader = RP(s, 8), *troop = RP(s, 12);
    return s[116] <= 12 && s[119] <= 2 && !(RWORD(s, 132) & 0x20000) && leader && leader[6] < 146 &&
           ((!s[116] && *(const short *)(s + 0x4e) >= 1) || (troop && troop[6] < 146));
}

/* 440964 is reachable only after every ordinary reservation succeeded.
   Initialization borrows the record. Only 440C49 publishes a live squad. */
static void begin_spawn(const u8 *s, u32 caller)
{
    kept_epoch(*(u32 *)0x9d12d4);
    /* The saved-battle loader repositions the leader after spawning. Leave
       that entire call to the game, including its original publication. */
    initializing = caller != 0x4419c9 && formation_supported(s) ? (unsigned)(s - SQUAD(0)) / 0x88 : ~0u;
}
static void retire_squad(const u8 *s, unsigned reason)
{
    unsigned i = (unsigned)(s - SQUAD(0)) / 0x88;
    if (i >= SQUADS)
        return;
    struct kept *k = kept + i;
    k->tick = k->n = 0;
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

/* The idle frame a figure shows and a spawned actor starts at. */
static float member_idle(float offset, unsigned now, unsigned i, unsigned j, unsigned length)
{
    float frame = idle_at_length(now, i, j, length) + offset;
    while (frame >= length)
        frame -= length;
    while (frame < 0)
        frame += length;
    return frame;
}

static float spot_frame(const struct spot *p, unsigned now, unsigned i, unsigned j)
{
    return member_idle(p->frame_off, now, i, j, pe_idle_length(i, j));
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

/* ---- Every distant member walks -------------------------------
   Once its squad is off field, every member of a squad the distant pass can
   draw has walker state: seeded from the despawn's record (where each soldier
   stood) or, for a squad without one, on its formation spot (member_spot) the
   first tick the squad is off field. From then on the member moves only by the
   stock follower's rule toward the stock follower's target, and the next spawn
   places it where its walker stands. The squad's body (its leader) stays on the
   squad position; it keeps its facing and idle frame and turns toward its
   travel as a running character does. All of it runs in walk_tick, once per
   game tick, never from the draw. */

/* The formation targets of an off-field squad: member_spot for every slot,
   recomputed only when one of its inputs changes. Those are the squad's anchor
   (squad+0x30), heading (+0x20), records (+8, +12), size (+0x74), leader count
   (+0x4E), flag 0x8000 (the refused rule's R), and the stage objects the sweeps
   test (stage_generation below). */
struct targets {
    u32 valid, leader, troop, size, lead_n, sflags, gen;
    float ax, az, yaw;
    struct spot at[13];
    /* the followers' targets (follow_targets), and their inputs */
    u32 aim_valid, aim_gen, aim_leader, aim_troop, aim_size, aim_lead_n;
    float aim_ax, aim_az, aim_yaw;
    float aim[14][2]; /* by slot 1-13 (a live slot can exceed the size; a swap reaches 13) */
};
static struct targets tgt_cache[SQUADS];
static void forget_targets(void)
{
    memset(tgt_cache, 0, sizeof tgt_cache);
}
static u32 stage_gen;
/* The stage objects 0x51F790's object pass tests:
   objects [0x9B4270] (0x74 bytes, [0x9B3780] of them, a fixed set during a
   battle) that are active (+0x65 & 1) and of type 1, 2 or 5 skip a sweep while
   +0x69 & 2; their boxes [0x9B4274] (32 bytes, [0x9B3788] of them) are tested
   by x/z at +0, +8, +0x10, +0x18. Only gimmick and break events write those,
   so a hash of them per tick, compared with the last, says when a sweep's
   answer can have changed; stage_gen counts the changes. */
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
    if (h != stage_hash_last) {
        stage_hash_last = h, stage_gen++;
        forget_body_samples();
    }
}
static u32 stage_generation(void)
{
    return stage_gen;
}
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

/* The stock follower's target (set_formation_follow_target 0x44C7F0): 0x44C210 from the leader's body position
   actor+0xC0 (off field squad+0x30, which the despawn and the on-field write
   back both set from it) rotated by the leader's facing actor+0x54 (off field
   the body's facing); a refused slot keeps the leader's position. Recomputed on a think
   tick when an input changed. */
/* 44C7F0 and 44C8D0 both use the body point. The actor root
   remains the input to arrival and steering. */
static void posed_position(const struct kept_member *m, float out[4])
{
    out[0] = m->x + m->pivot_x, out[1] = m->y, out[2] = m->z + m->pivot_z, out[3] = 1;
}
static const float (*follow_targets(unsigned i, float body_yaw, const struct kept *k))[2]
{
    const u8 *s = SQUAD(i);
    struct targets *c = tgt_cache + i;
    float ax, az, base[4];
    spawn_anchor(s, &ax, &az);
    float anchor[2] = {ax, az};
    save_query();
    /* 0x44C7F0 targets the leader's body plus the slot: the walkers follow the
       body where it is, which push-apart can move off the squad position
       (kept.pox/poz, walk_push). */
    if (k && k->m[0].body) {
        posed_position(k->m, base);
    } else
        to_world(base, anchor);
    ax = base[0], az = base[2];
    u32 lead_n = *(const u16 *)(s + 0x4e), gen = stage_generation();
    if (c->aim_valid && c->aim_ax == ax && c->aim_az == az && c->aim_yaw == body_yaw && c->aim_leader == RWORD(s, 8) &&
        c->aim_troop == RWORD(s, 12) && c->aim_size == s[0x74] && c->aim_lead_n == lead_n && c->aim_gen == gen) {
        restore_query();
        return (const float (*)[2])c->aim;
    }
    c->aim_valid = 1, c->aim_gen = gen, c->aim_leader = RWORD(s, 8), c->aim_troop = RWORD(s, 12);
    c->aim_size = s[0x74], c->aim_lead_n = lead_n, c->aim_ax = ax, c->aim_az = az, c->aim_yaw = body_yaw;
    /* Every slot: a member keeps his live +0x7F (note_leave), which can exceed
       the squad's size once lower slots died, and a swap reaches 13 at most. */
    for (unsigned j = 1; j < 14; j++) {
        u8 unit[0xd0] = {0};
        u32 flags;
        const u8 *record = member_record(s, j < 13 ? j : 12, &flags);
        float v[4] = {base[0], base[1], base[2], 1};
        unit[0x7f] = (u8)j;
        *(u32 *)(unit + 0xbc) = flags;
        *(const u8 **)(unit + 0x68) = record;
        ((void (*)(u8 *, float *, float, int))0x44c210)(unit, v, body_yaw, 0);
        c->aim[j][0] = v[0], c->aim[j][1] = v[2];
    }
    restore_query();
    return (const float (*)[2])c->aim;
}
/* 0x44C210's slot-pair swap (arg 4 != 0), which
   0x44C7F0 asks for on a think while the leader has not reached its own move
   target (0x44BB20 at 0x44C87E-0x44C885). The member's own forward (actor
   +0x70/+0x78, written from its yaw by its last character step, 0x411BA0)
   dotted with the leader's yaw (sin, 0.0, cos; 0x44C28C-0x44C2AD) below 0.0
   (f32 0x6CE3B0, 0x44C2B5) toggles +0x7F to its pair partner by the formation
   kind (0x44C2C2-0x44C2FE, written at 0x44C301); the target then comes from the
   new slot. No memory: a member still facing away swaps back at his next think.
   */
static u32 formation_kind(u32 flags, const u8 *record)
{
    if (!(flags & 0x2000))
        return (flags >> 12) & 1;
    u32 f = RWORD(record, 0x20);
    return (f & 4) ? 3 : (f & 0x20) ? 5 : ((f & 0x80) | 0x100) >> 6;
}
static u8 swapped_slot(u32 kind, u8 slot)
{
    if (kind == 3 || kind == 5)
        return slot <= 1 ? slot : (slot & 1) ? slot - 1 : slot + 1;
    if (kind == 6)
        return slot < 5 ? ((slot & 1) ? slot + 1 : slot - 1) : slot == 5 ? 5 : ((slot & 1) ? slot - 1 : slot + 1);
    return (slot & 1) ? (slot < 12 ? slot + 1 : slot) : slot - 1;
}
static void swap_member(const u8 *s, struct kept_member *m, unsigned j, float lead_yaw)
{
    if (!m->slot)
        return; /* slot 0 returns at 0x44C21D */
    float fx, fz, ls, lc;
    sin_cos(m->yaw, &fx, &fz);
    sin_cos(lead_yaw, &ls, &lc);
    if (!(fx * ls + fz * lc < *(const float *)0x6ce3b0))
        return;
    u32 flags;
    const u8 *record = member_record(s, j < 13 ? j : 12, &flags);
    m->slot = swapped_slot(formation_kind(flags, record), m->slot);
}

/* The member's think target, as think_plain_unit 0x447E30 and
   update_unit_move_target 0x44C080 choose it:
   - squad+0x84 & 0x200: another think (0x45AA50), not modelled: stand;
   - mode 2: the battle think 0x447DA0. With no engaged unit it clears the move
     bits and the member stands. Off field it can engage only through a target
     squad on field (0x44B730): the player radius ((10 - slot)^3 * 0.75 + 300,
     0x44B940) is at most 1050. That case is not modelled (the actions after it
     are rolled); the member stands;
   - the follower 0x44C7F0 when its gate passes (no unit flags 0xC5EC, no squad
     0x4000000, mode 0 or 1);
   - else the squad target: the target squad's +0x30 (on field) or +0x28, the
     point +0x38 (x != 0), the followed squad's +0x30/+0x28 (0x448D50), or none:
     stand (0x447E30 at 0x447F24).
   Returns 0 (stand), 1 (follow) or 2 (squad target in out, map xz). */
static int member_rule(const u8 *s, const struct kept_member *m, float out[2])
{
    if (RWORD(s, 0x84) & 0x200) {
        return 0;
    }
    /* A large-formation follower (unit 0x2000, not an officer) thinks in 0x447F50,
       which outside squad mode 2 clears unit+8 and the inputs and returns
       (0x447FE1); unengaged, nothing per tick moves
       him either. */
    if ((m->uflags & 0x2000) && !(m->uflags & 0x180)) {
        return 0;
    }
    if (s[0x78] == 2) {
        return 0;
    }
    if (!(m->uflags & 0xc5ec) && !(SQUAD_FLAGS(s) & 0x4000000) && s[0x78] <= 1)
        return 1;
    const u8 *t = RP(s, 0x18), *f = RP(s, 0x1c);
    const float *p = t ? (const float *)(t + (RWORD(t, 0x80) & 0x20000 ? 0x30 : 0x28))
                     : *(const float *)(s + 0x38) != 0.0f ? (const float *)(s + 0x38)
                     : f ? (const float *)(f + (RWORD(f, 0x80) & 0x20000 ? 0x30 : 0x28))
                         : NULL;
    if (!p)
        return 0;
    out[0] = p[0], out[1] = p[1];
    return 2;
}
/* 0x447E30's area check after a target is set (0x447E92-0x447EE4): for a squad
   with 0x4000000 (or a unit with 0x180) on side 0, without 0x800, not in mode
   3, the member stops when the 5000-unit cell of its waypoint unit+0x30
   (0x445150) is not the squad's cell +0x40 and 0x4A79E0(cell, 0) refuses it:
   no cell record, its byte +8 over 5, or its u16 +0xC 0x3C or more. */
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

/* The squads the distant pass draws off field (formations_pass's filter). */
static int drawn_off_field(const u8 *s)
{
    u32 flags = SQUAD_FLAGS(s);
    return (flags & 1) && !(flags & SQUAD_ON_FIELD) && !(flags & DISTANT_EXCLUDED) && formation_supported(s);
}

/* Where member j is, for the draw and the spawn. */
static struct spot walker_spot(const struct kept *k, unsigned j)
{
    struct spot r = {0};
    const struct kept_member *m = k->m + j;
    r.x = m->x, r.y = m->y, r.z = m->z, r.yaw = m->yaw;
    r.mounted = m->mounted;
    r.stood = 1, r.frame_off = m->frame_off;
    r.running = m->state != 0 && (!m->body || m->moved);
    r.motion = m->state == 1 ? m->motion : m->state == 2 ? 5 : 0;
    r.mframe = m->state == 1 ? m->start_frame : m->run_frame;
    if (m->busy.active)
        r.busy = 1, r.running = 0, r.motion = m->busy.motion, r.mframe = m->busy.frame;
    return r;
}

/* The ground under a world position (get_stage_map_height 0x4AC3C0). */
static float ground_at(float x, float z)
{
    float w[4] = {x, 0, z, 1}, map[2], out[4];
    to_map(map, w);
    to_world(out, map);
    return out[1];
}

/* A member that has not spawned: what spawn_squad 0x440850 and
   init_squad_member 0x440340 would give its unit.
   Flags: member_record's 0x2000/0x1000, squad+0x80 & 0x8000 copied to every
   member, 0x800 (mounted) when the record's +0x20 has any of 0xFC and bit 4.
   Slots 1-12 get none of the officer bits (0x80, 0x100, 0x200). */
static u32 seed_unit_flags(const u8 *s, unsigned j, u32 flags)
{
    const u8 *record = member_cast(s, j);
    u32 sf = SQUAD_FLAGS(s);
    /* spawn_squad 0x440850 (decomp: uVar10): the leader turn gets 0x80 (0x280 with
       squad 0x400), 0x100000 with squad 0x800, 0x80000 on side 1 with squad 0x200
       (or 0x400 and a leader record below 0x60) unless squad+0x84 & 0x2000000;
       every member gets 0x200000 for squad 0x20000000 and 0x10000 for 0x200000. */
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
/* unit_reached_move_target 0x44BB20 for a member: 600 when mounted (unit+0xC,
   linked by 0x416C90 for flag 0x800 or a 0x9A model; the mount can fail for want
   of a free horse, which is not modelled), 100 for 0x8000, else 300. */
static float seed_radius2(const struct kept_member *m)
{
    if (m->mounted)
        return *(const float *)0x6d1c34;
    return (m->uflags & 0x8000) ? *(const float *)0x6cf028 : *(const float *)0x6cf9d0;
}
/* The path record: zero but for rec+0x20 (0x440396-0x44040C): 0.0 for 0x8000;
   otherwise stock rolls the LCG, 1.0 or 0.0 with probability 1/2 each. No roll
   here: a member that has not spawned takes 1.0 on odd slots and 0.0 on even
   ones (the stock split, by slot; the one non-stock input of a seeded walker). */
static void seed_record(const u8 *s, unsigned j, u8 *rec)
{
    memset(rec, 0, 0x30);
    *(float *)(rec + 0x20) = (SQUAD_FLAGS(s) & 0x8000) ? 0.f : (j & 1) ? 1.f : 0.f;
}

/* A member with no despawn record: the inputs its unit would get at spawn. */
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
    m->radius2 = seed_radius2(m);
    seed_record(s, j, m->rec);
    motion_lengths(pe_set_of(record[7]), m->L);
    m->tx = t->sx, m->tz = t->sz;
    { /* the waypoint unit+0x30 = the spawn's map position unit+0x18 (0x440340, after 0x44BBE0) */
        float w[4] = {m->x, m->y, m->z, 1}, mp[2];
        to_map(mp, w);
        memcpy(m->requested, mp, sizeof mp);
        m->wpx = mp[0], m->wpz = mp[1];
    }
}

/* Formation targets for kept squads that think. */
static void decide_route(struct kept_member *m, const struct spot *t, const float *body, int formation, unsigned now)
{
    float p[4] = {m->x, m->y, m->z, 1}, tw[4] = {t->x, t->y, t->z, 1}, g[4] = {t->x, t->y, t->z, 1};
    float pm[2], tm[2];
    m->input = 0, m->tx = t->x, m->tz = t->z, m->arrived = 0;
    u8 prior_path = m->path;
    m->path = 0;
    to_map(pm, body), to_map(tm, tw);
    float destination[2];
    memcpy(destination, m->rec, sizeof destination);
    if (invalidated(m->requested, tm, destination))
        m->bit2 = 0;
    m->refresh |= formation || m->requested[0] != tm[0] || m->requested[1] != tm[1];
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
        /* The old route no longer serves: stock stands this think and replans at the next. */
        m->path = prior_path; /* 44C8D0 returns before writing +7D. */
        m->bit2 = 0;
        return;
    }
    m->refresh = 0;
    if (reached(p, tw, m->radius2)) {
        m->bit2 = 0;
        m->arrived = 1;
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
    {
        float direction[4] = {g[0] - p[0], 0, g[2] - p[2], 0}, normalized[4];
        ((void (*)(float *, float *))0x4130a0)(normalized, direction);
        m->input = m->path = 1;
        /* Keep the raw delta for 408110, which normalizes once itself. */
        m->raw_x = direction[0], m->raw_z = direction[2];
        m->mvx = normalized[0], m->mvz = normalized[2];
    }
}

/* 407230 turns around +80 and observes the active true-rate patch.
   Its only external read through the actor is motion entry +1C. All
   writes go to a private scratch actor, never a live unit or model. */
static void turn_member(struct walk_scratch *scratch, struct kept_member *m, float goal, float rate, float dt, int fixed)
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
    u32 bits;
    memcpy(&bits, &dt, 4);
    /* The stock turn uses the x87 stack for all four pivot components.
       Spill any live movement operands across this non-C call. */
    __asm__ volatile("push %0; call *%1; add $4, %%esp"
                     :
                     : "r"(bits), "r"(0x407230), "S"(actor)
                     : "eax", "ecx", "edx", "cc", "memory", "st", "st(1)", "st(2)", "st(3)", "st(4)", "st(5)",
                       "st(6)", "st(7)");
    m->yaw = *(float *)(actor + 0x54);
    m->x = *(float *)(actor + 0x40);
    m->z = *(float *)(actor + 0x48);
}

/* 4089E0 calls 405670 before switching locomotion clips. */
static void change_origin(struct kept_member *m, int fixed)
{
    if (fixed)
        return;
    m->x += m->pivot_x;
    m->z += m->pivot_z;
    m->moved = 1;
}

static void displace_member(struct kept_member *m, float dt, float mvx, float mvz)
{
    float fs, fc, dx, dz, step = m->speed * dt;
    sin_cos(m->yaw, &fs, &fc);
    /* move_character_by_speed 0x408660: along the facing unless it already
       faces the move vector within 0.99999 (f64 0x6CE5E8). */
    float dot = mvx * fs + mvz * fc;
    if (__builtin_fabs(dot) < *(const double *)0x6ce5e8)
        dx = fs, dz = fc;
    else
        dx = mvx, dz = mvz;
    m->x += dx * step, m->z += dz * step, m->moved = 1;
}
/* The follower turn: 0x4486D0's impulse life, then turn_ai_officer_toward_target
   0x447080 for a follower, each tick after
   the think and before the character step. Called for every walker; the
   0x447080 call needs unit flags 0x8400, 0x2000 and 0x200000 clear,
   no mount (0x800: the mount, which can fail for want of a horse, is taken as
   linked), unit+0x7D 0 (a walker on a path has 1; c0 bit 0 is never set for an
   unengaged follower), and a motion without 0x800/0x20 (true for 0-5). An
   officer (0x180: the body) turns to the squad heading +0x20 instead, under
   the guard orders only. A follower's target is the leader's forward +0x70/+0x78, written by its last
   character step (0x411BA0: sin_cos of its yaw), so lead_yaw is the body's yaw
   before this tick's step. The step is +0x1908 * 0.0698: +0x1908 is dt times
   the actor speed factor. Private ordinary locomotion assumes rate 1.
   */
/* A facing source: the forward vector a yaw gives (0x411BA0: sin_cos) and its
   atan2 (0x69C9DA), as 0x447080 reads it back. One per squad and tick. */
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
static void unit_turn(const u8 *s, struct kept_member *m, const struct facing *lead, const struct facing *guard,
                      float dt)
{
    if (m->c0 & 0x10)
        m->c0 = (m->c0 & ~0x10u) | 0x20;
    else if (m->c0 & 0x20)
        m->c0 &= ~0x20u, m->input = 0; /* zeroes +0xEDC: the move bits, a think's too */
    if (m->mounted || m->uflags & (0x8400 | 0x2000 | 0x200000 | 0x800) || m->path)
        return;
    const struct facing *f = lead;
    if (m->uflags & 0x180) {
        /* An officer (the body): the guard heading squad+0x20, only under the guard
           orders +0x79 3 and 4 (set_army_unit_order_mode 0x43DE50); else no turn. */
        if (s[0x79] != 3 && s[0x79] != 4)
            return;
        f = guard;
    }
    if ((m->uflags & 0x180) && !m->body) {
        return;
    } /* never seen: slots 1-12 are not officers */
    float fx = f->fx, fz = f->fz;
    float target = f->target, yaw = m->yaw, twopi = (float)*(const double *)0x6ce448;
    float d = target - yaw;
    if (d > (float)*(const double *)0x6ce440)
        d -= twopi;
    else if (d < (float)*(const double *)0x6ce450)
        d += twopi;
    float a = __builtin_fabsf(d), st = dt * (float)*(const double *)0x6d1af0, turned = target;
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
    m->ivx = fx, m->ivz = fz, m->c0 |= 0x10; /* 0x449360 -> set_chr_move_direction 0x408110 */
}
static void step_member(struct walk_scratch *scratch, struct kept_member *m, float dt, int fixed)
{
    /* The move bits: the think's steering, or the follower turn's impulse while
       its bits live (it sets them only with no path, so the two never overlap). */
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
        /* The chooser (0x41A790, case 0) by set_chr_move_direction's angle
           (0x403D90, bounds 0x6CE4B8-0x6CE4F0); this step is frozen (0x4089E0
           sets 0x1938 bit 0x40, 0x412280 skips the frame and the turn). */
        double a = ((float (*)(float, float))0x402850)(goal, m->yaw), fa = __builtin_fabs(a);
        m->motion = fa <= *(const double *)0x6ce4c8 ? 1 : fa <= *(const double *)0x6ce4c0 ? (a < 0 ? 3 : 4) : 2;
        /* The run start faces the move vector at once: set_character_motion
           0x4089E0 stores atan2(+0x188C, +0x1894) into +0x18F4 and +0x54 for a
           motion 1-4 with a move vector (0x40915D, 0x409163), in this same step. */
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

        /* advance_motion_frame 0x40D3A0: past the last frame (floor(frame +
           1/1024) > L under the true rate, 0x40D6CF) motion 5 starts at frame 0 and
           0x411BA0 displaces in the same step, without the turn. */
        m->start_frame += dt;
        float L = m->L[m->motion];
        if (L < 0 || (float)(int)(m->start_frame + 1 / 1024.f) > L) {
            /* 41261B clears the fresh-motion flag before this step returns. */
            change_origin(m, fixed);
            m->state = 2, m->run_frame = 0;
            if (!fixed)
                displace_member(m, dt, mvx, mvz);
        } else
            turn_member(scratch, m, goal, *(const float *)0x6ce72c, dt, fixed);
        return;
    }
    turn_member(scratch, m, goal, *(const float *)0x6ce558, dt, fixed);
    if (!fixed)
        displace_member(m, dt, mvx, mvz);
    /* advance_motion_frame 0x40D3A0 on the looping run (entry+4 == 5): frame +=
       rate (1.0) * step; past the last frame (as the run start's test) it wraps to
       frame - (last + 1), or 0 when the step exceeds the last frame. */
    if (m->L[5] >= 0) {
        m->run_frame += dt;
        if ((float)(int)(m->run_frame + 1 / 1024.f) > m->L[5])
            m->run_frame = dt > m->L[5] ? 0 : m->run_frame - (m->L[5] + 1);
    }
}

/* Keep the offset between the squad anchor and the leader's last root. */
static void body_position(unsigned i, const struct kept *k, float *out)
{
    const u8 *s = SQUAD(i);
    float ax = *(const float *)(s + 0x30), az = *(const float *)(s + 0x34);
    if (k->seeded) { /* member_spot's slot 0: 0x44C210 returns at once for slot 0 */
        float anchor[2], pos[4];
        spawn_anchor(s, anchor, anchor + 1);
        to_world(pos, anchor);
        out[0] = pos[0], out[1] = pos[1], out[2] = pos[2];
        return;
    }
    /* The march moves the squad's body point. Translate the saved root by
       the same displacement. A spawn sweep cannot decide how a body moves. */
    float anchor[2] = {ax, az}, pos[4];
    to_world(pos, anchor);
    out[0] = k->bx + (pos[0] - k->wx);
    out[2] = k->bz + (pos[2] - k->wz);
    out[1] = ax == k->ax && az == k->az ? k->by : ground_at(out[0], out[2]);
}
/* The body's position is the squad position (body_position), refreshed when
   squad+0x30 moves. Its facing and its run come from the leader's own think
   (walk_tick: a leader is an officer, unit flags 0x80, so 0x44C7F0's gate
   fails and 0x44C080 gives it the squad target), stepped like a walker but
   never displaced (step_member, fixed). */
static void step_body(unsigned i, struct kept *k, struct kept_member *m, float dt, unsigned now)
{
    const u8 *s = SQUAD(i);
    float ax = *(const float *)(s + 0x30), az = *(const float *)(s + 0x34);
    if (!k->body_seen || ax != k->pax || az != k->paz) {
        float p[3];
        k->body_seen = 1, k->pax = ax, k->paz = az;
        body_position(i, k, p);
        p[0] += k->pox, p[2] += k->poz; /* where push-apart moved it (walk_push) */
        if (p[0] != m->x || p[2] != m->z) {
            /* The march put the body here, not its walk: its path's progress (the
               waypoint it would have reached) no longer matches, and a waypoint the
               squad has passed would turn it backward. It takes the path state a
               leader spawned here gets (init_squad_member 0x440340: no plan, the
               waypoint on its own position), so its next think plans from here. */
            float w[4] = {p[0], p[1], p[2], 1}, mp[2];
            to_map(mp, w);
            m->wpx = mp[0], m->wpz = mp[1], m->bit2 = 0, m->bit8 = 0, m->arrived = 0;
            m->body_move = now;
        }
        m->x = p[0], m->y = p[1], m->z = p[2];
    }
    /* Drawn running only while the squad position carries it (moved within the
       last 60 Hz period); the think's run state still turns it. */
    m->moved = m->body_move && (now - m->body_move) * dt <= 1.f;
}

static void reseed(unsigned i, struct kept *k, unsigned now)
{
    const u8 *s = SQUAD(i);
    memset(k, 0, sizeof *k);
    k->tick = now, k->leader = RWORD(s, 8), k->troop = RWORD(s, 12), k->seeded = 1;
}
