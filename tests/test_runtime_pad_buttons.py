"""Reconcile SDL button events with the state sampled at the game read."""

from __future__ import annotations

import ctypes

import pytest

Floats = ctypes.c_float * 4
Edges = ctypes.c_ubyte * 4


@pytest.fixture(scope="module")
def sync(c_library):
    lib = c_library("pad_buttons", r'''
#include "pad_buttons.h"
unsigned sync(float *held, float *press, float *release, const float *was,
              const unsigned char *state, unsigned char *edges)
{
    return pad_buttons_sync(held, press, release, was, state, edges, 4);
}
''')
    lib.sync.argtypes = [ctypes.POINTER(ctypes.c_float)] * 4 + [ctypes.c_char_p, Edges]
    lib.sync.restype = ctypes.c_uint
    return lib.sync


def test_held_follows_the_pad_state_and_keeps_the_events_edges(sync) -> None:
    """Bugs: a release or a press that was lost is not made up, a button held across reads fires again, a complete tap
    is dropped, or the tap takes prompt ownership or fires again on the next read."""
    was = Floats(1, 0, 1, 0)
    state = bytes([0, 128, 128, 0])
    edges = Edges(0, 0, 0, 3)
    held, press, release = Floats(), Floats(), Floats()
    assert sync(held, press, release, was, state, edges) == 0x103
    assert held[:] == [0, 1, 1, 0]
    assert press[:] == [0, 1, 0, 1]
    assert release[:] == [1, 0, 0, 1]

    assert sync(held, press, release, Floats(*held), state, edges) == 0x102
    assert press[:] == release[:] == [0] * 4


def test_each_edge_survives_a_matching_previous_and_current_state(sync) -> None:
    press, release = Floats(), Floats()
    sync(Floats(), press, release, Floats(1, 0), bytes([128, 0, 0, 0]), Edges(1, 2))
    assert press[:] == [1, 0, 0, 0]
    assert release[:] == [0, 1, 0, 0]
