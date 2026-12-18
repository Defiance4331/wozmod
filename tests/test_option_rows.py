"""The Game Settings rows wozmod adds: their lettering sheet and the runtime that draws it."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from PIL import Image

from wozmod.runtime.layout import DEFINES

# The texts the runtime draws from the option sheet, in its band order: the labels, then the values.
ROWS = ["TEXT LANGUAGE", "VOICE LANGUAGE", "FIELD OF VIEW", "FRAME RATE", "MOVING CAMERA FIX", "VSYNC",
        "ENGLISH", "JAPANESE", "FULLSCREEN", "WINDOWED", "BORDERLESS", "XYZ"]
LABELS = 6
WHITE = (255, 255, 255, 255)


@pytest.fixture(autouse=True)
def synthetic_character_label(monkeypatch):
    """The last band uses a donor word. Give its pointer a synthetic label for the sheet tests."""
    from wozmod.art import vector

    assert vector.OPTION_ROWS[DEFINES["BAND_ALL"]]["ref"] == ["wo1-x360", "pe", 411168]
    monkeypatch.setattr(vector, "OPTION_ROWS", [*vector.OPTION_ROWS[:-1], "XYZ"])


def lettered(width: int):
    """A letters stub: each text `width` texels of ink, 10 to 30 down a 40-texel label, at the request's scale."""
    def draw(request):
        s = request["scale"]
        image = Image.new("RGBA", ((width + 10) * s, 40 * s))
        box = [5 * s, 10 * s, (5 + width) * s, 30 * s]
        image.paste(WHITE, tuple(box))
        return image, {"baseline": box[3], "ink": box, "fill": box[::2]}
    return draw


def option_sheet(hires_sheet, **options):
    """hires.bin's entry-0 row and its sheet, from a build whose only large-menu texture is the Options one."""
    return hires_sheet(Image.new("RGBA", (64, 64)), {"faces": {}, "textures": []}, 4069, 2,
                       plate=(64, 64, 64, 0), **options)[0, 0]


def test_hires_bank_carries_the_option_sheet_with_each_text_in_the_band_the_runtime_draws(letters, hires_sheet):
    """Bug: no entry-0 row, so the runtime finds no option sheet and silently draws the rows in the game font; or a
    text added to or dropped from the sheet shifts every band after it, so the game shows FIELD OF VIEW under a FRAME
    RATE label or WINDOWED where it means FULLSCREEN."""
    widths = {}

    def draw(request):  # each text its own width, so a band's ink names the text in it
        return lettered(widths.setdefault(request["text"], 40 + 6 * len(widths)))(request)

    letters(draw)
    row, art = option_sheet(hires_sheet)
    assert (row.w, row.band) == (DEFINES["OPTION_W"], DEFINES["OPTION_BAND"])
    named = {width: text for text, width in widths.items()}
    band = row.band * 3
    boxes = [art.crop((0, k * band, art.width, (k + 1) * band)).getbbox() for k in range(row.h // row.band)]
    texts = [box and named.get((box[2] - box[0]) // 3) for box in boxes]
    assert texts == ROWS
    assert texts.index("VSYNC") == DEFINES["BAND_VSYNC"]
    assert texts[DEFINES["BAND_ENGLISH"]:DEFINES["BAND_ENGLISH"] + 2] == ["ENGLISH", "JAPANESE"]
    assert texts[DEFINES["BAND_DISPLAY"]:DEFINES["BAND_ALL"]] == ["FULLSCREEN", "WINDOWED", "BORDERLESS"]
    assert texts[DEFINES["BAND_ALL"]] == "XYZ"


def test_every_option_text_is_in_the_label_face(letters, hires_sheet) -> None:
    """Bug: a character the label face lacks (the digits of the frame rates) fails the render or leaves the
    value blank; the face is read from its source, so no font tool is needed."""
    source = ast.parse((Path(__file__).resolve().parents[1] / "src/wozmod/fonts/buttonvec.py").read_text(encoding="utf-8"))
    params = next(node.value for node in source.body if isinstance(node, ast.Assign)
                  and getattr(node.targets[0], "id", "") == "PARAMS")
    have = {key.value for key in params.keys}
    texts = []

    def draw(request):
        assert request["kind"] == "button", request["text"]
        texts.append(request["text"])
        return lettered(60)(request)

    letters(draw)
    option_sheet(hires_sheet)
    assert len(texts) == len(ROWS)
    assert sorted({ch for text in texts for ch in text if ch != " "} - have) == []


def test_option_sheet_centres_each_text_inside_its_room_on_its_baseline(letters, hires_sheet) -> None:
    """Bug: a text off the quad centre, wider than the room the stock labels keep (300 of the 310 quad) or than a
    display mode's slot (the runtime's pitch less the 20 margin between words), squeezed when it fits, or off the
    baselines: labels on 34, values 3 px higher as the stock values sit."""
    widths = {text: 60 + 7 * k for k, text in enumerate(ROWS)}
    widths["VOICE LANGUAGE"] = 350  # wider than the 300 room: must condense, never cut
    widths["FULLSCREEN"] = 400  # wider than a display mode's slot

    def draw(request):
        return lettered(widths[request["text"]])(request)

    letters(draw)
    row, art = option_sheet(hires_sheet, squeeze=True)
    slot = DEFINES["DISPLAY_MODE_PITCH"] - 20
    wrong = []
    for k, text in enumerate(ROWS):
        left, _, right, bottom = art.crop((0, k * row.band * 3, art.width, (k + 1) * row.band * 3)).getbbox()
        room = slot if k >= DEFINES["BAND_DISPLAY"] else 300
        if (abs((left + right) / 2 - row.w * 3 / 2) > 1 or abs(right - left - min(widths[text], room) * 3) > 1
                or bottom != (34 if k < LABELS else 31) * 3):
            wrong.append((text, left / 3, right / 3, bottom / 3))
    assert wrong == []


def test_option_value_sheets_letter_each_word_in_the_label_face_in_its_look(letters, hires_sheet) -> None:
    """Bug: a stock value sheet keeps the serif value face, comes out white or in the other look's colour, or sits off
    the baseline the runtime's own values keep, so a row's values differ from the row beside it."""
    def fake(request):
        if request["kind"] != "button":
            raise AssertionError("an option value was lettered in the serif value face")
        return lettered(50)(request)

    letters(fake)
    served = Image.new("RGBA", (256, 128))
    for k in range(2):
        served.paste((253, 238, 156, 255), (30, 42 * k + 10, 110, 42 * k + 31))
    mapping = {"faces": {}, "textures": [{"entry": 4069, "item": 15, "slots": [[0, 140], [0, 140]], "draw": [
        {"look": "value_lit", "text": text, "into": [0, 8 + 42 * k, 140, 40 + 42 * k]}
        for k, text in enumerate(("ALDER", "BIRCH"))]}]}
    _, art = hires_sheet(served, mapping, 4069, 15, plate=(256, 84, 42, 0), squeeze=True)[4069, 15]
    # runtime value_lit 0x7F, 0x77, 0x4E (0x80 = 1) on white; DXT5 keeps a flat colour to within 4 a channel
    tint = (253, 237, 155)
    for k in range(2):
        band = art.crop((0, 126 * k, art.width, 126 * (k + 1)))
        left, _, right, bottom = band.getbbox()
        colours = {band.getpixel((x, 60))[:3] for x in range(left, right)}
        assert all(abs(c - t) <= 4 for colour in colours for c, t in zip(colour, tint, strict=True)), colours
        assert (bottom, (left + right) / 2) == (31 * 3, 70 * 3)  # on the 31 px baseline, centred in the slot
