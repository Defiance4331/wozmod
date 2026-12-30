"""Write and read hires.bin, the runtime's bank of hi-res lettering. Importing this module does not need Pillow."""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, BinaryIO

from wozmod import native
from wozmod.formats.textures import encode_dxt5
from wozmod.runtime.shared import DEFINES
from wozmod.workers import ordered_map

if TYPE_CHECKING:
    from PIL import Image

HIRES_SCALE = 3

HIRES_OVERLAY = DEFINES["HIRES_OVERLAY"]
HIRES_RIGHT_GROW = DEFINES["HIRES_RIGHT_GROW"]
HIRES_SCALE_MASK = DEFINES["HIRES_SCALE_MASK"]
HIRES_KEY_ENTRY = DEFINES["HIRES_KEY_ENTRY"]
HIRES_MAX, HIRES_SHEETS, HIRES_BANKS = DEFINES["HIRES_MAX"], DEFINES["HIRES_SHEETS"], DEFINES["HIRES_BANKS"]
HIRES_SCALE_MIN, HIRES_SCALE_MAX = DEFINES["HIRES_SCALE_MIN"], DEFINES["HIRES_SCALE_MAX"]
HIRES_LEVELS = DEFINES["HIRES_LEVELS"]
HIRES_SIDE_MIN_LOG2, HIRES_SIDE_MAX_LOG2 = DEFINES["HIRES_SIDE_MIN_LOG2"], DEFINES["HIRES_SIDE_MAX_LOG2"]
HIRES_BAND_MASK = 0xFFFF
UV_CAP = 4095  # 0x5DD950 packs a quad's UV as texel << 4 | 8 in 16 bits, so a texel has 12


HIRES_MAGIC = b"HRS4"
HIRES_PACKINGS = ((3, 2), (2, 1))
HIRES_ROW = struct.Struct("<9I")
HIRES_PLACE = struct.Struct("<2I")
HIRES_SHEET = struct.Struct(f"<I{2 * HIRES_LEVELS}I")
DXT_BLOCK_SIDE = 4
GUTTER = DXT_BLOCK_SIDE << (max(levels for _, levels in HIRES_PACKINGS) - 1)
SHEET_TEXELS = 2048 * 2048
SHEET_COST = 1 << 18
KEYED_GROUP = 3 << 16
_DEFLATE_LEVEL = 1


class HiresError(ValueError):
    """A hi-res row or bank the runtime cannot draw, or would refuse."""


@dataclass(frozen=True)
class HiresRow:
    """One stock texture's lettering in the bank: its size in stock texels (w, h; band rows of per_col to a column),
    and per packing its sheet image's DXT5 blocks, level by level (hires_blocks). overlay: the native plate is drawn
    first and the lettering over it. minimum: the narrowest the quad may be; with right_grow, width added on the
    right instead. crop: optional (x, y, w, h) ink sub-rect in stock texels when per_col == 0; (0, 0, 0, 0) means the
    whole (0, 0, w, h) image. Entry 0 is the sheet of option rows, which the runtime draws itself."""
    entry: int
    item: int
    w: int
    h: int
    band: int
    per_col: int
    blocks: list[list[bytes]]
    overlay: bool = False
    right_grow: bool = False
    minimum: int = 0
    crop: tuple[int, int, int, int] = (0, 0, 0, 0)


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise HiresError(reason)


