"""Which voice id the stock game plays for a line, and which record each donor game plays for the same line."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from wozmod.formats.scripts import Script


MOZ_VOICE_IDS = 22_665
WO1_STAGES = range(0x48, 0x84)
WO1_SUFFIX_BASE = 0xC48
# In the WO1 voice mode a stage line's index from this on plays on WO2_SUFFIX_BASE whatever its flag (0x4F4FBB).
WO1_SUFFIX_LIMIT = 0x1166
# The notice clips: a notice (scripts.NOTICE) plays 0xC43 + slot (0x512CA0), slot 0-3 from 0x4F4F80 kind 0, which
# no caller passes kind 2 (the slot 4 id 0xC47 is never played). Every donor's record there is the stock recording
# (work/handbacks/trigger-paths.md, correlation 0.97-0.99), so they play the stock take in every voice mode.
NOTICE_VOICES = (0xC43, 4)
WO2_STAGES = range(0x28)
WO2_SUFFIX_BASE = 0x3078
# The record a donor plays for a story or quote line's @NNNN suffix is NNNN - 1 on its base, by donor.
# X360: the speak command parses @NNNN and stores NNNN - 1 (WO1 0x821A11F4, WO2 0x821BD5DC), and the player adds the
# record base below the id limit (WO1 0x82188998: 0x5C1 under 0x1E5A; WO2 0x8219F980: 0x66C under 0x229C). Base plus
# limit is each disc's voice index count (9,243 and 10,504).
# WO2 PSP 0x1BE014 plays sound/voice_na.bns member 0x58B + a line's voice index (0x1BE03C), and the index is @NNNN - 1
# (0x1568C4 stores it at 0x1569A4..0x1569C0): with
# that base the Japanese bank's take of every Z Dream line has the stock take's length less Z's 0.5 s of padding.
RECORD_BASE = {"wo1-x360": 0x5C1, "wo2-x360": 0x66C, "wo2-psp": 0x58B}


# Event lines, by donor: (MOZ voice of line 0, donor record of line 0, lines the donor voices). MOZ plays 0x8F4 +
# index below 0x1FF in the WO1 voice mode, else 0xAF3 + index below 0x150 (0x513731); WO1 X360 0x821888F0 plays
# record 0x3BD + index below 0x1FF, WO2 X360 0x8219F8D8 plays 0x576 + index below 0xF1.
EVENT_VOICES = {"wo1-x360": (0x8F4, 0x3BD, 0x1FF), "wo2-x360": (0xAF3, 0x576, 0xF1)}
MOZ_EVENT_LINES = {"wo1-x360": 0x1FF, "wo2-x360": 0x150}  # by the donor whose events the voice mode plays


def event_voice(ordinal: int, index: int) -> int | None:
    """An event line's voice id: index + 0xAF3, or + 0x8F4 when [0x801F24] is set (0x513731), which it is for the
    WO1 scenes 245-383 and 401. For 384-400 the mode is not known.

    The Z Dream scenes 402-413 play index + 0xAF3, a measurement rather than a trace of the flag: their indexes run
    241-335, from the WO2 X360's last event line (0xF1) to the limit of that mode (0x150), and in the WO2 PSP's
    movies of these scenes the stock clip index + 0xAF3 of 91 of their 96 voiced speaks sits whole in the Japanese
    track (gain 0.70-0.79, 0.12-0.22 s after the subtitle; the other 5 begin there, the PSP having edited their
    rest), while index + 0x8F4 matches none (gain 0.01-0.21, correlation at most 0.12)."""
    if 177 <= ordinal < 245 or 402 <= ordinal <= 413:
        mode = "wo2-x360"
    elif 245 <= ordinal < 384 or ordinal == 401:
        mode = "wo1-x360"
    else:
        return None
    return EVENT_VOICES[mode][0] + index if index < MOZ_EVENT_LINES[mode] else None


# Select voices, by donor: (MOZ voice of the first, donor record of the first, count). MOZ plays select voice =
# officer id (0x512B20). The X360 lacks officers 94 and 95; the PSP bank holds their voices at 94 and 95 (inferred:
# its first 76 clips are the stock takes, and 94 and 95 are the stock ones less the padding).
SELECT_VOICES = {"wo2-x360": (0, 0, 92), "wo2-psp": (94, 94, 2)}
# Officers 92 and 93 have select voices of their own in both programs: MOZ 0x512B20 plays 0x5875 and 0x5883 (pushed at
# 0x512B29, 0x512B3E), and WO2 X360 0x8229C89C plays clip 0x28F4 for 92 and 0x2902 for 93 (0x8229C8A0, 0x8229C8A8).
WO2_NEW_OFFICER_SELECT_VOICES = {0x5875: 0x28F4, 0x5883: 0x2902}
# The Z Dream briefings, which only the PSP voices. MOZ stage s from 0x84 plays s + 0x1C0 (0x548C10). WO2 PSP
# 0x2113F0 plays voice_na.bns member stage + 0x102 from its stage 0x48, + 0x106 below (0x211430 to 0x211458, the
# stage at 0x126FE64), through 0x1BDF60, which reads the bank table 0x1C0F4C reads for 0x1BE014. Its stages 0x48-0x53
# are MOZ's 0x84-0x8F (script_alignment.PSP_STAGE_MEMBERS), so voices 580-591 are records 330-341.
PSP_BRIEFING_VOICES = (0x84 + 0x1C0, 0x48 + 0x102, 12)


# Narration, still events and briefings, by donor: the donor game picks the same page, scene, record or stage as MOZ
# (text.narration_voices) and plays its own base on the same offset; tests/test_voice_blocks.py joins them item by
# item. WO1 pages: 0x8226E778(page) = table + 0x50, MOZ's table less 1 from its entry 209 on (MOZ adds a slot there).
# WO1 camp talk: 0x8228F958(scene) = table + 0x149, MOZ's table. WO2 Z pages: record word 0 + 0x5C (0x822B09E4),
# and from 92 + 166 the stage briefings, stage + 0x102 (0x8229F6D4), Dream 40-67 included. WO2 Z stills: command
# word 2 + 0x146 (0x822DC8F4). The run ends at voice 579, the last of those briefings: the Z Dream briefings after it
# (580-591) are PSP_BRIEFING_VOICES.
NARRATION_VOICES = {"wo1-x360": ((96, 80, 209), (306, 289, 40), (592, 329, 628)),
                    "wo2-x360": ((346, 92, 234), (1220, 326, 1072))}


def voice_suffix(line: bytes) -> int | None:
    """The number a line's closing @NNNN voice suffix names, or None without one."""
    return int(line[line.rindex(b"@") + 1:]) if re.search(rb"@[0-9]+$", line) else None


