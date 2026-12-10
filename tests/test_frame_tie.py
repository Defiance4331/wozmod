"""tools/frame_tie.py (the census of instructions that can change lasting state), the oracle's verdict rule and the
reading pass's ledger writes (tools/frame_tie_read.py)."""

from __future__ import annotations

import os
import struct
from pathlib import Path

import pytest

import frame_tie
import frame_tie_oracle
import frame_tie_read
from synthetic import pe_image
from wozmod.runtime.true_rate import Site

CODE = {  # VA: bytes, the program below
    0x401000: "e8fb000000 c3",                  # the scene loop: call f1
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
LAYOUT = frame_tie.Roots(loop=(0x401000, 0x401006))


def blank() -> bytearray:
    """A .text of int3 at 0x401000 and a .data of zeros at 0x402000."""
    image = pe_image(0x1600, (b".text", 0x1000, 0x1000, 0x1000, 0x400), (b".data", 0x200, 0x2000, 0x200, 0x1400))
    image[0x400:0x1400] = b"\xcc" * 0x1000
    return image


def put(image: bytearray, code: dict[int, str]) -> None:
    for va, hexes in code.items():
        raw = bytes.fromhex(hexes.replace(" ", ""))
        image[0x400 + va - 0x401000:0x400 + va - 0x401000 + len(raw)] = raw


def program() -> tuple[frame_tie.Image, frame_tie.Dump]:
    image = blank()
    put(image, CODE)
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


def test_a_row_that_names_no_open_candidate_is_stale(tmp_path):
    """Bug: a reachability rule calls unreachable an instruction the oracle saw run, and its measured row is left
    behind unread (the scene change's record copy 0x40165A ran in an event, outside the per-pass body), or a
    function's row outlives its last open candidate."""
    image, dump = program()
    result = frame_tie.census(image, dump, SITES, LAYOUT)
    ledger = tmp_path / "verdicts.tsv"
    ledger.write_text("key\tverdict\tevidence\tnote\n0x401400\tper-tick\t\t\nfn:0x401400\tunexercised\t\t\n"
                      "0x401300\tper-tick\t\t\nfn:0x401100\tunexercised\t\t\n", encoding="utf-8")
    assert frame_tie.stale(result.candidates, frame_tie.read_ledger(ledger)) == ["0x401400", "fn:0x401400"]


def test_an_exception_handler_counts_only_when_the_function_that_registers_it_is_reached():
    """Bugs: every code address an exception table holds is taken as an indirect-call target, so the handlers of code
    that never runs in a battle read reachable (the CRT startup's scope tables led to WinMain and every scene's
    setup); or a handler is never released, so the handlers of a function the battle runs read no-pass. Covers an
    SEH scope table (_except_handler4's, pushed by its function) and a C++ FuncInfo (read by a stub the function
    pushes)."""
    image = blank()
    put(image, {
        0x401000: "e8fb000000 ff11 c3",       # the scene loop: call 0x401100 (A); call dword ptr [ecx]; ret
        0x401100: "6800204000 6800164000 c3",  # A: push scope table 1; push stub 1 (its frame's handlers); ret
        0x401200: "6820204000 6880164000 c3",  # B, nothing reaches it: push scope table 2; push stub 2; ret
        0x401300: "a300304000 c3",             # scope table 1's handler: mov [0x403000], eax
        0x401340: "a304304000 c3",             # scope table 2's handler
        0x401380: "a308304000 c3",             # FuncInfo 1's unwind action
        0x4013c0: "a30c304000 c3",             # FuncInfo 2's unwind action
        0x401600: "b840204000 e9f6000000",     # stub 1: mov eax, FuncInfo 1; jmp 0x401700 (the frame handler)
        0x401680: "8b542408 b860204000 e972000000",  # stub 2, a cookie check first: mov edx, [esp+8]; mov eax,
                                                      # FuncInfo 2; jmp 0x401700
        0x401700: "c3",
    })
    dword = lambda va, *v: struct.pack_into(f"<{len(v)}I", image, 0x1400 + va - 0x402000, *v)  # noqa: E731
    dword(0x402000, 0xFFFFFFFE, 0, 0xFFFFFFE0, 0, 0xFFFFFFFE, 0, 0x401300)  # scope table: header, one entry
    dword(0x402020, 0xFFFFFFFE, 0, 0xFFFFFFE0, 0, 0xFFFFFFFE, 0, 0x401340)
    dword(0x402040, 0x19930522, 1, 0x402080, 0, 0, 0, 0, 0, 0)              # FuncInfo: one state, its unwind map
    dword(0x402060, 0x19930522, 1, 0x402090, 0, 0, 0, 0, 0)
    dword(0x402080, 0xFFFFFFFF, 0x401380)                                    # unwind map: to state -1, action
    dword(0x402090, 0xFFFFFFFF, 0x4013C0)
    entries = (0x401000, 0x401100, 0x401200, 0x401300, 0x401340, 0x401380, 0x4013C0, 0x401600, 0x401680, 0x401700)
    dump = frame_tie.parse_dump("".join(f"F {va:x}\nB {va:x} {va:x}\n" for va in entries))
    result = frame_tie.census(frame_tie.Image.load(bytes(image)), dump, [], LAYOUT)
    assert {c.va: c.klass for c in result.candidates} == {
        0x401300: "open", 0x401340: "no-pass", 0x401380: "open", 0x4013C0: "no-pass"}


def test_a_static_constructor_only_the_startup_initialiser_table_holds_is_no_call_target(monkeypatch):
    """Bugs: the C++ initialiser table's dwords count as code pointers, so every static constructor (1,800 in the
    stock exe, run once at startup) reads reachable from the battle's first indirect call; or the table is dropped
    even though code other than _cinit reads it."""
    image = blank()
    put(image, {0x401000: "ff11 c3",                 # the scene loop: call dword ptr [ecx]; ret
                0x401100: "a300304000 c3",           # a static constructor: mov [0x403000], eax
                0x401200: "a304304000 c3",           # a method a vtable holds: mov [0x403004], eax
                0x401300: "be00204000 c3"})          # _cinit: mov esi, 0x402000 (the table); ret
    struct.pack_into("<III", image, 0x1400, 0x401100, 0, 0x401200)  # 0x402000: the table, its end, a vtable
    monkeypatch.setattr(frame_tie, "CINIT", 0x401300)
    monkeypatch.setattr(frame_tie, "STARTUP_TABLES", ((0x402000, 0x402004),))
    dump = frame_tie.parse_dump("".join(f"F {va:x}\nB {va:x} {va + 5:x}\n" for va in (0x401000, 0x401100, 0x401200,
                                                                                       0x401300)))
    result = frame_tie.census(frame_tie.Image.load(bytes(image)), dump, [], LAYOUT)
    assert {c.va: c.klass for c in result.candidates} == {0x401100: "no-pass", 0x401200: "open"}
    put(image, {0x401000: "ff11 a100204000 c3"})      # the scene loop reads the table too: mov eax, [0x402000]
    with pytest.raises(ValueError, match="outside _cinit"):
        frame_tie.census(frame_tie.Image.load(bytes(image)), dump, [], LAYOUT)


def test_the_entry_point_the_pe_header_names_is_no_call_target():
    """Bug: Ghidra's reference from the header's entry point counts as a code pointer, so the CRT startup (and from
    it WinMain and every scene's setup) reads reachable from the battle's first indirect call."""
    image = blank()
    put(image, {0x401000: "ff11 c3",            # the scene loop: call dword ptr [ecx]; ret
                0x401100: "a300304000 c3"})     # the entry point: mov [0x403000], eax
    dump = frame_tie.parse_dump("F 401000\nB 401000 401002\nF 401100\nB 401100 401105\nT 401100 400118\n")
    result = frame_tie.census(frame_tie.Image.load(bytes(image)), dump, [], LAYOUT)
    assert {c.va: c.klass for c in result.candidates} == {0x401100: "no-pass"}

def test_a_reading_covers_every_candidate_and_lands_only_on_rows_still_to_judge(tmp_path, monkeypatch):
    """Bugs: a reader's fn: row overrides the VA row beside it, or a candidate the reader skipped passes unnoticed; a
    reading verdict overwrites a row the oracle settled (stock-paced), or drops the oracle's measurement; a reading
    of part of a function's fn: row relabels the candidates it left out, or a whole one splits the row needlessly."""
    manifest = [["b001", "0x401100", "0x401100", "real"], ["b001", "0x401100", "0x401105", "real"],
                ["b001", "0x401300", "0x401300", "real"]]
    rows = [["0x401105", "frame-tied", "gameplay", "counts +1 a call", "0x401105"],
            ["fn:0x401100", "recomputed", "none", "a copy", "line 3"]]
    got, bad = frame_tie_read.resolve("b001", rows, manifest)
    assert {va: r[1] for va, r in got.items()} == {"0x401100": "recomputed", "0x401105": "frame-tied"}
    assert bad == ["b001: no verdict for 0x401300"]

    cand = lambda va, fn: frame_tie.Candidate(va, fn, True, "open", False, "", (0, 0, 0, 0, 0))  # noqa: E731
    candidates = [cand(0x401105, 0x401100), cand(0x401300, 0x401300), cand(0x401500, 0x401500),
                  cand(0x401505, 0x401500), cand(0x401600, 0x401600), cand(0x401605, 0x401600)]
    ledger = tmp_path / "verdicts.tsv"
    ledger.write_text("key\tverdict\tevidence\tnote\n0x401105\tper-tick\t60: 9/9\t\n0x401300\tstock-paced\t60: 9/9\t\n"
                      "fn:0x401500\tunexercised\t2 candidates never ran\t\n"
                      "fn:0x401600\tunexercised\t2 candidates never ran\t\n", encoding="utf-8")
    monkeypatch.setattr(frame_tie, "LEDGER", ledger)
    frame_tie_read.write_ledger({"0x401105": ("frame-tied", "counts +1 a call [0x401105]"),
                                 "0x401500": ("per-event", "on a press [line 2]"),
                                 "0x401600": ("recomputed", "a copy [line 3]"),
                                 "0x401605": ("recomputed", "a copy [line 3]")}, candidates)
    assert list(frame_tie.read_ledger(ledger).values()) == [
        frame_tie.Row("0x401105", "frame-tied", "60: 9/9", "counts +1 a call [0x401105]"),
        frame_tie.Row("0x401300", "stock-paced", "60: 9/9", ""),
        frame_tie.Row("0x401500", "per-event", "never ran", "on a press [line 2]"),
        frame_tie.Row("fn:0x401500", "unexercised", "1 candidates never ran", ""),
        frame_tie.Row("fn:0x401600", "recomputed", "2 candidates never ran", "a copy [line 3]")]
    with pytest.raises(ValueError, match="not a per-tick or unexercised row"):
        frame_tie_read.write_ledger({"0x401300": ("recomputed", "a copy [line 3]")}, candidates)


def test_the_oracle_keeps_a_reading_of_code_no_record_ran():
    """Bug: rewriting the ledger from the records turns a reading verdict on code that still never ran back into
    unexercised, or drops a function's fn: reading, so every static reading is lost on the next oracle run."""
    cand = lambda va, fn: frame_tie.Candidate(va, fn, True, "open", False, "", (0, 0, 0, 0, 0))  # noqa: E731
    opened = [cand(0x401100, 0x401100), cand(0x401105, 0x401100), cand(0x401200, 0x401200), cand(0x401300, 0x401300)]
    rows = {"fn:0x401100": frame_tie.Row("fn:0x401100", "per-event", "2 candidates never ran", "on a press [l 2]"),
            "0x401200": frame_tie.Row("0x401200", "recomputed", "never ran", "a copy [l 3]"),
            "fn:0x401300": frame_tie.Row("fn:0x401300", "unexercised", "1 candidates never ran", "")}
    lines, _ = frame_tie_oracle.ledger(opened, {}, rows)
    assert lines[3:] == ["fn:0x401100\tper-event\t2 candidates never ran\ton a press [l 2]",
                         "0x401200\trecomputed\tnot armed\ta copy [l 3]",
                         "fn:0x401300\tunexercised\t1 candidates never ran\t"]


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


def test_the_oracle_skip_range_includes_both_ends():
    """Bug: --skip LO-HI went to the runtime's half-open range as it was, so the site at HI kept its fix while it was
    being measured unfixed (0x423897-0x518530 left 0x518530 fixed)."""
    assert frame_tie_oracle.skip_range("0x423897-0x518530") == (0x423897, 0x518531)
    assert frame_tie_oracle.skip_range("0x4433C6") == (0x4433C6, 0x4433C7)
    with pytest.raises(SystemExit):
        frame_tie_oracle.skip_range("0x518530-0x423897")


@pytest.mark.skipif(os.environ.get("WOZMOD_FRAME_TIE") != "1", reason="set WOZMOD_FRAME_TIE=1: decodes all of .text")
@pytest.mark.skipif(not (os.environ.get("WOZMOD_GAME") and os.environ.get("WOZMOD_GHIDRA")),
                    reason="set WOZMOD_GAME and WOZMOD_GHIDRA (census.txt from tools/ghidra/DumpCensus.java)")
def test_every_open_candidate_in_the_stock_exe_has_a_verdict():
    """Bugs: a catalogue site is removed or narrowed, or the census rules change, and the candidates it covered are
    left with no verdict, so a frame-tied write ships unjudged (issue 20 and the Musou drain were two such); or a
    reachability rule calls unreachable an instruction the oracle saw run, and its row goes stale."""
    if not (Path(os.environ["WOZMOD_GHIDRA"]) / frame_tie.DUMP).exists():
        pytest.skip(f"no {frame_tie.DUMP} in WOZMOD_GHIDRA")
    result = frame_tie.load_census()
    rows = frame_tie.read_ledger()
    gone, old = frame_tie.missing(result.candidates, rows), frame_tie.stale(result.candidates, rows)
    assert not gone, f"{len(gone)} open candidates without a verdict, first {[hex(c.va) for c in gone[:10]]}"
    assert not old, f"{len(old)} rows name no open candidate, first {old[:10]}"


def test_a_switch_table_whose_unused_first_entry_is_no_address_still_reaches_its_cases():
    """Bug: the table reader stops at entry 0, which MSVC's memcpy leaves to the bytes before it (the index, masked
    with and eax, 3, is never 0 there), so every case reads unreachable (no-pass); memcpy's body did in the stock exe."""
    image = blank()
    code = {0x401000: "e8fb000000 c3",                    # the scene loop: call 0x401100
            0x401100: "83e003 ff248510114000",            # and eax, 3; jmp [eax*4 + 0x401110]
            0x401110: "cccccccc 00124000 00124000 00124000",  # the table: entry 0 no address
            0x401200: "a300304000 c3"}                    # a case: mov [0x403000], eax
    put(image, code)
    dump = frame_tie.parse_dump("F 401000\nB 401000 401005\nF 401100\nB 401100 401109\nF 401200\nB 401200 401205\n")
    result = frame_tie.census(frame_tie.Image.load(bytes(image)), dump, [], LAYOUT)
    assert {c.va: c.klass for c in result.candidates} == {0x401200: "open"}
