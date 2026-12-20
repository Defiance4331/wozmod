"""Exercise the formation roster and the GPU row planner without a game or a graphics device."""

import ctypes

import pytest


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
int cell(float position) { return push_coord(position); }
void move_to(float *to) { walk_slide((float[]){0, 0, 0, 1}, to, 2, contact); }
int bar_nameless(const u8 *cast) { return soldier_bar_is_nameless(cast); }
int bar_y(int anchor, unsigned h, int depth) {
    float pos[3] = {0, 0, depth};
    float matrix[16] = {[5] = 2, [11] = 1};
    return soldier_bar_anchor(anchor, h, pos, matrix);
}

unsigned assign(unsigned unit, unsigned squad, unsigned member) {
    bindings[unit] = (struct binding){squad, member, new_identity()};
    return bindings[unit].identity;
}
void retire(unsigned unit) { release_binding(UNIT(unit)); }
unsigned find(unsigned unit, unsigned squad) { return unit_index(UNIT(unit), squad); }
int replan(int previous, int goal, int destination) {
    return invalidated((float[]){7, previous}, (float[]){7, goal}, (float[]){7, destination});
}
void begin(void) { empty_atlas(); pose_count = 0; }
void pose(int model, int set, int entry, float frame, int lines) {
    requests[pose_count++] = (struct pose_request){model, set, 1, lines, units + entry, frame};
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
    lib.pose.argtypes = [ctypes.c_int] * 3 + [ctypes.c_float, ctypes.c_int]
    return lib


def test_recycled_unit_cannot_inherit_a_previous_handover(soldiers):
    first = soldiers.assign(221, 387, 12)
    assert soldiers.find(221, 387) == 12
    assert soldiers.find(221, 131) == 13  # same low byte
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


def test_cache_rollover_reuploads_the_entire_visible_battle(soldiers):
    soldiers.begin()
    population = 388 * 13
    assert soldiers.battle(0) == population
    assert soldiers.battle(0) == 0
    # Half the batch hits old rows before the other half exhausts the texture.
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
    assert soldiers.bar_y(200, height, 500) == 200
    # At depth 5400 the head is 8 layout pixels below the anchor.
    # The lower half of that space belongs to the head and helmet.
    y = soldiers.bar_y(200, height, 5400)
    assert int(y * height / 720) + bottom <= 204 * height / 720
    assert int((y + 1) * height / 720) + bottom > 204 * height / 720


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
