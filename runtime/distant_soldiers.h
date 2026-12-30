static int distant_enabled;
#include "pc_log.h"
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
/** The men drawn in the last frame formations ran in. */
static unsigned distant_men;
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
    unsigned rate = tr.rate;
    if (__builtin_expect(rate == 240, 1))
        return (float)((now + 37u * slot + 103u * squad) % (4u * length)) * .25f;
    unsigned duration = length * rate;
    unsigned offset = (37u * slot + 103u * squad) * rate / 240u * 60u;
    return (float)(((now % duration) * 60u + offset) % duration) / (float)rate;
}
static float idle_frame(unsigned now, unsigned squad, unsigned slot)
{
    return idle_at_length(now, squad, slot, pe_idle_length(squad, slot));
}
static unsigned motion_index(const u8 *a)
{
    return (RWORD(a, 0x18cc) - RWORD(RP(a, 0xe98), 8)) / 36;
}

static void *rv, *rv_plain, *rp, *rd, *stream;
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
static u32 keys[CAP], totals[DRAW_KEYS];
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
#include "soldier_shown.h"
#include "soldier_rest.h"
#include "soldier_fight.h"
#include "soldier_fallen.h"
#include "soldier_walk.h"
#include "soldier_transfer.h"
#include "soldier_device.h"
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
    forget_own_states();
    for (int i = 0; i < KINDS; i++) {
        drop_gpu(&bank[i].vb);
        drop_gpu(&bank[i].ib);
    }
    drop_gpu(&material);
    lit_this_frame = 0;
    drop_gpu(&rv);
    drop_gpu(&rv_plain);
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
        long result = RC(dev, 91, 3)(dev, (u32)rvs_blend, (u32)&rv);
        blends = result >= 0;
        if (blends)
            note_once("distant soldiers: Direct3D took the shader that mixes two poses", 0);
        else
            soldier_problem("distant soldiers: Direct3D refused the shader that mixes two poses", result);
        if (!blends && RC(dev, 91, 3)(dev, (u32)rvs, (u32)&rv) < 0)
            return 1;
        if (blends && !rv_plain)
            RC(dev, 91, 3)(dev, (u32)rvs, (u32)&rv_plain);
    }
    if (!rp && RC(dev, 106, 3)(dev, (u32)rps, (u32)&rp) < 0)
        return 2;
    if (!rd && RC(dev, 86, 3)(dev, (u32)soldier_elements, (u32)&rd) < 0)
        return 3;
    if (!stream && R7(dev, 26)(dev, CAP * sizeof(struct res_item), 0x208, 0, 0, (u32)&stream, 0) < 0)
        return 4;
    return 0;
}
struct draw_key {
    u16 key, k;
    void *texture;
    u32 off, n[4];
};