def stage_voice(ordinal: int, suffix: int, flag: int) -> int:
    """A stage line's voice id, as the speak command plays it (opcode 38, handler 0x4F17E0): the suffix less one on
    the base 0x5137F0 picks. Stages 72-131 run in the WO1 voice mode (0x4F06BB); there the base is 0xC48, or 0x3078
    when the command's flag (scripts.speak_flags) is set, and an index from WO1_SUFFIX_LIMIT on always takes 0x3078
    (0x4F4FBB); elsewhere the flag picks 0xC48 and its absence 0x3078."""
    index = suffix - 1
    if ordinal in WO1_STAGES:
        return index + (WO2_SUFFIX_BASE if flag or index >= WO1_SUFFIX_LIMIT else WO1_SUFFIX_BASE)
    return index + (WO1_SUFFIX_BASE if flag else WO2_SUFFIX_BASE)


def stage_line_voices(ordinal: int, script: Script) -> dict[int, tuple[int, ...]]:
    """The voice ids each suffixed line of a stock stage script plays (script.speaks): one per bank flag of the speak
    commands that speak it, in flag order. A line no command speaks plays none."""
    return {i: tuple(stage_voice(ordinal, suffix, flag) for flag in sorted(script.speaks.get(i, ())))
            for i, line in enumerate(script.dialog.records) if (suffix := voice_suffix(line.value))}


def quote_voice(suffix: int) -> int:
    """A quote line's voice id: its suffix less one on 0x3078."""
    return WO2_SUFFIX_BASE + suffix - 1
