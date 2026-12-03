from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
import re
import io
import struct

import pytest
from PIL import Image

from wozmod.art import build, faces, imaging, lettering, vector
from wozmod.fonts.word_key import word_key

FILL, OUTLINE = (220, 180, 40, 255), (8, 4, 0, 255)
DARK_INK, HELP_INK = (41, 40, 41, 255), (38, 38, 38, 255)  # the stock pause and help rows' lettering


def scaled(width: int, height: int, ink: list[int], colour=DARK_INK):
    """A letters stub: a width x height label (in stock texels) inked over `ink`, its baseline the ink's bottom,
    drawn at the request's scale, so the stock geometry times the hires scale is where it lands."""
    def draw(request):
        s = request["scale"]
        image = Image.new("RGBA", (width * s, height * s))
        box = [v * s for v in ink]
        image.paste(colour, tuple(box))
        return image, {"ink": box, "baseline": box[3]}
    return draw


def hires_bin(entries: Path, vector_args: tuple, **options) -> bytes:
    """The hires.bin vector.hires_bin writes."""
    out = io.BytesIO()
    vector.hires_bin(entries, vector_args, out, **options)
    return out.getvalue()


class Texture:
    def __init__(self, image):
        self.width, self.height, self.image = *image.size, image

    def decode_rgba(self):
        return self.image.tobytes()


class Target(Texture):
    pixel_format, payload = 8, b"image"

    def encode_rgba(self, data):
        return Image.frombytes("RGBA", (self.width, self.height), data)



def test_spacing_fit_does_not_drop_space_contribution():
    right, left, space = {"a": 10, "b": 7, "c": 12}, {"a": 1, "b": 3, "c": 2}, 6
    pairs = [(x, y, n, right[x] + left[y] + space * n) for x in "abc" for y in "abc" for n in (0, 1)]
    got_right, got_left, got_space = faces.fit_spacing(pairs)
    assert abs(got_space - space) < 1e-6
    for x in "abc":
        for y in "abc":
            assert abs(got_right[x] + got_left[y] - right[x] - left[y]) < 1e-6


def test_accented_letter_seen_only_after_a_wide_space_keeps_its_base_letter_sides():
    # Bug: a letter met only after a space fits its left side from the donor's word gap, so a donor
    # that set that gap wide puts the same wide gap before the letter in every word we draw.
    row = Image.new("RGBA", (120, 16))
    boxes = [(2, 4, 7, 14), (9, 4, 17, 14), (19, 4, 24, 14), (26, 4, 31, 14),  # a O a a
             (41, 4, 46, 14), (48, 4, 56, 14), (58, 4, 63, 14),                    # a O a, 10px word gap
             (73, 4, 78, 14),                                                     # a, 10px word gap
             (98, 1, 106, 2), (98, 4, 106, 14), (108, 4, 113, 14)]                 # Ō a after a 20px gap
    for box in boxes:
        row.paste(FILL, box)
    face = faces.Face([(row, "aOaa aOa a Ōa", faces.yellow, 3, None)])

    def gap(text):
        image, _ = face.render(text)
        inked = [image.crop((x, 0, x + 1, image.height)).getbbox() is not None for x in range(image.width)]
        return inked.index(True, inked.index(False)) - inked.index(False)

    assert gap("a Ōa") == gap("a Oa") == 10


def test_glyph_fills_keeps_a_dot_and_stem_as_one_letter():
    row = Image.new("RGBA", (40, 12), OUTLINE)
    for box in ((2, 2, 6, 10), (12, 1, 14, 3), (12, 5, 14, 10), (20, 2, 24, 10)):
        row.paste(FILL, box)
    fills = faces.glyph_fills(row, "a ib")
    assert [len(f) for f in fills] == [32, 4 + 10, 32]


def test_dream_donor_crop_is_not_shifted_or_resampled():
    import struct
    from wozmod.formats.textures import G1T_HEADER, G1T_TEXTURE_HEADER

    def texture(image):
        dimensions = ((image.width.bit_length() - 1)
                      | (image.height.bit_length() - 1) << 4)
        pixels = image.tobytes("raw", "BGRA")
        size = G1T_HEADER.size + 4 + G1T_TEXTURE_HEADER.size + len(pixels)
        return (G1T_HEADER.pack(b"GT1G", b"0000", size, G1T_HEADER.size, 1, 0, 0, 0)
                + struct.pack("<I", 4) + G1T_TEXTURE_HEADER.pack(0x10, 1, dimensions, 0)
                + pixels)

    small = texture(Image.new("RGBA", (4, 4), (1, 2, 3, 255)))
    square = texture(Image.new("RGBA", (256, 256), (90, 60, 20, 255)))
    package = (b"".join(small + bytes(2048 - len(small)) for _ in range(64))
               + square + bytes(-len(square) % 2048))
    source = Image.frombytes("RGBA", (256, 512), bytes(
        channel for y in range(512) for x in range(256)
        for channel in (x, y % 256, (3 * x + 7 * y) % 256, 255)))
    donors = {("wo2-x360", 27): {105: build.parse_g1t(texture(source))}}
    edit = {"entry": 4095, "item": 64, "texture": 0,
            "card": {"wo2-x360": [27, 105, 0], "box": [0, 40, 196, 236]}}
    result = build.parse_texture_package(build.edited_entry(package, [edit], donors))
    served = result.items[64].g1t.textures[0]
    expected = Image.new("RGBA", (256, 256))
    expected.paste(source.crop((0, 40, 196, 236)), (0, 0))
    assert (served.width, served.height, served.decode_rgba()) == (
        256, 256, expected.tobytes())
    assert result.items[63].source == small


def test_stage_title_redraws_only_a_condensed_donor():
    line = Image.new("RGBA", (30, 20))
    line.paste(FILL, (0, 4, 30, 16))
    face = type("Face", (), {"render": lambda self, text: (line, 16)})()

    def donors(wo1_width):
        art = Image.new("RGBA", (64, 32))
        art.paste(FILL, (0, 10, wo1_width, 22))
        texture = Target(art)
        texture.payload = b"wo1!!"
        return {"faces": {"title": face}, 5: {0: type("G1t", (), {"textures": [texture]})}}

    edit, target = {"stage_title": "Title", "baseline": 22, "wo1-x360": [5, 0, 0]}, Target(Image.new("RGBA", (64, 32)))
    assert build.payload(target, edit, donors(30), None) == b"wo1!!"
    drawn = build.payload(target, edit, donors(24), None)
    assert drawn.getbbox() == (0, 10, 30, 22)


