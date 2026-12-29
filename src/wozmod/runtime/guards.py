"""Which stock code each wozmod feature needs unchanged: the one guard list.

Other mods may change OROCHI_Z.exe. The DLL checks that the game is version 1.00 from its PE header, then compares
every guard with the running game before it patches anything. wozmod is all or nothing: when any guard differs, the
DLL patches nothing and logs each differing guard by its feature, and the installer stops before it installs (the
features only name what another mod changed). The build compiles this list into the DLL and exports it as
``wozmod_guards``; the installer reads the same bytes back from the DLL (guard_report).

A feature's guards: the prologue of each hook it installs and the stock bytes of each edit it writes (both come from
the build), the first CALL_BYTES bytes of each stock function its C calls (``calls``), the call before each return
address its C compares (``returns``: the 5 bytes before it), and the code bytes its C reads or rewrites itself
(``spans``). Bytes come from the stock executable at build time; only addresses live here. The window import slots
display sizes redirects have no guard: the DLL keeps what each slot held and calls through it, so another mod's hook
there keeps working, while a compatibility shim or overlay that rebinds a slot would wrongly turn wozmod off.
Addresses named
in runtime/english_runtime.c are read from it (``_c``), so a site added there is guarded here without a second copy;
tests/test_runtime_guards.py goes red on any .text address the C names that no guard covers.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from wozmod.formats import pe

from . import layout, text_lanes, true_rate
from .text_room import ROOMS, WIDE

V100 = (0x4AF69DF7, 0x101A000)
CALL_BYTES = 8
MAGIC, VERSION = b"WOZGUARD", 3


@dataclass(frozen=True)
class Feature:
    """``name`` is runtime.log's; ``shown`` the installer's, where the log's means nothing to a player. ``requires``:
    the features it cannot work without. ``hooks``: hook ids; ``edits``: build.py's names of its edit lists; ``spans``:
    (VA, length). ``define``: it is only in builds with this define."""
    key: str
    name: str
    requires: tuple[str, ...] = ()
    shown: str | None = None
    hooks: tuple[int, ...] = ()
    edits: tuple[str, ...] = ()
    calls: tuple[int, ...] = ()
    returns: tuple[int, ...] = ()
    spans: tuple[tuple[int, int], ...] = ()
    define: str | None = None


@dataclass(frozen=True)
class Guard:
    """Stock bytes a feature needs at ``va``; ``feature`` indexes the build's features."""
    feature: int
    va: int
    stock: bytes


def _c(*names: str) -> tuple[int, ...]:
    """The values of these runtime #defines."""
    return tuple(layout.DEFINES[name] for name in names)


def _column(array: str, *columns: int) -> tuple[int, ...]:
    """These columns of a runtime C array, row by row (a one-dimensional array: every element)."""
    rows = layout.c_array(array)
    return tuple(v for row in rows for i, v in enumerate(row) if i in columns) if rows and isinstance(rows[0], tuple) \
        else tuple(rows)


def _hud_targets() -> tuple[int, ...]:
    return tuple(sorted({target for _, target, _ in layout.c_array("hud_calls")}))


TEXT_RETURNS = (
    _c("PROMPT_DRAW", "HISTORY_DRAW", "WINDOW_MEASURE", "NARRATION_DRAW", "STILL_DRAW", "STILL_PLATE", "STILL_Z_PLATE",
       "BRIEFING_DRAW", "NARRATION_Z_DRAW", "STILL_Z_DRAW", "NARRATION_Z_COUNT", "BRIEFING_COUNT", "SCENARIO_TEXT_DRAW",
       "DREAM_SUMMARY_DRAW", "ARMY_NAME_DRAW", "WEAPON_READING_DRAW", "WEAPON_INFO_READING_DRAW", "BANNER_TEXT_DRAW",
       "ARMY_TITLE_OUTLINE", "ARMY_TITLE", "BANNER_NAME_DRAW", "PLAIN_BOX_CALL", "DIALOG_PLATE_1", "DIALOG_PLATE_2",
       "SPEAK_PARSE", "NOTICE_DRAW")
    + (0x5990EE, 0x5995D9)
    + _column("glyph_sites", 0) + text_lanes.SITES
    + _column("single_line", 0) + _column("key_first", 0, 1)
    + (0x52E78F, 0x52E7C3, 0x52E7EE, 0x52E8BF, 0x52E8E9, 0x52E910, 0x533497, 0x5973F5, 0x5974CC)
    + (0x54E76F, 0x54F8CF, 0x55194F)
    + tuple(r.call + 5 for r in ROOMS if r.room == WIDE) + tuple(r.read + 5 for r in ROOMS if r.read)
)
SHEET_TEXT = (0x5DDAB0, 0x5DCA30, 0x5DD700)

