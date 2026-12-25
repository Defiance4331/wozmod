"""Fixed stock-byte checks and x86 runtime edits."""

from __future__ import annotations

import struct
from typing import NamedTuple

from .latin_font import (
    LATIN_COUNT, LATIN_FIRST, LATIN_GLYPH, SURROGATE_CODE, SURROGATE_GLYPH, SURROGATE_LETTERS,
)
from . import camp_plate
from .text_boxes import box

from .design import (  # noqa: F401
    ATTRIBUTE_CELL, ATTRIBUTE_LABEL_X, ATTRIBUTE_STEP, LEVEL_DIGIT, LEVEL_ONES_X, LEVEL_TENS_X, LINE_PITCH, SAFE_LEFT,
    SAFE_RIGHT, SPACING_UNIT, TEXT_INSET, TRAILING_GAP, WIDEST_ATTRIBUTE_LABEL,
)

CAVE = 0x5F5100
PAD_PROMPTS = 0x1413FEC
CELL_PLATE = 0x1413FE8

CARD_PADDING = TRAILING_GAP
CARD_CONTENT = 3 * ATTRIBUTE_STEP + ATTRIBUTE_CELL
CARD_WIDTH = CARD_PADDING + CARD_CONTENT + CARD_PADDING
CARD_RIGHT = CARD_PADDING + CARD_CONTENT
THUMBNAIL_X, THUMBNAIL_WIDTH = CARD_PADDING, 154
TEXT_COLUMN = THUMBNAIL_X + THUMBNAIL_WIDTH + TRAILING_GAP
TAG_WIDTH = (CARD_RIGHT - TEXT_COLUMN - 2 * SPACING_UNIT) // 3
TAG_STEP = TAG_WIDTH + SPACING_UNIT
PLUS_INK_LEFT = 14 / 3
NAME_INK_TRAIL = 4 / 3
DIGIT_INK_LEFT = {"1": 6, "2": 4, "3": 10 / 3, "4": 8 / 3, "5": 4, "6": 10 / 3, "7": 4, "8": 10 / 3, "9": 8 / 3}
ATTACK_LABEL_INK_RIGHT = 134
NAME_INK = (5 / 3, 67 / 3)
DIGIT_INK = (7 / 3, 77 / 3)
VALUE_INK = (3, 77 / 3)
ATTACK_LABEL_INK = (22 / 3, 26)
ATTACK_VALUE_DROP = 0x4B - 0x48
TAG_HEIGHT = 0x1C
THUMBNAIL_Y, THUMBNAIL_HEIGHT = 0x12, 112
PLUS_PEN_GAP = round(TRAILING_GAP - PLUS_INK_LEFT - NAME_INK_TRAIL)
ATTACK_VALUE_INK_X = TEXT_COLUMN + ATTACK_LABEL_INK_RIGHT + TRAILING_GAP
NAME_Y = round(THUMBNAIL_Y - NAME_INK[0])
NAME_LINE = (NAME_Y + min(NAME_INK[0], DIGIT_INK[0]), NAME_Y + max(NAME_INK[1], DIGIT_INK[1]))
ATTACK_LINE = (min(ATTACK_LABEL_INK[0], ATTACK_VALUE_DROP + VALUE_INK[0]),
               max(ATTACK_LABEL_INK[1], ATTACK_VALUE_DROP + VALUE_INK[1]))
TAG_Y = THUMBNAIL_Y + THUMBNAIL_HEIGHT - TAG_HEIGHT
ROW_GAP = (TAG_Y - NAME_LINE[1] - (ATTACK_LINE[1] - ATTACK_LINE[0])) / 2
ATTACK_LABEL_Y = round(NAME_LINE[1] + ROW_GAP - ATTACK_LINE[0])

ABILITY_CELL_GROWTH = 40
ABILITY_NAME_GROWTH = 40

def p32(value: int) -> bytes:
    """Pack an unsigned x86 immediate."""
    return struct.pack("<I", value)

def rel32(opcode: bytes, at: int, target: int) -> bytes:
    """Encode a five-byte relative branch."""
    return opcode + struct.pack("<i", target - at - 5)

def relocated(at: int, back: int, code: bytes, call: int | None = None) -> bytes:
    """Append an optional call and a return branch."""
    if call is not None:
        code += rel32(b"\xe8", at + len(code), call)
    return code + rel32(b"\xe9", at + len(code), back)

def assembled(at: int, *parts: bytes | int) -> bytes:
    """Append byte sequences and calls to integer addresses."""
    code = b""
    for part in parts:
        code += rel32(b"\xe8", at + len(code), part) if isinstance(part, int) else part
    return code

def detour(site: int, stock: bytes, cave: int, back: int, code: bytes, call: int | None = None) -> list:
    """Return checked edits for a branch and its relocated code."""
    moved = relocated(cave, back, code, call)
    return [(site, stock, rel32(b"\xe9", site, cave) + b"\x90" * (len(stock) - 5)),
            (cave, b"\xcc" * len(moved), moved)]

CAMP_PLATES = {0x59C3DF: 232, 0x59C3E6: 787}


def camp_plate_edits(width: int) -> list:
    """The camp-talk plate drawn `width` wide (wozmod.runtime.camp_plate: source and drawn width, and the width the
    stock code centres the name on, 0x59C48E), each side's plate centred where the stock plate is centred, so every
    name, centred on its plate, lies where the stock game puts it and the plate grows evenly to either side."""
    grow = (width - camp_plate.STOCK_WIDTH) // 2
    return [*widths(0x59C421, 0x59C42C, stock=camp_plate.STOCK_WIDTH, wide=width),
            immediate(0x59C48E, "b8", camp_plate.STOCK_WIDTH, width),
            *[immediate(va, "bf", x, x - grow) for va, x in CAMP_PLATES.items()]]


def widths(*sites: int, stock: int, wide: int) -> list:
    """Return checked push-immediate width edits."""
    return [(va, b"\x68" + struct.pack("<I", stock), b"\x68" + struct.pack("<I", wide)) for va in sites]

def scale_ends(site: int, stock: str, test: str, cave: int, top: int, leave: int | None = None) -> list:
    """An Options scale's step does nothing at its ends instead of wrapping: Left (``test`` nonzero: stored +1) at
    the lowest, stored 2; Right at the highest, stored ``top``. At ``site`` the step tests its direction (``test``,
    the head of ``stock``) with the stored value in eax; the step leaves through ``leave``, else pop esi; ret."""
    head, rest = bytes.fromhex(test), bytes.fromhex(stock)[len(bytes.fromhex(test)):]
    resume = len(head) + 14
    stop = resume + len(head) + len(rest) + 5
    code = (head + b"\x75\x07" + bytes([0x83, 0xF8, top, 0x74, stop - len(head) - 7, 0xEB, 0x05,
                                         0x83, 0xF8, 0x02, 0x74, stop - resume]) + head + rest
            + rel32(b"\xe9", cave + stop - 5, site + len(head) + len(rest)))
    code += b"\x5e\xc3" if leave is None else rel32(b"\xe9", cave + stop, leave)
    return [(site, head + rest, rel32(b"\xe9", site, cave) + b"\x90" * (len(head) + len(rest) - 5)),
            (cave, b"\xcc" * len(code), code)]

def battle_dialogue() -> list:
    """Set both portraits and window 1 from one top edge when the stage builds its HUD."""
    cave = CAVE + 0xC40
    # EBP is the stock portrait y at 0x551294. 0x54E110 writes a y through EDI and an x through ESI unless it is 0; both
    # are free here, since 0x551294 and 0x551299 load them.
    stock_y = 410
    banner_height = 56  # 0x54FDB7 adds it
    top = 362
    single = assembled(cave + 8,
                       bytes.fromhex("50 89e7 31f6"), 0x54E110,
                       bytes.fromhex("5d 83c5") + bytes([banner_height + 1]),
                       b"\xb8" + p32(top) + bytes.fromhex("39c5 0f4ce8"))
    init = b"\x81\xfd" + p32(stock_y) + bytes([0x75, len(single)]) + single
    portraits = b"\xbf" + p32(0xC2B410)
    window_y = p32(0xC2D094)
    reset = b"\xc7\x05" + window_y + p32(283) + b"\x75\x0a\xc7\x05" + window_y + p32(stock_y)
    return [
        *detour(0x551294, portraits, cave, 0x551299, init + b"\x89\x2d" + window_y + portraits),
        (0x5519E2, reset, bytes([0xEB, len(reset) - 2]) + b"\x90" * (len(reset) - 2)),
    ]