def test_stage_title_takes_wo2_first_and_wo1_when_wo2_is_condensed():
    # Bug: the donor order is reversed (a WO2 stage shows the WO1 picture), or a condensed WO2 title drops straight
    # to our lettering although the WO1 picture of the same name fits.
    line = Image.new("RGBA", (30, 20))
    line.paste(FILL, (0, 4, 30, 16))
    face = type("Face", (), {"render": lambda self, text: (line, 16)})()

    def art(width, payload):
        image = Image.new("RGBA", (64, 32))
        image.paste(FILL, (0, 10, width, 22))
        texture = Target(image)
        texture.payload = payload
        return type("G1t", (), {"textures": [texture]})()

    def served(wo2_width):
        donors = {"faces": {"title": face}, ("wo2-x360", 11): {3: art(wo2_width, b"wo2!!")}, 14: {7: art(30, b"wo1!!")}}
        edit = {"stage_title": "Title", "baseline": 22, "wo2-x360": [11, 3, 0], "wo1-x360": [14, 7, 0]}
        return build.payload(Target(Image.new("RGBA", (64, 32))), edit, donors, None)

    assert (served(30), served(24)) == (b"wo2!!", b"wo1!!")  # payloads as long as the target's


def test_a_whole_copy_row_refuses_a_donor_of_a_size_neither_the_stock_nor_the_row_declares():
    # Bug: a pointer shifted onto a neighbouring donor texture of another size is silently re-placed into the stock
    # art's ink box, so a menu shows the wrong picture and nothing fails.
    from types import SimpleNamespace

    donor = Target(Image.new("RGBA", (128, 32)))
    donor.payload = b"donor"
    stock = Target(Image.new("RGBA", (64, 32)))
    donors = {5: {0: SimpleNamespace(textures=[donor])},
              "stock": SimpleNamespace(items={151: SimpleNamespace(g1t=SimpleNamespace(textures=[stock]))})}
    row = {"entry": 4079, "item": 151, "texture": 0, "wo1-x360": [5, 0, 0]}
    with pytest.raises(ValueError, match=r"4079\.151: donor \[5, 0, 0\] is 128x32"):
        build.payload(stock, row, donors, None)
    # The row declares the donor's size: the stock texture is enlarged to it and the donor served whole.
    assert build.payload(Target(Image.new("RGBA", (128, 32))), row | {"size": [128, 32]}, donors, None) == b"donor"


def test_shadow_does_not_paint_under_antialiased_border_or_opening():
    white, dark = (240, 240, 240, 255), (49, 52, 49, 255)
    art = Image.new("RGBA", (4, 5), white)
    art.paste(dark, (0, 0, 3, 2))
    art.putpixel((2, 1), (106, 107, 106, 255))
    edit = {"shadow": {"from": 2, "rgb": [[164, 168, 159], [222, 227, 214]]}}
    image = build.payload(Target(art), edit, {}, None)
    assert [image.getpixel((x, 2))[0] for x in range(4)] == [164, 164, 240, 240]
    assert [image.getpixel((x, 3))[0] for x in range(4)] == [222, 222, 240, 240]
    assert image.getpixel((0, 4)) == white


def test_composed_row_does_not_drop_prefix_strokes():
    stock = Image.new("RGBA", (64, 32))
    for x in (0, 8, 50):
        stock.paste(FILL, (x, 10, x + 4, 18))
    word = Image.new("RGBA", (16, 32))
    word.paste(FILL, (0, 10, 10, 18))
    donors = {1: {2: type("G1t", (), {"textures": [Texture(word)]})}}
    rows = [[{"box": (0, 0, 64, 32), "strokes": 2}, {"wo1-x360": [1, 2, 0], "box": (0, 0, 16, 32)}]]
    alpha = build.composed(stock, rows, donors, "centre", 3).getchannel("A")
    assert alpha.getbbox() == (14, 10, 39, 18)
    assert [alpha.getpixel((x, 12)) for x in (14, 18, 22, 26, 29, 38)] == [255, 0, 255, 0, 255, 255]


def test_a_plate_widened_past_its_source_texture_keeps_its_right_end():
    """A skill tag's blank (70 px art in a 128 px texture) widened to 138: the plate was cut at the source's width."""
    source = Image.new("RGBA", (128, 32))
    source.paste((40, 40, 90, 255), (0, 0, 70, 28))
    source.putpixel((69, 5), (200, 0, 0, 255))  # the plate's right end
    plate = imaging.plated(source, 138, 35, 2)
    assert plate.getchannel("A").getbbox() == (0, 0, 138, 28)
    assert plate.getpixel((137, 5)) == (200, 0, 0, 255)


def test_vector_overflow_fails_instead_of_leaving_native_pixels(letters, hires_sheet):
    served = Image.new("RGBA", (16, 32))
    served.paste(DARK_INK, (2, 8, 14, 25))
    letters(scaled(30, 24, [0, 0, 30, 24]))  # 30 texels of ink: past the 16-wide texture wherever it is placed
    mapping = {"faces": {}, "textures": [{"entry": 4080, "item": 7, "rows": [[{"text": "Alder archive"}]]}]}
    with pytest.raises(ValueError, match="full-width ink.*leaves the 16-wide texture"):
        hires_sheet(served, mapping, 4080, 7, dark="pause")


def test_vector_dark_row_does_not_take_a_long_crossbar_as_baseline(letters, hires_sheet):
    served = Image.new("RGBA", (64, 32))
    served.paste(DARK_INK, (7, 9, 26, 23))
    served.paste(DARK_INK, (26, 9, 62, 12))  # a crossbar along the top: the row's baseline stays at 23
    letters(scaled(24, 21, [2, 4, 22, 18]))
    mapping = {"faces": {}, "textures": [{"entry": 4080, "item": 6, "rows": [[{"text": "Menu"}]]}]}
    _, art = hires_sheet(served, mapping, 4080, 6, dark="pause")[4080, 6]
    assert art.getbbox() == (7 * 3, (23 - 14) * 3, (7 + 20) * 3, 23 * 3)  # 20 texels of ink from the row's left


def test_squeeze_does_not_shrink_fitting_rows_or_default_build(letters, hires_sheet):
    letters(scaled(24, 21, [2, 4, 22, 18]))  # 20 texels of ink
    mapping = {"faces": {}, "textures": [{"entry": 4080, "item": 6, "rows": [[{"text": "Menu"}]]}]}
    for official_width in (24, 12, 8):
        left = 0 if official_width == 8 else 7
        served = Image.new("RGBA", (64, 32))
        served.paste(DARK_INK, (left, 9, left + official_width, 23))
        drawn = lambda **options: hires_sheet(served, mapping, 4080, 6, dark="pause", **options)[4080, 6][1]
        default = drawn()
        assert default.tobytes() == drawn(squeeze=False).tobytes()
        squeezed = drawn(squeeze=True)
        if official_width == 24:
            assert squeezed.tobytes() == default.tobytes()
        else:
            fill = squeezed.getchannel("A").point(lambda a: 255 if a > 128 else 0)
            assert fill.getbbox() == (left * 3, 27, (left + official_width) * 3, 69)


