"""The extra Characters choice leaves the saved stock levels and two-player battles alone."""

import struct

import pytest


@pytest.fixture(scope="module")
def crowd(c_library):
    return c_library("crowd", r'''
#include "crowd.h"
int step(unsigned quality, unsigned level, int all, int left)
{
    return crowd_step(quality, level, all, left, 0);
}
int wrapping_step(unsigned level, int all, int right)
{
    return crowd_step(3, level, all, right, 1);
}
int enabled(unsigned quality, unsigned level, int all, unsigned flags)
{
    return crowd_selected(quality, level, all, flags);
}
int infantry(const unsigned char *actor) { return crowd_infantry(actor); }
unsigned slot_for_hit(unsigned victim) { return hit_slot(victim); }
''')


def test_only_custom_full_can_step_into_all_and_left_returns_to_full(crowd):
    stock, full, all_troops = range(3)
    for quality in range(4):
        for level in range(3):
            if (quality, level) != (3, 0):
                for left in (0, 1):
                    assert crowd.step(quality, level, 0, left) == stock
                    assert crowd.step(quality, level, 1, left) == stock
                assert not crowd.enabled(quality, level, 1, 0)
    assert crowd.step(3, 0, 0, 0) == all_troops
    assert crowd.step(3, 0, 1, 0) == all_troops
    assert crowd.step(3, 0, 1, 1) == full
    assert crowd.step(3, 0, 0, 1) == stock
    assert not crowd.enabled(3, 0, 0, 0)
    assert crowd.enabled(3, 0, 1, 0)
    assert not crowd.enabled(3, 0, 1, 2)


def test_wrapping_row_keeps_both_directions_through_the_extra_level(crowd):
    stock, full, all_troops, wrap_in, wrap_out = range(5)
    assert [crowd.wrapping_step(level, active, 1) for level, active in [(0, 0), (1, 0), (2, 0), (0, 1)]] == [
        stock, stock, wrap_in, full]
    assert [crowd.wrapping_step(level, active, 0) for level, active in [(0, 0), (0, 1), (2, 0), (1, 0)]] == [
        all_troops, wrap_out, stock, stock]


def test_only_active_foot_soldiers_use_the_extra_storage(crowd):
    actor = bytearray(0x2200)
    struct.pack_into("<I", actor, 0xEA0, 103)
    actor[0xEEE] = 2
    actor[0x17E8] = 2
    struct.pack_into("<H", actor, 0xF24, 221)
    assert crowd.infantry(bytes(actor))
    for offset, value in [(0xEA0, 102), (0xEA0, 146), (0xEEE, 1), (0x17E8, 0),
                          (0x17EF, 1), (0x1940, 1), (0x1948, 1), (0xF24, 222)]:
        other = actor.copy()
        other[offset] = value
        assert not crowd.infantry(bytes(other))


def test_hit_set_slots_do_not_collide_across_all_actors(crowd):
    # Bug caught: keying 256-bit hit sets on slot[0x16F] (zero for every
    # Full+ soldier) or wrapping/misindexing sub-characters into bit 0.
    base, stride = 0x9DE420, 0x2200
    slots = [crowd.slot_for_hit(base + i * stride) for i in range(255)]
    assert slots == list(range(255))
    assert crowd.slot_for_hit(0xBE6E20) == 245  # first player sub-character
    for bad in (0, base - stride, base + 1, base + 255 * stride):
        assert crowd.slot_for_hit(bad) == 255
