"""Compile and validate the proxy runtime."""

from __future__ import annotations

from itertools import pairwise
import hashlib
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

from wozmod.atomic import replacing
from wozmod.version import __version__
from wozmod.formats import pe

from wozmod.runtime import diagnostics
from .guards import blob, guard_list
from .latin_font import LATIN_GLYPH
from .layout import C_SOURCE, SOURCE
from .musou import grip_index
from .prompts import PROMPT_SLOTS, STICK_ITEMS
from .soldier_shader import shader_header
from .text_boxes import c_header as text_box_header
from .text_lanes import c_header as text_lane_header
from .text_room import ROOMS, WIDE

COMPILER = "i686-w64-mingw32-gcc"
DLL_BASE = 0x68000000
NO_IDENT_LD = "SECTIONS { /DISCARD/ : { *(.rdata$zzz) } } INSERT BEFORE .rdata;\n"
WIDTH_POINTER = 0x79BAC0
ENGLISH, ONE_ROW, TWO_ROWS = 0, 1, 2

NEXT = -1


class Hook(NamedTuple):
    """A jump at ``va`` from the stock code into the runtime. ``pops``: the stack bytes the hook returns with when it
    replaces the stock code, None when the stock code always runs. ``resume``: where a hook that replaces an
    instruction inside a function jumps to instead of returning; ``loop_end``: the same for one that replaces a loop.
    ``always_replaces``: the prologue never runs, so it may hold a relative call that the stub does not relocate.
    ``english``: installed only in English mode."""
    va: int
    prologue: bytes
    id: int
    pops: int | None
    name: str = ""
    resume: int | None = None
    loop_end: int | None = None
    always_replaces: bool = False
    english: bool = False

    @property
    def end(self) -> int:
        return self.va + len(self.prologue)

    @property
    def relocated(self) -> bool:
        """The prologue is one relative call or jump, which the stub writes again for its own address."""
        return len(self.prologue) == 5 and self.prologue[0] in (0xE8, 0xE9) and not self.always_replaces


def _hook(va: int, prologue: str, hook_id: int, pops: int | None, name: str, resume: int | None = None,
          loop_end: int | None = None, always_replaces: bool = False) -> Hook:
    """The Hook with its prologue read from hex; ``resume=NEXT`` is the instruction after the prologue."""
    code = bytes.fromhex(prologue)
    return Hook(va, code, hook_id, pops, name, va + len(code) if resume == NEXT else resume, loop_end, always_replaces)