static int render_units(void *dev, float *m)
{
    _Static_assert(sizeof(struct figure) == 24, "figure size");
    static u16 active_keys[DRAW_KEYS], b_cnt[DRAW_KEYS][4];
    static u32 b_pos[DRAW_KEYS][4];
    static struct draw_key draw_keys[DRAW_KEYS];
    u32 active_count = 0;
    for (int i = 0; i < next_key; i++) {
        if (!totals[i])
            continue;
        active_keys[active_count++] = (u16)i;
        b_cnt[i][0] = b_cnt[i][1] = b_cnt[i][2] = b_cnt[i][3] = 0;
    }
    for (u32 i = 0; i < figures; i++) {
        u32 b = (requests[figure_pose[i]].part != 0.f ? 2u : 0u) | (items[i].alpha < 1.f ? 1u : 0u);
        b_cnt[keys[i]][b]++;
    }
    u32 at = 0, any_fading = 0, draw_count = 0;
    for (u32 ai = 0; ai < active_count; ai++) {
        u16 key = active_keys[ai];
        u32 off = at;
        for (int b = 0; b < 4; b++) {
            b_pos[key][b] = at;
            at += b_cnt[key][b];
        }
        any_fading |= b_cnt[key][1] | b_cnt[key][3];
        /* The six coats share one mesh (0x46AE6C). */
        u16 k = (u16)(key >= WEAPON_BASE ? key_mesh[key] : key >= HORSE_MODEL ? HORSE_MODEL : key);
        struct resident *res = bank + k;
        if (!res->vb) {
            int fault = pe_mesh(dev, k, res);
            if (fault) {
                soldier_problem("distant soldiers: a model left out, its mesh failed", fault);
                continue;
            }
        }
        struct mesh_source from = mesh_source(k);
        unsigned variant = key >= WEAPON_BASE ? key_variant[key] : (unsigned)(key - k);
        void *texture = from.textures ? soldier_texture(from.textures, variant, from.texture_stride) : 0;
        if (!texture) {
            soldier_problem("distant soldiers: a model left out, it has no texture", 0);
            continue;
        }
        draw_keys[draw_count++] = (struct draw_key){key, k, texture, off,
                                                    {b_cnt[key][0], b_cnt[key][1], b_cnt[key][2], b_cnt[key][3]}};
    }
    struct res_item *buf = 0;
    if (RC(stream, 11, 5)(stream, 0, figures * sizeof(*buf), (u32)&buf, 0x2000) < 0)
        return 20;
    struct res_item prev_item = {0};
    u32 prev_pose = ~0u;
    for (u32 i = 0; i < figures; i++) {
        u32 key = keys[i], p = figure_pose[i];
        u32 b = (requests[p].part != 0.f ? 2u : 0u) | (items[i].alpha < 1.f ? 1u : 0u);
        int same = 0;
        if (i != 0 && p == prev_pose) {
            const u32 *fa = (const u32 *)(items + i), *fb = (const u32 *)(items + i - 1);
            same = ((fa[0] ^ fb[0]) | (fa[1] ^ fb[1]) | (fa[2] ^ fb[2]) | (fa[3] ^ fb[3]) | (fa[4] ^ fb[4])
                    | (fa[5] ^ fb[5])) == 0;
        }
        if (!same) {
            prev_item = figure_item(items + i, p);
            prev_pose = p;
        }
        buf[b_pos[key][b]++] = prev_item;
    }
    RC(stream, 12, 1)(stream);
    for (u32 i = 1; i < draw_count; i++) {
        struct draw_key cur = draw_keys[i];
        u32 j = i;
        while (j > 0
               && (draw_keys[j - 1].k > cur.k
                   || (draw_keys[j - 1].k == cur.k && (u32)draw_keys[j - 1].texture > (u32)cur.texture))) {
            draw_keys[j] = draw_keys[j - 1];
            j--;
        }
        draw_keys[j] = cur;
    }
    int refused = set_scene(dev, m, material ? material : rp);
    if (refused)
        return refused;
    if (material && !set_light(dev, lighting, eye))
        return 26;
    float base_tint[3];
    stage_base_tint(*(const u32 *)0x801AA8, *(const float *const *)0xC23918, *(const float *)0x78EDC4, base_tint);
    void *last_tex = (void *)1, *last_vb = (void *)1, *last_ib = (void *)1, *last_vs = rv;
    void *vs_exact = rv_plain ? rv_plain : rv;
    u32 last_first = ~0u, last_count = ~0u;
    const float *last_color = NULL;
    for (int step = 0; step < DRAW_STEPS; step++) {
        if (step == OPAQUE_FADING && !any_fading)
            continue;
        if (!set_step(dev, step))
            return 21;
        int opaque_step = step <= OPAQUE_FADING;
        for (u32 ai = 0; ai < draw_count; ai++) {
            const struct draw_key *dk = draw_keys + ai;
            struct resident *b = bank + dk->k;
            u32 part0 = opaque_step ? 0 : b->opaque, end = opaque_step ? b->opaque : b->parts;
            if (part0 == end)
                continue;
            u32 ranges[2][2];
            if (step == OPAQUE_PARTS) {
                ranges[0][0] = dk->off, ranges[0][1] = dk->n[0];
                ranges[1][0] = dk->off + dk->n[0] + dk->n[1], ranges[1][1] = dk->n[2];
            } else if (step == OPAQUE_FADING) {
                ranges[0][0] = dk->off + dk->n[0], ranges[0][1] = dk->n[1];
                ranges[1][0] = dk->off + dk->n[0] + dk->n[1] + dk->n[2], ranges[1][1] = dk->n[3];
            } else {
                ranges[0][0] = dk->off, ranges[0][1] = dk->n[0] + dk->n[1];
                ranges[1][0] = dk->off + dk->n[0] + dk->n[1], ranges[1][1] = dk->n[2] + dk->n[3];
            }
            if (!(ranges[0][1] | ranges[1][1]))
                continue;
            if (!set_mesh(dev, dk->texture, b->vb, b->ib, &last_tex, &last_vb, &last_ib))
                return 23;
            for (int kind = 0; kind < 2; kind++) {
                u32 first = ranges[kind][0], count = ranges[kind][1];
                if (!count)
                    continue;
                void *want_vs = kind == 0 ? vs_exact : rv;
                if (last_vs != want_vs) {
                    if (RC(dev, 92, 2)(dev, (u32)want_vs) < 0)
                        return 22;
                    last_vs = want_vs;
                }
                if (!set_instances(dev, stream, first, count, &last_first, &last_count))
                    return 24;
                for (u32 part = part0; part < end; part++) {
                    const struct surface *surface = b->range + part;
                    if (!surface->length)
                        continue;
                    if (material && surface->color != last_color) {
                        float colors[12];
                        apply_surface_tint(colors, surface->color, base_tint);
                        if (!set_tint(dev, colors))
                            return 27;
                        last_color = surface->color;
                    }
                    if (R7(dev, 82)(dev, 4, 0, 0, b->vertices, surface->index, surface->length / 3) < 0)
                        return 25;
                }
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
    int err = res_init(dev);
    if (err) {
        soldier_problem("distant soldiers: draw failed", err);
        return 0;
    }
    struct kept_states before;
    long result = keep_states(dev, &before);
    if (result < 0) {
        soldier_problem("distant soldiers: not drawn, the game's drawing states were not saved", result);
        return 0;
    }
#ifdef WOZMOD_EARLY_Z_H
    ez_in_distant = 1;
#endif
    err = render_units(dev, m);
#ifdef WOZMOD_EARLY_Z_H
    ez_in_distant = 0;
#endif
    if (err)
        soldier_problem("distant soldiers: draw failed", err);
    if ((result = give_back_states(dev, &before)) < 0)
        soldier_problem("distant soldiers: the game's drawing states did not come back", result);
    return !err;
}
/** The opacity of a man at view depth w, by the haze and by how far men are drawn, or 0. */
__attribute__((target("sse2,fpmath=sse")))
static float opacity_at(float w, const float fog[4])
{
    float alpha = w > 40000 ? (45000 - w) * (1.f / 5000.f) : 1, haze = fog[0] * w + fog[1];
    return haze >= 1 || alpha <= 0 ? 0 : haze > 0 ? alpha * (1 - haze) : alpha;
}
/** Adds the weapon of the last figure, who shows the last pose, as 0x461760 attaches it: each rigid part of the grip row on
    its own bone, row 1 while the motion has 0x2000000. Bit 21 + part of the motion hides a part (0x46ACB0). It is the
    actor's, or without one the cast's, for which 0x187 stands in when the set is not resident (0x461BC0). */
__attribute__((target("sse2,fpmath=sse")))
static void add_weapon(const u8 *cast, const u8 *actor, unsigned pm, unsigned ps, unsigned motion)
{
    unsigned weapon = actor                           ? *(const u16 *)(actor + 0xef8)
                      : pe_set_of(cast[7]) != cast[7] ? 0x187
                                                      : *(const u16 *)(cast + 10);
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
            u32 key = weapon_key(id, wb);
            keys[figures] = key;
            totals[key]++;
            items[figures] = items[figures - 1];
            figure_pose[figures] = pose_count - 1;
            figures++;
        }
    }
}
/** The camera and fog that formations drew this frame's men by. */
static struct view {
    float m[16], fog[4], sides[4][4], near_clip, pixel;
    int fresh;
} drawn_view;
/** Draws the men who fall (soldier_fallen.h). Call it where the game draws its own faded characters (0x5B2A70): what
    shows through them has to be there first, and formations comes before the rest of the ground. */
__attribute__((target("sse2,fpmath=sse"), force_align_arg_pointer))
static void draw_fallen(void *dev)
{
    struct view *v = &drawn_view;
    if (!v->fresh || !dev)
        return;
    v->fresh = 0;
    memset(totals, 0, next_key * sizeof *totals);
    figures = pose_count = 0;
    for (const struct fallen *f = fallen; f < fallen + FALLEN_MOST; f++) {
        if (!f->left)
            continue;
        struct spot at = part_way(&f->seen, step.left);
        float w = at.x * v->m[12] + at.y * v->m[13] + at.z * v->m[14] + v->m[15], sn, cs;
        float alpha = opacity_at(w, v->fog) * opacity_of(f, step.left);
        if (!(w >= v->near_clip && w < 45000) || !figure_in_view(v->sides, at.x, at.y, at.z) || alpha <= 0)
            continue;
        if (pose_count + 1 > draw_limit()) {
            if (!draw_batch(dev, v->m))
                return;
            figures = pose_count = 0;
            memset(totals, 0, next_key * sizeof *totals);
        }
        unsigned pm, ps;
        pe_resolve(f->cast, &pm, &ps);
        if (!queue_pose(pm, ps, at.motion, at.mframe, &at.blend, 0, w * v->pixel))
            continue;
        sin_cos(at.yaw, &sn, &cs);
        u32 key = body_key(pm, soldier_texture_variant((u32)f->cast, RWORD(0x9c8fd0, 0), f->side));
        figure_pose[figures] = pose_count - 1;
        keys[figures] = key;
        totals[key]++;
        items[figures++] = (struct figure){at.x, at.y, at.z, sn, cs, alpha};
        add_weapon(f->cast, NULL, pm, ps, at.motion);
    }
    draw_batch(dev, v->m);
}
__attribute__((target("sse2,fpmath=sse"), force_align_arg_pointer))
static void formations(void *dev)
{
    if (!distant_enabled || distant_drawn || !dev)
        return;
    distant_drawn = 1;
    lit_this_frame = 0;
    float m[16], fog[4];
    long result = 0;
#ifdef WOZMOD_CONST_CACHE_H
    if (dev == const_cache_device && vs_const_valid[0] && vs_const_valid[1] && vs_const_valid[2] && vs_const_valid[3]
        && vs_const_valid[18]) {
        memcpy(m, vs_const_shadow[0], 64);
        memcpy(fog, vs_const_shadow[18], 16);
    } else {
        const_cache_flush_constants(dev);
        result = RC(dev, 95, 4)(dev, 0, (u32)m, 4);
        if (result >= 0)
            result = RC(dev, 95, 4)(dev, 18, (u32)fog, 1);
    }
#else
    result = RC(dev, 95, 4)(dev, 0, (u32)m, 4);
    if (result >= 0)
        result = RC(dev, 95, 4)(dev, 18, (u32)fog, 1);
#endif
    if (result < 0) {
        soldier_problem("distant soldiers: not drawn, Direct3D did not tell the camera or the fog", result);
        return;
    }
    float sides[4][4];
    view_sides(m, sides);
    const float pixel = pixel_size(m);
    const float near_clip = *(const float *)0x6ce690;
    const float inv_cell = 1.f / 500.f;
    int width = *(u8 *)0xc25960, height = *(u8 *)0xc25961;
    const float max_x = 500.f * width, max_z = 500.f * height;
    const u8 *base = RP(0xc25910, 0);
    if (!base) {
        soldier_problem("distant soldiers: not drawn, the stage has no ground", 0);
        return;
    }
    memset(totals, 0, next_key * sizeof *totals);

    figures = pose_count = distant_men = 0;
    u32 now = battle_tick;
    const float left = step.left;
    int has_facing = 0;
    float last_facing = 0.f, last_sn = 0.f, last_cs = 1.f;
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
            unsigned men = live ? 13u : (s[116] < 12 ? (unsigned)s[116] + 1u : 13u);
            const struct kept *kf = live ? NULL : kept_for(i, kept + i);
            int fast_shown = !live && kf && kf->n >= men && shown_men[i] >= men;
            const struct spot *spots = (live || fast_shown) ? NULL : squad_spots(i);
            for (unsigned j = 0; j < men; j++) {
                float x, y, z, sn, cs, facing;
                if (live && !(owners[i].active & member_bits(j)))
                    continue;
                u8 *actor = live ? owners[i].actor[j] : NULL;
                if (live && !actor) {
                    owners[i].active &= ~member_bits(j);
                    continue;
                }
                const struct shown *sh = fast_shown ? &shown[i][j] : NULL;
                int stood;
                if (actor) {
                    x = *(float *)(actor + 64);
                    y = *(float *)(actor + 68);
                    z = *(float *)(actor + 72);
                    stood = 1;
                } else if (sh) {
                    x = sh->at.x - left * sh->x;
                    z = sh->at.z - left * sh->z;
                    y = sh->at.y - left * sh->y;
                    stood = sh->at.stood;
                } else {
                    x = spots[j].x;
                    y = spots[j].y;
                    z = spots[j].z;
                    stood = spots[j].stood;
                }

                if (!(x >= 0 && z >= 0 && x < max_x && z < max_z))
                    continue;
                if (!stood) {
                    float fx = x * inv_cell, fz = z * inv_cell;
                    int a = (int)fx, b = (int)fz;
                    const u8 *v = base + 20 * (a + b * (width + 1)) + 4;
                    float u = fx - a, t = fz - b;
                    y = *(short *)v * (1 - u) + *(short *)(v + 20) * u;
                    v += 20 * (width + 1);
                    y = y * (1 - t) + t * (*(short *)v * (1 - u) + *(short *)(v + 20) * u);
                }
                float w = x * m[12] + y * m[13] + z * m[14] + m[15];
                /* The game drops a character nearer than this too (0x5056E0). */
                if (!(w >= near_clip && w < 45000) || !figure_in_view(sides, x, y, z))
                    continue;
                float alpha = opacity_at(w, fog);
                if (alpha <= 0)
                    continue;
                u8 *cast = member_cast(s, j);
                if (!cast || cast[6] >= 146) {
                    continue;
                }
                struct spot lazy_spot;
                const struct spot *sp = spots ? spots + j : NULL;
                if (sh) {
                    lazy_spot = sh->at;
                    lazy_spot.x = x, lazy_spot.y = y, lazy_spot.z = z;
                    lazy_spot.yaw -= left * sh->yaw;
                    lazy_spot.mframe = frame_before(lazy_spot.mframe, left * sh->frame, sh->wrap);
                    lazy_spot.gait_frame = frame_before(lazy_spot.gait_frame, left * sh->gait_frame, sh->gait_wrap);
                    lazy_spot.blend.left += left * sh->change;
                    sp = &lazy_spot;
                }
                facing = actor ? *(float *)(actor + 0x54) : sp->yaw;
                if (!has_facing || facing != last_facing) {
                    sin_cos(facing, &last_sn, &last_cs);
                    last_facing = facing;
                    has_facing = 1;
                }
                sn = last_sn, cs = last_cs;
                unsigned pm, ps, motion = 0;
                float frame;
                struct pose_blend change = actor ? change_of(actor) : sp->blend;
                if (actor && RP(actor, 0xe98) && RP(actor, 0x18cc)) {
                    pm = RWORD(actor, 0xea0), ps = RP(actor, 0xe98)[0x1c];
                    motion = motion_index(actor), frame = *(float *)(actor + 0x18d8);
                } else {
                    pe_resolve(cast, &pm, &ps);
                    if (!actor && (sp->running || sp->busy)) {
                        motion = sp->motion, frame = sp->mframe;
                        if (sp->running && motion == 5)
                            frame = pe_wrap(frame, pe_last_frame(ps, 5));
                    } else
                        frame = actor ? idle_frame(now, i, j) : spot_frame(sp, now, i, j, pe_idle_length(i, j));
                }
                unsigned k = pm;
                float size = blends ? w * pixel : 0;
                u8 *horse = actor ? linked_horse(actor) : NULL;
                int riding = actor ? horse != NULL : sp->mounted;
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
                        gait = sp->gait, phase = sp->gait_frame;
                        motion = sp->motion, frame = sp->mframe;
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
                distant_men++;
                figure_pose[figures] = pose_count - 1;
                unsigned variant = actor ? actor[0xeef] : soldier_texture_variant((u32)cast, RWORD(0x9c8fd0, 0), s[0x7d]);
                u32 key = body_key(k, variant);
                keys[figures] = key;
                totals[key]++;
                items[figures++] = (struct figure){x, y, z, sn, cs, alpha};
                if (!live)
                    owners[i].kind[j] = k;
                add_weapon(cast, actor, pm, ps, motion);
            }
        }
    }
    draw_batch(dev, m);
    drawn_view = (struct view){.near_clip = near_clip, .pixel = blends ? pixel : 0, .fresh = 1};
    memcpy(drawn_view.m, m, sizeof m), memcpy(drawn_view.fog, fog, sizeof fog);
    memcpy(drawn_view.sides, sides, sizeof sides);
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
