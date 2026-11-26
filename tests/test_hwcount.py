"""tools/hwcount.py: the parts that need no game (arguments, the perf attribute, sample records, window math)."""

from __future__ import annotations

import collections
import struct

import pytest

import hwcount
from hwcount import Expr, Target, Window


def test_targets_and_expressions_parse():
    assert hwcount.parse_target("0x412280") == Target(0x412280)
    assert hwcount.parse_target("64fcfb=[esp+0x9c]") == Target(0x64FCFB, Expr("esp", 0x9C))
    assert hwcount.parse_target("0x64fcfb=ESI") == Target(0x64FCFB, Expr("esi"))
    assert hwcount.parse_target("0x401000=[ebx-8]") == Target(0x401000, Expr("ebx", -8))
    assert hwcount.parse_target("0x401000=[ecx]") == Target(0x401000, Expr("ecx", 0))
    assert str(hwcount.parse_target("0x401000=[ebx-8]")) == "0x401000=[ebx-0x8]"
    assert str(hwcount.parse_target("0x401000=[esp]")) == "0x401000=[esp]"
    for bad in ("main", "0x0", "0x100000000", "0x401000=rax", "0x401000=[esp*2]", "0x401000=[foo+1]"):
        with pytest.raises(ValueError):
            hwcount.parse_target(bad)


def test_rates_parse():
    assert hwcount.parse_rates(None) == [None]
    assert hwcount.parse_rates("60,240") == [60, 240]
    with pytest.raises(ValueError):
        hwcount.parse_rates("30")


def test_only_a_positive_esp_offset_reads_the_copied_stack_in_whole_words():
    assert Expr("esp", 0x9C).stack_bytes() == 0xA0
    assert Expr("esp", 0).stack_bytes() == 8
    assert Expr("esp", 4).stack_bytes() == 8
    assert Expr("esp", 5).stack_bytes() == 16
    assert Expr("esp", -4).stack_bytes() == 0
    assert Expr("esp").stack_bytes() == 0
    assert Expr("ebx", 8).stack_bytes() == 0


def test_values_come_from_the_register_the_stack_or_memory():
    regs = {"esp": 0x1000, "ebx": 0x2000}
    stack = struct.pack("<4I", 1, 2, 3, 4)
    memory = {0x2008: 0xABCD}

    def read(at):
        if at not in memory:
            raise OSError
        return memory[at]

    assert Expr("ebx").value(regs, stack, read) == 0x2000
    assert Expr("esp", 8).value(regs, stack, read) == 3
    assert Expr("esp", 16).value(regs, stack, read) is None  # past the copied stack
    assert Expr("ebx", 8).value(regs, stack, read) == 0xABCD
    assert Expr("ebx", 12).value(regs, stack, read) is None


def test_the_perf_attribute_holds_the_breakpoint_and_the_sample_layout():
    count = hwcount.perf_attr(Target(0x412280))
    typ, size, _, period, sample_type = struct.unpack_from("<IIQQQ", count, 0)
    assert (typ, size, period, sample_type) == (5, 128, 0, 0)
    assert struct.unpack_from("<I", count, 52)[0] == hwcount.HW_BREAKPOINT_X
    assert struct.unpack_from("<QQ", count, 56) == (0x412280, 8)
    sample = hwcount.perf_attr(Target(0x64FCFB, Expr("esp", 0x9C)))
    _, _, _, period, sample_type = struct.unpack_from("<IIQQQ", sample, 0)
    assert period == 1 and sample_type == hwcount.SAMPLE_REGS_USER | hwcount.SAMPLE_STACK_USER
    assert struct.unpack_from("<QI", sample, 80) == (1 << hwcount.REGS["esp"], 0xA0)
    no_stack = hwcount.perf_attr(Target(0x64FCFB, Expr("esi")))
    assert struct.unpack_from("<Q", no_stack, 24)[0] == hwcount.SAMPLE_REGS_USER
    assert struct.unpack_from("<QI", no_stack, 80) == (1 << 4 | 1 << 7, 0)


def sample_record(regs: list[int], stack: bytes | None) -> bytes:
    body = struct.pack("<Q", 2) + b"".join(struct.pack("<Q", r) for r in regs)  # abi 32
    if stack is not None:
        body += struct.pack("<Q", len(stack)) + stack + struct.pack("<Q", len(stack) - 8)
    return struct.pack("<IHH", hwcount.RECORD_SAMPLE, 0, 8 + len(body)) + body


def test_sample_records_parse():
    stack = struct.pack("<4I", 1, 2, 3, 4)
    lost = struct.pack("<IHHQQ", hwcount.RECORD_LOST, 0, 24, 7, 5)
    data = sample_record([0xFFFF_FFFF_0000_0010, 0x1000], stack) + lost + struct.pack("<IHH", 3, 0, 8)
    got = list(hwcount.parse_records(data, ["esi", "esp"], True))
    assert got == [({"esi": 0x10, "esp": 0x1000}, stack[:8]), ("lost", 5)]
    assert list(hwcount.parse_records(sample_record([5, 6], None), ["esi", "esp"], False)) == [
        ({"esi": 5, "esp": 6}, b"")]


def clock(applied, presents, ticks, periods):
    return {"t": 0, "applied": applied, "presents": presents, "ticks": ticks, "periods": periods}


def test_a_window_at_60_counts_its_presents_as_ticks_and_periods():
    t = Target(0x412280)
    w = Window(2.0, {t: 240}, clock(60, 100, 7, 9), clock(60, 220, 7, 9))
    s = w.summary()
    assert (s["rate"], s["presents_per_s"], s["ticks_per_s"], s["periods_per_s"]) == (60, 60, 60, 60)
    assert s["vas"]["0x412280"] == {"runs": 240, "per_s": 120, "per_period": 2.0}


def test_a_window_at_a_high_rate_counts_a_period_from_the_clock():
    t, u = Target(0x412280), Target(0x64FCFB, Expr("esi"))
    w = Window(4.0, {t: 960, u: 10}, clock(240, 0xFFFF_FFF0, 1000, 500), clock(240, 944, 1960, 740),
               {u: collections.Counter({1: 8})}, {u: 2})
    s = w.summary()
    assert (s["presents_per_s"], s["ticks_per_s"], s["periods_per_s"]) == (240, 240, 60)  # presents wrapped
    assert s["vas"]["0x412280"]["per_period"] == 4.0
    assert s["vas"]["0x64fcfb=esi"] == {"runs": 10, "per_s": 2.5, "per_period": 0.0417, "sampled": 8, "lost": 2}


def test_a_window_without_a_clock_counts_a_second_only():
    s = Window(0.5, {Target(0x401000): 3}).summary()
    assert s == {"seconds": 0.5, "vas": {"0x401000": {"runs": 3, "per_s": 6.0}}}


@pytest.mark.parametrize("argv", [
    ["--pid", "1", "0x1", "0x2", "0x3", "0x4", "0x5"],  # five VAs
    ["--pid", "1", "0x1", "0x1"],
    ["--pid", "1", "zz"],
    ["0x1"],  # no game named
])
def test_bad_arguments_stop_before_touching_a_game(argv, capsys):
    with pytest.raises(SystemExit) as e:
        hwcount.main(argv)
    assert e.value.code == 2
