"""Exercise the formation roster and the GPU row planner without a game or a graphics device."""

import ctypes
import math
import os
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from wozmod.runtime import layout, soldier_shader
from wozmod.runtime.english_runtime import HOOKS


@pytest.fixture(scope="module")
def soldiers(c_library):
    lib = c_library("soldiers", r'''
#include <string.h>
typedef unsigned char u8;
#define SQUADS 388
static u8 units[222 * 0xd0];
#define UNIT(i) (units + (i) * 0xd0)
#include "soldier_roster.h"
#include "soldier_rows.h"

typedef unsigned short u16;
#include "soldier_hud.h"
#include "soldier_lighting.h"
typedef unsigned u32;
#define RWORD(s, off) (*(const u32 *)((const u8 *)(s) + (off)))
#include "soldier_vertex.h"
#include "soldier_mesh.h"
int strip(const struct model_part *part, const u16 *source, int shift, u16 *out) { return copy_strip(part, source, shift, out); }
void row_of(const u32 *palette, u32 j, u32 bones, u32 *out) { palette_row(palette, j, bones, out, out + 1); }
int corners(const struct model_part *part, const u8 *source, u32 stride, const int *entry, u32 bones, struct pe_vertex *out) {
    return copy_corners(part, source, stride, entry, bones, out);
}
int hang(const struct model_part *part, const void *source, const float (*rest)[4], const struct cloth_hold *holds, u32 driven,
         const int *entry, struct pe_vertex *out) {
    struct cloth cloth = {.points = 16, .driven = driven};
    return copy_cloth(part, source, &(struct hung_cloth){&cloth, rest, holds, {1, 0}}, entry, 2, out);
}
#define RP(s, off) (*(u8 **)((u8 *)(s) + (off)))
#include "soldier_texture.h"
#include "soldier_view.h"
int in_view(const float *view_projection, float x, float y, float z) {
    float sides[4][4];
    view_sides(view_projection, sides);
    return figure_in_view(sides, x, y, z);
}

unsigned tex_variant(unsigned cast_addr, unsigned cast_base, unsigned squad_variant) {
    return soldier_texture_variant(cast_addr, cast_base, squad_variant);
}
unsigned tex_offset(unsigned variant, unsigned stride, unsigned tex_count) {
    return soldier_texture_offset(variant, stride, tex_count);
}
/* A horse's texture set: +8 the count, +16 the list. */
int coat(unsigned variant, unsigned count) {
    static int texture[6];
    static void *object[6], *list[6], *set[8];
    for (int i = 0; i < 6; i++)
        object[i] = texture + i, list[i] = object + i;
    *(u32 *)((u8 *)set + 8) = count;
    *(void ***)((u8 *)set + 16) = list;
    int *found = soldier_texture((u8 *)set, variant, 1);
    return found ? found - texture : -1;
}

void base_tint(unsigned flags, const float *zone, float bright, float *out) {
    stage_base_tint(flags, zone, bright, out);
}
void tint_surface(float *out, const float *surface, const float *tint) {
    apply_surface_tint(out, surface, tint);
}

const struct soldier_element *vertex_layout(void) { return soldier_elements; }
static unsigned queries;
static void place_follower(const u8 *s, unsigned slot, float v[4], float yaw) {
    queries++;
    if (slot != 3) { /* the third slot is blocked */
        v[0] += slot;
        v[2] += yaw + v[1];
    }
}
struct kept_member { float x, y, z, before[3], pivot_x, pivot_y, pivot_z; };
#include "soldier_follow.h"
static struct follow_plan plan;
static u8 squad[0x88];
/* The leader's body leans 1 to the side of his feet and has its hip at hip. */
void prepare(int x, int hip, int yaw, int size, int generation) {
    struct kept_member leader = {.x = x - 1, .y = 50, .z = 100, .pivot_x = 1, .pivot_y = hip - 50};
    squad[0x74] = size;
    plan_followers(&plan, squad, &leader, yaw, generation);
}
unsigned query_count(void) { return queries; }
void target(unsigned slot, float *out) {
    memcpy(out, follow_target(&plan, squad, slot), 2 * sizeof(float));
}

/* A wall at x=10 and another at z=20. The stock sweep writes the
   contact and its normal into the same workspace on each collision. */
static float contact[8];
static int sweep_clear(const float *from, const float *to, float radius) {
    for (int axis = 0; axis <= 2; axis += 2) {
        float plane = (axis ? 20 : 10) - radius;
        if (to[axis] <= plane)
            continue;
        float t = (plane - from[axis]) / (to[axis] - from[axis]);
        memset(contact, 0, sizeof contact);
        for (int i = 0; i < 3; i++)
            contact[i] = from[i] + t * (to[i] - from[i]);
        contact[4 + axis] = -1;
        return 0;
    }
    return 1;
}
#include "soldier_slide.h"
#include "soldier_facing.h"
#include "soldier_yield.h"
/* Whether the man nearer to the player steps aside, with these fields of the pair. */
int nearer_yields(const u8 *nearer, const u8 *farther) {
    struct pusher men[2];
    const u8 *of[2] = {nearer, farther};
    for (int i = 0; i < 2; i++)
        men[i] = (struct pusher){.ef0 = i, .keeps = of[i][0], .hold = of[i][1], .cls = of[i][2], .runs = of[i][3],
                                 .lvl = of[i][4]};
    return steps_aside(men, men + 1);
}
/* The leader stands nearest to the man at 0, the man of slot n is n steps farther, and gone has fallen. */
int fights(unsigned slot, int seeks_leader, unsigned gone) {
    struct foe foes[13];
    unsigned n = 0;
    for (unsigned i = 0; i < 7; i++)
        if (i != gone)
            foes[n++] = (struct foe){10 + i, 0, i};
    const struct foe *foe = chosen_foe(foes, n, slot, seeks_leader, 0, 0);
    return foe ? foe->slot : -1;
}
/* Ground 300 up from x=-200 on. The sweep's wall, whose face a man meets at x=-35, makes the rest of it a wall's top. */
#define STEP_UP 50.f
static void to_map(float *map, const float *world) { map[0] = world[0] + 1000, map[1] = world[2] + 1000; }
static void to_world(float *world, const float *map) {
    world[0] = map[0] - 1000, world[1] = map[0] < 800 ? 0 : -300, world[2] = map[1] - 1000, world[3] = 1;
}
static int cell_open(const float *map) { return map[0] < 940 || map[0] > 1000; }
#include "soldier_ground.h"
float moved_at_a_raise(float x, float y) {
    float at[3] = {x, -y, -500};
    leave_wall((float[]){-600, 0, -500}, at);
    return __builtin_sqrtf((at[0] - x) * (at[0] - x) + (at[2] + 500) * (at[2] + 500));
}
float height_at(float x, float y) {
    return -level_at(squad, &(struct kept_member){.before = {0, -y, -500}}, x, -500);
}
float pushed_to(float x, float own) {
    struct kept_member m = {x, -300, -500, {own, -300, -500}};
    m.y = level_at(squad, &m, x, -500);
    keep_off_edge(squad, &m, own, -500);
    return m.x;
}
int cell(float position) { return push_coord(position); }
void move_to(float *to) { walk_slide((float[]){0, 0, 0, 1}, to, 2, contact); }
/* A leader whose squad marches step a tick along x, through the wall at x=10. */
float behind_after(int ticks, float step, float radius) {
    float at[4] = {0, 0, 0, 1}, off[2] = {0, 0}, place = 0;
    for (int i = 0; i < ticks; i++) {
        float to[4] = {(place += step) + off[0], 0, off[1], 1};
        walk_slide(at, to, 2, contact);
        off[0] = to[0] - place, off[1] = to[2];
        hold_within(off, off + 1, radius * radius);
        at[0] = place + off[0], at[2] = off[1];
    }
    return place - at[0];
}
int bar_nameless(const u8 *cast) { return soldier_bar_is_nameless(cast); }
int bar_y(int anchor, unsigned h, int depth) {
    float pos[3] = {0, 0, depth};
    float matrix[16] = {[5] = 2, [11] = 1};
    return soldier_bar_anchor(anchor, h, pos, matrix);
}

/* The rider's motions 0x57 to 0x5F: each goes on as itself, 0x5D (a blow) as 0x57. */
static const u8 *pe_entry_of(unsigned set, unsigned motion) {
    static u8 entry[36];
    *(short *)(entry + 4) = motion == 0x5d ? 0x57 : motion;
    return entry;
}
static float pe_last_frame(unsigned set, unsigned motion) { return motion == 0x5d ? 2 : 30; }
#include "soldier_gait.h"
unsigned gait_after(unsigned gait, unsigned sector) { return next_gait(gait, sector); }
static struct ride ridden;
void mount_as(unsigned gait, unsigned seat, int frame) {
    ridden = (struct ride){.gait = gait, .seat = seat, .seat_frame = frame};
}
unsigned sit(unsigned gait) {
    ridden.gait = gait;
    step_seat(&ridden, 0, 1);
    return ridden.seat << 8 | (unsigned)ridden.seat_frame;
}

unsigned assign(unsigned unit, unsigned squad, unsigned member) {
    bindings[unit] = (struct binding){squad, member, new_identity()};
    return bindings[unit].identity;
}
static unsigned entering;
void take_over(void) { entering = MAN | HORSE; }
unsigned drawn(int horse, unsigned alpha) { return entering_alpha(&entering, horse ? HORSE : MAN, alpha); }
void retire(unsigned unit) { release_binding(UNIT(unit)); }
unsigned find(unsigned unit, unsigned squad) { return unit_index(UNIT(unit), squad); }
int replan(int previous, int goal, int destination) {
    return invalidated((float[]){7, previous}, (float[]){7, goal}, (float[]){7, destination});
}
int mounted(int leader_count, unsigned j, unsigned flags, unsigned record, unsigned mode) {
    unsigned squad[34] = {0};
    squad[32] = flags;
    u8 *s = (u8 *)squad;
    *(short *)(s + 0x4e) = leader_count;
    return requests_mount(s, j, record, mode);
}
void begin(void) { empty_atlas(); pose_count = 0; pe_rows = PE_ROWS_FIRST; }
unsigned texture_rows(void) { return pe_rows; }
void pose(int model, int set, int entry, float frame, int lines) {
    requests[pose_count++] = (struct pose_request){model, set, 1, lines, units + entry, frame};
}
void ride(int gait) {
    pose(146, 129, gait, 0, 2);
    pose(67, 67, 87, 0, 3);
    requests[pose_count - 1].riding = 1;
}
unsigned upload(void) { plan_rows(); pose_count = 0; return missing_count; }
unsigned row(unsigned i) { return pose_v[i] * PE_H; }
unsigned battle(int phase) {
    for (unsigned i = 0; i < FIGURE_LIMIT; i++)
        pose(1, 2, 3, (i + phase) * 60.f / 165, 3);
    return upload();
}
''')
    lib.cell.argtypes = [ctypes.c_float]
    for heights in lib.height_at, lib.pushed_to, lib.moved_at_a_raise:
        heights.argtypes = [ctypes.c_float] * 2
        heights.restype = ctypes.c_float
    lib.behind_after.argtypes = [ctypes.c_int, ctypes.c_float, ctypes.c_float]
    lib.behind_after.restype = ctypes.c_float
    lib.vertex_layout.restype = ctypes.POINTER(ctypes.c_uint16 * 4)
    lib.pose.argtypes = [ctypes.c_int] * 3 + [ctypes.c_float, ctypes.c_int]
    lib.base_tint.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_float), ctypes.c_float,
                              ctypes.POINTER(ctypes.c_float)]
    lib.tint_surface.argtypes = [ctypes.POINTER(ctypes.c_float)] * 3
    return lib


