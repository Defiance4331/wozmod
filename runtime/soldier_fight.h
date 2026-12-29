/** Off the field the game fights in rounds of numbers between two squads that stand apart. Here they are drawn closer: the
    whole squad marches on to its foe while its record stays where it is, and its men swing at the other squad's. A squad
    that the game brings onto the field comes to life where it was drawn, so a drawn place never leaves what the stage
    script can tell apart (soldier_checks.h). */
#include "soldier_checks.h"

/** How many steps a squad fights before it sets out for its target. */
#define STEADY 30
/** How far apart the leaders of two squads that fight are drawn, and those of two on one side. */
#define FOE_GAP 450.f
#define FRIEND_GAP 420.f
/** The game marches a squad 10 units a step (0x440E90). One that has to catch up with its record goes faster. */
#define MARCH_PACE 10.f
#define CATCH_PACE 16.f

/** Whether the men of s can show a fight, or be fought. A squad that a script raises, 0x8000, and one in a room,
    0x4000000, come onto the field by rules of their own (0x436E60). */
static int shows_fights(const u8 *s)
{
    return drawn_off_field(s) && !(SQUAD_FLAGS(s) & (0x4000000 | 0x8000));
}
/** Brings the fight of squad i up to date, at the start of its step. It goes on from one target to the next, and against
    one that does not fight back: so does that of the game's own men, who ask only for the state of their squad
    (0x447E30). */
static struct fight *update_fight(unsigned i)
{
    struct fight *f = &kept[i].fight;
    const u8 *s = SQUAD(i), *foe = RP(s, 0x18);
    unsigned offset = (unsigned)(foe - SQUAD(0)), target = offset / 0x88;
    int mixed = target >= 2 && target < SQUADS && !(offset % 0x88) && f->on && f->target == target &&
                (SQUAD_FLAGS(foe) & SQUAD_ON_FIELD) && (SQUAD_FLAGS(foe) & 1);
    if ((s[0x78] != 2 && !(mixed && s[0x78] == 1)) || !shows_fights(s) || offset % 0x88 ||
        target < 2 || target >= SQUADS || (!mixed && !shows_fights(foe)) ||
        (foe[0x77] == 1) == (s[0x77] == 1)) {
        *f = (struct fight){0};
        return f;
    }
    if (f->target != target)
        *f = (struct fight){.target = target, .steady = f->on ? STEADY : f->steady, .yaw = f->yaw};
    f->on = ++f->steady > STEADY;
    return f;
}
/** The map x, z that squad i is drawn at. */
static void drawn_place(unsigned i, float out[2])
{
    spawn_anchor(SQUAD(i), out, out + 1);
    out[0] += kept[i].drawn[0], out[1] += kept[i].drawn[1];
}
/** The way from at that brings squad i to where it fights its foe, and not into a squad of its side that fights beside it, or 0, 0
    when it is there. */
static void way_to_foe(unsigned i, const struct fight *f, const float at[2], float way[2])
{
    float foe[2];
    drawn_place(f->target, foe);
    float x = foe[0] - at[0], z = foe[1] - at[1], gap = __builtin_sqrtf(x * x + z * z);
    way[0] = way[1] = 0;
    if (gap > FOE_GAP + 20)
        way[0] = x / gap, way[1] = z / gap;
    else if (gap < FOE_GAP - 100)
        way[0] = gap > 1 ? -x / gap : 1, way[1] = gap > 1 ? -z / gap : 0;
    for (unsigned n = 2; n < SQUADS; n++) {
        if (n == i || !kept[n].tick || !kept[n].fight.on || step.clock - stepped[n] > 1 ||
            SQUAD(n)[0x77] != SQUAD(i)[0x77])
            continue;
        float beside[2];
        drawn_place(n, beside);
        float fx = at[0] - beside[0], fz = at[1] - beside[1], apart = __builtin_sqrtf(fx * fx + fz * fz);
        if (apart < 1 || apart > FRIEND_GAP)
            continue;
        float push = 1.5f * (1 - apart / FRIEND_GAP);
        way[0] += push * fx / apart, way[1] += push * fz / apart;
    }
    float all = __builtin_sqrtf(way[0] * way[0] + way[1] * way[1]);
    if (all < .3f)
        way[0] = way[1] = 0;
    else
        way[0] /= all, way[1] /= all;
}
/** Whether a squad at world at has open ground for the next steps the way x, z. */
static int way_open(const float at[3], float x, float z)
{
    float up = at[1] - STEP_UP - 45.f, from[4] = {at[0], up, at[2], 1};
    float to[4] = {at[0] + 150 * x, 0, at[2] + 150 * z, 1}, map[2];
    to[1] = ground_at(to[0], to[2]) - STEP_UP - 45.f;
    to_map(map, to);
    return cell_open(map) && sweep_clear(from, to, 45.f);
}
/** Has squad i drawn one step nearer to its foe, or, when it has none, to its record, which it waits for while that
    comes its way. */
