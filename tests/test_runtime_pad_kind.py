"""Controller classification at the SDL boundary."""


def test_only_paths_with_the_xinput_mark_are_xbox_pads_in_either_case(c_library):
    """The old path test covered Xbox 360, One, third-party XInput, Sony and Switch.
    SDL resolves both spellings of IG_ before we see the device. Its reported layout
    determines the prompts, even for a controller presented through Steam Input.
    """
    lib = c_library("pad_kind", r'''
#include "pad_input.h"
int family(int mapped, int type, int south) { return pad_family(mapped, type, south); }
''')
    assert [lib.family(1, kind, 1) for kind in (2, 3, 1)] == [1, 1, 1]
    assert [lib.family(1, kind, 0) for kind in (4, 5, 6)] == [2, 2, 2]
    assert [lib.family(1, kind, 0) for kind in (7, 8, 9, 10)] == [3, 3, 3, 3]
    assert [lib.family(1, 1, south) for south in (5, 2)] == [2, 3]
    assert lib.family(0, 0, 0) == 0