def test_recycled_unit_cannot_inherit_a_previous_handover(soldiers):
    first = soldiers.assign(221, 387, 12)
    assert soldiers.find(221, 387) == 12
    assert soldiers.find(221, 131) == 13
    soldiers.retire(221)
    assert soldiers.find(221, 387) == 13
    assert soldiers.assign(221, 387, 12) != first


def test_path_refresh_uses_both_the_request_and_destination(soldiers):
    assert not soldiers.replan(1200, 1200, 0)
    assert not soldiers.replan(1200, 1000, 0)
    assert soldiers.replan(1200, 1001, 0)


def test_fractional_poses_share_only_an_identical_motion(soldiers):
    soldiers.begin()
    for model, motion_set, entry, rate in [
        (1, 2, 3, 144), (1, 2, 3, 165), (1, 2, 3, 144),
        (1, 2, 4, 144), (1, 3, 3, 144), (2, 2, 3, 144),
    ]:
        soldiers.pose(model, motion_set, entry, 60 / rate, 2)
    assert soldiers.upload() == 5
    assert [soldiers.row(i) for i in range(6)] == [0, 2, 0, 4, 6, 8]


def test_officer_mount_does_not_spread_to_the_escort_or_a_replacement(soldiers):
    """Stage 135, squad 7: the officer's record alone does not request a horse."""
    assert soldiers.mounted(1, 0, 0x80c09, 2, 0)
    assert not soldiers.mounted(1, 1, 0x80c09, 2, 0)
    assert not soldiers.mounted(0, 0, 0x80c09, 2, 0)
    assert not soldiers.mounted(1, 0, 0xc09, 2, 0)
    assert not soldiers.mounted(1, 0, 0x80c09, 2, 4)
    assert soldiers.mounted(1, 1, 0xc09, 4, 0)