ENGLISH_HOOKS = [
    _hook(0x54B7D0, "83ec34 8b442448", 1, 0, "DRAW_TEXT"),
    _hook(0x54BF80, "515556 8b742410", 2, 0, "MEASURE_TEXT"),
    _hook(0x54C150, "83ec08 0fb60d0caec200", 3, None, "WRAP_TEXT"),
    _hook(0x54BBB0, "83ec38 5556", 4, 0, "CAPTION_LINE"),
    _hook(0x56A23F, "8918 895804 885820", 44, None, "CAPTION_CUE_READ"),
    _hook(0x69D87C, "558bec 83ec20", 5, None, "SPRINTF"),
    _hook(0x54E780, "56 8b742408", 6, None, "WINDOW_TEXT"),
    _hook(0x54E1D0, "81ec0c010000", 7, None, "MESSAGE_BOX_TEXT"),
    _hook(0x4F4B50, "81ec04010000", 9, None, "SCRIPT_LINE"),
    _hook(0x5D0FE0, "8b442404 8b54240c", 8, None, "ARCHIVE_READ"),
    _hook(0x55DE3A, "83c404 bab8f1c200", 10, None, "PROMPT_BAR_TEXT"),
    _hook(0x55DE84, "891514f2c200", 11, None, "PROMPT_BAR_WIDTH"),
    _hook(0x58CDF0, "8b442404 56", 12, 0, "COMPOSE_OFFICER_NAME"),
    _hook(0x54C490, "83ec4c 8b442458", 13, 0, "NAME_PLATE_GLYPHS"),
    _hook(0x58CE90, "8b442404 56", 14, 0, "COMPOSE_READING"),
    _hook(0x54D140, "51 56 8b74240c", 15, None, "MESSAGE_BOX_WRAP"),
    _hook(0x551440, "51 56 8b74240c", 16, None, "NOTICE_BOX_WRAP"),
    _hook(0x54CD30, "83ec34 53 55", 17, 0, "DRAW_OFFICER_NAME"),
    _hook(0x58C580, "56 57 8b7c240c", 18, 0, "NAME_GLYPH_COUNT"),
    _hook(0x577450, "81ec9c000000", 32, 0, "OVERHEAD_NAME"),
    _hook(0x47D060, "8b442404 8b0485f0e46d00", 19, 0, "MESSAGE_TABLE_ENTRY"),
    _hook(0x549FB0, "56 8b742408", 20, None, "GLYPH_COUNT"),
    _hook(0x54F7A5, "0fb705b8b8c200", 26, None, "DIALOG_PLATES_QUEUED"),
    _hook(0x54FC5A, "8bfe 8d9685000000", 33, None, "BANNER_X_REST_913"),
    _hook(0x54FCD0, "8bfe 8d5646", 34, None, "BANNER_X_REST_986"),
    _hook(0x54FD40, "8bfe 8d5650", 35, None, "BANNER_X_REST_1077"),
    _hook(0x590D40, "83ec20 53 8b5c2428", 42, None, "PLAIN_BOX"),
    _hook(0x5949E0, "83ec1c 837c243800", 43, None, "FRAMED_BOX"),
    _hook(0x593CE0, "83ec48 a1e4057c00", 108, 0, "SKILL_TAG"),
    _hook(0x58CE50, "8b442408 56", 111, 0, "OFFICER_NAME_BY_CAST"),
    _hook(0x591430, "51535556 8b742420", 66, None, "BATTLE_LABEL"),
    _hook(0x5915C0, "535556 8b74241c", 67, None, "BATTLE_LABEL_ALTERNATE"),
    _hook(0x5DCA30, "8b442408 8b4c2404", 68, None, "GLYPH_TWO_CORNERS"),
    _hook(0x5DCCF0, "8b442408 8b4c2404", 69, None, "GLYPH_FOUR_CORNERS"),
]
HEADROOM = [
    (_hook(0x67A004, "50 8b423c 51", 140, None, "EFFECT_VOLUME"), "eax"),
    (_hook(0x677EB1, "52 50 8b413c", 141, None, "STREAM_VOLUME"), "edx"),
    (_hook(0x678F3D, "8b523c 51 50", 142, None, "STREAM_FIRST_VOLUME"), "ecx"),
    (_hook(0x5E9D23, "50 ffd2 8d4c2440", 143, None, "MOVIE_OPEN_VOLUME"), "ret"),
    (_hook(0x5E9F7C, "8b511c 56 50", 144, None, "MOVIE_LEVEL_VOLUME"), "esi"),
]
BGM, SE, VOICE = 0x80151B, 0x80151C, 0x80151D
VOLUME = [
    (_hook(0x5141E7, "8bca c1e91f", 150, None, "SET_BGM_VOLUME"), BGM),
    (_hook(0x514217, "8bc2 c1e81f", 151, None, "FADE_BGM_LEVEL"), BGM),
    (_hook(0x513087, "8bc2 c1e81f", 152, None, "SET_SE_LEVEL"), SE),
    (_hook(0x512D57, "8bc2 c1e81f", 153, None, "SET_VOICE_LEVEL"), VOICE),
    (_hook(0x5138AD, "8bc2 c1e81f", 154, None, "INIT_SE_CHANNELS"), SE),
    (_hook(0x513A31, "8bf2 c1ee1f", 155, None, "UNMUTE_SE_CHANNELS"), SE),
]
STAGE_DUCK_HOOKS = [
    _hook(0x4F4FD5, "0fb6051b158000", 156, None, "STAGE_LINE_LOADED"),
    _hook(0x4F5146, "201d40969c00", 157, None, "STAGE_WINDOW_RELEASED"),
    _hook(0x4ED6D0, "f60540969c0020", 158, None, "STAGE_WINDOW_COMMANDS_DONE"),
    _hook(0x4F5108, "201d40969c00", 159, None, "STAGE_WINDOW_CLOSES"),
    _hook(0x4EF4FC, "a1b81a8000", 160, None, "STAGE_SCRIPT_TICK_DECIDED"),
]
FRAME_WORDS = re.search(r"struct frame \{\s*u32 ([^;]*);", SOURCE)[1].replace(" ", "").split(",")
ALWAYS_HOOKS = [
    _hook(0x577B62, "0fb682ed0e0000", 181, 0, "BAR_OPACITY", resume=NEXT),
    _hook(0x469948, "8a87ed0e0000", 182, 0, "CHARACTER_OPACITY", resume=NEXT),
    _hook(0x46AD69, "8a83ed0e0000", 183, 0, "ATTACHMENT_OPACITY", resume=NEXT),
    _hook(0x577C6D, "6a006890000000", 184, None, "BAR_SHELL"),
    _hook(0x5B6430, "5356578bf1", 185, None, "MODEL_SUBMIT"),
    _hook(0x5B2A70, "6aff684ab26b00", 208, None, "FADED_CHARACTERS"),
    _hook(0x4406DF, "8d54242c52", 186, None, "FORMATION_APPLIED"),
    _hook(0x440658, "f686bc00000060", 187, 0, "SPAWN_ANCHOR", resume=0x440673),
    _hook(0x440626, "83c420f686bc0000000c", 188, None, "IDLE_INITIALIZED"),
    _hook(0x440C44, "e84742ffff", 189, 0, "SQUAD_PUBLISHED", resume=NEXT),
    _hook(0x4415F0, "81ecc8000000", 191, None, "BATTLE_RESTORE"),
    _hook(0x43EA70, "83ec085356", 192, None, "SQUAD_RELEASE"),
    _hook(0x440964, "33c03bd08944243c", 193, None, "SQUAD_RESERVED"),
    _hook(0x4421F9, "e9e2faffff", 194, None, "ARMY_MOVED"),
    _hook(0x507631, "8305d4129d0001", 204, None, "BATTLE_TICKED"),
    _hook(0x506E38, "8b962c0a0000", 205, 0, "ACTOR_WITHOUT_MODEL", resume=0x506EED),
    _hook(0x507979, "8b0d6012cb00", 207, None, "MODELS_GIVEN"),
    _hook(0x44071B, "8b86bc000000", 195, None, "UNIT_LOCOMOTION"),
    _hook(0x4444A0, "568b742408", 196, None, "UNIT_RECYCLED"),
    _hook(0x4378EF, "e85c8f0000", 206, 0, "SQUAD_RAISED", resume=NEXT),
    _hook(0x4639E9, "8a886f010000", 198, 0, "MELEE_HIT_BIT", resume=NEXT),
    _hook(0x46A603, "0fb6b16f010000", 199, 0, "HIT_BLOCKED_BIT", resume=NEXT),
    _hook(0x42196F, "0fb6b86f010000", 200, 0, "PROJECTILE_TEST_BIT", resume=NEXT),
    _hook(0x4219E5, "8a886f010000", 201, 0, "PROJECTILE_SET_BIT", resume=NEXT),
    _hook(0x5B2F1B, "8b7614 8b542430", 177, 0, "GROUND_COMMANDS", loop_end=0x5B2F93),
    _hook(0x5225D0, "83ec74 53 55", 178, 0, "GROUND_LAYER_BUILD"),
    _hook(0x4AEDD9, "a170129d00", 180, 0, "GROUND_PASS"),
    _hook(0x56C745, "05841e0000", 176, 0, "FOG_DISTANCE_INPUT"),
    _hook(0x517E60, "a1a01a8000", 175, None, "TERRAIN_WINDOWS"),
    _hook(0x41C0B0, "8b89980e0000", 174, 0, "POSE_CLIP"),
    _hook(0x5062DE, "8bc6 8d78ff", 167, None, "ACTORS_RANKED"),
    _hook(0x4B6A90, "53 56 57 be50148c00", 168, None, "STAGE_MODEL_POOLS"),
    _hook(0x4B8C90, "a0a81a8000", 169, 0, "MODEL_ALLOC"),
    _hook(0x46F170, "b8080a7f00", 170, 0, "WEAPON_MODEL_ALLOC"),
    _hook(0x56C685, "05841e0000", 171, 0, "CHARACTERS_INPUT"),
    _hook(0x5C9FD0, "83ec1c 53 55", 24, None, "MESSAGE_PUMP"),
    _hook(0x5ABE26, "83c40c 6828000200", 27, None, "SAVE_LOADED"),
    _hook(0x56B586, "6bf62a 83c420", 28, None, "SETTINGS_ROW_DRAWN"),
    _hook(0x56B7C9, "83c408 393de0a12001", 29, None, "SETTINGS_INPUT_READ"),
    _hook(0x5D1A30, "6aff 68c4ba6b00", 30, 0x14, "LOOSE_ENTRY_READ"),
    _hook(0x5D06D0, "8b442404 8bd1", 31, 4, "LOOSE_ENTRY_SIZE"),
    _hook(0x5146FF, "d90538e57000", 105, None, "MOVIE_PATH_MADE"),
    _hook(0x55CE9C, "8b742424 3bf7", 202, None, "STORY_CREDITS"),
    _hook(0x55CE60, "33f6 897c241c", 203, None, "STORY_WO1_CLEARED"),
    _hook(0x4F17E0, "0fb74602 57", 118, None, "STAGE_SPEAK"),
    _hook(0x5D7CE0, "53 8b5c2408", 36, 8, "VOICE_OFFSET"),
    _hook(0x5D7D30, "8b442404 85c0", 37, 8, "VOICE_SIZE"),
    _hook(0x4A1710, "8b442404 f60010", 71, None, "LIP_BLOCK_HANDED"),
    _hook(0x5D7BF0, "8b542404 83fa01 56", 109, None, "VOICE_PLAY"),
    _hook(0x5D8590, "83ec44 53 55 56 57", 110, None, "VOICE_FRAME"),
    _hook(0x5D872A, "8bcb b801000000", 161, None, "VOICE_BUFFER_TO_STREAM"),
    _hook(0x513720, "51 6a00 e8b8630c00", 135, 0, "VOICE_START", always_replaces=True),
    _hook(0x5D82A0, "8b0d0404e000", 136, None, "VOICE_STOP"),
    _hook(0x5D5990, "8b442404 83f87d", 38, 4, "SE_HEADER_OFFSET"),
    _hook(0x5D59C0, "8b442404 83f87d", 39, 4, "SE_HEADER_SIZE"),
    _hook(0x5D59F0, "8b542404 83fa7d", 40, 4, "SE_DATA_OFFSET"),
    _hook(0x5D5A20, "8b442404 83f87d", 41, 4, "SE_DATA_SIZE"),
    _hook(0x513D20, "83ec18 56 8b35a81a8000", 164, None, "OFFICER_SE_BANKS_LOAD"),
    _hook(0x5D5E30, "51 55 56 8be9 57", 119, 0, "SE_POLL"),
    _hook(0x428E33, "d9ee d99d20020000", 45, None, "BATTLE_FOV_STORED"),
    _hook(0x428FB4, "8d442438 d9ee", 46, None, "BATTLE_FOV_40_STORED"),
    _hook(0x5E6230, "6aff 684bbe6b00", 172, 8, "PAD_ENUMERATED"),
    _hook(0x5E56E3, "8b0d40d44001", 173, None, "BEFORE_PADS_READ"),
    _hook(0x5E4F64, "8b8660010000", 47, None, "PAD_DEVICE"),
    _hook(0x5E38E0, "81ec40020000", 70, 0, "INPUT_MAP_LOAD"),
    _hook(0x5E3C82, "8b8c244c020000", 120, None, "INPUT_MAP_LOADED"),
    _hook(0x5E3891, "b801000000", 113, None, "PAD_AUTO_SET"),
    _hook(0x5E4300, "6aff 686bbd6b00 64a100000000", 121, None, "INPUT_MAPS_REBUILT"),
    _hook(0x5E2290, "81ec14010000", 122, None, "INPUT_MAP_WRITE"),
    _hook(0x5AC845, "83c408 833da840c80000", 123, None, "INPUT_MAPS_SAVED"),
    _hook(0x56FDC0, "e82b5a0700", 106, 0, "KEY_CONFIG_CHOSEN", always_replaces=True),
    _hook(0x58E2BC, "5f5eb801000000", 48, None, "PROMPTS_MADE"),
    _hook(0x5ADC60, "8b442404 69c0f0000000", 49, 0, "MENU_WORD_PRESSED"),
    _hook(0x5ADCA0, "8b442404 69c0f0000000", 50, 0, "MENU_WORD_REPEATING"),
    _hook(0x5E5940, "53555657 6a1e", 51, 0, "BINDING_NAME"),
    _hook(0x56FC91, "6a06 6a18 6a18", 52, None, "KEY_CONFIG_WAITING"),
    _hook(0x5933B0, "8b0c8568ec7900", 65, 0, "MOVE_LIST_KEY"),
    _hook(0x4AF960, "51 d9442408 56", 115, None, "BATTLE_TICK"),
    _hook(0x4AFB70, "51 d9442408 53", 116, None, "BATTLE_END_TICK"),
    _hook(0x499AC0, "a170a38900", 117, None, "EVENT_TICK"),
    _hook(0x50FEB0, "a130d4bf00", 124, None, "MUSOU_VIEW_STEP"),
    _hook(0x4FA790, "a160ad9c00", 125, None, "CUT_IN_STEP"),
    _hook(0x4B2850, "d9057cad8900", 126, None, "EVENT_RETURN_STEP"),
    _hook(0x4B0740, "837c240800", 127, None, "BATTLE_PASS_WITHOUT_TICK"),
    _hook(0x5DDAB0, "8b0d08a24001", 21, None, "DRAW_QUAD"),
    _hook(0x5DE620, "8b442408 8b4c2404", 22, None, "DRAW_QUAD_SECOND_BUILDER"),
    _hook(0x5DDCF0, "53 55 0fb75c2410", 197, None, "PICKUP_PACKET"),
    _hook(0x533200, "53 55 8b6c2418", 165, None, "CAMP_HINT"),
    _hook(0x475CE0, "0fb6052d158000", 75, 0, "SIZE_INDEX"),
    _hook(0x475CF0, "8a442404 a22d158000", 76, 0, "SET_SIZE_INDEX"),
    _hook(0x474470, "8b442404 83f80a", 77, 0, "SIZE_WIDTH"),
    _hook(0x474530, "8b442404 83f80a", 78, 0, "SIZE_HEIGHT"),
    _hook(0x475D00, "0fb6052d158000", 80, 0, "SCREEN_WIDTH"),
    _hook(0x475D20, "0fb6052d158000", 81, 0, "SCREEN_HEIGHT"),
    _hook(0x475D40, "0fb6052d158000", 101, 0, "BACK_BUFFER_HEIGHT"),
    _hook(0x5CB663, "3bc3 0f9ec1", 82, None, "PRESENT_WIDTH_READ"),
    _hook(0x5CAFAD, "89542420 d98694010000", 83, None, "SCREEN_VIEWPORT"),
    _hook(0x5CB01B, "8d54240c 894c2418", 84, None, "SCREEN_SCISSOR"),
    _hook(0x4F9985, "d9442454 d95c2410", 85, None, "CAMERA_ASPECT_ESP_54"),
    _hook(0x47DE35, "d9442420 d95c2410", 86, None, "CAMERA_ASPECT_ESP_20"),
    _hook(0x576D17, "d906 b801000000", 87, None, "MARKER_POINT"),
    _hook(0x475D60, "0fb6052e158000", 88, 0, "DISPLAY_MODE"),
    _hook(0x475D70, "8a442404 a22e158000", 89, 0, "SET_DISPLAY_MODE"),
    _hook(0x56D34C, "56 e80e8af0ff", 90, 0, "DISPLAY_MODE_STEP", always_replaces=True),
    _hook(0x5CA219, "8b1540d64001", 91, None, "DEVICE_MADE_BUFFER_SIZE"),
    _hook(0x5CAA7A, "83c408 50 51", 92, None, "MODE_SET_BUFFER_SIZE"),
    _hook(0x5CA238, "50 57 b9181ccd00", 93, None, "DEVICE_MADE_BUFFER_HEIGHT"),
    _hook(0x5CAAA7, "52 57 b9181ccd00", 98, None, "MODE_SET_BUFFER_HEIGHT"),
    _hook(0x6231B0, "d9442408 dc0d60e26c00", 102, None, "PROJECTION_MATRIX"),
    _hook(0x5DC183, "8908 8902 894104", 103, None, "PACKET_QUEUED"),
    _hook(0x5DD552, "8b7108 8b5104", 104, None, "FRAME_FLUSH"),
    _hook(0x5CCFE0, "83ec10 8b442414", 94, None, "CLIP_2D"),
    _hook(0x60A5C0, "83ec40 8b442444", 95, None, "RAW_PX_QUAD"),
    _hook(0x5CAAD0, "83ec10 55 8b6c241c", 96, 8, "SIZE_SUPPORTED"),
    _hook(0x56CB7F, "53 53 83c60a", 79, None, "SIZE_VALUE_DRAWN"),
    _hook(0x5CBFE4, "89442414 8d442428", 97, None, "WINDOW_MADE"),
    _hook(0x5CBD60, "6aff 68d8b86b00", 107, None, "WINDOW_PROCEDURE"),
    _hook(0x5B3F99, "6a00 51 ffd2", 53, None, "GROUND_RING_LOCK_1"),
    _hook(0x5B4003, "6a00 51 ffd2", 54, None, "GROUND_RING_LOCK_2"),
    _hook(0x5B406D, "6a00 51 ffd2", 55, None, "GROUND_RING_LOCK_3"),
    _hook(0x5B4219, "6a00 51 ffd2", 56, None, "GROUND_RING_LOCK_4"),
    _hook(0x5B4283, "6a00 51 ffd2", 57, None, "GROUND_RING_LOCK_5"),
    _hook(0x5B42ED, "6a00 51 ffd2", 58, None, "GROUND_RING_LOCK_6"),
    _hook(0x5B7635, "50 ffd2 8b461c", 59, None, "GROUND_RING_UNLOCK_1"),
    _hook(0x5B7681, "50 ffd2 8b461c", 60, None, "GROUND_RING_UNLOCK_2"),
    _hook(0x5B76CD, "50 ffd2 8b461c", 61, None, "GROUND_RING_UNLOCK_3"),
    _hook(0x5B77E5, "50 ffd2 8b461c", 62, None, "GROUND_RING_UNLOCK_4"),
    _hook(0x5B7831, "50 ffd2 8b461c", 63, None, "GROUND_RING_UNLOCK_5"),
    _hook(0x5B787D, "50 ffd2 8b461c", 64, None, "GROUND_RING_UNLOCK_6"),
    _hook(0x63963F, "8b422c ffd0", 23, None, "EFFECT_BATCH_LOCK"),
    *(hook for hook, _ in HEADROOM),
    *(hook for hook, _ in VOLUME),
    *STAGE_DUCK_HOOKS,
]
MOVING_FIX_HOOKS = [
    _hook(0x427F61, "8b4704 d9470c", 72, None, "FOLLOW_CAMERA_FACING"),
]
TEST_HOOKS = [
    _hook(0x5DDDE0, "8b442424 8b4c241c", 73, None, "SPRITE_RECORD"),
    _hook(0x590350, "83ec20 53 55", 74, None, "NINE_SLICE_OUTLINE"),
    _hook(0x5508B0, "83ec1c 53 55", 162, None, "BATTLE_NOTICE_BAR"),
    _hook(0x532420, "83ec08 99 0d00000080", 166, None, "STRIP"),
    _hook(0x4EEE60, "53 8a5c2414 80fb07", 112, 0, "STAGE_SCRIPT_QUEUE"),
    _hook(0x4EE40C, "893da81a8000", 163, None, "RING_OUT_FLAG_STORE"),
    _hook(0x4B0480, "51 dd05b0b07a00", 114, None, "BATTLE_TICKS_BEGIN"),
    _hook(0x510840, "53 55 8b6c240c", 128, None, "SOUND_REQUEST"),
    _hook(0x512EB0, "8b4c2404 8b542414", 129, None, "SOUND_DIRECT_PLAY"),
    _hook(0x5D5C40, "83ec10 db442424", 130, None, "EFFECT_START_2D"),
    _hook(0x5D5CC0, "83ec34 53 56", 131, None, "EFFECT_START_3D"),
    _hook(0x67A960, "83ec64 a1e4057c00", 132, None, "SOUND_BUFFER_CREATE"),
    _hook(0x6770B0, "51 56 8bf1 57", 134, None, "VOICE_POOL_STEP"),
]
HOOKS = [*ENGLISH_HOOKS, *ALWAYS_HOOKS, *MOVING_FIX_HOOKS, *TEST_HOOKS]


