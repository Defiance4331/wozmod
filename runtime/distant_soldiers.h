static int distant_enabled;
#include "soldier_shader.h"
#include "soldier_vertex.h"
#include "soldier_lighting.h"
#include "soldier_hud.h"
#define RWORD(x, n) (*(u32 *)((u8 *)(x) + (n)))
#define RP(x, n) (*(u8 **)((u8 *)(x) + (n)))
/** What a function of the game may change beside eax, ecx and st, for the __asm__ that calls it: the compiler keeps
    values on the x87 stack across one that does not say so, and the game's own numbers then overflow it. */
#define GAME_CALL_CLOBBERS "edx", "cc", "memory", "st(1)", "st(2)", "st(3)", "st(4)", "st(5)", "st(6)", "st(7)"
#define RC(x, i, n) COM(x, i, n)
typedef long(__stdcall *res7)(void *, u32, u32, u32, u32, u32, u32);
#define R7(x, i) ((res7)(*(void ***)(x))[i])

#include "soldier_roster.h"
#include "soldier_texture.h"
#include "soldier_view.h"
#include "soldier_rows.h"
enum { MOUNTS = 14, HORSE_MODEL = 0x92, HORSE_SET = 0x81, PE_BODIES = HORSE_MODEL + 1, WEAPON_BASE = HORSE_MODEL + 6 };
#define DISTANT_EXCLUDED (SQUAD_NOT_READY & ~SQUAD_ON_FIELD)
static u8 *member_cast(const u8 *s, unsigned j)
{
    return RP(s, officer_slot(s, j) ? 8 : 12);
}
static u8 *linked_horse(const u8 *rider)
{
    u8 *horse = RP(rider, 0x1944);
    return horse && RP(horse, 0x1948) == rider ? horse : NULL;
}
#define WEAPON_MODELS 580
/** The bones weapon parts attach to (pe_wbone). */
#define PE_WBONES 9
#define HORSE_PIECES 8
#define KINDS (WEAPON_BASE + WEAPON_MODELS * PE_WBONES + HORSE_PIECES)
/** A horse comes with up to five pieces, its mane one of them, and a man with up to four parts of a weapon. */
#define CAP (FIGURE_LIMIT * 6)
static u32 last_visible[SQUADS];
static unsigned figures;
/** A model without a skeleton of its own: its 44-byte entry in the game's table, and the pe_wbone index it hangs on, or
    -1 for one that bends with the horse. */
static struct static_model {
    const u8 *record;
    int bone;
} static_models[KINDS];
enum { COATS = WEAPON_BASE - HORSE_MODEL };
static u16 pair_ids[PE_WBONES][WEAPON_MODELS], piece_mesh[HORSE_PIECES], piece_keys[HORSE_PIECES][COATS];
#define DRAW_KEYS (KINDS + HORSE_MODEL * 255 + HORSE_PIECES * COATS)
static u16 body_keys[HORSE_MODEL][256], key_mesh[DRAW_KEYS];
static u8 key_variant[DRAW_KEYS];
static unsigned next_pair, next_key;
static unsigned body_key(unsigned model, u8 variant)
{
    if (!variant || model >= HORSE_MODEL)
        return model;
    u16 *key = &body_keys[model][variant];
    if (!*key) {
        *key = next_key++;
        key_mesh[*key] = model;
        key_variant[*key] = variant;
    }
    return *key;
}
static unsigned weapon_key(unsigned id, unsigned bone)
{
    u16 *key = &pair_ids[bone][id];
    if (!*key) {
        *key = next_key++;
        key_mesh[*key] = next_pair;
        static_models[next_pair++] = (struct static_model){(const u8 *)0x8ac958 + 44 * id, bone};
    }
    return *key;
}
/** The key of a piece the game adds to a horse, such as its mane (0x4B3870), in the texture of its coat (0x46C35B). */
static unsigned piece_key(unsigned id, unsigned coat)
{
    u16 *mesh = piece_mesh + id, *key = &piece_keys[id][coat];
    if (!*mesh) {
        *mesh = next_pair;
        static_models[next_pair++] = (struct static_model){(const u8 *)0x8a4440 + 44 * id, -1};
    }
    if (!*key) {
        *key = next_key++;
        key_mesh[*key] = *mesh;
        key_variant[*key] = coat;
    }
    return *key;
}
static unsigned pe_idle_length(unsigned squad, unsigned slot);
/** The frame of an idle clip of length frames that squad and slot show at game tick now. */
static float idle_at_length(unsigned now, unsigned squad, unsigned slot, unsigned length)
{
    unsigned duration = length * tr.rate;
    unsigned offset = (37 * slot + 103 * squad) * tr.rate / 240 * 60;
    return (float)(((now % duration) * 60 + offset) % duration) / tr.rate;
}
static float idle_frame(unsigned now, unsigned squad, unsigned slot)
{
    return idle_at_length(now, squad, slot, pe_idle_length(squad, slot));
}
static unsigned motion_index(const u8 *a)
{
    return (RWORD(a, 0x18cc) - RWORD(RP(a, 0xe98), 8)) / 36;
}

