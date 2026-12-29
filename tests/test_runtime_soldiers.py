"""Exercise the formation roster and the GPU row planner without a game or a graphics device."""

import ctypes
import itertools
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

typedef unsigned short u16;
#include "soldier_hud.h"
#include "soldier_lighting.h"
typedef unsigned u32;
#define RWORD(s, off) (*(const u32 *)((const u8 *)(s) + (off)))
#include "soldier_vertex.h"
#include "soldier_rows.h"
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
float step_at(const float *view_projection, float depth, float error) {
    return pose_step(depth * pixel_size(view_projection), error);
}
float error_in(unsigned motion) { return blend_error(0, motion); }
float error_between(unsigned from, unsigned to) { return change_error(error_in(from), error_in(to), 8); }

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

/* A wall at x=10 and another at z=20, or walls, each from x, z to x, z, and with 1 last an object's face, which stops
   only who comes from its right. The stock sweep writes the contact and its normal into the same workspace on each
   collision. */
static float contact[8];
static const float (*walls)[5];
static int wall_count, hit;
static int among_walls(const float *from, const float *to, float radius) {
    for (int i = 0; i < wall_count; i++) {
        float wx = walls[i][2] - walls[i][0], wz = walls[i][3] - walls[i][1];
        if (walls[i][4] && (from[0] - walls[i][0]) * wz - (from[2] - walls[i][1]) * wx < 0)
            continue;
        for (int k = 0; k <= 200; k++) {
            float x = from[0] + (to[0] - from[0]) * k / 200 - walls[i][0];
            float z = from[2] + (to[2] - from[2]) * k / 200 - walls[i][1];
            float t = (x * wx + z * wz) / (wx * wx + wz * wz);
            t = t < 0 ? 0 : t > 1 ? 1 : t, x -= t * wx, z -= t * wz;
            if (x * x + z * z < radius * radius) {
                hit = walls[i][4] != 0;
                return 0;
            }
        }
    }
    return 1;
}
static int sweep_clear(const float *from, const float *to, float radius) {
    if (walls)
        return among_walls(from, to, radius);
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
static u32 object_hit(void) { return (u32)hit; }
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
    world[0] = map[0] - 1000, world[1] = walls || map[0] < 800 ? 0 : -300, world[2] = map[1] - 1000, world[3] = 1;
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
int step_supported(float x, float to) {
    return supported_walk((float[]){x, ground_at(x, -500), -500}, (float[]){to, ground_at(to, -500), -500});
}
static u32 generation;
static u32 stage_generation(void) { return generation; }
#include "soldier_way.h"
/* How far a man walks who turns 100 short of each way he finds from x, z to to_x, to_z among count walls, with the
   stage objects of stage; or -1 when he waits at stood, as nobody gets there, -2 when the search times out, -3
   when a way leads into a wall. */
float stood[2];
float walk_round(const float (*w)[5], int count, u32 stage, float x, float z, float to_x, float to_z) {
    float at[3] = {x, 0, z}, to[3] = {to_x, 0, to_z}, way[2], walked = 0;
    enum way found = WAY_UNSURE;
    walls = w, wall_count = count, generation = stage;
    for (int legs = 0; legs < 60 && found != WAY_STRAIGHT && found != WAY_SHUT; legs++) {
        search_left = SEARCH_MOST;
        found = look_for_way(at, to, way);
        if (found == WAY_ROUND) {
            float next[3] = {way[0], 0, way[1]};
            if (!among_walls(at, next, 45)) {
                walls = NULL;
                return -3;
            }
            float leg = __builtin_hypotf(way[0] - at[0], way[1] - at[2]), part = leg > 100 ? 1 - 100 / leg : 1;
            walked += part * leg, at[0] += part * (way[0] - at[0]), at[2] += part * (way[1] - at[2]);
        }
    }
    walls = NULL, stood[0] = at[0], stood[1] = at[2];
    walked += __builtin_hypotf(to_x - at[0], to_z - at[2]);
    return found == WAY_STRAIGHT ? walked : found == WAY_SHUT ? -1 : -2;
}
int cell(float position) { return push_coord(position); }
void move_to(float *to) { walk_slide((float[]){0, 0, 0, 1}, to, 2, contact); }
int step_hits(float x) { return walk_slide((float[]){0, 0, 0, 1}, (float[]){x, 0, 0, 1}, 2, contact); }
int bar_nameless(const u8 *cast) { return soldier_bar_is_nameless(cast); }
int bar_y(int anchor, unsigned h, int depth) {
    float pos[3] = {0, 0, depth};
    float matrix[16] = {[5] = 2, [11] = 1};
    return soldier_bar_anchor(anchor, h, pos, matrix);
}

/* The rider's motions 0x57 to 0x5F: each goes on as itself, 0x5D (a blow) as 0x57. A change to 0x57 takes 2 frames. */
static const u8 *pe_entry_of(unsigned set, unsigned motion) {
    static u8 entries[0x60][36];
    u8 *entry = entries[motion];
    entry[0] = motion, entry[4] = motion == 0x5d ? 0x57 : motion, entry[6] = motion == 0x57 ? 2 : 0;
    return entry;
}
static u32 pe_clip_of(unsigned set, const u8 *entry) { return entry[0]; }
static float pe_last_frame(unsigned set, unsigned motion) { return motion == 0x5d ? 2 : 30; }
#include "soldier_blend.h"
#include "soldier_gait.h"
unsigned gait_after(unsigned gait, unsigned sector) { return next_gait(gait, sector); }
static struct ride ridden;
static struct pose_blend seat_change;
void mount_as(unsigned gait, unsigned seat, int frame) {
    ridden = (struct ride){.gait = gait, .seat = seat, .seat_frame = frame}, seat_change = (struct pose_blend){0};
}
unsigned sit(unsigned gait) {
    ridden.gait = gait;
    step_seat(&ridden, &seat_change, 0);
    return ridden.seat << 8 | (unsigned)ridden.seat_frame;
}

float sat_at(unsigned seat) { return seat_change.left > 0 && seat_change.motion == seat ? seat_change.frame : -1; }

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
void begin(void) { empty_atlas(); pose_count = 0; pe_rows = PE_ROWS_FIRST; most_rows = PE_H; }
int refuse(void) { return plan_lower(); }
unsigned texture_rows(void) { return pe_rows; }
void pose(int model, int set, int entry, float frame, int lines) {
    requests[pose_count++] = (struct pose_request){{{model, set, lines, 0, 1, units + entry, frame}}};
}
void change(int clip, float frame, float left) {
    pose(1, 2, 3, 0, 2);
    requests[pose_count - 1].pose[0].from = (struct pose_source){clip, frame, left, 8};
}
/* A horse and its rider. */
void ride(int gait) {
    pose(146, 129, gait, 0, 2);
    pose(67, 67, 87, 0, 3);
    requests[pose_count - 1].pose[0].seated = 1;
}
/* Has the last man show the poses around his own, and gives the frame, or what is left of a change, of both, and the
   part of the way between them. */
void between(float step, float last, float *out) {
    struct pose_request *r = requests + pose_count - 1;
    int changing = r->pose[0].from.clip != 0;
    show_between(r, step, last);
    for (int k = 0; k < 2; k++)
        out[k] = changing ? r->pose[k].from.left : r->pose[k].frame;
    out[2] = r->part;
}
unsigned upload(void) { plan_rows(); pose_count = 0; return missing_count; }
unsigned row(unsigned i) { return pose_row[i][0]; }
/* The row whose saddle request i, a rider, sits in. */
int saddle_row(unsigned i) {
    for (unsigned r = 0; r < PE_H; r++)
        saddle[r][12] = r;
    return figure_item(&(struct figure){.c = 1}, i).world[0][3];
}
/* The rows from the first new pose of a frame to its last one, which Direct3D uploads. */
unsigned upload_height(void) {
    return missing_count ? missing[missing_count - 1] - missing[0] + missing[missing_count - 1]->pose.lines : 0;
}
/* Works out a frame's new poses in a texture, and returns how many requests then find another pose in their rows. */
unsigned wrong_poses(void) {
    static struct pose texture[PE_H];
    unsigned wrong = 0;
    plan_rows();
    for (unsigned i = 0; i < missing_count; i++)
        for (unsigned k = 0, r = missing[i] - atlas; k < missing[i]->pose.lines; k++, r++)
            texture[r] = missing[i]->pose;
    for (unsigned i = 0; i < pose_count; i++)
        for (unsigned shown = 0; shown < (requests[i].part ? 2 : 1); shown++) {
            const struct pose *pose = requests[i].pose + shown;
            int right = 1;
            for (unsigned k = 0, r = pose_row[i][shown]; k < pose->lines; k++, r++)
                right &= r < pe_rows && same_pose(texture + r, pose);
            wrong += !right;
        }
    pose_count = 0;
    return wrong;
}
/* The most men of one draw, none of whom shares a pose. */
unsigned full_draw(int phase) {
    float unused[3];
    for (unsigned i = 0; i < draw_limit(); i++)
        pose(1, 2, 3, (i + phase) * 2 + .5f, PE_LINES), between(1, 1e6, unused);
    return draw_limit();
}
/* What the vertex shader gets for a man in the rows 3 and 9 of a new texture, part of the way between them. With from, he
   rides a horse in the rows 12 and 14, whose saddle is half of the way from there to another place. */
void figure(const float *place, const float *from, const float *to, float part, struct res_item *item, float *c56) {
    begin();
    requests[0].part = .5f, pose_row[0][0] = 12, pose_row[0][1] = 14;
    requests[1] = (struct pose_request){{{.seated = from != NULL}}, part}, pose_row[1][0] = 3, pose_row[1][1] = 9;
    if (from)
        memcpy(saddle[12], from, sizeof *saddle), memcpy(saddle[14], to, sizeof *saddle);
    *item = figure_item((const struct figure *)place, 1);
    shader_constants((float (*)[4])c56);
}
''')
    lib.cell.argtypes = [ctypes.c_float]
    lib.step_supported.argtypes = (ctypes.c_float, ctypes.c_float)
    for heights in lib.height_at, lib.moved_at_a_raise:
        heights.argtypes = [ctypes.c_float] * 2
        heights.restype = ctypes.c_float
    lib.vertex_layout.restype = ctypes.POINTER(ctypes.c_uint16 * 4)
    lib.pose.argtypes = [ctypes.c_int] * 3 + [ctypes.c_float, ctypes.c_int]
    lib.change.argtypes = [ctypes.c_int] + [ctypes.c_float] * 2
    lib.between.argtypes = [ctypes.c_float] * 2 + [ctypes.POINTER(ctypes.c_float)]
    lib.step_at.argtypes = [ctypes.POINTER(ctypes.c_float), ctypes.c_float, ctypes.c_float]
    lib.step_at.restype = lib.error_in.restype = lib.error_between.restype = ctypes.c_float
    lib.figure.argtypes = [ctypes.POINTER(ctypes.c_float)] * 3 + [ctypes.c_float] + [ctypes.POINTER(ctypes.c_float)] * 2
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


def test_men_share_a_pose_in_a_change_of_motion_only_at_the_same_point_of_it(soldiers):
    """Bug: the row is found by the motion a man goes to, and everyone in a change to it shows one pose."""
    soldiers.begin()
    soldiers.pose(1, 2, 3, 0, 2)
    for clip, frame, left in [(5, 12, 8), (5, 12, 7), (5, 11, 8), (4, 12, 8), (5, 12, 8)]:
        soldiers.change(clip, frame, left)
    assert [soldiers.upload(), *(soldiers.row(i) for i in range(6))] == [5, 0, 2, 4, 6, 8, 2]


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
    soldiers.mount_as(7, 0x5d, 1)
    assert [soldiers.sit(7) for _ in range(3)] == [0x5d << 8 | 2, 0x57 << 8 | 0, 0x58 << 8 | 0]


def test_a_rider_sits_down_from_the_seat_he_was_seen_in(soldiers):
    """Bug: he sits at once when his horse halts, or the new seat plays on during the change and he jumps after it."""
    soldiers.sat_at.restype = ctypes.c_float
    soldiers.mount_as(7, 0x58, 12)
    seen = [(soldiers.sit(8) & 0xff, soldiers.sat_at(0x58)) for _ in range(4)]
    assert seen == [(0, 12), (0, 12), (0, -1), (1, -1)]


def test_a_horse_stays_visible_until_its_own_fade_is_through(soldiers):
    """The game fades a horse in under a rider who is full from the start: his handover once hid the horse."""
    soldiers.take_over()
    assert soldiers.drawn(0, 128) == 128
    assert [soldiers.drawn(1, alpha) for alpha in (0, 8, 128, 64)] == [128, 128, 128, 64]
    assert soldiers.drawn(0, 64) == 64


def test_rider_row_follows_the_current_horse_pose(soldiers):
    """Bug: riders in one seat, who share a pose, also share the saddle of one horse, and float over the others. Or the
    pose is worked out again for every step of a horse, or a man on foot shows it, though it is seen from the saddle."""
    soldiers.begin()
    for gait in (0, 7, 0):
        soldiers.ride(gait)
    soldiers.pose(67, 67, 87, 0, 3)
    assert soldiers.upload() == 4
    assert [soldiers.row(i) for i in range(7)] == [0, 2, 5, 2, 0, 2, 7]
    assert [soldiers.saddle_row(rider) for rider in (1, 3, 5)] == [0, 5, 0]


def _around(soldiers, frame, step=1, last=30):
    """The frames of the two poses that a man at a frame shows, and how far he is from the one to the other."""
    soldiers.begin()
    soldiers.pose(1, 2, 3, frame, 1)
    return _around_him(soldiers, step, last)


def _around_him(soldiers, step, last=30):
    out = (ctypes.c_float * 3)()
    soldiers.between(step, last, out)
    return pytest.approx(tuple(out))


def test_a_man_between_two_frames_shows_the_poses_on_either_side(soldiers):
    """Bug: at 240 FPS three frames of four have poses of their own, and none comes again."""
    assert (4, 5, .25) == _around(soldiers, 4.25)
    assert (4, 4.5, .5) == _around(soldiers, 4.25, step=.5)
    first, _, part = tuple(_around(soldiers, 4).expected)
    assert (first, part) == (4, 0)


def test_a_blend_is_never_a_pixel_from_the_pose_it_stands_for(soldiers):
    """Bug: a man in the middle of a fast blow, or on his way out of one, is several pixels from where he should be. Or
    every man is exact, and none shares a pose at a high frame rate."""
    zoom = 3.73
    view = (ctypes.c_float * 16)(2, 0, 0, 0, 0, zoom, 0, 0, 0, 0, 1, 0, 0, 0, 1, 0)
    blends = soldiers.error_in(0), soldiers.error_between(0, 5)
    exact = soldiers.error_in(0x36), soldiers.error_between(0x36, 0), soldiers.error_between(0, 0x36)
    off = {0: 0, .5: .4, 1: 1}
    for error in blends + exact:
        assert [] == [depth for depth in range(400, 45000, 100)
                      if off[soldiers.step_at(view, depth, error)] * error > 1.0001 * depth / (540 * zoom)]
    assert [soldiers.step_at(view, 44000, error) for error in blends + exact] == [1, 1, 0, 0, 0]


def test_the_last_pose_of_a_clip_comes_before_its_end(soldiers):
    """Bug: the pose after the last frame is the one at the clip's end, where the game's sampler reads past the track and
    limbs fly off."""
    assert (29, 29.999, .5 / .999) == _around(soldiers, 29.5, last=29.999)


def test_a_change_of_motion_goes_down_to_the_new_motion(soldiers):
    """Bug: the two poses of a change are swapped, so it runs backwards in every frame of the clip. Or it asks for more
    of a change than there is."""
    for left, shown in [(7.75, (8, 7, .25)), (.25, (1, 0, .75))]:
        soldiers.begin()
        soldiers.change(5, 12.3, left)
        assert shown == _around_him(soldiers, 1)


def test_the_pose_texture_is_as_high_as_the_battle_needs(soldiers):
    """Bug: a skirmish takes the 64 MB a full battle needs, or a full battle does not fit and its soldiers vanish. Or
    the men in sight take up most of it, and poses go before the men a few steps behind come to them."""
    soldiers.begin()
    soldiers.ride(0)
    soldiers.upload()
    assert soldiers.texture_rows() == 4096
    for man in range(2100):
        soldiers.pose(1, 2, 3, man, 1)
    soldiers.upload()
    assert soldiers.texture_rows() == 8192
    soldiers.full_draw(0)
    soldiers.upload()
    assert soldiers.texture_rows() == 16384


def test_cache_rollover_reuploads_the_entire_visible_battle(soldiers):
    """Bug: each man takes two poses, more than the texture holds, and the search for their rows never ends. Or a man
    shows the pose of another who came to his rows as the texture grew or filled."""
    soldiers.begin()
    for man in range(1500):
        soldiers.pose(1, 2, 3, 2 * man, 3)
    wrong = [soldiers.wrong_poses()]
    men = soldiers.full_draw(0)
    for draw in range(1, 5):
        wrong.append(soldiers.wrong_poses())
        soldiers.full_draw(draw * men // 2)
    assert wrong == [0] * 5
    soldiers.upload()


def test_a_card_that_refuses_the_texture_still_shows_the_men(soldiers):
    """Bug: the texture grows past what the card allows, and every distant man is gone until the game starts again."""
    soldiers.begin()
    for man in range(1100):
        soldiers.pose(1, 2, 3, 2 * man, 3)
    soldiers.upload()
    assert soldiers.texture_rows() == 8192 and soldiers.refuse()
    men = [soldiers.full_draw(0)]
    wrong = [soldiers.wrong_poses()]
    men.append(soldiers.full_draw(1000))
    wrong.append(soldiers.wrong_poses())
    assert (men, wrong, soldiers.texture_rows()) == ([682] * 2, [0] * 2, 4096)


def test_no_man_shows_another_one_s_pose_as_the_texture_fills_again(soldiers):
    """Bug: a new pose goes over one that the same frame shows, because its row is old, or because it is the second row
    of a pose of two."""
    soldiers.begin()
    wrong = []
    for frame in range(400):
        for man in range(450):
            soldiers.pose(1, 2, 3, frame // (man % 5 * 9 + 1) * 1000 + man, 1 + man % 3)
        wrong.append(soldiers.wrong_poses())
    assert wrong == [0] * 400 and soldiers.texture_rows() == 4096


def _new_poses(soldiers, measure):
    """What measure gives for each frame of 60 men whose pose is new and 440 who stand, once the 440 are in. The new
    poses fill the texture's 4096 rows twice."""
    soldiers.begin()
    seen = []
    for frame in range(150):
        for man in range(500):
            soldiers.pose(1, 2, 3, frame * 1000 + man if man < 60 else man, 1)
        new = soldiers.upload()
        seen.append(measure(new))
    return seen[1:]


def test_a_frame_works_out_only_the_poses_that_are_new_in_it(soldiers):
    """Bug: a full texture is emptied, and one frame in twelve works out every man in sight again."""
    assert _new_poses(soldiers, lambda new: new) == [60] * 149


def test_a_man_a_few_steps_behind_another_one_shows_the_same_poses(soldiers):
    """Bug: a new pose goes over the last one that went out of use, not the oldest, and all are worked out twice."""
    soldiers.begin()
    new = []
    for frame in range(150):
        for man in range(60):
            for behind in (0, 6):
                soldiers.pose(1, 2, 3, (frame - behind + 6) * 1000 + man, 1)
        new.append(soldiers.upload())
    assert new[6:] == [60] * 144


def test_the_new_poses_of_a_frame_lie_together(soldiers):
    """Bug: some lie at the end of the texture and the rest at its start, and Direct3D uploads all that is between."""
    assert _new_poses(soldiers, lambda new: soldiers.upload_height()) == [60] * 149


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
    """Looking for the places from the leader's feet, every slope hid them, and his men crowded onto him. Looking anew at
    each breath of his, a squad that stands costs as much as one that marches."""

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
    assert target(13) == (53, 109)
    assert soldiers.query_count() == 5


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


@pytest.mark.linux_only("runs the walk's threads through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_walkers_finish_each_batch_once_with_the_game_rounding_mode(tmp_path, wine_prefix):
    """Bugs: a job is left out or done twice, a thread rounds as the system set it up to, the game goes on before the last
    job is done or waits for good, the helpers sleep through a batch that comes soon after another (one in eleven when a
    batch is told of before its jobs are there), or each step leaves a thread behind until the game's address space is
    full."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    source = tmp_path / "walk.c"
    source.write_text(r'''
#include <windows.h>
#include <tlhelp32.h>
enum { WALK_LANES = 3 };
struct walk_job { LONG done; };
struct walk_batch { struct walk_job jobs[388]; unsigned count, todo; };
static struct walk_scratch { int lane; } walkers[WALK_LANES];
static LONG failed, helpers;
static DWORD main_thread;
static int pooled, takes_time;

static void walk_men(const struct walk_batch *batch, const struct walk_job *job, struct walk_scratch *scratch)
{
    unsigned short cw;
    unsigned mxcsr;
    __asm__ volatile("fnstcw %0; stmxcsr %1" : "=m"(cw), "=m"(mxcsr));
    if ((cw & 0xc00) != 0x400 || (mxcsr & 0x6000) != 0x2000)
        InterlockedIncrement(&failed);
    if (GetCurrentThreadId() != main_thread) {
        InterlockedIncrement(&helpers);
        if (pooled)
            Sleep(1);
    } else
        for (int n = 0; pooled && !helpers && n < 1000; n++)
            Sleep(1);
    for (volatile int n = 0; takes_time && n < 1000; n++)
        ;
    InterlockedIncrement(&((struct walk_job *)job)->done);
}
#include "soldier_workers.h"

static int threads(void)
{
    HANDLE all = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
    THREADENTRY32 entry = {sizeof entry};
    int n = 0;
    for (BOOL more = Thread32First(all, &entry); more; more = Thread32Next(all, &entry))
        n += entry.th32OwnerProcessID == GetCurrentProcessId();
    return n;
}

int main(void)
{
    main_thread = GetCurrentThreadId();
    unsigned short cw = 0x77f;
    unsigned mxcsr = 0x3f80;
    __asm__ volatile("fldcw %0; ldmxcsr %1" : : "m"(cw), "m"(mxcsr));
    for (unsigned pass = 0; pass < 50; pass++) {
        static struct walk_batch batch;
        batch = (struct walk_batch){.count = pass < 4 ? pass : 388 - pass, .todo = pass % 3};
        pooled = batch.count >= SHARED_LEAST + batch.todo;
        helpers = 0;
        walk_parallel(&batch);
        for (unsigned i = 0; i < 388; i++)
            if (batch.jobs[i].done != (i >= batch.todo && i < batch.count))
                return 1;
        if (!!helpers != pooled)
            return 2;
    }
    pooled = 0, takes_time = 1;
    int alone = 0;
    for (unsigned pass = 0; pass < 4000; pass++) {
        static struct walk_batch batch;
        batch = (struct walk_batch){.count = SHARED_LEAST};
        helpers = 0;
        walk_parallel(&batch);
        alone += !helpers;
    }
    if (alone > 160)
        return 5;
    if (threads() > WALK_LANES + 1)
        return 4;
    return failed ? 3 : 0;
}
''', encoding="utf-8")
    exe = tmp_path / "walk.exe"
    runtime = Path(__file__).resolve().parents[1] / "runtime"
    subprocess.run(["i686-w64-mingw32-gcc", "-O2", "-Wall", "-Werror", "-I", str(runtime),
                    str(source), "-o", str(exe), "-lsynchronization"], check=True)
    env = wine_prefix()
    subprocess.run(["wine", str(exe)], env=env, capture_output=True, check=True, timeout=120)


@pytest.fixture(scope="module")
def battle(tmp_path_factory, wine_prefix):
    """What a Musou, the end of a battle, a new stage and a change of motion do to a distant man, by the runtime's own
    hooks: name to whether it held. The program's zeroed data covers the game's addresses."""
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
        "static u8 game[0x1050000];", '#include "true_rate.h"', '#include "crowd.h"',
        *(f"#define HOOK_{hook.name} {hook.id}" for hook in HOOKS),
        *re.findall(rf"^#define (?:{names})\b.*$|^typedef long\(__stdcall \*com\d.*$", source, re.M),
        re.search(r"^struct frame \{.*?^\};$", source, re.M | re.S)[0],
        "static struct tr_clock tr = {.rate = 60, .tick60 = 1, .step = 1};",
        "#define TR_SLOTS 1", "static union { double d; float f; } tr_slot[2], tr_stock_slot[2] = {{.f = 1}};",
        re.search(r"^static void tr_stock_tick\(int begins\)\n\{.*?^\}$", source, re.M | re.S)[0],
        "static int distant_drawn, all_characters = 1, full_plus_row_plus_1 = 1;",
        "static struct { char text[96]; u32 value; } told[64]; static u32 told_count;",
        "static void note_value(const char *s, u32 value)",
        "{ if (told_count < 64) lstrcpynA(told[told_count].text, s, 96), told[told_count].value = value; told_count++; }",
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
static void normalize(float *out, const float *v)
{
    float length = __builtin_sqrtf(v[0] * v[0] + v[2] * v[2]);
    out[0] = v[0] / length, out[1] = 0, out[2] = v[2] / length;
}
static void map_of(void) {}
static void flat_map(float *map, const float *world) { map[0] = world[0], map[1] = world[2]; }
static void flat_world(float *world, const float *map)
{
    world[0] = map[0], world[1] = 0, world[2] = map[1], world[3] = 1;
}
static int open_ground(const float *map) { return 1; }
static int banks(const float *map) { return map[0] < 0 || map[0] >= 2000; }
static void bank_world(float *world, const float *map)
{
    flat_world(world, map);
    float down = map[0] < 0 ? 0 : map[0] > 1000 ? 2000 - map[0] : map[0];
    world[1] = map[1] >= 0 ? .2f * map[0] : down;
}
static void crossing(void)
{
    stand_in(0x4ae3a0, banks), stand_in(0x4ac3c0, bank_world);
    *(double *)0x6ce508 = 50;
    struct kept k = {.march = {10, 0}, .place = {1000, 0, 500}};
    struct kept_member leader = {.body = 1, .astray = 1, .z = 500, .radius2 = 100 * 100};
    int goes = rejoin_squad(&k, &leader, 1) && leader.tx >= 2000 && leader.mvx == 1;
    leader.x = leader.tx;
    printf("ahead %d\n", goes && rejoin_squad(&k, &leader, 2) && !leader.input && leader.astray);
    float from[3] = {0, 0, -500}, to[3] = {2000, 0, -500};
    int stops = !walks_straight(from, to);
    for (int j = 0; j < 2; j++) {
        struct kept_member m = {.before = {0, 0, -500}, .along = !j, .bout = {.fights = j}};
        go_round(SQUAD(7), &m, 10, -460, 45);
        stops &= m.x == 0 && m.z == -500;
        m.before[2] = 500;
        go_round(SQUAD(7), &m, 10, 540, 45);
        stops &= m.x == 10 && m.z == 540;
    }
    printf("bank %d\n", stops && walks_straight((float[]){0, 0, 500}, (float[]){2000, 400, 500}));
    struct kept_member man = {.before = {0, 0, -500}, .x = 10, .z = -500};
    pushers[0] = (struct pusher){.k = kept + 7, .m = &man, .x = 100, .x0 = 10, .z = -500, .z0 = -500,
                                 .npush = 1, .r = 45};
    bodies[0] = 0, body_count = 1;
    settle_bodies();
    printf("pushed %d\n", man.x == 0);
    body_count = 0;
    stand_in(0x4ae3a0, open_ground), stand_in(0x4ac3c0, flat_world);
}
static void marches(void)
{
    struct kept k = {.march = {0, 9}};
    struct kept_member m = {.radius2 = 300 * 300, .state = 2, .input = 1};
    struct spot place = {.x = 250};
    stand_in(0x4130a0, normalize), stand_in(0x4ac400, flat_map);
    follow_squad(&k, &m, &place, 0);
    int with_squad = m.along && m.mvx == 0 && m.mvz == 1;
    k.march[1] = 0;
    follow_squad(&k, &m, &place, 0);
    printf("in_step %d\n", with_squad && !m.along);
}
static int clear;
static int sweeps(void) { return clear; }
static void waits(void)
{
    struct kept k = {0};
    struct kept_member m = {.radius2 = 50 * 50, .found = WAY_SHUT, .way_generation = stage_gen, .way = {900}};
    struct spot place = {.x = 1000};
    stand_in(0x51f790, sweeps), stand_in(0x4ac3c0, flat_world);
    clear = 1;
    follow_squad(&k, &m, &place, 40);
    int stands = !m.along;
    place.x = 1200;
    follow_squad(&k, &m, &place, 40);
    printf("waits %d\n", stands && m.along);
    int walks_on = 1;
    for (int far_off = 0; far_off < 2; far_off++) {
        m.found = WAY_ROUND, m.looked = 0, m.way[0] = 0, m.way[1] = far_off ? 900 : 100;
        place = (struct spot){.x = 1200};
        for (unsigned now = 3; now < (far_off ? 36 : 8); now += 4)
            follow_squad(&k, &m, &place, now);
        walks_on &= m.found == WAY_STRAIGHT;
        place = (struct spot){.z = 1200};
        follow_squad(&k, &m, &place, 39);
        walks_on &= m.mvx == 0 && m.mvz == 1;
    }
    printf("corner %d\n", walks_on);
    clear = 0, m.held = HELD_UP + 1;
    follow_squad(&k, &m, &place, 1);
    int stopped = !m.along && !m.input;
    stage_gen++, clear = 1;
    follow_squad(&k, &m, &place, 2);
    printf("held %d\n", stopped && m.along && m.input);
    m.blocked = 1, clear = 0, search_left = 0;
    follow_squad(&k, &m, &place, 3);
    int pending = !m.input;
    clear = 1, search_left = SEARCH_MOST;
    follow_squad(&k, &m, &place, 4);
    printf("pending %d\n", pending && m.input);
}
static void strays(void)
{
    struct kept *k = kept + 7;
    struct kept_member *m = k->m;
    float *squad = (float *)(SQUAD(7) + 0x30);
    stand_in(0x4ae3a0, open_ground);
    stand_in(0x4ac400, flat_map), stand_in(0x4ac3c0, flat_world);
    clear = 1;
    *k = (struct kept){.tick = 1, .n = 1, .m = {{.body = 1, .radius2 = 50 * 50}}};
    for (unsigned now = 1; now < 40; now++) {
        squad[0] = 10.f * now;
        step_body(7, k, m, now);
        float x = m->x;
        if (now < 20)
            m->x = 0;
        leash_leader(k, m, x, 0);
    }
    int stays = m->astray && m->x == 0 && m->marches && rejoin_squad(k, m, 40) && m->mvx == 1;
    m->x = 380;
    int back = !rejoin_squad(k, m, 41) && !m->astray;
    squad[0] = 400;
    step_body(7, k, m, 42);
    printf("strays %d\n", stays && back && m->x == 390);
}
static int kept_after_a_move_of(float distance)
{
    SQUAD_FLAGS(SQUAD(6)) = 1 | SQUAD_ON_FIELD;
    kept[6] = (struct kept){.tick = battle_tick, .body_seen = 1};
    *(float *)(SQUAD(6) + 0x30) = distance;
    tick(1, 900);
    return !!kept_for(6, kept + 6);
}
static int frames_of(u32 clip) { return 31; }
static float no_turn(float a, float b) { return 0; }
static void straight_on(float angle, float *sine, float *cosine) { *sine = 0, *cosine = 1; }
/* Between 4900 and 5050 a wall 300 high stands on the ground. */
static void walled_world(float *world, const float *map)
{
    world[0] = map[0], world[1] = map[0] > 4900 && map[0] < 5050 ? -300 : 0, world[2] = map[1];
}
static int walls_stand;
/* The head of a set of 0x60 motions. */
static u32 set_head[3] = {[2] = 0x60};
/* Squad 8 leaves the field. It is one man, unit 20, at a frame of a motion of set 9, in a change to it or none. Only a
   change to motion 0 has frames, 8 of them, and motion 0x20 leads there. */
static struct kept_member *leaves(unsigned motion, float frame, struct pose_blend change)
{
    static u8 motions[0x78][36], set[32], slot[0x200], cast[0x24] = {[7] = 9};
    static u32 clips[0x60][4];
    u8 *s = SQUAD(8), *u = UNIT(20), *a = (u8 *)0x9DE420 + 11 * 0x2200;
    stand_in(0x4ac400, flat_map), stand_in(0x4ac3c0, walls_stand ? walled_world : flat_world);
    stand_in(0x4be400, frames_of), stand_in(0x402850, no_turn), stand_in(0x407230, map_of);
    stand_in(0x412cb0, straight_on);
    RP(0x8f3048 + 9 * 0x14d8, 4) = (u8 *)set_head;
    RP(0x8f3048 + 9 * 0x14d8, 8) = motions[0], RWORD(0x8f3058, 9 * 0x14d8) = 1;
    for (unsigned i = 0; i < 0x60; i++) {
        clips[i][3] = 1, RWORD(0x8f30d8, 4 * (9 * 0x536 + i)) = (u32)clips[i];
        *(u16 *)motions[i] = *(u16 *)(motions[i] + 2) = i, motions[i][0x10] = 0xff;
    }
    *(short *)(motions[0] + 6) = 8;
    memset(s, 0, 0x88), memset(u, 0, 0xd0), memset(a, 0, 0x2200);
    RP(s, 8) = cast, *(short *)(s + 0x4e) = 1, RWORD(s, 0x14) = 20, SQUAD_FLAGS(s) = 1;
    RP(u, 0x14) = a, RP(u, 0x10) = s;
    RP(set, 8) = motions[0], set[0x1c] = 9;
    RP(a, 0xe98) = set, RP(a, 0xea4) = slot, RP(a, 0x18cc) = motions[motion];
    *(float *)(a + 0x18d8) = frame, *(float *)(a + 0x18f0) = 1, *(float *)(a + 0x1914) = 6;
    RWORD(slot, 0x190) = change.motion, *(float *)(slot + 0x18c) = change.frame;
    *(float *)(slot + 0x17c) = change.left, *(float *)(slot + 0x180) = change.total;
    u32 stack[2] = {0, (u32)s};
    note_leave(&(struct frame){.esp = (u32)stack});
    RP(u, 0x14) = NULL;
    return kept[8].m;
}
/* Whether squad 8's man is drawn after the next tick at a frame of a motion, with left of 8 frames to go from another
   motion, or none, at from. */
static int shows(unsigned motion, float frame, unsigned old, float from, float left)
{
    tick(1, 900);
    struct spot p = squad_spots(8)[0];
    if (!p.busy && !p.running)
        p.motion = 0, p.mframe = spot_frame(&p, battle_tick, 8, 0, pe_idle_length(8, 0));
    return p.motion == motion && p.mframe == frame && p.blend.left == left &&
           (!left || p.blend.motion == old && p.blend.frame == from && p.blend.total == 8);
}
static void changes(void)
{
    leaves(0x20, 12, (struct pose_blend){0});
    printf("goes_on %d\n", shows(0x20, 13, 0, 0, 0));
    leaves(0, 0, (struct pose_blend){5, 17, 2, 8});
    printf("half_way %d\n", shows(0, 0, 5, 17, 1) && shows(0, 0, 0, 0, 0) && shows(0, 1, 0, 0, 0));
    leaves(0x20, 30, (struct pose_blend){0});
    printf("ends %d\n", shows(0, 0, 0x20, 30, 8) && shows(0, 0, 0x20, 30, 7));
    leaves(5, 9, (struct pose_blend){0})->input = 1;
    *(float *)(SQUAD(8) + 0x30) = 10;
    int halts = shows(5, 10, 0, 0, 0) && shows(5, 11, 0, 0, 0);
    for (int left = 8; left >= 0; left--)
        halts &= shows(0, 0, 5, 11, left);
    printf("halts %d\n", halts && shows(0, 1, 0, 0, 0));
    struct kept_member *m = leaves(0, 0, (struct pose_blend){5, 17, 6, 8});
    int stands = shows(0, 0, 5, 17, 5);
    m->input = 1, *(float *)(SQUAD(8) + 0x30) = 10;
    printf("starts %d\n", stands && shows(1, 0, 0, 0, 0));
}
static u32 last_frame(void) { return 30; }
static void sets_motion(u8 *a, u32 motion, u32 cut)
{
    RP(a, 0x18cc) = RP(RP(a, 0xe98), 8) + 36 * motion, *(float *)(a + 0x18d8) = 0, RWORD(a, 0x1938) |= 0x40;
}
static u8 model[2][0x200];
static void gives_model(u8 *a, u8 *slot)
{
    memset(slot, 0x3f, 0x200), *(float *)(slot + 0x17c) = *(float *)(slot + 0x180) = 0, RP(a, 0xea4) = slot;
}
/* The rest of a tick in which the game steps an actor, of set 9 or a horse, and gives him a model or none. */
static void steps(u8 *a, u8 *slot)
{
    if (!(RWORD(a, 0x1938) & 0x40))
        *(float *)(a + 0x18d8) += 1;
    RWORD(a, 0x1938) = 0;
    if (slot)
        gives_model(a, slot);
}
static void ends_tick(void)
{
    struct frame f = {0};
    distant_hook(HOOK_BATTLE_TICKED, &f);
    distant_hook(HOOK_MODELS_GIVEN, &f);
}
/* Squad 8's man, one tick after he left the field at frame 0 of a motion with 6 of 8 frames to go from frame 17 of
   motion 5, comes back in the next. */
static u8 *comes_back(unsigned motion)
{
    u8 *s = SQUAD(8), *u = UNIT(20), *a = (u8 *)0x9DE420 + 11 * 0x2200;
    stand_in(0x4031a0, last_frame), stand_in(0x4089e0, sets_motion);
    leaves(motion, 0, (struct pose_blend){5, 17, 6, 8});
    tick(1, 900);
    RP(u, 0x14) = a, RP(a, 0xea4) = NULL, RP(a, 0x18cc) = RP(RP(a, 0xe98), 8), *(u16 *)(a + 0xf24) = 20;
    initializing = 8;
    distant_hook(HOOK_IDLE_INITIALIZED, &(struct frame){.edi = (u32)a, .ebp = (u32)s, .esi = (u32)u});
    bindings[20] = (struct binding){8, 0, kept[8].m[0].identity};
    return a;
}
/* Whether an actor is posed at frame 0 of a motion with left of 8 frames to go from frame 17 of motion 5. */
static int changes_on(const u8 *a, unsigned motion, float left)
{
    struct pose_blend b = change_of(a);
    const u8 *slot = RP(a, 0xea4);
    return motion_index(a) == motion && *(float *)(a + 0x18d8) == 0 && b.motion == 5 && b.frame == 17 &&
           b.left == left && b.total == 8 && (!slot || !RWORD(slot, 0x194) && RWORD(slot, 0x198) == motion);
}
static void comes_back_in_a_change(void)
{
    u8 *a = comes_back(0);
    steps(a, model[0]), ends_tick();
    int stands = changes_on(a, 0, 4);
    a = comes_back(0x20);
    steps(a, model[0]), ends_tick();
    printf("back %d\n", stands && changes_on(a, 0x20, 4));

    a = comes_back(0);
    int waiting = 1;
    for (int left = 4; left > 1; left--) {
        steps(a, NULL), ends_tick();
        waiting &= changes_on(a, 0, left);
    }
    steps(a, model[0]), ends_tick();
    printf("waiting %d\n", waiting && changes_on(a, 0, 1));

    a = comes_back(0);
    bindings[20].identity = new_identity();
    steps(a, model[0]), ends_tick();
    int dropped = *(float *)(a + 0x18d8) == 1 && change_of(a).left == 0;
    a = comes_back(0);
    RP(UNIT(20), 0x14) = a + 0x2200;
    steps(a, model[0]), ends_tick();
    dropped &= change_of(a).left == 0;
    a = comes_back(0);
    for (int motion = 1; motion >= 0; motion--)
        sets_motion(a, motion, 0), steps(a, NULL), ends_tick();
    printf("dropped %d\n", dropped && change_of(a).left == 0);

    a = comes_back(0);
    u8 *horse = a + 0x2200;
    memcpy(horse, a, 0x2200);
    RP(a, 0x1944) = horse, RP(horse, 0x1948) = a;
    kept[8].m[0].mounted = 1, kept[8].m[0].ride = (struct ride){.gait = 2, .seat = 7, .change = kept[8].m[0].blend};
    hand_over_horses(SQUAD(8), 20);
    steps(a, model[0]), steps(horse, model[1]), ends_tick();
    printf("rider %d\n", changes_on(a, 7, 4) && changes_on(horse, 2, 4));

    a = comes_back(0);
    horse = a + 0x2200, memcpy(horse, a, 0x2200);
    RP(a, 0x1944) = horse, RP(horse, 0x1948) = a;
    kept[8].m[0].mounted = 1, kept[8].m[0].ride = (struct ride){.gait = 2, .seat = 7, .seat_frame = 3, .drawn = 1};
    hand_over_horses(SQUAD(8), 20);
    printf("own_rider %d\n", motion_index(a) == SEAT_IDLE && *(float *)(a + 0x18d8) == 0);
}
/* Squad 8's man is drawn in a blow, motion 0x20, when he comes back to the field: also at 240 Hz, when the step that has
   yet to be shown has him out of it. */
static void comes_back_in_a_drawn_blow(void)
{
    u8 *u = UNIT(20), *a = (u8 *)0x9DE420 + 11 * 0x2200;
    int own = 1;
    for (int behind = 0; behind < 2; behind++) {
        struct kept_member *m = leaves(0, 0, (struct pose_blend){0});
        m->busy = (struct pe_busy){.active = 1, .plays_on = 1, .drawn = 1, .set = 9, .motion = 0x20, .frame = 3,
                                   .dt = 1};
        if (behind)
            show_squad(8), m->busy.active = 0;
        RP(u, 0x14) = a, RP(a, 0xea4) = NULL, sets_motion(a, 0, 0), initializing = 8;
        distant_hook(HOOK_IDLE_INITIALIZED, &(struct frame){.edi = (u32)a, .ebp = (u32)SQUAD(8), .esi = (u32)u});
        own &= motion_index(a) == 0 && change_of(a).motion == 0x20;
        bindings[20] = (struct binding){8, 0, m->identity};
        gives_model(a, model[0]);
        hand_over_changes();
        float from = change_of(a).frame;
        battle_tick++;
        hand_over_changes();
        own &= motion_index(a) == 0 && change_of(a).frame > from;
        RP(a, 0xea4) = NULL;
        RP(u, 0x14) = NULL, initializing = ~0u, shown_men[8] = 0;
    }
    struct kept_member *man = leaves(0, 0, (struct pose_blend){0});
    man->busy = (struct pe_busy){.active = 1, .drawn = 1, .set = 9, .motion = 9, .frame = 7, .queued = 33};
    man->raw_x = 1, show_squad(8), man->raw_x = -1;
    initializing = 8, leader_as_stock = 0, bindings[20] = (struct binding){8, 0, man->identity};
    RP(u, 0x14) = a;
    handover(&(struct frame){.edi = (u32)a, .esi = (u32)u});
    printf("side_continues %d\n", motion_index(a) == 9 && *(float *)(a + 0x18d8) == 7 && !RP(a, 0x18d4) &&
           *(float *)(a + 0x188c) == 1);
    *(u16 *)(RP(RP(a, 0xe98), 8) + 36 * 116) = 116;
    sets_motion(a, 116, 0), gives_model(a, model[0]), battle_tick++, hand_over_changes();
    printf("side_to_idle %d\n", motion_index(a) == 116 && change_of(a).motion == 9 && change_of(a).frame > 7);
    RP(a, 0xea4) = NULL;
    handover(&(struct frame){.edi = (u32)a, .esi = (u32)u});
    sets_motion(a, 32, 0), battle_tick++, hand_over_changes();
    printf("side_interrupted %d\n", motion_index(a) == 32 && !change_of(a).left);
    shown_men[8] = 0;
    RP(u, 0x14) = NULL, initializing = ~0u;
    printf("own_blow %d\n", own);
}
/* The leader of squad 8, whose record is at 4990, is drawn at from when he comes back to the field: in a blow, as he
   runs or as he stands, his body pivot from his root. The game itself puts him at 4988, on a wall that stands there. The
   stage script goes by where his body is then. */
static int body_comes_to(float at, float from, unsigned motion, float pivot, float pivot_of_the_step_under_way)
{
    u8 *s = SQUAD(8), *u = UNIT(20), *a = (u8 *)0x9DE420 + 11 * 0x2200;
    float stack[16] = {[0x2c / 4] = 4988, [0x30 / 4] = -300};
    struct kept_member *m = leaves(0, 0, (struct pose_blend){0});
    if (motion == 5)
        m->state = 2, m->marches = 1;
    else if (motion)
        m->busy = (struct pe_busy){.active = 1, .plays_on = 1, .drawn = 1, .set = 9, .motion = motion, .dt = 1};
    *(float *)(s + 0x30) = 4990, m->x = from, kept[8].drawn[0] = from - 4990, m->pivot_x = pivot;
    show_squad(8), m->pivot_x = pivot_of_the_step_under_way;
    initializing = 8, u[0x7f] = 0, a[0xeee] = 0xff;
    struct frame f = {.esp = (u32)stack, .ebp = (u32)s, .esi = (u32)u, .edi = (u32)a};
    note_spawn(&f);
    *(float *)(a + 0x40) = *(float *)(a + 0xc0) = stack[0x2c / 4];
    handover(&f);
    initializing = ~0u, shown_men[8] = 0;
    forget_kept();
    int as_stock = at == 4988;
    return *(float *)(a + 0xc0) == at && (stack[0x30 / 4] == -300) == as_stock && (motion_index(a) == 5) ==
           (motion == 5 && !as_stock);
}
static void comes_back_over_an_edge(void)
{
    static u32 script[16] = {1, 0, 0, 16, 0x100}, count = 4;
    static u8 places[4 * 32];
    printf("edge_in_a_blow %d\n", body_comes_to(4999, 5100, 0x20, 12, 12) && body_comes_to(4999, 5100, 0x20, -12, -12));
    printf("edge_on_the_run %d\n", body_comes_to(4999, 5100, 5, 12, 12) && body_comes_to(4987, 5100, 5, -12, -12));
    printf("edge_on_his_feet %d\n", body_comes_to(4999, 5003, 0, -12, -12));
    printf("edge_close_by %d\n", body_comes_to(4999, 4995, 5, 12, 12));
    printf("edge_as_seen %d\n", body_comes_to(4999, 5100, 5, 12, -12));
    clear = 0;
    printf("edge_blocked %d\n", body_comes_to(4988, 5100, 5, 12, 12));
    clear = 1;
    ((u8 *)script)[16 + 4] = 1, ((u8 *)script)[16 + 5] = 0, ((u8 *)script)[16 + 6] = CHECK_DISTANCE;
    *(u16 *)(places + 0x18) = 8;
    RP(0x9c9194, 0) = (u8 *)&count, RP(0x9c9198, 0) = places, RP(0x9c919c, 0) = (u8 *)script;
    printf("edge_tracked %d\n", body_comes_to(4988, 5100, 5, 12, 12) && body_comes_to(4988, 4995, 0, -12, -12));
    RP(0x9c9194, 0) = RP(0x9c9198, 0) = RP(0x9c919c, 0) = NULL, update_checks();
    leaves(0, 0, (struct pose_blend){0});
    stand_in(0x4ae3a0, open_ground), stand_in(0x51f790, sweeps), clear = 1;
    walls_stand = 1;
    printf("edge_out_of_a_wall %d\n", body_comes_to(4988, 5100, 5, 12, 12));
    walls_stand = 0;
    leaves(0, 0, (struct pose_blend){0}), forget_kept();
}
static const void *refused_shader;
static long __stdcall makes(void *dev, const void *what, const void **out)
{
    if (what == refused_shader)
        return 0x8876086c;
    *out = what;
    return 0;
}
static long __stdcall refuses(void *dev, const void *what, const void **out) { return 0x8876086c; }
static long __stdcall makes_buffer(void *dev, u32 a, u32 b, u32 c, u32 d, const void **out, u32 e) { return 0; }
/* Whether the men are drawn, and with that shader, where Direct3D refuses the other. */
static int draws_with(const void *shader, const void *refused, int blending)
{
    static const void *calls[120];
    static const void **dev = calls;
    calls[91] = calls[106] = calls[86] = makes, calls[26] = makes_buffer;
    rv = rv_plain = NULL, refused_shader = refused;
    return res_init(&dev) == 0 && rv == shader && blends == blending;
}
static float view[16] = {[0] = 1, [5] = 1, [10] = 1, [15] = 20000};
static long __stdcall constants(void *dev, u32 first, float *out, u32 rows)
{
    memset(out, 0, 16 * rows);
    if (!first)
        memcpy(out, view, sizeof view);
    return 0;
}
static u8 pixels[64 * PE_W * 16];
static unsigned no_texture;
static long __stdcall makes_texture(void *dev, u32 w, u32 h, u32 levels, u32 use, u32 format, u32 pool, void **out,
                                   u32 shared)
{
    static const void *calls[24];
    static const void **texture = calls;
    extern long __stdcall locks(void *, u32, void *, const RECT *, u32);
    extern long __stdcall unlocks(void *, u32);
    calls[19] = locks, calls[20] = unlocks, *out = &texture;
    return no_texture ? 0x8876086c : 0;
}
long __stdcall locks(void *texture, u32 level, void *lock, const RECT *rect, u32 flags)
{
    ((u32 *)lock)[0] = PE_W * 16, ((u8 **)lock)[1] = pixels;
    return 0;
}
long __stdcall unlocks(void *texture, u32 level) { return 0; }
/* The game's pose routines: the rest pose and the scale of the hip do nothing, the sampler leaves the time, and the walk
   up the bones puts joint 5 there and notes where the root was. */
static float sampled;
static const float *roots[8];
static unsigned root_count;
static void __attribute__((thiscall)) at_rest(void *p) {}
static void __attribute__((thiscall)) samples(void *p, int layer, u32 clip, float time) { sampled = time; }
static float seconds(float frame) { return frame; }
static void __attribute__((thiscall)) up_the_bones(void *p, const float *root, const float *scales)
{
    roots[root_count++ % 8] = root, draw_pose.mats[5][0] = sampled;
}
static const struct pose_request *asks(unsigned model, unsigned motion, float frame, struct pose_blend change,
                                       float pixel)
{
    static struct pose_request none;
    pose_count = 0;
    return queue_pose(model, model == HORSE_MODEL ? HORSE_SET : 9, motion, frame, &change, 0, pixel) ? requests : &none;
}
/* Where the poses of a man, of a horse and of a rider come from, down to the rows of the texture. */
static void asks_for_poses(void)
{
    static const void *calls[120];
    static const void **dev = calls;
    static u32 joints[6] = {0, 6 << 16, 6 << 16, 0x10000, 0x30002, 0x50004};
    static const void *skeleton[2] = {joints, joints}, *list[1] = {skeleton}, *group[4] = {[3] = list},
                      *mesh[17] = {[12] = group, [16] = joints};
    static u8 cells[800];
    leaves(0, 0, (struct pose_blend){0});
    RP(0x8f3048 + HORSE_SET * 0x14d8, 4) = (u8 *)set_head;
    RP(0x8f3048 + HORSE_SET * 0x14d8, 8) = RP(0x8f3048 + 9 * 0x14d8, 8), RWORD(0x8f3058, HORSE_SET * 0x14d8) = 1;
    memcpy((void *)(0x8f30d8 + 4 * HORSE_SET * 0x536), (void *)(0x8f30d8 + 4 * 9 * 0x536), 4 * 0x21);
    for (unsigned k = 0; k < PE_BODIES; k += HORSE_MODEL) {
        RP(0x8b6b3c, 188 * k) = (u8 *)mesh, RWORD(0x8b6b8c, 188 * k) = 1;
        pe_models[k] = (struct pe_model){.built = 1, .n = 1, .e = {{-1, -1}}};
    }
    struct pose_blend none = {0};
    const struct pose_request *r = asks(0, 0, 4.25f, none, 1000);
    printf("asks_between %d\n", r->part == .25f && r->pose[0].frame == 4 && r->pose[1].frame == 5);
    printf("asks_blow %d\n", asks(0, 0x20, 4.25f, none, 1000)->part == 0
                             && requests[0].pose[0].frame == 4.25f);
    printf("asks_out_of_a_blow %d\n", asks(0, 0, 0, (struct pose_blend){0x20, 9, 3.25f, 8}, 1000)->part == 0
                                    && requests[0].pose[0].from.left == 3.25f);
    printf("asks_horse %d\n", asks(0, 3, 4.25f, none, 10)->part == .25f
                             && asks(HORSE_MODEL, 3, 4.25f, none, 10)->part == .5f);
    r = asks(0, 0, 30.5f, none, 1000);
    printf("asks_end %d\n", r->part > 0 && r->pose[0].frame == 30 && r->pose[1].frame > 30.5f
                            && r->pose[1].frame < 31);

    stand_in(0x6202d0, at_rest), stand_in(0x621580, samples), stand_in(0x4be0e0, seconds), stand_in(0x41c1d0, map_of);
    stand_in(0x622960, up_the_bones), stand_in(0x403a30, map_of);
    calls[23] = makes_texture, calls[95] = constants;
    empty_atlas(), pe_tex = NULL, pose_count = 0;
    queue_pose(0, 9, 0, 1, NULL, 0, 0), queue_pose(HORSE_MODEL, HORSE_SET, 3, 2, NULL, 0, 0);
    int made = upload_poses(&dev);
    pose_count = root_count = 0;
    queue_pose(HORSE_MODEL, HORSE_SET, 3, 7, NULL, 0, 0), queue_pose(0, 9, 0, 1, NULL, 1, 0);
    made &= upload_poses(&dev);
    printf("asks_saddle %d\n", made && saddle[pose_row[0][0]][0] == 7);
    printf("asks_root %d\n", root_count == 2 && roots[0] == (const float *)0x140a2f0
                            && roots[1] == pe_identity);

    *(u8 *)0xc25960 = *(u8 *)0xc25961 = 2, RP(0xc25910, 0) = cells;
    struct kept_member *m = kept[8].m;
    distant_enabled = 1, no_texture = 1;
    float part[2];
    for (blends = 0; blends < 2; blends++) {
        empty_atlas(), pe_tex = NULL, distant_drawn = 0;
        m->busy = (struct pe_busy){.active = 1, .set = 9, .motion = 5, .frame = 4.25f};
        formations(&dev), part[blends] = pose_count == 1 ? requests[0].part : -1;
    }
    printf("asks_plain_shader %d\n", part[0] == 0 && part[1] == .25f);
    distant_drawn = 0, m->busy.active = 0, m->mounted = 1, m->ride = (struct ride){.gait = 3, .seat = 5};
    formations(&dev);
    printf("asks_rider %d\n", pose_count == 2 && requests[0].pose[0].model == HORSE_MODEL
                             && !requests[0].pose[0].seated && requests[1].pose[0].seated);
    pe_tex = NULL, distant_enabled = 0;
}
/* A device whose states are words, with a state block that names some of them. A recorded block leaves out the offset of
   a stream, as Direct3D's does. */
enum { SAMPLERS = 17, STREAMS = 16, RENDER = 0, VERTEX = 256, PIXEL = VERTEX + 4 * 256, SAMPLER = PIXEL + 4 * 224,
       TEXTURE = SAMPLER + 16 * SAMPLERS, STREAM = TEXTURE + SAMPLERS, INDICES = STREAM + 4 * STREAMS, DECLARATION, SHADERS,
       STATES = SHADERS + 2 };
struct block { void **calls; u32 whole, kept[STATES]; u8 named[STATES]; };
static u32 states[STATES], refused_call, lives, held_blocks, draws, blocks_of_all, recordings, capture_refused;
static struct block *recording, own_block, whole_block;
static u32 sets(u32 at, const void *from, u32 words)
{
    for (u32 i = 0; i < words; i++)
        if (recording)
            recording->named[at + i] = 1;
        else
            states[at + i] = ((const u32 *)from)[i];
    return 0;
}
/* The place of a sampler, with vertex sampler 0 after the sixteen of the pixel shader. */
static u32 unit(u32 n) { return n == 257 ? 16 : n; }
static u32 __stdcall sets_render(void *d, u32 n, u32 v) { return sets(RENDER + n, &v, 1); }
static u32 __stdcall sets_texture(void *d, u32 n, u32 v) { return sets(TEXTURE + unit(n), &v, 1); }
static u32 __stdcall sets_sampler(void *d, u32 n, u32 t, u32 v) { return sets(SAMPLER + 16 * unit(n) + t, &v, 1); }
static u32 __stdcall sets_declaration(void *d, u32 v) { return sets(DECLARATION, &v, 1); }
static u32 __stdcall sets_vertex_shader(void *d, u32 v) { return sets(SHADERS, &v, 1); }
static u32 __stdcall sets_pixel_shader(void *d, u32 v) { return sets(SHADERS + 1, &v, 1); }
static u32 __stdcall sets_vertex(void *d, u32 r, const void *v, u32 n) { return sets(VERTEX + 4 * r, v, 4 * n); }
static u32 __stdcall sets_pixel(void *d, u32 r, const void *v, u32 n) { return sets(PIXEL + 4 * r, v, 4 * n); }
static u32 __stdcall sets_indices(void *d, u32 v) { return sets(INDICES, &v, 1); }
static u32 __stdcall sets_frequency(void *d, u32 n, u32 v) { return sets(STREAM + 4 * n + 3, &v, 1); }
static u32 __stdcall sets_stream(void *d, u32 n, u32 buffer, u32 offset, u32 stride)
{
    return sets(STREAM + 4 * n, (u32[]){buffer, stride, offset}, 3);
}
static u32 __stdcall gets_stream(void *d, u32 n, u32 *buffer, u32 *offset, u32 *stride)
{
    const u32 *s = states + STREAM + 4 * n;
    lives++, *buffer = s[0], *stride = s[1], *offset = s[2];
    return 0;
}
static u32 __stdcall captures(struct block *b)
{
    memcpy(b->kept, states, sizeof states);
    return capture_refused;
}
static u32 __stdcall applies(struct block *b)
{
    for (u32 i = 0; i < STATES; i++)
        if (b->whole || b->named[i] && !(i >= STREAM && i < INDICES && (i - STREAM) % 4 == 2))
            states[i] = b->kept[i];
    return 0;
}
static u32 __stdcall dies(void *object) { return lives--; }
static u32 __stdcall block_dies(void *block) { return held_blocks--; }
static u32 __stdcall begins(void *d)
{
    if (refused_call == 60)
        return 0x8876086c;
    recordings++, memset(own_block.named, 0, STATES), recording = &own_block;
    return 0;
}
static u32 __stdcall ends(void *d, void **out)
{
    recording = NULL;
    if (refused_call == 61)
        return 0x8876086c;
    held_blocks++, *out = &own_block;
    return 0;
}
static u32 __stdcall makes_block(void *d, u32 type, void **out)
{
    blocks_of_all++, held_blocks++, whole_block.whole = 1, captures(&whole_block), *out = &whole_block;
    return 0;
}
static u32 __stdcall draws_part(void *d, u32 a, u32 b, u32 c, u32 e, u32 f, u32 g) { return draws++, 0; }
static u32 __stdcall locks_buffer(void *b, u32 a, u32 c, void **out, u32 e)
{
    static u8 room[4096];
    *out = room;
    return 0;
}
/* Whether two draws show both parts of a man in the game's light and leave each state and object as the game had it. */
static int gives_back(void *dev, const char *who)
{
    static u32 game_states[STATES];
    static void *object_calls[16] = {[2] = dies};
    static void **objects[2] = {object_calls, object_calls};
    int same = 1;
    draws = blocks_of_all = recordings = 0;
    for (u32 round = 0; round < 2; round++) {
        for (u32 i = 0; i < STATES; i++)
            states[i] = 0x5a000000 + 0x10000 * round + i;
        states[STREAM] = (u32)(objects + round), states[STREAM + 4] = (u32)(objects + !round);
        memcpy(game_states, states, sizeof states);
        u32 before = lives;
        same &= draw_batch(dev, view) && lives == before && held_blocks == !!own_states;
        for (u32 i = 0; i < STATES; i++)
            if (states[i] != game_states[i])
                same = 0, fprintf(stderr, "%s: state %u is %x, was %x\n", who, i, states[i], game_states[i]);
    }
    return same && draws == 6;
}
static void keeps_states(void)
{
    static void *calls[120], *block_calls[8] = {[2] = block_dies, [4] = captures, [5] = applies};
    static void *buffer_calls[16] = {[2] = dies, [11] = locks_buffer, [12] = unlocks};
    static void **dev = calls, **buffer = buffer_calls;
    static void *texture[1] = {buffer_calls}, *pixels_of[1] = {texture}, *list[1] = {pixels_of};
    static void *textures[5] = {[2] = (void *)1, [4] = list};
    static const float tint[12];
    own_block.calls = whole_block.calls = block_calls;
    calls[23] = makes_texture, calls[57] = sets_render, calls[59] = makes_block, calls[60] = begins, calls[61] = ends, calls[65] = sets_texture;
    calls[69] = sets_sampler, calls[82] = draws_part, calls[87] = sets_declaration, calls[92] = sets_vertex_shader;
    calls[94] = sets_vertex, calls[100] = sets_stream, calls[101] = gets_stream, calls[102] = sets_frequency;
    calls[104] = sets_indices, calls[107] = sets_pixel_shader, calls[109] = sets_pixel;
    RP(0x8b6b24, 0) = (u8 *)textures, RWORD(0x8b6b40, 0) = 1;
    pose_count = 0, figures = 1, keys[0] = 0, totals[0] = 1;
    material = rv = rp = rd = stream = &buffer, rv_plain = pe_tex = NULL, no_texture = 0;
    bank[0] = (struct resident){.vb = &buffer, .ib = &buffer, .parts = 2, .opaque = 1,
                                .range = {{0, 3, tint}, {3, 3, tint}}};
    upload_poses(&dev), pe_tex = &buffer;
    printf("states_own %d\n", gives_back(&dev, "own") && recordings == 1 && !blocks_of_all);
    int falls_back = 1;
    for (refused_call = 60; refused_call < 62; refused_call++)
        forget_own_states(), falls_back &= gives_back(&dev, "refused") && blocks_of_all == 2 && recordings < 2;
    refused_call = 0, forget_own_states(), capture_refused = 0x8876086c;
    falls_back &= gives_back(&dev, "capture") && blocks_of_all == 2;
    printf("states_refused %d\n", falls_back);
    capture_refused = 0, draw_batch(&dev, view);
    int held = held_blocks;
    clear_outfits();
    printf("states_reset %d\n", held == 1 && !held_blocks && !own_states);
}
static long __stdcall saves_states(void *dev, u32 kind, const void **out)
{
    static const void *calls[6];
    static const void **state = calls;
    extern long __stdcall takes_one(void *);
    calls[2] = calls[5] = takes_one, *out = &state;
    return 0;
}
long __stdcall takes_one(void *object) { return 0; }
static long __stdcall takes_three(void *dev, u32 a, u32 b) { return 0; }
/* The lines of a card that refuses the shaders for two frames, then only the second one for two. */
static void tells_of_faults(void)
{
    static const void *calls[120];
    static const void **dev = calls;
    float m[16] = {0};
    calls[91] = calls[106] = calls[86] = makes, calls[26] = makes_buffer, calls[23] = makes_texture;
    calls[59] = saves_states, calls[102] = takes_three;
    for (int resets = 0; resets < 2; resets++) {
        rv = rp = NULL, pe_tex = NULL, no_texture = pose_count = 0, figures = 1;
        told_count = 0, notes_again(), refused_shader = rvs_blend;
        for (int frame = 0; frame < 4; frame++) {
            rv = NULL, calls[91] = frame < 2 ? refuses : makes, calls[106] = refuses;
            draw_batch(&dev, m);
        }
    }
    int failed[3] = {0}, mixes = 0, rows = 0;
    for (u32 i = 0; i < told_count && i < 64; i++) {
        if (!lstrcmpA(told[i].text, "distant soldiers: draw failed") && told[i].value < 3)
            failed[told[i].value]++;
        mixes += !lstrcmpA(told[i].text, "distant soldiers: Direct3D refused the shader that mixes two poses")
                 && told[i].value == 0x8876086c;
        rows += !lstrcmpA(told[i].text, "distant soldiers: pose texture of 4096 rows") && !told[i].value;
    }
    printf("told_once %d\n", failed[1] == 1 && failed[2] == 1 && mixes == 1 && rows == 1 && told_count == 4);
    figures = 0, rv = rp = NULL, pe_tex = NULL;
}
static float reach_of_a_horse(float turn) { return 90; }
static unsigned one_of(unsigned below)
{
    static unsigned state = 7;
    return (state = state * 1103515245u + 12345u) / 65536u % below;
}
/* A crowd of men, horses and the game's own characters across the edges of cells, pushed apart by push_apart, and by
   every body meeting all others in the order of the cells. */
static void crowds(void)
{
    static struct pusher at_first[PUSH_CAP], after[PUSH_CAP];
    int same = 1, pushes = 0;
    stand_in(0x421070, reach_of_a_horse);
    for (int crowd = 0; crowd < 8; crowd++) {
        body_count = 0;
        for (unsigned n = 0; n < 420; n++) {
            unsigned id = n < 360 ? 26 + 3 * n : MEN + n;
            struct pusher *p = pushers + id;
            *p = (struct pusher){.x = one_of(1200) - 600.f, .z = one_of(1200) - 600.f, .yc = 400.f * !one_of(9), .r = 30 + one_of(20),
                                 .h = 80, .ef0 = one_of(1000), .cls = one_of(8), .lvl = one_of(4), .runs = !one_of(3),
                                 .hold = !one_of(9), .keeps = !one_of(20), .horse = n >= 360 && n < 390, .live = n >= 390};
            p->cx = push_coord(p->x), p->cz = push_coord(p->z);
            bodies[body_count++] = id;
        }
        memcpy(at_first, pushers, sizeof pushers);
        push_apart();
        memcpy(after, pushers, sizeof pushers), memcpy(pushers, at_first, sizeof pushers);
        for (unsigned n = 0; n < body_count; n++) {
            struct pusher *a = pushers + bodies[n];
            float ax = a->x, az = a->z;
            int cx = push_coord(ax), cz = push_coord(az), reach = a->horse ? 2 : 1;
            for (int x = cx - reach; x <= cx + reach; x++)
                for (int z = cz - reach; z <= cz + reach; z++)
                    for (unsigned m = 0; m < body_count; m++) {
                        struct pusher *b = pushers + bodies[m];
                        float dx = b->x - ax, dz = b->z - az, rr = (a->horse ? 90 : a->r) + b->r;
                        if (b != a && !b->horse && b->cx == x && b->cz == z && !(b->live && (a->live || a->horse)) &&
                            __builtin_fabsf(b->yc - a->yc) <= a->h + b->h && dx * dx + dz * dz <= rr * rr)
                            push_pair(a, b, dx, dz, rr);
                    }
        }
        for (unsigned n = 0; n < body_count; n++) {
            const struct pusher *p = pushers + bodies[n], *q = after + bodies[n];
            same &= p->x == q->x && p->z == q->z && p->npush == q->npush, pushes += p->npush;
        }
    }
    printf("crowds %d\n", same && pushes > 1000);
}
/* A tick of the clock at its rate. The squad of a leader who marches goes on when a 60 Hz period ends. */
static void clock_ticks(float march)
{
    tr_tick(&tr);
    if (tr.tick60)
        *(float *)(SQUAD(8) + 0x30) += march;
    tick(1, 900);
}
/* A leader who marches 6 a period at 200 Hz and more, and between the steps comes back to the field. */
static void glides(void)
{
    static const u32 rates[] = {60, 75, 90, 100, 120, 144, 165, 240, 300};
    int even = 1, meets = 1;
    for (unsigned n = 0; n < sizeof rates / sizeof *rates; n++) {
        tr_set_rate(&tr, rates[n]);
        leaves(0, 0, (struct pose_blend){0});
        float x = squad_spots(8)->x;
        for (unsigned now = 0; now < 2 * rates[n]; now++) {
            clock_ticks(6);
            float went = squad_spots(8)->x - x, whole = 6 * 60.f / rates[n];
            x += went;
            even &= went > -.01f && went < 2 * whole + .01f;
            if (now > rates[n])
                even &= __builtin_fabsf(went - whole) < .01f;
        }
        if (!even)
            printf("glides_at_%u 0\n", rates[n]);
        u8 *s = SQUAD(8), *u = UNIT(20), *a = (u8 *)0x9DE420 + 11 * 0x2200;
        for (unsigned now = 0; now < rates[n] / 60 + 1; now++) {
            float stack[16] = {0};
            clock_ticks(6);
            initializing = 8, u[0x7f] = 0, a[0xeee] = 0xff;
            note_spawn(&(struct frame){.esp = (u32)stack, .ebp = (u32)s, .esi = (u32)u, .edi = (u32)a});
            meets &= __builtin_fabsf(stack[0x2c / 4] - squad_spots(8)->x) < .01f;
        }
    }
    tr_set_rate(&tr, 60);
    printf("glides %d\ncomes_in %d\n", even, meets);
}
/* The breath of 13 men in the steps of two seconds, at every rate. */
static void breathes(void)
{
    static const u32 rates[] = {60, 72, 75, 90, 100, 144, 165, 240};
    int even = 1;
    for (unsigned n = 0; n < sizeof rates / sizeof *rates; n++) {
        float frame[13];
        tr_set_rate(&tr, rates[n]);
        for (unsigned now = 0; now < 2 * rates[n]; now++) {
            clock_ticks(0);
            for (unsigned j = 0; tr.tick60 && j < 13; j++) {
                float was = frame[j];
                frame[j] = step_frame(&(struct spot){0}, step.now, 8, j, 30);
                even &= now <= rates[n] || frame[j] == (was == 29 ? 0 : was + 1);
            }
        }
    }
    tr_set_rate(&tr, 60);
    printf("breathes %d\n", even);
}
static void goes(u8 *a, const float *way) {}
/* A leader sets off at 90 Hz, in each place of the clock's round. In each tick he comes back to the field in the motion
   he was last seen in, also when the step that has yet to be shown has him in the next one. */
static void comes_in_as_seen(void)
{
    u8 *u = UNIT(20), *a = (u8 *)0x9DE420 + 11 * 0x2200;
    int as_seen = 1, ahead = 0;
    stand_in(0x408110, goes);
    tr_set_rate(&tr, 90);
    for (int place = 0; place < 3; place++) {
        leaves(0, 0, (struct pose_blend){0})->input = 1;
        for (int now = 0; now < 61; now++) {
            clock_ticks(6);
            const struct kept_member *m = kept[8].m;
            struct spot p = squad_spots(8)[0];
            unsigned motion = p.running ? p.motion : 0;
            initializing = 8, bindings[20] = (struct binding){8, 0, m->identity};
            sets_motion(a, 0, 0), *(float *)(a + 0x18d8) = 3;
            handover(&(struct frame){.esi = (u32)u, .edi = (u32)a});
            as_seen &= steps_wait(m) || motion_index(a) == motion && *(float *)(a + 0x18d8) == (motion ? p.mframe : 3);
            ahead += steps_of(m) != motion;
        }
    }
    int changes = 0;
    for (int place = 0; place < 3; place++) {
        leaves(0x20, 28, (struct pose_blend){0});
        for (int now = 0; now < 7; now++) {
            clock_ticks(0);
            if (kept[8].m[0].busy.active || !squad_spots(8)[0].busy)
                continue;
            RP(u, 0x14) = a, RP(a, 0xea4) = NULL, sets_motion(a, 0, 0);
            distant_hook(HOOK_IDLE_INITIALIZED, &(struct frame){.edi = (u32)a, .ebp = (u32)SQUAD(8), .esi = (u32)u});
            changes += change_of(a).motion == 0x20 && change_of(a).left > 0 ? 1 : 100;
        }
    }
    initializing = ~0u, tr_set_rate(&tr, 60);
    printf("as_seen %d\nlast_change %d\n", as_seen && ahead, changes > 0 && changes < 100);
}
/* A man falls, and comes back to the field in each place of the clock's round.
   An actor takes him over where the next frame would have shown him. */
static void comes_in_falling(void)
{
    static const u32 rates[] = {75, 90, 144, 240};
    u8 *u = UNIT(20), *a = (u8 *)0x9DE420 + 11 * 0x2200;
    int goes_on = 1, checks = 0;
    for (unsigned n = 0; n < sizeof rates / sizeof *rates; n++) {
        tr_set_rate(&tr, rates[n]);
        leaves(0x20, 2, (struct pose_blend){0});
        for (int now = 0; now < 20; now++) {
            clock_ticks(0);
            RP(u, 0x14) = a, RP(a, 0xea4) = NULL, sets_motion(a, 0, 0), initializing = 8;
            distant_hook(HOOK_IDLE_INITIALIZED, &(struct frame){.edi = (u32)a, .ebp = (u32)SQUAD(8), .esi = (u32)u});
            RP(u, 0x14) = NULL, initializing = ~0u;
            clock_ticks(0);
            struct spot seen = squad_spots(8)[0];
            if (now > 3 && seen.busy)
                checks++, goes_on &= motion_index(a) == 0x20 && __builtin_fabsf(*(float *)(a + 0x18d8) - seen.mframe) < .01f;
        }
    }
    tr_set_rate(&tr, 60);
    printf("falls_on %d\n", goes_on && checks > 40);
}
static u8 body_type[0x100];
static void type_of(void) { __asm__ volatile("movl %0, %%eax" : : "i"(body_type)); }
static int rested(const char *after)
{
    for (int now = 0; now < 80; now++)
        tick(1, 900);
    int rests = walked[8] != step.clock && stepped[8] == step.clock;
    if (!rests)
        printf("rests_after_%s 0\n", after);
    return rests;
}
static int woke(const char *why)
{
    tick(1, 900), tick(1, 900);
    if (walked[8] != step.clock)
        printf("wakes_at_%s 0\n", why);
    return walked[8] == step.clock;
}
/* Squad 8, one man, rests, and each thing that a man at rest heeds changes in turn. */
static void rests_and_wakes(void)
{
    static u8 object[0x74];
    u8 *s = SQUAD(8), *other = SQUAD(9);
    int wakes = 1;
    stand_in(0x460a50, type_of), push_ai_eee = 0;
    *(float *)(body_type + 0x88) = 40, *(float *)(body_type + 0x84) = 160;
    leaves(0, 0, (struct pose_blend){0})->radius2 = 50 * 50;
    int rests = rested("he_left");

    *(float *)(s + 0x20) = 1, wakes &= woke("a_turn") & rested("a_turn");
    s[0x79] = 3, wakes &= woke("an_order") & rested("an_order");
    tr_set_rate(&tr, 75), clock_ticks(0), clock_ticks(0), clock_ticks(0), tr_set_rate(&tr, 60);
    wakes &= woke("another_rate") & rested("another_rate");
    tr_set_rate(&tr, 240);
    for (int now = 0; now < 4 * 80 + 3; now++)
        clock_ticks(0);
    int asleep = walked[8] != step.clock && stepped[8] == step.clock;
    tr_tick(&tr);
    for (int now = 0; now < 8; now++)
        clock_ticks(0);
    if (!asleep || walked[8] + 1 < step.clock)
        printf("wakes_at_a_tick_without_the_battle 0\n");
    tr_set_rate(&tr, 60), wakes &= rested("a_scene");
    *(float *)(s + 0x30) += 5, wakes &= woke("a_march");
    s[0x78] = 3, RP(s, 0x18) = other, *(float *)(s + 0x38) = 0;
    *(float *)(other + 0x28) = *(float *)(s + 0x30), *(float *)(other + 0x2c) = *(float *)(s + 0x34);
    wakes &= rested("an_aim");
    *(float *)(other + 0x28) += 1, *(float *)(other + 0x2c) += 1, wakes &= woke("its_target") & rested("its_target");
    static u8 area[0x10], *areas[0x400], map[8];
    areas[0] = area, RP(map, 4) = (u8 *)areas, *(u8 **)0x89ac70 = map;
    SQUAD_FLAGS(s) |= 0x4000000, s[0x40] = 1, s[0x78] = 0, wakes &= rested("an_area");
    area[0xc] = 0x3c, wakes &= woke("its_area") & rested("its_area");
    area[0xc] = 0, *(u8 **)0x89ac70 = NULL, SQUAD_FLAGS(s) &= ~0x4000000, s[0x78] = 3, wakes &= rested("its_area_opens");
    RWORD(other, 0x80) |= 0x20000;
    *(float *)(other + 0x30) = *(float *)(other + 0x34) = 9, wakes &= woke("the_target_s_way");
    RWORD(other, 0x80) = 0, s[0x78] = 0, RP(s, 0x18) = NULL, wakes &= rested("the_way");
    *(u32 *)0x9b4270 = (u32)object, *(u32 *)0x9b3780 = 1, object[0x65] = object[0x66] = 1;
    wakes &= woke("a_gate") & rested("a_gate");
    *(u32 *)0x9b3780 = 0, rested("all");

    u32 decide = RWORD(0x140a388, 0);
    kept[8].m[0].bout.struck = 1, wakes &= woke("a_blow");
    int flinches = in_bout(kept[8].m) && kept[8].m[0].busy.motion - STRUCK < 2;
    RWORD(0x140a388, 0) = 255, wakes &= rested("a_blow"), RWORD(0x140a388, 0) = decide;
    printf("wakes_and_flinches %d\n", flinches);

    u8 *near_by = (u8 *)0x9DE420 + 30 * 0x2200;
    static u8 entry[36];
    RWORD(near_by, 0x17e8) = 2, RP(near_by, 0x18cc) = entry, RP(near_by, 0xe9c) = body_type;
    *(float *)(near_by + 0x40) = *(float *)(near_by + 0xc0) = kept[8].m[0].x + 110;
    *(float *)(near_by + 0x48) = *(float *)(near_by + 0xc8) = kept[8].m[0].z;
    float stood = kept[8].m[0].x;
    pushers[13 * 8].x += 40;
    wakes &= woke("a_soldier");
    int keeps_place = kept[8].m[0].x == stood;
    RWORD(near_by, 0x17e8) = 0;

    static u8 motions[0x21][36], cast[0x24] = {[7] = 10};
    u8 *beside = SQUAD(10);
    stand_in(0x44c210, map_of);
    memcpy(motions, RP(0x8f3048 + 9 * 0x14d8, 8), sizeof motions);
    memcpy((void *)(0x8f30d8 + 4 * 10 * 0x536), (void *)(0x8f30d8 + 4 * 9 * 0x536), 4 * 0x21);
    RP(0x8f3048 + 10 * 0x14d8, 4) = (u8 *)set_head;
    RP(0x8f3048 + 10 * 0x14d8, 8) = motions[0], RWORD(0x8f3058, 10 * 0x14d8) = 1, motions[0][0x10] = 20;
    memcpy(beside, s, 0x88), RP(beside, 8) = cast, *(float *)(beside + 0x30) += 83, *(float *)(beside + 0x28) += 83;
    tick(1, 900), kept[10].m[0] = kept[8].m[0], kept[10].m[0].x += 83;
    forget_squad(8), forget_squad(10);
    int drifts = 1;
    for (int now = 0; now < 200; now++)
        tick(1, 900), drifts &= walked[8] == step.clock || now < 100;
    motions[0][0x10] = 0xff, drifts &= rested("a_like_breath");
    forget_squad(8), forget_squad(10);
    for (int now = 0; now < 20; now++)
        tick(1, 900);
    *(float *)(beside + 0x30) += 1;
    int anew = 0;
    do
        tick(1, 900), anew++;
    while (walked[8] == step.clock && anew < 200);
    push_ai_eee = 0xff, SQUAD_FLAGS(beside) = 0;
    printf("rests %d\nwakes %d\nbody %d\ndrifts %d\nanew %d\n", rests, wakes, keeps_place, drifts, anew > 31 && anew < 200);
}
static float reach_by_bearing(float t)
{
    float side = 45 * __builtin_sinf(t), ahead = 140 * __builtin_cosf(t);
    return __builtin_sqrtf(side * side + ahead * ahead);
}
/* Squads 8 and 10, a man each, stand 90 apart and rest. A horse that a rider left the crowd on is 5 inside the man of 8,
   whose last breath left his body 7 to the side. Then one of the game's soldiers comes near him, and shoves him 20 towards the other. */
static void pushes_men_at_rest(void)
{
    u8 *s = SQUAD(8), *beside = SQUAD(10), *near_by = (u8 *)0x9DE420 + 230 * 0x2200;
    static u8 entry[36];
    push_ai_eee = 0, clear = 1, SQUAD_FLAGS(beside) = SQUAD_FLAGS(s);
    stand_in(0x421070, reach_by_bearing);
    leaves(0, 0, (struct pose_blend){0})->radius2 = 300 * 300;
    *(float *)(beside + 0x30) = *(float *)(s + 0x30) - 90, *(float *)(beside + 0x28) = *(float *)(s + 0x28) - 90;
    tick(1, 900), kept[10].m[0] = kept[8].m[0], kept[10].m[0].x -= 90;
    forget_squad(8), forget_squad(10);
    float *at = &kept[8].m[0].x, *other = &kept[10].m[0].x, stood = *at, stood_z = kept[8].m[0].z;
    int rest = rested("a_push");

    float gone = (reach_by_bearing(.785398f) + 40 - 5) * .707107f;
    RWORD(near_by, 0x17e8) = 2, RP(near_by, 0x18cc) = entry, RP(near_by, 0xe9c) = body_type;
    RWORD(near_by, 0xea0) = HORSE_MODEL;
    *(float *)(near_by + 0x40) = stood + gone, *(float *)(near_by + 0x48) = stood_z - gone;
    *(float *)(near_by + 0x54) = 0, met_before(near_by, stood + gone, stood_z - gone), pushers[13 * 8].x += 7;
    tick(1, 900);
    float x = *at - stood, z = kept[8].m[0].z - stood_z, moved = __builtin_sqrtf(x * x + z * z);
    RWORD(near_by, 0x17e8) = 0;
    tick(1, 900);
    int still_pushed = pushers[13 * 8].moves;

    rest &= rested("a_horse"), near_by -= 200 * 0x2200, stood = *at;
    RWORD(near_by, 0x17e8) = 2, *(float *)(near_by + 0x48) = *(float *)(near_by + 0xc8) = kept[8].m[0].z;
    *(float *)(near_by + 0x40) = *(float *)(near_by + 0xc0) = stood + 100;
    tick(1, 900);
    float waits_at = *other;
    int woke_one = walked[10] != step.clock;
    *(float *)(near_by + 0x40) = *(float *)(near_by + 0xc0) = stood + 60;
    tick(1, 900);
    RWORD(near_by, 0x17e8) = 0;
    push_ai_eee = 0xff, SQUAD_FLAGS(beside) = 0;
    printf("horse %d\nstill_pushed %d\npushed_on %d\n", rest && __builtin_fabsf(moved - 5) < .01f, still_pushed,
           woke_one && *at - stood < -19 && *other < waits_at - 5);
}
/* Squad i, of one man like k's, stands off the field at x. */
static void stands_at(unsigned i, const struct kept *k, float x, int officer)
{
    u8 *s = SQUAD(i);
    memmove(s, SQUAD(8), 0x88), forget_squad(i), kept[i] = *k;
    SQUAD_FLAGS(s) = 1, s[0x7a] = 1, *(float *)(s + 0x30) = *(float *)(s + 0x28) = x;
    kept[i].m[0].x = kept[i].ax = kept[i].wx = kept[i].bx = x, kept[i].m[0].uflags = officer ? 0x200 : 0;
}
/* The men of squads 8 and 9 rest beside_x apart, and breathe. Then somebody appears who was nowhere near: the man of
   squad 7 or 10 at x, or a soldier of the game's, or squad 8's man, whom the field had for less than a step, beside those
   of 9 and 10. Those of the officer's squad give way to nobody. Whether both rested, somebody was pushed, and each man is
   then where he is when nobody rested before. */
static int lands_alike(unsigned comer, float x, float beside_x, unsigned officer)
{
    static u8 entry[36];
    u8 *soldier = (u8 *)0x9DE420 + 30 * 0x2200;
    float at[2][4][2];
    int rests = 1;
    unsigned first = comer == 8 ? 9 : 8, second = first + 1;
    for (int awake = 0; awake < 2; awake++) {
        for (unsigned i = 7; i < 11; i++)
            SQUAD_FLAGS(SQUAD(i)) = 0;
        leaves(0, 0, (struct pose_blend){0})->radius2 = 50 * 50;
        const struct kept one = kept[8];
        stands_at(first, &one, 0, officer == first), stands_at(second, &one, beside_x, 0);
        SQUAD_FLAGS(SQUAD(8)) = comer != 8;
        for (int now = 0; now < 80; now++)
            tick(1, 900);
        rests &= walked[first] != step.clock && walked[second] != step.clock && stepped[second] == step.clock;
        pushers[13 * first].x += 3, pushers[13 * second].x += 3;
        if (awake)
            wake(pushers + 13 * first), wake(pushers + 13 * second);
        if (comer == 8) {
            leaves(0, 0, (struct pose_blend){0})->x = x;
            *(float *)(SQUAD(8) + 0x30) = kept[8].ax = kept[8].wx = kept[8].bx = x;
        } else if (comer) {
            stands_at(comer, &one, x, officer == comer);
        } else {
            RWORD(soldier, 0x17e8) = 2, RP(soldier, 0x18cc) = entry, RP(soldier, 0xe9c) = body_type;
            *(float *)(soldier + 0x40) = *(float *)(soldier + 0xc0) = x;
            *(float *)(soldier + 0x48) = *(float *)(soldier + 0xc8) = 0;
        }
        tick(1, 900);
        RWORD(soldier, 0x17e8) = 0;
        for (unsigned i = 7; i < 11; i++)
            at[awake][i - 7][0] = kept[i].m[0].x, at[awake][i - 7][1] = kept[i].m[0].z;
    }
    for (unsigned i = 7; i < 11; i++)
        SQUAD_FLAGS(SQUAD(i)) = 0;
    const float *a = at[1][first - 7], *b = at[1][second - 7];
    return rests && (a[0] || a[1] || b[0] != beside_x) && !memcmp(at[0], at[1], sizeof at[0]);
}
static void lands(void)
{
    push_ai_eee = 0;
    printf("lands_on_a_man %d\n", lands_alike(10, -30, 83, 0));
    printf("lands_and_pushes_a_man_onto_another %d\n", lands_alike(7, 143, 83, 7));
    printf("lands_and_is_pushed_onto_another %d\n", lands_alike(10, 60, 150, 8));
    printf("lands_near_the_player %d\n", lands_alike(0, -30, 83, 0));
    printf("lands_from_the_field %d\n", lands_alike(8, 130, 140, 0));
    push_ai_eee = 0xff;
}
/* Two squads of one man each, at rest on the same spot: squad 10 came there while a script held squad 8 (0x43B070). */
static void comes_back_from_a_hold(void)
{
    static u8 cast[0x24] = {[7] = 9};
    u8 *s = SQUAD(8), *beside = SQUAD(10);
    push_ai_eee = 0;
    leaves(0, 0, (struct pose_blend){0})->radius2 = 50 * 50;
    SQUAD_FLAGS(beside) = 0;
    int held = rested("he_left_again");
    SQUAD_FLAGS(s) |= 0x40000;
    memcpy(beside, s, 0x88), RP(beside, 8) = cast, SQUAD_FLAGS(beside) = 1;
    tick(1, 900), kept[10].m[0] = kept[8].m[0], kept[10].m[0].x += 20;
    for (int now = 0; now < 80; now++)
        tick(1, 900);
    held &= walked[10] != step.clock && stepped[10] == step.clock && stepped[8] != step.clock;
    SQUAD_FLAGS(s) &= ~0x40000, *(u32 *)(s + 0x6c) = 77;
    for (int now = 0; now < 300; now++)
        tick(1, 900);
    float apart = __builtin_fabsf(kept[8].m[0].x - kept[10].m[0].x);
    push_ai_eee = 0xff, SQUAD_FLAGS(beside) = 0;
    printf("hold %d\n", held && apart > 60);
}
static const float *in_the_middle(int kind, int slot)
{
    static const float offset[2];
    return offset;
}
/* The one man left of squad 8, whose squad the game fills up as it leaves the field (0x43EA70), at 240 Hz. */
static void fills_up_as_it_leaves(void)
{
    int stays = 1;
    push_ai_eee = 0xff;
    stand_in(0x44c210, map_of), stand_in(0x442a40, in_the_middle);
    tr_set_rate(&tr, 240);
    while (tr.phase != 180)
        clock_ticks(0);
    leaves(0, 0, (struct pose_blend){0});
    kept[8].m[0].x = kept[8].m[0].pivot_x + 400, kept[8].bx = 400;
    show_squad(8);
    SQUAD(8)[0x74] = 3, RP(SQUAD(8), 12) = RP(SQUAD(8), 8), kept[8].troop = kept[8].leader;
    for (int now = 0; now < 8; now++) {
        clock_ticks(0);
        stays &= squad_spots(8)[0].x == kept[8].m[0].x;
    }
    tr_set_rate(&tr, 60);
    printf("filled %d\n", stays);
}
/* Squad 8's man between two steps, half of the way from what he does in the one to what he does in the next. */
static struct spot half_way(struct kept_member *m, const struct kept_member *next)
{
    show_squad(8), show_squad(8);
    *m = *next;
    show_squad(8);
    return spot_before(8, 0, .5f);
}
/* What a frame between two steps shows of a man who turns, whose clip starts over, who sets off, and who changes his
   motion. */
static void in_between(void)
{
    float pi = 3.14159265f;
    *(double *)0x6ce440 = pi;
    struct kept_member *m = leaves(0, 0, (struct pose_blend){0}), next = *m;
    m->yaw = pi - .1f, next.yaw = .1f - pi;
    float yaw = half_way(m, &next).yaw;
    printf("between_turns %d\n", __builtin_fabsf(__builtin_fabsf(yaw) - pi) < .01f);

    m = leaves(0x20, 30, (struct pose_blend){0}), next = *m;
    next.busy.frame = 0;
    printf("between_blows %d\n", half_way(m, &next).mframe == 30.5f);

    m = leaves(0, 0, (struct pose_blend){0}), m->body = 0, m->state = 2, m->input = 1, m->L[5] = 20;
    m->run_frame = 20, next = *m;
    next.run_frame = 0;
    printf("between_strides %d\n", half_way(m, &next).mframe == 20.5f);

    RP(0x8f3048 + HORSE_SET * 0x14d8, 4) = (u8 *)set_head;
    RP(0x8f3048 + HORSE_SET * 0x14d8, 8) = RP(0x8f3048 + 9 * 0x14d8, 8), RWORD(0x8f3058, HORSE_SET * 0x14d8) = 1;
    memcpy((void *)(0x8f30d8 + 4 * HORSE_SET * 0x536), (void *)(0x8f30d8 + 4 * 9 * 0x536), 4 * 0x21);
    m = leaves(0, 0, (struct pose_blend){0}), m->mounted = 1, m->ride = (struct ride){.gait = 5, .gait_frame = 30};
    next = *m;
    next.ride.gait_frame = 0;
    printf("between_hoofbeats %d\n", half_way(m, &next).gait_frame == 30.5f);

    m = leaves(0, 0, (struct pose_blend){0}), m->body = 0, m->pivot_x = 5, next = *m;
    next.state = 2, next.input = 1, next.L[5] = 20, next.x += 5, next.pivot_x = 0;
    printf("between_standing_and_going %d\n", half_way(m, &next).x == next.x);

    m = leaves(0, 0, (struct pose_blend){0}), m->blend = (struct pose_blend){5, 17, 1, 8}, next = *m;
    next.blend = (struct pose_blend){0};
    struct pose_blend blend = half_way(m, &next).blend;
    printf("between_two_motions %d\n", blend.motion == 5 && blend.frame == 17 && blend.left == .5f
                                        && blend.total == 8);
}
/* Squad 8's man at rest, and what keeps him from it for as long as it lasts, by note_rest alone. */
static void keeps_awake(void)
{
    static const char *const by[] = {"nothing", "turning", "a_change_of_motion", "a_push", "a_drift", "a_blow"};
    push_ai_eee = 0;
    for (int why = 0; why < 6; why++) {
        struct kept_member *m = leaves(0, 0, (struct pose_blend){0});
        struct pusher *q = pushers + 13 * 8;
        m->radius2 = 50 * 50, m->before[0] = m->x, m->before[2] = m->z, q->npush = q->drifts = 0;
        for (int now = 0; now < 80; now++) {
            m->yaw += why == 1 ? .01f : 0, m->blend.left = why == 2, q->npush = why == 3, q->drifts = why == 4;
            m->busy.active = why == 5;
            note_rest(8);
        }
        printf("awake_by_%s %d\n", by[why], rests[8].resting == !why);
    }
    push_ai_eee = 0xff, forget_squad(8);
}
/* A plan of where followers go, as their leader leans over and then walks on without a turn. */
static void follows(void)
{
    struct follow_plan plan = {0};
    struct kept_member leader = {0};
    u8 *s = SQUAD(8);
    plan_followers(&plan, s, &leader, 0, 1), plan.ready = 3;
    leader.pivot_x = 4, plan_followers(&plan, s, &leader, 0, 1);
    int kept_plan = plan.ready == 3;
    leader.x = 100, plan_followers(&plan, s, &leader, 0, 1);
    printf("plan %d\n", kept_plan && plan.ready == 1 && plan.anchor[0] == 104);
}
/* Squad 8 leaves the field at 240 Hz in each tick of a step, also after the walk has passed its number. */
static void leaves_in_mid_step(void)
{
    int walks = 1;
    tr_set_rate(&tr, 240);
    for (int place = 0; place < 12; place++) {
        for (int now = 0; now < 8 + place; now++)
            clock_ticks(0);
        leaves(0x20, 2, (struct pose_blend){0});
        int open = step.open;
        do
            clock_ticks(0);
        while (step.open);
        walks &= !open || walked[8] == step.clock;
    }
    tr_set_rate(&tr, 60);
    printf("mid_step %d\n", walks);
}
/* A leader marches on as the player goes from 240 FPS to 60 and back. The first frame of a rate may make up for three
   steps: what was left of the last one, the one under way and its own. */
static void changes_the_rate(void)
{
    static const u32 rates[] = {240, 60, 240};
    int even = 1;
    leaves(0, 0, (struct pose_blend){0});
    float x = squad_spots(8)->x;
    for (int n = 0; n < 3; n++) {
        tr_set_rate(&tr, rates[n]);
        for (int now = 0; now < 60; now++) {
            clock_ticks(6);
            float went = squad_spots(8)->x - x;
            x += went, even &= went > -.01f && went < 18.01f;
        }
    }
    tr_set_rate(&tr, 60);
    printf("rate %d\n", even);
}
/* Squad 8 stands before another one in battle with it. */
static void fights(void)
{
    u8 *s = SQUAD(8);
    push_ai_eee = 0;
    leaves(0, 0, (struct pose_blend){0})->radius2 = 50 * 50;
    s[0x78] = 2, RP(s, 0x18) = SQUAD(9);
    int awake = 1;
    for (int now = 0; now < 120; now++)
        tick(1, 900), awake &= walked[8] == step.clock;
    s[0x78] = 0, RP(s, 0x18) = NULL, push_ai_eee = 0xff;
    printf("fights %d\n", awake);
}
/* Squad 8's man fights squad 9's, by rules that use up a random number, count who is in the way and have him strike with
   motion 0x20, which has its mark at frame 5. An attack that is still asked for in it goes on to motion 0x1f. */
static const u32 *nodes_seen[3];
static u32 in_the_way, flags_seen, wants, wants_at_once, odd_ticks;
static float seen_at;
static void rule_thinks(void)
{
    u8 *unit;
    __asm__("mov %%ebx, %0" : "=r"(unit));
    RWORD(0x140a38c, 0) = 77, in_the_way = 0;
    for (unsigned n = 0; n < 4; n++)
        EFFECT(n) = 0x31;
    EFFECT_START = 0, odd_ticks += GAUGE(UNIT(0)) != EMPTY_GAUGE;
    SQUAD_FLAGS(RP(unit, 0x10)) |= 0x80000;
    const u32 *node = (const u32 *)RWORD(0x9d5cdc, 0);
    for (; node[11]; node = (const u32 *)node[11], in_the_way++)
        seen_at = *(const float *)(node[5] + 0x40), flags_seen = RWORD(node[5], 0x17e8);
    nodes_seen[0] = node;
    RWORD(RP(unit, 0x14), 0xedc) = 1, unit[0x7d] = 2;
}
static u32 rule_chooses(u8 *a, u32 *at_once, u32 no_command)
{
    unsigned now = motion_index(a);
    *at_once |= wants_at_once;
    return wants ? wants : (RWORD(a, 0xedc) & 1) && !no_command ? now ? 0x1f : 0x20 : now;
}
static void rule_waits(void) { odd_ticks += !tr.tick60 || tr.step != 1 || tr_slot[0].f != 1; }
static void rules_lead(void)
{
    static u32 last_node[12];
    static u8 hit[0x40];
    stand_in(0x460a50, type_of), stand_in(0x446360, map_of), stand_in(0x44b3a0, map_of), stand_in(0x4486d0, rule_waits);
    stand_in(0x447c10, rule_thinks), stand_in(0x41a790, rule_chooses);
    struct kept_member *m = leaves(0, 0, (struct pose_blend){0});
    u8 *struck = RP(0x8f3048 + 9 * 0x14d8, 8) + 36 * 0x20;
    *(short *)(hit + 0x26) = 5, RWORD(hit, 0x30) = 0x100, RP(struck, 0x18) = hit;
    memcpy(SQUAD(9), SQUAD(8), 0x88), kept[9] = kept[8], kept[9].m[0].x = m->x + 200;
    stepped[8] = stepped[9] = step.clock;
    RWORD(0x140a38c, 0) = 1234, RWORD(0x9d5cdc, 0) = (u32)last_node;
    for (unsigned n = 0; n < 4; n++)
        EFFECT(n) = 5 + n;
    u32 flags = SQUAD_FLAGS(SQUAD(8));
    tr_set_rate(&tr, 240), tr_tick(&tr), tr_slot[0].f = .25f, EFFECT_START = 9, GAUGE(UNIT(0)) = 0x640064;
    fight_on(8, 0, m, 9, 0, NULL, 1);
    printf("rules_stock_tick %d\n", !odd_ticks && !tr.tick60 && tr.step == .25f && tr_slot[0].f == .25f);
    tr_set_rate(&tr, 60);
    printf("rules_battle %d\n", RWORD(0x140a38c, 0) == 1234 && RWORD(0x9d5cdc, 0) == (u32)last_node);
    int given_back = SQUAD_FLAGS(SQUAD(8)) == flags && EFFECT_START == 9 && GAUGE(UNIT(0)) == 0x640064;
    for (unsigned n = 0; n < 4; n++)
        given_back &= EFFECT(n) == 5 + n;
    printf("rules_loan %d\n", given_back);
    printf("rules_crowd %d\n", in_the_way == 1 && seen_at == kept[9].m[0].x && (flags_seen & 2)
                               && nodes_seen[0] == last_node);
    int swings = m->busy.active && m->busy.motion == 0x20, alone = 1, steps = 0;
    for (; m->busy.active && steps < 100; steps++)
        step.clock++, fight_on(8, 0, m, 9, 0, NULL, 0), alone &= !m->busy.active || m->busy.motion == 0x20;
    printf("rules_once %d\n", swings && alone);
    printf("rules_to_the_end %d\n", swings && steps == (int)pe_last_frame(9, 0x20) + 1);
    int lacks = 1;
    *(u16 *)(struck - 36 + 2) = 0xffff, steps = 0, begin_motion(8, 0, m, 0x20), wants = 0x1f;
    for (; m->busy.active && steps < 100; steps++)
        step.clock++, fight_on(8, 0, m, 9, 0, NULL, 0), lacks &= !m->busy.active || m->busy.motion == 0x20;
    printf("rules_lacks_a_blow %d\n", lacks && steps == (int)pe_last_frame(9, 0x20) + 1);
    *(u16 *)(struck - 36 + 2) = 0x1f, wants = 0;
    unsigned begins[2];
    u16 waits[2] = {0};
    for (unsigned n = 0; n < 2; n++) {
        step.clock++, begin_motion(8, 0, m, 0x20), wants = 0x1f, wants_at_once = n;
        begins[n] = fight_step(8, 0, m, 9, 0, NULL, 0, &waits[n]);
        wants = wants_at_once = 0;
    }
    printf("rules_at_once %d\n", begins[0] == 0x20 && waits[0] == 0x20 && begins[1] == 0x1f && !waits[1]);
    m->busy.active = 0;

    hit[5] = 3, hit[6] = 5, *(u16 *)(hit + 18) = 1;
    struct kept_member by = *m, at = *m;
    by.mounted = 1, at.z += 100;
    struct pe_busy steps_aside = {.active = 1, .drawn = 1, .motion = 6},
                   strikes = {.active = 1, .drawn = 1, .motion = 0x20};
    unsigned met[4] = {0};
    for (unsigned n = 0; n < 4; n++) {
        by.bout.landed = 0, at.busy = n == 1 ? steps_aside : n == 2 ? strikes : (struct pe_busy){0};
        for (unsigned frame = n == 3 ? 6 : 4; frame < 8; frame++)
            at.bout.struck = 0, lands_on(&by, 9, 0x20, frame, &at), met[n] += at.bout.struck;
    }
    printf("rules_meet %d\n", met[0] == 1 && met[1] == 1 && !met[2] && !met[3]);
    hit[5] = 0, by.bout.landed = 0, at.busy = (struct pe_busy){0}, at.bout.struck = 0;
    lands_on(&by, 9, 0x20, 0, &at);
    printf("rules_meet_at_once %d\n", at.bout.struck);
    by.bout.landed = at.bout.struck = 0, by.busy = (struct pe_busy){.active = 1, .airborne = 1, .y = by.y - 300};
    lands_on(&by, 9, 0x20, 0, &at);
    printf("rules_jumps_over %d\n", !at.bout.struck);

    static u8 far_away[0x24] = {[0x19] = 8};
    float *on_foot = (float *)(0x6cff98 + 12 * 8), *mounted = (float *)0x6d0070, was[2] = {on_foot[2], mounted[2]};
    const struct foe one = {0};
    struct kept_member rider = {.bout = {.target = 9, .foe = 1}};
    double more = *(double *)0x6ce9b0;
    on_foot[2] = 3500, mounted[2] = 4000, *(double *)0x6ce9b0 = 300;
    unsigned fights = 0;
    for (unsigned n = 0; n < 4; n++) {
        rider.mounted = n & 1, kept[9].m[0].mounted = n >> 1, kept[9].m[0].x = (float[]){3600, 3900, 3700, 4200}[n];
        kept[9].m[0].y = kept[9].m[0].z = 0;
        fights |= (unsigned)engage(&rider, SQUAD(8), far_away, 9, &one, 1) << n;
    }
    clear = 0;
    int stopped = !engage(&rider, SQUAD(8), far_away, 9, &one, 1);
    rider.bout.fights = 1, stage_gen++;
    printf("rules_wall %d\n", stopped && !engage(&rider, SQUAD(8), far_away, 9, &one, 1));
    clear = 1;
    on_foot[2] = was[0], mounted[2] = was[1], *(double *)0x6ce9b0 = more;
    printf("rules_range %d\n", fights == 0xe);
    RP(struck, 0x18) = NULL, RWORD(0x9d5cdc, 0) = 0, push_ai_eee = 0xff;

    SQUAD(9)[0x77] = SQUAD(8)[0x77], stepped[8] = stepped[9] = step.clock;
    float way[2][2];
    const float *place = (const float *)(SQUAD(8) + 0x30);
    *(float *)(SQUAD(9) + 0x30) = place[0] + 100, *(float *)(SQUAD(9) + 0x34) = place[1];
    *(float *)(SQUAD(10) + 0x30) = place[0], *(float *)(SQUAD(10) + 0x34) = place[1] + 450;
    kept[9].fight.on = 1;
    struct fight against = {.target = 10};
    float here[2];
    for (unsigned gone = 0; gone < 2; gone++) {
        kept[9].tick = !gone;
        drawn_place(8, here), way_to_foe(8, &against, here, way[gone]);
    }
    printf("rules_gone_friend %d\n", way[0][0] < 0 && !way[1][0]);
    forget_kept(), memset(SQUAD(9), 0, 0x88), memset(SQUAD(10), 0, 0x88);
}
/* Motion 0x0b, off the ground, leads to 0x0c, and landing to 0x0e. Without a fight the walkers
   would cut 0x0b short. */
static void jumps(void)
{
    struct kept_member *m = leaves(0, 0, (struct pose_blend){0});
    u8 *motions = RP(0x8f3048 + 9 * 0x14d8, 8), kept_motions[4][36];
    for (unsigned n = 0; n < 4; n++)
        memcpy(kept_motions[n], motions + 36 * (11 + n), 36);
    RWORD(motions + 36 * 11, 0x1c) = 0x20, *(float *)(motions + 36 * 11 + 0x14) = 0, *(u16 *)(motions + 36 * 11 + 4) = 12;
    RWORD(motions + 36 * 12, 0x1c) = 0x20, *(float *)(motions + 36 * 12 + 0x14) = 1, *(u16 *)(motions + 36 * 12 + 4) = 12;
    m->busy.airborne = 1, m->busy.y = m->y, m->busy.v = 2;
    begin_motion(8, 0, m, 11);
    float top = 0;
    int landed = 0, on_ground = 0, crouches = 0;
    for (int now = 0; now < 120 && !on_ground; now++) {
        play_bout(8, 0, m);
        crouches += m->busy.active && m->busy.motion == 11;
        float y = walker_spot(kept + 8, 0).y;
        top = y < top ? y : top;
        landed |= m->busy.active && m->busy.motion == 14;
        on_ground = landed && y == m->y;
    }
    printf("rules_jump %d\n", crouches == 30 && top < -30 && on_ground && !m->busy.airborne);
    for (unsigned n = 0; n < 4; n++)
        memcpy(motions + 36 * (11 + n), kept_motions[n], 36);
    forget_kept();
}
/* Motion 0x36 is a hard fall on the ground, which a man thrown less than 14 units a step ends in 0x34 and then lying
   in 0x38. 0x20 is a dive, 0x1f a blow that starts in the air: 0x30 of its record says what becomes of his rise. */
static void falls_and_dives(void)
{
    static u8 kept_motions[0x60][36], blow[0x40];
    leaves(0, 0, (struct pose_blend){0});
    u8 *motions = RP(0x8f3048 + 9 * 0x14d8, 8);
    memcpy(kept_motions, motions, sizeof kept_motions);
    for (unsigned n = 0x34; n < 0x3a; n++)
        RWORD(motions + 36 * n, 0x1c) = 0x820, *(float *)(motions + 36 * n + 0x14) = 1, *(u16 *)(motions + 36 * n + 4) = n;
    struct pe_busy b = {.active = 1, .set = 9, .motion = 0x20, .dt = 1, .thrown = 16};
    struct pose_blend blend = {0};
    float top[2] = {0};
    pe_busy_start(&b, &blend, 0x36);
    for (int now = 0; now < 100 && b.motion != 0x38; now++) {
        unsigned soft = b.motion == 0x34;
        top[soft] = b.y < top[soft] ? b.y : top[soft];
        pe_busy_step(&b, &blend);
    }
    printf("rules_bounce %d\n", b.motion == 0x38 && !b.airborne && b.y == 0 && b.thrown == 6 && top[0] == -28 && top[1] == -15);
    int lies = 1;
    for (unsigned back = 0; back < 2; back++) {
        for (unsigned n = 0x34; n < 0x38; n++)
            RWORD(motions + 36 * n, 0x1c) = 0x820 | back << 24;
        b = (struct pe_busy){.active = 1, .set = 9, .motion = 0x20, .dt = 1, .thrown = 20};
        pe_busy_start(&b, &blend, 0x36 | back);
        for (int now = 0; now < 200 && b.motion != (0x38 | back); now++)
            pe_busy_step(&b, &blend);
        lies &= b.motion == (0x38 | back) && !b.airborne;
    }
    printf("rules_bounce_twice %d\n", lies);

    RWORD(motions + 36 * 0x20, 0x1c) = 0x20, RWORD(motions + 36 * 0x20, 0x20) = 0x800;
    *(u16 *)(motions + 36 * 0x20 + 4) = 0x20, *(float *)(motions + 36 * 0x20 + 0x14) = 1;
    b = (struct pe_busy){.active = 1, .plays_on = 1, .airborne = 1, .set = 9, .motion = 0x20, .dt = 1};
    b.y = -100, b.v = -10, b.feet = 45;
    int steps = 0;
    for (; b.airborne && steps < 100; steps++)
        pe_busy_step(&b, &blend);
    printf("rules_dive %d\n", steps == 6 && b.motion == 0xf && b.y == 0);

    float speeds[4];
    for (unsigned n = 0; n < 4; n++) {
        RP(motions + 36 * 0x1f, 0x18) = blow, RWORD(blow, 0x30) = (u32[]){1, 0x80, 0x80, 0}[n];
        b = (struct pe_busy){.active = 1, .airborne = 1, .set = 9, .motion = 0x20, .dt = 1, .v = n == 2 ? -4 : 8};
        pe_busy_start(&b, &blend, 0x1f), speeds[n] = b.v;
    }
    printf("rules_air_blow %d\n", speeds[0] == 0 && speeds[1] == 4 && speeds[2] == 0 && speeds[3] == 8);
    memcpy(motions, kept_motions, sizeof kept_motions);
    forget_kept();
}
/* Squad 8, a captain and three men, fights squad 9. Of the men 2 has the nearest foe, but the captain a nearer one. */
static void loses_men(void)
{
    static const u16 falls[4] = {0x20, 0x20, 0x20, 0x20};
    leaves(0, 0, (struct pose_blend){0});
    u8 *s = SQUAD(8), *down = RP(0x8f3048 + 9 * 0x14d8, 8) + 36 * 0x20;
    memcpy((void *)0x78e25c, falls, sizeof falls);
    s[0x74] = 3, RP(s, 12) = RP(s, 8), kept[8].troop = kept[8].leader, kept[8].n = 4, push_ai_eee = 0;
    memcpy(SQUAD(9), s, 0x88), kept[9] = kept[8], kept[8].fight.target = 9, kept[9].fight.target = 8;
    for (unsigned j = 0; j < 4; j++) {
        kept[8].m[j] = kept[9].m[j] = kept[8].m[0];
        kept[8].m[j].body = !j, kept[8].m[j].slot = j, kept[8].m[j].identity = 100 + j;
        kept[8].m[j].x = 100 * j, kept[9].m[j].x = 100 * j, kept[9].m[j].z = !j ? 40 : j == 2 ? 80 : 300;
        kept[8].m[j].bout.fights = 1, kept[8].m[j].bout.foe = kept[9].m[j].bout.foe = j + 1;
    }
    show_squad(8);
    lose_men(8, 3);
    struct fallen *f = fallen + (fallen_next - 1) % FALLEN_MOST;
    printf("loses_in_the_fight %d\n", f->left == LIES && f->m.identity == 102 && f->m.x == 200);
    printf("loses_alone %d\n", kept[8].n == 3 && kept[8].m[0].x == 0 && kept[8].m[1].x == 100 && kept[8].m[2].x == 300 &&
                                shown[8][2].at.x == 300 && kept[8].m[2].slot == 2);
    printf("loses_foes %d\n", !kept[9].m[2].bout.foe && kept[9].m[3].bout.foe == 3 && kept[9].m[1].bout.foe == 2);
    int stands = 0, lies = 0;
    float dim = 1;
    for (int now = 0; now < 200 && f->left; now++) {
        RWORD(down, 0x1c) = now < 40 ? 0xc00 : 0x40;
        *(u16 *)(down + 4) = 0x20;
        step_fallen();
        stands += f->left && f->m.busy.motion != 0x20, lies += now >= 40;
        dim = f->left == LIES / 4 ? opacity_of(f, 0) : dim;
    }
    printf("loses_and_fades %d\n", !stands && lies == LIES && dim == .5f);
    unsigned before = fallen_next;
    stepped[8] = 1, SQUAD_FLAGS(s) = 0;
    lose_squad(8);
    int taken = fallen_next == before;
    s[0x74] = 0, *(short *)(s + 0x4e) = 0, kept[8].n = 1;
    lose_squad(8);
    printf("loses_with_the_squad %d\n", taken && fallen_next == before + 1);
    RWORD(down, 0x1c) = 0, *(u16 *)(down + 4) = 0, push_ai_eee = 0xff;
    memset(SQUAD(9), 0, 0x88);
    forget_kept();
}
/* Squad 8, of two men, fights squad 9, which then stops to fight back, and then squad 10. */
static void fights_on_and_on(int retreat)
{
    u8 *s = SQUAD(8);
    leaves(0, 0, (struct pose_blend){0});
    s[0x74] = 1, RP(s, 12) = RP(s, 8), s[0x78] = 2;
    for (unsigned i = 9; i < 11; i++)
        memcpy(SQUAD(i), s, 0x88), SQUAD(i)[0x77] = 1, *(float *)(SQUAD(i) + 0x30) += 300;
    int led = 1;
    stand_in(0x4ae3a0, open_ground), push_ai_eee = 0, *(float *)0x6cffa0 = 3500;
    for (int now = 0; now < 120; now++) {
        unsigned target = now < 80 ? 9 : 10;
        RP(s, 0x18) = SQUAD(target), SQUAD(9)[0x78] = now < 40 ? 2 : 1;
        tick(1, 900);
        led &= !now || (fighters[8][1].clock == step.clock && kept[8].m[1].bout.target == target);
    }
    u8 *other = SQUAD(10), *u = UNIT(41), *a = (u8 *)0x9de420 + 41 * 0x2200;
    SQUAD_FLAGS(other) |= SQUAD_ON_FIELD;
    RWORD(other, 0x14) = 41, RP(u, 0x14) = a, RP(u, 0x68) = RP(other, 8), RP(u, 0x10) = other;
    RWORD(u, 0xbc) = 1, bindings[41] = (struct binding){10, 0, kept[10].m[0].identity};
    *(float *)(a + 0x40) = kept[8].m[1].x + 180, *(float *)(a + 0x48) = kept[8].m[1].z;
    for (int n = 0; n < 2; n++) {
        s[0x78] = 2 - n;
        tick(1, 900);
        printf("continues_%d %d\n", n, fighters[8][1].clock == step.clock &&
               *(float *)(foe_stand_in.actor + 0x40) == *(float *)(a + 0x40));
        *(float *)(a + 0x40) += 20;
    }
    if (retreat == 2)
        RP(s, 0x18) = NULL;
    else if (retreat) {
        kept[8].drawn[0] = 500;
        *(float *)(s + 0x30) = kept[8].pax - 10;
    } else
        *(float *)(a + 0x40) += 8000;
    tick(1, 900);
    printf("lost_contact_%d %d\n", retreat, !kept[8].fight.on && !kept[8].m[1].bout.fights);
    RP(s, 0x18) = NULL;
    RP(u, 0x14) = RP(u, 0x68) = RP(u, 0x10) = NULL, RWORD(u, 0xbc) = 0;
    printf("rules_from_one_foe_to_the_next %d\n", led);
    SQUAD_FLAGS(SQUAD(9)) = SQUAD_FLAGS(SQUAD(10)) = 0, push_ai_eee = 0xff;
    forget_kept();
}
int main(void)
{
    if (game > (u8 *)0x402850)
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
    marches();
    waits();
    strays();
    crossing();
    changes();
    comes_back_in_a_change();
    comes_back_in_a_drawn_blow();
    comes_back_over_an_edge();
    printf("refused %d\n", draws_with(rvs_blend, NULL, 1) && draws_with(rvs, rvs_blend, 0));
    crowds();
    glides();
    breathes();
    comes_in_as_seen();
    comes_in_falling();
    rests_and_wakes();
    pushes_men_at_rest();
    lands();
    printf("placed %d\n", kept_after_a_move_of(40) && !kept_after_a_move_of(3000));
    comes_back_from_a_hold();
    fills_up_as_it_leaves();
    fights();
    rules_lead();
    fights_on_and_on(0);
    fights_on_and_on(1);
    fights_on_and_on(2);
    jumps();
    falls_and_dives();
    loses_men();
    keeps_awake();
    follows();
    leaves_in_mid_step();
    changes_the_rate();
    in_between();
    tells_of_faults();
    asks_for_poses();
    keeps_states();
    return 0;
}
"""]), encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=gnu11", "-O0", "-w", "-Wl,--image-base,0x3a0000",
                    "-Wl,--disable-dynamicbase", "-I.", "-I", str(layout.C_SOURCE.parent), "battle.c",
                    "-o", "battle.exe", "-lsynchronization"], cwd=folder, check=True)
    env = wine_prefix("winedbg.exe=d;mscoree,mshtml=")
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
def test_a_card_that_refuses_the_blend_still_shows_the_men(battle):
    """Bug: Direct3D refuses the shader that blends two poses, and every distant man is gone. Or the simple shader gets
    poses to blend, and shows only the first."""
    assert battle["refused"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_the_draw_gives_the_game_every_state_back(battle):
    """Bug: the draw sets a state its block does not name, or the block loses the offset of a vertex stream, and the
    game goes on with ours. Or each frame leaves a reference behind, or saves the whole device again."""
    assert battle["states_own"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_reset_finds_no_state_block(battle):
    """Bug: the block outlives the clearing before a Reset, and Direct3D refuses the Reset for good."""
    assert battle["states_reset"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_card_that_refuses_the_state_block_still_shows_the_men(battle):
    """Bug: Direct3D refuses to record or to fill the block, and the distant men are gone, or the game keeps our
    states."""
    assert battle["states_refused"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_fault_of_every_frame_is_logged_once(battle):
    """Bugs: a card that refuses the men gets a file write in every frame; a second, different fault is taken for the
    first and never logged; or a Reset, which may bring a fault of its own, leaves the log silent."""
    assert battle["told_once"]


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


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_has_caught_up_stays_in_step_until_his_squad_halts(battle):
    """Bug: he stops as soon as he is near enough, drops behind while his squad marches on, and starts again, twice a
    second."""
    assert battle["in_step"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_whose_place_nobody_can_reach_waits_until_it_moves(battle):
    """Bug: he goes from one side to another of a building his squad stands in, or stands there for good once it has
    left."""
    assert battle["waits"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_walks_on_at_the_corner_he_went_round(battle):
    """Bug: he runs round the corner in a circle, as he cannot turn sharply enough to reach it, or goes on to where his
    squad was when he left for it."""
    assert battle["corner"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_leader_who_leaves_his_line_at_a_wall_walks_back_to_it(battle):
    """Bug: his squad's march drags him through the wall, he stands there for good, or he jumps when he is back."""
    assert battle["strays"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_leader_aims_for_the_far_bank_and_waits_there_for_the_squad(battle):
    assert battle["ahead"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_marching_and_fighting_men_can_descend_a_ramp_but_not_edge_down_a_steep_bank(battle):
    assert battle["bank"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_push_over_a_drop_only_returns_a_man_to_ground_he_already_reached(battle):
    assert battle["pushed"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_blocked_man_waits_until_the_gate_opens(battle):
    """Bug: a timeout lets him walk through a gate, or he keeps waiting after it opens."""
    assert battle["held"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_stops_until_he_can_finish_looking_for_a_route(battle):
    assert battle["pending"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_moves_on_in_the_tick_his_squad_leaves_the_field(battle):
    """Bug: his frame is taken as that of the tick itself, though the game steps him after the army layer (0x4AF960),
    and he shows his last one again."""
    assert battle["goes_on"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_leaves_the_field_half_way_through_a_change_of_motion_finishes_it(battle):
    """Bug: the change is dropped, and he jumps to his new motion. Or its frames run on beneath it, and he jumps when it
    is over."""
    assert battle["half_way"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_motion_leads_to_the_next_one_over_the_game_s_frames(battle):
    """Bug: at the last frame of a blow he stands at once."""
    assert battle["ends"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_halts_comes_to_stand_from_the_step_he_was_seen_in(battle):
    """Bug: he stands at once when his squad halts, or his idle does not start at its first frame after the change."""
    assert battle["halts"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_sets_off_again_before_he_stands_goes_at_once(battle):
    """Bug: he keeps the change to his stand, and slides along for its frames before he takes a step."""
    assert battle["starts"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_comes_back_to_the_field_in_a_change_of_motion_goes_on_with_it(battle):
    """Bug: the model he gets knows of no change, and he jumps to his new motion. Or the change loses or repeats a
    step, as a man who stands is stepped after he comes back and a man in any other motion is not."""
    assert battle["back"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_waits_for_a_model_changes_his_motion_meanwhile(battle):
    """Bug: he is drawn in his new motion until the game has a model for him, and then falls back into the change."""
    assert battle["waiting"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_does_not_get_the_change_of_motion_of_the_one_before_him(battle):
    """Bug: a man is gone, or does something else, before he has a model, and whoever the game puts in his place starts
    out of a motion he never was in."""
    assert battle["dropped"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_rider_and_his_horse_come_back_in_step(battle):
    """Bug: only one of the two waits for the end of the change, and the rider bobs against his horse."""
    assert battle["rider"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_the_men_of_a_squad_that_a_script_places_elsewhere_go_with_it(battle):
    """Bug: they stay where they stood and run after their squad across the map."""
    assert battle["placed"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_distant_man_asks_for_the_poses_he_is_to_show(battle):
    """Bugs, by name: a blow, or the way out of one, is blended and off by pixels; a horse is judged as a man; the pose at
    a clip's end is asked for, where limbs fly off; a saddle is kept for another row than its horse's; a rider is posed
    from the ground and then sat in the saddle too, or stands on the ground; a card without the blending shader gets two
    poses and shows the first."""
    names = {name for name in battle if name.startswith("asks_")}
    assert len(names) == 9 and not [name for name in names if not battle[name]]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_crowd_is_pushed_apart_as_by_every_man_meeting_every_other(battle):
    """Bugs: four men are met at a time, and the last of a cell brings in the first of the next, or a man is met where
    he stood before the last push."""
    assert battle["crowds"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_distant_man_glides_at_every_frame_rate(battle):
    """Bug: he takes a step 60 times a second, and at 75 or 144 frames a second a frame shows him too far on his way, or
    the whole step at once."""
    assert not [name for name, held in battle.items() if name.startswith("glides") and not held]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_comes_near_starts_where_he_was_seen(battle):
    """Bug: a soldier of the game takes his place at the end of a step that the frame before had not shown yet."""
    assert battle["comes_in"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_sets_off_as_he_comes_near_begins_the_motion_he_was_seen_in(battle):
    """Bug: he comes near in the middle of a step that has him set off, and starts to run at a frame of another
    motion."""
    assert battle["as_seen"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_whose_motion_ends_as_he_comes_near_changes_to_standing(battle):
    """Bug: he comes near in the middle of a step that ends his motion, and stands at once without the change from it."""
    assert battle["last_change"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_comes_near_as_he_falls_falls_on_from_where_he_was_seen(battle):
    """Bug: he comes near in the middle of a step that has moved him on already, and leaps a frame ahead in his fall."""
    assert battle["falls_on"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_men_breathe_one_frame_in_each_step(battle):
    """Bug: at 75 or 90 ticks a second a man skips a frame in one step and holds one in the next, so that two at rest
    side by side touch in a breath that nobody saw before they rested."""
    assert battle["breathes"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_men_whose_breaths_drift_apart_do_not_rest_side_by_side(battle):
    """Bug: two men breathe at different lengths, so they touch only after a while, when both rest and neither is
    pushed."""
    assert battle["drifts"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_squad_stands_anew_when_a_man_comes_beside_it(battle):
    """Bug: a man arrives beside a squad about to rest. It rests before both have breathed once side by side, and the
    push of their breaths is missed."""
    assert battle["anew"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_wakes_is_pushed_only_off_where_his_body_is_now(battle):
    """Bug: a man at rest is met where his body was in the breath in which he came to rest, and gives way to nobody."""
    assert battle["body"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_horse_pushes_a_man_at_rest_as_far_as_one_who_is_awake(battle):
    """Bug: the horse's reach is worked out towards where the man's last breath had his body, and he is pushed as if he
    still stood there."""
    assert battle["horse"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_at_rest_makes_way_for_one_who_is_shoved_towards_him(battle):
    """Bug: he slept as the other met him, before a soldier shoved the other, and they stand in each other."""
    assert battle["pushed_on"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_pushed_out_of_his_rest_wakes_those_near_him(battle):
    """Bug: the next step lays him out as one who still rests, and forgets that he was pushed."""
    assert battle["still_pushed"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_men_at_rest_are_pushed_as_others_when_somebody_appears_among_them(battle):
    """Bug: a squad or a soldier appears on top of men at rest, and those whose turn is over by then push nobody in that
    step."""
    assert not [name for name, held in battle.items() if name.startswith("lands") and not held]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_squad_that_rests_wakes_for_all_that_could_move_it(battle):
    """Bug: a squad at rest misses what sends it on, and stands while the battle goes on without it. Each cause that it
    slept through is named, and each after which it never came to rest."""
    assert not [name for name, held in battle.items() if name.startswith(("rests", "wakes")) and not held]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_squad_that_a_script_held_does_not_stand_in_another_one(battle):
    """The bug: a squad at rest kept its rest while a script held it, and neither it nor one at rest there gave way."""
    assert battle["hold"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_the_men_of_a_squad_stay_where_they_are_while_the_game_fills_it_up(battle):
    """The bug: until the squad's next step, all its men were drawn on their first places of the formation."""
    assert battle["filled"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_squad_in_battle_does_not_rest(battle):
    """Bug: it rests after half a second, and stands facing where its opponents were."""
    assert battle["fights"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_distant_fight_runs_on_the_games_rules_and_leaves_the_battle_alone(battle):
    """Bugs, by name: the men use up the battle's random numbers or stay in its list of characters; they do not see each
    other in the way; one order to strike becomes a string of blows; a blow is cut off at its mark; they run back to their
    formation whenever their squad turns to another one, or that one does not fight back; the battle's effects end or its
    squad's flags change; one who jumps
    never leaves the ground, or never comes down; a man thrown to the ground lies there for good; an officer in a dive
    hangs in the air; an officer who strikes in a jump keeps rising; one whose set lacks his next blow freezes; at 240 Hz
    the rules' waits stand still in most ticks; a blow misses a man who steps aside, or one who comes into its reach late, or meets him
    twice; a squad that left goes on pushing its neighbour; a man thrown hard stays down after his second bounce; a blow
    that strikes from its first frame meets nobody; one struck high in the air meets a man on the ground; a rider gives up
    a foe whom he could still reach; a motion that the rules begin at once waits for the mark of the one
    before, or comes twice."""
    names = {name for name in battle if name.startswith("rules_")}
    assert battle["continues_0"] and battle["continues_1"]
    assert battle["lost_contact_0"] and battle["lost_contact_1"] and battle["lost_contact_2"]
    assert len(names) == 20 and not [name for name in names if not battle[name]]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_whom_a_distant_squad_loses_falls_and_nobody_else_moves(battle):
    """Bugs, by name: the last man vanishes from behind the line and not the one who is struck; another one leaps as the
    men are numbered anew; a foe goes for a man who is gone, or leaves his own for the wrong one; the body gets up, or
    lies for good; the last man vanishes with his squad, or one falls whose squad the script takes away."""
    names = {name for name in battle if name.startswith("loses_")}
    assert len(names) == 5 and not [name for name in names if not battle[name]]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_man_who_does_more_than_breathe_does_not_rest(battle):
    """Bugs, by name: his squad comes to rest while he turns, changes his motion, is pushed, is about to be, or strikes,
    and he freezes in it."""
    names = {name for name in battle if name.startswith("awake_")}
    assert len(names) == 6 and not [name for name in names if not battle[name]]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_followers_go_with_a_leader_who_walks_straight_on(battle):
    """Bug: their places are worked out anew only when he turns, and they stay behind. Or in each of his breaths, and
    every squad that stands costs time."""
    assert battle["plan"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_squad_that_leaves_the_field_in_mid_step_takes_the_step(battle):
    """Bug: the walk has passed the squad's number when it leaves, and its men stand still for that step."""
    assert battle["mid_step"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_men_go_on_from_where_they_are_when_the_frame_rate_changes(battle):
    """Bug: places kept from before the player went to 60 FPS come back with the higher rate, and every man leaps."""
    assert battle["rate"]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_no_real_soldier_goes_on_with_a_drawn_blow(battle):
    """Bugs, by name: a rider, or a man whose blow the last frame still showed, comes to life in it and hits for real."""
    assert battle["side_continues"] and battle["side_to_idle"] and battle["side_interrupted"]
    names = {name for name in battle if name.startswith("own_")}
    assert len(names) == 2 and not [name for name in names if not battle[name]]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_leader_comes_to_life_where_the_stage_script_expects_him(battle):
    """Bugs, by name: his feet stay on his record's side of an edge that the script checks and his body, which it goes by,
    does not; the body is laid where the step under way has it; one whom the script tracks comes to life where he was
    drawn; the way out of a wall leads over the edge; one who stands has his feet, where his body comes to life, across
    it; one with no place on his side is not left to the game."""
    names = {name for name in battle if name.startswith("edge_")}
    assert len(names) == 8 and not [name for name in names if not battle[name]]


@pytest.mark.linux_only("runs the runtime's hooks through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_frame_between_two_steps_shows_a_man_between_them(battle):
    """Bugs, by name: a man who turns past half a circle spins the long way round; a clip or a gait that starts over
    plays
    backwards or stops; a man leaps by his body's offset as he sets off; the last step of a change is skipped."""
    names = {name for name in battle if name.startswith("between_")}
    assert len(names) == 6 and not [name for name in names if not battle[name]]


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


class _PeVertex(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_float), ("y", ctypes.c_float), ("z", ctypes.c_float),
        ("u", ctypes.c_float), ("v", ctypes.c_float), ("color", ctypes.c_uint32),
        ("normal", ctypes.c_float * 3), ("weight", ctypes.c_float * 4),
        ("at", ctypes.c_uint8 * 4), ("dv", ctypes.c_uint8 * 4), ("pad", ctypes.c_uint32),
    ]


def test_a_corner_moves_with_every_bone_it_names(soldiers):
    """Bug: the last weight, which the model leaves to be the rest, is lost, or an entry past the first line of the pose
    texture is read from the first line."""
    entries_a_line, entries = 86, (3, 85, 90)
    corner = struct.pack("<3f2f4B3fI2f", 1, 2, 3, .5, .3, 6, 0, 3, 0, 0, 1, 0, 0xFF, .1, .9)
    out = _PeVertex()
    source = ctypes.create_string_buffer(bytes(len(corner)) + corner)
    assert soldiers.corners(_part(1, 1, 0, 0), source, len(corner), (ctypes.c_int * 3)(*entries), 3, ctypes.byref(out)) == 0
    named = [out.dv[i] * entries_a_line + out.at[i] for i in range(3)]
    assert dict(zip(named, out.weight[:3], strict=True)) == pytest.approx({90: .5, 3: .3, 85: .2})


def test_officers_cloth_hangs_from_the_belt_as_modelled(soldiers):
    """Bug: a cloth's two sets of weights are swapped, its height above the grid is lost, or the part the game lets swing
    hangs from the wrong bone."""
    grid = (ctypes.c_float * 64)(*[value for row in range(4) for place in range(4) for value in (place, row, 0, 1)])
    belt = struct.pack("<8fI4B8x", *[0] * 4, .25, .75, 0, 0, 2, 0, 1, 0, 0)
    corner = struct.pack("<8fI8f16B4f2f", .1, .2, .3, .4, .4, .3, .2, .1, 0, -1, 1, 0, 0, -1, 1, 0, 0, *range(16),
                         0, 0, 2, .5, .6, .7)
    out = _PeVertex()
    assert soldiers.hang(_part(0, 1, 0, 0), corner, grid, belt * 4, 4, (ctypes.c_int * 2)(0, 1), ctypes.byref(out)) == 0
    assert [out.x, out.y, out.z, out.u, out.v] == pytest.approx([2, 1, -.5, .6, .7])
    assert list(out.normal) == pytest.approx([0, 0, -1])
    assert list(out.weight) == pytest.approx([.6 + .4 * .75, .4 * .25, 0, 0])


def _instructions(tokens):
    """The code, the comparison and the operands of each instruction of a shader."""
    at = 1
    while tokens[at] != 0xFFFF:
        length = tokens[at] >> 24 & 15
        yield tokens[at] & 0xFFFF, tokens[at] >> 16 & 7, tokens[at + 1:at + 1 + length]
        at += 1 + length


def test_each_man_in_battle_faces_the_opponent_the_game_gives_him(soldiers):
    """A pair off by one, or everyone turned to the enemy's middle, swings the men round when they change homes."""
    nobody = 99
    assert [soldiers.fights(slot, 0, nobody) for slot in range(7)] == [0, 2, 1, 4, 3, 6, 5]
    assert soldiers.fights(4, 1, nobody) == 0
    assert (soldiers.fights(4, 1, 0), soldiers.fights(0, 1, 0)) == (3, 1)
    assert (soldiers.fights(3, 0, 4), soldiers.fights(4, 0, 3)) == (0, 1)


def test_only_a_step_into_something_counts_as_blocked(soldiers):
    """Bug: a leader on open ground leaves his squad's line, or one at a wall never looks for a way round it."""
    soldiers.step_hits.argtypes = (ctypes.c_float,)
    assert (soldiers.step_hits(5), soldiers.step_hits(9)) == (0, 1)


def test_a_soldier_climbs_a_hill_but_not_the_wall_his_squad_marches_through(soldiers):
    """Bug: he takes the height of whatever is under him, and hops onto the battlements and down again."""
    hill, wall = -100, 0
    assert soldiers.height_at(hill, 0) == 300
    assert soldiers.height_at(wall, 0) == 0
    assert soldiers.height_at(wall, 260) == 300


@pytest.fixture
def walk_round(soldiers):
    """How far a man walks from one x, z to another among walls, each (x, z, x, z), or with 1 last an object's face."""
    soldiers.walk_round.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_uint) + (ctypes.c_float,) * 4
    soldiers.walk_round.restype = ctypes.c_float

    def walk(stage, walls, start, to):
        rows = (ctypes.c_float * 5 * len(walls))(*walls)
        return soldiers.walk_round(rows, len(walls), stage, *start, *to)
    return walk


def building(left, near, right, far):
    """The faces of an object, each of which stops only who comes from outside it."""
    return [(left, far, left, near, 1), (right, near, right, far, 1), (left, near, right, near, 1),
            (right, far, left, far, 1)]


def test_a_man_takes_the_shortest_way_round_walls(walk_round):
    """Bug: he leans on the wall between him and his place, stays in a corner that only the way back leads out of, or
    takes the longer way round."""
    side = [(0, -2000, 0, 600)]
    pocket = [(1000, -400, 1000, 400), (300, 400, 1000, 400), (300, -400, 1000, -400)]
    gate = [(0, -4000, 0, -150), (0, 150, 0, 4000)]
    round_side, out_of_pocket = 2 * math.hypot(900, 645), math.hypot(545, 445) + 790 + math.hypot(455, 445)
    assert round_side <= walk_round(1, side, (-900, 0), (900, 0)) < 1.15 * round_side
    assert walk_round(2, pocket, (800, 0), (1500, 0)) == pytest.approx(out_of_pocket, rel=.2)
    assert walk_round(3, gate, (-900, 1200), (900, 1200)) == pytest.approx(2 * math.hypot(900, 1095), rel=.15)


def test_a_man_whose_place_nobody_gets_to_waits_beside_it(walk_round, soldiers):
    """Bug: he runs at a building his place is inside of for ever, as men get out of it, waits wherever he learns that
    it is, or goes through it."""
    stood = (ctypes.c_float * 2).in_dll(soldiers, "stood")
    house, wall, shed = building(-500, -500, 500, 500), [(1000, -2000, 1000, 600)], building(0, -300, 100, 300)
    assert walk_round(4, [*house, *wall], (3000, 0), (400, 0)) == -1
    assert max(map(abs, stood)) > 500 and math.hypot(stood[0] - 400, stood[1]) < 750
    assert walk_round(5, shed, (-900, 0), (50, 0)) == -1
    assert math.hypot(stood[0] - 50, stood[1]) < 450


def test_a_man_waits_on_his_side_of_an_impassable_gatehouse(walk_round):
    """Bug: a target against the far face of a gatehouse draws a soldier through it."""
    gatehouse = [(-9000, 0, -500, 0), (500, 0, 9000, 0), *building(-500, -500, 500, 500)]
    assert walk_round(11, gatehouse, (100, 900), (100, -510)) == -1
    assert walk_round(11, gatehouse, (100, -1500), (100, -510)) == -1


def test_a_man_uses_a_distant_opening_instead_of_crossing_a_wall(walk_round):
    walls = [(0, -12000, 0, 2200), (0, 2600, 0, 12000)]
    assert walk_round(12, walls, (-900, 0), (900, 0)) == pytest.approx(2 * math.hypot(900, 2245), rel=.15)


def test_a_man_with_no_way_round_stays_on_his_side(walk_round, soldiers):
    stood = (ctypes.c_float * 2).in_dll(soldiers, "stood")
    cliffs = [(0, -9000, 0, -600), (0, 600, 0, 9000)]
    for stage, walls in enumerate([[(0, -9000, 0, 9000)], [*cliffs, *building(-50, -600, 50, 600)]], 9):
        assert walk_round(stage, walls, (-1500, 0), (1500, 0)) == -1
        assert stood[0] < 0


def test_what_a_man_learns_of_a_place_does_not_count_elsewhere(walk_round):
    """Bug: two places far apart share an entry, and he takes the longer way round because of a wall at the other."""
    assert walk_round(8, [(0, -2000, 0, 600)], (-900, 0), (900, 0)) > 0
    assert 1800 <= walk_round(8, [(64000, -2000, 64000, 60)], (63100, 0), (64900, 0)) < 1900


def test_a_gate_that_opens_is_a_way_from_then_on(walk_round):
    """Bug: men keep to what they learned while it was shut, or go through it before it opens."""
    walls = [(0, -4000, 0, -150), (0, 150, 0, 4000), (0, -150, 0, 150)]
    assert walk_round(6, walls, (-900, 1200), (900, 1200)) > 2 * math.hypot(900, 2800)
    assert walk_round(7, walls[:2], (-900, 1200), (900, 1200)) == pytest.approx(2 * math.hypot(900, 1095), rel=.15)


def test_the_men_around_a_soldier_cannot_push_him_over_a_drop(soldiers):
    """Bug: a push moves him off the edge of high ground, and he drops to the foot of it in one tick."""
    assert soldiers.step_supported(-160, -150)
    assert not soldiers.step_supported(-160, -250)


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


def _shade(tokens, inputs, constants, texel):
    """Run a vertex shader on one corner. Returns its outputs by register, and the number of texture reads. Refuses to
    read a component that nothing wrote."""
    shader = soldier_shader
    registers = {(shader.V, i): value for i, value in enumerate(inputs)}
    registers |= {(shader.C, i): value for i, value in enumerate(constants)}
    name, reads, skip_depth = lambda token: (token >> 28 & 7 | token >> 8 & 0x18, token & 0x7FF), 0, 0

    def read(token, row=0):
        kind, number = name(token)
        found = [registers[kind, number + row][token >> 16 + 2 * i & 3] for i in range(4)]
        return [-x if token & shader.NEG and x is not None else x for x in found]

    for code, comparison, operands in _instructions(tokens):
        if code == shader.ENDIF:
            if skip_depth:
                skip_depth -= 1
            continue
        if skip_depth:
            if code == shader.IFC:
                skip_depth += 1
            continue
        if code == 31:
            continue
        if code == shader.IFC:
            a, b = read(operands[0])[0], read(operands[1])[0]
            if not {1: a > b, 2: a == b, 3: a >= b, 4: a < b, 5: a != b, 6: a <= b}[comparison]:
                skip_depth = 1
            continue
        target, first, *rest = operands
        a, b = read(first), read(rest[0]) if rest and code not in (shader.TEXLDL, shader.M4X4) else None
        width = {shader.DP3: 3, shader.NRM: 3}.get(code, 4)
        if code in (shader.DP3, shader.DP4):
            value = [sum(a[i] * b[i] for i in range(width))] * 4
        elif code == shader.M4X4:
            value = [sum(x * y for x, y in zip(a, read(rest[0], row), strict=True)) for row in range(4)]
        elif code == shader.NRM:
            value = [x / math.hypot(*a[:3]) for x in a[:3]] + [None]
        elif code == shader.TEXLDL:
            reads, value = reads + 1, texel(*a)
        else:
            mask, c = target >> 16 & 15, read(rest[1]) if code == shader.MAD else None
            value = [None if not mask >> i & 1 else a[i] if code == shader.MOV else a[i] + b[i] if code == shader.ADD
                     else a[i] * b[i] + (c[i] if c else 0) for i in range(4)]
        kept = registers.setdefault(name(target), [None] * 4)
        registers[name(target)] = [value[i] if target >> 16 + i & 1 else kept[i] for i in range(4)]
    return {number: value for (kind, number), value in registers.items() if kind == shader.O}, reads


def _drawn(soldiers, blend, part, saddle=None, weights=(1, 0, 0, 0)):
    """Where the shader draws the corner (10, 20, 30) of a figure at (1000, 50, 2000) turned a quarter, with its normal
    along x, and the texture reads. Its bone is moved by (0, 0, 8) in the first pose and by (4, 0, 0) in the second,
    which are in the rows 3 and 9 of a texture of 4096."""
    place, item, c56 = (ctypes.c_float * 6)(1000, 50, 2000, 1, 0, .5), (ctypes.c_float * 16)(), (ctypes.c_float * 8)()
    between = [(ctypes.c_float * 16)(*matrix) for matrix in saddle] if saddle else (None, None)
    soldiers.figure(place, *between, part, item, c56)

    def texel(u, v, w, level):
        axis, row, moved = int(u * 258), int(v * 4096), {3: (0, 0, 8), 9: (4, 0, 0)}
        return [float(i == axis) for i in range(3)] + [moved[row][axis]]

    corner = [[10, 20, 30, 1], [0, 0, 0, 1], [1] * 4, [1, 0, 0, 1], [0.0] * 4, list(weights), [0.0] * 4]
    layout, places = soldiers.vertex_layout(), {}
    for stream, offset, _, usage in itertools.takewhile(lambda element: element[0] != 0xFF, layout):
        places[usage & 0xFF, usage >> 8] = stream, offset // 4
    figure = [item[at:at + 4] for stream, at in map(places.get, soldier_shader.INPUTS) if stream == 1]
    view = [[float(i == j) for j in range(4)] for i in range(4)]
    out, reads = _shade(soldier_shader.soldier(blend), corner + figure, [*view, [0] * 4, [*c56[:4]], [*c56[4:]]], texel)
    return [*out[0][:3]], [*out[4][:3]], out[2][3], reads


def test_a_man_is_drawn_between_his_two_poses(soldiers):
    """Bug: the shader takes them the wrong way round, or adds them up. Or it shows one of them, and men at 240 FPS move
    in 60 steps a second. Turned a quarter, z of the model is x of the world and x is -z."""
    at, normal, alpha, _ = _drawn(soldiers, True, .25)
    assert at == pytest.approx([1000 + 30 + 6, 50 + 20, 2000 - 10 - 1], abs=1e-3)
    assert normal == pytest.approx([0, 0, -1])
    assert alpha == .5


def test_a_man_at_a_whole_frame_costs_the_graphics_card_one_pose(soldiers):
    """Bug: every corner reads both poses or zero-weight bone slots, wasting vertex texture reads."""
    at, _, _, reads = _drawn(soldiers, True, 0)
    assert reads == 3 and at == pytest.approx([1000 + 30 + 8, 50 + 20, 2000 - 10], abs=1e-3)
    assert _drawn(soldiers, True, .25)[3] == 6
    at2, _, _, reads2 = _drawn(soldiers, True, 0, weights=(.6, .4, 0, 0))
    assert reads2 == 6 and at2 == pytest.approx([1000 + 30 + 8, 50 + 20, 2000 - 10], abs=1e-3)
    assert _drawn(soldiers, True, .25, weights=(.25, .25, .25, .25))[3] == 24


def test_gapped_bone_weights_pack_to_the_front_of_a_corner(soldiers):
    """Bug: a vertex with weight 0 in an early slot leaves a gap before a later non-zero bone, so the zero-weight skip
    drops the later bone."""
    entries_a_line, entries = 86, (3, 85, 90)
    corner = struct.pack("<3f2f4B3fI2f", 1, 2, 3, 0.0, .6, 6, 0, 3, 0, 0, 1, 0, 0xFF, .1, .9)
    out = _PeVertex()
    source = ctypes.create_string_buffer(bytes(len(corner)) + corner)
    assert soldiers.corners(_part(1, 1, 0, 0), source, len(corner), (ctypes.c_int * 3)(*entries), 3, ctypes.byref(out)) == 0
    assert list(out.weight) == pytest.approx([.6, .4, 0.0, 0.0])
    named = [out.dv[i] * entries_a_line + out.at[i] for i in range(2)]
    assert named == [3, 85]


def test_a_card_that_refuses_the_blend_draws_the_same_men(soldiers):
    """Bug: the simpler shader puts them elsewhere, or lights them from another side."""
    assert _drawn(soldiers, False, 0) == _drawn(soldiers, True, 0)


def test_a_rider_sits_on_the_horse_he_is_drawn_with(soldiers):
    """Bug: he stands on the ground at his horse's feet, or does not lean and rise with it. The saddle is 80 up and
    turned on its side, and half of the way to a place 20 higher."""
    side = [0, 1, 0, 0, -1, 0, 0, 0, 0, 0, 1, 0, 0]
    at, normal, _, _ = _drawn(soldiers, True, 0, [(*side, 80, 0, 1), (*side, 100, 0, 1)])
    assert at == pytest.approx([1000 + 38, 50 + 90 + 10, 2000 + 20], abs=1e-3)
    assert normal == pytest.approx([0, 1, 0])


def test_windows_can_create_the_soldier_shader():
    """Bug: Windows refuses the vertex shader and no distant soldier is drawn, while Wine and DXVK, which do not check,
    draw them all: an instruction that reads two input registers or two constants (one read port each:
    https://learn.microsoft.com/en-us/windows/win32/direct3dhlsl/dx9-graphics-reference-asm-vs-registers-vs-3-0), or one
    that writes an output's component its declaration leaves out."""
    declare, register = 31, lambda token: (token >> 28 & 7 | token >> 8 & 0x18, token & 0x7FF)
    kind, mask = lambda token: register(token)[0], lambda token: token >> 16 & 15
    refused = []
    for blend in False, True:
        declared = {}
        for number, (code, _, operands) in enumerate(_instructions(soldier_shader.soldier(blend))):
            if code == declare:
                declared[register(operands[1])] = mask(operands[1])
                continue
            sources = operands if code == soldier_shader.IFC else operands[1:]
            for ported in soldier_shader.V, soldier_shader.C:
                if len({register(source) for source in sources if kind(source) == ported}) > 1:
                    refused.append((blend, number, "reads two registers of a kind"))
            for target in operands[:1]:
                if kind(target) == soldier_shader.O and mask(target) & ~declared[register(target)]:
                    refused.append((blend, number, "writes an undeclared component"))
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


def test_a_motion_without_a_clip_has_none(c_library):
    """Bug: a soldier in a motion his set has no clip for takes whatever lies behind the game's clip table for one,
    and one whose number is past the end of the set whatever lies behind that."""
    lib = c_library("motions", r'''
#include <stddef.h>
#include <stdint.h>
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned u32;
enum { TABLES = 0x8f3048, CLIPS = 0x8f30d8, TABLES_END = 0x9f0000 };
/* Twice as far apart as in the game, where a pointer has four bytes and here eight. */
static u8 tables[2 * (TABLES_END - TABLES)];
static void *in_game(uintptr_t at) { return at >= TABLES && at < TABLES_END ? tables + 2 * (at - TABLES) : (void *)at; }
#define RWORD(x, n) (*(u32 *)in_game((uintptr_t)(x) + (n)))
#define RP(x, n) (*(u8 **)in_game((uintptr_t)(x) + (n)))
#include "soldier_motion.h"
u32 clip(unsigned set, unsigned number) {
    static u32 entries[3][9], head[3] = {0, 0, 2};
    entries[1][0] = number << 16;
    RP(TABLES + set * 0x14d8, 4) = (u8 *)head, RP(TABLES + set * 0x14d8, 8) = (u8 *)entries;
    for (u32 at = CLIPS; at < TABLES_END; at += 4)
        if (at < TABLES + set * 0x14d8 || at >= TABLES + set * 0x14d8 + 16)
            RWORD(at, 0) = at;
    return pe_clip_of(set, pe_entry_of(set, 1));
}
int has(unsigned set, unsigned motion) { return pe_entry_of(set, motion) != NULL; }
''')
    assert lib.clip(126, 5) == 0x8F30D8 + 4 * (126 * 0x536 + 5)
    assert lib.clip(126, 0xFFFF) == 0
    assert [lib.has(126, motion) for motion in range(4)] == [1, 1, 0, 0], "a motion past the end of a set was read"


@pytest.fixture(scope="module")
def stage_checks(c_library):
    """checked(script, placements, count): the squads that the finer checks of a stage script name. Squad n leads army
    n - 2, whose second squad is n + 100. kept_in(record, at, to): where a squad that is drawn at at may go."""
    lib = c_library("stage_checks", r'''
#include <stdint.h>
#include <string.h>
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned u32;
#define SQUADS 388
static u8 squads[SQUADS * 0x88];
#define SQUAD(i) (squads + (i) * 0x88)
#define RWORD(x, n) (*(u32 *)((u8 *)(x) + (n)))
static __attribute__((noinline)) u8 *pointer(uintptr_t at, unsigned n) {
    unsigned of = (unsigned)(at - 0x7dacf0) / 0x6c;
    return n == 0 ? SQUAD(of + 2) : n == 4 ? SQUAD(of + 102) : (u8 *)1;
}
#define RP(x, n) pointer((uintptr_t)(x), n)
#include "soldier_checks.h"
int checked(const u8 *script, const u8 *places, unsigned count, int *out) {
    int n = 0;
    for (unsigned i = 0; i < SQUADS; i++)
        RWORD(SQUAD(i), 0x10) = i >= 2 && i < 50 ? i - 2 : 0x70;
    read_checks(script, places, count);
    for (unsigned i = 1; i < SQUADS; i++)
        if (checked_squads[i])
            out[n++] = i;
    return n;
}
void kept_in(const float *record, const float *at, float *to) { keep_in_checks(record, at, to); }
void in_game(void) { update_checks(); }
''')

    def checked(conditions, commands=(), places=((0x184,) * 8)):
        body = b"".join(struct.pack("<BB8H", op, 0, *words) for op, *words in conditions)
        body += b"".join(struct.pack("<8H", *words) for words in commands)
        script = struct.pack("<4I4xBB", 1, 0, 0, 16, len(conditions), len(commands)) + body
        rows = b"".join(bytes(0x18) + struct.pack("<H6x", squad) for squad in places)
        out = (ctypes.c_int * 388)()
        return set(out[:lib.checked(script, rows, len(places), out)])

    def kept_in(record, at, to):
        to = (ctypes.c_float * 2)(*to)
        lib.kept_in((ctypes.c_float * 2)(*record), (ctypes.c_float * 2)(*at), to)
        return tuple(to)
    return checked, kept_in


def test_a_squad_that_a_fine_check_names_is_known(stage_checks):
    """Bug: a squad whose exact place the stage script reads is drawn elsewhere, comes to life there and sets off an event:
    the check is read a word off, a placement's own squad is not looked up, or an army's other squads are left out."""
    checked, _ = stage_checks
    area = (1, 1, 1, 9, 9, 1, 0)
    assert checked([(20, 1, 2, *area[1:]), (22, 0, 3, 1, 1, 9, 1, 0, 0)]) == set()
    assert checked([(20, 1, 2, *area[1:]), (24, 3, 4, 25, 1, 1, 0, 0, 0)]) == {3, 4}
    assert checked([(23, 1, 5, *area[1:])]) == {5}
    assert checked([(23, 0, 5, *area[1:])]) == {5, 105}
    assert checked([(24, 3, 7, 25, 1, 1, 0, 0, 0)], places=(0x184,) * 3 + (200,) + (0x184,) * 4) == {200}


def test_a_drawn_squad_stays_where_no_area_check_tells_it_from_its_record(stage_checks):
    """Bug: a squad that is drawn towards its foe crosses the edge of an area, and comes to life on the far side."""
    checked, kept_in = stage_checks
    checked([], [(31, 12, 11, 13, 14, 0, 0, 0)])
    assert kept_in((14000, 7000), (14900, 7000), (15200, 7100)) == (14999, 7100)
    assert kept_in((14000, 7000), (10010, 5010), (9990, 4990)) == (10001, 5001)
    assert kept_in((11000, 12000), (11995, 12000), (12005, 12000)) == (11995, 12000)
    assert kept_in((13000, 12000), (13500, 12000), (13510, 12000)) == (13510, 12000)
    assert kept_in((13000, 12000), (11990, 12000), (11980, 12000)) == (11990, 12000)
