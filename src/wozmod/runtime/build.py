"""Build the proxy DLL from a stock executable."""

from __future__ import annotations

from pathlib import Path

from .english_runtime import (
    ENGLISH,
    ONE_ROW,
    TWO_ROWS,
    compile_dll,
    data_header,
    hook_sites,
)
from .draw_distance import DRAW_DISTANCE
from . import true_rate
from .latin_font import WIDTHS
from . import camp_plate
from .runtime_edits import (
    ALLY_ATTACKS, CODE_EDITS, DEPTH_KEY, FOG_COLOUR, FONT_ROUTE, LINE_LIST, LIP_SAMPLE, PAD_CAMERA, PATH_CELLS,
    SAVED_PAD, SCENE_QUEUES, SE_PRECISION, SHADER_HANDLES, SHADOWS_ONCE, SHOTS_END, SOUND_3D, SQUARE_ROOT, STAGE_DUCK,
    STANDARD_CAMERA, SYNC_INPUT_AFTER_PRESENT, UNUSED_MEMORY, V101_FIXES, camp_plate_edits, settings_rows,
)


def edit_lists(camp_width: int, *, moving_fix: bool = False) -> list[tuple[int, str, list]]:
    """(text-mode group, list name, edits) as a build installs them: the name picks the feature that owns the list
    (wozmod.runtime.guards). One of the two row groups installs in either text mode; TWO_ROWS with the English voice
    banks."""
    both = [("DRAW_DISTANCE", DRAW_DISTANCE), ("PAD_CAMERA", PAD_CAMERA), ("SAVED_PAD", SAVED_PAD), ("STANDARD_CAMERA", STANDARD_CAMERA),
            ("SYNC_INPUT_AFTER_PRESENT", SYNC_INPUT_AFTER_PRESENT),
            ("V101_FIXES", V101_FIXES), ("SOUND_3D", SOUND_3D), ("PATH_CELLS", PATH_CELLS),
            ("SE_PRECISION", SE_PRECISION), ("STAGE_DUCK", STAGE_DUCK), ("ALLY_ATTACKS", ALLY_ATTACKS),
            ("SHADER_HANDLES", SHADER_HANDLES), ("LINE_LIST", LINE_LIST),
            ("SHOTS_END", SHOTS_END), ("FOG_COLOUR", FOG_COLOUR), ("SQUARE_ROOT", SQUARE_ROOT),
            ("LIP_SAMPLE", LIP_SAMPLE), ("DEPTH_KEY", DEPTH_KEY), ("UNUSED_MEMORY", UNUSED_MEMORY),
            ("SHADOWS_ONCE", SHADOWS_ONCE), ("SCENE_QUEUES", SCENE_QUEUES)]
    return [
        (ENGLISH, "FONT_ROUTE", FONT_ROUTE), (ENGLISH, "CODE_EDITS", CODE_EDITS),
        (ENGLISH, "camp plate", camp_plate_edits(camp_width)),
        (ONE_ROW, "settings rows", settings_rows(1, moving_fix)),
        *[(ONE_ROW, name, group_edits) for name, group_edits in both],
        (TWO_ROWS, "settings rows", settings_rows(2, moving_fix)),
        *[(TWO_ROWS, name, group_edits) for name, group_edits in both],
    ]


def build_dll(
    stock_exe: Path,
    output: Path,
    *,
    log: bool = False,
    bootlog: bool = False,
    test: bool = False,
    moving_fix: bool = False,
) -> Path:
    """Write a DLL with checked stock spans and the requested build defines."""
    stock = stock_exe.read_bytes()
    edits = edit_lists(camp_plate.width(camp_plate.stock_plate(stock_exe.parent)), moving_fix=moving_fix)
    defines = (
        ("ENRT_LOG",) * log
        + ("ENRT_BOOTLOG",) * bootlog
        + ("ENRT_TEST",) * test
        + ("ENRT_MOVING_FIX",) * moving_fix
    )
    header = data_header(stock, edits, hook_sites(defines), WIDTHS, defines) + true_rate.header(stock)
    output.parent.mkdir(parents=True, exist_ok=True)
    compile_dll(output, header, defines)
    return output
