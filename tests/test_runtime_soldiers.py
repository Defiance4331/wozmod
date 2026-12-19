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