PORTRAIT_WIDTH = 340
CLOSE_QUITS_WITHOUT_ASKING = [
    (0x5CBE88, bytes.fromhex("ff1590c26c00"), bytes.fromhex("83c4106a0658")),
]
TEXT_REVEAL_AT_TWICE_STOCK_SPEED = [
    (0x560A5E, bytes.fromhex("c70554f2c20004000000"), bytes.fromhex("c70554f2c20002000000")),
    *[edit for count_va, mul_va, mul_op, cmp_va in (
        (0x55E726, 0x55EE5A, "03c9", 0x55EE6A),
        (0x5995DE, 0x59A4DB, "03d2", 0x59A4E9),
        (0x548C7D, 0x548CF4, "03c9", 0x548D04),
    ) for edit in (
        (count_va, bytes.fromhex("03c0"), bytes.fromhex("9090")),
        (mul_va, bytes.fromhex(mul_op), bytes.fromhex("9090")),
        (cmp_va, bytes.fromhex("83f804"), bytes.fromhex("83f802")),
        (cmp_va + 5, bytes.fromhex("b804000000"), bytes.fromhex("b802000000")),
        (cmp_va + 10, bytes.fromhex("6a04"), bytes.fromhex("6a02")),
    )],
    *[(va, bytes.fromhex("03c0"), bytes.fromhex("9090"))
      for va in (0x59B7E6, 0x59B87F, 0x59B890, 0x59B8D9, 0x59C9A0)],
    (0x59C504, bytes.fromhex("03c9"), bytes.fromhex("9090")),
    (0x59C50B, bytes.fromhex("8d5104"), bytes.fromhex("8d5102")),
    (0x59C521, bytes.fromhex("2503000080"), bytes.fromhex("2501000080")),
    (0x59C529, bytes.fromhex("83c8fc"), bytes.fromhex("83c8fe")),
    (0x59C52F, bytes.fromhex("b119"), bytes.fromhex("b12a")),
]
NOTICE_BAR_FITS_EACH_TEXT = [
    (0x54E864, bytes.fromhex("7d44"), bytes.fromhex("9090")),
]
OPTION_SCALES_LOW_TO_HIGH = [
    *widths(0x56CDAB, 0x56CDB5, stock=140, wide=200),
    (0x56CD60, bytes.fromhex("8daffe000000"), bytes.fromhex("8daf") + p32(0xE0 + 2 * 0x8C)),
    (0x56CDE3, bytes.fromhex("81c58c000000"), bytes.fromhex("81ed8c000000")),
    *((va, bytes.fromhex(stock), bytes.fromhex(swapped)) for va, stock, swapped in (
        (0x56DD2B, "f6c304", "f6c308"), (0x56DD34, "f6c308", "f6c304"),
        (0x56E128, "f6c304", "f6c308"), (0x56E138, "f6c308", "f6c304"),
        (0x56E152, "f6c304", "f6c308"), (0x56E163, "f6c308", "f6c304"),
        (0x56E17D, "f6c304", "f6c308"), (0x56E18B, "f6c308", "f6c304"),
        (0x56E1E0, "f6c304", "f6c308"), (0x56E1E9, "f6c308", "f6c304"))),
    *scale_ends(0x56CF12, "837c240800", "837c240800", CAVE + 0x8C0, 0),
    *scale_ends(0x56D8A2, "837c240800", "837c240800", CAVE + 0x900, 3),
    *scale_ends(0x56C6B2, "837c240800", "837c240800", CAVE + 0x940, 0),
    *scale_ends(0x56C772, "837c240800", "837c240800", CAVE + 0x980, 0),
    *scale_ends(0x56D7FF, "837d0800 b903000000", "837d0800", CAVE + 0x9C0, 0, leave=0x56D838),
]
OPTION_SWITCHES_OFF_THEN_ON = [
    *((va, bytes.fromhex(stock), bytes.fromhex(swapped)) for va, stock, swapped in (
        (0x56C038, "bb0e000000", "bb0f000000"), (0x56C03D, "c74424140f000000", "c74424140e000000"),
        (0x56C060, "c74424140e000000", "c74424140f000000"), (0x56C068, "bb0f000000", "bb0e000000"),
        (0x56C08F, "6a00", "6a2a"), (0x56C0E6, "6a2a", "6a00"),
        (0x56B6D0, "6a00", "6a2a"), (0x56B713, "6a2a", "6a00"), (0x56B6DF, "57", "55"), (0x56B727, "55", "57"),
        (0x56CFB3, "8d5801 81e301000080 7905 4b 83cbfe 43",
         "8b5c240c 83f301 3bd8 7503 5e 5b c3 9090"),
        (0x56D502, "8d7001 81e601000080 7905 4e 83cefe 46",
         "8b742408 83f601 3bf0 7502 5e c3 909090"))),
    *detour(0x571032, bytes.fromhex("a80c 0f8459010000"), CAVE + 0xA00, 0x57103A,
            bytes.fromhex("a80c 0f84") + struct.pack("<i", 0x571193 - (CAVE + 0xA00 + 8))
            + bytes.fromhex("8b96e8000000 8bca c1e104 8a8c1108158000 c0e902 c0e803 32c1 a801 0f84")
            + struct.pack("<i", 0x571193 - (CAVE + 0xA00 + 42))),
]
CONDITIONS_STATUS_AS_X360 = [
    *[(va, bytes.fromhex("6868010000"), bytes.fromhex("683d020000"))
      for va in (0x596F82, 0x5970E0, 0x59721B, 0x597347, 0x597468)],
    *[(va, bytes.fromhex("81c1d4010000"), bytes.fromhex("81c1a9020000")) for va in (0x597051, 0x5973E8)],
    *[(va, bytes.fromhex("8d3c40"), bytes.fromhex("6bf815")) for va in (0x59701F, 0x59715B, 0x59728D)],
    *[(va, bytes.fromhex("03ff"), bytes.fromhex("8bff"))
      for va in (0x597031, 0x597037, 0x597176, 0x59717C, 0x5972A8, 0x5972AE)],
    *[(va, bytes.fromhex("81c1d4010000"), bytes.fromhex("81c1be020000")) for va in (0x597196, 0x5972C8)],
    (0x597402, bytes.fromhex("8d8fd4010000"), bytes.fromhex("8d8fa9020000")),
    (0x5974BF, bytes.fromhex("81c5d4010000"), bytes.fromhex("81c5a9020000")),
    (0x597045, bytes.fromhex("e88647fbff"), bytes.fromhex("0f1f440000")),
    (0x59718A, bytes.fromhex("e84146fbff"), bytes.fromhex("0f1f440000")),
    (0x5972BC, bytes.fromhex("e80f45fbff"), bytes.fromhex("0f1f440000")),
]
CODE_EDITS = [
    (0x5695C5, bytes.fromhex("8b0783f802"), bytes.fromhex("e98b000000")),

    *CLOSE_QUITS_WITHOUT_ASKING,

    *TEXT_REVEAL_AT_TWICE_STOCK_SPEED,

    *widths(0x55453E, 0x554549, 0x531931, 0x53193C, 0x53C8DB, 0x53C8E6,
            0x5845E8, 0x5845F3, 0x591C6C, 0x591C81, 0x5988DA, 0x5988E5,
            stock=336, wide=PORTRAIT_WIDTH),

    (0x525F85, bytes.fromhex("68c4000000"), bytes.fromhex("6800010000")),
    (0x525F8F, bytes.fromhex("68c4000000"), bytes.fromhex("6800010000")),

    *widths(0x533DD1, 0x533DDF, stock=196, wide=288),

    *widths(0x533ABE, 0x533AC8, stock=322, wide=556),

    *widths(0x5955BB, 0x52D077, 0x52D091, 0x53375B, 0x53376D, 0x59858F, 0x598E01, stock=0x1D8, wide=CARD_WIDTH),


    *detour(0x52CC8C, bytes.fromhex("6a1c 6a62 056c010000"), CAVE + 0x740, 0x52CC95,
            bytes.fromhex("6a1c 68") + p32(ATTRIBUTE_CELL) + bytes.fromhex("056c010000")),

    *detour(0x595612, bytes.fromhex("6880000000 6a7c 68d8010000"), CAVE + 0x540, 0x59561E,
            bytes.fromhex("6880000000 6896000000 68") + p32(CARD_WIDTH)),
    *detour(0x59569E, bytes.fromhex("6880000000 6a7c 68d8010000"), CAVE + 0x560, 0x5956AA,
            bytes.fromhex("6880000000 6896000000 68") + p32(CARD_WIDTH)),

    *widths(0x526BF8, 0x526C03, 0x526CB8, 0x526CC3, stock=196, wide=228),
    *widths(0x5274F7, 0x527500, 0x527C2D, 0x527C38, stock=168, wide=196),
    *widths(0x527E0C, 0x527E17, stock=168, wide=216),
    *widths(0x52704A, 0x527055, stock=196, wide=244),

    (0x52E5F6, bytes.fromhex("8d4e5b"), bytes.fromhex("8d4e31")),
    (0x52E60D, bytes.fromhex("8d860a010000"), bytes.fromhex("8d8634010000")),
    *detour(0x52E621, bytes.fromhex("6880000000 6a23 6a7e 57 83c507 8d467e 55 50 e8881b0600"), CAVE, 0x52E638,
            bytes.fromhex("6880000000 6a23 68d2000000 57 83c507 8d4654 55 50"), call=0x5901C0),
    *detour(0x52E642, bytes.fromhex("6a04 6880000000 6a23 6a7e 6a00 6a00 6a23 6a7e 6a00 8d467e 55 50"),
            CAVE + 0x40, 0x52E65C,
            bytes.fromhex("6a04 6880000000 6a23 68d2000000 6a00 6a00 6a23 68d2000000 6a00 8d4654 55 50")),

    *widths(0x526F2C, stock=630, wide=978),
    (0x526F63, bytes.fromhex("69d2cb000000"), bytes.fromhex("69d23f010000")),
    *widths(0x526F6B, 0x526F86, 0x526FD9, 0x526FE4, stock=196, wide=312),
    (0x527F10, bytes.fromhex("b845010000"), bytes.fromhex("b897000000")),
    (0x527F27, bytes.fromhex("69c9bb030000"), bytes.fromhex("69c969040000")),

    *widths(0x526B88, stock=441, wide=669),
    (0x526D03, bytes.fromhex("69d2c7000000"), bytes.fromhex("69d23b010000")),
    *widths(0x526D1B, 0x526D2B, 0x526D6B, 0x526D76, stock=196, wide=312),
    (0x52745A, bytes.fromhex("bf7d020000"), bytes.fromhex("bf30020000")),
    (0x5274B1, bytes.fromhex("69f683020000"), bytes.fromhex("69f6d0020000")),

    *widths(0x587C52, 0x587C5C, stock=308, wide=600),
    *widths(0x542B30, 0x542B50, 0x542B5A, stock=308, wide=600),

    (0x542B5F, bytes.fromhex("6a30"), bytes.fromhex("6a00")),

    *[(va, bytes.fromhex("6a3f"), bytes.fromhex("6a7f")) for va in (0x591DCC, 0x591DD2, 0x591E0B, 0x591E15)],
    (0x591E4D, bytes.fromhex("81c28d000000"), bytes.fromhex("81c2bc000000")),

    *widths(0x588BAD, 0x588BB8, 0x583620, 0x58362B, 0x568A7F, 0x568A8A, stock=252, wide=440),

    *detour(0x591EA2, bytes.fromhex("6a04 6880000000 6a20 6a54 6a00 6a00 b856555555 f7e9 6a20 6a54 57 53 8bea 56 c1ed1f"
                                    " 6897000000 03ea"), CAVE + 0x80, 0x591ECB,
            bytes.fromhex("6a04 6880000000 6a20 688c000000 6a00 6a00 b856555555 f7e9 6a20 688c000000 57 53 8bea 56"
                          " c1ed1f 6897000000 03ea")),
    (0x591EE8, bytes.fromhex("83c654eb038d4900"), bytes.fromhex("81c68c0000006690")),

    *[(va, bytes.fromhex("6a38"), bytes.fromhex("6a7c")) for va in (0x54FEEF, 0x54FEF7, 0x550139, 0x550141)],

    *widths(0x5389F7, 0x538A02, stock=294, wide=400),

    *widths(0x538A5E, 0x538A68, stock=322, wide=556),
    *widths(0x538A29, 0x538A34, stock=294, wide=436),

    *widths(0x538B0D, 0x538B18, stock=378, wide=512),

    *widths(0x53AB6C, 0x53AB77, 0x53ABAD, 0x53ABB8, stock=196, wide=312),

    *widths(0x53AB3E, 0x53AB45, stock=154, wide=196),


    *widths(0x5A5971, 0x5A597C, 0x5A6946, 0x5A6951, 0x5A69F6, 0x5A6A01, 0x5A6AC6, 0x5A6AD1, 0x5A6B69, 0x5A6B74,
            0x5A6D1A, 0x5A6D25, 0x5A6F2B, 0x5A6F36, 0x5A7122, 0x5A712D, stock=238, wide=412),
    *widths(0x5A67A4, 0x5A67AF, 0x5A6814, 0x5A681F, stock=140, wide=162),
    (0x5A67F8, bytes.fromhex("81c3a1000000"), bytes.fromhex("81c3b7000000")),

    *widths(0x5807AF, 0x5807BA, 0x58081D, 0x580828, stock=140, wide=162),
    (0x580804, bytes.fromhex("81c6a1000000"), bytes.fromhex("81c6b7000000")),

    *widths(0x5A5ADC, 0x5A5AE7, stock=168, wide=204),

    *widths(0x5A0BD7, 0x5A0BE2, stock=308, wide=532),

    *widths(0x580696, 0x5806A0, stock=196, wide=300),
    (0x58069C, bytes.fromhex("6a00"), bytes.fromhex("6a6a")),
    (0x5806A8, bytes.fromhex("83c30a"), bytes.fromhex("83c3d6")),

    *widths(0x580535, 0x580545, stock=168, wide=400),

    *((va, b"\x6a\x46", b"\x6a\x5c") for va in (0x57EBC5, 0x57EBCD, 0x568842, 0x56884A)),

    (0x5687C6, bytes.fromhex("8dbb03010000"), bytes.fromhex("8dbbef000000")),
    (0x568850, bytes.fromhex("81c31f010000"), bytes.fromhex("81c30b010000")),

    *widths(0x5808C5, 0x5808D0, stock=168, wide=184),

    (0x58F519, bytes.fromhex("683e010000"), bytes.fromhex("6803010000")),
    *widths(0x58F536, 0x58F544, stock=238, wide=384),
    *widths(0x58F531, 0x58F53F, stock=140, wide=160),
    (0x58F54B, bytes.fromhex("6822010000"), bytes.fromhex("680e010000")),
    (0x58F550, bytes.fromhex("68d4020000"), bytes.fromhex("6885020000")),

    *widths(0x551BA8, 0x551BB2, stock=308, wide=612),

    *widths(0x551D7A, 0x551D8D, stock=252, wide=312),
    (0x551D89, bytes.fromhex("6a00"), bytes.fromhex("6a64")),
    (0x551D95, bytes.fromhex("83c6e8"), bytes.fromhex("83c6ca")),

    *widths(0x552F9D, 0x552FA8, 0x552FCF, 0x552FDA, stock=196, wide=312),

    *detour(0x553011, bytes.fromhex("6a1c 6a70 6a00 6a00 6a1c 6a70"), CAVE + 0x100, 0x55301D,
            bytes.fromhex("6a1c 68a0000000 6a00 6a00 6a1c 68a0000000")),
    *detour(0x553035, bytes.fromhex("6a1c 6a70 6a00 6a00 6a1c 6a70"), CAVE + 0x140, 0x553041,
            bytes.fromhex("6a1c 68a0000000 6a00 6a00 6a1c 68a0000000")),

    (0x55BCF7, bytes.fromhex("e8d4fafeff"), bytes.fromhex("0f1f440000")),

    (0x595368, bytes.fromhex("e86364fbff"), bytes.fromhex("0f1f440000")),

    *battle_dialogue(),

    (0x54EC48, bytes.fromhex("83c208"), bytes.fromhex("83c209")),
    (0x54EF45, bytes.fromhex("83c208"), bytes.fromhex("83c209")),

    *NOTICE_BAR_FITS_EACH_TEXT,

    *box("camp").edits(),
    *detour(0x59A6F9, bytes.fromhex("6a7e 6880030000 6a00 6a00 6a7e"), CAVE + 0xA80, 0x59A706,
            b"\x68" + p32(box("z-talk").drawn + box("z-talk").growth) + bytes.fromhex("6880030000 6a00 6a00")
            + b"\x68" + p32(box("z-talk").drawn + box("z-talk").growth)),
    *box("z-talk").edits(),

    *widths(0x537C0F, 0x537C1C, stock=140, wide=208),

    *widths(0x537BE8, 0x537BF3, stock=210, wide=232),

    (0x5959C4, bytes.fromhex("6a69"), bytes.fromhex("6a7f")),
    (0x5975E7, bytes.fromhex("6a69"), bytes.fromhex("6a7f")),
    *widths(0x598724, stock=154, wide=168),

    (0x5257E7, bytes.fromhex("8d8c0251ffffff"), bytes.fromhex("8d8c0229ffffff")),
    (0x5257F7, bytes.fromhex("c7442414f1000000"), bytes.fromhex("c7442414c9000000")),
    (0x5397EA, bytes.fromhex("8dbc0251ffffff"), bytes.fromhex("8dbc0229ffffff")),
    (0x5397F6, bytes.fromhex("bfff000000"), bytes.fromhex("bfd7000000")),

    (0x595876, bytes.fromhex("6a01"), bytes.fromhex("6a02")),
    (0x59589C, bytes.fromhex("6a01"), bytes.fromhex("6a02")),
    (0x595F26, bytes.fromhex("6a01"), bytes.fromhex("6a03")),
    (0x597550, bytes.fromhex("6a01"), bytes.fromhex("6a03")),
    *detour(0x595740, bytes.fromhex("b893000000"), CAVE + 0x7C0, 0x595745,
            bytes.fromhex("9c b893000000 837c242002 7505 83c0"
                          f"{ABILITY_CELL_GROWTH:02x} eb0a 837c242003 7503 83c0"
                          f"{ABILITY_NAME_GROWTH:02x} 9d")),
    *detour(0x595759, bytes.fromhex("8db7a1000000"), CAVE + 0x800, 0x59575F,
            bytes.fromhex("9c 8db7a1000000 837c242002 7505 83c6"
                          f"{ABILITY_CELL_GROWTH:02x} eb0a 837c242003 7503 83c6"
                          f"{ABILITY_NAME_GROWTH:02x} 9d")),
    *detour(0x59590B, bytes.fromhex("8d4f7e 8d442428"), CAVE + 0x840, 0x595912,
            b"\x8d\x8f" + p32(126 + ABILITY_CELL_GROWTH) + bytes.fromhex("8d442428")),
    *widths(0x59584E, 0x5959E4, 0x595A3A, 0x595A7E, 0x598826,
            stock=175, wide=175 + ABILITY_CELL_GROWTH),
    *widths(0x598747, stock=569, wide=569 + 3 * ABILITY_CELL_GROWTH),
    (0x598778, bytes.fromhex("69d2bd000000"), b"\x69\xd2" + p32(189 + ABILITY_CELL_GROWTH)),
    (0x598819, bytes.fromhex("69c9bd000000"), b"\x69\xc9" + p32(189 + ABILITY_CELL_GROWTH)),

    *detour(0x595528, bytes.fromhex("6bc969 8d4c1113"), CAVE + 0x6A0, 0x59552F,
            b"\x69\xc9" + p32(ATTRIBUTE_STEP) + bytes.fromhex("8d4c11") + bytes([CARD_PADDING])),
    *detour(0x591844, bytes.fromhex("6a04 6880000000 50 6a62 56 b938000000"),
            CAVE + 0x6C0, 0x591854,
            bytes.fromhex("6a04 6880000000 50") + b"\x68" + p32(ATTRIBUTE_CELL) + bytes.fromhex("56 b938000000")),
    *detour(0x591856, bytes.fromhex("6a62 55 57 6689742440"), CAVE + 0x6E0, 0x59185F,
            b"\x68" + p32(ATTRIBUTE_CELL) + bytes.fromhex("55 57 6689742440")),
    (0x5919F3, bytes.fromhex("83c303"), bytes.fromhex("83c3") + bytes([ATTRIBUTE_LABEL_X])),
    (0x591A9A, bytes.fromhex("83c03b"), bytes.fromhex("83c0") + bytes([LEVEL_TENS_X])),
    (0x591ADC, bytes.fromhex("83c14d"), bytes.fromhex("83c1") + bytes([LEVEL_ONES_X])),
    *detour(0x598652, bytes.fromhex("6bc969 8d441113"), CAVE + 0x720, 0x598659,
            b"\x69\xc9" + p32(ATTRIBUTE_STEP) + bytes.fromhex("8d4411") + bytes([CARD_PADDING])),
    *detour(0x598632, bytes.fromhex("6a1c 6a62 8bcb"), CAVE + 0x760, 0x598638,
            bytes.fromhex("6a1c 68") + p32(ATTRIBUTE_CELL) + bytes.fromhex("8bcb")),

    *detour(0x52EC14, bytes.fromhex("6bd269 8b4c2468"), CAVE + 0x780, 0x52EC1B,
            b"\x69\xd2" + p32(ATTRIBUTE_STEP) + bytes.fromhex("8b4c2468")),
    (0x52EC1B, bytes.fromhex("8d7c0213"), bytes.fromhex("8d7c02") + bytes([CARD_PADDING])),
    *detour(0x52EAE9, bytes.fromhex("6bd269 8d6c0213"), CAVE + 0xB20, 0x52EAF0,
            b"\x69\xd2" + p32(ATTRIBUTE_STEP) + bytes.fromhex("8d6c02") + bytes([CARD_PADDING])),
    *detour(0x52EC7A, bytes.fromhex("6a1c 6a62 6a00 53 57"), CAVE + 0x7A0, 0x52EC82,
            bytes.fromhex("6a1c 68") + p32(ATTRIBUTE_CELL) + bytes.fromhex("6a00 53 57")),

    *widths(0x598CC5, 0x598CCF, stock=210, wide=332),

    (0x592323, bytes.fromhex("be69000000"), bytes.fromhex("be80000000")),
    (0x592335, bytes.fromhex("b98c000000"), bytes.fromhex("b994000000")),

    (0x5980BA, bytes.fromhex("6a46"), bytes.fromhex("6a68")),
    *detour(0x5980DB, bytes.fromhex("6a00 8d5718 52 8d4569 50 53 e855bbffff"), CAVE + 0xC0, 0x5980EB,
            bytes.fromhex("6a00 8d5718 52 8d858b000000 50 53"), call=0x593C40),

    (0x593C57, bytes.fromhex("6a23"), bytes.fromhex("6a28")),
    *detour(0x593C99, bytes.fromhex("6a46 51 8b4c243c 52 8b54243c 6a23 6a46 51 8b4c2444 52 51"), CAVE + 0x3C0, 0x593CB0,
            bytes.fromhex("688c000000 51 8b4c243c 52 8b54243c 6a28 688c000000 51 8b4c2444 52 51")),

    *widths(0x546B70, 0x546B7B, stock=308, wide=480),
    *widths(0x5475B5, 0x5475BF, stock=294, wide=440),
    (0x547623, bytes.fromhex("8d86e0010000"), bytes.fromhex("8d8690020000")),

    *detour(0x5475FB, bytes.fromhex("6a38 6a70 6a00 6a00 6a38 6a70"), CAVE + 0x180, 0x547607,
            bytes.fromhex("6a38 6896000000 6a00 6a00 6a38 6896000000")),
    (0x54760E, bytes.fromhex("8d4662"), bytes.fromhex("8d4630")),

    (0x547636, bytes.fromhex("81c6e2020000"), bytes.fromhex("81c6d4030000")),

    *[(va, bytes.fromhex("6a38"), bytes.fromhex("6a40")) for va in (0x5489FD, 0x548A06)],
    *widths(0x5489FF, 0x548A08, stock=294, wide=1024),
    *widths(0x548A13, stock=226, wide=134),
    *box("briefing").edits(),

    *widths(0x56EAEA, 0x56EAF4, 0x56B595, 0x56B59F, 0x56FAC4, 0x570585, 0x57058F, 0x572432, 0x57243C,
            0x56BEE2, 0x56BEEC, 0x56CAC6, 0x56CAD0, 0x571BB2, stock=210, wide=310),
    *widths(0x56FAB9, 0x571BA8, stock=209, wide=309),
    *[(va, bytes.fromhex("6a00"), bytes.fromhex("6a65"))
      for va in (0x56EAF0, 0x56B59B, 0x56FAC0, 0x57058B, 0x572438, 0x56BEE8, 0x56CACC, 0x571BAE)],
    *detour(0x56BEF1, bytes.fromhex("6a00 56 53 6a02"), CAVE + 0x640, 0x56BEF7,
            bytes.fromhex("6a00 56 53 832c2436 6a02")),
    *detour(0x56CAD5, bytes.fromhex("6a00 56 57 6a02"), CAVE + 0x660, 0x56CADB,
            bytes.fromhex("6a00 56 57 832c2436 6a02")),
    *detour(0x571BB7, bytes.fromhex("6a00 53 56 6a02"), CAVE + 0x680, 0x571BBD,
            bytes.fromhex("6a00 53 56 832c2436 6a02")),
    *detour(0x56EAF9, bytes.fromhex("6a00 53 56 51 52"), CAVE + 0x400, 0x56EAFF,
            bytes.fromhex("6a00 53 56 832c2436 51 52")),
    *detour(0x56B5A4, bytes.fromhex("6a00 53 57 6a02"), CAVE + 0x420, 0x56B5AA,
            bytes.fromhex("6a00 53 57 832c2436 6a02")),
    *detour(0x56FAC9, bytes.fromhex("6a00 57 56 6a02"), CAVE + 0x440, 0x56FACF,
            bytes.fromhex("6a00 57 56 832c2436 6a02")),
    *detour(0x570594, bytes.fromhex("6a00 56 57 6a02"), CAVE + 0x460, 0x57059A,
            bytes.fromhex("6a00 56 57 832c2436 6a02")),
    *detour(0x572441, bytes.fromhex("6a00 56 53 6a02"), CAVE + 0x480, 0x572447,
            bytes.fromhex("6a00 56 53 832c2436 6a02")),

    *widths(0x56E884, 0x56E88E, stock=364, wide=412),

    *widths(0x57067E, 0x570688, 0x5706C3, 0x5706CD, stock=140, wide=200),
    (0x5705E7, bytes.fromhex("81c7e3000000"), bytes.fromhex("81c70b010000")),
    (0x5706D5, bytes.fromhex("81c78c000000"), bytes.fromhex("81c7c8000000")),
    *detour(0x570608, bytes.fromhex("896c241c c744242001000000"), CAVE + 0x4A0, 0x570614,
            bytes.fromhex("c744241c0f000000 c74424200e000000")),
    (0x570614, bytes.fromhex("7454"), bytes.fromhex("7554")),

    *OPTION_SCALES_LOW_TO_HIGH,
    *OPTION_SWITCHES_OFF_THEN_ON,

    *widths(0x56BFD5, 0x56BFDF, stock=140, wide=220),
    *widths(0x56C185, 0x56C18F, 0x56C21D, 0x56C227, 0x56C2BB, 0x56C2C5,
            stock=140, wide=200),
    *((va, bytes.fromhex("81c318010000"), bytes.fromhex("81c3") + p32(0xFA + 2 * 0x8C))
      for va in (0x56C12A, 0x56C1DA, 0x56C26E)),
    *((va, bytes.fromhex("81c38c000000"), bytes.fromhex("81eb8c000000")) for va in (0x56C1BD, 0x56C255, 0x56C2F3)),
    (0x56BF86, bytes.fromhex("81c318010000"), bytes.fromhex("81c3") + p32(0xF0 + 2 * 0x96)),
    *detour(0x56C00D, bytes.fromhex("81c38c000000"), CAVE + 0x880, 0x56C013,
            bytes.fromhex("81eb96000000 83ff03 7506 81c3") + p32(4 * 0x96)),

    *widths(0x585098, 0x5850A2, stock=420, wide=504),

    *widths(0x581A22, 0x581A2D, 0x581F1F, 0x581F2A, 0x581F9B, 0x581FA6, stock=168, wide=184),

    *widths(0x5850E7, 0x5850F2, stock=266, wide=432),

    (0x57261C, bytes.fromhex("be61020000"), bytes.fromhex("be3f020000")),
    (0x57265F, bytes.fromhex("8db40234feffff"), bytes.fromhex("8db40212feffff")),
    *widths(0x57267F, 0x572689, stock=476, wide=610),
    (0x572744, bytes.fromhex("6838020000"), bytes.fromhex("6816020000")),
    (0x57275C, bytes.fromhex("6851040000"), bytes.fromhex("68b5040000")),
    *widths(0x572781, stock=596, wide=656),
    *widths(0x5727AE, 0x5727B8, stock=476, wide=560),
    *widths(0x572806, 0x572810, stock=476, wide=600),

    (0x588C51, bytes.fromhex("83c04b"), bytes.fromhex("83c064")),
    *detour(0x588C92, bytes.fromhex("55 83c37c 53"), CAVE + 0x4C0, 0x588C97,
            bytes.fromhex("55 81c395000000 53")),
    (0x588D81, bytes.fromhex("81c3a6000000"), bytes.fromhex("81c3bf000000")),

    (0x538C6A, bytes.fromhex("8d50018d49008a0883c00184c975f72bc2d1e88d0c408d74ce02"),
     bytes.fromhex("6a006a0050e80c33010083c40c8d740602909090909090909090")),
    (0x588ACF, bytes.fromhex("8d50018a0883c00184c975f72bc2d1e88d0c408d5ccb03"),
     bytes.fromhex("6a006a0050e8a734fcff83c40c8d5c0303909090909090")),

    *widths(0x59DCF7, 0x59DD02, stock=308, wide=372),

    *((va + 6, bytes([stock]), b"\x09") for va, stock in
      ((0x4761CE, 2), (0x4761E9, 2), (0x476206, 1), (0x476233, 1), (0x47624F, 0))),

    *widths(0x596839, stock=0x330, wide=982),
    *[(va, bytes.fromhex("68e7000000"), bytes.fromhex("6894000000")) for va in (0x596845, 0x596854, 0x596865, 0x596877)],
    (0x596890, bytes.fromhex("8d515d"), bytes.fromhex("8d510a")),
    (0x5968A1, bytes.fromhex("8d485d"), bytes.fromhex("8d480a")),

    (0x596666, bytes.fromhex("8b0d7cec7900"), rel32(b"\xe9", 0x596666, CAVE + 0x620) + b"\x90"),
    (CAVE + 0x620, b"\xcc" * 32, b"\x80\x3d" + p32(PAD_PROMPTS) + bytes.fromhex("00 750b 8b0d7cec7900")
     + rel32(b"\xe9", CAVE + 0x62F, 0x59666C) + bytes.fromhex("8b8c2484000000") + rel32(b"\xe9", CAVE + 0x63B, 0x5967D9)),

    *widths(0x595F17, stock=308, wide=568),
    (0x582619, bytes.fromhex("81c672020000"), bytes.fromhex("81c6f0010000")),
    (0x553885, bytes.fromhex("68e9010000"), bytes.fromhex("6867010000")),

    (0x597512, bytes.fromhex("68b2010000"), bytes.fromhex("68d1010000")),
    *widths(0x597517, stock=532, wide=745),
    (0x5975BB, bytes.fromhex("6805020000"), b"\x68" + p32(482 + ABILITY_CELL_GROWTH)),
    *widths(0x5975CF, 0x59761D, stock=452, wide=686),
    (0x597624, bytes.fromhex("6879010000"), bytes.fromhex("6899010000")),
    *[(va, bytes.fromhex("6886010000"), bytes.fromhex("68cc010000")) for va in (0x597675, 0x5976A2)],
    (0x59767A, bytes.fromhex("68d1010000"), bytes.fromhex("685d020000")),
    (0x5976A7, bytes.fromhex("68f1010000"), bytes.fromhex("685d020000")),
    (0x5976D1, bytes.fromhex("6886010000"), bytes.fromhex("68a5010000")),
    (0x596E9E, bytes.fromhex("81c151010000"), bytes.fromhex("81c171010000")),
    *CONDITIONS_STATUS_AS_X360,

    (0x598099, bytes.fromhex("83e05b"), bytes.fromhex("83e07b")),
    (0x5980A1, bytes.fromhex("05c4000000"), bytes.fromhex("05f4000000")),
    (0x59812F, bytes.fromhex("83c638"), bytes.fromhex("83c654")),
    (0x5981A3, bytes.fromhex("81c7d2000000"), bytes.fromhex("81c70a010000")),

    (0x598221, bytes.fromhex("81c6f5000000"), bytes.fromhex("81c66d010000")),
]