static void *rv, *rp, *rd, *stream;
/** Whether rv blends two poses. Direct3D may refuse that shader, and the simpler one shows the exact pose. */
static int blends;
/** A mesh on the graphics card. Its parts are in range, the opaque ones first. */
struct resident {
    void *vb, *ib;
    u32 vertices, indices, parts, opaque;
    struct surface {
        u32 index, length;
        const float *color;
    } range[32];
};
static struct resident bank[KINDS];
static struct figure items[CAP];
static u32 keys[CAP], totals[DRAW_KEYS], offsets[DRAW_KEYS];
/** The members of a squad the extra pass draws: bit j of active for member j, bit j + NO_MEMBER for its horse. A bit
    clears when the game submits that actor. */
struct owner {
    unsigned leader, troop, active;
    u8 kind[13];
    u8 *actor[13];
};
static unsigned member_bits(unsigned j)
{
    return (1u | (1u << NO_MEMBER)) << j;
}
static struct owner owners[SQUADS];
static void drop_gpu(void **p);

#include "soldier_pose.h"
#include "soldier_atlas.h"
#include "soldier_movement.h"
#include "soldier_contact.h"
#include "soldier_transfer.h"
static void remember_squad(int i, const u8 *s)
{
    struct owner *o = owners + i;
    o->active = 0;
    o->leader = RWORD(s, 8);
    o->troop = RWORD(s, 12);
}
static void scan_live(unsigned now)
{

    for (int i = 2; i < SQUADS; i++)
        if (owners[i].active) {
            struct owner *o = owners + i;
            u8 *s = SQUAD(i);
            if (o->leader != RWORD(s, 8) || o->troop != RWORD(s, 12) || !(SQUAD_FLAGS(s) & 1) ||
                (SQUAD_FLAGS(s) & DISTANT_EXCLUDED) || now - last_visible[i] > tr.rate / 8)
                o->active = 0;
            memset(o->actor, 0, sizeof o->actor);
        }
    for (int k = 2; k < 222; k++) {
        u8 *unit = UNIT(k);
        if (!UNIT_USED(unit))
            continue;
        unsigned diff = RWORD(unit, 16) - (unsigned)SQUAD(0), j;
        if (diff >= 136 * SQUADS || diff % 136)
            continue;
        j = (unsigned)unit_index(unit, diff / 136);
        if (j >= 13)
            continue;
        struct owner *o = owners + diff / 136;
        unsigned d = RWORD(unit, 20) - 0x9de420;
        if ((o->active & member_bits(j)) && d < 255 * 8704 && d % 8704 == 0)
            o->actor[j] = RP(unit, 20);
    }
}
struct handoff {
    u32 unit, squad, slot, kind, start, entering, identity;
};
static struct handoff handoffs[255];
static unsigned sampled_tick, pending[255];

static void clear_owners(void)
{
    memset(owners, 0, sizeof owners);
    memset(handoffs, 0, sizeof handoffs);
    memset(pending, 0, sizeof pending);
    memset(last_visible, 0, sizeof last_visible);
    sampled_tick = 0;
}

static int same_actor(const struct handoff *h, const u8 *actor)
{
    if (!h->start || h->identity != bindings[h->unit].identity)
        return 0;
    u8 *u = UNIT(h->unit);
    return UNIT_USED(u) && unit_index(u, h->squad) == h->slot && RP(u, 20) == actor && RP(u, 16) == SQUAD(h->squad) &&
           RWORD(actor, 0xea0) == h->kind && (SQUAD_FLAGS(SQUAD(h->squad)) & SQUAD_ON_FIELD);
}