def test_serif_renderer_does_not_alias_distinct_donor_references(letters, hires_sheet):
    references = {"1.13": (220, 180, 40, 255), "17.34": (221, 180, 40, 255),
                  "15.9": (201, 100, 40, 255), "15.10": (251, 100, 40, 255)}
    marks = {"1.13": (255, 0, 0, 255), "17.34": (0, 255, 0, 255),  # a colour per reference, exact in DXT5
             "15.9": (0, 0, 255, 255), "15.10": (255, 255, 0, 255)}

    def render(request):
        options, s = request["options"], request["scale"]
        ref = options[options.index("--ref") + 1] if "--ref" in options else ""
        label = Image.new("RGBA", (20 * s, 20 * s), marks.get(ref, (255, 0, 255, 255)))
        return label, {"ink": [0, 0, 20 * s, 20 * s], "baseline": 16 * s}

    letters(render)
    faces = {"header": {"rows": [{"wo1-x360": [*map(int, ref.split(".")), 0], "texts": ["Alder"]}
                                 for ref in references]}}
    for entry, item, ref in [(4060, 33, "1.13"), (4080, 38, "17.34"),  # header sheets
                             (4077, 20, "15.9"), (4077, 22, "15.10")]:  # value sheets
        served = Image.new("RGBA", (128, 64))
        served.paste(references[ref], (10, 8, 50, 32))
        mapping = {"faces": faces, "textures": [
            {"entry": entry, "item": item, "rows": [[{"wo1-x360": [*map(int, ref.split(".")), 0], "row": 0}]]}]}
        _, art = hires_sheet(served, mapping, entry, item, plate=(128, 64, 64, 0))[entry, item]
        assert {pixel for pixel in art.get_flattened_data() if pixel[3]} == {marks[ref]}, ref


def test_officer_detail_does_not_clip_leading_glow(monkeypatch, letters, hires_sheet):
    def label(request):
        s = request["scale"]
        image = Image.new("RGBA", (64 * s, 40 * s), (255, 255, 255, 255))
        image.paste((255, 0, 0, 1), (0, 0, s, 40 * s))  # the glow: a faint column left of the ink
        return image, {"ink": [9 * s, 0, 55 * s, 40 * s], "fill": [9 * s, 55 * s], "baseline": 32 * s}

    letters(label)
    served = Image.new("RGBA", (512, 256))
    served.paste((255, 255, 255, 255), (3, 134, 60, 158))
    texts = [None, None, None, "Alder controls"]
    monkeypatch.setattr(vector, "PAUSE_BUTTON_ROWS", {
        (4080, item, 3): (word_key("Alder controls"), 198.062306, 4.981308, 32, None, None)
        for item in (44, 45)
    })
    mapping = {"faces": {}, "textures": [{"entry": 4080, "item": 44, "rows": [[{"text": text}] for text in texts],
                                          "bands": [(42 * row, 42 * (row + 1)) for row in range(4)],
                                          "align": "left"}]}
    for item in (44, 45):  # 45 letters 44's rows
        _, art = hires_sheet(served, mapping, 4080, item, plate=(512, 168, 42, 0))[4080, item]
        assert sum(p == (255, 0, 0, 1) for p in art.get_flattened_data()) == 3 * 40 * 3, item


@pytest.mark.parametrize("entry,item", [(4069, 0), (4074, 10)])
def test_help_does_not_recenter_a_shorter_label(entry, item, letters, hires_sheet):
    served = Image.new("RGBA", (64, 32))
    served.paste(HELP_INK, (20, 9, 50, 23))
    letters(scaled(16, 21, [2, 4, 12, 18], HELP_INK))
    mapping = {"faces": {}, "textures": [{"entry": entry, "item": item, "rows": [[{"text": "Help"}]]}]}
    _, art = hires_sheet(served, mapping, entry, item, dark="help")[entry, item]
    assert art.getbbox() == ((50 - 10) * 3, 9 * 3, 50 * 3, 23 * 3)  # 10 texels of ink on the official right edge