def immediate(va: int, opcode: str, stock: int, x360: int) -> tuple:
    """Return a checked edit of the 32-bit immediate that ends an instruction."""
    return (va, bytes.fromhex(opcode) + p32(stock & 0xFFFFFFFF), bytes.fromhex(opcode) + p32(x360 & 0xFFFFFFFF))

def imm8(va: int, opcode: str, stock: int, x360: int) -> tuple:
    """Return a checked edit of the signed 8-bit immediate or displacement that ends an instruction."""
    return (va, bytes.fromhex(opcode) + bytes([stock & 0xFF]), bytes.fromhex(opcode) + bytes([x360 & 0xFF]))

def cell_then(site: int, stock: str, cave: int, cell: int, field: int, skip: int) -> list:
    """Detour `mov eax,[esi+field]; test eax,eax; je skip` to set the font cell width first."""
    code = bytes.fromhex("c6050caec200") + bytes([cell, 0x8B, 0x46, field, 0x85, 0xC0])
    code += b"\x0f\x84" + struct.pack("<i", skip - (cave + len(code) + 6))
    return detour(site, bytes.fromhex(stock), cave, site + len(bytes.fromhex(stock)), code)

X360_LAYOUT = [
    immediate(0x59C728, "68", 232, 40), immediate(0x59C71C, "68", 756, 1200),
    immediate(0x53A631, "68", 293, 237), immediate(0x53A62C, "68", 424, 430), immediate(0x53A625, "68", 708, 812),
    immediate(0x53A663, "68", 292, 236), immediate(0x53A65E, "68", 426, 432),
    (0x53A676, bytes.fromhex("83f803"), bytes.fromhex("83f802")), (0x53A764, bytes.fromhex("83ff03"), bytes.fromhex("83ff02")),
    *widths(0x53A68B, 0x53A73D, stock=307, wide=272), immediate(0x539F94, "68", 314, 279),
    immediate(0x53A686, "68", 500, 531),
    immediate(0x53A7AC, "68", 314, 265), immediate(0x53A7A7, "68", 522, 553), immediate(0x53A7A0, "68", 673, 764),
    (0x53A79E, bytes.fromhex("6a23"), bytes.fromhex("6a46")),
    (0x49EAA1, bytes.fromhex("b020"), bytes.fromhex("b018")),
    (0x49EABF, bytes.fromhex("c6050eaec20024"), bytes.fromhex("c6050eaec200") + bytes([LINE_PITCH])),
    immediate(0x49EAFE, "b8", 628, 652), immediate(0x49EB39, "b8", 664, 680),
    immediate(0x54F363, "69d2", 0x2AA, 0x4CE), immediate(0x54F398, "69c0", 0x2AA, 0x4CE),
    immediate(0x54F3AB, "be", 0x2AA, 0x4CE),
]