class RuntimeBuildError(ValueError):
    """The stock executable, an edit or a hook site is not what the build expects."""


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise RuntimeBuildError(reason)


def hook_sites(defines: tuple[str, ...] = ()) -> list[Hook]:
    """Every hook a build with ``defines`` installs."""
    sites = [h._replace(english=True) for h in ENGLISH_HOOKS] + ALWAYS_HOOKS
    if "ENRT_MOVING_FIX" in defines:
        sites += MOVING_FIX_HOOKS
    if "ENRT_TEST" in defines:
        sites += TEST_HOOKS
    return sites


def _holds_relative_branch(layout: dict, hook: Hook) -> bool:
    """Whether a rel32 call or jump into the executable starts and ends inside the prologue."""
    code = hook.prologue
    for i in range(len(code) - 4):
        if code[i] in (0xE8, 0xE9) or (i and code[i - 1] == 0x0F and code[i] >> 4 == 8):
            try:
                pe.file_offset(layout, hook.va + i + 5 + struct.unpack_from("<i", code, i + 1)[0])
            except pe.PEError:
                continue
            return True
    return False


def check_spans(exe: bytes, edits: dict[int, list[tuple[int, bytes, bytes]]], hooks: list[Hook]) -> None:
    """Reject stock-byte drift, changed edit sizes, overlapping spans and a relative branch the stub would copy as it
    is."""
    layout = pe.layout(exe)
    spans = {group: [] for group in edits}
    for group, group_edits in edits.items():
        for va, before, after in group_edits:
            _require(len(before) == len(after), f"edit at {va:#x} changes its length")
            at = pe.file_offset(layout, va)
            _require(exe[at:at + len(before)] == before, f"stock executable lacks the code at {va:#x}")
            spans[group].append((va, va + len(before)))
    at = pe.file_offset(layout, WIDTH_POINTER)
    _require(exe[at:at + 4] == bytes(4), "width pointer is not stock")
    spans[ENGLISH].append((WIDTH_POINTER, WIDTH_POINTER + 4))
    always = []
    for hook in hooks:
        _require(len(hook.prologue) >= 5, f"hook {hook.id} prologue shorter than a jump")
        at = pe.file_offset(layout, hook.va)
        _require(exe[at:at + len(hook.prologue)] == hook.prologue, f"prologue drift at {hook.va:#x}")
        _require(hook.always_replaces or hook.relocated or not _holds_relative_branch(layout, hook),
                 f"hook {hook.id} copies a relative call or jump to its stub")
        (spans[ENGLISH] if hook.english else always).append((hook.va, hook.end))
    for group in (ONE_ROW, TWO_ROWS):
        ordered = sorted(spans[ENGLISH] + spans[group] + always)
        overlaps = [hex(b[0]) for a, b in pairwise(ordered) if b[0] < a[1]]
        _require(not overlaps, f"spans overlap at {', '.join(overlaps)}")


