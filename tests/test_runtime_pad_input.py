"""SDL positions must reach the same buttons and axes as existing Key Config files."""
import ctypes

import pytest


@pytest.fixture(scope="module")
def pad(c_library):
    lib = c_library("pad_input", r'''
#include "pad_input.h"
int button(unsigned family, unsigned code) { return pad_button(family, code); }
void axes(int *out, unsigned family, const int *in, unsigned hat) { pad_axes(out, family, in, hat); }
''')
    lib.axes.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.POINTER(ctypes.c_int), ctypes.c_uint]
    return lib


def test_faces_menu_sticks_and_shoulders_keep_the_saved_button_numbers(pad):
    assert [[pad.button(f, i) for i in range(11)] for f in (1, 2, 3)] == [
        [0, 1, 2, 3, 6, 10, 7, 8, 9, 4, 5],
        [1, 2, 0, 3, 8, 12, 9, 10, 11, 4, 5],
        [0, 1, 2, 3, 6, 10, 7, 8, 9, 4, 5],
    ]
    assert [pad.button(0, i) for i in (11, 127, 128)] == [11, 127, -1]
    assert [pad.button(2, i) for i in (11, 12, 13, 14, 20)] == [-1, -1, -1, -1, 13]


def test_camera_triggers_and_diagonal_hat_do_not_overwrite_one_another(pad):
    axes = ctypes.c_int * 6
    out = axes()
    for family in (1, 3):
        pad.axes(out, family, axes(0, 0, -32768, 32767, 0, 32767), 3)
        assert out[:5] == [255, -255, -255, -255, 255]
        pad.axes(out, family, axes(0, 0, 0, 0, 32767, 0), 0)
        assert out[2] == 255
    pad.axes(out, 2, axes(-32768, 0, 32767, -32768, 0, 32767), 0)
    assert out[:] == [-255, 0, 255, -255, 255, -255]