ARMY_LIST_WIDTH, ARMY_PANEL_X, ARMY_PANEL_WIDTH = 335, -22, 413
ARMY_LIST_X = max(56, SAFE_LEFT)
ARMY_PANEL_BASE = min(826, SAFE_RIGHT - ARMY_PANEL_WIDTH - ARMY_PANEL_X)
ARMY_PANEL = [immediate(0x536026, "bf", 826, ARMY_PANEL_BASE),
              immediate(0x536007, "69d2", 0x500 - 826, 0x500 - ARMY_PANEL_BASE)]
OFFICER_PLATE_X = 22
ATTRIBUTE_LIST_WIDTH = 391

X360_PANELS = [
    immediate(0x595AC1, "68", 225, 321),
    imm8(0x595B3D, "83c2", 25, 35),
    imm8(0x595B6E, "8d47", 17, OFFICER_PLATE_X),
    imm8(0x595B71, "83c7", 28, OFFICER_PLATE_X + TEXT_INSET),
    imm8(0x595B83, "83c7", 32, 42),
    immediate(0x595BB6, "68", 189, 296),
    immediate(0x556D81, "68", 215, 321),
    immediate(0x556E7A, "68", 189, 301),
    imm8(0x55B55A, "8d45", 33, 32),
    immediate(0x55B55E, "68", 209, 321),
    imm8(0x55B578, "83c6", -8, -9),
    imm8(0x55B5DA, "83c2", 25, 31),
    imm8(0x55B612, "83c7", 28, 23),
    immediate(0x55B656, "68", 189, 301),
    immediate(0x56A7A1, "69c9", 483, 579),
    immediate(0x56A7B5, "8dbc02", -225, -321),
    immediate(0x529587, "69c9", 523, 576),
    immediate(0x52959B, "8d9c02", -225, -321),
    immediate(0x5295B0, "69c9", 710, 645),
    immediate(0x5295C4, "8d9c0a", -412, -390),
    immediate(0x5295DC, "bb", 298, 255),
    immediate(0x52D757, "69d2", 524, 555),
    immediate(0x52D76B, "8db402", -225, -321),
    immediate(0x52D77E, "69d2", 903, 806),
    immediate(0x52D792, "8db402", -604, -572),
    immediate(0x52D7A4, "be", 299, 234),
    immediate(0x527705, "69c9", 430, 454),
    immediate(0x5278A8, "b8", 1547, 1629),
    immediate(0x55742F, "69c9", 463, 537),
    immediate(0x557443, "8d9c0a", -215, -321),
    immediate(0x557456, "bb", 248, 216),
    immediate(0x557506, "69c9", 796, 710),
    immediate(0x557529, "c7442410", 484, 570),
    immediate(0x5577C0, "bd", 508, 594),
    immediate(0x5579F7, "bd", 484, 570), immediate(0x557AAF, "68", 484, 570), immediate(0x557B6D, "68", 484, 570),
    immediate(0x557AE8, "68", 508, 594), immediate(0x557B92, "68", 508, 594), immediate(0x557BA9, "68", 508, 594),
    immediate(0x55BAF0, "69c9", 471, 538),
    immediate(0x55BB04, "8dbc02", -225, -321),
    immediate(0x55BB15, "bf", 246, 217),
    immediate(0x55BBE7, "69f6", 782, 699),
    immediate(0x55BC0A, "c7442414", 498, 581),
    imm8(0x595ADE, "8d57", 35, 82),
    imm8(0x595AF2, "8d47", 73, 120),
    immediate(0x595B0F, "8d97", 157, 207),
    imm8(0x556D9F, "8d4e", 35, 82),
    imm8(0x556DB7, "8d46", 73, 120),
    immediate(0x556DD5, "8d86", 157, 207),
    imm8(0x55B57B, "8d57", 35, 92),
    *detour(0x55B58C, bytes.fromhex("6a46538d4749"), 0x5F5E00, 0x55B592, bytes.fromhex("6a46538d8782000000")),
    immediate(0x55B5AC, "8d97", 157, 217),
    imm8(0x56A859, "83c7", 73, 120),
    imm8(0x529666, "83c3", 73, 120),
    imm8(0x52D82A, "83c6", 73, 121),
    imm8(0x527832, "83c3", 73, 120),
    imm8(0x5574F0, "83c3", 73, 120),
    *detour(0x55BBA3, bytes.fromhex("689200000083c749"), 0x5F5E20, 0x55BBAB, bytes.fromhex("689100000081c782000000")),
    immediate(0x52E5CD, "68", 378, ATTRIBUTE_LIST_WIDTH),
    immediate(0x52F9CE, "8d8c02", -378, -ATTRIBUTE_LIST_WIDTH),
    imm8(0x52FA17, "6a", 122, 121),
    immediate(0x5332F8, "68", 203, 267),
    immediate(0x53343A, "68", 189, 253),
    imm8(0x533315, "8d4e", 21, 48),
    immediate(0x53332F, "8d86", 161, 188),
    imm8(0x533349, "8d4e", 56, 83),
    imm8(0x533372, "8d56", 66, 93),
    immediate(0x527418, "69c9", 510, 454),
    immediate(0x52742C, "8dbc02", -203, -267),
    immediate(0x527464, "bf", 307, 187),
    immediate(0x528F19, "8d8c0a", -203, -267),
    immediate(0x536654, "68", 245, 335),
    imm8(0x536675, "8d4d", 7, 12),
    imm8(0x53669A, "8d45", 42, 47),
    immediate(0x536694, "68", 147, 217),
    immediate(0x5366FD, "b8", 147, 217),
    imm8(0x53670E, "8d4428", 42, 47),
    immediate(0x536791, "8d8d", 203, 285),
    immediate(0x536828, "68", 189, 280),
    immediate(0x5368C4, "81c2", 210, 307),
    immediate(0x5368F3, "05", 210, 307),
    immediate(0x536970, "69d2", 351, ARMY_LIST_X + ARMY_LIST_WIDTH),
    immediate(0x536984, "8db402", -245, -ARMY_LIST_WIDTH),
    immediate(0x53699B, "be", 106, ARMY_LIST_X),
    imm8(0x535E6C, "8d53", -8, ARMY_PANEL_X),
    immediate(0x535E5D, "68", 294, ARMY_PANEL_WIDTH),
    (0x535EC1, bytes.fromhex("e80a590100"), bytes.fromhex("0f1f440000")),
    imm8(0x535EDB, "8d4e", 24, 12),
    imm8(0x538C4E, "6a", 24, 22),
    immediate(0x538CB0, "68", 858, 942),
    immediate(0x538CA3, "68", 154, 70),
    immediate(0x538C9C, "68", 318, 234),
    immediate(0x54FE19, "81c6", 409, 528),
    imm8(0x550821, "6a", 24, 22),
    immediate(0x59A712, "68", 192, 40), immediate(0x59A706, "68", 896, 1200),
    immediate(0x56A160, "bb", 600, 616),
    immediate(0x56A1A8, "c706", 636, 652),
    *cell_then(0x49EAE4, "8b4624 85c0 7434", 0x5F5F00, 29, 0x24, 0x49EB1F),
    *cell_then(0x49EB1F, "8b4620 85c0 7434", 0x5F5F40, 24, 0x20, 0x49EB5A),
]

