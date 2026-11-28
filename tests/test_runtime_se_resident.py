"""Boot-loaded shout banks follow the voice language at each battle's sound setup (runtime/se_resident.h, issue 27)."""

from __future__ import annotations

import ctypes
import itertools

import pytest

BANKS, RECORD_WORDS, NO_SLOT = 0x7E, 13, 0xF
HAS = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_uint)
LOAD = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)


@pytest.fixture(scope="module")
def resident(c_library):
    lib = c_library("se_resident", r'''
#include <string.h>
#include "se_resident.h"
static struct se_held h;
void reset(void) { memset(&h, 0, sizeof h); }
void loaded(unsigned int bank, int english) { se_held_note(&h, bank, english); }
unsigned int reload(const unsigned int *records, const unsigned int *held, int (*has)(unsigned int), int english,
                    int (*load)(unsigned int, unsigned int, unsigned int))
{
    return se_reload_other_language(&h, records, held, has, english, load);
}
''')
    lib.reload.argtypes = [ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint), HAS, ctypes.c_int, LOAD]
    lib.reload.restype = ctypes.c_uint
    return lib


def test_each_held_bank_with_english_loads_again_only_when_held_in_the_other_language(resident):
    """Every combination of the states a bank can be in at a battle's sound setup, for both voice settings, against
    the one rule: reload exactly the banks the manager holds, that have an English version, in the other language,
    each in its own (channel, slot). Red for a bank left in the old language (the issue), a bank the manager does not
    hold (a record whose slot is none, out of range, or holding another bank) being loaded, a slot index other than
    channel * 16 + slot, and a bound that drops the last bank, 0x7D."""
    states = list(itertools.product(("held", "no slot", "other bank", "bad channel"), (True, False), (True, False)))
    for english in (True, False):
        resident.reset()
        records = (ctypes.c_uint * (RECORD_WORDS * BANKS))()
        held = (ctypes.c_uint * 256)(*([0xFFFFFFFF] * 256))
        has, expected = set(), set()
        for bank in range(BANKS):
            where, has_english, held_english = states[bank % len(states)]
            if bank == BANKS - 1:  # the last bank reloads under either setting
                where, has_english, held_english = "held", True, not english
            channel, slot = divmod(bank, 15)  # a (channel, slot) of its own
            if where == "no slot":
                slot = NO_SLOT
            if where == "bad channel":
                channel = 0x10
            records[RECORD_WORDS * bank], records[RECORD_WORDS * bank + 1] = channel, slot
            if where != "no slot" and channel <= 0xF:
                held[channel * 16 + slot] = bank if where == "held" else (bank + 1) % BANKS
            if has_english:
                has.add(bank)
            resident.loaded(bank, held_english)
            if where == "held" and has_english and held_english != english:
                expected.add((channel, slot, bank))
        calls = []
        has_cb = HAS(lambda bank: bank in has)
        load_cb = LOAD(lambda channel, slot, bank: calls.append((channel, slot, bank)) or 1)
        count = resident.reload(records, held, has_cb, english, load_cb)
        assert set(calls) == expected and len(calls) == len(expected) == count, (
            f"english={english}: missing {sorted(expected - set(calls))}, extra {sorted(set(calls) - expected)}")