def _within_limits(rows: int, packings, sheets) -> None:
    """Raise HiresError for each way the runtime refuses a bank whole: too many rows, packings or sheets, a packing's
    scale or levels out of bounds, or a sheet's side out of bounds. packings: (scale, levels); sheets: (log2 w,
    log2 h). Each sheet has its packing's levels, so the packing's bound covers the sheet's."""
    _require(rows <= HIRES_MAX and 0 < len(packings) <= HIRES_BANKS and len(sheets) <= HIRES_SHEETS,
             f"hi-res bank of {rows} rows, {len(packings)} packings and {len(sheets)} sheets: the runtime refuses the "
             f"whole bank past {HIRES_MAX} rows, {HIRES_BANKS} packings or {HIRES_SHEETS} sheets")
    for scale, levels in packings:
        _require(HIRES_SCALE_MIN <= scale <= HIRES_SCALE_MAX and 0 < levels <= HIRES_LEVELS,
                 f"hi-res packing at {scale}x with {levels} levels: the runtime refuses the whole bank outside "
                 f"{HIRES_SCALE_MIN}x to {HIRES_SCALE_MAX}x and 1 to {HIRES_LEVELS} levels")
    for w, h in sheets:
        _require(HIRES_SIDE_MIN_LOG2 <= min(w, h) and max(w, h) <= HIRES_SIDE_MAX_LOG2,
                 f"hi-res sheet of {1 << w}x{1 << h} texels: the runtime refuses the whole bank outside "
                 f"{1 << HIRES_SIDE_MIN_LOG2} to {1 << HIRES_SIDE_MAX_LOG2} texels a side")


def _validate_crop(w: int, h: int, per_col: int, crop: tuple[int, int, int, int]) -> tuple[int, int]:
    """Validate crop (cx, cy, cw, ch) in stock texels and return the active (width, height) to pack."""
    cx, cy, cw, ch = crop
    if cw == 0 and ch == 0:
        _require(cx == 0 and cy == 0, f"non-zero crop origin ({cx}, {cy}) with zero size")
        return w, h
    _require(not per_col, "cropped rows cannot also use banded per_col layout")
    _require(cx >= 0 and cy >= 0 and cw > 0 and ch > 0 and cx + cw <= w and cy + ch <= h,
             f"crop {(cx, cy, cw, ch)} leaves stock {w}x{h}")
    return cw, ch


