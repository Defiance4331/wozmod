"""The first matching row wins in the game, even when a later one has better lettering."""
import os

import pytest

from wozmod.art.hires import read_hires_bank


@pytest.mark.skipif(os.environ.get("WOZMOD_ART_COMPOSE") != "1", reason="needs the installed art build")
def test_each_digit_strip_has_one_source(built, tmp_path):
    art = built("art", tmp_path) / "out/wozmod"
    rows = read_hires_bank((art / "hires.bin").read_bytes())
    for key in ((4060, 28), (4079, 52), (4079, 53), (4079, 78), (4080, 50),
                (4080, 51), (4080, 52), (4081, 6), (4085, 166)):
        assert sum((r.entry, r.item) == key for r in rows) == 1, key

    # Abilities draws 21x28 cells. A replacement should be closer to its original
    # than a one-pixel placement error along either axis, including the rim.
    from PIL import Image, ImageChops, ImageStat

    from wozmod.art.hires import HIRES_PACKINGS, hires_extent
    from wozmod.art.imaging import rgba
    from wozmod.formats.linkdata import parse_lzp2
    from wozmod.formats.textures import parse_texture_package

    package = parse_texture_package(parse_lzp2((art / "entries/4079.bin").read_bytes()).decoded)
    original = rgba(package.items[52].g1t.textures[0]).convert("RGBa")
    row = next(r for r in rows if (r.entry, r.item) == (4079, 52))
    x, y, _, _ = row.crop
    for (scale, levels), blocks in zip(HIRES_PACKINGS, row.blocks, strict=True):
        size = hires_extent(scale, row.w, row.h, row.band, row.per_col, levels, row.crop)
        packed = Image.frombytes("RGBA", size, blocks[0], "bcn", 3).convert("RGBa")
        for digit in range(10):
            left = digit * 21
            cell = original.crop((left, 0, left + 21, 28))
            box = (left - x, -y, left + 21 - x, 28 - y)
            actual = packed.crop(tuple(v * scale for v in box)).resize(cell.size, Image.Resampling.BOX)

            def error(image, reference=cell):
                return sum(ImageStat.Stat(ImageChops.difference(reference, image)).mean)

            assert error(actual) < min(error(ImageChops.offset(cell, *shift))
                                       for shift in [(1, 0), (0, 1)]), (scale, digit)


@pytest.mark.skipif(os.environ.get("WOZMOD_ART_COMPOSE") != "1", reason="needs the installed art build")
def test_menu_copies_share_coverage_and_selection_keeps_the_same_ink(built, tmp_path):
    import hashlib
    import struct

    from PIL import Image

    from wozmod.art.hires import HIRES_KEY_ENTRY, HIRES_PACKINGS, hires_extent
    from wozmod.formats.linkdata import parse_lzp2
    from wozmod.formats.textures import TextureCodecError, parse_texture_package

    art = built("art", tmp_path) / "out/wozmod"
    rows = {(r.entry, r.item): r for r in read_hires_bank((art / "hires.bin").read_bytes())}
    copies = {}
    for path in sorted((art / "entries").glob("*.bin")):
        entry = int(path.stem)
        if not 4060 <= entry <= 4102:
            continue
        data = path.read_bytes()
        try:
            package = parse_texture_package(parse_lzp2(data).decoded if data.startswith(b"LZP2") else data)
        except TextureCodecError:  # standalone textures
            continue
        for item, member in enumerate(package.items):
            if not member.g1t or len(member.g1t.textures) != 1:
                continue
            texture = member.g1t.textures[0]
            identity = texture.width, texture.height, texture.pixel_format, hashlib.sha256(texture.payload).digest()
            key = struct.unpack_from("<I", member.source, 4)[0]
            covered = (entry, item) in rows or (HIRES_KEY_ENTRY, key) in rows
            previous, other = copies.setdefault(identity, (covered, (entry, item)))
            assert previous == covered, (other, (entry, item))

    for packing, (scale, levels) in enumerate(HIRES_PACKINGS):
        masks = set()
        for entry, base in ((4077, 20), (4094, 6)):
            for item in range(base, base + 3):
                row = rows[entry, item]
                size = hires_extent(scale, row.w, row.h, row.band, row.per_col, levels, row.crop)
                image = Image.frombytes("RGBA", size, row.blocks[packing][0], "bcn", 3)
                masks.add((row.crop, image.getchannel("A").tobytes()))
        assert len(masks) == 1, scale


@pytest.mark.skipif(os.environ.get("WOZMOD_ART_COMPOSE") != "1", reason="needs the installed art build")
def test_field_report_words_reach_the_runtime_font(built, tmp_path):
    import struct

    data = (built("art", tmp_path) / "out/wozmod/glyphs.bin").read_bytes()
    start = 4 + struct.unpack_from("<I", data)[0]
    count = struct.unpack_from("<H", data, start + 24)[0]
    slots = {}
    for i in range(count):
        slot, _, n, _, _, offset = struct.unpack_from("<HhHHHI", data, start + 26 + 14 * i)
        slots[slot] = [struct.unpack_from("<hh", data, start + offset + j * 4) for j in range(n)]
    for row, letters in enumerate((10, 10, 9)):
        base = 128 + 16 * row
        word = set(range(base, base + letters))
        assert slots.keys() & set(range(base, base + 16)) == word
        # At 1080p a stem of 89 units rounded to four pixels among threes.
        # Equal design widths stay equal at every display scale.
        assert len({r - l for slot in word for l, r in slots[slot]}) == 1


def test_cleaning_a_shadow_preserves_portrait_detail_and_sky_transparency():
    from PIL import Image

    from wozmod.art.imaging import restore_banner_shadow

    donor = Image.new("RGBA", (512, 128), (70, 80, 90, 156))
    stock = Image.new("RGBA", donor.size, (70, 80, 90, 255))
    stock.putpixel((292, 82), (203, 56, 89, 255))
    donor.paste((5, 5, 5, 255), (288, 75, 304, 90))
    label = Image.new("RGBA", (336, 112))
    label.paste((20, 20, 20, 150), (288, 75, 304, 90))
    result = restore_banner_shadow(donor, stock, label, 2)
    assert result.getpixel((292, 82)) == (203, 56, 89, 156)
    assert result.crop((0, 0, 150, 112)).tobytes() == donor.crop((0, 0, 150, 112)).tobytes()


def test_shadow_crossing_a_silhouette_keeps_the_edge_and_nearby_detail():
    from PIL import Image, ImageChops, ImageDraw, ImageStat

    from wozmod.art.imaging import restore_banner_shadow

    # Both versions have lettering across the same diagonal. Keep a clean
    # copy to measure reconstruction on the two sides of the silhouette.
    clean = Image.new("RGBA", (336, 112), (255, 245, 201, 200))
    ImageDraw.Draw(clean).polygon([(0, 0), (150, 0), (262, 112), (0, 112)], fill=(42, 35, 30, 255))
    label = Image.new("RGBA", clean.size)
    label.paste((61, 41, 71, 128), (205, 73, 242, 89))
    donor = Image.alpha_composite(clean, label)
    stock = clean.copy()
    stock.paste("white", (180, 64, 258, 100))
    result = restore_banner_shadow(donor, stock, label, 2)

    assert result.crop((205, 68, 242, 73)).tobytes() == clean.crop((205, 68, 242, 73)).tobytes()

    def error(image):
        diff = ImageChops.difference(image, clean).crop((205, 73, 242, 89))
        return sum(ImageStat.Stat(diff).mean)

    # A one-texel displacement of the portrait is already visible.
    assert error(result) < error(ImageChops.offset(clean, 1, 0))
