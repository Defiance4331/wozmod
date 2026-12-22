"""Extend the battle visibility grid to 96 cells per side, two passes of 96 padded 128-bit rows."""

from .layout import DEFINES
from .runtime_edits import assembled, detour, p32, rel32

VISIBILITY_GRID, VISIBILITY_LIMITS = DEFINES["VISIBILITY_GRID"], DEFINES["VISIBILITY_LIMITS"]
TROOP_DEPTH, OBJECT_STEP, OBJECT_FAR, BLOCKS, BLOCK_SHIFT, VIEW_DISTANCE, BATTLE_WINDOW, WIDE_WINDOW = (
    VISIBILITY_LIMITS + offset for offset in (0, 4, 8, 12, 16, 24, 28, 32))
HELPERS = 0x5F6100


def _fld(va: int, stock: int, limit: int) -> tuple:
    return va, b"\xd9\x05" + p32(stock), b"\xd9\x05" + p32(limit)


def _test(rect: bytes, column: bytes, index: bytes, mask: bytes) -> bytes:
    """A grid test for one site's registers: ZF set when the cell is hidden, SF clear (the stock test hid bit 31)."""
    return (b"\x51"
            + b"\x0f\xb6" + rect
            + b"\xf7\xd9"
            + b"\x01" + column
            + b"\xc1\xe9\x05"
            + b"\x8d\x0c" + index
            + b"\x85" + mask + p32(VISIBILITY_GRID)
            + b"\x0f\x95\xc1"
            + b"\x84\xc9"
            + b"\x59\xc3")


def _mark(row: bytes) -> bytes:
    """Mark a 2x2 block of cells from (eax row, ecx column), which may straddle a dword; ecx ends one column on."""
    one = (b"\x8b\xd9\xc1\xeb\x05"
           + b"\xba\x01\x00\x00\x00\xd3\xe2"
           + b"\x09\x14\x98\x09\x54\x98\x10")
    return b"\x53" + row + one + b"\x41" + one + b"\x5b\xc3"


_HELPER_CODE = [
    ("effects", _test(b"\x0e", b"\xf9", b"\x91", b"\x04\x8d")),
    ("tiles", _test(b"\x0f", b"\xf1", b"\x81", b"\x14\x8d")),
    ("ground", _test(b"\x0b", b"\xf1", b"\xb9", b"\x14\x8d")),
    ("mark", _mark(bytes.fromhex("c1e004 01f0"))),
    ("mark_ebp", _mark(bytes.fromhex("c1e004 01e8"))),
]
HELPER = {}
_at = HELPERS
for _name, _code in _HELPER_CODE:
    HELPER[_name] = _at
    _at += len(_code)
HELPERS_END = _at


def _call(site: int, stock: bytes, helper: str, after: bytes = b"") -> tuple:
    code = rel32(b"\xe8", site, HELPER[helper]) + after
    return site, stock, code + b"\x90" * (len(stock) - len(code))


def _corners(site: int, stock: bytes) -> tuple:
    """0x5235C0 marks the 2x2 blocks at (rows edi, edx) x (columns ebx, ebp), with the grid in esi."""
    code = assembled(site, b"\x52\x8b\xc7\x8b\xcb", HELPER["mark"],
                     b"\x8b\xc7\x8b\xcd", HELPER["mark"],
                     b"\x8b\x04\x24\x8b\xcb", HELPER["mark"],
                     b"\x58\x8b\xcd", HELPER["mark"])
    return site, stock, code + b"\x90" * (len(stock) - len(code))


_EFFECT_TESTS = (0x4CA18F, 0x4CA21E, 0x4CA2AC, 0x4CA348, 0x4CA458, 0x4CA4EC, 0x4CA57F, 0x4CA61F)
_EFFECT_ROWS = (0x4CA170, 0x4CA1FF, 0x4CA28D, 0x4CA324, 0x4CA434, 0x4CA4CD, 0x4CA560, 0x4CA600)
_MARK = bytes.fromhex("ba03000000 d3e2 0914 86 095486 04 8d448604")

DRAW_DISTANCE = [
    *((site + offset, p32(32**2 * stride), p32(96**2 * stride))
      for site in (0x5B7230, 0x5B724F, 0x5B726A)
      for offset, stride in ((1, 1), (6, 2 * 4 * 36))),
    (HELPERS, b"\xcc" * (HELPERS_END - HELPERS), b"".join(code for _, code in _HELPER_CODE)),
    (0x517ECC, bytes.fromhex("b81f000000 c70504fbc0001c000000"),
     b"\xa1" + p32(BATTLE_WINDOW) + bytes.fromhex("a304fbc000 a1") + p32(WIDE_WINDOW)),
    _fld(0x475BAB, 0x6D3890, VIEW_DISTANCE),
    _fld(0x505729, 0x70D720, TROOP_DEPTH),
    _fld(0x505D47, 0x70D720, TROOP_DEPTH),
    _fld(0x4CAE0F, 0x708458, OBJECT_STEP),
    _fld(0x4CAE18, 0x708454, OBJECT_FAR),
    (0x524364, b"\xdd\x05" + p32(0x70DB40), b"\xdd\x05" + p32(BLOCK_SHIFT)),
    *detour(0x5243E4, bytes.fromhex("8d5605 3bca 7c02 8bca 8d5505 3bc2 7c02 8bc2"), HELPERS + 0x100, 0x5243F6,
            b"\x8b\x15" + p32(BLOCKS) + bytes.fromhex("01f2 3bca 7c02 8bca")
            + b"\x8b\x15" + p32(BLOCKS) + bytes.fromhex("01ea 3bc2 7c02 8bc2")),

    # 0x5DABD0 clears its count in steps of 16 bytes: 0x60 steps are one grid.
    *detour(0x5248CC, bytes.fromhex("c1e307 81c3c0a44001 6a08"),
            HELPERS + 0x150, 0x5248D7, bytes.fromhex("69db00060000 81c3") + p32(VISIBILITY_GRID) + b"\x6a\x60"),
    _call(0x5241BB, _MARK, "mark"),
    _call(0x5242F0, _MARK, "mark"),
    _call(0x523716, bytes.fromhex("ba03000000 d3e2 83c701 095485 00 09548504 8d448504"), "mark_ebp", b"\x83\xc7\x01"),
    _corners(0x52369C, bytes.fromhex("8bcb b803000000 d3e0 8d5cbe04 896c2418 8b4c2418 0904be 0903 090496 09449604"
                                     " 8d6c9604 b803000000 d3e0 0904be 0903 090496 094500")),

    *((va, b"\xc1\xe3\x05", bytes.fromhex("6bdb60")) for va in _EFFECT_ROWS),
    *(_call(va, b"\x85\x04\x95" + p32(0x140A4C0), "effects") for va in _EFFECT_TESTS),
    (0x5226AC, b"\xc1\xe0\x05", bytes.fromhex("6bc060")),
    _call(0x5226CF, b"\x85\x14\x85" + p32(0x140A4C0), "tiles"),
    (0x5222F7, b"\xc1\xe7\x05", bytes.fromhex("6bff60")),
    _call(0x52231A, b"\x85\x14\xbd" + p32(0x140A4C0), "ground"),
]