static void find_pending(unsigned now)
{
    sampled_tick = now;
    memset(pending, 0, sizeof pending);
    for (unsigned k = 0; k < 255; k++)
        if (!same_actor(handoffs + k, (u8 *)(0x9de420 + 8704 * k)))
            handoffs[k].start = 0;
    for (unsigned k = 2; k < 222; k++) {
        u8 *u = UNIT(k);
        if (!UNIT_USED(u))
            continue;
        unsigned d = RWORD(u, 20) - 0x9de420, diff = RWORD(u, 16) - (u32)SQUAD(0), j = unit_index(u, diff / 136);
        if (d >= 255 * 8704 || d % 8704 || diff >= 136 * SQUADS || diff % 136 || j >= 13)
            continue;
        unsigned i = diff / 136;
        struct owner *o = owners + i;
        if ((o->active & member_bits(j)) && now - last_visible[i] <= tr.rate / 8 && o->leader == RWORD(SQUAD(i), 8) &&
            o->troop == RWORD(SQUAD(i), 12) && (SQUAD_FLAGS(SQUAD(i)) & SQUAD_ON_FIELD))
            pending[d / 8704] = k;
    }
}
/** The opacity (128 is full) to draw an actor with: full while it takes over from the extra pass, then the game's. */
static unsigned body_alpha(const u8 *a)
{
    const u8 *body = a;
    if (distant_enabled && RWORD(a, 0xea0) == HORSE_MODEL && RP(a, 0x1948) && linked_horse(RP(a, 0x1948)) == a)
        a = RP(a, 0x1948);
    unsigned d = (unsigned)a - 0x9de420;
    if (!distant_enabled || d >= 255 * 8704 || d % 8704)
        return body[0xeed];
    unsigned k = d / 8704, now = battle_tick;
    if (sampled_tick != now)
        find_pending(now);
    struct handoff *h = handoffs + k;
    if (pending[k] && h->start != now) {
        u8 *u = UNIT(pending[k]);
        unsigned i = (RWORD(u, 16) - (u32)SQUAD(0)) / 136, j = unit_index(u, i);
        if (i >= SQUADS || j >= 13 || owners[i].kind[j] != RWORD(a, 0xea0))
            return body[0xeed];
        *h = (struct handoff){pending[k], i, j, RWORD(a, 0xea0), now, MAN | HORSE, bindings[pending[k]].identity};
    }
    if (!same_actor(h, a))
        return body[0xeed];
    return entering_alpha(&h->entering, a == body ? MAN : HORSE, body[0xeed]);
}
/** Ends the extra pass's ownership of an actor the game submits. sp is the stack at 0x5B6430's entry. */
static void submit_actor(u32 *sp)
{

    int mount = sp[0] == 0x46b243;
    if (!mount && sp[0] != 0x46b659)
        return;
    u32 d = sp[1] - 0x9de420 - 352;
    if (d >= 255 * 8704 || d % 8704)
        return;
    u8 *a = (u8 *)(sp[1] - 352);
    if (mount) {
        u8 *rider = RP(a, 0x1948);
        d = (unsigned)rider - 0x9de420;
        if (d >= 255 * 8704 || d % 8704 || RP(rider, 0x1944) != a)
            return;
        a = rider;
    }
    struct handoff *h = handoffs + d / 8704;
    int known = same_actor(h, a);
    if (known)
        owners[h->squad].active &= ~(1u << (h->slot + (mount ? NO_MEMBER : 0)));
}
/** Whether the extra pass still draws actor a, a man or a horse, because the game has not drawn it since its raise. */
static int in_extra_pass(const u8 *a)
{
    const u8 *man = RP(a, 0x1948) && linked_horse(RP(a, 0x1948)) == a ? RP(a, 0x1948) : a;
    unsigned k = *(const u16 *)(man + 0xf24);
    if (k >= 222 || !UNIT_USED(UNIT(k)) || RP(UNIT(k), 0x14) != man)
        return 0;
    unsigned i = (RWORD(UNIT(k), 0x10) - (u32)SQUAD(0)) / 0x88;
    unsigned j = i < SQUADS ? bound_member(k, i) : NO_MEMBER;
    return j < NO_MEMBER && owners[i].active >> (j + (man == a ? 0 : NO_MEMBER)) & 1;
}
/** The opacity of an actor's overhead HUD, which fades in after it takes over from the extra pass. */
static unsigned hud_alpha(const u8 *a)
{
    unsigned d = (unsigned)a - 0x9de420;
    unsigned opacity = a[0xeed];
    if (!distant_enabled || d >= 255 * 8704 || d % 8704 || !same_actor(handoffs + d / 8704, a))
        return opacity;
    unsigned elapsed = battle_tick - handoffs[d / 8704].start;
    float t = elapsed / (.9f * tr.rate);
    if (t >= 1)
        return opacity;
    return (unsigned)(opacity * t * t * (3 - 2 * t) + .5f);
}
static void *material;
static float lighting[11][4], eye[4];
static int lit_this_frame;
static long __stdcall watch_draw(void *d, u32 type, u32 base, u32 first, u32 count, u32 start, u32 prim)
{
    if (distant_enabled && distant_drawn && !lit_this_frame && type == 5 && !first && !start && count >= 100) {
        float p[11][4];
        if (RC(d, 110, 4)(d, 0, (u32)p, 11) >= 0 && p[9][3] > 0 && p[10][0] < -1 && p[10][3] > 2 && p[7][3] == 1) {
            void *v = 0, *ps = 0;
            unsigned off = 0, stride = 0;
            RC(d, 101, 5)(d, 0, (u32)&v, (u32)&off, (u32)&stride);
            if (v && stride >= 44 && stride <= 52)
                for (int i = 0; i < 146; i++) {
                    u8 *m = RP(0x8b6b3c, 188 * i);
                    if (!m || !RP(m, 56) || !RWORD(RP(m, 56), 0))
                        continue;
                    u8 *vb = RP(RP(m, 56), 8);
                    if (!vb || v != RP(vb, 12))
                        continue;
                    RC(d, 108, 2)(d, (u32)&ps);
                    if (ps) {
                        if (material)
                            RC(material, 2, 1)(material);
                        material = ps;
                        memcpy(lighting, p, sizeof lighting);
                        RC(d, 95, 4)(d, 148, (u32)eye, 1);
                        lit_this_frame = 1;
                    }
                    break;
                }
            if (v)
                RC(v, 2, 1)(v);
        }
    }
    return grip_draw(d, type, base, first, count, start, prim);
}
static void drop_gpu(void **p)
{
    if (*p)
        RC(*p, 2, 1)(*p);
    *p = 0;
}
static void clear_outfits(void)
{
    for (int i = 0; i < KINDS; i++) {
        drop_gpu(&bank[i].vb);
        drop_gpu(&bank[i].ib);
    }
    drop_gpu(&material);
    lit_this_frame = 0;
    drop_gpu(&rv);
    drop_gpu(&rp);
    drop_gpu(&rd);
    drop_gpu(&stream);
    memset(bank, 0, sizeof bank);

    memset(pair_ids, 0, sizeof pair_ids);
    memset(piece_mesh, 0, sizeof piece_mesh);
    memset(piece_keys, 0, sizeof piece_keys);
    memset(key_variant, 0, sizeof key_variant);
    memset(body_keys, 0, sizeof body_keys);
    memset(totals, 0, sizeof totals);
    next_pair = next_key = WEAPON_BASE;
    clear_owners();
    pe_clear();
}
static int res_init(void *dev)
{
    if (!rv) {
        blends = RC(dev, 91, 3)(dev, (u32)rvs_blend, (u32)&rv) >= 0;
        if (!blends && RC(dev, 91, 3)(dev, (u32)rvs, (u32)&rv) < 0)
            return 1;
    }
    if (!rp && RC(dev, 106, 3)(dev, (u32)rps, (u32)&rp) < 0)
        return 2;
    if (!rd && RC(dev, 86, 3)(dev, (u32)soldier_elements, (u32)&rd) < 0)
        return 3;
    if (!stream && R7(dev, 26)(dev, CAP * sizeof(struct res_item), 0x208, 0, 0, (u32)&stream, 0) < 0)
        return 4;
    return 0;
}
enum { D3DRS_ZENABLE = 7, D3DRS_ZWRITEENABLE = 14, D3DRS_ALPHATESTENABLE = 15, D3DRS_SRCBLEND = 19,
       D3DRS_DESTBLEND = 20, D3DRS_CULLMODE = 22, D3DRS_ZFUNC = 23, D3DRS_ALPHAREF = 24, D3DRS_ALPHAFUNC = 25,
       D3DRS_ALPHABLENDENABLE = 27, D3DRS_FOGENABLE = 28, D3DRS_SEPARATEALPHABLENDENABLE = 206 };