def tight_crop(art: Image.Image, stock_w: int, stock_h: int, pad: int = 2) -> tuple[int, int, int, int]:
    """Tight ink crop (cx, cy, cw, ch) in stock texels for a HIRES_SCALE image, padded by `pad` stock texels.
    Returns (0, 0, 0, 0) if the whole texture is used or empty."""
    box = art.getbbox()
    if box is None:
        return (0, 0, 0, 0)
    cx0 = max(0, box[0] // HIRES_SCALE - pad)
    cy0 = max(0, box[1] // HIRES_SCALE - pad)
    cx1 = min(stock_w, -(-box[2] // HIRES_SCALE) + pad)
    cy1 = min(stock_h, -(-box[3] // HIRES_SCALE) + pad)
    cw, ch = cx1 - cx0, cy1 - cy0
    if cw <= 0 or ch <= 0 or (cx0 == 0 and cy0 == 0 and cw == stock_w and ch == stock_h):
        return (0, 0, 0, 0)
    return (cx0, cy0, cw, ch)


def hires_extent(scale: int, w: int, h: int, band: int, per_col: int, levels: int,
                 crop: tuple[int, int, int, int] = (0, 0, 0, 0)) -> tuple[int, int]:
    """A row's sheet image size in level-0 texels: band columns side by side (or cropped rect), rounded so that every
    level is whole DXT blocks and every image starts on a block of every level."""
    eff_w, eff_h = _validate_crop(w, h, per_col, crop)
    if per_col:
        _require(band and eff_h % band == 0, f"{eff_h} rows are not whole {band} bands")
        cols, col_h = -(-(eff_h // band) // per_col), per_col * band
    else:
        cols, col_h = 1, eff_h
    step = 4 << (levels - 1)
    return -(-cols * eff_w * scale // step) * step, -(-col_h * scale // step) * step


def hires_sheet(art: Image.Image, stock_w: int, band_h: int, per_col: int, scale: int, levels: int,
                crop: tuple[int, int, int, int] = (0, 0, 0, 0)) -> Image.Image:
    """A row's art laid out as its sheet image: bands in columns of per_col (or cropped sub-rect), at hires_extent."""
    from PIL import Image as pillow

    cx, cy, cw, ch = crop
    if cw and ch:
        canvas = pillow.new("RGBA", hires_extent(scale, stock_w, art.height // scale, band_h, per_col, levels, crop))
        sub = art.crop((cx * scale, cy * scale, (cx + cw) * scale, (cy + ch) * scale))
        canvas.paste(sub, (0, 0))
        return canvas
    bands = art.height // (band_h * scale)
    canvas = pillow.new("RGBA", hires_extent(scale, stock_w, art.height // scale, band_h, per_col, levels))
    per_col = per_col or bands
    for b in range(bands):
        row = art.crop((0, b * band_h * scale, art.width, (b + 1) * band_h * scale))
        canvas.paste(row, ((b // per_col) * stock_w * scale, (b % per_col) * band_h * scale))
    return canvas


def hires_levels(image: Image.Image, levels: int) -> list[bytes]:
    """The DXT5 blocks of each level of a sheet image, level 0 first. Each level is level 0 resized with Lanczos
    (Pillow weights colour by alpha, so no dark fringe): in the offline filtering model a box-halved level lost 3 to 5
    times more against the ideal at 1080 high than a Lanczos one."""
    from PIL import Image as pillow

    out = []
    for k in range(levels):
        level = image.resize((image.width >> k, image.height >> k), pillow.Resampling.LANCZOS) if k else image
        out.append(encode_dxt5(level.tobytes(), *level.size))
    return out


def hires_blocks(art: Image.Image, stock_w: int, band_h: int, per_col: int,
                 crop: tuple[int, int, int, int] = (0, 0, 0, 0)) -> list[list[bytes]]:
    """A row's blocks in every packing, level by level, from its art drawn at HIRES_SCALE (stock size times it)."""
    from PIL import Image as pillow

    cx, cy, cw, ch = crop
    out = []
    for scale, levels in HIRES_PACKINGS:
        if cw and ch:
            src = art.crop((cx * HIRES_SCALE, cy * HIRES_SCALE, (cx + cw) * HIRES_SCALE, (cy + ch) * HIRES_SCALE))
            scaled = src if scale == HIRES_SCALE else src.resize((cw * scale, ch * scale), pillow.Resampling.LANCZOS)
            canvas = pillow.new("RGBA", hires_extent(scale, stock_w, art.height // HIRES_SCALE, band_h, per_col,
                                                     levels, crop))
            canvas.paste(scaled, (0, 0))
            out.append(hires_levels(canvas, levels))
        else:
            size = (art.width * scale // HIRES_SCALE, art.height * scale // HIRES_SCALE)
            scaled = art if scale == HIRES_SCALE else art.resize(size, pillow.Resampling.LANCZOS)
            out.append(hires_levels(hires_sheet(scaled, stock_w, band_h, per_col, scale, levels), levels))
    return out


def _deflate_raw(raw: bytes | bytearray) -> bytes:
    """Raw RFC 1951 deflate if it shrinks `raw`, else `raw` unchanged."""
    comp = zlib.compressobj(level=_DEFLATE_LEVEL, wbits=-15)
    compressed = comp.compress(raw) + comp.flush()
    return compressed if len(compressed) < len(raw) else bytes(raw)


def _inflate_raw(stored: bytes, raw_size: int) -> bytes:
    if len(stored) == raw_size:
        return stored
    try:
        out = zlib.decompress(stored, wbits=-15)
    except zlib.error as err:
        raise HiresError(f"corrupt compressed hi-res sheet: {err}") from err
    _require(len(out) == raw_size, f"inflated hi-res sheet is {len(out)} bytes, not {raw_size}")
    return out


def _fit(sky: list[list[int]], w: int, h: int, wide: int, high: int) -> tuple[int, int, int] | None:
    """The lowest, then leftmost, place on a skyline (segments x, top y, width) for a w x h image and its gutter, in a
    wide x high sheet."""
    best = None
    for i, (x, _, _) in enumerate(sky):
        if x + w > min(wide, UV_CAP):
            break
        y, j, reach = 0, i, x
        while reach < x + w + GUTTER and j < len(sky):
            y, reach, j = max(y, sky[j][1]), sky[j][0] + sky[j][2], j + 1
        if reach >= x + w + GUTTER and y + h <= min(high, UV_CAP) and (best is None or (y, x) < best[:2]):
            best = (y, x, i)
    return best


def _power(n: int) -> int:
    return 1 << max(n - 1, 0).bit_length()


def _groups(rows: list[HiresRow]) -> list[int]:
    """Each row's group: the rows whose stock textures the game holds at the same time. The game loads the textures of
    one archive entry together. Each keyed texture comes and goes by itself, so keyed rows go in file order into small
    groups of one stock width, KEYED_GROUP stock texels each."""
    groups, keyed, width, texels = [], 0, 0, 0
    for row in rows:
        if row.entry != HIRES_KEY_ENTRY:
            groups.append(row.entry)
            continue
        w, h = _validate_crop(row.w, row.h, row.per_col, row.crop)
        if row.w != width or texels + w * h > KEYED_GROUP:
            keyed, width, texels = keyed + 1, row.w, 0
        texels += w * h
        groups.append(-keyed)
    return groups


def _pack_group(sizes: list[tuple[int, int]]) -> tuple[list[tuple[int, int, int]], list[tuple[int, int]]]:
    """_pack in the sheet size that takes the fewest texels, counting SHEET_COST for each sheet, of the sizes up to
    SHEET_TEXELS (or up to what the largest image needs). The runtime holds a whole sheet while the game holds one
    stock texture in it."""
    wide, high = _power(max(w for w, _ in sizes)), _power(max(h for _, h in sizes))
    sides = [1 << n for n in range(HIRES_SIDE_MIN_LOG2, HIRES_SIDE_MAX_LOG2 + 1)]
    tries = [_pack(sizes, w, h) for w in sides for h in sides
             if w >= wide and h >= high and w * h <= max(SHEET_TEXELS, wide * high)] or [_pack(sizes, wide, high)]
    return min(tries, key=lambda t: sum(_power(w) * _power(h) + SHEET_COST for w, h in t[1]))


def _pack(sizes: list[tuple[int, int]], wide: int, high: int
          ) -> tuple[list[tuple[int, int, int]], list[tuple[int, int]]]:
    """Skyline packing, tallest first, into the first wide x high sheet with room: each image's sheet and origin, and
    each sheet's used width and height. Far edges stay within the UV cap, so the last texel row and column of a 4096
    sheet stay empty."""
    order = sorted(range(len(sizes)), key=lambda i: (-sizes[i][1], -sizes[i][0], i))
    places: list = [None] * len(sizes)
    skies: list[list[list[int]]] = []
    used: list[list[int]] = []
    for i in order:
        w, h = sizes[i]
        for sheet, sky in enumerate(skies):
            spot = _fit(sky, w, h, wide, high)
            if spot:
                break
        else:
            skies.append([[0, 0, wide + GUTTER]])
            used.append([0, 0])
            sheet, sky = len(skies) - 1, skies[-1]
            spot = _fit(sky, w, h, wide, high)
        y, x, at = spot
        places[i] = (sheet, x, y)
        used[sheet] = [max(used[sheet][0], x + w), max(used[sheet][1], y + h)]
        right = x + w + GUTTER
        rest = [[max(sx, right), sy, sx + sw - max(sx, right)] for sx, sy, sw in sky[at:] if sx + sw > right]
        sky[at:] = [[x, y + h + GUTTER, w + GUTTER]] + rest
    return places, [(u[0], u[1]) for u in used]


def _deflate_level(job: tuple[int, int, list[tuple[bytes, int, int, int, int]]]) -> bytes:
    w, h, images = job
    return _deflate_raw(_sheet_level(w, h, images))


def hires_bank(rows: list[HiresRow], out: BinaryIO, jobs: int = 1) -> None:
    """Write the bank file of rows, in their order, to out. Raises HiresError, before it writes anything, for a row
    whose blocks are not its image at every level of every packing or whose image passes the UV cap, for rows of one
    texture that overlap (the runtime draws only the first), and for a bank past the runtime's limits. The runtime's
    hires_bank_read reads the same layout. Sheets are encoded and compressed with bounded in-flight levels so peak
    memory stays small."""
    _within_limits(len(rows), HIRES_PACKINGS, [])
    fields = []
    regions = {}
    for row in rows:
        _validate_crop(row.w, row.h, row.per_col, row.crop)
        cx, cy, cw, ch = row.crop
        key = row.entry, row.item
        box = (cx, cy, cx + (cw or row.w), cy + (ch or row.h))
        prior = regions.setdefault(key, [])
        for left, top, right, bottom in prior:
            _require(cx >= right or cy >= bottom or box[2] <= left or box[3] <= top,
                     f"overlapping lettering for {row.entry}.{row.item}: {box} and {(left, top, right, bottom)}")
        prior.append(box)
        scale = HIRES_SCALE | HIRES_OVERLAY * row.overlay | HIRES_RIGHT_GROW * row.right_grow
        fields.append(HIRES_ROW.pack(row.entry, row.item, scale, row.w, row.h, row.band | row.minimum << 16,
                                     row.per_col, cx | cy << 16, cw | ch << 16))
    places, dims, laid, groups = [], [], [], _groups(rows)
    for bank, (scale, levels) in enumerate(HIRES_PACKINGS):
        unique_sizes: list[tuple[int, int]] = []
        unique_rows: list[HiresRow] = []
        row_to_unique: list[int] = []
        seen: dict[tuple[int, tuple[int, int], bytes], int] = {}
        members: dict[int, list[int]] = {}
        for row, group in zip(rows, groups, strict=True):
            name = f"hi-res {row.entry}.{row.item} at {scale}x"
            size = hires_extent(scale, row.w, row.h, row.band, row.per_col, levels, row.crop)
            _require(size[0] <= UV_CAP and size[1] <= UV_CAP,
                     f"{name}: {size[0]}x{size[1]} texels pass the UV cap {UV_CAP}")
            want = [(size[0] >> k) * (size[1] >> k) for k in range(levels)]
            got = [len(b) for b in row.blocks[bank]]
            _require(got == want, f"{name}: levels of {got} bytes, not {want}")
            digest = native.sha256_digest(b"".join(row.blocks[bank]))
            dedup_key = (group, size, digest)
            uid = seen.get(dedup_key)
            if uid is None:
                uid = len(unique_sizes)
                seen[dedup_key] = uid
                unique_sizes.append(size)
                unique_rows.append(row)
                members.setdefault(group, []).append(uid)
            row_to_unique.append(uid)
        first = len(dims)
        spots: list = [None] * len(unique_sizes)
        used: list[tuple[int, int]] = []
        for uids in members.values():
            at, sheets = _pack_group([unique_sizes[uid] for uid in uids])
            for uid, (sheet, x, y) in zip(uids, at, strict=True):
                spots[uid] = (len(used) + sheet, x, y)
            used += sheets
        dims += [(*(_power(n) for n in u), levels) for u in used]
        laid += [(bank, []) for _ in used]
        for (sheet, x, y), size, row in zip(spots, unique_sizes, unique_rows, strict=True):
            laid[first + sheet][1].append((row, size, x, y))
        for uid in row_to_unique:
            sheet, x, y = spots[uid]
            places.append(HIRES_PLACE.pack(first + sheet, x | y << 16))
    _within_limits(len(rows), HIRES_PACKINGS, [(w.bit_length() - 1, h.bit_length() - 1) for w, h, _ in dims])
    prefix = (HIRES_MAGIC + struct.pack("<3I", len(rows), len(HIRES_PACKINGS), len(dims)) + b"".join(fields)
              + b"".join(struct.pack("<I", scale | levels << 8) for scale, levels in HIRES_PACKINGS) + b"".join(places))
    sheet_table_at = len(prefix)
    base = -(-(sheet_table_at + HIRES_SHEET.size * len(dims)) // 16) * 16
    pad_len = base - (sheet_table_at + HIRES_SHEET.size * len(dims))

    def level_jobs():
        for (w, h, levels), (bank, images) in zip(dims, laid, strict=True):
            for k in range(levels):
                yield (w >> k, h >> k, [(row.blocks[bank][k], size[0] >> k, size[1] >> k, x >> k, y >> k)
                                        for row, size, x, y in images])

    workers = min(max(jobs, 1), 8)
    compressed = (ordered_map(_deflate_level, level_jobs(), workers) if workers > 1
                  else (_deflate_level(job) for job in level_jobs()))

    seekable = hasattr(out, "seekable") and out.seekable()
    if seekable:
        start_pos = out.tell()
        out.write(prefix + bytes(HIRES_SHEET.size * len(dims) + pad_len))
        at = base
        sheet_entries = []
        for w, h, levels in dims:
            shape = (w.bit_length() - 1) | (h.bit_length() - 1) << 8 | levels << 16
            spans = [0] * (2 * HIRES_LEVELS)
            for k in range(levels):
                payload = next(compressed)
                spans[2 * k] = at
                spans[2 * k + 1] = len(payload)
                out.write(payload)
                at += len(payload)
            sheet_entries.append(HIRES_SHEET.pack(shape, *spans))
        end_pos = out.tell()
        out.seek(start_pos + sheet_table_at)
        out.write(b"".join(sheet_entries))
        out.seek(end_pos)
    else:
        at = base
        sheet_entries = []
        payloads: list[bytes] = []
        for w, h, levels in dims:
            shape = (w.bit_length() - 1) | (h.bit_length() - 1) << 8 | levels << 16
            spans = [0] * (2 * HIRES_LEVELS)
            for k in range(levels):
                payload = next(compressed)
                spans[2 * k] = at
                spans[2 * k + 1] = len(payload)
                payloads.append(payload)
                at += len(payload)
            sheet_entries.append(HIRES_SHEET.pack(shape, *spans))
        out.write(prefix + b"".join(sheet_entries) + bytes(pad_len))
        for payload in payloads:
            out.write(payload)


def _sheet_level(w: int, h: int, images: list[tuple[bytes, int, int, int, int]]) -> bytearray:
    """A w x h sheet level's DXT5 blocks, transparent but for images: (blocks, w, h, x, y) each, in texels."""
    level, pitch = bytearray(w * h), w * 4
    for blocks, image_w, image_h, x, y in images:
        start, row_pitch = y // 4 * pitch + x * 4, image_w * 4
        for by in range(image_h // 4):
            level[start + by * pitch:start + by * pitch + row_pitch] = blocks[by * row_pitch:(by + 1) * row_pitch]
    return level


def read_hires_bank(blob: bytes) -> list[HiresRow]:
    """The rows of a bank file, each with its blocks read back from its sheets: the rows hires_bank wrote it from.
    Raises HiresError where the runtime refuses the bank or a row: past its limits, a row drawn at another scale, an
    image outside its sheet or past the UV cap, or a sheet that two packings share."""
    _require(blob[:4] == HIRES_MAGIC, f"not a hi-res bank: magic {blob[:4]!r}")
    count, banks, sheets = struct.unpack_from("<3I", blob, 4)
    _require(count <= HIRES_MAX and banks <= HIRES_BANKS and sheets <= HIRES_SHEETS,
             f"hi-res bank of {count} rows, {banks} packings and {sheets} sheets is past the runtime's limits")
    at = 16 + HIRES_ROW.size * count
    packings = [(v & 0xFF, v >> 8) for v in struct.unpack_from(f"<{banks}I", blob, at)]
    at += 4 * banks
    places = [[HIRES_PLACE.unpack_from(blob, at + HIRES_PLACE.size * (b * count + i)) for i in range(count)]
              for b in range(banks)]
    at += HIRES_PLACE.size * banks * count
    table = [HIRES_SHEET.unpack_from(blob, at + HIRES_SHEET.size * s) for s in range(sheets)]
    _within_limits(count, packings, [(row[0] & 0xFF, row[0] >> 8 & 0xFF) for row in table])

    inflated: dict[tuple[int, int], bytes] = {}
    for s, rec in enumerate(table):
        shape = rec[0]
        sw, sh, slevels = 1 << (shape & 0xFF), 1 << (shape >> 8 & 0xFF), shape >> 16
        for k in range(slevels):
            off, sz = rec[1 + 2 * k], rec[2 + 2 * k]
            raw_size = (sw >> k) * (sh >> k)
            _require(off + sz <= len(blob) and sz <= raw_size,
                     f"hi-res sheet {s} level {k} span ({off}, {sz}) invalid")
            inflated[(s, k)] = _inflate_raw(blob[off:off + sz], raw_size)

    owner: dict[int, int] = {}
    rows = []
    for i in range(count):
        entry, item, scale, w, h, band, per_col, crop_xy, crop_wh = HIRES_ROW.unpack_from(blob, 16 + HIRES_ROW.size * i)
        crop = (crop_xy & 0xFFFF, crop_xy >> 16, crop_wh & 0xFFFF, crop_wh >> 16)
        name = f"hi-res {entry}.{item}"
        _require(scale & HIRES_SCALE_MASK == HIRES_SCALE,
                 f"{name}: drawn at {scale & HIRES_SCALE_MASK}x, not {HIRES_SCALE}x")
        _validate_crop(w, h, per_col, crop)
        blocks = []
        for bank, (bank_scale, levels) in enumerate(packings):
            sheet, origin = places[bank][i]
            _require(sheet < sheets and owner.setdefault(sheet, bank) == bank,
                     f"{name} at {bank_scale}x: sheet {sheet} is not one of this packing's")
            shape = table[sheet][0]
            sheet_w, sheet_h, sheet_levels = 1 << (shape & 0xFF), 1 << (shape >> 8 & 0xFF), shape >> 16
            x, y = origin & 0xFFFF, origin >> 16
            w_k, h_k = hires_extent(bank_scale, w, h, band & HIRES_BAND_MASK, per_col, levels, crop)
            _require(x + w_k <= min(sheet_w, UV_CAP) and y + h_k <= min(sheet_h, UV_CAP) and sheet_levels >= levels,
                     f"{name} at {bank_scale}x: {w_k}x{h_k} texels at {x},{y} leave sheet {sheet}")
            row_levels = []
            for k in range(levels):
                lvl_data = inflated[(sheet, k)]
                pitch, width = (sheet_w >> k) * 4, (w_k >> k) * 4
                start = (y >> k) // 4 * pitch + (x >> k) * 4
                row_levels.append(b"".join(lvl_data[start + r * pitch:start + r * pitch + width]
                                           for r in range((h_k >> k) // 4)))
            blocks.append(row_levels)
        rows.append(HiresRow(entry, item, w, h, band & HIRES_BAND_MASK, per_col, blocks,
                             overlay=bool(scale & HIRES_OVERLAY), right_grow=bool(scale & HIRES_RIGHT_GROW),
                             minimum=band >> 16, crop=crop))
    return rows