FEATURES = (
    Feature("core", "core", hooks=(24, 48)),
    Feature("served", "served entries", shown="English menu art and captions", hooks=(30, 31),
            calls=_c("ARCHIVE_WHOLE", "GAME_HEAP", "HEAP_ALLOC", "GAME_FREE")),
    Feature("musou", "True Musou grips", requires=("served",), hooks=(174,)),
    Feature("text", "English text", requires=("core", "served"),
            hooks=(1, 2, 3, 4, 44, 5, 6, 7, 9, 8, 10, 11, 12, 13, 14, 15, 16, 17, 18, 32, 19, 20, 26, 33, 34, 35, 42,
                   43, 108, 111, 66, 67, 68, 69),
            edits=("FONT_ROUTE", "CODE_EDITS", "camp plate"),
            calls=_c("GAME_DRAW", "GAME_MEASURE", "NAME_GLYPHS", "GAME_QUAD", "GAME_FONT", "CAST_SLOT",
                     "NARRATION_VOICE_START", "STILL_VOICE_START", "TAG_TEXTURE", "TEXTURE_HANDLE")
            + (0x54BBB0,)
            + (0x54E110, 0x5901C0, 0x593C40, 0x591810, 0x58C940),
            returns=TEXT_RETURNS),
    Feature("voices", "English voices", requires=("served",), hooks=(36, 37, 38, 39, 40, 41, 71, 109, 110, 118,
                                                                         135, 136, 164),
            calls=_c("VOICE_PLAY", "READER_IDLE", "READER_FREE", "VOICE_START_BODY", "SOUND_STATUS", "STREAM_POSITION",
                     "SE_LOAD"),
            spans=tuple((va, 5) for va in _c("SOUND_POOL_ALLOCATE", "SOUND_POOL_CREATE")),
            returns=(0x49E65F,
                     0x5D2AEA)),
    Feature("rows", "Game Settings rows", requires=("core",), hooks=(27, 28, 29), edits=("settings rows",),
            calls=_c("GAME_SOUND") + (0x475B20, 0x475B30) + SHEET_TEXT),
    Feature("fov", "field of view", hooks=(45, 46)),
    Feature("pads", "controllers", requires=("core",), hooks=(172, 173, 47, 70, 113, 106, 120, 121, 122, 123, 49, 50, 51, 52, 65),
            edits=("PAD_CAMERA", "SAVED_PAD", "STANDARD_CAMERA", "SYNC_INPUT_AFTER_PRESENT"),
            calls=_c("PAD_AUTO", "PACKAGE_ITEM", "TEXTURE_HANDLE", "GAME_NEW", "GAME_DELETE", "PAD_CONSTRUCT", "PAD_PUSH",
                     "PAD_INIT", "PAD_NUMBER", "GAME_QUAD") + (0x5CB040, 0x5ADE90),
            spans=((layout.DEFINES["CODE3_WIDE_DRAW"] - 1, 2), (layout.DEFINES["CODE3_WIDE_MEASURE"] - 1, 2),
                   (layout.DEFINES["WIDE_LAST_DRAW"] - 2, 3), (layout.DEFINES["WIDE_LAST_MEASURE"] - 2, 3),
                   (layout.DEFINES["CODE3_TEXELS"] - 1, 2), (layout.DEFINES["WIDE_TEXELS"] - 1, 2))),
    Feature("fps", "frame rate", requires=("core",), hooks=(114, 115, 116, 117, 124, 125, 126, 127),
            calls=_c("DISPLAY_APPLY_AT")
            + (0x5E8710,),
            spans=((layout.DEFINES["FPS_LIMITER"], 2),)
            + tuple((site.va, len(site.stock)) for site in true_rate.load())),
    Feature("art", "sharp menu art", requires=("core",), hooks=(21, 22, 165, 197),
            calls=_c("TEXTURE_HANDLE", "GAME_QUAD") + (0x5DE620,)),
    Feature("display", "display sizes",
            hooks=(75, 76, 77, 78, 80, 81, 101, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 98, 102, 103, 104, 94,
                   95, 96, 79, 97, 107),
            calls=_c("FTOL", "GAME_SOUND") + (0x5CA090, 0x5CAAD0, 0x56D270, 0x5DC070) + _hud_targets() + SHEET_TEXT,
            returns=(0x5CB464, 0x5CB46C, 0x5CB64C, 0x5CB8D2, 0x5CB8DA,
                     0x47C97A, 0x47C981, 0x5CB8E2, 0x5CBB32, 0x5CF3A4, 0x5CF4F3, 0x5D3F87, 0x5E9399,
                     0x56CC09, 0x56CC65),
            spans=(tuple((va, 4) for va in _column("to_window", 0) + _column("to_scene", 0))
                   + tuple((va, 5) for va in _column("ftol_x") + _column("ftol_y") + _column("hud_calls", 0))
                   + ((0x56D19D, 3), (0x56D1CA, 3), (0x5CB432, 5), (0x56C803, 4), (0x56CB70, 4)))),
    Feature("movies", "English movies", hooks=(105, 202, 203), calls=(0x514150, 0x514520, 0x5D9920)),
    Feature("v101", "the version 1.01 fixes", hooks=(119,), edits=("V101_FIXES",),
            calls=(0x670730, 0x5D5D80, 0x5D5DC0,
                   0x58E370,
                   0x5DD620)),
    Feature("sound3d", "3D sound voices", shown="enemy and object sounds", edits=("SOUND_3D",)),
    Feature("ally_attacks", "allied attacks on enemy commanders", edits=("ALLY_ATTACKS",)),
    Feature("paths", "path cell lists", shown="unit path finding", edits=("PATH_CELLS",)),
    Feature("high_memory", "memory above 2 GB", shown="shaders and battle drawing", edits=("SHADER_HANDLES", "LINE_LIST")),
    Feature("memory", "the game's heap", shown="memory for loading", edits=("UNUSED_MEMORY",),
            spans=((layout.DEFINES["GAME_HEAP_REFUSES"], 6), (layout.DEFINES["GAME_HEAP_FREE"], 0x5D35E7 - 0x5D3550))),
    Feature("shots", "ends of shots", shown="arrows and other shots", edits=("SHOTS_END",)),
    Feature("shadows_once", "shadow map", shown="battle shadows", edits=("SHADOWS_ONCE",),
            spans=((0x5B64D0, 0x5B6BA5 - 0x5B64D0), (0x5BF600, 0x5BF8FF - 0x5BF600))),
    Feature("scene_queues", "scene queues", shown="battle drawing", edits=("SCENE_QUEUES",),
            spans=((0x5B6C30, 0x5B7325 - 0x5B6C30), (0x5B7970, 0x5B79F6 - 0x5B7970), (0x5B89D0, 0x5B8AEC - 0x5B89D0),
                   (0x5B8F90, 0x5B90B1 - 0x5B8F90), (0x5B9E20, 0x5BA616 - 0x5B9E20), (0x5BA620, 0x5BA73A - 0x5BA620),
                   (0x5BBBE0, 0x5BBC71 - 0x5BBBE0))),
    Feature("fog_colour", "fog colour", shown="sky and screen effects", edits=("FOG_COLOUR",), calls=(0x4843D0,)),
    Feature("motion", "motion sampling", shown="character animation", edits=("SQUARE_ROOT", "LIP_SAMPLE"),
            calls=(0x4BE470, 0x623CC0, 0x4BE0E0),
            spans=((0x41C9F0, 0x41CB3F - 0x41C9F0), (0x41CB40, 0x41CB9D - 0x41CB40), (0x620FE0, 0x621110 - 0x620FE0),
                   (0x621110, 0x6212A1 - 0x621110), (0x620370, 0x620411 - 0x620370), (0x61F470, 0x61F480 - 0x61F470),
                   (0x61FEF0, 0x61FF1E - 0x61FEF0), (0x4BF2D0, 0x4BF47F - 0x4BF2D0), (0x4BD780, 0x4BD98D - 0x4BD780),
                   (0x41CBA0, 0x41CBF9 - 0x41CBA0), (0x4BF80A, 0x4BF822 - 0x4BF80A),
                   (0x621580, 0x62183A - 0x621580), (0x6202D0, 0x62036E - 0x6202D0), (0x61F920, 0x61FA90 - 0x61F920),
                   (0x41E8F0, 0x41EA3A - 0x41E8F0), (0x6236C0, 0x62376A - 0x6236C0), (0x623770, 0x6237E3 - 0x623770),
                   (0x623850, 0x623CC0 - 0x623850), (0x5E06E0, 0x5E074B - 0x5E06E0),
                   (0x5B7FB0, 0x5B8031 - 0x5B7FB0))),
    Feature("old_skeleton", "older skeleton", shown="character animation", calls=(0x5EB38E,),
            spans=((0x468F57, 0x4690FF - 0x468F57), (0x4BC1F0, 0x4BC699 - 0x4BC1F0), (0x4BC6A0, 0x4BC7D3 - 0x4BC6A0))),
    Feature("rings", "ground rings", shown="battle ground drawing",
            hooks=tuple(range(53, 65))),
    Feature("batches", "effect batches", shown="effect drawing", hooks=(23,), edits=("DEPTH_KEY",)),
    Feature("props", "scenery outside the view", shown="scenery drawing", calls=(0x5BC030,),
            spans=((0x5BD277, 5), (0x5BD2C2, 5))),
    Feature("render_fast", "sky and bloom drawing", shown="sky and bloom drawing",
            calls=(0x515380, 0x607580, 0x60A2C0, 0x6628B0, 0x662980, 0x667610, 0x6679E0, 0x69E6B0),
            spans=((0x515D74, 5), (0x66382C, 5), (0x6639A9, 5), (0x663A31, 5), (0x6662DF, 5), (0x66645E, 5),
                   (0x666491, 5), (0x6664E6, 5))),
    Feature("pose_parallel", "character animation and math", shown="character animation",
            calls=(0x413160, 0x41C980, 0x41D050, 0x41D8D0, 0x41E2C0, 0x42F6B0, 0x5B1550, 0x5B7C90, 0x5DABD0,
                   0x5F3829, 0x60D850, 0x60EF80, 0x620770, 0x6226F0, 0x69CC85),
            spans=((0x5BFBC4, 0x5BFC6C - 0x5BFBC4), (0x5BFD57, 0x5BFDFD - 0x5BFD57),
                   (0x5CA3C5, 0x5CA400 - 0x5CA3C5))),
    Feature("formations", "distant soldiers", hooks=(*range(181, 197), 204, 205, 207, 208),
            calls=(0x442A40, 0x412CB0, 0x44C210, 0x4AC3C0, 0x43D380, 0x4031A0, 0x4AC400, 0x4AE3A0,
                   0x51F790, 0x4AA1A0, 0x4AA220, 0x4AA4E0, 0x4BE400, 0x408110, 0x4130A0, 0x402850,
                   0x407230, 0x460A50, 0x6202D0, 0x621580, 0x622960, 0x4BE0E0, 0x41C1D0, 0x41C9F0, 0x460AE0,
                   0x41E7C0, 0x5EB38E, 0x4089E0, 0x421070, 0x401DA0, 0x446360, 0x447C10, 0x4486D0,
                   0x44B3A0, 0x419700, 0x41A790, 0x405250, 0x408660, 0x405100) + _c("CELL_FLAG"),
            returns=(0x440BDF, 0x46B243, 0x46B659, 0x4419C9),
            spans=((0x44065F, 0x440673 - 0x44065F), (0x440850, 0x16), (0x506E3E, 0x506EED - 0x506E3E))),
    Feature("squad_budget", "squads on the field", shown="soldiers entering the field", hooks=(206,),
            calls=(0x436E60, 0x436D60)),
    Feature("squad_target", "whom a squad fights", shown="the armies away from you",
            calls=(0x43CCB0, 0x43C680, 0x4A7950, 0x4A73B0)),
    Feature("distance", "battle visibility", hooks=(175, 176, 177, 178, 180), edits=("DRAW_DISTANCE",),
            calls=(0x5B8040, 0x6057E0, 0x606000, 0x607380, 0x524080, 0x524220, 0x5235C0, 0x4CA0E0, 0x4C9BD0),
            spans=((0x5B2F22, 0x5B2F98 - 0x5B2F22), (0x5225D0, 0x522A20 - 0x5225D0), (0x522190, 0x52224C - 0x522190),
                   (0x5231F0, 0x523232 - 0x5231F0), (0x5232C0, 6), (0x5232D0, 6), (0x5232E0, 6),
                   (0x516030, 0x516060 - 0x516030), (0x517980, 0x51799B - 0x517980), (0x5B17D0, 0x5B17FD - 0x5B17D0),
                   (0x5B2FC0, 0x5B2FF5 - 0x5B2FC0), (0x5B7A00, 0x5B7AC5 - 0x5B7A00), (0x5B8D60, 0x5B8DD2 - 0x5B8D60)),
            returns=(0x56E189, 0x56E197, 0x56C2DE)),
    Feature("crowd", "additional soldiers", hooks=(167, 168, 169, 170, 171, 198, 199, 200, 201),
            calls=(0x512EB0, 0x4BD150, 0x4BC100, 0x46A9D0),
            returns=(0x46AA8C, 0x472515, 0x4725D5, 0x4726E9, 0x56E15E, 0x56E173, 0x56C240)),
    Feature("weapon_slots", "weapon texture slots", shown="weapon loading in battle",
            spans=tuple((va, 4) for va in _column("weapon_slot_sites", 0))),
    Feature("headroom", "sound headroom", shown="game volume",
            hooks=(140, 141, 142, 143, 144,
                   161)),
    Feature("volume", "volume options", shown="volume sliders",
            hooks=tuple(range(150, 161)),
            edits=("SE_PRECISION",
                   "STAGE_DUCK"),
            calls=(0x5E1980,)
            + _c("FADE_BGM_LEVEL", "SET_SE_LEVEL"),
            returns=_c("STAGE_LINE_MUSIC", "STAGE_LINE_EFFECTS")),
    Feature("moving", "moving camera fix", hooks=(72,), define="ENRT_MOVING_FIX"),
    Feature("test", "test harness", hooks=(73, 74, 112, 128, 129, 130, 131, 132, 134, 162, 163, 166), define="ENRT_TEST",
            calls=_c("WINDOW_SET_TEXT", "WINDOW_OPEN", "WINDOW_STYLE", "QUEUE_SCRIPT", "GAIN_EXP", "GIVE_WEAPON",
                     "PLAY_SCENE", "SCENE_ARG", "SPAWN_SQUAD", "DESPAWN_SQUAD", "PLACE_UNIT", "CALL_HORSE", "MOUNT",
                     "MAP_POSITION", "NAV_CELL")),
)