enum { D3DCMP_LESSEQUAL = 4, D3DCMP_GREATER = 5, D3DCULL_CW = 2, D3DBLEND_SRCALPHA = 5,
       D3DBLEND_INVSRCALPHA = 6 };
static int set_states(void *dev, const u32 (*states)[2], unsigned count)
{
    for (unsigned i = 0; i < count; i++)
        if (RC(dev, 57, 3)(dev, states[i][0], states[i][1]) < 0)
            return 0;
    return 1;
}
/** How the parts of a model are drawn, as 0x5BF600 does it: the opaque ones, then of the see-through ones the solid
    pixels, which hide what is behind them, and last their soft edges, which do not. */
enum { OPAQUE_PARTS, SOLID_PIXELS, SOFT_EDGES, DRAW_STEPS };
static const u32 step_states[DRAW_STEPS][3][2] = {
    {{D3DRS_ALPHAFUNC, D3DCMP_GREATER}, {D3DRS_ALPHAREF, 0}, {D3DRS_ZWRITEENABLE, 1}},
    {{D3DRS_ALPHAFUNC, D3DCMP_GREATER}, {D3DRS_ALPHAREF, 192}, {D3DRS_ZWRITEENABLE, 1}},
    {{D3DRS_ALPHAFUNC, D3DCMP_LESSEQUAL}, {D3DRS_ALPHAREF, 192}, {D3DRS_ZWRITEENABLE, 0}},
};
static int render_units(void *dev, float *m)
{
    int why = res_init(dev);
    if (why)
        return why;
    struct res_item *buf = 0;
    if (RC(stream, 11, 5)(stream, 0, figures * sizeof(*buf), (u32)&buf, 0x2000) < 0)
        return 20;
    u32 at = 0;
    for (int i = 0; i < next_key; i++) {
        offsets[i] = at;
        at += totals[i];
    }
    for (u32 i = 0; i < figures; i++)
        buf[offsets[keys[i]]++] = figure_item(items + i, figure_pose[i]);
    RC(stream, 12, 1)(stream);
    static const u32 states[][2] = {{D3DRS_ZENABLE, 1},
                                    {D3DRS_ZFUNC, D3DCMP_LESSEQUAL},
                                    {D3DRS_FOGENABLE, 0},
                                    {D3DRS_ALPHATESTENABLE, 1},
                                    {D3DRS_CULLMODE, D3DCULL_CW},
                                    {D3DRS_ALPHABLENDENABLE, 1},
                                    {D3DRS_SRCBLEND, D3DBLEND_SRCALPHA},
                                    {D3DRS_DESTBLEND, D3DBLEND_INVSRCALPHA},
                                    {D3DRS_SEPARATEALPHABLENDENABLE, 0}};
    if (!set_states(dev, states, sizeof states / sizeof *states))
        return 21;
    if (RC(dev, 87, 2)(dev, (u32)rd) < 0 || RC(dev, 92, 2)(dev, (u32)rv) < 0 || RC(dev, 107, 2)(dev, (u32)rp) < 0 ||
        RC(dev, 94, 4)(dev, 0, (u32)m, 4) < 0 || RC(dev, 102, 3)(dev, 1, 0x80000001) < 0)
        return 22;
    if (pe_bind(dev))
        return 28;
    if (material) {
        if (RC(dev, 107, 2)(dev, (u32)material) < 0 || RC(dev, 109, 4)(dev, 0, (u32)lighting, 7) < 0 ||
            RC(dev, 109, 4)(dev, 10, (u32)lighting[10], 1) < 0 || RC(dev, 94, 4)(dev, 4, (u32)eye, 1) < 0)
            return 26;
    }
    float base_tint[3];
    stage_base_tint(*(const u32 *)0x801AA8, *(const float *const *)0xC23918, *(const float *)0x78EDC4, base_tint);
    for (int step = 0; step < DRAW_STEPS; step++) {
        if (!set_states(dev, step_states[step], sizeof step_states[step] / sizeof *step_states[step]))
            return 21;
        for (int key = 0; key < next_key; key++) {
            u32 count = totals[key];
            if (!count)
                continue;
            /* The six coats share one mesh (0x46AE6C). */
            int k = key >= WEAPON_BASE ? key_mesh[key] : key >= HORSE_MODEL ? HORSE_MODEL : key;
            struct resident *b = bank + k;
            if (!b->vb && (step || pe_mesh(dev, k, b)))
                continue;
            u32 part = step ? b->opaque : 0, end = step ? b->parts : b->opaque;
            if (part == end)
                continue;
            struct mesh_source from = mesh_source(k);
            unsigned variant = key >= WEAPON_BASE ? key_variant[key] : key - k;
            void *texture = from.textures ? soldier_texture(from.textures, variant, from.texture_stride) : 0;
            if (!texture)
                continue;
            if (RC(dev, 65, 3)(dev, 0, (u32)texture) < 0 || RC(dev, 104, 2)(dev, (u32)b->ib) < 0 ||
                RC(dev, 100, 5)(dev, 0, (u32)b->vb, 0, sizeof(struct pe_vertex)) < 0)
                return 23;
            if (RC(dev, 102, 3)(dev, 0, 0x40000000 | count) < 0 ||
                RC(dev, 100, 5)(dev, 1, (u32)stream, (offsets[key] - count) * sizeof(*buf), sizeof(*buf)) < 0)
                return 24;
            for (; part < end; part++) {
                const struct surface *surface = b->range + part;
                if (!surface->length)
                    continue;
                float colors[12];
                apply_surface_tint(colors, surface->color, base_tint);
                if (material && RC(dev, 109, 4)(dev, 7, (u32)colors, 3) < 0)
                    return 27;
                if (R7(dev, 82)(dev, 4, 0, 0, b->vertices, surface->index, surface->length / 3) < 0)
                    return 25;
            }
        }
    }
    return 0;
}
static int draw_batch(void *dev, float *m)
{
    if (!figures)
        return 1;
    if (!upload_poses(dev))
        return 0;
    void *state = 0;
    if (RC(dev, 59, 3)(dev, 1, (u32)&state) < 0)
        return 0;
    int err = render_units(dev, m);
    RC(dev, 102, 3)(dev, 0, 1);
    RC(dev, 102, 3)(dev, 1, 1);
    if (RC(state, 5, 1)(state) < 0 || err)
        note_value("distant soldiers: draw failed", err);
    RC(state, 2, 1)(state);

    return !err;
}
static void formations(void *dev)
{
    if (!distant_enabled || distant_drawn || !dev)
        return;
    distant_drawn = 1;
    lit_this_frame = 0;
    float m[16], fog[4];
    if (RC(dev, 95, 4)(dev, 0, (u32)m, 4) < 0 || RC(dev, 95, 4)(dev, 18, (u32)fog, 1) < 0) {
        return;
    }
    float sides[4][4];
    view_sides(m, sides);
    const float pixel = pixel_size(m);
    int width = *(u8 *)0xc25960, height = *(u8 *)0xc25961;
    const u8 *base = RP(0xc25910, 0);
    if (!base)
        return;
    memset(totals, 0, next_key * sizeof *totals);

    figures = pose_count = 0;
    u32 now = battle_tick;
    scan_live(now);
    for (int pass = 0; pass < 2; pass++) {
        for (int i = 2; i < SQUADS; i++) {
            const u8 *s = SQUAD(i);
            unsigned flags = SQUAD_FLAGS(s);
            int live = !!(flags & SQUAD_ON_FIELD);
            if (live != pass)
                continue;
            if (!(flags & 1) || (flags & DISTANT_EXCLUDED) || !formation_supported(s)) {
                continue;
            }

            last_visible[i] = now;
            if (!live)
                remember_squad(i, s);
            if (live && !owners[i].active)
                continue;
            const struct spot *spots = live ? NULL : squad_spots(i);
            for (int j = 0; j <= (live ? 12 : s[116]); j++) {
                float x, z, sn, cs, facing;
                if (live && !(owners[i].active & member_bits(j)))
                    continue;
                u8 *actor = live ? owners[i].actor[j] : NULL;
                if (live && !actor) {
                    owners[i].active &= ~member_bits(j);
                    continue;
                }
                if (actor) {
                    x = *(float *)(actor + 64);
                    z = *(float *)(actor + 72);
                    facing = *(float *)(actor + 0x54);
                } else
                    x = spots[j].x, z = spots[j].z, facing = spots[j].yaw;

                if (!(x >= 0 && z >= 0 && x < 500 * width && z < 500 * height))
                    continue;
                int a = x / 500, b = z / 500;
                const u8 *v = base + 20 * (a + b * (width + 1)) + 4;
                float u = x / 500 - a, t = z / 500 - b;
                float y = *(short *)v * (1 - u) + *(short *)(v + 20) * u;
                v += 20 * (width + 1);
                y = y * (1 - t) + t * (*(short *)v * (1 - u) + *(short *)(v + 20) * u);
                if (actor)
                    y = *(float *)(actor + 68);
                else if (spots[j].stood)
                    y = spots[j].y;
                float w = x * m[12] + y * m[13] + z * m[14] + m[15];
                /* The game drops a character nearer than this too (0x5056E0). */
                if (!(w >= *(const float *)0x6ce690 && w < 45000) || !figure_in_view(sides, x, y, z))
                    continue;
                float alpha = 1;
                if (w > 40000)
                    alpha *= (45000 - w) / 5000;
                float haze = fog[0] * w + fog[1];
                if (haze >= 1)
                    continue;
                if (haze > 0) {
                    alpha *= 1 - haze;
                }
                if (alpha <= 0)
                    continue;
                u8 *cast = member_cast(s, j);
                if (!cast || cast[6] >= 146) {
                    continue;
                }
                sin_cos(facing, &sn, &cs);
                unsigned pm, ps, motion = 0;
                float frame;
                struct pose_blend change = actor ? change_of(actor) : spots[j].blend;
                if (actor && RP(actor, 0xe98) && RP(actor, 0x18cc)) {
                    pm = RWORD(actor, 0xea0), ps = RP(actor, 0xe98)[0x1c];
                    motion = motion_index(actor), frame = *(float *)(actor + 0x18d8);
                } else {
                    pe_resolve(cast, &pm, &ps);
                    if (!actor && (spots[j].running || spots[j].busy)) {
                        motion = spots[j].motion, frame = spots[j].mframe;
                        if (spots[j].running && motion == 5)
                            frame = pe_wrap(frame, pe_last_frame(ps, 5));
                    } else
                        frame = actor ? idle_frame(now, i, j) : spot_frame(spots + j, now, i, j, pe_idle_length(i, j));
                }
                unsigned k = pm;
                float size = blends ? w * pixel : 0;
                u8 *horse = actor ? linked_horse(actor) : NULL;
                int riding = actor ? horse != NULL : spots[j].mounted;
                if (pose_count + 1 + riding > draw_limit()) {
                    if (!draw_batch(dev, m))
                        return;
                    figures = pose_count = 0;
                    memset(totals, 0, next_key * sizeof *totals);
                }
                unsigned begin = pose_count;
                unsigned mount_bit = 1u << (j + NO_MEMBER);
                if (!riding)
                    owners[i].active &= ~mount_bit;
                unsigned coat = 0, selector = 0;
                if (riding) {
                    unsigned gait;
                    float phase;
                    if (horse) {
                        if (!RP(horse, 0xe98) || !RP(horse, 0x18cc))
                            continue;
                        gait = motion_index(horse);
                        phase = *(float *)(horse + 0x18d8);
                    } else {
                        gait = spots[j].gait, phase = spots[j].gait_frame;
                        motion = spots[j].motion, frame = spots[j].mframe;
                    }
                    /* The mount (0x43FE13) maps to its coat at 0x4B3800. */
                    selector = horse ? horse[0xf3c] : cast[8];
                    coat = ((const u8 *)0x7925ec)[selector];
                    if (HORSE_MODEL + coat >= WEAPON_BASE)
                        continue;
                    if (!queue_pose(HORSE_MODEL, HORSE_SET, gait, phase, NULL, 0, size))
                        continue;
                }
                int draw_body = !live || (owners[i].active & (1u << j));
                if (draw_body && !queue_pose(pm, ps, motion, frame, &change, riding, size)) {
                    pose_count = begin;
                    continue;
                }
                if (riding) {
                    if (!live)
                        owners[i].active |= mount_bit;
                    if (owners[i].active & mount_bit) {
                        figure_pose[figures] = begin;
                        keys[figures] = HORSE_MODEL + coat;
                        totals[HORSE_MODEL + coat]++;
                        items[figures++] = (struct figure){x, y, z, sn, cs, alpha};
                        for (unsigned piece = 0; piece < 5 && selector < MOUNTS; piece++) {
                            unsigned id = ((const u8 *)0x792610)[5 * selector + piece];
                            if (id >= HORSE_PIECES || !RP(0x8a4448, 44 * id))
                                continue;
                            unsigned part_key = piece_key(id, coat);
                            keys[figures] = part_key;
                            totals[part_key]++;
                            items[figures] = items[figures - 1];
                            figure_pose[figures++] = begin;
                        }
                    }
                }
                if (!draw_body)
                    continue;
                if (!live)
                    owners[i].active |= 1u << j;
                figure_pose[figures] = pose_count - 1;
                unsigned variant = actor ? actor[0xeef] : soldier_texture_variant((u32)cast, RWORD(0x9c8fd0, 0), s[0x7d]);
                u32 key = body_key(k, variant);
                keys[figures] = key;
                totals[key]++;
                items[figures++] = (struct figure){x, y, z, sn, cs, alpha};
                if (!live)
                    owners[i].kind[j] = k;
                /* The weapon as 0x461760 attaches it: each rigid part of the grip row on its own bone, row 1 while the
                   motion has 0x2000000. Bit 21 + part of the motion hides a part (0x46ACB0), and 0x187 stands in when
                   the set is not resident (0x461BC0). */
                {
                    unsigned weapon = actor                           ? *(u16 *)(actor + 0xef8)
                                      : pe_set_of(cast[7]) != cast[7] ? 0x187
                                                                      : *(u16 *)(cast + 10);
                    const u8 *me = pe_entry_of(pe_set_of(ps), motion), *skel = pe_skeleton(RP(0x8b6b3c, 188 * pm));
                    if (weapon < 414 && RP(0x7fb5e8, 0) && me && skel) {
                        u8 *desc = RP(0x7fb5e8, 0) + 48 * weapon;
                        u32 mf = RWORD(me, 0x20), grip = !!(mf & 0x2000000), animated = desc[0x25 + grip];
                        for (unsigned part = 0; part < 4; part++) {
                            short id = *(short *)(desc + 2 + 16 * grip + 4 * part);
                            int wb = pe_weapon_slot(desc[4 + 16 * grip + 4 * part]);
                            if (id < 0 || id >= WEAPON_MODELS || !RP(0x8ac960, id * 44) || wb < 0 ||
                                (mf & (1u << (21 + part))) ||
                                (part < 2 && (animated == 3 || animated == part + 1)) ||
                                pe_local(skel, pe_wbone[wb]) < 0)
                                continue;
                            key = weapon_key(id, wb);
                            keys[figures] = key;
                            totals[key]++;
                            items[figures] = items[figures - 1];
                            figure_pose[figures] = pose_count - 1;
                            figures++;
                        }
                    }
                }
            }
        }
    }
    draw_batch(dev, m);
}