def test_a_horse_starts_and_stops_through_its_own_motions(soldiers):
    """A stop cut to idle, or a start that ignores its side, turns a distant horse on the spot."""
    any_idle, forward, back, left, right = 0xffff, 1 << 26, 1 << 27, 1 << 28, 1 << 29
    standing = [soldiers.gait_after(1, way) for way in (0, forward, back, left, right, forward | left, back | right)]
    assert standing == [1, 3, 4, 5, 6, 3, 4]
    assert [soldiers.gait_after(gait, forward) for gait in (3, 6, 7, 8)] == [3, 6, 7, 8]
    assert [soldiers.gait_after(gait, 0) for gait in (3, 6, 7, 8)] == [any_idle, any_idle, 8, 8]


def test_a_rider_follows_his_horse_but_finishes_a_blow(soldiers):
    """A rider handed over in the middle of a gait must neither restart it nor lose his blow."""
    soldiers.mount_as(7, 0x58, 12)
    assert soldiers.sit(7) == 0x58 << 8 | 13
    assert soldiers.sit(8) == 0x57 << 8 | 0
    assert soldiers.sit(8) == 0x57 << 8 | 1
    soldiers.mount_as(7, 0x5d, 1)
    assert [soldiers.sit(7) for _ in range(3)] == [0x5d << 8 | 2, 0x57 << 8 | 0, 0x58 << 8 | 0]


def test_a_horse_stays_visible_until_its_own_fade_is_through(soldiers):
    """The game fades a horse in under a rider who is full from the start: his handover once hid the horse."""
    soldiers.take_over()
    assert soldiers.drawn(0, 128) == 128
    assert [soldiers.drawn(1, alpha) for alpha in (0, 8, 128, 64)] == [128, 128, 128, 64]
    assert soldiers.drawn(0, 64) == 64


def test_rider_row_follows_the_current_horse_pose(soldiers):
    soldiers.begin()
    for gait in (0, 7, 0):
        soldiers.ride(gait)
    assert soldiers.upload() == 4
    assert [soldiers.row(i) for i in range(6)] == [0, 2, 5, 7, 0, 2]
    soldiers.ride(7)
    assert soldiers.upload() == 0
    assert soldiers.row(1) == 7
    soldiers.battle(0)
    soldiers.battle(5000)
    soldiers.ride(0)
    assert soldiers.upload() == 2