class GuardError(ValueError):
    """A hook or edit list no feature owns, a return address after no call, or an address with no stock bytes."""


def features(defines: tuple[str, ...] = ()) -> list[Feature]:
    """The features a build with ``defines`` has, in their C order."""
    return [f for f in FEATURES if f.define is None or f.define in defines]


def _after_call(exe: bytes, where: dict, va: int) -> bool:
    """Whether the instruction that ends at va is a call: e8 rel32, ff 15 [abs], or ff /2 through a register."""
    at = pe.file_offset(where, va)
    before = exe[at - 7:at]
    return (before[-5] == 0xE8 or before[-6:-4] == b"\xff\x15"
            or any(before[-n] == 0xFF and before[-n + 1] >> 3 & 7 == 2 and before[-n + 1] >> 6 == mode
                   for n, mode in ((2, 3), (2, 0), (3, 1), (6, 2))))


def _plan(edits: list[tuple[int, str, list]], hooks: list, defines: tuple[str, ...], chosen: list[Feature] | None
          ) -> tuple[list[Feature], list[tuple]]:
    """The build's features, and each guard as (feature, VA, size, stock bytes or None to read, whether it guards a
    return address)."""
    from .english_runtime import WIDTH_POINTER
    chosen = features(defines) if chosen is None else chosen
    index = {f.key: i for i, f in enumerate(chosen)}
    hook_owner = {h: i for i, f in enumerate(chosen) for h in f.hooks}
    edit_owner = {name: i for i, f in enumerate(chosen) for name in f.edits}
    plan = []
    for va, prologue, hook_id, *_ in hooks:
        if hook_id not in hook_owner:
            raise GuardError(f"no feature owns hook {hook_id}")
        plan.append((hook_owner[hook_id], va, len(prologue), prologue, False))
    for _, name, group_edits in edits:
        if name not in edit_owner:
            raise GuardError(f"no feature owns the edit list {name}")
        plan += [(edit_owner[name], va, len(before), before, False) for va, before, _ in group_edits]
    plan.append((index["text"], WIDTH_POINTER, 4, None, False))
    for i, f in enumerate(chosen):
        plan += [(i, va, CALL_BYTES, None, False) for va in f.calls]
        plan += [(i, va - 5, 5, None, True) for va in f.returns]
        plan += [(i, va, size, None, False) for va, size in f.spans]
    return chosen, plan


