from __future__ import annotations

import io
import struct
from dataclasses import replace

import pytest
from PIL import Image

from wozmod.art import hires
from wozmod.art.hires import HIRES_PACKINGS, HiresError, HiresRow, hires_bank, read_hires_bank


def bank(rows: list[HiresRow]) -> bytes:
    """The bank file hires_bank writes for rows."""
    out = io.BytesIO()
    hires_bank(rows, out)
    return out.getvalue()


def blank_row(entry: int, w: int = 8, h: int = 8, band: int = 8) -> HiresRow:
    """A row of transparent blocks, the size its image takes in every packing hires has now."""
    blocks = []
    for scale, levels in hires.HIRES_PACKINGS:
        ew, eh = hires.hires_extent(scale, w, h, band, 0, levels) if levels else (0, 0)
        blocks.append([bytes((ew >> k) * (eh >> k)) for k in range(levels)])
    return HiresRow(entry, 0, w, h, band, 0, blocks)


def test_hires_sheet_does_not_swap_band_rows_and_columns():
    from wozmod.art.hires import hires_sheet

    art = Image.new("RGBA", (8, 128))
    for b in range(8):
        art.paste((b + 1, 0, 0, 255), (0, b * 16, 8, b * 16 + 16))
    sheet = hires_sheet(art, 4, 8, 2, 2, 2)
    assert sheet.size == (32, 32)
    assert [sheet.getpixel(((b // 2) * 8, (b % 2) * 16))[0] for b in range(8)] == list(range(1, 9))
    assert sheet.getpixel((16, 31)) == (6, 0, 0, 255)


def test_packed_bank_reads_back_every_rows_fields_flags_and_blocks():
    """Bug: a flag or the minimum lands on the wrong bit, or a row's blocks are spliced at the wrong origin, level or
    packing's sheet, so the runtime draws another row's lettering or none."""
    import random

    rng = random.Random(7)
    shapes = [(1000, 32, 32, 0), (1000, 32, 32, 0), (300, 64, 64, 0), (1000, 1000, 56, 0), (1000, 1000, 56, 0),
              (128, 32, 32, 0), (256, 672, 42, 0), (512, 1596, 42, 19)]
    rows = []
    for n, (w, h, band, per_col) in enumerate(shapes):
        blocks = []
        for scale, levels in HIRES_PACKINGS:
            ew, eh = hires.hires_extent(scale, w, h, band, per_col, levels)
            blocks.append([rng.randbytes((ew >> k) * (eh >> k)) for k in range(levels)])
        rows.append(HiresRow(4000 + n, n, w, h, band, per_col, blocks, overlay=n == 2, right_grow=n == 5,
                             minimum=n * 1000))
    blob = bank(rows)
    assert struct.unpack_from("<I", blob, 12)[0] > len(HIRES_PACKINGS)
    back = read_hires_bank(blob)
    assert len(back) == len(rows)
    failures = [(row.entry, field) for row, got in zip(rows, back, strict=True) for field in row.__dataclass_fields__
                if getattr(row, field) != getattr(got, field)]
    assert not failures, failures


def test_bank_is_written_a_sheet_at_a_time_not_built_whole_beside_the_blocks():
    """Bug: the bank is assembled in memory (its sheets, then their join, then a copy of that) beside the rows'
    blocks, so writing the release's 240 MB hires.bin holds several times that and sets the art step's peak."""
    import tracemalloc

    class Sink(io.RawIOBase):
        size = 0

        def write(self, data) -> int:
            self.size += len(data)
            return len(data)

    rows = [blank_row(n, 680, 680, 680) for n in range(8)]
    given = sum(len(level) for row in rows for packing in row.blocks for level in packing)
    sink = Sink()
    tracemalloc.start()
    try:
        hires_bank(rows, sink)
        held = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert 0 < sink.size < given
    assert held < given / 2, (held, given)


def test_parallel_hires_bank_matches_single_worker_bytes():
    """Bug: parallel sheet-level deflation writes levels out of order, miscomputes table offsets, or diverges
    between seekable and non-seekable streams."""
    import random

    class NonSeekable(io.RawIOBase):
        def __init__(self):
            self.chunks = []

        def write(self, data) -> int:
            self.chunks.append(bytes(data))
            return len(data)

    rng = random.Random(20261230)
    rows = []
    for n, (w, h, band) in enumerate(((128, 64, 32), (256, 128, 64), (64, 64, 64), (320, 64, 32))):
        blocks = []
        for scale, levels in HIRES_PACKINGS:
            ew, eh = hires.hires_extent(scale, w, h, band, 0, levels)
            blocks.append([rng.randbytes((ew >> k) * (eh >> k)) for k in range(levels)])
        rows.append(HiresRow(4060 + n, n, w, h, band, 0, blocks))
    serial = bank(rows)
    out = io.BytesIO()
    hires_bank(rows, out, jobs=4)
    assert out.getvalue() == serial
    sink = NonSeekable()
    hires_bank(rows, sink, jobs=4)
    assert b"".join(sink.chunks) == serial


def test_bank_takes_the_blocks_of_a_row_whose_height_is_not_whole_bands():
    """Bug: the sheet image sized from the whole bands (245 of 256 rows) while the bank expects all 256, so the build
    stops on a stock texture like 4079.43."""
    from wozmod.art.hires import HIRES_SCALE, hires_blocks

    art = Image.new("RGBA", (16 * HIRES_SCALE, 256 * HIRES_SCALE), (200, 200, 200, 255))
    row = HiresRow(1, 2, 16, 256, 35, 0, hires_blocks(art, 16, 35, 0))
    assert read_hires_bank(bank([row])) == [row]


def test_packed_bank_refuses_levels_of_the_wrong_size_and_rows_past_the_uv_cap():
    """Blocks of another size would be spliced over a neighbour; a row past 4095 texels cannot be addressed."""
    with pytest.raises(HiresError, match="levels of"):
        bank([HiresRow(13, 5, 8, 8, 8, 0, [[bytes(24 * 24), bytes(16 * 16)], [bytes(16 * 16)]])])
    with pytest.raises(HiresError, match="levels of"):
        bank([HiresRow(13, 5, 8, 8, 8, 0, [[bytes(24 * 24), bytes(12 * 12)], [bytes(24 * 24)]])])
    with pytest.raises(HiresError, match="UV cap"):
        bank([HiresRow(13, 5, 1366, 8, 8, 0, [[bytes(4104 * 24), bytes(2052 * 12)], [bytes(2736 * 16)]])])


def test_bank_writer_refuses_each_bank_the_runtime_refuses_whole_and_takes_one_at_each_bound(monkeypatch):
    """Bug: the build writes a bank the runtime refuses whole (too many rows, packings or sheets; a packing's scale or
    levels, or a sheet's side, out of bounds), so players silently get no hi-res lettering at all; or a check is off
    by one and stops a build the runtime would take."""
    two = lambda: [blank_row(1), blank_row(2)]
    cases = [
        ("rows at HIRES_MAX", {"HIRES_MAX": 2}, two, False),
        ("rows past HIRES_MAX", {"HIRES_MAX": 1}, two, True),
        ("packings at HIRES_BANKS", {"HIRES_BANKS": 2}, two, False),
        ("packings past HIRES_BANKS", {"HIRES_BANKS": 1}, two, True),
        ("no packing", {"HIRES_PACKINGS": ()}, two, True),
        ("sheets at HIRES_SHEETS", {"HIRES_SHEETS": 2 * len(hires.HIRES_PACKINGS)}, two, False),
        ("sheets past HIRES_SHEETS", {"HIRES_SHEETS": 2 * len(hires.HIRES_PACKINGS) - 1}, two, True),
        ("scales at their bounds", {"HIRES_PACKINGS": ((hires.HIRES_SCALE_MIN, 1), (hires.HIRES_SCALE_MAX, 1))},
         two, False),
        ("scale under HIRES_SCALE_MIN", {"HIRES_PACKINGS": ((hires.HIRES_SCALE_MIN - 1, 1),)}, two, True),
        ("scale over HIRES_SCALE_MAX", {"HIRES_PACKINGS": ((hires.HIRES_SCALE_MAX + 1, 1),)}, two, True),
        ("levels at HIRES_LEVELS", {"HIRES_PACKINGS": ((3, hires.HIRES_LEVELS),)}, two, False),
        ("levels over HIRES_LEVELS", {"HIRES_PACKINGS": ((3, hires.HIRES_LEVELS + 1),)}, two, True),
        ("no levels", {"HIRES_PACKINGS": ((3, 0),)}, two, True),
        ("sheet side at its minimum", {}, lambda: [blank_row(1, 3, 3, 3)], False),
        ("sheet side under its minimum", {}, lambda: [blank_row(1, 1, 1, 1)], True),
        ("sheet side at its maximum", {}, lambda: [blank_row(1, 1360)], False),
        ("sheet side over its maximum", {"UV_CAP": 8191}, lambda: [blank_row(1, 1366)], True),
    ]
    failures = []
    for condition, values, rows, refused in cases:
        with monkeypatch.context() as patch:
            for name, value in values.items():
                patch.setattr(hires, name, value)
            try:
                bank(rows())
                got = "written"
            except HiresError:
                got = "refused"
            except Exception as error:
                got = repr(error)
        if got != ("refused" if refused else "written"):
            failures.append((condition, got))
    assert not failures, failures


def test_a_sheet_holds_the_images_of_one_archive_entry_only():
    """Bug: the images of two menus share a sheet, even through their identical pixels, so the runtime keeps a closed
    menu's sheets for the rest of the battle and the game runs out of memory."""
    entries = [4060, 4079, hires.HIRES_KEY_ENTRY]
    rows = [replace(blank_row(entry, w), item=w) for entry in entries for w in (8, 16)]
    blob = bank(rows)
    places = 16 + len(rows) * hires.HIRES_ROW.size + 4 * len(hires.HIRES_PACKINGS)
    owners: dict[int, set[int]] = {}
    for k in range(len(rows) * len(hires.HIRES_PACKINGS)):
        sheet, _ = hires.HIRES_PLACE.unpack_from(blob, places + k * hires.HIRES_PLACE.size)
        owners.setdefault(sheet, set()).add(rows[k % len(rows)].entry)
    assert all(len(held) == 1 for held in owners.values()), owners


def test_cropped_row_round_trips_and_refuses_out_of_bounds_or_banded_crop():
    """Bug: crop origin or dimensions are swapped, dropped, or accepted with banded per_col layout, causing hires_quad
    to sample outside the sheet or shift lettering off its quad."""
    from wozmod.art.hires import HIRES_SCALE, hires_blocks, tight_crop

    art = Image.new("RGBA", (64 * HIRES_SCALE, 32 * HIRES_SCALE), (0, 0, 0, 0))
    art.paste((220, 180, 90, 255), (12 * HIRES_SCALE, 6 * HIRES_SCALE, 40 * HIRES_SCALE, 22 * HIRES_SCALE))
    crop = tight_crop(art, 64, 32, pad=2)
    assert crop == (10, 4, 32, 20)
    row = HiresRow(4060, 18, 64, 32, 32, 0, hires_blocks(art, 64, 32, 0, crop=crop), overlay=True, crop=crop)
    blob = bank([row])
    back = read_hires_bank(blob)
    assert back == [row]
    assert len(blob) < 64 * 32 * 15

    tall = HiresRow(4069, 25, 1024, 4096, 42, 0, row.blocks, crop=(10, 4000, 32, 20))
    assert read_hires_bank(bank([tall])) == [tall]

    with pytest.raises(HiresError, match="leaves stock"):
        bank([HiresRow(4060, 18, 64, 32, 32, 0, row.blocks, crop=(40, 0, 30, 16))])
    with pytest.raises(HiresError, match="banded per_col"):
        bank([HiresRow(4060, 18, 64, 32, 16, 2, row.blocks, crop=crop)])


def test_identical_blocks_deduplicate_to_shared_sheet_origin():
    """Bug: aliased textures (e.g. stage/treasure strips shared across entries) allocate duplicate atlas slots instead of
    sharing one sheet origin, inflating VRAM and HRS4 size."""
    import struct
    from wozmod.art.hires import hires_blocks

    art = Image.new("RGBA", (32 * 3, 16 * 3), (180, 140, 40, 255))
    blocks = hires_blocks(art, 32, 16, 0)
    rows = [
        HiresRow(4074, 13, 32, 16, 16, 0, blocks),
        HiresRow(4077, 30, 32, 16, 16, 0, blocks),
        HiresRow(4085, 17, 32, 16, 16, 0, blocks),
    ]
    blob = bank(rows)
    assert read_hires_bank(blob) == rows
    origins = {struct.unpack_from("<9I", blob, 16 + i * 36)[5:7] for i in range(3)}
    assert len(origins) == 1, f"expected shared origin, got {origins}"


def test_hires_key_entry_roundtrips_high_bit_32bit_g1t_keys():
    """Bug: a signed or 16-bit pack format truncates G1T +4 keys with bit 31 set, breaking runtime matching for
    dynamic stage cards, battle callouts, and officer banners."""
    from wozmod.art.hires import HIRES_KEY_ENTRY, hires_blocks

    art = Image.new("RGBA", (32 * 3, 16 * 3), (40, 120, 220, 255))
    blocks = hires_blocks(art, 32, 16, 0)
    rows = [
        HiresRow(HIRES_KEY_ENTRY, 0xDEADBEEF, 32, 16, 16, 0, blocks, overlay=True),
        HiresRow(HIRES_KEY_ENTRY, 0x80000001, 32, 16, 16, 0, blocks, overlay=False),
    ]
    assert read_hires_bank(bank(rows)) == rows


def test_served_entry_and_key_reads_embedded_g1t_at_offset(tmp_path):
    """Bug: lone entries with a G1T embedded at a nonzero g1t_at offset (such as 4665) fail package parsing or read
    the wrong 32-bit key from byte +4 of the outer file instead of the embedded G1T header."""
    import struct
    from wozmod.art.hires_extra import _served_entry_and_key
    from wozmod.formats.textures import G1T_HEADER, G1T_TEXTURE_HEADER, PIXEL_FORMAT_BGRA8

    key = 0xCAFEBABE
    table_off = G1T_HEADER.size + 4
    tex_hdr = G1T_TEXTURE_HEADER.pack(1 << 4, PIXEL_FORMAT_BGRA8, 0x22, 0)
    pixels = bytes([10, 20, 30, 255] * 16)
    body = struct.pack("<I", 4) + tex_hdr + pixels
    g1t_size = table_off + len(body)
    g1t = G1T_HEADER.pack(b"GT1G", struct.pack("<I", key), g1t_size, table_off, 1, 0, 0, 0) + b"\0\0\0\0" + body
    offset = 64
    (tmp_path / "4665.bin").write_bytes(b"\x55" * offset + g1t)

    found = _served_entry_and_key({}, tmp_path, 4665, 0, g1t_at=offset)
    assert found is not None
    image, found_key = found
    assert image.size == (4, 4)
    assert found_key == key
    assert _served_entry_and_key({}, tmp_path, 4665, 0, g1t_at=offset + g1t_size + 8) is None


def test_a_later_replacement_cannot_hide_behind_an_earlier_crop():
    from dataclasses import replace

    row = blank_row(4079)
    left = replace(row, w=16, crop=(0, 0, 8, 8))
    right = replace(left, crop=(8, 0, 8, 8))
    assert read_hires_bank(bank([left, right])) == [left, right]
    for other in (row, replace(right, crop=(7, 0, 8, 8))):
        with pytest.raises(HiresError, match="overlapping lettering"):
            bank([left, other])
