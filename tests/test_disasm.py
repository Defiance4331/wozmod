"""tools/disasm.py on a synthetic exe."""

from __future__ import annotations

import struct

import disasm
from synthetic import pe_image


def test_refs_finds_calls_jumps_immediates_and_pointers_to_an_address(tmp_path, capsys):
    """Bugs: a call or jcc is matched against the wrong end of its instruction (rel32 is from the next one), so it is
    missed or a neighbour is reported; a pointer in a data section is skipped; an immediate is decoded from a wrong
    start."""
    image = pe_image(0x800, (b".text", 0x200, 0x1000, 0x200, 0x400), (b".data", 0x200, 0x2000, 0x200, 0x600))
    struct.pack_into("<I", image, 0x80 + 24 + 0xE0 + 36, 0x60000020)
    code = (b"\xe8\xfb\x00\x00\x00"
            b"\x0f\x84\xf5\x00\x00\x00"
            b"\xb8\x00\x11\x40\x00"
            b"\xe8\x00\x00\x00\x00")
    image[0x400:0x400 + len(code)] = code
    struct.pack_into("<I", image, 0x610, 0x401100)
    (tmp_path / "OROCHI_Z.exe").write_bytes(image)
    assert disasm.main(["--exe", str(tmp_path / "OROCHI_Z.exe"), "refs", "401100"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "401000  call 0x401100",
        "401005  je 0x401100",
        "40100b  mov eax, 0x401100  (guessed start)",
        "402010  value in .data",
    ]


def test_multi_range_and_multi_refs_serve_multiple_targets_in_one_process(tmp_path, capsys):
    """Bug: disasm.py accepts only one range or VA per invocation, paying Python + capstone + PE load overhead on
    every address; or corrupts single-target output with section headers."""
    image = pe_image(0x800, (b".text", 0x200, 0x1000, 0x200, 0x400))
    struct.pack_into("<I", image, 0x80 + 24 + 0xE0 + 36, 0x60000020)
    image[0x400:0x40A] = b"\x90\xc3\xe8\x00\x00\x00\x00\x90\x90\xc3"
    exe = tmp_path / "OROCHI_Z.exe"
    exe.write_bytes(image)
    assert disasm.main(["--exe", str(exe), "range", "401000", "401002", "401007-40100a"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "== 0x401000..0x401002 ==",
        "401000  90               nop ",
        "401001  c3               ret ",
        "== 0x401007..0x40100a ==",
        "401007  90               nop ",
        "401008  90               nop ",
        "401009  c3               ret ",
    ]
    assert disasm.main(["--exe", str(exe), "refs", "401007", "4010ff"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "== 0x401007 ==",
        "401002  call 0x401007",
        "== 0x4010ff ==",
    ]