static void draw_closer(unsigned i, struct kept *k, struct fight *f)
{
    const u8 *s = SQUAD(i);
    float record[2], at[2], way[2] = {0, 0}, pace = MARCH_PACE;
    spawn_anchor(s, record, record + 1);
    k->drifts = 0;
    const int closes = f->on && !checked_squads[i];
    if (!k->body_seen || (!closes && !k->drawn[0] && !k->drawn[1]))
        return;
    float gone[2] = {record[0] - k->pax, record[1] - k->paz};
    k->drawn[0] -= gone[0], k->drawn[1] -= gone[1];
    if (closes && (SQUAD_FLAGS(SQUAD(f->target)) & SQUAD_ON_FIELD))
        return;
    drawn_place(i, at);
    if (closes) {
        if (f->held) {
            f->held--;
            return;
        }
        way_to_foe(i, f, at, way);
        if (!way[0] && !way[1])
            return;
        if ((step.clock + i) % 6 == 0 && !way_open(k->place, way[0], way[1])) {
            f->held = 90;
            return;
        }
    } else {
        float x = -k->drawn[0], z = -k->drawn[1], left = __builtin_sqrtf(x * x + z * z);
        int marches = gone[0] || gone[1];
        if (marches && gone[0] * x + gone[1] * z < 0)
            return;
        pace = marches ? CATCH_PACE : MARCH_PACE;
        if (left <= pace) {
            k->drawn[0] = k->drawn[1] = 0;
            return;
        }
        way[0] = x / left, way[1] = z / left;
    }
    float to[2] = {at[0] + pace * way[0], at[1] + pace * way[1]};
    if (closes) {
        keep_in_checks(record, at, to);
        if (!cell_open(to))
            return;
    }
    float x = to[0] - at[0], z = to[1] - at[1];
    if (x * x + z * z < 1)
        return;
    k->drawn[0] += x, k->drawn[1] += z, k->drifts = 1;
    k->ahead[0] = x, k->ahead[1] = z;
}

/** How the line of squad i stands, whose leader faces yaw. In a fight it is towards the other squad, and turns only once
    that has come round far: the places of the men go round their leader with it. */
static float line_yaw(unsigned i, struct fight *f, float yaw)
{
    if (!f->on)
        return yaw;
    if (SQUAD_FLAGS(SQUAD(f->target)) & SQUAD_ON_FIELD)
        return f->yaw;
    float at[2], foe[2], pi = (float)*(const double *)0x6ce440;
    drawn_place(i, at), drawn_place(f->target, foe);
    float x = foe[0] - at[0], z = foe[1] - at[1], to = x * x + z * z > 150.f * 150.f ? atan2_x87(x, z) : f->yaw;
    float by = to - f->yaw;
    by += by > pi ? -2 * pi : by < -pi ? 2 * pi : 0;
    if (f->steady == STEADY + 1 || by > .5f || by < -.5f)
        f->yaw = to;
    return f->yaw;
}

#include "soldier_stand_in.h"

/** The motions of a man who is struck, and the first of the attacks. */
enum { STRUCK = 24, ATTACK = 150 };
/** Whether m is in the middle of a motion of a drawn fight. */
static int in_bout(const struct kept_member *m)
{
    return m->busy.active && m->busy.drawn;
}
/** Has m of a cast, on his feet, go from a frame of motion now to another motion, his root to where his body is
    (0x4089E0). Returns 0 when his set lacks it. */