def _bytes(data: bytes) -> str:
    return ",".join(f"0x{b:02x}" for b in data)


def _any_id(hooks: list[Hook]) -> str:
    return " || ".join(f"(id) == HOOK_{h.name}" for h in hooks)


def _by_id(values: dict[Hook, int]) -> str:
    return "".join(f"(id) == HOOK_{h.name} ? {value:#x} : " for h, value in values.items())


def hook_header() -> list[str]:
    """The C names of every hook's id, and what hook_stub asks about an id. HOOK_RESUME takes the address after the
    prologue, where most resume."""
    elsewhere = [h for h in HOOKS if h.resume not in (None, h.end)]
    loops = [h for h in HOOKS if h.loop_end]
    return [f"enum hook_id {{ {', '.join(f'HOOK_{h.name} = {h.id}' for h in HOOKS)} }};",
            f"#define HOOK_RELATIVE_BRANCH(id) ({_any_id([h for h in HOOKS if h.relocated])})",
            f"#define HOOK_RESUMES(id) ({_any_id([h for h in HOOKS if h.resume])})",
            f"#define HOOK_RESUME(id, after) ({_by_id({h: h.resume for h in elsewhere})}(after))",
            f"#define HOOK_REPLACES_LOOP(id) ({_any_id(loops)})",
            f"#define HOOK_LOOP_END(id) ({_by_id({h: h.loop_end for h in loops})}0)"]