static int distant_hook(unsigned id, struct frame *f)
{
    switch (id) {
    case HOOK_BAR_OPACITY:
        /* 0x577AC0 still has the projected anchor and the cast on its stack here, and the actor in edx. */
        if (soldier_bar_is_nameless(*(const u8 *const *)(f->esp + 0x10))) {
            float *y = (float *)(f->esp + 0x20);
            *y = soldier_bar_anchor((int)*y, *(const u32 *)0x7a4578, (const float *)(f->edx + 0xc0),
                                    (const float *)(*(const u32 *)0x9d1270 + 0xc0));
        }
        f->eax = hud_alpha((const u8 *)f->edx);
        return 1;
    case HOOK_CHARACTER_OPACITY:
    case HOOK_ATTACHMENT_OPACITY:
        f->eax = (f->eax & ~255u) | body_alpha((u8 *)(id == HOOK_CHARACTER_OPACITY ? f->edi : f->ebx));
        return 1;
    case HOOK_BAR_SHELL:
        /* 0x576FC0 writes this packet's fills but not the opacity of its shell. */
        *(u8 *)(f->edi + 0x1b) = *(u8 *)(f->esp + 12);
        break;
    case HOOK_MODEL_SUBMIT:
        submit_actor((u32 *)f->esp);
        break;
    case HOOK_FORMATION_APPLIED:
        note_spawn(f);
        break;
    case HOOK_SPAWN_ANCHOR:
        /* 0x440BDF is the ordinary spawn's return address. Units with 0x60 have an anchor of their own (0x440658). */
        if (initializing < SQUADS && !(RWORD(f->esi, 0xbc) & 0x60) && *(u32 *)(f->esp + 0x2c) == 0x440bdf) {
            f->eax = f->ebp + 0x30;
            return 1;
        }
        break;
    case HOOK_IDLE_INITIALIZED:
        seed_idle(f);
        break;
    case HOOK_SQUAD_PUBLISHED: {
        if (initializing >= SQUADS)
            break;
        /* 0x434E90 would also reset the anchor at +0x30 to the last committed point, +0x28. */
        u8 *s = *(u8 **)f->esp;
        RWORD(s, 0x14) = *(u32 *)(f->esp + 4);
        SQUAD_FLAGS(s) |= SQUAD_ON_FIELD;
        hand_over_horses(s, RWORD(s, 0x14));
        retire_squad(s, WALK_SPAWNED);
        return 1;
    }
    case HOOK_BATTLE_RESTORE:
        forget_kept();
        break;
    case HOOK_SQUAD_RELEASE:
        note_leave(f);
        break;
    case HOOK_SQUAD_RESERVED:
        /* The return address of 0x440850, above its 0x68 bytes of locals and four saved registers. */
        begin_spawn((u8 *)f->ebp, *(u32 *)(f->esp + 0x78));
        break;
    case HOOK_ARMY_MOVED:
        walk_tick();
        break;
    case HOOK_BATTLE_TICKED:
        battle_tick++;
        break;
    case HOOK_ACTOR_WITHOUT_MODEL:
        /* The game takes an actor without a model for one that nobody sees, and steps it six ticks at a time, one tick
           in six (0x506E80). A raised actor gets its model only after its first step (0x507890). */
        return in_extra_pass((const u8 *)f->edi);
    case HOOK_MODELS_GIVEN:
        hand_over_changes();
        break;
    case HOOK_UNIT_LOCOMOTION:
        handover(f);
        break;
    case HOOK_UNIT_RECYCLED:
        release_binding(*(u8 **)(f->esp + 4));
        break;
    }
    return 0;
}