static int go_to_motion(struct kept_member *m, const u8 *cast, unsigned now, float frame, unsigned motion)
{
    unsigned model, set;
    pe_resolve(cast, &model, &set);
    struct pe_busy busy = {.active = 1, .plays_on = 1, .drawn = 1, .model = (u16)model, .set = (u16)set,
                           .motion = (u16)now, .frame = frame, .rate = 1, .dt = 1, .y = m->y, .ground = m->y};
    if (m->busy.airborne)
        busy.airborne = 1, busy.y = m->busy.y, busy.v = m->busy.v;
    if (!pe_busy_start(&busy, &m->blend, motion))
        return 0;
    m->busy = busy, m->bout.landed = 0;
    change_origin(m, 0), m->moved_root = 1;
    m->state = m->input = m->along = m->in_step = 0, m->steps = 0, m->c0 &= ~0x30u;
    return 1;
}
static int begin_motion(unsigned i, unsigned j, struct kept_member *m, unsigned motion)
{
    struct spot at = walker_spot(kept + i, j);
    float frame = at.motion ? at.mframe : step_frame(&at, step.was, i, j, pe_idle_length(i, j));
    return go_to_motion(m, member_cast(SQUAD(i), j), at.motion, frame, motion);
}
static void end_motion(unsigned i, unsigned j, struct kept_member *m)
{
    m->busy.active = 0;
    change_origin(m, 0), m->moved_root = 1;
    stand_after(i, j, m, m->busy.set, m->busy.motion, m->busy.frame, step.shown);
}
/** Whether a motion repeats until something else is chosen: steps with the eyes on the foe, and the ways to stand. */
static int holds_on(unsigned motion)
{
    return (motion >= 6 && motion <= 10) || pe_idle_motion(motion);
}
/** Whether a frame of a motion strikes, by the window of its hit record (0x446530). */
static int strikes_in(unsigned set, unsigned motion, float frame)
{
    const u8 *e = pe_entry_of(set, motion), *hit = e ? RP(e, 0x18) : NULL;
    return hit && *(const u16 *)(hit + 18) && (hit[5] || hit[6]) && hit[5] <= frame && frame < hit[6] + 1.f;
}
/** Has the blow that m is in, at a frame of a motion of a set, meet the man at foe, if it reaches him. It does so once,
    and does not stop a blow of his. */
static void lands_on(struct kept_member *m, unsigned set, unsigned motion, float frame, struct kept_member *foe)
{
    float x = foe->x - m->x, y = height_of(foe) - height_of(m), z = foe->z - m->z, sn, cs;
    if (m->bout.landed || !(m->mounted || motion >= ATTACK) || !strikes_in(set, motion, frame) || foe->mounted ||
        (foe->busy.active && !(in_bout(foe) && holds_on(foe->busy.motion))) || x * x + y * y + z * z >= 265.f * 265.f)
        return;
    sin_cos(m->yaw, &sn, &cs);
    if (sn * x + cs * z > 0 && walks_straight((float[]){m->x, m->y, m->z}, (float[]){foe->x, foe->y, foe->z}))
        m->bout.landed = foe->bout.struck = 1;
}
/** How far below his body a model reaches as he lands in a dive, by its height (0x40FA73). */
static float dive_reach(unsigned model, unsigned motion)
{
    float height = *(const float *)(type_record(model, push_ai_eee) + 0x80);
    int whole = motion == 0xe2;
    return height * (model == 0x2f || (model == 0x17 && !whole)                               ? 1.2f
                     : model == 0x20 || model == 1 || model == 6 || (model == 0xb && !whole) ? 1.4f
                                                                                              : 1);
}
/** Takes man j of squad i one step on in his motion of a fight, to its end and not only to its mark. */
static void play_bout(unsigned i, unsigned j, struct kept_member *m)
{
    unsigned motion = m->busy.motion, set = m->busy.set;
    m->busy.ground = m->y;
    if (!m->busy.airborne)
        m->busy.y = m->y;
    else
        m->busy.feet = m->pivot_y + dive_reach(m->busy.model, motion);
    pe_busy_step(&m->busy, &m->blend);
    if (m->busy.active && m->busy.motion == motion)
        return;
    change_origin(m, 0), m->moved_root = 1;
    if (m->busy.active && m->busy.motion)
        return;
    stand_after(i, j, m, set, m->busy.active ? 0 : m->busy.motion, m->busy.frame, step.shown);
    m->busy.active = 0;
}
/** Whether m stands where no horse may go, and a rider would get off (0x453C80). */
static int no_horses_here(const struct kept_member *m)
{
    float here[4] = {m->x, m->y, m->z, 1};
    return CELL_FLAG(here, 8) != 0;
}
/** Whether man j of squad i takes part when it fights: he has none of the flags that send the game's think elsewhere
    (0x4482C0), or that name him a player. The leader of a squad that the stage script tracks stays with its place. */