def data_header(exe: bytes, edits: list[tuple[int, str, list[tuple[int, bytes, bytes]]]], hooks: list[Hook],
                widths: bytes, defines: tuple[str, ...] = (), features: list | None = None) -> str:
    """Pack checked edits, hooks, glyph widths and the guard list (wozmod.runtime.guards) into a C header. ``edits``
    are (group, list name, edits): the group picks the text mode, the name the feature whose guards hold their stock
    bytes. ``features`` replaces guards.FEATURES (tests)."""
    grouped: dict[int, list] = {}
    for group, _, group_edits in edits:
        grouped.setdefault(group, []).extend(group_edits)
    check_spans(exe, grouped, hooks)
    for name, table in (("headroom", HEADROOM), ("volume", VOLUME)):
        ids = [hook.id for hook, _ in table]
        _require(ids == list(range(ids[0], ids[0] + len(ids))), f"the {name} hook ids are not consecutive")
    chosen, guards = guard_list(exe, edits, hooks, defines, features)
    if features is None:
        unknown = {f.name for f in chosen} - set(diagnostics.FEATURES)
        _require(not unknown, f"missing report identifiers for {sorted(unknown)}")
    records = bytearray()
    for group, _, group_edits in edits:
        for va, before, after in group_edits:
            records += bytes([group]) + struct.pack("<IH", va, len(before)) + before + after
    records.append(0xFF)
    sites = [f"    {{{h.va:#x}, {h.pops or 0}, {h.id}, "
             f"{h.english | (h.pops is not None) << 1}, {len(h.prologue)}, {{{_bytes(h.prologue)}}}}},"
             for h in hooks]
    return "\n".join([
        "/* Generated by wozmod.runtime from the stock executable; do not edit. */",
        "/* The guard list (wozmod.runtime.guards, feature_guards.h), exported for the installer to read. */",
        f"__declspec(dllexport) const u8 wozmod_guards[] = {{{_bytes(blob(chosen, guards))}}};",
        "/* group, VA, length (u16), stock bytes, patched bytes; group 0xFF ends the list */",
        f"static const u8 enrt_edits[] = {{{_bytes(records)}}};",
        *hook_header(),
        "static const struct site enrt_hooks[] = {", *sites, "};",
        f"static const u8 enrt_widths[{len(widths)}] = {{{_bytes(widths)}}};",
        f"#define WIDTH_POINTER {WIDTH_POINTER:#x}",
        f"#define GLYPH_LATIN {LATIN_GLYPH}",
        f"#define WIDE_TEXT {WIDE}",
        f"static const u32 enrt_wide_writes[] = {{{', '.join(f'{r.call + 5:#x}' for r in ROOMS if r.room == WIDE)}}};",
        f"static const u32 enrt_wide_reads[] = {{{', '.join(f'{r.read + 5:#x}' for r in ROOMS if r.read)}}};",
        f"#define HEADROOM_FIRST {HEADROOM[0][0].id}",
        f"static const u8 headroom_word[] = {{{', '.join(str(FRAME_WORDS.index(w)) for _, w in HEADROOM)}}};",
        f"#define VOLUME_FIRST {VOLUME[0][0].id}",
        f"static const u32 volume_option[] = {{{', '.join(f'{option:#x}' for _, option in VOLUME)}}};",
        f"#define PROMPT_SLOTS {len(PROMPT_SLOTS)}",
        f"#define PROMPT_ITEMS {len(PROMPT_SLOTS) + len(STICK_ITEMS)}",
        f"#define PROMPT_SLOT_LIST {', '.join(map(str, PROMPT_SLOTS + STICK_ITEMS))}",
        grip_index(),
        *text_box_header(),
        *text_lane_header(),
        "",
    ])