def test_a_strip_hint_sets_its_quad_from_its_ink(letters, hires_sheet):
    """Bug: the strip behind a camp hint is drawn from the hint quad's x and width (0x533200), so ink placed anywhere
    but 4 texels in, or a quad running on past the ink, puts the first letters on the strip's fade or moves the ink's
    right edge off 1175. Each width, with the ink's sub-texel ends, keeps the ink from 4 to 5 texels in, its right
    edge 1 before the quad's end, the cap baseline 23 down, and the row's minimum the quad."""
    scale, bad = 3, []
    served = Image.new("RGBA", (1024, 32))
    served.paste(HELP_INK, (8, 9, 500, 21))  # the stock-size art's own row: its place must not count
    mapping = {"faces": {}, "textures": [{"entry": 4060, "item": 2, "rows": [[{"text": "Hint"}]]}]}
    for ink in (30, 301, 302, 1635, 1767):  # ink width at 3x: whole, a third and two thirds past a texel
        def draw(request, ink=ink):
            s = request["scale"]
            w = round(ink * s / scale)
            label = Image.new("RGBA", (w + 6, 40 * s // scale))
            box = [2, 4, 2 + w, 10 * s]
            label.paste(HELP_INK, tuple(box))
            return label, {"ink": box, "baseline": box[3]}

        letters(draw)
        row, art = hires_sheet(served, mapping, 4060, 2, dark="help")[4060, 2]
        left, _, right, bottom = art.getchannel("A").getbbox()
        got = (left / scale, row.minimum - right / scale, bottom / scale)
        if not (4 <= got[0] < 5 and got[1] == pytest.approx(1, abs=1 / scale) and got[2] == 23):
            bad.append((ink, row.minimum, got))
    assert bad == []


def test_notice_growth_does_not_separate_shared_right_edges(letters, hires_sheet):
    served = Image.new("RGBA", (1024, 64))
    served.paste(HELP_INK, (7, 8, 413, 24))
    served.paste(HELP_INK, (119, 40, 413, 56))

    def label(request):
        width = 450 if request["text"] == "Wide" else 300
        return scaled(width + 4, 24, [2, 4, width + 2, 20], HELP_INK)(request)

    letters(label)
    mapping = {"faces": {}, "textures": [{"entry": 4074, "item": 10,
                                          "rows": [[{"text": "Wide"}], [{"text": "Short"}]]}]}
    row, art = hires_sheet(served, mapping, 4074, 10, dark="help")[4074, 10]
    rights = [art.crop((0, top, art.width, top + 96)).getbbox()[2] / 3 for top in (0, 96)]
    assert [right - (row.minimum - 420) for right in rights] == [413, 413]


def test_hires_bank_does_not_serialize_a_sheet_smaller_than_its_quad(monkeypatch, tmp_path, letters):
    import struct

    from wozmod.art.hires import read_hires_bank
    from wozmod.formats.textures import G1T_HEADER, G1T_TEXTURE_HEADER

    served = Image.new("RGBA", (512, 32))
    served.paste((38, 38, 38, 255), (3, 8, 305, 24))
    pixels = served.tobytes("raw", "BGRA")
    size = G1T_HEADER.size + 4 + G1T_TEXTURE_HEADER.size + len(pixels)
    source = (G1T_HEADER.pack(b"GT1G", b"0000", size, G1T_HEADER.size, 1, 0, 0, 0)
              + struct.pack("<I", 4) + G1T_TEXTURE_HEADER.pack(0x10, 1, 0x59, 0) + pixels)
    entries = tmp_path / "wozmod/entries"
    entries.mkdir(parents=True)
    (entries / "4060.bin").write_bytes(source)
    def label(request):  # 346 x 24 units, ink 0.5 to 344.5 across and 4 to 20 down
        scale = request["scale"]
        image = Image.new("RGBA", (346 * scale, 24 * scale))
        ink = [scale // 2, 4 * scale, 689 * scale // 2, 20 * scale]
        image.paste((38, 38, 38, 255), tuple(ink))
        return image, {"ink": ink, "baseline": ink[3]}

    letters(label)
    monkeypatch.setattr(vector, "HIRES", [])
    monkeypatch.setattr(vector, "DARK", {(4060, 0): "help"})
    monkeypatch.setattr(vector, "HIRES_NATIVE_MENU", set())
    monkeypatch.setattr(vector, "HELP_QUAD_WIDTH", {(4060, 0): 476})
    mapping = {"faces": {}, "textures": [{"entry": 4060, "item": 0,
                                           "rows": [[{"text": "Help"}]]}]}
    blob = hires_bin(entries, (mapping, {}))
    row, = read_hires_bank(blob)
    assert (row.w, row.minimum) == (520, 520)
    assert len(row.blocks[0][0]) == 520 * 3 * 32 * 3  # the 3x image spans the whole quad: DXT5, a byte per texel
    assert (entries / "4060.bin").read_bytes() == source
    # Bug: the threaded encode (native codecs, jobs > 1) hands back an unfinished or different sheet.
    assert hires_bin(entries, (mapping, {}), jobs=4) == blob


def test_hires_bank_does_not_shrink_frozen_attribute_samples(monkeypatch, tmp_path, letters):
    import struct

    from wozmod.art.hires import read_hires_bank
    from wozmod.formats.textures import G1T_HEADER, G1T_TEXTURE_HEADER

    minima = [76, 48, 52, 72, 56, 68, 92, 52, 76, 80, 64, 80, 72, 68]
    accepted = {item: width for item, width in enumerate(minima, 83)}
    others = {(4080, 6): 32, (4080, 33): 40}
    served = Image.new("RGBA", (128, 32))
    served.paste((38, 38, 38, 255), (0, 6, 16, 23))
    pixels = served.tobytes("raw", "BGRA")
    size = G1T_HEADER.size + 4 + G1T_TEXTURE_HEADER.size + len(pixels)
    g1t = (G1T_HEADER.pack(b"GT1G", b"0000", size, G1T_HEADER.size, 1, 0, 0, 0)
           + struct.pack("<I", 4) + G1T_TEXTURE_HEADER.pack(0x10, 1, 0x57, 0) + pixels)
    member = g1t + bytes((-len(g1t)) % 2048)
    entries = tmp_path / "wozmod/entries"
    entries.mkdir(parents=True)
    sources = {4079: member * 97, 4080: member * 34}
    for entry, payload in sources.items():
        (entries / f"{entry}.bin").write_bytes(payload)
    mapping = {"faces": {}, "textures": [
        {"entry": entry, "item": item, "rows": [[{"text": f"{entry}.{item}"}]]}
        for entry, item in [(4079, item) for item in accepted] + list(others)
    ]}
    monkeypatch.setattr(vector, "HIRES", [])
    monkeypatch.setattr(vector, "HIRES_NATIVE_MENU", set())
    monkeypatch.setattr(vector, "DARK", {
        **{(4079, item): "attributes" for item in accepted},
        **{key: "pause" for key in others},
    })
    narrower = False

    def label(request):
        scale, (entry, item) = request["scale"], map(int, request["text"].split("."))
        right = (accepted[item] - 2 if entry == 4079 else others[(entry, item)] - 2)
        if narrower and entry == 4079:
            right -= 12
        width = right * scale
        image = Image.new("RGBA", (width, 64))
        image.paste((item, 38, 38, 255), (0, 6, width, 46))
        return image, {"ink": [0, 6, width, 46], "baseline": 46}

    letters(label)
    before = hires_bin(entries, (mapping, {}))
    narrower = True
    after = hires_bin(entries, (mapping, {}))

    old, new = ({(row.entry, row.item): row for row in read_hires_bank(bank)} for bank in (before, after))
    assert set(old) == set(new) == {(4079, item) for item in accepted} | set(others)
    assert [old[4079, item].minimum for item in accepted] == minima
    assert [new[4079, item].minimum for item in accepted] == minima
    for key, row in old.items():
        if key[0] == 4079:
            assert replace(new[key], blocks=[]) == replace(row, blocks=[]), key
            assert new[key].blocks[0][0] != row.blocks[0][0], key
        else:
            assert new[key] == row, key
    assert {entry: (entries / f"{entry}.bin").read_bytes() for entry in sources} == sources


def test_donor_stem_does_not_ignore_explicit_archives_or_skip_either_member(tmp_path):
    import hashlib
    from wozmod.discs import DiscError
    from wozmod.donors import Donor, DonorFile

    contents = {"linkdata_ens.idx": b"index", "linkdata_ens.lnk": b"archive"}
    donor = Donor("synthetic", "xdvdfs", tuple(
        DonorFile(name, name, len(content), hashlib.sha256(content).hexdigest())
        for name, content in contents.items()
    ))
    stem = tmp_path / "requested"
    for name, content in contents.items():
        stem.with_suffix("." + name.rsplit(".", 1)[1]).write_bytes(content)
    assert build.donor_stem(stem, tmp_path / "absent-disc", donor, tmp_path / "unused") == stem
    for suffix, original in ((".idx", b"index"), (".lnk", b"archive")):
        stem.with_suffix(suffix).write_bytes(b"x" * len(original))
        with pytest.raises(DiscError, match="hash"):
            build.donor_stem(stem, None, donor, tmp_path / "unused")
        stem.with_suffix(suffix).write_bytes(original)


def test_donor_stem_extracts_disc_members_to_the_requested_directory(tmp_path):
    import hashlib
    from wozmod.donors import Donor, DonorFile

    contents = (("linkdata_ens.idx", b"index"), ("linkdata_ens.lnk", b"archive"))
    donor = Donor("synthetic", "xdvdfs", tuple(
        DonorFile(name, name, len(content), hashlib.sha256(content).hexdigest())
        for name, content in contents
    ))
    image = bytearray(36 * 2048)
    image[32 * 2048:32 * 2048 + 20] = b"MICROSOFT*XBOX*MEDIA"
    image[33 * 2048 - 20:33 * 2048] = b"MICROSOFT*XBOX*MEDIA"
    struct.pack_into("<II", image, 32 * 2048 + 20, 33, 2048)
    for index, (name, content) in enumerate(contents):
        encoded = name.encode("ascii")
        record = struct.pack("<HHIIBB", 0, 8 if index == 0 else 0,
                             34 + index, len(content), 0x20, len(encoded)) + encoded
        offset = 33 * 2048 + index * 32
        image[offset:offset + len(record)] = record
        image[(34 + index) * 2048:(34 + index) * 2048 + len(content)] = content
    disc = tmp_path / "disc"
    disc.write_bytes(image)
    destination = tmp_path / "output"
    stem = build.donor_stem(None, disc, donor, destination)
    assert stem == destination / "linkdata_ens"
    assert {path.name: path.read_bytes() for path in destination.iterdir()} == dict(contents)


def test_font_environment_does_not_drop_package_or_inherited_import_paths(monkeypatch, tmp_path):
    import subprocess
    import sys

    inherited = tmp_path / "inherited"
    inherited.mkdir()
    (inherited / "authored_marker.py").write_text("VALUE = 'marker'\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(inherited))
    result = subprocess.run([
        sys.executable, "-S", "-c",
        "from wozmod.art.hires import hires_bank; import authored_marker; print(authored_marker.VALUE)",
    ], cwd=tmp_path, env=lettering.font_environment(), check=True, capture_output=True, text=True, encoding="utf-8")
    assert result.stdout == "marker\n"


@pytest.mark.parametrize("extra,message", [
    ([], "give --output-dir"),
    (["--entries", "42"], "give --output-dir"),
    (["--output-dir", "out", "--entries", "42"], "give --output-dir"),
    (["--entries", "42", "--preview-dir", "out", "--hires", "--hires-only"],
     "--hires-only needs --hires and --output-dir"),
])
def test_cli_rejects_invalid_selection_before_opening_inputs(monkeypatch, capsys, tmp_path, extra, message):
    monkeypatch.chdir(tmp_path)
    for name in ("WOZMOD_WO1_X360_DONOR", "WOZMOD_WO2_X360_DONOR", "WOZMOD_WO1_X360_ISO", "WOZMOD_WO2_X360_ISO"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit) as error:
        build.main(["--game", str(tmp_path / "absent-game"), *extra])
    assert error.value.code == 2
    assert message in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("path", [[], ["--hires", "--hires-only"]], ids=["full", "hires-only"])
def test_the_command_line_refuses_a_wrong_donor_archive_on_each_path(tmp_path, monkeypatch, capsys, path):
    """Bug: the command line leaves the donor check to build_art, so a --hires-only run, which never calls it, letters
    the large menus from an archive that fails its pin; or the full build stops turning the refusal into a usage exit."""
    from wozmod.donors import Donor, DonorFile

    contents = {"linkdata_ens.idx": b"index", "linkdata_ens.lnk": b"archive"}
    for name in ("WO1_X360", "WO2_X360"):
        monkeypatch.setattr(build, name, Donor(name, "xdvdfs", tuple(
            DonorFile(member, member, len(data), hashlib.sha256(data).hexdigest()) for member, data in contents.items())))
    stems = {}
    for folder in ("wo1-x360", "wo2-x360"):
        (tmp_path / folder).mkdir()
        for member, data in contents.items():
            (tmp_path / folder / member).write_bytes(b"x" * len(data) if folder == "wo2-x360" and member.endswith("lnk") else data)
        stems[folder] = str(tmp_path / folder / "linkdata_ens")
    output = tmp_path / "output"
    with pytest.raises(SystemExit) as error:
        build.main(["--game", str(tmp_path / "game"), "--output-dir", str(output), "--text-donors", str(tmp_path),
                    "--wo1-x360-donor", stems["wo1-x360"], "--wo2-x360-donor", stems["wo2-x360"], *path])
    assert error.value.code == 2
    assert "Wrong donor member hash: linkdata_ens.lnk" in capsys.readouterr().err
    assert not output.exists()


def test_officer_banner_recipe_serves_each_banner_its_own_whole_x360_member():
    """Goes red if the count stops stepping the WO2 X360 member (every banner shows the first) or the member is copied
    into the stock texture instead of replacing it (the 8x4 X360 art squeezed into the 4x4 stock one)."""
    def texture(width, height, colour):
        pixels = bytes((colour[2], colour[1], colour[0], colour[3])) * (width * height)
        dimensions = (width.bit_length() - 1) | ((height.bit_length() - 1) << 4)
        return (struct.pack("<4s4s6I", b"GT1G", b"test", 44 + len(pixels), 32, 1, 0, 0, 0)
                + struct.pack("<I", 4) + struct.pack("<BBHI", 0x10, 1, dimensions, 0) + pixels)

    stock = texture(4, 4, (1, 2, 3, 255))
    package = (stock + bytes(2048 - len(stock))) * 2
    green = (5, 180, 7, 255)
    red = (190, 10, 15, 255)
    donors = {("wo2-x360", 3): {0: build.parse_g1t(texture(8, 4, red)), 1: build.parse_g1t(texture(8, 4, green))}}
    recipe = {"entry": 4063, "item": 0, "texture": 0, "wo2-x360": [3, 0, 0], "count": 2}
    edited = build.parse_texture_package(build.edited_entry(
        package, [step for _, step in vector.expanded(recipe)], donors))
    served = [(t.width, t.height, t.decode_rgba()) for t in (item.g1t.textures[0] for item in edited.items)]
    assert served == [(8, 4, bytes(red) * 32), (8, 4, bytes(green) * 32)]


def test_draw_rows_does_not_drop_pieces_after_the_first_value(letters, hires_sheet):
    lettered = []

    def draw(request):
        lettered.append(request["text"])
        return scaled(20, 21, [0, 4, 20, 18], (255, 255, 255, 255))(request)

    letters(draw)
    served = Image.new("RGBA", (256, 128))
    for row in range(3):
        served.paste((156, 156, 156, 255), (10, row * 42 + 10, 50, row * 42 + 30))
    mapping = {"faces": {}, "textures": [{"entry": 4069, "item": 14, "draw": [
        {"face": "value_dim", "text": text, "into": [0, 8 + 42 * row, 60, 40 + 42 * row]}
        for row, text in enumerate(("Alder", "Birch", "Cedar"))
    ]}]}
    hires_sheet(served, mapping, 4069, 14, plate=(256, 126, 42, 0))
    assert lettered == ["Alder", "Birch", "Cedar"]


def test_count_neighbor_uses_its_own_donor_item(letters, hires_sheet):
    lettered = []

    def draw(request):
        options = request["options"]
        lettered.append((request["text"], options[options.index("--ref") + 1]))
        return scaled(20, 21, [0, 4, 20, 18], (255, 255, 255, 255))(request)

    letters(draw)
    served = Image.new("RGBA", (64, 32))
    served.paste((205, 205, 205, 255), (4, 4, 40, 24))
    mapping = {"faces": {"value": {"rows": [{"wo1-x360": [7, 10, 0], "texts": ["Wrong"]},
                                            {"wo1-x360": [7, 11, 0], "texts": ["Right"]}]}},
               "textures": [{"entry": 4079, "item": 20, "wo1-x360": [7, 10, 0], "count": 2}]}
    hires_sheet(served, mapping, 4079, 21, plate=(64, 32, 32, 0))  # 4079.21 is 4079.20's neighbour
    assert lettered == [("Right", "7.11")]


def test_help_rows_take_the_treatment_of_their_own_screen(letters, hires_sheet):
    """Bug: a help row letters with another screen's treatment (condensed, wide or condensed-camp)."""
    widths = {"condensed": 12, "wide": 20, "condensed-camp": 16}  # each treatment's ink, in texels

    def rendered_label(request):
        options = request["options"]
        width = widths[options[options.index("--role") + 1]]
        return scaled(width, 16, [0, 2, width, 12], HELP_INK)(request)

    letters(rendered_label)
    served = Image.new("RGBA", (128, 32))
    served.paste(HELP_INK, (3, 7, 50, 25))
    failures = []
    for entry, item, role in [(4069, 0, "condensed"), (4060, 6, "wide"), (4060, 12, "condensed-camp")]:
        mapping = {"faces": {}, "textures": [{"entry": entry, "item": item, "rows": [[{"text": "Fixture"}]]}]}
        _, art = hires_sheet(served, mapping, entry, item, dark="help")[entry, item]
        box = art.getbbox()
        if box[2] - box[0] != widths[role] * 3:
            failures.append((entry, item, (box[2] - box[0]) / 3, role))
    assert not failures, failures


def test_native_ability_bank_does_not_grow_fitting_ink_or_drop_fixed_reserve(monkeypatch, tmp_path, letters):
    from wozmod.art.hires import read_hires_bank

    source = (struct.pack("<4s4s6I", b"GT1G", b"test", 44 + 128 * 64 * 4, 32, 1, 0, 0, 0)
              + struct.pack("<I", 4) + struct.pack("<BBHI", 0x10, 1, 0x67, 0)
              + bytes(128 * 64 * 4))
    member = source + bytes(-len(source) % 2048)
    entries = tmp_path / "entries"
    entries.mkdir()
    (entries / "4079.bin").write_bytes(member * 77)
    monkeypatch.setattr(vector, "HIRES", [])
    monkeypatch.setattr(vector, "DARK", {})
    fill = Image.new("RGBA", (128, 64))
    fill.paste((255, 255, 255, 255), (0, 2, 50, 28))  # the donor's fill: the label's pen at left 0, baseline 28
    donor = {16: {0: type("G", (), {"textures": [Texture(fill)]})()}}

    def rendered_label(request):  # a label as wide as its text says, at its scale
        width = int(request["text"]) * request.get("scale", 1)
        image = Image.new("RGBA", (width, 64))
        image.paste((220, 180, 40, 255), (0, 2, width, 56))
        return image, {"ink": [0, 2, width, 56], "baseline": 56}

    letters(rendered_label, native=lambda requests, keep: [rendered_label(request) for request in requests])
    failures = []
    for item, right, minimum in ((76, 112, 0), (76, 113, 116), (69, 126, 144)):
        monkeypatch.setattr(vector, "HIRES_NATIVE_MENU", {(4079, item)})
        monkeypatch.setattr(vector, "reference", lambda texture, row, text=str(right): {
            "pc_text": text, "role_variant": "yellow"})
        mapping = {"textures": [{"entry": 4079, "item": item, "texture": 0, "wo1-x360": [16, 0, 0]}]}
        bank = hires_bin(entries, (mapping, donor | vector.prepare_native_labels(mapping, entries={4079})))
        row, = read_hires_bank(bank)
        actual = row.minimum
        if actual != minimum:
            failures.append((item, right, actual, minimum))
    assert not failures, failures


def test_squish_condenses_an_overflowing_pause_row_to_its_official_width(monkeypatch, letters, hires_sheet):
    # Bug: pause rows skip the squish step and keep full-width lettering past the official width.
    letters(scaled(24, 21, [2, 4, 22, 18], (200, 200, 200, 255)))  # 20 texels of ink
    monkeypatch.setattr(vector, "PAUSE_BUTTON_ROWS", {(4080, 0, 0): (word_key("Menu"), 12.0, 7.0, 23, None, None)})
    served = Image.new("RGBA", (64, 32))
    served.paste((200, 200, 200, 255), (7, 9, 19, 23))
    mapping = {"faces": {}, "textures": [{"entry": 4080, "item": 0, "rows": [[{"text": "Menu"}]]}]}
    for squeeze, right in ((False, 7 + 20), (True, 7 + 12)):  # the official row is 12 wide
        _, art = hires_sheet(served, mapping, 4080, 0, plate=(64, 32, 32, 0), squeeze=squeeze)[4080, 0]
        fill = art.getchannel("A").point(lambda a: 255 if a > 128 else 0)
        assert fill.getbbox() == (7 * 3, 9 * 3, right * 3, 23 * 3), squeeze


def test_row_with_a_quad_window_is_centred_and_condensed_inside_it():
    """Labels centred across the 512 sheet showed only their left half through the stock 252-wide quad."""
    stock = Image.new("RGBA", (128, 64))
    stock.paste(FILL, (40, 10, 80, 20))
    stock.paste(FILL, (40, 42, 80, 52))
    word = Image.new("RGBA", (90, 20))
    word.paste(FILL, (0, 4, 90, 16))
    face = type("Face", (), {"render": lambda self, text: (word, 16)})()
    rows = [[{"face": "f", "text": "WIDE", "window": [6, 66]}], [{"face": "f", "text": "WIDE"}]]
    image = build.composed(stock, rows, {"faces": {"f": face}}, "full", 0, [(0, 32), (32, 64)])
    alpha = image.getchannel("A")
    assert alpha.crop((0, 0, 128, 32)).getbbox() == (6, 10, 66, 22)
    assert alpha.crop((0, 32, 128, 64)).getbbox() == (19, 10, 109, 22)
    squish_off = build.composed(stock, rows[:1], {"faces": {"f": face}, "squish": False}, "full", 0, [(0, 32)])
    assert squish_off.getchannel("A").getbbox() == (0, 10, 90, 22)


def test_a_hint_wider_than_its_room_condenses_to_it_at_both_sizes(letters, hires_sheet):
    """Bug: a hint wider than its strip was lettered at full width, so its quad showed only its first words."""
    stock = Image.new("RGBA", (1024, 32))
    stock.paste(FILL, (1, 8, 300, 24))
    word = Image.new("RGBA", (800, 20))
    word.paste(FILL, (0, 4, 800, 16))
    face = type("Face", (), {"render": lambda self, text: (word, 16)})()
    rows = [[{"face": "help", "text": "Hint", "room": 588}]]
    small = build.composed(stock, rows, {"faces": {"help": face}}, "left", 0, [(0, 32)])
    assert small.getchannel("A").getbbox()[::2] == (1, 589)  # 800 condensed to 588, from the row's own left
    # the large art: its official row as wide as the full-width small one, the room still the limit
    served = Image.new("RGBA", (1024, 32))
    served.paste(HELP_INK, (1, 8, 801, 24))
    letters(scaled(804, 24, [2, 4, 802, 20], HELP_INK))
    mapping = {"faces": {}, "textures": [{"entry": 4060, "item": 10, "rows": rows}]}
    _, art = hires_sheet(served, mapping, 4060, 10, dark="help", squeeze=True)[4060, 10]
    box = art.getchannel("A").getbbox()
    assert box[2] - box[0] == pytest.approx(3 * 588, abs=2)


def test_a_lettering_face_survives_the_trip_from_a_worker_with_its_fill_test(monkeypatch):
    # Bug: the face cannot be pickled (its fill test is a lambda), so the build with workers fails, or the
    # face comes back with another fill test and finds other pixels.
    import pickle

    face = faces.Face.__new__(faces.Face)
    face.__dict__.update(is_fill=faces.FILLS["help"], glyphs={}, kern={})
    back = pickle.loads(pickle.dumps(face))
    assert back.is_fill is faces.FILLS["help"] and back.__dict__.keys() == face.__dict__.keys()


def _named_face(mapping, donors, name):
    return name.upper()


def test_the_build_letters_with_exactly_the_faces_its_edits_name(monkeypatch):
    """Bugs: a face a nested piece or a stage title names is left out (the build stops on it), a face no edit names is
    built anyway, or a preview of an entry that letters with no face cannot start (a pool of no workers)."""
    monkeypatch.setattr(faces, "_face", _named_face)
    mapping = {"faces": {"list": {}, "header": {}, "tabs": {}}}
    edits = {"none": [{"blank": True}],
             "nested and title": [{"rows": [[{"text": "a"}, {"face": "header", "text": "b"}]]}, {"stage_title": "c"}],
             "parts": [{"draw": [{"face": "tabs", "parts": ["d"]}]}]}
    built = {name: list(faces.faces(mapping, {}, 4, faces.used_faces(group))) for name, group in edits.items()}
    assert built == {"none": [], "nested and title": ["title", "header"], "parts": ["tabs"]}


def test_every_official_sheet_a_face_names_is_a_donor_the_recipes_pass() -> None:
    """Bug: a face key naming a sheet by another number than its recipe's donor (such as the WO1 PC number of a WO1
    X360 entry) never meets the --ref the build passes, so its fitted variant (NORMAL@15.9) silently drops."""
    def donors(node):
        if isinstance(node, dict):
            if isinstance(node.get("wo1-x360"), list):
                yield "{}.{}".format(*node["wo1-x360"][:2])
            node = list(node.values())
        if isinstance(node, list):
            for child in node:
                yield from donors(child)

    passed = {sheet for edit in json.loads(build.MAPPING.read_text(encoding="utf-8"))["textures"]
              for _, step in vector.expanded(edit) for sheet in donors(step)}
    faces = "".join((build.REPO / "src/wozmod/fonts" / f"{face}.py").read_text(encoding="utf-8") for face in ("headervec", "valuevec"))
    named = set(re.findall(r"""['"][^'"@]+@(\d+\.\d+)['"]""", faces))
    assert named and named <= passed, named - passed


def test_touching_letters_part_at_their_join():
    # Bug: two letters whose serifs touch in the donor art (one shape) stop the row from segmenting, or are
    # parted through a letter's body instead of at the thin join.
    row = Image.new("RGBA", (30, 12))
    row.paste((255, 255, 0, 255), (2, 1, 12, 11))  # a 10-wide letter
    row.paste((255, 255, 0, 255), (12, 10, 15, 11))  # serifs meeting along the baseline
    row.paste((255, 255, 0, 255), (15, 1, 22, 11))  # a 7-wide letter
    first, second = faces.glyph_fills(row, "AB", least=3)
    assert max(x for x, _ in first) < min(x for x, _ in second)
    assert {x for x, _ in first} >= set(range(2, 12)) and {x for x, _ in second} >= set(range(15, 22))


def test_plate_room_from_its_recipe_sets_the_squeeze_not_the_1x_word(monkeypatch, letters, hires_sheet):
    # Bug: a plate whose recipe gives its room still squeezes the hi-res word to the 1x word's ink, which is only a
    # reference drawn in another face, so the word comes out narrower than the room it was given.
    served = Image.new("RGBA", (64, 16), (190, 190, 190, 255))
    served.paste((40, 40, 40, 255), (4, 4, 14, 12))  # a short 1x reference word
    monkeypatch.setattr(vector, "DARK_PLATE", {(4069, 99): "plate"})
    letters(scaled(20, 12, [0, 2, 20, 10], (255, 255, 255, 255)))  # 20 texels: inside the recipe's room of 38
    mapping = {"faces": {}, "textures": [{"entry": 4069, "item": 99, "rows": [[{"text": "Word"}]],
                                          "geometry": [2, 40, 12]}]}
    _, overlay = hires_sheet(served, mapping, 4069, 99, dark="plate", squeeze=True)[4069, 99]
    assert overlay.getchannel("A").getbbox() == (2 * 3, (12 - 8) * 3, (2 + 20) * 3, 12 * 3)


def test_header_sheet_bands_keep_their_words_past_a_line_the_face_leaves_unread(letters, hires_sheet):
    """Goes red if the bands after a sheet line lettered by an into piece take the word one line up (the
    skipped line counted as read), or a WO2 sheet's words are looked up under its WO1 entry number."""
    lettered = []

    def draw(request):
        lettered.append(request["text"])
        return scaled(20, 21, [0, 4, 20, 18], (156, 156, 156, 255))(request)

    letters(draw)
    served = Image.new("RGBA", (64, 256))
    for row in range(4):
        served.paste((156, 156, 156, 255), (10, row * 42 + 10, 50, row * 42 + 30))
    sheet = [7, 24, 0]
    mapping = {"faces": {"header": {"rows": [
        {"wo2-x360": sheet, "texts": ["Alder", None, "Cedar", "Dogwood"]},
        {"wo1-x360": sheet, "texts": ["Wrong", "Wrong", "Wrong", "Wrong"]}]}},
        "textures": [{"entry": 4074, "item": 0, "draw": [
            {"wo2-x360": sheet, "box": [0, 0, 64, 40], "at": [0, 0]},
            {"face": "header", "text": "Birch", "into": [0, 42, 64, 82]},
            {"wo2-x360": sheet, "box": [0, 84, 64, 168], "at": [0, 84]}]}]}
    hires_sheet(served, mapping, 4074, 0, plate=(64, 168, 168, 0))  # 4074.0: a header sheet
    assert lettered == ["Alder", "Birch", "Cedar", "Dogwood"]


def _wo1_pc_pointers(value, path=""):
    """WO1 PC pointers: art donors numbered from WO1_PC_ENTRIES on (the repository hygiene test finds the "wo1" name)."""
    if isinstance(value, dict):
        donor = value.get("wo1-x360")
        if isinstance(donor, list) and donor[0] >= build.WO1_PC_ENTRIES:
            yield f"{path}: donor {donor}"
        for key, item in value.items():
            yield from _wo1_pc_pointers(item, f"{path}/{key}")
    elif isinstance(value, list):
        for k, item in enumerate(value):
            yield from _wo1_pc_pointers(item, f"{path}[{k}]")


def test_art_data_names_no_warriors_orochi_pc_art():
    """A WO1 PC entry number anywhere in the art data (a face row, a recipe, a piece) brings the PC disc back."""
    mapping = json.loads(build.MAPPING.read_text(encoding="utf-8"))
    stages = mapping["stage_names"]
    found = [*(f"{path.name}{found}" for path in sorted(build.MAPPING.parent.glob("*.json"))
               for found in _wo1_pc_pointers(json.loads(path.read_text(encoding="utf-8")))),
             *(f"stage {name}: {entry}" for name, entry in (("font", stages["font"][0]), ("titles", stages["titles"]["wo1-x360"]))
               if entry >= build.WO1_PC_ENTRIES)]
    assert found == []


# What the full art build reads, traced once with strace: the modules of src/wozmod but these, data/art, this file
# and conftest.py, the game and donor folders, and both Pythons with what they load (the font Python's fontforge, cairo
# and freetype are system packages, so the package database counts). Each full run checks the module list again
# through the bytecode the build leaves behind.
# 4077 holds dark plates (the RECORD labels); 4069 and 4060 draw the most face lettering (97 and 45 rows).
PARTIAL = (4077, 4069, 4060)


@pytest.mark.skipif(os.environ.get("WOZMOD_ART_COMPOSE") != "1", reason="set WOZMOD_ART_COMPOSE=1 (an art build)")
def test_a_partial_build_writes_the_entries_the_install_build_writes(tmp_path, built):
    # Bugs: a stage after the entry build changes an entry (the hires pass once cleaned the dark plates in place), so
    # the entries a partial build hands a test run (`run_check.py --entries-dir`) differ from the ones players get; or
    # an entry depends on the worker count (which thread drew it) or on the locale, time zone, hash seed or working
    # folder. The partial build runs on one worker in another environment; the install build on the installer's
    # count, in a worker's fixed one.
    game, donors = (Path(os.environ.get(name, "")) for name in ("WOZMOD_GAME", "WOZMOD_DONORS"))
    if not (game / "LINKDATA1.BIN").is_file() or not (donors / "wo2-x360/linkdata_ens.idx").is_file():
        pytest.skip("set WOZMOD_GAME and WOZMOD_DONORS (the installer's donors folder)")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    other = {**os.environ, "LC_ALL": "C", "LANG": "C", "TZ": "Pacific/Kiritimati", "PYTHONHASHSEED": "4242",
             "PYTHONUTF8": "0"}
    partial = subprocess.run([sys.executable, "-m", "wozmod.art.build", "--game", str(game),
                              "--wo1-x360-donor", str(donors / "wo1-x360/linkdata_ens"),
                              "--wo2-x360-donor", str(donors / "wo2-x360/linkdata_ens"), "--text-donors", str(donors),
                              "--entries", *map(str, PARTIAL), "--entries-dir", str(tmp_path / "partial"), "--jobs", "1"],
                             capture_output=True, text=True, encoding="utf-8", cwd=elsewhere, env=other)
    assert partial.returncode == 0, partial.stdout[-2000:] + partial.stderr[-4000:]
    install = built("art", tmp_path / "art") / "out/wozmod/entries"
    assert [n for n in PARTIAL if (tmp_path / f"partial/{n}.bin").read_bytes() != (install / f"{n}.bin").read_bytes()] == []


def test_every_spacing_table_key_is_a_word_its_face_draws() -> None:
    """Bug: the per-word spacing tables are keyed by the word's SHA-256, so a key whose word the recipe does not draw
    with that face (a reworded menu word, a word hashed with other casing) silently falls back to default spacing."""
    import ast

    requests = json.loads((build.REPO / "data/art/lettering.json").read_text(encoding="utf-8"))["requests"].values()
    for face, tables in (("labelvec", ("ROWS", "SETS")), ("mainvec", ("SETS",))):
        raster = "wozmod.fonts." + face.replace("vec", "raster")
        drawn = {request["text"]["text_sha256"] for request in requests if request.get("raster") == raster}
        source = ast.parse((build.REPO / "src/wozmod/fonts" / f"{face}.py").read_text(encoding="utf-8"))
        for node in source.body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in tables:
                keys = {key.value for key in node.value.keys}
                assert keys and keys <= drawn, (face, node.targets[0].id, keys - drawn)


def test_rows_stretched_repeats_the_one_row_and_moves_the_rest_down():
    # Bug: the repeat starts a row late or the rows below land one row off, so a stretched box shows a seam or loses
    # its edge line; or a band of rows is stretched past its ends (a ramp that overshoots shows a bright or dark
    # stripe). Oracle: rows numbered by their value, by hand.
    from wozmod.art.imaging import rows_stretched

    image = Image.new("L", (2, 12))
    image.putdata([v for y in range(12) for v in (10 * y, 10 * y)])
    rows = lambda out: [out.getpixel((0, y)) for y in range(12)]  # noqa: E731
    assert rows(rows_stretched(image, 3, 3, 2)) == [0, 10, 20, 30, 30, 30, 40, 50, 60, 70, 80, 90]
    out = rows(rows_stretched(image, 2, 5, 4))
    band = out[2:10]
    assert out[:2] == [0, 10] and out[10:] == [60, 70]
    assert band == sorted(band) and 20 <= band[0] <= 25 and 45 <= band[-1] <= 50
