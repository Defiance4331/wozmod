"""tools/frame_tie.py (the census of instructions that can change lasting state) and the oracle's verdict rule."""

from __future__ import annotations

import os
import struct
from pathlib import Path

import pytest

import frame_tie
import frame_tie_oracle
from synthetic import pe_image
from wozmod.runtime.true_rate import Site

CODE = {  # VA: bytes, the program below
    0x401000: "e8fb000000 c3",                  # the per-pass body: call f1
    0x401100: "a300304000"                      # f1: mov [0x403000], eax
              "d95910"                          # fstp dword ptr [ecx+0x10]
              "c744240401000000"                # mov dword ptr [esp+4], 1
              "830d0430400001"                  # or dword ptr [0x403004], 1
              "31c0 a308304000"                 # xor eax, eax; mov [0x403008], eax
              "e8dd000000"                      # 40111e call f2: a gate site
              "ff050c304000"                    # 401123 inc dword ptr [0x40300c]: a gate site
              "ff11"                            # call dword ptr [ecx]
              "e8d0040000 e8cb050000 c3",       # call f5; call f6; ret
    0x401200: "8305103040000 1c3".replace(" ", ""),  # f2: add dword ptr [0x403010], 1; ret
    0x401300: "a314304000 64890d00000000 c3",  # f3, known only from a pointer: mov [0x403014], eax; mov fs:[0], ecx
    0x401400: "a318304000 c3",                  # f4: a function nothing reaches
    0x401500: "a31c304000 c3",                  # code nothing points to
    0x401540: "eb00 a324304000 c3",             # code a pointer reaches past no function start: jmp; mov [0x403024]
    0x401600: "55 89e5 8945fc 5d c3",           # f5: ebp is its frame: mov [ebp-4], eax
    0x401700: "894504 c3",                      # f6: ebp is a register: mov [ebp+4], eax
}
FUNCTIONS = {0x401000: 0x401005, 0x401100: 0x401135, 0x401200: 0x401207, 0x401400: 0x401405, 0x401600: 0x401607,
             0x401700: 0x401703}  # Ghidra's (f3 and the code at 0x401500 are not)
SITES = [Site(va=0x40111E, stock=bytes.fromhex("e8dd000000"), kind="gate", klass="c", what="", when="once",
              code="{call:0x401200}"),
         Site(va=0x401123, stock=bytes.fromhex("ff050c304000"), kind="gate", klass="c", what="")]
LAYOUT = frame_tie.Roots(body=(0x401000, 0x401006), scene_table=0, scene_count=0, copy=(0, 0),
                         main_loop=frozenset())


def program() -> tuple[frame_tie.Image, frame_tie.Dump]:
    image = pe_image(0x1600, (b".text", 0x1000, 0x1000, 0x1000, 0x400), (b".data", 0x200, 0x2000, 0x200, 0x1400))
    image[0x400:0x1400] = b"\xcc" * 0x1000
    for va, code in CODE.items():
        raw = bytes.fromhex(code.replace(" ", ""))
        image[0x400 + va - 0x401000:0x400 + va - 0x401000 + len(raw)] = raw
    struct.pack_into("<II", image, 0x1400, 0x401300, 0x401542)  # 0x402000: pointers to f3 and into 0x401540
    dump = "".join(f"F {lo:x}\nB {lo:x} {hi:x}\n" for lo, hi in FUNCTIONS.items())
    return frame_tie.Image.load(bytes(image)), frame_tie.parse_dump(dump)


def test_each_write_gets_its_class_and_no_stack_write_is_a_candidate():
    """Bugs: an x87 store is missed (capstone 5 marks fstp's operand read only); [ebp+x] counts as the stack in a
    function that uses ebp as a register, or not in one whose frame it is; the gate's call is not cut, so its callee
    reads open; code known only from a data pointer is never decoded; code nothing points to counts as reachable, or
    code the sweep decoded that a pointer lands in counts as unreachable; an fs: write or a constant stored through a
    register reads open."""
    image, dump = program()
    result = frame_tie.census(image, dump, SITES, LAYOUT)
    assert {c.va: c.klass for c in result.candidates} == {
        0x401100: "open", 0x401105: "open", 0x401110: "idempotent", 0x401119: "constant", 0x401123: "covered",
        0x401200: "gated", 0x401300: "open", 0x401305: "thread-block", 0x401400: "no-pass", 0x401500: "no-way-in",
        0x401542: "open", 0x401700: "open"}


