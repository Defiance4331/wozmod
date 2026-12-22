"""Which voice id the stock game plays for a line, and which record each donor game plays for the same line.

Each entry of EVENT_VOICES, SELECT_VOICES, PSP_BRIEFING_VOICES and NARRATION_VOICES is a run of ids: (first stock voice,
first donor record, count)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from wozmod.formats.scripts import Script


STOCK_VOICE_IDS = 22_665
WO1_STAGES = range(0x48, 0x84)
WO1_SUFFIX_BASE = 0xC48
WO1_SUFFIX_LIMIT = 0x1166
# (first voice, count): notice slot s plays 0xC43 + s (0x512CA0).
NOTICE_VOICES = (0xC43, 4)
WO2_STAGES = range(0x28)
WO2_SUFFIX_BASE = 0x3078
# A line ending @NNNN plays the donor record base + NNNN - 1 (WO1 0x821889E0, WO2 0x8219F9C8, PSP 0x1BE03C).
RECORD_BASE = {"wo1-x360": 0x5C1, "wo2-x360": 0x66C, "wo2-psp": 0x58B}


# The stock bases and line limits (0x513731), and each donor's (WO1 X360 0x821888F0, WO2 X360 0x8219F8D8).
EVENT_VOICES = {"wo1-x360": (0x8F4, 0x3BD, 0x1FF), "wo2-x360": (0xAF3, 0x576, 0xF1)}
MOZ_EVENT_LINES = {"wo1-x360": 0x1FF, "wo2-x360": 0x150}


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


# An officer's select voice is the officer's id (0x512B20). The Xbox 360 lacks officers 94 and 95.
SELECT_VOICES = {"wo2-x360": (0, 0, 92), "wo2-psp": (94, 94, 2)}
# Officers 92 and 93 (0x512B29, 0x512B3E; WO2 X360 0x8229C8A0, 0x8229C8A8).
WO2_NEW_OFFICER_SELECT_VOICES = {0x5875: 0x28F4, 0x5883: 0x2902}
# Stock stages from 0x84 add 0x1C0 (0x548C10); they are the PSP's from 0x48, which add 0x102 (0x211454).
PSP_BRIEFING_VOICES = (0x84 + 0x1C0, 0x48 + 0x102, 12)


# Pages (0x8226E778), in two runs as the stock game adds a voice between them, and camp talk (0x8228F958); Z pages
# (0x822B09E4) with the briefings after them (0x8229F6D4), and Z stills (0x822DC8F4).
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