def guard_spans(edits: list[tuple[int, str, list]], hooks: list, defines: tuple[str, ...] = ()
                ) -> list[tuple[str, int, int]]:
    """(feature key, VA, size) of every guard a build has, without the stock executable."""
    chosen, plan = _plan(edits, hooks, defines, None)
    return [(chosen[feature].key, va, size) for feature, va, size, *_ in plan]


def guard_list(exe: bytes, edits: list[tuple[int, str, list]], hooks: list, defines: tuple[str, ...] = (),
               chosen: list[Feature] | None = None) -> tuple[list[Feature], list[Guard]]:
    """The build's features and every guard they have, read from the stock executable: each hook prologue and edit by
    its owner, the width pointer, then each feature's calls, returns and spans. ``edits`` are (group, list
    name, edits) as the build installs them, ``hooks`` its hook_sites(defines); ``chosen`` replaces the features."""
    chosen, plan = _plan(edits, hooks, defines, chosen)
    where = pe.layout(exe)

    def stock(va: int, size: int) -> bytes:
        try:
            first, last = pe.file_offset(where, va), pe.file_offset(where, va + size - 1)
        except pe.PEError as error:
            raise GuardError(f"guard at {va:#x} has no stock bytes") from error
        if last != first + size - 1:
            raise GuardError(f"guard at {va:#x} crosses a section")
        return exe[first:first + size]

    found = []
    for feature, va, size, known, returned in plan:
        if returned and not _after_call(exe, where, va + 5):
            raise GuardError(f"{chosen[feature].key}: {va + 5:#x} is not a return address in the stock executable")
        found.append(Guard(feature, va, stock(va, size) if known is None else known))
    return chosen, sorted(dict.fromkeys(found), key=lambda g: (g.feature, g.va, len(g.stock)))


def blob(chosen: list[Feature], guards: list[Guard], build: tuple[int, int] = V100) -> bytes:
    """The bytes the DLL exports as wozmod_guards: magic, version, feature count, the build stamp and image size, the
    guard count; per feature its name; per guard its feature, VA, length and stock bytes."""
    if len(chosen) > 255:
        raise GuardError("more than 255 features")
    out = bytearray(MAGIC + struct.pack("<HHIII", VERSION, len(chosen), *build, len(guards)))
    for f in chosen:
        name = f.name.encode("ascii")
        out += struct.pack("<B", len(name)) + name
    for g in guards:
        out += struct.pack("<BIH", g.feature, g.va, len(g.stock)) + g.stock
    return bytes(out)