static int takes_part(unsigned i, unsigned j, const struct kept_member *m)
{
    const u8 *cast = member_cast(SQUAD(i), j);
    return push_ai_eee != 0xff && cast && cast[6] < 0x92 && !(m->uflags & 0x20a46e) && !(m->body && checked_squads[i]) &&
           pe_set_of(cast[7]) == cast[7] && pe_entry_of(cast[7], 0) && !(m->mounted && no_horses_here(m));
}
/** Keeps a body at world in what the stage script can tell from record, or at map back. Returns whether it had to move. */
static int hold_body(const float record[2], const float back[2], float body[4])
{
    float at[2], to[2];
    to_map(at, body);
    to[0] = at[0], to[1] = at[1];
    keep_in_checks(record, back, to);
    if (to[0] == at[0] && to[1] == at[1])
        return 0;
    to_world(body, to);
    return 1;
}
/** Does so for the leader m of squad i, who fights away from its place. m->before is where he was a step ago. */
static void hold_in_checks(unsigned i, struct kept_member *m)
{
    float body[4] = {m->x + m->pivot_x, m->y, m->z + m->pivot_z, 1}, was[4] = {m->before[0], m->y, m->before[2], 1};
    float record[2], from[2];
    spawn_anchor(SQUAD(i), record, record + 1);
    to_map(from, was);
    if (hold_body(record, from, body))
        m->x = body[0] - m->pivot_x, m->z = body[2] - m->pivot_z;
}
/** Whether the leader of squad k may be drawn away from where its record has him. */
static int away_from_record(const struct kept *k)
{
    return k->drawn[0] || k->drawn[1] || k->m[0].astray || k->m[0].bout.fights;
}
/** Has the leader m stay behind to fight while the march of squad i goes on. */
static void stay_behind(unsigned i, struct kept_member *m)
{
    step_body(i, kept + i, m, step.clock), m->astray = m->marches = 1;
}
/** Man j of squad i goes on for himself no longer: he joins his squad again. */
static void leave_fight(struct kept_member *m)
{
    float here[4] = {m->x, m->y, m->z, 1}, at[2];
    if (!m->bout.fights)
        return;
    to_map(at, here);
    restart_route_at(m, at);
    m->bout.fights = m->bout.foe = m->input = m->path = m->along = 0;
}
/** How far off a man of a cast lets a foe be whom he fights (0x442830, 0x4429E7). */
static float fights_within(const u8 *cast, int mounted, int foe_mounted)
{
    const float *row = (const float *)(mounted ? 0x6d0070 : 0x6cff98 + 12 * cast[0x19]);
    return row[2] + (foe_mounted ? (float)*(const double *)0x6ce9b0 : 0);
}
/** Whether m of squad s can engage one of the n foes of squad target. Check the approach again on contact, a
    change of opponent or a change of stage objects. */
