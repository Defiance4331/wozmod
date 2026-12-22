"""Pair each stock program string with the donor string its twin code reads: the code join behind the `pe` and
`prx` rows.

MOZ (OROCHI_Z.exe), the two Xbox 360 programs and the WO2 PSP program read their menu, item, skill and system strings
from pointer tables. An entry's identity is what its reader is given, so each table is joined on that:

- Messages: the getter (MOZ 0x47D060, WO2 X360 0x8219BF90, WO1 X360 0x82185548, WO2 PSP inlined loads from its
  table) takes an id. Each anchor names the instruction that sets the id at a MOZ call and at its twin call in a
  donor, and the ids are read from those instructions. An anchor with a count is an index the code adds to the id,
  one that means the same in both games (an officer, a stage, a Dream stage, an element, a skill, an arena mode). No
  id is inferred between anchors. Other ids sit in tables of message ids the code indexes with a game identity (a
  gallery series group and slot, a movie, a stage in the mission list); those tables are joined on that identity.
- Name parts and weapons: each entry is a (name, reading) pair, and the Xbox 360 readers sort and look up by the
  Japanese reading, which those donors keep. The join is the reading. The PSP keeps no readings (every reading field
  is one empty string) and holds MOZ's 890 names and 384 weapons; its readers index them by the same id.
- Small tables the readers index with the same game id in both games (the officer's ability, the key action, the
  result label, the skill, the treasure, the army, the base, the battle, the music track): the same index, over the
  entries both games have. MOZ appends its own entries to these tables, past the donor's count; where those entries
  are another donor's, an offset table names the code that maps them.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from wozmod.formats import pe
from wozmod.text.psp_exe import PSP_STRING

DONORS = ("wo1-x360", "wo2-x360", "wo2-psp")
X360 = ("wo1-x360", "wo2-x360")
X360_BASE = 0x82000000


@dataclass(frozen=True)
class Table:
    """A pointer table: its address, its entries and the bytes from one to the next (8 for (name, reading) pairs)."""

    va: int
    count: int
    stride: int = 4


@dataclass(frozen=True)
class Anchor:
    """A getter call in MOZ and its twin in a donor, each given by the instruction that sets the message id.

    The code there adds an index to the id: the anchor covers count indexes from first, step ids apart. donor_scale is 2
    where the donor doubles the immediate before the call."""

    moz: int
    donor: int
    count: int = 1
    step: int = 1
    donor_scale: int = 1
    first: int = 0


class Program:
    """A donor program: its words and immediates by address, and the text-table pointer of a string at an address."""

    def __init__(self, donor: str, data: bytes):
        self.donor, self.data = donor, data
        if donor == "wo2-psp":
            phoff = struct.unpack_from("<I", data, 0x1C)[0]
            offset, vaddr = struct.unpack_from("<II", data, phoff + 4)
            self.base, self.order = vaddr - offset, "<"
            self.slots = {match.start(): n for n, match in enumerate(PSP_STRING.finditer(data))}
        else:
            self.base, self.order = X360_BASE, ">"

    def word(self, va: int) -> int:
        return struct.unpack_from(self.order + "I", self.data, va - self.base)[0]

    def ref(self, va: int) -> list | None:
        """The table.json pointer to the string at va: a program offset, or the PSP string slot."""
        at = va - self.base
        if self.donor == "wo2-psp":
            return [self.donor, "prx", self.slots[at]] if at in self.slots else None
        return [self.donor, "pe", at]

    def immediate(self, va: int) -> int:
        """The immediate of li or addi (PPC), or addiu (MIPS), at va."""
        word = self.word(va)
        if word >> 26 != (9 if self.donor == "wo2-psp" else 14):
            raise ValueError(f"{self.donor} {va:#x} does not add an immediate")
        return ((word & 0xFFFF) ^ 0x8000) - 0x8000

    def entries(self, table: Table, field: int = 0) -> list[int]:
        """The address each entry of a pointer table points at."""
        return [self.word(table.va + table.stride * i + 4 * field) for i in range(table.count)]


MESSAGES = {"moz": Table(0x6DE4F0, 911), "wo2-x360": Table(0x8200FF18, 788), "wo1-x360": Table(0x8200DFB0, 609),
            "wo2-psp": Table(0x24234C, 945)}

HELP = {
    "wo2-x360": (
        Anchor(0x56A6F9, 0x822BA37C), Anchor(0x53D198, 0x82296EAC), Anchor(0x53D011, 0x82296D28),
        Anchor(0x52A32B, 0x82285C64), Anchor(0x529D6E, 0x82285650), Anchor(0x539A17, 0x82293DD4),
        Anchor(0x5492FE, 0x8229F6B4), Anchor(0x583256, 0x822CC178), Anchor(0x53D1CD, 0x82296ED4),
        Anchor(0x537594, 0x82291698), Anchor(0x53A7D5, 0x82294604), Anchor(0x53236F, 0x8228D8AC),
        Anchor(0x53D1B5, 0x82296EC4), Anchor(0x53D37E, 0x82297084), Anchor(0x572E28, 0x822BE940),
        Anchor(0x56B1FE, 0x822BACD4), Anchor(0x530504, 0x8228C144), Anchor(0x55688C, 0x822A923C),
        Anchor(0x586D1A, 0x822CEB7C), Anchor(0x539B5F, 0x82293F38), Anchor(0x572DA8, 0x822BE8BC),
        Anchor(0x580FA2, 0x822CA238), Anchor(0x584A57, 0x822CD4A4), Anchor(0x572E73, 0x822BE984),
        Anchor(0x536A42, 0x822909C4), Anchor(0x572E50, 0x822BE96C), Anchor(0x5583F6, 0x822AA9F0),
        Anchor(0x5289B1, 0x82284440), Anchor(0x529F43, 0x82285824), Anchor(0x52FDDE, 0x8228B854),
        Anchor(0x5A3F63, 0x822E2214), Anchor(0x558003, 0x822AA5B0), Anchor(0x52804C, 0x82283994),
        Anchor(0x5A3B6B, 0x822E1CBC), Anchor(0x531487, 0x8228CDC4),
        Anchor(0x5455DC, 0x8229D344),
        Anchor(0x53F0DE, 0x82298CF8), Anchor(0x53F0EE, 0x82298D08),
    ),
    "wo1-x360": (
        Anchor(0x56A6F9, 0x8217E9C4),
        Anchor(0x53B416, 0x8225AFA4),
        Anchor(0x53752F, 0x822574DC),
        Anchor(0x529D6E, 0x8225E610),
        Anchor(0x539A17, 0x82259BC8),
        Anchor(0x5492FE, 0x82290EEC),
        Anchor(0x5848FD, 0x82283378),
        Anchor(0x537594, 0x8225753C),
        Anchor(0x53A7D5, 0x8225A45C),
        Anchor(0x572E28, 0x8227A428),
        Anchor(0x56AE28, 0x82275E88),
        Anchor(0x52BDB7, 0x8224ED54),
        Anchor(0x55688C, 0x8226B250),
        Anchor(0x586D1A, 0x82284A10),
        Anchor(0x539B5F, 0x82259D60),
        Anchor(0x572DA8, 0x8227A3A4),
        Anchor(0x572E73, 0x8227A46C),
        Anchor(0x536A42, 0x8226D490),
        Anchor(0x572E50, 0x8227A454),
    ),
}

OFFICERS = {"wo2-x360": 92, "wo1-x360": 79, "wo2-psp": 96}
ANCHORS = {
    "wo2-x360": (
        Anchor(0x4F9151, 0x821C1938, 63),
        Anchor(0x49E970, 0x822EA0B4),
        Anchor(0x55482D, 0x822A88F0),
        Anchor(0x5829CF, 0x822CB8B4),
        Anchor(0x5832C6, 0x822CC1F4),
        Anchor(0x58268E, 0x822CB62C),
        Anchor(0x5A3F4B, 0x822E21FC),
        # Stages from 40 are Dream stages, whose ids differ: 278 + k at 0x547656, 296 + k at 0x8229E390.
        Anchor(0x5877F5, 0x822CFAA4, 40),
        Anchor(0x547656, 0x8229E390, 28),
        Anchor(0x59375B, 0x822D7498, OFFICERS["wo2-x360"], 2, 2),
        Anchor(0x5937C1, 0x822D74F8, OFFICERS["wo2-x360"], 2),
        Anchor(0x5937E7, 0x822D7514),
        Anchor(0x593709, 0x822D7430),
        Anchor(0x593594, 0x822DA1F0),
        Anchor(0x5935E8, 0x822DA29C),
        Anchor(0x593638, 0x822DA348),
        Anchor(0x593509, 0x822DA00C),
        Anchor(0x593B5A, 0x822DB2DC, 9),
        Anchor(0x593B3A, 0x822DB2C0, 9),
        Anchor(0x59736D, 0x822DAFAC),
        Anchor(0x596F6D, 0x822DAC6C),
        Anchor(0x5970CA, 0x822DADA8),
        Anchor(0x597205, 0x822DAE94),
        Anchor(0x59732D, 0x822DAF64),
        Anchor(0x597452, 0x822DB09C),
        Anchor(0x535A1C, 0x82298BF4),
        Anchor(0x5955F7, 0x822D8CAC, 18),
        Anchor(0x56A5F6, 0x822BA248),
        Anchor(0x56B1D2, 0x822BACB0),
        Anchor(0x56B1E6, 0x822BACC4),
        Anchor(0x556BF6, 0x822A9638),
        Anchor(0x556CDF, 0x822AABCC),
        Anchor(0x556EE9, 0x822A98B0),
        Anchor(0x52ED57, 0x8228A75C),
        Anchor(0x52F0B9, 0x8228AA80),
        Anchor(0x52F5A8, 0x8228AF00),
        Anchor(0x52FEA7, 0x8228B928),
        Anchor(0x52FF31, 0x8228B9C4),
        Anchor(0x52FEE6, 0x8228B974),
        Anchor(0x530314, 0x8228BE90),
        Anchor(0x53030D, 0x8228BE84),
        Anchor(0x52FFD0, 0x8228BA74),
        Anchor(0x52801B, 0x82283928),
        Anchor(0x528038, 0x82283980),
        Anchor(0x52836D, 0x82283D9C),
        Anchor(0x5288C1, 0x82284320),
        Anchor(0x527E91, 0x82283768),
        Anchor(0x529CAA, 0x82285560),
        Anchor(0x529C74, 0x82285510),
        Anchor(0x52935B, 0x82285008),
        Anchor(0x52E77B, 0x8228A0CC, 18),
        Anchor(0x526BC8, 0x822824C8, 15),
        Anchor(0x59810C, 0x822DBA4C, 5),
        Anchor(0x59814E, 0x822DBAD4, 3),
        Anchor(0x5A6755, 0x822E4058, 4),
        Anchor(0x5A67E4, 0x822E4110, 4),
        Anchor(0x5A6851, 0x822E41B8, 4),
        Anchor(0x573EC8, 0x822BF92C),
        *HELP["wo2-x360"],
    ),
    "wo1-x360": (
        # WO1's message table (0x8200DFB0) holds only filler at 151 + i for i 13 to 30 and 44 to 62.
        Anchor(0x4F9151, 0x821A4C74, 13),
        Anchor(0x4F9151, 0x821A4C74, 13, first=31),
        Anchor(0x49E970, 0x82298840),
        Anchor(0x58268E, 0x82281CB8),
        Anchor(0x58307A, 0x822823B4),
        Anchor(0x59375B, 0x8228BA88, OFFICERS["wo1-x360"], 2, 2),
        Anchor(0x5937C1, 0x8228BAE8, OFFICERS["wo1-x360"], 2),
        Anchor(0x5937E7, 0x8228BB04),
        Anchor(0x593709, 0x8228BA20),
        Anchor(0x593594, 0x8228B868),
        Anchor(0x5935E8, 0x8228B8C8),
        Anchor(0x593638, 0x8228B928),
        Anchor(0x593509, 0x8228B774),
        Anchor(0x593B5A, 0x8228EC98, 9),
        Anchor(0x593B3A, 0x8228EC7C, 9),
        Anchor(0x59736D, 0x8228E950),
        Anchor(0x596F6D, 0x8228E608),
        Anchor(0x5970CA, 0x8228E748),
        Anchor(0x597205, 0x8228E838),
        Anchor(0x59732D, 0x8228E908),
        Anchor(0x597452, 0x8228EA44),
        Anchor(0x535A1C, 0x8225E294),
        Anchor(0x5955F7, 0x822512A4, 18),
        Anchor(0x52ED57, 0x82250398),
        Anchor(0x52F0B9, 0x822528A4),
        Anchor(0x52F5A8, 0x822535E8),
        Anchor(0x52FEA7, 0x82252C50),
        Anchor(0x52FF31, 0x82252CAC),
        Anchor(0x52FEE6, 0x82252C80),
        Anchor(0x530314, 0x82253044),
        Anchor(0x52FFD0, 0x82252D5C),
        Anchor(0x52E77B, 0x822513B8, 18),
        *HELP["wo1-x360"],
    ),
    "wo2-psp": (
        Anchor(0x547656, 0x20FBF4, 28),
        Anchor(0x54765E, 0x20FBF4, 12, first=28),
        Anchor(0x59375B, 0x8018C, OFFICERS["wo2-psp"], 2),
        Anchor(0x5937C1, 0x801E8, OFFICERS["wo2-psp"], 2),
    ),
}


def _moz_immediate(exe: bytes, layout: dict, va: int) -> int:
    """The immediate of a push, add, mov or lea at ``va`` (the forms that set a getter's id)."""
    at = pe.file_offset(layout, va)
    op, modrm = exe[at], exe[at + 1]
    if op == 0x68:
        return struct.unpack_from("<i", exe, at + 1)[0]
    if op == 0x6A:
        return struct.unpack_from("<b", exe, at + 1)[0]
    if op == 0x05 or 0xB8 <= op <= 0xBF:
        return struct.unpack_from("<i", exe, at + 1)[0]
    if op == 0x81 and modrm >> 3 & 7 == 0 and modrm >> 6 == 3:
        return struct.unpack_from("<i", exe, at + 2)[0]
    if op == 0x83 and modrm >> 3 & 7 == 0 and modrm >> 6 == 3:
        return struct.unpack_from("<b", exe, at + 2)[0]
    if op == 0x8D and modrm >> 6 in (1, 2):
        return struct.unpack_from("<b" if modrm >> 6 == 1 else "<i", exe, at + (3 if modrm & 7 == 4 else 2))[0]
    raise ValueError(f"MOZ {va:#x} does not set an immediate")


def _moz_u32(exe: bytes, layout: dict, va: int) -> int:
    return struct.unpack_from("<I", exe, pe.file_offset(layout, va))[0]


def _moz_u8(exe: bytes, layout: dict, va: int) -> int:
    return exe[pe.file_offset(layout, va)]


GALLERY_NAMES = {"moz": (0x713828, 8), "wo2-x360": (0x82046128, 6), "wo1-x360": (0x82471F50, 6)}
# WO1 gives officers 0x34, 0x38 and 0x40 one group (0x8226BF94), which MOZ splits into its 5 and 10 (0x5577A0), and
# its table (0x82471F50) repeats slot 4's name in slot 5, where MOZ has two.
GALLERY_GROUPS = {"wo2-x360": tuple((g, g) for g in range(11)),
                  "wo1-x360": ((0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (6, 5), (8, 7))}
GALLERY_SLOTS = {"wo2-x360": 6, "wo1-x360": 4}
GALLERY_SPECIAL = ((Table(0x7139A8, 3), Table(0x8204611C, 3)), (Table(0x71381C, 3), Table(0x82046110, 3)))
# (MOZ slot, WO2 slot) pairs with the same unlock test, by the jump tables 0x475940 and 0x821979F4.
GALLERY_CONDITIONS = (0x7137FC, 0x820460F8, ((0, 0), (1, 1), (3, 3), (5, 4), (7, 5)))
MOVIES = {"moz": (Table(0x713688, 36), 0x556809), "wo2-x360": (Table(0x82046088, 28), 0x822A91C4),
          "wo1-x360": (Table(0x82039E98, 7), 0x8226B1D0)}
MISSIONS = {"moz": (0x6D5A53, 0x5530E7), "wo2-x360": (0x820086C0, 0x822A83D8)}
MISSION_COUNT = 30
SHARED_STAGES = 68


def _movie_files(movies: list[dict]) -> dict[str, tuple[str, int]]:
    """MOZ movie slot to (donor, donor movie id) of its donor file."""
    files = {}
    for row in movies:
        if match := re.fullmatch(r"mev(\d+)\.wmv", PurePosixPath(row["source"]).name, re.IGNORECASE):
            files[row["slot"]] = (row["donor"], int(match[1]))
    return files


def _moz_movie(m: int) -> str:
    """The name of the movie file the game opens for movie id m (0x5D3CBF)."""
    return f"movie{m:03d}" if m < 36 else f"movie1{m - 36:02d}" if m < 46 else f"movie2{m - 46:02d}"


def _id_tables(exe: bytes, layout: dict, program: Program, movies: list[dict]) -> list[tuple[int, int]]:
    """(stock message id, donor message id) from the tables of message ids."""
    donor, pairs = program.donor, []
    if donor in GALLERY_NAMES:
        (ours, our_slots), (theirs, their_slots) = GALLERY_NAMES["moz"], GALLERY_NAMES[donor]
        pairs += [(_moz_u32(exe, layout, ours + 4 * (our_slots * g + s)), program.word(theirs + 4 * (their_slots * h + s)))
                  for g, h in GALLERY_GROUPS[donor] for s in range(GALLERY_SLOTS[donor])]
    if donor == "wo2-x360":
        for ours, theirs in GALLERY_SPECIAL:
            pairs += [(_moz_u32(exe, layout, ours.va + 4 * k), program.word(theirs.va + 4 * k)) for k in range(ours.count)]
        ours_va, theirs_va, slots = GALLERY_CONDITIONS
        pairs += [(_moz_u32(exe, layout, ours_va + 4 * s), program.word(theirs_va + 4 * t)) for s, t in slots]
        (our_list, our_title), (their_list, their_title) = MISSIONS["moz"], MISSIONS[donor]
        our_base, their_base = _moz_immediate(exe, layout, our_title), program.immediate(their_title)
        positions = {program.data[their_list - program.base + p]: p for p in range(MISSION_COUNT)}
        for p in range(MISSION_COUNT):
            stage = _moz_u8(exe, layout, our_list + p)
            if stage < SHARED_STAGES and stage in positions:
                pairs.append((our_base + p, their_base + positions[stage]))
    if donor in MOVIES:
        files = _movie_files(movies)
        (our_ids, our_title), (their_ids, their_title) = MOVIES["moz"], MOVIES[donor]
        our_base, their_base = _moz_immediate(exe, layout, our_title), program.immediate(their_title)
        entry = {program.word(their_ids.va + 4 * j): j for j in range(their_ids.count)}
        for i in range(our_ids.count):
            source, movie = files.get(_moz_movie(_moz_u32(exe, layout, our_ids.va + 4 * i)), (None, None))
            if source == donor and movie in entry:
                pairs.append((our_base + i, their_base + entry[movie]))
    return pairs


def message_join(exe: bytes, program: Program, movies: list[dict]) -> dict[int, set[int]]:
    """Stock message id to the donor message ids its twin code reads."""
    layout = pe.layout(exe)
    pairs = []
    for anchor in ANCHORS[program.donor]:
        stock = _moz_immediate(exe, layout, anchor.moz)
        theirs = program.immediate(anchor.donor) * anchor.donor_scale
        pairs += [(stock + anchor.step * k, theirs + anchor.step * k)
                  for k in range(anchor.first, anchor.first + anchor.count)]
    pairs += _id_tables(exe, layout, program, movies)
    joined: dict[int, set[int]] = {}
    for stock, theirs in pairs:
        if 0 <= stock < MESSAGES["moz"].count and 0 <= theirs < MESSAGES[program.donor].count:
            joined.setdefault(stock, set()).add(theirs)
    return joined


READING_TABLES = {
    "names": {"moz": Table(0x6F6368, 890, 8), "wo2-x360": Table(0x8202B190, 888, 8),
              "wo1-x360": Table(0x82022718, 835, 8)},
    "weapons": {"moz": Table(0x6FA5F8, 384, 8), "wo2-x360": Table(0x8202CD98, 412, 8),
                "wo1-x360": Table(0x82024178, 359, 8)},
}

SAME_ID_TABLES = {
    "names": {"moz": Table(0x6F6368, 890, 8), "wo2-psp": Table(0x243210, 890, 8)},
    "weapons": {"moz": Table(0x6FA5F8, 384, 8), "wo2-psp": Table(0x244E28, 384, 8)},
    "abilities": {"moz": Table(0x6F8100, 18), "wo2-x360": Table(0x8202CD50, 18), "wo1-x360": Table(0x82024130, 18)},
    "commands": {"moz": Table(0x6FD0B8, 23), "wo2-x360": Table(0x8202DF00, 23), "wo1-x360": Table(0x82025098, 23)},
    "skills": {"moz": Table(0x6FD310, 15), "wo2-x360": Table(0x8202DEC4, 15)},
    "result labels": {"moz": Table(0x6FD3A8, 11), "wo2-x360": Table(0x8202DF5C, 11)},
    "treasures": {"moz": Table(0x6FD220, 30), "wo2-x360": Table(0x8202DF88, 30)},
    "armies": {"moz": Table(0x6FB7C0, 92), "wo2-x360": Table(0x8202DA78, 56), "wo2-psp": Table(0x245B18, 92)},
    "bases": {"moz": Table(0x6FCC98, 151), "wo2-x360": Table(0x8202DD50, 84), "wo2-psp": Table(0x24602C, 150)},
    "music": {"moz": Table(0x6FBCE0, 70), "wo1-x360": Table(0x82024D98, 38)},
    "battles": {"moz": Table(0x6FC558, 137), "wo2-x360": Table(0x8202DC30, 68)},
}

OFFSET_TABLES = (
    # WO1's stage names are entries 110 to 166 of 0x82024CB0. Its stages are MOZ's 72 on, battles 68 on (0x5877C0).
    ("battles", 68, "wo1-x360", Table(0x82024CB0 + 4 * 110, 57)),
    # Dream stage k from 28 is battle 97 + k in MOZ (0x5471F7, 0x5877C0) and 40 + k on the PSP (0x20FB88).
    ("battles", 125, "wo2-psp", Table(0x245D8C + 8 * 68, 12, 8)),
)


# A stage record's byte 5 counts its forces and bytes 6 on hold their armies (0x4F01EB); bytes 26 to 33 are its bases.
# A base from the NO_BASE value on is none (MOZ 0x53E519, WO2 0x8229769C, WO1 0x8225CE14).
STAGE_RECORDS = {"moz": 0xFEB, "wo2-x360": 10, "wo1-x360": 13}
SCRIPT_ENTRIES = {"wo1-x360": 88, "wo2-x360": 103}
STAGE_RECORD = 38
NO_BASE = {"moz": 0x97, "wo2-x360": 0x54, "wo1-x360": 0x43}


def stage_records(data: bytes, order: str) -> list[bytes]:
    count = struct.unpack_from(order + "I", data)[0]
    return [data[4 + STAGE_RECORD * i:4 + STAGE_RECORD * (i + 1)] for i in range(count)]


def stage_record_join(ours: list[bytes], theirs: list[bytes], twins: dict[int, int], donor: str
                      ) -> dict[str, set[tuple[int, int]]]:
    """(stock index, donor index) pairs of the armies and bases twin stages give the same forces and base slots."""
    pairs: dict[str, set[tuple[int, int]]] = {"armies": set(), "bases": set()}
    for stage, twin in twins.items():
        a, b = ours[stage], theirs[twin]
        if a[5] == b[5]:
            pairs["armies"] |= {(a[6 + k], b[6 + k]) for k in range(a[5])}
        pairs["bases"] |= {(x, y) for x, y in zip(a[26:34], b[26:34], strict=True)
                           if x < NO_BASE["moz"] and y < NO_BASE[donor]}
    return pairs


def stages(game: Path, resolver) -> dict[str, tuple[list[bytes], dict[int, int]]]:
    """program_join's stages: the stock records, and per Xbox 360 donor its records and each stock stage's twin."""
    from wozmod.formats.linkdata import archive
    from wozmod.text.script_alignment import dream_teams, moz_scripts, stage_joins, wo1_scripts, wo2_x360

    folder = resolver.donors.folder
    joins = stage_joins(moz_scripts(game / "LINKDATA2"), wo1_scripts(folder("wo1-x360") / "linkdata_ens"),
                        wo2_x360(folder("wo2-x360") / "linkdata_ens").scripts(),
                        teams=dream_teams(resolver.program("wo2-x360")))
    found = {"moz": (stage_records(archive(game / "LINKDATA1").read([STAGE_RECORDS["moz"]])[STAGE_RECORDS["moz"]], "<"),
                     {})}
    for donor in X360:
        found[donor] = (stage_records(resolver.entry(donor, STAGE_RECORDS[donor]), ">"),
                        {stage: join.entry - SCRIPT_ENTRIES[donor] for stage, join in joins.items()
                         if join.source == donor})
    return found


STAGE_TABLES = {"armies": {"wo2-x360": Table(0x8202DA78, 56), "wo1-x360": Table(0x82024CB0, 58)},
                "bases": {"wo2-x360": Table(0x8202DD50, 84), "wo1-x360": Table(0x82024F50, 67)}}


def moz_entries(exe: bytes, table: Table, field: int = 0) -> list[bytes]:
    return pe.pointer_strings(exe, table.va + 4 * field, table.count, table.stride)


def _string(program: Program, va: int) -> bytes:
    at = va - program.base
    return program.data[at:program.data.index(b"\0", at)]


def program_join(exe: bytes, programs: dict[str, bytes], movies: list[dict],
                 stages: dict[str, tuple[list[bytes], dict[int, int]]] | None = None
                 ) -> dict[tuple[str, int], dict[str, list]]:
    """(stock table, id) to, per donor, the table.json pointers of the donor strings the join gives it.

    stages, when given, holds the stock stage records under "moz" and, per Xbox 360 donor, its stage records and
    each stock stage's twin stage."""
    joined: dict[tuple[str, int], dict[str, list]] = {}

    def add(table: str, index: int, program: Program, va: int) -> None:
        if (ref := program.ref(va)) is None:
            return
        found = joined.setdefault((table, index), {}).setdefault(program.donor, [])
        if ref not in found:
            found.append(ref)

    for donor in DONORS:
        program = Program(donor, programs[donor])
        strings = program.entries(MESSAGES[donor])
        for stock, ids in message_join(exe, program, movies).items():
            for theirs in sorted(ids):
                add("messages", stock, program, strings[theirs])
        for name, tables in READING_TABLES.items():
            if donor not in tables:
                continue
            by_reading: dict[bytes, list[int]] = {}
            for va, reading in zip(program.entries(tables[donor]), program.entries(tables[donor], 1), strict=True):
                by_reading.setdefault(_string(program, reading), []).append(va)
            for index, reading in enumerate(moz_entries(exe, tables["moz"], 1)):
                for va in by_reading.get(reading, []):
                    add(name, index, program, va)
        for name, tables in SAME_ID_TABLES.items():
            if donor in tables:
                for index, va in enumerate(program.entries(tables[donor])[:tables["moz"].count]):
                    add(name, index, program, va)
        for name, first, table_donor, table in OFFSET_TABLES:
            if table_donor == donor:
                for k, va in enumerate(program.entries(table)):
                    add(name, first + k, program, va)
        if stages and donor in stages:
            for name, pairs in stage_record_join(stages["moz"][0], *stages[donor], donor).items():
                names = program.entries(STAGE_TABLES[name][donor])
                for index, theirs in sorted(pairs):
                    if index < SAME_ID_TABLES[name]["moz"].count and theirs < len(names):
                        add(name, index, program, names[theirs])
    return joined


def stock_tables(exe: bytes) -> dict[str, list[bytes]]:
    """Every joined stock table's strings by id."""
    found = {"messages": moz_entries(exe, MESSAGES["moz"])}
    for name, tables in (*READING_TABLES.items(), *SAME_ID_TABLES.items()):
        found[name] = moz_entries(exe, tables["moz"])
    return found