def test_the_pose_texture_is_as_high_as_the_battle_needs(soldiers):
    """Bug: a skirmish takes the 64 MB a full battle needs, or a full battle does not fit and its soldiers vanish."""
    soldiers.begin()
    soldiers.ride(0)
    soldiers.upload()
    assert soldiers.texture_rows() == 1024
    soldiers.battle(0)
    assert soldiers.texture_rows() == 16384


def test_cache_rollover_reuploads_the_entire_visible_battle(soldiers):
    """Half the batch hits old rows before the other half exhausts the texture."""
    soldiers.begin()
    population = 388 * 13
    assert soldiers.battle(0) == population
    assert soldiers.battle(0) == 0
    assert soldiers.battle(population // 2) == population
    assert [soldiers.row(i) for i in range(population)] == list(range(0, 3 * population, 3))
    assert soldiers.battle(population // 2) == 0


def test_only_unnamed_troops_use_the_space_reserved_for_names(soldiers):
    import struct

    cast = (ctypes.c_ubyte * 0x24)()
    struct.pack_into("<H", cast, 0, 0x379)
    cast[0x20] = 2
    assert not soldiers.bar_nameless(cast)
    cast[0x20] = 0
    assert soldiers.bar_nameless(cast)
    struct.pack_into("<H", cast, 0, 0x37A)
    cast[0x20] = 2
    assert soldiers.bar_nameless(cast)


@pytest.mark.parametrize(("height", "bottom"), [(720, 17), (1080, 23), (1440, 30), (2160, 43)])
def test_stock_bar_nearby_and_clear_of_the_head_at_distance(soldiers, height, bottom):
    """At depth 5400 the head is 8 layout pixels below the anchor, and the lower half of that space belongs to the head
    and helmet."""
    assert soldiers.bar_y(200, height, 500) == 200
    y = soldiers.bar_y(200, height, 5400)
    assert int(y * height / 720) + bottom <= 204 * height / 720
    assert int((y + 1) * height / 720) + bottom > 204 * height / 720


def test_followers_query_only_final_slots_and_share_the_original_anchor(soldiers):
    """Looking for the places from the leader's feet, every slope hid them, and his men crowded onto him."""

    def target(slot):
        out = (ctypes.c_float * 2)()
        soldiers.target(slot, out)
        return tuple(out)

    soldiers.prepare(30, 5, 1, 4, 1)
    assert soldiers.query_count() == 0
    assert target(13) == target(13) == (43, 106)
    assert soldiers.query_count() == 1
    assert target(3) == (30, 100)
    soldiers.prepare(30, 5, 1, 4, 1)
    assert target(13) == (43, 106)
    assert soldiers.query_count() == 2
    soldiers.prepare(30, 5, 1, 4, 2)
    assert target(13) == (43, 106)
    assert soldiers.query_count() == 3
    soldiers.prepare(40, 7, 2, 4, 2)
    assert target(13) == (53, 109)
    assert target(3) == (40, 100)
    assert soldiers.query_count() == 5
    soldiers.prepare(40, 9, 2, 4, 2)
    assert target(2) == (42, 111)
    assert soldiers.query_count() == 6


def test_men_who_stand_make_way_for_one_who_runs_to_his_place(soldiers):
    """Whoever stood nearer to the player once stopped him for good, and he ran on the spot."""
    keeps, holds, officer = (1, 0, 7, 0, 0), (0, 1, 7, 0, 0), (0, 0, 0, 0, 0)
    stands, runs, veteran = (0, 0, 7, 0, 0), (0, 0, 7, 1, 0), (0, 0, 7, 0, 9)

    def nearer_yields(nearer, farther):
        return bool(soldiers.nearer_yields(bytes(nearer), bytes(farther)))

    for loose in (stands, veteran, holds):
        assert nearer_yields(loose, runs) and not nearer_yields(runs, loose)
    for firm in (keeps, officer):
        assert nearer_yields(runs, firm) and not nearer_yields(firm, runs)
    assert nearer_yields(stands, holds) and not nearer_yields(holds, stands)
    assert not nearer_yields(stands, stands) and not nearer_yields(runs, runs)


def test_contact_cells_include_the_lower_edge_on_both_sides_of_zero(soldiers):
    points = [-128.01, -128, -0.01, 0, 127.99, 128, 57500]
    assert [soldiers.cell(x) for x in points] == [-2, -1, -1, 0, 0, 1, 449]


def test_grounded_walk_slides_along_a_wall_and_stops_at_a_second_contact(soldiers):
    def move(x, z):
        point = (ctypes.c_float * 4)(x, 0, z, 1)
        soldiers.move_to(point)
        return point[0], point[2]

    assert move(6, 16) == (6, 16)
    assert move(12, 16) == pytest.approx((7.8, 16))
    assert move(12, 24) == pytest.approx((5.85, 18))


@pytest.mark.linux_only("runs the Windows thread pool through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_walkers_finish_each_batch_once_with_the_game_rounding_mode(tmp_path, private_display):
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    source = tmp_path / "walk.c"
    source.write_text(r'''
#include <windows.h>
enum { WALK_LANES = 3 };
struct walk_batch { unsigned count; };
static LONG hits[388], failed, helpers;
static DWORD main_thread;
static int unavailable;

static void walk_range(const struct walk_batch *batch, unsigned lane, unsigned lanes)
{
    unsigned short cw;
    unsigned mxcsr;
    __asm__ volatile("fnstcw %0; stmxcsr %1" : "=m"(cw), "=m"(mxcsr));
    if ((cw & 0xc00) != 0x400 || (mxcsr & 0x6000) != 0x2000)
        InterlockedIncrement(&failed);
    if (GetCurrentThreadId() != main_thread)
        InterlockedIncrement(&helpers);
    for (unsigned i = lane; i < batch->count; i += lanes)
        InterlockedIncrement(&hits[i]);
}
#define CreateThreadpoolWork(cb, ctx, env) (unavailable ? NULL : CreateThreadpoolWork(cb, ctx, env))
#include "soldier_workers.h"

int main(void)
{
    main_thread = GetCurrentThreadId();
    unsigned short cw = 0x77f;
    unsigned mxcsr = 0x3f80;
    __asm__ volatile("fldcw %0; ldmxcsr %1" : : "m"(cw), "m"(mxcsr));
    for (unsigned pass = 0; pass < 50; pass++) {
        struct walk_batch batch = {pass < 4 ? pass : 388 - pass};
        unavailable = pass % 5 == 0;
        memset(hits, 0, sizeof hits);
        helpers = 0;
        walk_parallel(&batch);
        for (unsigned i = 0; i < 388; i++)
            if (hits[i] != (i < batch.count))
                return 1;
        if (!!helpers != (batch.count >= WALK_LANES && !unavailable))
            return 2;
    }
    return failed ? 3 : 0;
}
''', encoding="utf-8")
    exe = tmp_path / "walk.exe"
    runtime = Path(__file__).resolve().parents[1] / "runtime"
    subprocess.run(["i686-w64-mingw32-gcc", "-O2", "-Wall", "-Werror", "-I", str(runtime),
                    str(source), "-o", str(exe)], check=True)
    env = {**os.environ, "WINEPREFIX": str(tmp_path / "prefix"), "WINEDEBUG": "-all",
           "WINEDLLOVERRIDES": "mscoree,mshtml="}
    subprocess.run(["wine", str(exe)], env=env, capture_output=True, check=True)


@pytest.fixture(scope="module")
def battle(tmp_path_factory, private_display):
    """What a Musou, the end of a battle and a new stage do to a distant man, by the runtime's own hooks: name to
    whether it held. The program's zeroed data covers the game's addresses."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    folder = tmp_path_factory.mktemp("battle")
    source = layout.C_SOURCE.read_text(encoding="utf-8")
    (folder / "soldier_shader.h").write_text(soldier_shader.shader_header(), encoding="ascii")
    names = "BATTLE_FLAGS|SQUADS|SQUAD|SQUAD_FLAGS|CELL_FLAG|SQUAD_ON_FIELD|SQUAD_NOT_READY|UNIT|UNIT_USED|COM"
    names += "|VISIBILITY_LIMITS|GRAPHICS_QUALITY|CHARACTER_LEVEL"
    (folder / "battle.c").write_text("\n".join([
        "#include <windows.h>", "#include <stdio.h>",
        "typedef unsigned int u32; typedef unsigned short u16; typedef unsigned char u8;",
        "static u8 game[0x1020000];", '#include "true_rate.h"', '#include "crowd.h"',
        *(f"#define HOOK_{hook.name} {hook.id}" for hook in HOOKS),
        *re.findall(rf"^#define (?:{names})\b.*$|^typedef long\(__stdcall \*com\d.*$", source, re.M),
        re.search(r"^struct frame \{.*?^\};$", source, re.M | re.S)[0],
        "static struct tr_clock tr = {.rate = 60, .tick60 = 1, .step = 1};",
        "static int distant_drawn, all_characters = 1, full_plus_row_plus_1 = 1;",
        "static void note_value(const char *s, u32 value) {}",
        "static void ground_stage(int extended) {}",
        "static long __stdcall grip_draw(void *d, u32 a, u32 b, u32 c, u32 e, u32 f, u32 g) { return 0; }",
        '#include "distant_soldiers.h"', '#include "squad_budget.h"',
        re.search(r"^static void distance_limits\(int extended\)\n\{.*?^\}$", source, re.M | re.S)[0],
        r"""
static void tick(int walks, u32 game_count)
{
    static struct frame f;
    *(u32 *)0x9D12D4 = game_count;
    if (walks)
        distant_hook(HOOK_ARMY_MOVED, &f);
    distant_hook(HOOK_BATTLE_TICKED, &f);
}
static int steps_as_seen(u8 *actor)
{
    struct frame f = {.edi = (u32)actor};
    return distant_hook(HOOK_ACTOR_WITHOUT_MODEL, &f);
}
static u32 __attribute__((regparm(1))) in_reach(const u8 *rooms, u8 *s, float *score, const float *player,
                                                const u32 *paths, const u32 *areas, u32 home)
{
    *score = *(float *)(s + 0x28);
    return 1;
}
static float score_as_it_is(float score) { return score; }
static void stand_in(u32 va, void *function)
{
    DWORD was;
    VirtualProtect((void *)va, 5, PAGE_EXECUTE_READWRITE, &was);
    *(u8 *)va = 0xe9, *(u32 *)(va + 1) = (u32)function - va - 5;
}
static u8 *squad_of(u32 i, u32 soldiers, float distance, u32 flags)
{
    u8 *s = SQUAD(i);
    s[0x74] = soldiers, *(float *)(s + 0x28) = distance, SQUAD_FLAGS(s) = 1 | flags;
    return s;
}
static void raises(void)
{
    static struct squad_ranking r = {.count = 2, .score = {30, 100}};
    stand_in(0x436e60, in_reach), stand_in(0x436d60, score_as_it_is);
    *(u32 *)0x140a340 = 20;
    r.squad[0] = squad_of(14, 7, 30, SQUAD_ON_FIELD);
    r.squad[1] = squad_of(12, 5, 100, 0);
    squad_of(13, 9, 50, 0);
    int beaten = squad_would_stay(&r, 1);
    squad_of(13, 9, 50, 0x40000);
    printf("sent_off %d\n", !beaten && squad_would_stay(&r, 1));
    squad_of(13, 9, 90, 0);
    printf("holds %d\n", squad_would_stay(&r, 1));
}
int main(void)
{
    if (game > (u8 *)0x7C0000)
        return 1;
    GRAPHICS_QUALITY = 3;
    distance_limits(1);
    SQUAD_FLAGS(SQUAD(5)) = 1 | SQUAD_ON_FIELD;
    tick(1, 900);
    kept[5].tick = battle_tick;
    tick(1, 901);
    tick(1, 0);
    printf("musou %d\n", !!kept_for(5, kept + 5));
    float before = idle_at_length(battle_tick, 5, 0, 60);
    tick(0, 1);
    printf("decided %d\n", idle_at_length(battle_tick, 5, 0, 60) == before + 1);
    u8 *man = (u8 *)0x9DE420 + 7 * 0x2200, *horse = man + 0x2200, *u = UNIT(9);
    RP(u, 0x14) = man, RP(u, 0x10) = SQUAD(5), RWORD(u, 0xbc) = 1, *(u16 *)(man + 0xf24) = 9;
    RP(man, 0x1944) = horse, RP(horse, 0x1948) = man;
    bindings[9] = (struct binding){5, 3, new_identity()};
    owners[5].active = 1u << 3;
    int man_steps = steps_as_seen(man);
    owners[5].active = 1u << (3 + NO_MEMBER);
    printf("raised %d\n", man_steps && steps_as_seen(horse));
    owners[5].active = 0;
    printf("unseen %d\n", !steps_as_seen(man) && !steps_as_seen(horse));
    distance_limits(1);
    printf("stage %d\n", !kept_for(5, kept + 5));
    raises();
    return 0;
}
"""]), encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=gnu11", "-O0", "-w", "-Wl,--image-base,0x400000",
                    "-Wl,--disable-dynamicbase", "-I.", "-I", str(layout.C_SOURCE.parent), "battle.c",
                    "-o", "battle.exe"], cwd=folder, check=True)
    env = {**os.environ, "WINEPREFIX": str(folder / "prefix"), "WINEDEBUG": "-all",
           "WINEDLLOVERRIDES": "winedbg.exe=d;mscoree,mshtml="}
    done = subprocess.run(["wine", "battle.exe"], cwd=folder, env=env, capture_output=True, encoding="utf-8",
                          check=True, timeout=120)
    return {name: held == "1" for name, held in (line.split() for line in done.stdout.splitlines())}


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_musou_keeps_the_distant_men_where_they_stand(battle):
    """Bug: the men are timed by the game's tick count, which a Musou sets back to 0. That looks like a new battle, and
    every distant man is stood in formation again."""
    assert battle["musou"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_distant_men_still_breathe_once_the_battle_is_decided(battle):
    """Bug: the ticks are counted in the walk, which stops at the result while the game's men move on (0x4AFB70)."""
    assert battle["decided"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_in_sight_neither_stops_nor_leaps_when_the_game_takes_him_over(battle):
    """Bug: he has no model yet, so the game steps him as one nobody sees: not at all, or six steps in one tick."""
    assert battle["raised"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_the_men_nobody_sees_keep_the_game_s_cheap_step(battle):
    """Bug: every man without a model steps in every tick, which costs time for men out of sight."""
    assert battle["unseen"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_new_stage_forgets_the_men_of_the_last_battle(battle):
    """Bug: the stage load leaves the records, and a squad of the new battle stands where the last one's stood."""
    assert battle["stage"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_squad_that_a_nearer_one_would_send_off_does_not_come_in(battle):
    """Bug: the game ranks a tenth of the squads off the field in each tick, so one comes in for a tick or two until
    the tenth with a nearer squad is ranked. A squad the game never ranks sends nobody off."""
    assert battle["sent_off"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_squad_that_would_hold_its_place_on_the_field_comes_in(battle):
    """Bug: the squad is compared as if it stayed off the field, where its score is higher, and it stays away though the
    game would have kept it."""
    assert battle["holds"]


def test_distant_surface_tint_uses_stage_light_not_character_buff(soldiers):
    """Bug caught: wrong 0x46D422..0x46D5EE stage-tint formula/flag check, or
    overwriting material alpha/specular when applying the tint per surface."""
    f3 = ctypes.c_float * 3
    f4 = ctypes.c_float * 4
    f12 = ctypes.c_float * 12
    out = f3()
    soldiers.base_tint(0, f4(256.0, 128.0, 0.0, 128.0), 0.5, out)
    assert list(out) == pytest.approx([1.5, 1.0, 0.5])
    soldiers.base_tint(0x1680000, f4(256.0, 0.0, 64.0, 128.0), 0.5, out)
    assert list(out) == pytest.approx([1.0, 1.0, 1.0])
    soldiers.base_tint(0, None, 0.5, out)
    assert list(out) == pytest.approx([1.0, 1.0, 1.0])
    surface = f12(0.8, 0.6, 0.4, 1.0, 0.5, 0.5, 0.5, 0.9, 0.2, 0.3, 0.4, 16.0)
    tinted = f12()
    soldiers.tint_surface(tinted, surface, f3(1.5, 1.0, 0.5))
    assert list(tinted) == pytest.approx([1.2, 0.6, 0.2, 1.0, 0.75, 0.5, 0.25, 0.9, 0.2, 0.3, 0.4, 16.0])


def test_distant_soldier_texture_variant_matches_stock_rules(soldiers):
    """Bug caught: ignoring squad[0x7D] (always binding texture 0), applying squad[0x7D]
    outside cast indices [0x6E, 0x346), or overflowing tex_count in 0x46C3C0."""
    base = 0x10000000
    assert soldiers.tex_variant(base + 0x6D * 0x24, base, 4) == 0
    assert soldiers.tex_variant(base + 0x6E * 0x24, base, 4) == 4
    assert soldiers.tex_variant(base + 0x345 * 0x24, base, 7) == 7
    assert soldiers.tex_variant(base + 0x346 * 0x24, base, 4) == 0
    assert soldiers.tex_variant(base + 0x6E * 0x24 + 1, base, 4) == 0
    assert soldiers.tex_variant(base - 0x24, base, 4) == 0
    assert soldiers.tex_variant(base + 0x6E * 0x24, 0, 4) == 0
    assert [soldiers.tex_offset(v, 1, 10) for v in range(12)] == [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 0]
    assert [soldiers.tex_offset(v, 3, 10) for v in range(5)] == [0, 3, 6, 0, 0]
    assert soldiers.tex_offset(0xFFFFFFFF, 2, 10) == 0
    assert soldiers.tex_offset(1, 0, 10) == 0


def test_a_distant_horse_gets_its_own_coat(soldiers):
    """Bug: the coat is read past the first texture instead of from the list, so all but one coat draw black."""
    assert [soldiers.coat(coat, 6) for coat in range(6)] == [0, 1, 2, 3, 4, 5]
    assert soldiers.coat(4, 3) == 0


def test_a_soldier_with_only_his_feet_outside_the_picture_is_drawn(soldiers):
    """Bug: only the ground point under a figure is tested, so a rider at the edge vanishes while he still shows."""
    across, upright, ahead, reach = 1.05, 1.87, 1000, 800
    rows = (ctypes.c_float * 16)(across, 0, 0, 0, 0, upright, 0, 0, 0, 0, 1, 0, 0, 0, 1, 0)
    in_view = lambda x, y: soldiers.in_view(rows, *map(ctypes.c_float, (x, y, ahead)))
    for scale, spot in (across, lambda past: (past, 0)), (upright, lambda past: (0, past)):
        for side in 1, -1:
            shown, hidden = (side * (ahead + past * math.hypot(1, scale)) / scale for past in (reach - 5, reach + 5))
            assert (in_view(*spot(shown)), in_view(*spot(hidden))) == (1, 0), (scale, side)


def _part(first_corner, corners, first_index, indices):
    return (ctypes.c_uint * 14)(61, *[0] * 9, first_corner, corners, first_index, indices)


def test_a_part_keeps_its_own_corners_in_the_shared_buffer(soldiers):
    """Bug: hair or a mane, which starts in a buffer of its own, is joined to the corners of another part."""
    source = (ctypes.c_uint16 * 8)(9, 9, 9, 4, 5, 6, 7, 8)
    joined = (ctypes.c_uint16 * 9)()
    assert soldiers.strip(_part(4, 5, 3, 5), source, 10 - 4, joined) == 9
    assert [corner - 10 + 4 for corner in joined] == [4, 5, 6, 6, 5, 7, 6, 7, 8]
    assert soldiers.strip(_part(4, 4, 3, 5), source, 0, joined) == -1


def test_loose_hair_follows_the_bone_it_grows_from(soldiers):
    """Bug: hair hangs on bones that the skeleton does not have, so an officer with loose hair is not drawn at all."""
    row = (ctypes.c_uint * 2)()
    palette = (ctypes.c_uint * 10)(3, 7, 21, 104, 5, 0, 4, 9, 21, 21)
    drawn = []
    for j in range(3):
        soldiers.row_of(palette, j, 100, row)
        drawn.append(tuple(row))
    assert drawn == [(9, 21), (5, 4), (9, 21)]


def test_a_corner_moves_with_every_bone_it_names(soldiers):
    """Bug: the last weight, which the model leaves to be the rest, is lost, or an entry past the first line of the pose
    texture is read from the first line."""
    entries_a_line, lines, entries = 86, 16384, (3, 85, 90)
    corner = struct.pack("<3f2f4B3fI2f", 1, 2, 3, .5, .3, 6, 0, 3, 0, 0, 1, 0, 0xFF, .1, .9)
    out = (ctypes.c_float * 21)()
    source = ctypes.create_string_buffer(bytes(len(corner)) + corner)
    assert soldiers.corners(_part(1, 1, 0, 0), source, len(corner), (ctypes.c_int * 3)(*entries), 3, out) == 0
    at, weights, line = out[9:12], out[13:16], out[17:20]
    named = [round(line[i] * lines) * entries_a_line + round((at[i] * 3 * entries_a_line - .5) / 3) for i in range(3)]
    assert dict(zip(named, weights, strict=True)) == pytest.approx({90: .5, 3: .3, 85: .2})


def test_officers_cloth_hangs_from_the_belt_as_modelled(soldiers):
    """Bug: a cloth's two sets of weights are swapped, its height above the grid is lost, or the part the game lets swing
    hangs from the wrong bone."""
    grid = (ctypes.c_float * 64)(*[value for row in range(4) for place in range(4) for value in (place, row, 0, 1)])
    belt = struct.pack("<8fI4B8x", *[0] * 4, .25, .75, 0, 0, 2, 0, 1, 0, 0)
    corner = struct.pack("<8fI8f16B4f2f", .1, .2, .3, .4, .4, .3, .2, .1, 0, -1, 1, 0, 0, -1, 1, 0, 0, *range(16),
                         0, 0, 2, .5, .6, .7)
    out = (ctypes.c_float * 21)()
    assert soldiers.hang(_part(0, 1, 0, 0), corner, grid, belt * 4, 4, (ctypes.c_int * 2)(0, 1), out) == 0
    assert out[:5] == pytest.approx([2, 1, -.5, .6, .7])
    assert out[6:9] == pytest.approx([0, 0, -1])
    assert out[13:17] == pytest.approx([.6 + .4 * .75, .4 * .25, 0, 0])


def _instructions(tokens):
    at = 1
    while tokens[at] != 0xFFFF:
        length = tokens[at] >> 24 & 15
        yield tokens[at] & 0xFFFF, tokens[at + 1:at + 1 + length]
        at += 1 + length


def test_each_man_in_battle_faces_the_opponent_the_game_gives_him(soldiers):
    """A pair off by one, or everyone turned to the enemy's middle, swings the men round when they change homes."""
    nobody = 99
    assert [soldiers.fights(slot, 0, nobody) for slot in range(7)] == [0, 2, 1, 4, 3, 6, 5]
    assert soldiers.fights(4, 1, nobody) == 0
    assert (soldiers.fights(4, 1, 0), soldiers.fights(0, 1, 0)) == (3, 1)
    assert (soldiers.fights(3, 0, 4), soldiers.fights(4, 0, 3)) == (0, 1)


def test_a_wall_holds_a_leader_only_within_his_arrival_radius(soldiers):
    """Bug: a wall his squad marches through stops the leader for good, and the game spawns the squad where he stands."""
    assert soldiers.behind_after(4, 1, 5) == 0
    assert soldiers.behind_after(12, 1, 5) == pytest.approx(4, abs=.1)
    assert soldiers.behind_after(300, 1, 5) == pytest.approx(5)


def test_a_soldier_climbs_a_hill_but_not_the_wall_his_squad_marches_through(soldiers):
    """Bug: he takes the height of whatever is under him, and hops onto the battlements and down again."""
    hill, wall = -100, 0
    assert soldiers.height_at(hill, 0) == 300
    assert soldiers.height_at(wall, 0) == 0
    assert soldiers.height_at(wall, 260) == 300


def test_the_men_around_a_soldier_cannot_push_him_over_a_drop(soldiers):
    """Bug: a push moves him off the edge of high ground, and he drops to the foot of it in one tick."""
    assert soldiers.pushed_to(-150, -160) == -150
    assert soldiers.pushed_to(-250, -160) == -160


def test_a_man_in_a_wall_comes_out_at_the_nearest_open_ground_his_leader_reaches(soldiers):
    """Bug: he comes to life at his place round the middle of the squad's cell, far from where the player saw him, or
    nearer but behind the wall or in a closed cell."""
    inside, height = 0, 0
    assert soldiers.moved_at_a_raise(inside, height) == pytest.approx(80, abs=.1)


def test_a_man_outside_every_wall_comes_to_life_where_he_stood(soldiers):
    """Bug: a closed cell counts as a wall, so a man in plain sight jumps hundreds of units at the moment his squad
    comes to life."""
    closed, height = -40, 300
    assert soldiers.moved_at_a_raise(closed, height) == 0


def test_windows_can_create_the_soldier_shader():
    """Bug: Windows refuses the vertex shader and no distant soldier is drawn, while Wine and DXVK, which do not check,
    draw them all: an instruction that reads two input registers (one read port:
    https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/dx9-graphics-reference-asm-vs-registers-vs-3-0), or one
    that writes an output's component its declaration leaves out."""
    declare, register = 31, lambda token: (token >> 28 & 7 | token >> 8 & 0x18, token & 0x7FF)
    kind, mask = lambda token: register(token)[0], lambda token: token >> 16 & 15
    declared, refused = {}, []
    for number, (code, operands) in enumerate(_instructions(soldier_shader.evaluated())):
        if code == declare:
            declared[register(operands[1])] = mask(operands[1])
            continue
        target, *sources = operands
        if len({register(source) for source in sources if kind(source) == soldier_shader.V}) > 1:
            refused.append((number, "reads two inputs"))
        if kind(target) == soldier_shader.O and mask(target) & ~declared[register(target)]:
            refused.append((number, "writes an undeclared component"))
    assert refused == []


def test_windows_can_create_the_soldier_vertex_layout(soldiers):
    """Bug: Windows refuses a vertex layout that goes back to stream 0 after stream 1, so no distant soldier is drawn;
    Wine and DXVK accept it."""
    layout = soldiers.vertex_layout()
    places = []
    while layout[len(places)][0] != 0xFF:
        places.append(tuple(layout[len(places)][:2]))
    assert len(places) == len(soldier_shader.INPUTS)
    assert places == sorted(places)
