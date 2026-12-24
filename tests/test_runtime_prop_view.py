"""Which props the scenery lists leave out (runtime/prop_view.h)."""

from __future__ import annotations

import ctypes

import pytest


@pytest.fixture(scope="module")
def beyond(c_library):
    lib = c_library("prop_view", r'''
#include "prop_view.h"
/* The planes a box of two corners lies beyond, placed by a half turn about x and a move, in a view 90 degrees wide that
   looks along +z from the origin with its near plane at 10. */
unsigned beyond(const float *corners, const float *move)
{
    static const float view[4][4] = {{1, 0, 0, 0}, {0, 1, 0, 0}, {0, 0, 1, 1}, {0, 0, -10, 0}};
    const float world[4][4] = {{1, 0, 0, 0}, {0, -1, 0, 0}, {0, 0, -1, 0}, {move[0], move[1], move[2], 1}};
    struct planes planes, object;
    struct extent box;
    if (!box_of(corners, 2, 12, &box))
        return ~0u;
    view_planes(view, &planes), object_planes(&planes, world, &object);
    return planes_beyond(&object, &box);
}
''')
    lib.beyond.restype = ctypes.c_uint

    def ask(corners, move):
        return lib.beyond((ctypes.c_float * 6)(*corners), (ctypes.c_float * 3)(*move))
    return ask


LEFT, RIGHT, BOTTOM, TOP, NEAR = 1, 2, 4, 8, 16
CUBE = (-50, -50, -50, 50, 50, 50)


@pytest.mark.parametrize("name, corners, move, planes", [
    ("on the picture", CUBE, (0, 0, 1000), 0),
    ("touches the left edge", CUBE, (-1100, 0, 1000), 0),
    ("just past the left edge", CUBE, (-1103, 0, 1000), LEFT),
    ("just past the right edge", CUBE, (1103, 0, 1000), RIGHT),
    ("just past the bottom", CUBE, (0, -1103, 1000), BOTTOM),
    ("just past the top", CUBE, (0, 1103, 1000), TOP),
    ("just behind the near plane", CUBE, (0, 0, -42), NEAR),
    ("spans the camera", (-50, -50, -2000, 50, 50, 2000), (0, 0, 0), 0),
    ("each corner beyond a different edge", (-3000, -50, -50, 3000, 50, 50), (0, 0, 1000), 0),
    ("reaches down into the picture once turned over", (-50, 0, -50, 50, 900, 50), (0, 1500, 1000), 0),
    ("a corner that is no number", (float("nan"), 0, 0, 1, 1, 1), (9000, 0, 1000), 0xFFFFFFFF),
], ids=lambda v: v if isinstance(v, str) else "")
def test_a_prop_is_left_out_only_when_all_of_it_lies_beyond_one_edge(beyond, name, corners, move, planes):
    """Bug: a flipped sign, a transposed matrix or a corner judged against another plane drops a prop in view."""
    assert beyond(corners, move) == planes