def _dll_cache_entry(compiler_path: str, flags: list[str], shader: str, header: str) -> Path | None:
    cache_dir = os.environ.get("WOZMOD_DLL_CACHE")
    if not cache_dir:
        return None
    resolved = Path(compiler_path).resolve()
    try:
        st = resolved.stat()
    except OSError:
        return None
    digest = hashlib.sha256()
    digest.update(f"{resolved}\0{st.st_size}\0{st.st_mtime_ns}\0".encode("utf-8"))
    for flag in flags:
        digest.update(flag.encode("utf-8") + b"\0")
    digest.update(C_SOURCE.read_bytes())
    for header_file in sorted(C_SOURCE.parent.glob("*.h")):
        digest.update(header_file.name.encode("utf-8") + b"\0" + header_file.read_bytes())
    digest.update(shader.encode("ascii") + b"\0" + header.encode("utf-8"))
    return Path(cache_dir) / f"{digest.hexdigest()[:32]}.dll"


def compile_dll(output: Path, header: str, defines: tuple[str, ...] = (), *, cache: bool = True) -> None:
    """Compile with MinGW (i686-w64-mingw32-gcc; the release build pins what it builds, packaging/pins.py)."""
    flags = ["-DREPORT_VERSION=" + __version__.replace(".", ","), "-std=c11", "-O2", "-s", "-fno-ident", "-Wall", "-Werror", "-shared", "-static-libgcc",
             "-fno-asynchronous-unwind-tables", *(f"-D{d}" for d in defines),
             f"-Wl,-T,no-ident.ld,--no-insert-timestamp,--kill-at,--disable-dynamicbase,--image-base,{DLL_BASE:#x}",
             "-o", "d3d9.dll", "english_runtime.c", "-lgdi32", "-lole32", "-lkernel32", "-lsynchronization"]
    compiler_path = shutil.which(COMPILER)
    if compiler_path is None:
        raise FileNotFoundError(f"{COMPILER} is missing: install the 32-bit MinGW-w64 compiler")
    shader = shader_header()
    schema = diagnostics.header()
    cached = _dll_cache_entry(compiler_path, flags, shader, schema + header) if cache else None
    if cached is not None and cached.is_file():
        dll = cached.read_bytes()
        if dll[:2] == b"MZ":
            with replacing(output) as temporary:
                temporary.write_bytes(dll)
            return
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copyfile(C_SOURCE, Path(tmp, "english_runtime.c"))
        for header_file in C_SOURCE.parent.glob("*.h"):
            shutil.copyfile(header_file, Path(tmp, header_file.name))
        Path(tmp, "soldier_shader.h").write_text(shader, encoding="ascii")
        Path(tmp, "report_schema.h").write_text(schema, encoding="ascii")
        Path(tmp, "enrt_data.h").write_text(header, encoding="utf-8")
        Path(tmp, "no-ident.ld").write_text(NO_IDENT_LD, encoding="ascii")
        subprocess.run([COMPILER, *flags, "-fopt-info-ipa-optimized=ipa.txt"], cwd=tmp, check=True)
        unreachable = [line for line in Path(tmp, "ipa.txt").read_text(encoding="utf-8").splitlines()
                       if "__builtin_unreachable" in line]
        _require(not unreachable, "the compiler dropped a call as unreachable: " + "; ".join(unreachable))
        dll = Path(tmp, "d3d9.dll").read_bytes()
    _require(dll[:2] == b"MZ", "the compiler wrote no PE image")
    if cached is not None:
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            with replacing(cached) as temporary:
                temporary.write_bytes(dll)
        except OSError:
            pass
    with replacing(output) as temporary:
        temporary.write_bytes(dll)