static int engage(struct kept_member *m, const u8 *s, const u8 *cast, unsigned target, const struct foe *foes,
                  unsigned n)
{
    if (m->bout.target == target && m->bout.opponent) {
        m->bout.foe = 0;
        for (unsigned k = 0; k < n; k++)
            if (foes[k].identity == m->bout.opponent)
                m->bout.foe = (u8)(k + 1);
    }
    if (m->bout.target != target || !m->bout.foe || m->bout.foe > n) {
        const struct foe *foe = opponent_of(s, m, foes, n);
        m->bout.foe = foe ? (u8)(foe - foes + 1) : 0, m->bout.target = (u16)target;
        if (!foe)
            return 0;
    }
    const struct foe *chosen = foes + m->bout.foe - 1;
    int same = m->bout.fights && m->bout.opponent == chosen->identity;
    m->bout.opponent = chosen->identity;
    const struct kept_member *foe = kept[target].m + m->bout.foe - 1;
    const u8 *live = chosen->unit ? RP(chosen->unit, 0x14) : NULL;
    float from[3] = {m->x, m->y, m->z}, to[3] = {foe->x, foe->y, foe->z};
    if (live)
        to[0] = chosen->x, to[1] = *(const float *)(live + 0x44), to[2] = chosen->z;
    float x = to[0] - m->x, y = (live ? to[1] : height_of(foe)) - height_of(m), z = to[2] - m->z;
    float reach = fights_within(cast, m->mounted, live ? linked_horse(live) != NULL : foe->mounted);
    if (x * x + y * y + z * z >= reach * reach)
        return 0;
    if (same && !m->blocked && m->way_generation == stage_generation())
        return 1;
    if (m->body && m->astray && !same) {
        float at[2], record[2];
        to_map(at, from);
        spawn_anchor(s, record, record + 1);
        if (told_apart(record, at) || !walks_straight(from, kept[(s - SQUAD(0)) / 0x88].place))
            return 0;
    }
    m->way_generation = stage_generation(), m->blocked = 0;
    if (!m->mounted && cast[0x19] == 1)
        return sweep_walk(from, to);
    return ground_from(from, to) == GROUND_CLEAR;
}
/** One step of the rider j of squad i, who fights man f of squad other: which blow he strikes, and where his horse goes. */
static void fight_mounted(unsigned i, unsigned j, struct kept_member *m, unsigned other, unsigned f, const u8 *live,
                          int thinks)
{
    struct kept_member *foe = kept[other].m + f;
    struct ride *r = &m->ride;
    u16 *queued = &fighters[i][j].queued;
    unsigned set = pe_set_of(member_cast(SQUAD(i), j)[7]), now = r->seat;
    unsigned next = fight_step(i, j, m, other, f, live, thinks, queued);
    const u8 *e = pe_entry_of(set, next);
    m->bout.fights = 1, m->bout.struck = m->c0 = m->found = m->in_step = m->along = 0, m->path = 1;
    m->input = m->mvx || m->mvz;
    if (next != now && pe_has_motion(set, e) && RP(e, 0x18))
        start_blend(&m->blend, set, now, r->seat_frame, next, 0), r->seat = next, r->seat_frame = 0, r->drawn = 1,
                                                                  m->bout.landed = 0;
    else if (!live)
        lands_on(m, set, now, r->seat_frame, foe);
}
/** One step of man j of squad i, who fights man f of squad other. */
static void fight_on(unsigned i, unsigned j, struct kept_member *m, unsigned other, unsigned f, const u8 *live, int thinks)
{
    struct kept_member *foe = kept[other].m + f;
    if (m->mounted) {
        fight_mounted(i, j, m, other, f, live, thinks);
        return;
    }
    if (m->bout.struck) {
        m->bout.struck = 0;
        if (begin_motion(i, j, m, STRUCK + (step.clock & 1)))
            return;
    }
    u16 queued = m->busy.active ? m->busy.queued : 0;
    float before;
    unsigned now = motion_now(m, &before), next = fight_step(i, j, m, other, f, live, thinks, &queued);
    m->bout.fights = 1, m->c0 = 0, m->found = 0, m->in_step = 0, m->path = 1;
    if (next >= 1 && next <= 5) {
        if (m->busy.active)
            end_motion(i, j, m);
        m->input = m->along = 1;
        return;
    }
    m->input = m->along = 0;
    if (next != now && !next) {
        if (m->busy.active)
            end_motion(i, j, m);
    } else if (m->busy.active && (next == now || !begin_motion(i, j, m, next))) {
        /* A blow that his set lacks leaves him in the one before, which he plays to its end (0x408A7C). */
        m->busy.queued = next == now ? queued : 0, m->busy.plays_on = 1;
        play_bout(i, j, m);
        if (!live && m->busy.active)
            lands_on(m, m->busy.set, m->busy.motion, m->busy.frame, foe);
    } else if (next != now && !m->busy.active)
        begin_motion(i, j, m, next);
}
