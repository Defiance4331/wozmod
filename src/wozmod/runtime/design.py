"""Tokens of docs/design-language.md, and the attribute cell built from them: the runtime edits draw the cell at this
size (runtime_edits) and the art build widens the cell's plates to it (data/art/menu_textures.json names
ATTRIBUTE_CELL), so both read one number. A small module of its own: the art step's key covers every module the
art build imports, and runtime_edits changes far more often than these sizes."""

from __future__ import annotations

SAFE_LEFT, SAFE_RIGHT = 64, 1216
SPACING_UNIT = 7
TRAILING_GAP = 2 * SPACING_UNIT
TEXT_INSET = 10
LINE_PITCH = 28

WIDEST_ATTRIBUTE_LABEL = 92
LEVEL_DIGIT = 18  # 0x591A96 pushes it
ATTRIBUTE_LABEL_X = SPACING_UNIT
ATTRIBUTE_CELL = ATTRIBUTE_LABEL_X + WIDEST_ATTRIBUTE_LABEL + SPACING_UNIT + 2 * LEVEL_DIGIT + SPACING_UNIT
ATTRIBUTE_STEP = ATTRIBUTE_CELL + SPACING_UNIT
LEVEL_ONES_X = ATTRIBUTE_CELL - SPACING_UNIT - LEVEL_DIGIT
LEVEL_TENS_X = LEVEL_ONES_X - LEVEL_DIGIT