def test_a_verdict_applies_by_va_or_function_and_only_open_candidates_need_one(tmp_path):
    """Bugs: a fn: row does not cover its function's candidates, or covers another's; a candidate of a mechanical
    class is asked for a verdict."""
    image, dump = program()
    result = frame_tie.census(image, dump, SITES, LAYOUT)
    ledger = tmp_path / "verdicts.tsv"
    ledger.write_text("key\tverdict\tevidence\tnote\n0x401300\tper-tick\t\t\nfn:0x401100\tstock-paced\t\t\n", encoding="utf-8")
    gone = frame_tie.missing(result.candidates, frame_tie.read_ledger(ledger))
    assert [c.va for c in gone] == [0x401542, 0x401700]


def test_the_oracle_calls_stock_paced_only_what_runs_no_more_often_a_period_at_the_high_rate():
    """Bugs: the ratio is inverted, or taken over windows (ticks) instead of 60 Hz periods, so a site gated once a
    period reads per tick at 240; a few runs settle a site as stock-paced; a site writing only the stack is kept."""
    site = lambda h60, p60, h_hi, p_hi, stack=0, heap=1: {  # noqa: E731
        "h60": h60, "p60": p60, "h_hi": h_hi, "p_hi": p_hi, "stack": stack, "heap": heap, "ran": 1, "labels": {"x"}}
    cases = {
        "every tick": (site(600, 600, 2400, 600), "per-tick"),
        "once a period": (site(600, 600, 600, 600), "stock-paced"),
        "half the ticks at 60, every tick at 240": (site(300, 600, 2400, 600), "per-tick"),
        "rare and too few to tell": (site(2, 600, 3, 600), "per-tick"),
        "rare but settled": (site(200, 6000, 210, 6000), "stock-paced"),
        "stack only": (site(600, 600, 2400, 600, stack=9, heap=0), "stack-only"),
        "never ran": ({**site(0, 600, 0, 600), "ran": 0}, "unexercised"),
    }
    got = {name: frame_tie_oracle.classify(t)[0] for name, (t, _) in cases.items()}
    assert got == {name: want for name, (_, want) in cases.items()}


@pytest.mark.skipif(os.environ.get("WOZMOD_FRAME_TIE") != "1", reason="WOZMOD_FRAME_TIE=1: decodes all of .text")
@pytest.mark.skipif(not (os.environ.get("WOZMOD_GAME") and os.environ.get("WOZMOD_GHIDRA")),
                    reason="needs WOZMOD_GAME and WOZMOD_GHIDRA (census.txt from tools/ghidra/DumpCensus.java)")
def test_every_open_candidate_in_the_stock_exe_has_a_verdict():
    """Bug: a catalogue site is removed or narrowed, or the census rules change, and the candidates it covered are
    left with no verdict, so a frame-tied write ships unjudged (issue 20 and the Musou drain were two such)."""
    if not (Path(os.environ["WOZMOD_GHIDRA"]) / frame_tie.DUMP).exists():
        pytest.skip(f"no {frame_tie.DUMP} in WOZMOD_GHIDRA")
    result = frame_tie.load_census()
    gone = frame_tie.missing(result.candidates, frame_tie.read_ledger())
    assert not gone, f"{len(gone)} open candidates without a verdict, first {[hex(c.va) for c in gone[:10]]}"


def test_a_switch_table_whose_unused_first_entry_is_no_address_still_reaches_its_cases():
    """Bug: the table reader stops at entry 0, which MSVC's memcpy leaves to the bytes before it (the index, masked
    with and eax, 3, is never 0 there), so every case reads unreachable (no-pass); memcpy's body did in the stock exe."""
    image = pe_image(0x1600, (b".text", 0x1000, 0x1000, 0x1000, 0x400), (b".data", 0x200, 0x2000, 0x200, 0x1400))
    image[0x400:0x1400] = b"\xcc" * 0x1000
    code = {0x401000: "e8fb000000 c3",                    # the per-pass body: call 0x401100
            0x401100: "83e003 ff248510114000",            # and eax, 3; jmp [eax*4 + 0x401110]
            0x401110: "cccccccc 00124000 00124000 00124000",  # the table: entry 0 no address
            0x401200: "a300304000 c3"}                    # a case: mov [0x403000], eax
    for va, hexes in code.items():
        raw = bytes.fromhex(hexes.replace(" ", ""))
        image[0x400 + va - 0x401000:0x400 + va - 0x401000 + len(raw)] = raw
    dump = frame_tie.parse_dump("F 401000\nB 401000 401005\nF 401100\nB 401100 401109\nF 401200\nB 401200 401205\n")
    result = frame_tie.census(frame_tie.Image.load(bytes(image)), dump, [], LAYOUT)
    assert {c.va: c.klass for c in result.candidates} == {0x401200: "open"}