WEAPON_ROW = 0x595050
WIDEST_WEAPON_NAME = 254
WEAPON_ROW_GROWTH = -(-(0x65 + WIDEST_WEAPON_NAME + TRAILING_GAP - 0x118) // SPACING_UNIT) * SPACING_UNIT
WEAPON_ROW_FRAMES = {
    0x5952DF: (0x5951B0, 0x5951E6, 366),
    0x526ED6: (0x526DB0, 0x526DE4, 378),
    0x554419: (0x554370, 0x554387, 376),
    0x584475: (0x584300, 0x584368, 366),
}


class Origin(NamedTuple):
    """An instruction that places a weapon list: its 32-bit value, stock, moves by step times what the list grows."""
    site: int
    opcode: str
    stock: int
    step: int


SLIDE_LONGER, X_MOVES_LEFT = 1, -1
KEEPS_LEFT_EDGE = ()
WEAPON_LIST_ORIGINS = {
    0x529721: [Origin(0x5296DC, "69ff", 0x19C, SLIDE_LONGER), Origin(0x5296F0, "8d940a", 0xE3, X_MOVES_LEFT)],
    0x529912: [Origin(0x529868, "69d2", 0x19E, SLIDE_LONGER), Origin(0x5298AF, "8d9402", -0x16E, X_MOVES_LEFT),
               Origin(0x5298EC, "c744240c", 0xE3, X_MOVES_LEFT)],
    0x52D21A: [Origin(0x52D16E, "69d2", 0x1A4, SLIDE_LONGER), Origin(0x52D1B5, "8d9402", -0x16E, X_MOVES_LEFT),
               Origin(0x52D1F2, "c7442410", 0xE3, X_MOVES_LEFT)],
    0x52D8ED: KEEPS_LEFT_EDGE,
    0x52EDC5: [Origin(0x52ED89, "8d9402", -0x16E, X_MOVES_LEFT), Origin(0x52ED90, "81fa", 0xE3, X_MOVES_LEFT),
               Origin(0x52ED9C, "c7442410", 0xE3, X_MOVES_LEFT)],
    0x5319CF: [Origin(0x531914, "8d8402", -0x150, X_MOVES_LEFT), Origin(0x53191D, "b8", 0xD4, X_MOVES_LEFT),
               Origin(0x531976, "8d8c02", -0x150, X_MOVES_LEFT), Origin(0x531983, "c7442410", 0xD4, X_MOVES_LEFT)],
    0x531D20: KEEPS_LEFT_EDGE,
    0x53C97C: [Origin(0x53C8C1, "8d8402", -0x150, X_MOVES_LEFT), Origin(0x53C8CA, "b8", 0xE3, X_MOVES_LEFT),
               Origin(0x53C920, "8dbc02", -0x150, X_MOVES_LEFT), Origin(0x53C92D, "c744240c", 0xE3, X_MOVES_LEFT)],
    0x53CCB2: KEEPS_LEFT_EDGE,
    0x5278C9: KEEPS_LEFT_EDGE,
    0x527AC9: [Origin(0x527A84, "c7442410", 0xE3, X_MOVES_LEFT), Origin(0x527A9A, "c7442410", 0xE3, X_MOVES_LEFT)],
    0x55462C: [Origin(0x554521, "8d940a", -0x150, X_MOVES_LEFT), Origin(0x55452A, "ba", 0xE3, X_MOVES_LEFT),
               Origin(0x55460A, "8d8c02", -0x178, X_MOVES_LEFT), Origin(0x55461E, "b9", 0xDC, X_MOVES_LEFT)],
    0x5846C3: [Origin(0x5845FC, "8d93", 0xEB, X_MOVES_LEFT), Origin(0x5846B9, "8d93", 0xE8, X_MOVES_LEFT)],
}

UPGRADE_SKILLS_GROUP = 831 - 187 + 378 + WEAPON_ROW_GROWTH
UPGRADE_SKILLS_SHIFT = 187 - (SAFE_LEFT + (SAFE_RIGHT - SAFE_LEFT - UPGRADE_SKILLS_GROUP) // 2)
UPGRADE_SKILLS_PANELS = [
    immediate(0x527719, "8d840a", -203, -267 - UPGRADE_SKILLS_SHIFT),
    immediate(0x527722, "b8", 227, 187 - UPGRADE_SKILLS_SHIFT),
    immediate(0x52776D, "bb", 474, 482 - UPGRADE_SKILLS_SHIFT),
    immediate(0x5277C7, "69c9", 806, 798 + UPGRADE_SKILLS_SHIFT),
    immediate(0x527882, "bf", 741, 831 - UPGRADE_SKILLS_SHIFT),
    immediate(0x527890, "69ff", 806, 798 + UPGRADE_SKILLS_SHIFT),
]


PANEL_GAP = 4 * SPACING_UNIT
WEAPON_LIST_WIDTH = 366 + WEAPON_ROW_GROWTH
CARD_PAGE_LIST_X = SAFE_LEFT + (SAFE_RIGHT - SAFE_LEFT - (WEAPON_LIST_WIDTH + PANEL_GAP + CARD_WIDTH)) // 2
CARD_PAGE_CARD_X = CARD_PAGE_LIST_X + WEAPON_LIST_WIDTH + PANEL_GAP
FUSION_LISTS = {"weapons": WEAPON_LIST_WIDTH, "attributes": ATTRIBUTE_LIST_WIDTH}
FUSION_WIDEST_LIST = max(FUSION_LISTS.values())
FUSION_CARD_X = (SAFE_LEFT + (SAFE_RIGHT - SAFE_LEFT - (FUSION_WIDEST_LIST + PANEL_GAP + CARD_WIDTH)) // 2
                 + FUSION_WIDEST_LIST + PANEL_GAP)
FUSION_WEAPON_LIST_X = FUSION_CARD_X - PANEL_GAP - WEAPON_LIST_WIDTH
FUSION_ATTRIBUTE_LIST_X = FUSION_CARD_X - PANEL_GAP - ATTRIBUTE_LIST_WIDTH
STOCK_FUSION_CARD_X, STOCK_TRANSFER_CARD_X, STOCK_ATTRIBUTE_LIST_X = 0x273, 0x274, 0xDF
UPGRADE_LIST_WIDTH = 378 + WEAPON_ROW_GROWTH
UPGRADE_LIST_X = SAFE_LEFT + (SAFE_RIGHT - SAFE_LEFT - (UPGRADE_LIST_WIDTH + PANEL_GAP + CARD_WIDTH)) // 2
UPGRADE_COLUMN_X = UPGRADE_LIST_X + UPGRADE_LIST_WIDTH + PANEL_GAP
STOCK_UPGRADE_COLUMN_X, STOCK_CARD_WIDTH, PAGE_ARROW = 0x27C, 0x1D8, 42
UPGRADE_ARROW_X = UPGRADE_COLUMN_X + CARD_WIDTH // 2 - PAGE_ARROW // 2
UPGRADE_MESSAGE_X = UPGRADE_COLUMN_X + 0x2B8 - STOCK_UPGRADE_COLUMN_X
CARD_PAGE_LIST_SHIFT = {
    0x5846C3: 0xE8 - CARD_PAGE_LIST_X,
    0x529912: 0xE3 - CARD_PAGE_LIST_X,
    0x529721: 0xE3 - CARD_PAGE_LIST_X,
    0x5319CF: 0xD4 - CARD_PAGE_LIST_X,
    0x527AC9: 0xE3 - UPGRADE_LIST_X,
    0x53C97C: 0xE3 - CARD_PAGE_LIST_X,
    0x52D21A: 0xE3 - FUSION_WEAPON_LIST_X,
    0x52EDC5: 0xE3 - FUSION_WEAPON_LIST_X,
}
UPGRADE_WEAPONS_PAGE = [
    immediate(0x527BE8, "bf", STOCK_UPGRADE_COLUMN_X, UPGRADE_COLUMN_X),
    immediate(0x527BF2, "69c9", 0x500 - STOCK_UPGRADE_COLUMN_X, 0x500 - UPGRADE_COLUMN_X),
    immediate(0x527C92, "b9", STOCK_UPGRADE_COLUMN_X + STOCK_CARD_WIDTH // 2 - PAGE_ARROW // 2, UPGRADE_ARROW_X),
    immediate(0x527C61, "69c9", 0x500 - 0x353, 0x500 - UPGRADE_ARROW_X),
    immediate(0x527D47, "bb", STOCK_UPGRADE_COLUMN_X, UPGRADE_COLUMN_X),
    immediate(0x527D28, "69c9", 0x500 - STOCK_UPGRADE_COLUMN_X, 0x500 - UPGRADE_COLUMN_X),
    immediate(0x527E62, "68", 0x2B8, UPGRADE_MESSAGE_X),
    immediate(0x527E80, "bf", 0x2B8, UPGRADE_MESSAGE_X),
]
STOCK_PICK_CARD_X = 0x273
CARD_PAGES = [
    immediate(0x5846EF, "8d83", 0x264, CARD_PAGE_CARD_X),
    immediate(0x5847AD, "81c3", 0x279, CARD_PAGE_CARD_X + THUMBNAIL_X),
    immediate(0x584635, "8dab", 0x2F7, CARD_PAGE_CARD_X + 0x2F7 - 0x264),
    immediate(0x529A90, "be", STOCK_PICK_CARD_X, CARD_PAGE_CARD_X),
    immediate(0x529A71, "69f6", 0x500 - STOCK_PICK_CARD_X, 0x500 - CARD_PAGE_CARD_X),
    immediate(0x529012, "68", STOCK_PICK_CARD_X, CARD_PAGE_CARD_X),
    immediate(0x529052, "68", STOCK_PICK_CARD_X + 0x15, CARD_PAGE_CARD_X + THUMBNAIL_X),
    *[immediate(va, "bf", STOCK_PICK_CARD_X + 0xD0, CARD_PAGE_CARD_X + TEXT_COLUMN) for va in (0x5290EA, 0x5291CC)],
    immediate(0x531B5E, "bb", 0x25D, CARD_PAGE_CARD_X),
    immediate(0x531B3F, "69c9", 0x500 - 0x25D, 0x500 - CARD_PAGE_CARD_X),
    immediate(0x53CAF5, "bf", 0x267, CARD_PAGE_CARD_X),
    immediate(0x53CAD6, "69c9", 0x500 - 0x267, 0x500 - CARD_PAGE_CARD_X),
    immediate(0x52908A, "68", STOCK_PICK_CARD_X + 0x10, CARD_PAGE_CARD_X + 0x10),
]
SKILL_LIST_WIDTH = 267
ATTRIBUTES_LIST_X = CARD_PAGE_CARD_X - PANEL_GAP - SKILL_LIST_WIDTH
ATTRIBUTES_ARROW_X = CARD_PAGE_CARD_X + CARD_WIDTH // 2 - PAGE_ARROW // 2
ATTRIBUTES_TEXT_X = CARD_PAGE_CARD_X + 0x2A8 - STOCK_PICK_CARD_X
ATTRIBUTES_PAGE = [
    immediate(0x528F27, "b9", 308, ATTRIBUTES_LIST_X),
    immediate(0x528F05, "69c9", 511, ATTRIBUTES_LIST_X + SKILL_LIST_WIDTH),
    immediate(0x52921D, "bf", 0x276, CARD_PAGE_CARD_X),
    immediate(0x529227, "69c9", 0x500 - 0x276, 0x500 - CARD_PAGE_CARD_X),
    immediate(0x5292A8, "b9", 0x350, ATTRIBUTES_ARROW_X),
    immediate(0x5292BB, "69c9", 0x500 - 0x350, 0x500 - ATTRIBUTES_ARROW_X),
    immediate(0x52934A, "be", 0x2A8, ATTRIBUTES_TEXT_X),
    immediate(0x52931F, "69db", 0x500 - 0x2A8, 0x500 - ATTRIBUTES_TEXT_X),
]
FUSION_ARROW_X = FUSION_CARD_X + CARD_WIDTH // 2 - PAGE_ARROW // 2
FUSION_DIALOG_X = FUSION_CARD_X + 0x2A5 - STOCK_FUSION_CARD_X
TRANSFER_CARD_Y = 0xDD  # 0x52FC55 loads it
ATTRIBUTE_ALPHA = 0x80  # 0x52F9A9 computes the list's alpha from its resting x
FUSION_SECOND_CARD_X = FUSION_ATTRIBUTE_LIST_X + 0xF1 - STOCK_ATTRIBUTE_LIST_X
FUSION_PAGE = [
    immediate(0x52D4E8, "bf", STOCK_FUSION_CARD_X, FUSION_CARD_X),
    immediate(0x52D3A4, "69c9", 0x500 - STOCK_FUSION_CARD_X, 0x500 - FUSION_CARD_X),
    immediate(0x52D604, "bf", STOCK_FUSION_CARD_X, FUSION_CARD_X),
    immediate(0x52D59E, "69c9", 0x500 - STOCK_FUSION_CARD_X, 0x500 - FUSION_CARD_X),
    immediate(0x52D5CD, "68", STOCK_FUSION_CARD_X, FUSION_CARD_X),
    immediate(0x52D5C8, "68", 0xF1, FUSION_SECOND_CARD_X),
    immediate(0x52D5FA, "bf", 0xF1, FUSION_SECOND_CARD_X),
    # 0x52D5FF computes the card's y from its x; it stays 0x97.
    imm8(0x52D5FF, "8d5f", -0x5A, 0x97 - FUSION_SECOND_CARD_X),
    immediate(0x52D555, "b9", 0x34A, FUSION_ARROW_X),
    immediate(0x52D524, "69c9", 0x500 - 0x34A, 0x500 - FUSION_ARROW_X),
    immediate(0x52D465, "b9", STOCK_ATTRIBUTE_LIST_X, FUSION_ATTRIBUTE_LIST_X),
    immediate(0x52D46F, "69c9", 0x259, FUSION_ATTRIBUTE_LIST_X + ATTRIBUTE_LIST_WIDTH),
    immediate(0x52D483, "8d8c0a", -0x17A, -ATTRIBUTE_LIST_WIDTH),
    immediate(0x52D48A, "81f9", STOCK_ATTRIBUTE_LIST_X, FUSION_ATTRIBUTE_LIST_X),
    immediate(0x52D492, "b9", STOCK_ATTRIBUTE_LIST_X, FUSION_ATTRIBUTE_LIST_X),
    immediate(0x52D4B7, "68", 0x17A, ATTRIBUTE_LIST_WIDTH),
    immediate(0x52EEFC, "68", STOCK_FUSION_CARD_X, FUSION_CARD_X),
    immediate(0x52EF14, "68", STOCK_FUSION_CARD_X, FUSION_CARD_X),
    immediate(0x52EF88, "68", STOCK_FUSION_CARD_X + 0x10, FUSION_CARD_X + 0x10),
    immediate(0x52ED42, "b8", 0x2A5, FUSION_DIALOG_X),
    immediate(0x52ED32, "68", 0x2A5, FUSION_DIALOG_X),
    immediate(0x52FC5A, "68", STOCK_TRANSFER_CARD_X, FUSION_CARD_X),
    immediate(0x52FC69, "68", STOCK_TRANSFER_CARD_X, FUSION_CARD_X),
    immediate(0x52FCD9, "68", STOCK_TRANSFER_CARD_X + 0x10, FUSION_CARD_X + 0x10),
    immediate(0x52FA59, "b8", STOCK_TRANSFER_CARD_X, FUSION_CARD_X),
    immediate(0x52FA3A, "69c9", 0x500 - STOCK_TRANSFER_CARD_X, 0x500 - FUSION_CARD_X),
    immediate(0x52FB5B, "bf", STOCK_TRANSFER_CARD_X, FUSION_CARD_X),
    immediate(0x52FB6A, "69c9", 0x500 - STOCK_TRANSFER_CARD_X, 0x500 - FUSION_CARD_X),
    immediate(0x52F9A2, "b9", STOCK_ATTRIBUTE_LIST_X, FUSION_ATTRIBUTE_LIST_X),
    imm8(0x52F9A9, "8d69", ATTRIBUTE_ALPHA - STOCK_ATTRIBUTE_LIST_X, ATTRIBUTE_ALPHA - FUSION_ATTRIBUTE_LIST_X),
    immediate(0x52F9BA, "69c9", 0x259, FUSION_ATTRIBUTE_LIST_X + ATTRIBUTE_LIST_WIDTH),
    *detour(0x52CCA5, bytes.fromhex("6bc969 81c187020000"), CAVE + 0x700, 0x52CCAE,
            b"\x69\xc9" + p32(ATTRIBUTE_STEP) + b"\x81\xc1" + p32(FUSION_CARD_X + CARD_PADDING)),
    *detour(0x52CCF2, bytes.fromhex("6bc94d 99 83e21f"), CAVE + 0xBA0, 0x52CCF9,
            b"\x69\xc9" + p32(TAG_STEP) + bytes.fromhex("99 83e21f")),
    *detour(0x52CD02, bytes.fromhex("6a1c 6a46 6a00 81c144030000 684a010000"), CAVE + 0xBC0, 0x52CD13,
            bytes.fromhex("6a1c 68") + p32(TAG_WIDTH) + bytes.fromhex("6a00 81c1") + p32(FUSION_CARD_X + TEXT_COLUMN)
            + b"\x68" + p32(TRANSFER_CARD_Y + TAG_Y)),
]
EQUIPMENT_LEFT = SAFE_LEFT + (SAFE_RIGHT - SAFE_LEFT - (CARD_WIDTH + PANEL_GAP + PORTRAIT_WIDTH)) // 2
EQUIPMENT_RIGHT = EQUIPMENT_LEFT + CARD_WIDTH + PANEL_GAP
EQUIPMENT_ROW_PLATE, EQUIPMENT_FIRST_ROW_Y, EQUIPMENT_ROW_START = -0x60, 131, -210
EQUIPMENT_ROW_X = EQUIPMENT_LEFT - EQUIPMENT_ROW_PLATE
EQUIPMENT_STAT_X, EQUIPMENT_PROFICIENCY_X = EQUIPMENT_RIGHT + 0x2E8 - 0x2D4, EQUIPMENT_RIGHT + 0x2DC - 0x2D4
EQUIPMENT_PAGE = [
    immediate(0x598DF0, "be", 0xE3, EQUIPMENT_LEFT),
    immediate(0x598DE7, "8db402", -0x1D8, -CARD_WIDTH),
    immediate(0x598DD3, "69f6", 0xE3 + 0x1D8, EQUIPMENT_LEFT + CARD_WIDTH),
    immediate(0x598BBD, "be", 0xEA, EQUIPMENT_ROW_X),
    # 0x598BD5 computes the first row's y from the rows' x.
    imm8(0x598BD5, "8d7e", EQUIPMENT_FIRST_ROW_Y - 0xEA, EQUIPMENT_FIRST_ROW_Y - EQUIPMENT_ROW_X),
    immediate(0x598C0C, "69c0", 0xEA - EQUIPMENT_ROW_START, EQUIPMENT_ROW_X - EQUIPMENT_ROW_START),
    immediate(0x5988C8, "b8", 0x2D4, EQUIPMENT_RIGHT),
    immediate(0x5988A7, "69c9", 0x500 - 0x2D4, 0x500 - EQUIPMENT_RIGHT),
    immediate(0x598954, "c744243c", 0x2E8, EQUIPMENT_STAT_X),
    immediate(0x59892F, "69c9", 0x500 - 0x2E8, 0x500 - EQUIPMENT_STAT_X),
    immediate(0x598B4A, "b8", 0x2DC, EQUIPMENT_PROFICIENCY_X),
    immediate(0x598B2B, "69d2", 0x500 - 0x2DC, 0x500 - EQUIPMENT_PROFICIENCY_X),
]
RESULT_CARD_X = min(0x241, SAFE_RIGHT - CARD_WIDTH)
RESULT_CARD = [immediate(0x583D47, "8d8f", 0x241, RESULT_CARD_X),
               immediate(0x583D86, "81c7", 0x241 + 0x15, RESULT_CARD_X + THUMBNAIL_X)]
CARD_THUMBNAILS = [
    *[(va, bytes.fromhex(op + "15"), bytes.fromhex(op) + bytes([THUMBNAIL_X])) for va, op in (
        (0x531BD7, "83c3"), (0x529AD8, "8d46"), (0x527DEC, "8d43"), (0x52D408, "8d57"), (0x52D69C, "8d4f"),
        (0x598E55, "8d4e"), (0x55480F, "83c6"), (0x5546C5, "83c7"), (0x53CB6B, "83c7"))],
    immediate(0x52EF51, "68", STOCK_FUSION_CARD_X + 0x15, FUSION_CARD_X + THUMBNAIL_X),
    immediate(0x52FCA2, "68", STOCK_TRANSFER_CARD_X + 0x15, FUSION_CARD_X + THUMBNAIL_X),
]


def weapon_row_edits() -> list:
    """The wider weapon row, every frame drawn around it, and every list origin that moves with it."""
    grow = WEAPON_ROW_GROWTH
    return [*widths(0x59506C, stock=350, wide=350 + grow), immediate(0x595135, "8dbc39", 0x118, 0x118 + grow),
            *[edit for _, frame, stock in WEAPON_ROW_FRAMES.values()
              for edit in widths(frame, stock=stock, wide=stock + grow)],
            *[immediate(va, opcode, stock, stock + step * CARD_PAGE_LIST_SHIFT.get(call, grow))
              for call, sites in WEAPON_LIST_ORIGINS.items() for va, opcode, stock, step in sites]]


MOZ_LAYOUT = [
    (0x5A66F3, bytes.fromhex("bb1a020000"), bytes.fromhex("bb26010000")),
    (0x5A6700, bytes.fromhex("681a020000"), bytes.fromhex("6826010000")),
    *widths(0x5A6783, stock=641, wide=906),
    (0x580780, bytes.fromhex("beb6010000"), bytes.fromhex("beab000000")),
    (0x58076A, bytes.fromhex("68b6010000"), bytes.fromhex("68ab000000")),
    *widths(0x580791, stock=641, wide=906),
    *weapon_row_edits(),
    *widths(0x552E76, stock=212, wide=362), *widths(0x552F09, stock=189, wide=339),
    *widths(0x552F7F, stock=392, wide=472),
    (0x553139, bytes.fromhex("69c96c010000"), bytes.fromhex("69c949010000")),
    (0x55315E, bytes.fromhex("bfec000000"), bytes.fromhex("bfc9000000")),
    (0x5531BB, bytes.fromhex("69c9d4020000"), bytes.fromhex("69c9a1020000")),
    (0x5531DA, bytes.fromhex("bf2c020000"), bytes.fromhex("bf5f020000")),
    *widths(0x56108C, stock=756, wide=1229),
    *widths(0x561098, stock=262, wide=25),
    *box("narration").edits(),
    imm8(0x55B624, "83c7", 32, 38),
]

LAYOUT_TWEAKS = [
    immediate(0x53A699, "68", 528, 563),
    imm8(0x53A74E, "83c3", 28, 32),
    (0x71029C, p32(272), p32(292)),
    immediate(0x53A620, "68", 188, 196),
    immediate(0x53A655, "68", 182, 190),
    *widths(0x598395, stock=257, wide=297),
    *widths(0x5982D3, 0x59840D, stock=541, wide=581),
    *widths(0x598495, 0x5984E5, stock=497, wide=537),
    *widths(0x5984DD, stock=556, wide=516),
    *widths(0x59853F, stock=535, wide=575),
    *widths(0x598534, stock=507, wide=467),
]

# 0x55EDC0 adds 4 px a glyph from a counter that 0x55EE98 resets only at line x 0x168, so at any other x the text runs
# off screen.
PAGE_ORIGIN = [
    (0x55EEAD, bytes.fromhex("8d4c8a02"), bytes.fromhex("8d4a0290")),
]

CAPTION_LINES = [
    (0x56A1DC, bytes.fromhex("890e"), bytes.fromhex("9090")),
    (0x56A1E2, bytes.fromhex("890a"), bytes.fromhex("9090")),
]

FUSION_CELL_PLATE = 100
# 0x52C900 takes the level in ecx, the attribute in edx, then x and y on the stack. 0x591810 takes attribute, level, x,
# y and layer, all on the stack.
FUSION_CELL = assembled(0x52C900, b"\xc6\x05" + p32(CELL_PLATE) + bytes([FUSION_CELL_PLATE]),
                        bytes.fromhex("6a00 ff74240c ff74240c 51 52"),
                        0x591810, bytes.fromhex("83c414") + b"\xc6\x05" + p32(CELL_PLATE) + b"\x00\xc3")
ATTRIBUTE_GRIDS = [
    (0x52C900, bytes.fromhex("81ec80000000 a1e4057c00 33c4 8944247c 53 55 8bac2490000000 56 33f6 b81c000000 57"),
     FUSION_CELL),
    *detour(0x5919DB, bytes.fromhex("6a62 e85eafffff"), CAVE + 0xBE0, 0x5919E2,
            b"\x0f\xb6\x05" + p32(CELL_PLATE) + bytes.fromhex("85c0 7502 b062 50"), call=0x58C940),
    *detour(0x52EB5B, bytes.fromhex("6a1c 6a62 6a00 52 55"), CAVE + 0xC00, 0x52EB63,
            bytes.fromhex("6a1c 68") + p32(ATTRIBUTE_CELL) + bytes.fromhex("6a00 52 55")),
    *detour(0x59556B, bytes.fromhex("6a1c 6a62 53 52 51"), CAVE + 0x1C0, 0x595572,
            bytes.fromhex("6a1c 68") + p32(ATTRIBUTE_CELL) + bytes.fromhex("53 52 51")),
    *detour(0x526C51, bytes.fromhex("6bc969 99 83e203"), CAVE + 0x1E0, 0x526C58,
            b"\x69\xc9" + p32(ATTRIBUTE_STEP) + bytes.fromhex("99 83e203")),
    *detour(0x526C98, bytes.fromhex("6a1c 6a62 56 52 51"), CAVE + 0x200, 0x526C9F,
            bytes.fromhex("6a1c 68") + p32(ATTRIBUTE_CELL) + bytes.fromhex("56 52 51")),
]

DIGIT_INK_TABLE = bytes([0] + [round(DIGIT_INK_LEFT[d]) for d in "123456789"])
WEAPON_CARD = [
    immediate(0x595360, "81c6", 0xBB, TEXT_COLUMN),
    immediate(0x5953BF, "8d9408", 0xBD, TEXT_COLUMN + PLUS_PEN_GAP),
    # 0x719799 is "%d", the tail of the stock "+%d" at 0x719798.
    immediate(0x595437, "68", 0x71979C, 0x719799),
    # edx is free from 0x595452 until 0x595465 loads it.
    *detour(0x595452, bytes.fromhex("81c147010000 8d442454"), CAVE + 0xB40, 0x59545C,
            b"\x81\xc1" + p32(ATTACK_VALUE_INK_X) + bytes.fromhex("8d442454 0fb610 0fbe92")
            + p32(CAVE + 0xB80 - ord("0")) + bytes.fromhex("29d1")),
    (CAVE + 0xB80, b"\xcc" * 10, DIGIT_INK_TABLE),
    immediate(0x59549D, "81c5", 0xD0, TEXT_COLUMN),
    *[(va, bytes.fromhex(op) + bytes([stock]), bytes.fromhex(op) + bytes([new])) for va, op, stock, new in (
        (0x59537F, "8d45", 0x2D, NAME_Y), (0x5953E2, "8d45", 0x2D, NAME_Y),
        (0x59540E, "8d55", 0x48, ATTACK_LABEL_Y), (0x59544E, "83c5", 0x4B, ATTACK_LABEL_Y + ATTACK_VALUE_DROP),
        (0x5954AA, "83c0", 0x6D, TAG_Y), (0x52EA7C, "83c0", 0x6D, TAG_Y), (0x52EBB3, "83c1", 0x6D, TAG_Y),
        (0x5986DE, "8d4b", 0x6D, TAG_Y))],
    *[immediate(va, "68", 0xA0 + 0x6D, 0xA0 + TAG_Y) for va in (0x5290F8, 0x529142, 0x5291DF)],
]

SKILL_TAGS = [
    *detour(0x5954B9, bytes.fromhex("83c601 83c414 83c54d"), CAVE + 0x220, 0x5954C2,
            bytes.fromhex("83c601 83c414 81c5") + p32(TAG_STEP)),
    *detour(0x52EA97, bytes.fromhex("83c34d 83fd03"), CAVE + 0x240, 0x52EA9D,
            bytes.fromhex("81c3") + p32(TAG_STEP) + bytes.fromhex("83fd03")),
    *detour(0x52EBC1, bytes.fromhex("83c704 83c64d"), CAVE + 0x260, 0x52EBC7,
            bytes.fromhex("83c704 81c6") + p32(TAG_STEP)),
    *detour(0x52913C, bytes.fromhex("6a1c 6a46 6a00"), CAVE + 0x280, 0x529142,
            bytes.fromhex("6a1c 68") + p32(TAG_WIDTH) + bytes.fromhex("6a00")),
    *detour(0x529150, bytes.fromhex("83c74d 83c501"), CAVE + 0x2A0, 0x529156,
            bytes.fromhex("81c7") + p32(TAG_STEP) + bytes.fromhex("83c501")),
    *detour(0x5291EB, bytes.fromhex("83c74d 83c414"), CAVE + 0x2C0, 0x5291F1,
            bytes.fromhex("81c7") + p32(TAG_STEP) + bytes.fromhex("83c414")),
    *[(va, bytes.fromhex("81ff2a040000"), b"\x81\xff" + p32(CARD_PAGE_CARD_X + TEXT_COLUMN + 3 * TAG_STEP))
      for va in (0x529156, 0x5291F4)],
    immediate(0x52EA4C, "81c3", 0xD0, TEXT_COLUMN),
    immediate(0x52EB99, "81c6", 0xD0, TEXT_COLUMN),
    *detour(0x5986D6, bytes.fromhex("6bd24d 6a1c 6a46"), CAVE + 0xB00, 0x5986DD,
            b"\x69\xd2" + p32(TAG_STEP) + bytes.fromhex("6a1c 68") + p32(TAG_WIDTH)),
    immediate(0x5986E2, "8d842a", 0xD0, TEXT_COLUMN),
]

CODE_EDITS = (CODE_EDITS + MOZ_LAYOUT + X360_LAYOUT + X360_PANELS
              + UPGRADE_SKILLS_PANELS + LAYOUT_TWEAKS + PAGE_ORIGIN + CAPTION_LINES + ATTRIBUTE_GRIDS + SKILL_TAGS + WEAPON_CARD
              + CARD_PAGES + CARD_THUMBNAILS + UPGRADE_WEAPONS_PAGE
              + ATTRIBUTES_PAGE + FUSION_PAGE + RESULT_CARD + ARMY_PANEL + EQUIPMENT_PAGE)

LATIN_TOKEN = 0x1000

def _fullwidth(byte: int) -> int:
    return {0x20: 0x8140, 0x22: 0x814A, 0x27: 0x8166}.get(byte) or int.from_bytes(
        chr(byte + 0xFEE0).encode("cp932"), "big")

FONT_ROUTE = [
    (0x549A49, bytes.fromhex("752a"), bytes.fromhex("9090")),
    (0x549A4B, bytes.fromhex("8b35bcba7900 8b0db8ba7900 33c0 85f6 7665 8a54240c 3a140874 61 83c001 3bf0 77f4"
                             " 5f b808000000 5e c3 3c02 7549"),
     bytes.fromhex("0fb744240c 2d") + p32(LATIN_TOKEN) + bytes.fromhex(f"83f8{LATIN_COUNT - 1:02x} 7707 05")
     + p32(LATIN_GLYPH) + bytes.fromhex("eb66 2d") + p32(SURROGATE_CODE - LATIN_TOKEN)
     + bytes.fromhex(f"83f8{len(SURROGATE_LETTERS) - 1:02x} 770e 05") + p32(SURROGATE_GLYPH)
     + bytes.fromhex("eb55" + " 90" * 7)),

    *[(0x79BA98 + 2 * b, struct.pack("<H", _fullwidth(b)), struct.pack("<H", LATIN_TOKEN + b - LATIN_FIRST))
      for b in range(LATIN_FIRST, LATIN_FIRST + LATIN_COUNT) if b not in b"\\`{|}"],
]

def settings_rows(rows: int, moving_fix: bool = False) -> list:
    """The cursor list: LIFE and EVENTS, the language rows, FOV, frame rate, vsync and, in dev builds only, the moving
    camera fix, then DEFAULT.

    FRAME SKIP has no row: frame skip is always on. Its getter (0x475B20), the only reader of its saved byte
    (0x801525), returns 0 (on) whatever the save holds, so the present (0x5CB168) always runs the clock's catch-up and
    a slow frame never slows the game. The stock row 2 toggle (0x56B91E) would flip the byte on the row now in its
    place: it is jumped over, so only LIFE and EVENTS have a stock toggle (both stepped by the runtime's hook)."""
    count = 6 + rows + moving_fix
    return [
        (0x475B20, bytes.fromhex("0fb60525158000"), bytes.fromhex("33c0 9090909090")),
        (0x56B91C, bytes.fromhex("7535"), bytes.fromhex("eb35")),

        (0x56B2ED, bytes.fromhex("015010 c740140b000000 c7401800000000"),
         bytes.fromhex(f"6a{count:02x} 8f4010 c740140b000000 83601800 90")),
        (0x56B60B, bytes.fromhex("83ea01"), bytes([0x83, 0xEA, count - 2])),
        (0x56B750, bytes.fromhex("83ea01"), bytes([0x83, 0xEA, count - 2])),
        (0x56B7E4, bytes.fromhex("83fe03"), bytes([0x83, 0xFE, count - 1])),
        (0x56B806, bytes.fromhex("83fe03"), bytes([0x83, 0xFE, count - 1])),

        (0x56B86A, bytes.fromhex("83c603 83c414 81e603000080 7905 4e 83cefc 46"),
         bytes.fromhex("83c414 4e 7904 8b7510 4e") + b"\x90" * 9),
        (0x56B8AB, bytes.fromhex("83c601 83c414 81e603000080 7905 4e 83cefc 46"),
         bytes.fromhex("83c414 46 3b7510 7c02 33f6") + b"\x90" * 8),
    ]


DSBCAPS_CTRL3D, DSBCAPS_MUTE3DATMAXDISTANCE = 0x10, 0x20000
SOUND_3D = [(0x67ACF4, bytes.fromhex("814c241c") + p32(DSBCAPS_CTRL3D | DSBCAPS_MUTE3DATMAXDISTANCE),
             bytes.fromhex("814c241c") + p32(DSBCAPS_CTRL3D)),
            (0x72D6A0, struct.pack("<f", 0.52), struct.pack("<f", 1.0))]

# The jl at 0x5E1F0D is always taken (edi is a channel, 0 to 15), so the stock code from 0x5E1F0F to 0x5E1F69 never
# runs and has room for a push wider than the stock one at 0x5E1F6A.
SE_RESET, SE_RESET_PUSH = 0x5E1F0D, 0x5E1F37
SE_PRECISION = [
    (0x5E19A7, bytes.fromhex("0fb64c2414"), bytes.fromhex("0fb74c2414")),
    (0x5E19C0, bytes.fromhex("dc35d8557000"), bytes.fromhex("dc3540e37000")),  # 0x70E340 holds the double 16383.0
    (0x5E2011, bytes.fromhex("8bcb 6bc97f b809000280 f7e9 03d1 c1fa0d 8bc2 c1e81f 03c2"),
     bytes.fromhex("8bc3 eb14") + b"\x90" * 20),
    (0x5E202C, bytes.fromhex("88442418"), bytes.fromhex("89442418")),
    (0x5E0FCC, bytes.fromhex("0fb7c8 6bc97f 66a3aca64001 b809000280 f7e9 03d1 c1fa0d 8bc2 c1e81f 03c2"),
     bytes.fromhex("66a3aca64001 0fb7c0 eb14") + b"\x90" * 20),
    (0x5E1C90, bytes.fromhex("0fb70daca64001 6bc97f b809000280 f7e9 03d1 c1fa0d 8bc2 c1e81f 03c2"),
     bytes.fromhex("0fb705aca64001 eb14") + b"\x90" * 20),
    (SE_RESET, bytes.fromhex("7c5b"), b"\x7c" + bytes([SE_RESET_PUSH - (SE_RESET + 2)])),
    (SE_RESET_PUSH, bytes.fromhex("6a04 8d44242c d95c2434 50 55 e83845ffff"),
     assembled(SE_RESET_PUSH, bytes.fromhex("68ff3f0000 57"), 0x5E1980, bytes.fromhex("83c408"),
               b"\xeb" + bytes([0x5E1F75 - (SE_RESET_PUSH + 16)]), b"\x90")),
]

STAGE_DUCK = [
    (0x4F4FDC, bytes.fromhex("8d0440 99 83e203 03c2 c1f802"),
     bytes.fromhex("eb0a") + b"\x90" * 10),
    (0x4F4FFB, bytes.fromhex("03c9 03c9 b867666666 f7e9 d1fa 8bc2 c1e81f 03c2"),
     bytes.fromhex("8bc1 eb10") + b"\x90" * 16),
]

# 0x4A962A stores through edi and pops it, so the push and the lea must come before the null test that jumps there.
PATH_CELL_START = 0x4A9572
PATH_CELLS = [(PATH_CELL_START,
               bytes.fromhex("8b03 85c0 0f84bc000000 8b00 0fb6401d 85c0 57 8d7b04"),
               bytes.fromhex("57 8d7b04 8b03 85c0") + b"\x0f\x84" + struct.pack("<i", 0x4A962A - 0x4A9580)
               + bytes.fromhex("8b00 0fb6401d 85c0"))]

AXIS_NEGATIVE_HALF, AXIS_POSITIVE_HALF = 1, 0
AXIS_RIGHT_X, AXIS_RIGHT_Y = 3, 4
CAMERA_BINDINGS, CAMERA_BINDING_BYTES = 0x5E378D, 0x41
IS_AXIS_PUSH, DIRECTION_PUSH, INDEX_PUSH = 0x22, 0x2D, 0x38
PAD_CAMERA = [
    (CAMERA_BINDINGS + CAMERA_BINDING_BYTES * n + at, bytes([0x6A, stock]), bytes([0x6A, value]))
    for n, (direction, axis) in enumerate([(AXIS_NEGATIVE_HALF, AXIS_RIGHT_Y), (AXIS_POSITIVE_HALF, AXIS_RIGHT_Y),
                                           (AXIS_NEGATIVE_HALF, AXIS_RIGHT_X), (AXIS_POSITIVE_HALF, AXIS_RIGHT_X)])
    for at, stock, value in [(IS_AXIS_PUSH, 0, 1), (DIRECTION_PUSH, 0, direction), (INDEX_PUSH, 0xFF, axis)]
    if value != stock
]

SAVED_PAD = [(0x5E3C43, bytes.fromhex("750c"), bytes.fromhex("eb0c"))]

# The je at 0x5D99A5 lands on 0x5D99B1, so that edit must start exactly there.
SYNC_INPUT_AFTER_PRESENT = [
    (0x5D992A, bytes.fromhex("e86145fdff"), b"\x90" * 5),
    (0x5D99B1, bytes.fromhex("b968457a00 e98516ffff"),
     rel32(b"\xe9", 0x5D99B1, CAVE + 0xC20) + b"\x90" * 5),
    (CAVE + 0xC20, b"\xcc" * 15,
     assembled(CAVE + 0xC20, bytes.fromhex("b968457a00"), 0x5CB040,
               rel32(b"\xe9", CAVE + 0xC2A, 0x5ADE90))),
]

ALLY_ATTACKS = [(0x447D14, b"\x75\x64", b"\xeb\x64")]

# Stock's D3DX hands out a shader constant as minus its address and takes a value with bit 31 clear for a name
# (0x6B9E05), so a constant above 2 GB reads as a name. A handle is now bit 31 over half the constant's address.
EAX, ECX, ESI, EDI = 0, 1, 6, 7
HANDLE_READS = {
    0x6B9E11: EDI, 0x6BA022: ECX, 0x6BA096: EAX, 0x6BA0E7: EAX, 0x6BA125: EAX, 0x6BA145: EAX, 0x6BA17E: EAX,
    0x6BA1BC: EDI, 0x6BA20E: ESI, 0x6BA25A: ESI, 0x6BA2A6: ESI, 0x6BA2F2: ESI, 0x6BA33E: ESI, 0x6BA38A: ESI,
    0x6BA3D6: ESI, 0x6BA421: ESI, 0x6BA46D: ESI, 0x6BA4B8: ESI, 0x6BA504: ESI, 0x6BA550: ESI, 0x6BA59B: ESI,
    0x6BA5E7: ESI,
}
HANDLE_RETURNS = (0x6BA0DF, 0x6BA13D, 0x6BA1A9)
# With no constant, 0x6BA110, 0x6BA170 and 0x6BA1A7 jump to the pop two bytes into a return, which the new jump covers.
NO_HANDLE_JUMPS = {0x6BA110: 0xCF, 0x6BA170: 0xCD, 0x6BA1A7: 0x02}
MAKE_HANDLE = CAVE + 0xC80
MAKE_HANDLE_CODE = bytes.fromhex("85c0 7403 f9 d1d8 5d c20c00")
SHADER_HANDLES = [
    *[(va, bytes([0xF7, 0xD8 + register]), bytes([0xD1, 0xE0 + register])) for va, register in HANDLE_READS.items()],
    *[(va, bytes.fromhex("f7d8 5d c20c00"), rel32(b"\xe9", va, MAKE_HANDLE) + b"\x90") for va in HANDLE_RETURNS],
    *[(va, bytes([0xEB, step]), bytes([0xEB, step - 2])) for va, step in NO_HANDLE_JUMPS.items()],
    (MAKE_HANDLE, b"\xcc" * len(MAKE_HANDLE_CODE), MAKE_HANDLE_CODE),
]

# 0x5B348B counts a list's lines from its end minus its start, signed. A new stock list ends at 0, which counts as no
# lines only while the start lies below 2 GB.
LINE_LIST = [
    (0x5B9DFB, bytes.fromhex("730a"), bytes.fromhex("eb0a")),
    (0x5B9E07, bytes.fromhex("896e08"), bytes.fromhex("894608")),
]

# A scene queue has a place for each packet, a state record for each place and 6,144 parts to draw (0x5B89D0), and
# 0x5BBBE0 puts packet n in place n without a look at any of the three ends. It now leaves out a packet that has no
# place, or whose model (packet+0x28, read as 0x5B8F90 does) has more parts than are left.
SCENE_PACKET = 0x5BBBE0
SCENE_PACKET_STOCK = assembled(
    SCENE_PACKET, bytes.fromhex(
        "53 8b5c240c 56 8bf1 8b8644020000 8340040c 57 8b38 8b0f 8d5730 8910 8b442428 83c10c 890a d98640020000"
        "8b4c2424 8b542420 50 8bc3 85c0 51 8944241c db44241c 52 7d06 d80544e76c00 8b442424 dec9 51 8b4e08 8b1499"
        "d95c2424 d9442424 8b4c242c d91c24 52 8b542424 50 8b8644020000 51 52 50 56 8bcf"), 0x5BA620,
    bytes.fromhex("8b4e08 893c99 57 8bce"), 0x5B8F90, bytes.fromhex("5f 5e 5b c21c00")) + b"\xcc" * 11
SCENE_PACKET_CODE = assembled(
    SCENE_PACKET, bytes.fromhex(
        "53 8b5c240c 56 8bf1 57 8d542410 3b5e0c f5 722f"
        "8b02 0fb64804 8b400c 8b4030 0fb67a0c 8b44b80c 8b0488 8b4808 03480c 038e14020000 038e18020000 398e1c020000 7252"
        "8b8644020000 8340040c 8b38 8b0f 83c10c 894f30 830030"
        "ff7218 ff7214 ff7210 53 db0424 d88e40020000 d91c24 8b4e08 ff3499 ff7208 ff720c ff32 50 56 8bcf"), 0x5BA620,
    bytes.fromhex("8b4e08 893c99 57 8bce"), 0x5B8F90, bytes.fromhex("5f 5e 5b c21c00"))

# 0x5B6C30 makes the queues. The eight of the stage (scene+0x1F74) draw from one pool of 2,048 objects a frame, which
# ends in a check (0x5B5F80), so each holds the pool. The models (scene+0x344) are what the 255 characters (0x9DE420) of
# a battle carry, with four places each and four or five more for one kind of weapon and for a horse (0x46ACB0), and 17
# dropped items (0x4B5BC0) and 64 shots (0x507F80). The others keep their records and get as many places: 512 shadow
# casters (0x5B6D21), 256 pieces of water (0x5B709D), and one packet for each character, solid or faded.
# No code puts a packet in the second eight (scene+0x3254), scene+0x49F8 or scene+0x4EAC, so those hold next to nothing.
# 0x5B9E20 looks into every place to empty a queue, and now ends at the last that a packet is in.
# The loop at 0x5B68D2 puts the receivers of shadows, and with them up to two boxes, into room for 0x210 (0x5B6868), so
# their list ends at 0x20E.
STAGE_OBJECTS = SCENE_MODELS = 0x800
SHADOW_CASTERS = CHARACTER_PACKETS = 0x200
WATER_OBJECTS = 0x100
UNFILLED = 2
SCENE_QUEUES = [
    (SCENE_PACKET, SCENE_PACKET_STOCK, SCENE_PACKET_CODE),
    (0x5BA5EB, bytes.fromhex("3b460c"), bytes.fromhex("3b4610")),
    *(immediate(va, "68", stock, size) for size, stock, vas in (
        (STAGE_OBJECTS, 0x400, (0x5B6EFF, 0x5B6F37, 0x5B6F80, 0x5B6FB8, 0x5B6FF3, 0x5B7036)),
        (STAGE_OBJECTS, 0x220, (0x5B6F2D, 0x5B6FAE)), (STAGE_OBJECTS, 0x200, (0x5B6FE6,)),
        (STAGE_OBJECTS, 0x180, (0x5B7019,)), (STAGE_OBJECTS, 0x80, (0x5B7026,)),
        (SCENE_MODELS, 0x200, (0x5B6E60,)), (SCENE_MODELS, 0x400, (0x5B6E6A,)),
        (SHADOW_CASTERS, 0x400, (0x5B6E8D, 0x5B6EAC)), (WATER_OBJECTS, 0x400, (0x5B70C0,)),
        (CHARACTER_PACKETS, 0x400, (0x5B70E3, 0x5B7131)),
        (UNFILLED, 0x1800, (0x5B705D, 0x5B7109, 0x5B714F)), (UNFILLED, 0x400, (0x5B7062, 0x5B710E, 0x5B7154)),
        (UNFILLED, 0x800, (0x5B6F18,)), (UNFILLED, 0x220, (0x5B6F50,)), (UNFILLED, 0x80, (0x5B7051,)),
        (UNFILLED, 0x200, (0x5B6F99, 0x5B6FD1, 0x5B700C, 0x5B7104, 0x5B714A)),
    ) for va in vas),
    immediate(0x5B6D3A, "68", 0x210, 0x20E),
]

# 0x5B64D0 queues every shadow caster twice, in scene+0x1154 and scene+0x1AB4, and 0x5B7330 draws both alike into one map.
# It has a loop for the scenes with 0x801AA8 & 0x1004, as battles have (0x5B6680), and one for the others (0x5B6A31).
# 0x5BF600 draws a see-through part again for its alpha up to 192, blended over the first. Both shadow map pixel shaders
# (LINKDATA1 entries 10 and 11) write alpha 1, so there the second draw fails its alpha test everywhere. The shadow
# mapper in use is at 0x140D660, set by 0x624350 and cleared by 0x624430.
SHADOW_ALPHA_STEP = CAVE + 0x2D0
SHADOW_ALPHA_STEP_CODE = b"".join((
    bytes.fromhex("833d 60d64001 00"), b"\x0f" + rel32(b"\x85", SHADOW_ALPHA_STEP + 8, 0x5BF8D2),
    bytes.fromhex("8b4650 85c0"), rel32(b"\xe9", SHADOW_ALPHA_STEP + 18, 0x5BF806)))
SHADOWS_ONCE = [
    (0x5B66A0, bytes.fromhex("8b4b10 8b5500"), bytes.fromhex("eb17 90909090")),
    (0x5B6B71, bytes.fromhex("8b96c41a0000"), bytes.fromhex("eb1d 90909090")),
    (0x5BF801, bytes.fromhex("8b4650 85c0"), rel32(b"\xe9", 0x5BF801, SHADOW_ALPHA_STEP)),
    (SHADOW_ALPHA_STEP, b"\xcc" * len(SHADOW_ALPHA_STEP_CODE), SHADOW_ALPHA_STEP_CODE),
]

# 0x4B9960 starts one model worker and one cloth worker for every processor, and 0x4B9A76 divides the troops among them.
# No stock code hands either kind a job, so one of each, what the game starts on one processor, does the same.
# 0x5C9E40 allocates the game's heap and an arena that only its set-up (0x5D3919) and its end (0x5D3936) name. The game
# clears the whole heap as it starts (0x5D38C1). What a full heap refuses comes from the process heap (0x5D352B).
MB = 1 << 20
UNUSED_MEMORY = [
    (0x4B9A5A, bytes.fromhex("8b9c24a4000000"), bytes.fromhex("bb01000000 6690")),
    immediate(0x5C9E5E, "68", MB, MB // 16), immediate(0x5D3913, "68", MB, MB // 16),
    immediate(0x5C9E8A, "68", 228 * MB, 64 * MB), immediate(0x5C9E8F, "c74610", 228 * MB, 64 * MB),
]

# Ending a shot (0x42BA00) can start its shooter's next one, in the first of 64 slots without flag 4 (0x5044D8).
# 0x4675A5 walks the slots once to end a leaving character's shots, so it misses a shot started behind it; it now starts
# over after each. 0x5044E5 ends the shot in a slot before it moves on, so a shot that takes its own slot ends without
# end; a shot now sets flag 4 as it ends, and 0x42A1B0 clears it.
SHOTS_END = [
    (0x4675BB, bytes.fromhex("83c404"), bytes.fromhex("59 eb") + bytes([0x46759B - 0x4675BE & 0xFF])),
    *detour(0x42BA04, bytes.fromhex("8b742418 8b86a8000000"), CAVE + 0xCA0, 0x42BA0E,
            bytes.fromhex("8b742418 808ebc00000004 8b86a8000000")),
]

# The sky's pixel shader (0x5C7570 looks up its vFogColor, constant c0) blends towards the fog colour. These eight draws
# never set it, so they blend with what the last shader left there: after star glare (0x665DE0) that can be NaN, which
# takes the blue out of the sky. Its other five draws set it; 0x500C90 and 0x5024F0 use the zeros at 0x140D630.
BIND_PIXEL_SHADER = 0x4843D0
NO_FOG_COLOUR = 0x140D630
BINDS_WITHOUT_FOG_COLOUR = (0x482F32, 0x48344E, 0x48EE79, 0x4909F9, 0x49261A, 0x498DD6, 0x4FF44F, 0x51560C)
BIND_WITH_NO_FOG = CAVE + 0xCC0
BIND_WITH_NO_FOG_CODE = assembled(
    BIND_WITH_NO_FOG, bytes.fromhex("56 8bf1 ff742408"), BIND_PIXEL_SHADER,
    bytes.fromhex("8b86c8000000 8b08 6a01 68") + p32(NO_FOG_COLOUR) + bytes.fromhex("6a00 50 ff91b4010000 5e c20400"))
FOG_COLOUR = [
    *[(va, rel32(b"\xe8", va, BIND_PIXEL_SHADER), rel32(b"\xe8", va, BIND_WITH_NO_FOG)) for va in BINDS_WITHOUT_FOG_COLOUR],
    (BIND_WITH_NO_FOG, b"\xcc" * len(BIND_WITH_NO_FOG_CODE), BIND_WITH_NO_FOG_CODE),
]

# Direct3D 9 leaves the x87 at the control word 0x7F, single precision, where the C runtime's exit check (0x6A642B) sends
# every root that is not exact through its error report (0x6A6337), which finds nothing to report and loads the word
# again. A root at that word, of a finite number that is not negative, is now fsqrt alone.
SQUARE_ROOT = detour(0x69C9F0, bytes.fromhex("83ec0c dd1424"), CAVE + 0xD40, 0x69C9F6,
                     bytes.fromhex("83ec0c dd1424 d97c2408 0fb7442408 83f87f 7510 817c24040000f07f 7306 d9fa 83c40c c3"))

# 0x638C20 turns the depth of an effect sprite into its place in the drawing order. Its frexp (0x6A144F) loads the x87
# control word twice around moving a few bits (0x6A148A, 0x6A1519). The bits of a normal positive number are now moved
# here, and the sum is the stock one, in the stock order.
DEPTH_KEY = detour(0x638C20, bytes.fromhex("83ec08 d944240c"), CAVE + 0xD70, 0x638C27,
                   bytes.fromhex("8b442404 8d88000080ff 81f90000007f 732d 89c1 c1f917 83e97e 25ffff7f00 0d0000803f"
                                 "51 50 db442404 d80424 dc2570e46c00 d95c240c d944240c 83c408 c3 83ec08 d944240c"))

# 0x41CD90 samples the lips of every character and then uses them only for a skeleton of 0x50 bones or more. The same
# instructions now count the bones first.
LIP_SAMPLE = [
    (0x41CE56,
     bytes.fromhex("8b56fc 6a00 6a00 6a50 6a32 8d4c2424 51 51 d91c24 68e8c39a00 52 e8fb150a00"
                   "8b86c8f2ffff 8b4830 8b510c 8b12 8b02 0fb7680a 83c420 83fd50 0f8c4a010000"),
     assembled(0x41CE56, bytes.fromhex("ddd8 8b86c8f2ffff 8b4830 8b510c 8b12 8b02 0fb7680a 83fd50 0f8c")
               + struct.pack("<i", 0x41CFDF - 0x41CE75)
               + bytes.fromhex("52 33c0 50 50 6a50 6a32 8d4c2428 51 50 68e8c39a00 ff76fc"), 0x4BE470,
               bytes.fromhex("83c420 5a"))),
]

STANDARD_CAMERA = [
    *detour(0x47544C, bytes.fromhex("24f8 6a01 6a00"), CAVE + 0xA40, 0x475452,
            bytes.fromhex("24f8 0c01 6a01 6a00")),
    *detour(0x475468, bytes.fromhex("24f8 6a01 6a01"), CAVE + 0xA60, 0x47546E,
            bytes.fromhex("24f8 0c01 6a01 6a01")),
    (0x570C98, bytes.fromhex("80a40208158000fe"), bytes.fromhex("808c020815800001")),
]

DRAW_STATE = 0x58E370
V101_FIXES = [
    *detour(0x536868, bytes.fromhex("0fb65630 8b442428"), CAVE + 0xAA0, 0x536870,
            assembled(CAVE + 0xAA0, bytes.fromhex("6a00"), DRAW_STATE, bytes.fromhex("83c404 0fb65630 8b442428"))),
    # Branches at 0x582E68 and 0x582E99 land on 0x582F30, so the detour must end before it.
    *detour(0x582F24, bytes.fromhex("6a00 6a02 e8f3a60500 83c43c"), CAVE + 0xAC0, 0x582F30,
            assembled(CAVE + 0xAC0, bytes.fromhex("6a00 6a02"), 0x5DD620, bytes.fromhex("83c43c 6a00"), DRAW_STATE,
                      bytes.fromhex("83c404"))),
    imm8(0x5278ED, "8d6f", 0x2E, 0x34),
    immediate(0x5278F8, "bf", 0xAB, 0xAD),
    imm8(0x527AF8, "83c3", 5, 7),
    imm8(0x527B5B, "83c0", 0x2E, 0x34),
]
