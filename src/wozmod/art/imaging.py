"""Pixel helpers the art build composes textures with: RGBA conversion, placing, keying, masks, tints and glows."""
from __future__ import annotations

import math
from struct import unpack_from
from typing import Iterable

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from wozmod import native


def rgba(texture) -> Image.Image:
    return Image.frombytes("RGBA", (texture.width, texture.height), texture.decode_rgba())

def ink(image: Image.Image):

    return image.getchannel("A").point(lambda v: 255 if v > 16 else 0).getbbox()

def placed(canvas: Image.Image, image: Image.Image, x: int, y: int) -> Image.Image:

    if image.width > canvas.width or image.height > canvas.height:
        raise ValueError(f"{image.width}x{image.height} art does not fit a {canvas.width}x{canvas.height} texture")
    canvas.alpha_composite(image, (min(max(0, x), canvas.width - image.width), min(max(0, y), canvas.height - image.height)))
    return canvas

def fitted(source: Image.Image, width: int, height: int, box, left: bool = False, shrink: bool = False) -> Image.Image:

    x0, y0, x1, y1 = box
    if shrink:
        scale = min(1.0, (x1 - x0) / source.width, (y1 - y0) / source.height)
        source = source.resize((max(1, round(source.width * scale)), max(1, round(source.height * scale))), Image.LANCZOS)
    return placed(Image.new("RGBA", (width, height)), source,
                  x0 if left else x0 + (x1 - x0 - source.width) // 2, y0 + (y1 - y0 - source.height) // 2)

def restriped(image: Image.Image, box, column: int) -> Image.Image:

    x0, y0, x1, y1 = box
    out = image.copy()
    out.paste(image.crop((column, y0, column + 1, y1)).resize((x1 - x0, y1 - y0)), (x0, y0))
    return out

def rows_stretched(image: Image.Image, first: int, last: int, extra: int) -> Image.Image:
    """image taller by extra rows: rows first to last resampled into extra more rows (one row: repeated), the rows
    below them moved down (the canvas keeps its size; rows pushed past its bottom are dropped)."""
    out = Image.new(image.mode, image.size)
    out.paste(image.crop((0, 0, image.width, first)), (0, 0))
    band, size = image.crop((0, first, image.width, last + 1)), (image.width, last + 1 - first + extra)
    # each channel on its own: Pillow resamples RGBA premultiplied, which blanks the colour of transparent pixels
    out.paste(Image.merge(image.mode, [c.resize(size, Image.Resampling.BILINEAR) for c in band.split()]), (0, first))
    out.paste(image.crop((0, last + 1, image.width, image.height - extra)), (0, last + 1 + extra))
    return out

def keyed(image: Image.Image, column: int, threshold: int, solid: bool = False) -> Image.Image:

    background = image.crop((column, 0, column + 1, image.height)).resize(image.size)
    difference = ImageChops.difference(image.convert("RGB"), background.convert("RGB"))
    mask = difference.convert("L").point(lambda v: 255 if v > threshold else 0)
    if solid:
        w, h = mask.size
        for point in [(x, y) for x in range(w) for y in (0, h - 1)] + [(x, y) for y in range(h) for x in (0, w - 1)]:
            if mask.getpixel(point) == 0:
                ImageDraw.floodfill(mask, point, 128)
        mask = mask.point(lambda v: 0 if v == 128 else 255)
    out = image.copy()
    out.putalpha(mask)
    return out

def plated(source: Image.Image, width: int, column: int, right: int) -> Image.Image:

    x1 = ink(source)[2]
    out = Image.new("RGBA", (max(width, source.width), source.height))
    out.paste(source.crop((0, 0, 1, source.height)), (0, 0))
    out.paste(source.crop((column, 0, column + 1, source.height)).resize((width - right - 1, source.height)), (1, 0))
    out.paste(source.crop((x1 - right, 0, x1, source.height)), (width - right, 0))
    return out

def refilled(image: Image.Image, mask: Image.Image) -> Image.Image:

    out, holes = image.copy(), {(x, y) for y in range(image.height) for x in range(image.width) if mask.getpixel((x, y))}
    px = out.load()
    while holes:
        layer = {}
        for x, y in holes:
            near = [px[x + dx, y + dy] for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (dx or dy)
                    and 0 <= x + dx < out.width and 0 <= y + dy < out.height and (x + dx, y + dy) not in holes]
            if near:
                alpha = sum(c[3] for c in near)
                layer[x, y] = (*(round(sum(c[k] * c[3] for c in near) / alpha) if alpha else 0 for k in range(3)),
                               round(alpha / len(near)))
        for point, colour in layer.items():
            px[point] = colour
        holes -= layer.keys()
    feather = mask.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(2))
    smooth = out
    for _ in range(20):
        smooth = Image.composite(smooth.filter(ImageFilter.GaussianBlur(3)), out, feather)
    return smooth

def greyed(image: Image.Image) -> Image.Image:

    alpha = image.getchannel("A")
    luma = image.convert("L").point(lambda v: round(0.4 * v))
    shadow = Image.new("RGBA", image.size)
    shadow.putalpha(alpha.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(3)))
    shadow.alpha_composite(Image.merge("RGBA", (luma, luma, luma, alpha)))
    return shadow

def glow(image: Image.Image, radius: float, strength: float) -> Image.Image:

    mask = image.getchannel("A").point(lambda v: 255 if v > 200 else 0)
    return mask.filter(ImageFilter.GaussianBlur(radius)).point(lambda v: min(255, round(v * strength)))

def unglowed(image: Image.Image, radius: float, strength: float) -> Image.Image:

    """The RGBA image without its glow: a pixel of alpha 200 or less within 3 pixels of an opaque one loses the
    halo's share of its alpha (all of it under a full halo); one further out loses all of it."""
    halo = glow(image, radius, strength)
    return Image.frombytes("RGBA", image.size,
                           native.module.unglowed(image.tobytes(), halo.tobytes(), image.width, image.height))

def glowed(image: Image.Image, radius: float, strength: float, colour=(255, 255, 255)) -> Image.Image:

    out = Image.new("RGBA", image.size, (*colour, 0))
    out.putalpha(glow(image, radius, strength))
    out.alpha_composite(image)
    return out

def lettering_mask(image: Image.Image, box) -> Image.Image:

    px, fill = image.load(), Image.new("L", image.size)
    x0, y0, x1, y1 = box
    for y in range(y0, y1):
        for x in range(x0, x1):
            if min(px[x, y][:3]) > 175 and max(px[x, y][:3]) - min(px[x, y][:3]) < 28:
                fill.putpixel((x, y), 255)
    near_dark = image.convert("L").point(lambda v: 255 if v < 110 else 0).filter(ImageFilter.MaxFilter(7))
    return ImageChops.multiply(fill, near_dark).filter(ImageFilter.MaxFilter(9))

def navy_mask(image: Image.Image, rows) -> Image.Image:

    px, mask = image.load(), Image.new("L", image.size)
    for y in range(*rows):
        for x in range(image.width):
            r, g, b, a = px[x, y]
            if a > 200 and r < 30 and g < 30 and 20 <= b <= 70 and b - r > 15:
                mask.putpixel((x, y), 255)
    return mask.filter(ImageFilter.MaxFilter(9))

def mirrored(image: Image.Image, mask: Image.Image) -> Image.Image:

    _, top, _, bottom = mask.getbbox()
    height = bottom - top
    if top < height or bottom + height > image.height:
        raise ValueError(f"mask rows {top}-{bottom} leave too little art to mirror")
    above = ImageOps.flip(image.crop((0, top - height, image.width, top)))
    below = ImageOps.flip(image.crop((0, bottom, image.width, bottom + height)))
    patch = image.copy()
    patch.paste(Image.composite(below, above, Image.linear_gradient("L").resize((image.width, height))), (0, top))
    return Image.composite(patch, image, mask.filter(ImageFilter.GaussianBlur(2)))

def spliced(image: Image.Image, left, column: int, top: int, right, width: int) -> Image.Image:

    ends = image.crop((left[0], 0, left[1], image.height)), image.crop((right[0], 0, right[1], image.height))
    middle = image.crop((column, 0, column + 1, image.height))
    middle.paste((0, 0, 0, 0), (0, 0, 1, top))
    out = Image.new("RGBA", image.size)
    out.paste(ends[0], (0, 0))
    out.paste(middle.resize((width - ends[0].width - ends[1].width, image.height)), (ends[0].width, 0))
    out.paste(ends[1], (width - ends[1].width, 0))
    return out

def tinted(image: Image.Image, factors: list[float]) -> Image.Image:
    return Image.merge("RGBA", [c.point(lambda v, f=f: round(v * f)) for c, f in zip(image.split(), [*factors, 1], strict=True)])

def hue_shifted(image: Image.Image, degrees: float) -> Image.Image:

    h, s, v = image.convert("RGB").convert("HSV").split()
    shifted = Image.merge("HSV", (h.point(lambda x: (x + round(degrees * 256 / 360)) % 256), s, v)).convert("RGB")
    shifted.putalpha(image.getchannel("A"))
    return shifted


def recoloured(image: Image.Image, edit: dict, scale: int = 1) -> Image.Image:
    """Apply an edit's tint, gradient, hue, duotone and glow transforms (scaling glow radius by `scale`)."""
    if "tint" in edit:
        image = tinted(image, edit["tint"])
    if "gradient" in edit:
        stops = edit["gradient"]
        box = ink(image)
        if box is not None:
            _, top, _, bottom = box
            ramp = Image.new("RGB", (1, image.height))
            for y in range(image.height):
                at = min(max(0, (y - top) / max(1, bottom - 1 - top)), 1) * (len(stops) - 1)
                k = min(int(at), len(stops) - 2)
                ramp.putpixel((0, y), tuple(round(a + (b - a) * (at - k))
                                            for a, b in zip(stops[k], stops[k + 1], strict=True)))
            shaded = ImageChops.multiply(ramp.resize(image.size), image.convert("L").convert("RGB")).convert("RGBA")
            shaded.putalpha(image.getchannel("A"))
            image = shaded
    if "hue" in edit:
        image = hue_shifted(image, edit["hue"])
    if "duotone" in edit:
        alpha = image.getchannel("A")
        dark, bright, *points = edit["duotone"]
        image = ImageOps.colorize(image.convert("L"), tuple(dark), tuple(bright), None, *points).convert("RGBA")
        image.putalpha(alpha)
    if "glow" in edit:
        radius, *rest = edit["glow"]
        image = glowed(image, radius * scale, *rest)
    return image


def decode_psp_clut(data: bytes, offset: int) -> Image.Image:
    """Decode one 8-bit CLUT256 texture (`0x1002`) from a WO2 PSP texture pack to straight RGBA."""
    magic, bpp, _count, pal_bytes, width, height, pixel_bytes = unpack_from("<6HI", data, offset)
    if (magic, bpp, pal_bytes) != (0x1002, 1, 1024):
        raise ValueError(f"unsupported PSP CLUT header at {offset}: magic={magic:#x} bpp={bpp} pal={pal_bytes}")
    start = offset + 16
    indexed = Image.frombytes("P", (width, height), data[start : start + pixel_bytes], "raw", "P", pixel_bytes // height)
    indexed.putpalette(data[start + pixel_bytes : start + pixel_bytes + pal_bytes], "RGBA")
    return indexed.convert("RGBA")


def psp_dream_portraits(data: bytes, items: Iterable[int]) -> dict[int, Image.Image]:
    """Decode requested unlettered 3D character portraits from WO2 PSP `LINKDATA.BNS` member 9."""
    count = unpack_from("<I", data, 0)[0]
    out: dict[int, Image.Image] = {}
    for item in items:
        if not 0 <= item < count:
            raise ValueError(f"PSP portrait item {item} out of range ({count})")
        offset = unpack_from("<I", data, 4 + item * 4)[0]
        out[item] = decode_psp_clut(data, offset)
    return out


def _clamp_byte(value: float) -> int:
    return max(0, min(255, round(value)))


def _warp_affine(image: Image.Image, size: tuple[int, int], affine: list[float]) -> Image.Image:
    sx, xy, u, yx, sy, v = affine
    return image.transform(
        size,
        Image.Transform.AFFINE,
        (sx, xy, u + 0.5 - 0.5 * (sx + xy), yx, sy, v + 0.5 - 0.5 * (sy + yx)),
        Image.Resampling.BICUBIC,
    )


def _dream_envelope(ref: Image.Image) -> list[int]:
    """Sample the stock side falloff in clear cloth just beyond the Japanese title shadow."""
    return [179 if 68 <= x <= 131 else min(179, ref.getpixel((x, 174))[3]) for x in range(196)]


def _dream_restore_mask(stock_crop: Image.Image, profile: list[int]) -> Image.Image:
    al = stock_crop.getchannel("A")
    core = al.point(lambda v: 255 if v > 215 else 0)
    footprint = core.filter(ImageFilter.MaxFilter(23))
    base = Image.new("L", (196, 1))
    base.putdata(profile)
    extra = ImageChops.subtract(al, base.resize(stock_crop.size))
    strong = extra.point(lambda v: 255 if v >= 10 else 0)
    band = Image.new("L", stock_crop.size)
    ImageDraw.Draw(band).rectangle((0, 123, 195, 174), 255)
    mask = ImageChops.multiply(footprint, strong)
    mask = ImageChops.lighter(core, mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3)))
    mask = mask.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.GaussianBlur(1.4))
    fringe = al.point(lambda v: 1 if v > 179 else 0)
    return ImageChops.multiply(ImageChops.lighter(mask, fringe), band)


def restore_dream_card(
    stock: Image.Image,
    psp: Image.Image,
    envelope_ref: Image.Image,
    recipe: dict,
) -> Image.Image:
    """Restore garment RGB and alpha under the Japanese title on a stock-only `4095` Dream card (pure Pillow).

    Preserves rows 0..119 and 175..195 byte-for-byte, caps restored alpha at the stock 179 plateau,
    and splices registered WO2 PSP `LINKDATA.BNS[9]` portrait pixels strictly inside rows 123..174.
    """
    crop = stock.crop((0, 0, 196, 196)) if stock.size != (196, 196) else stock.copy()
    ref_crop = envelope_ref.crop((0, 0, 196, 196)) if envelope_ref.size != (196, 196) else envelope_ref
    profile = _dream_envelope(ref_crop)
    mask = _dream_restore_mask(crop, profile)
    fitted_psp = _warp_affine(psp, crop.size, recipe["map"])
    out_crop = crop.copy()
    bbox = mask.getbbox()
    if bbox is not None:
        left, top, right, bottom = bbox
        color_m = recipe["color"]
        lighting = recipe.get("lighting")
        for y in range(top, bottom):
            for x in range(left, right):
                w = mask.getpixel((x, y))
                if not w:
                    continue
                src = fitted_psp.getpixel((x, y))
                r, g, b = src[:3]
                col = tuple(_clamp_byte(r * mx + g * my + b * mz + mc) for mx, my, mz, mc in color_m)
                if lighting is not None:
                    u, v = (x - 98) / 55, (y - 149) / 26
                    terms = (1, u, v, u * v, u * u, v * v)
                    col = tuple(
                        _clamp_byte(c * math.exp(sum(t * z for t, z in zip(terms, row, strict=True))))
                        for c, row in zip(col, lighting, strict=True)
                    )
                alpha = _clamp_byte(profile[x] * src[3] / 255)
                old = crop.getpixel((x, y))
                rgba_px = tuple((s * (255 - w) + d * w + 127) // 255 for s, d in zip(old, (*col, alpha), strict=True))
                if old[3] > 179:
                    rgba_px = (*rgba_px[:3], alpha)
                out_crop.putpixel((x, y), rgba_px)
    if stock.size == (196, 196):
        return out_crop
    full = stock.copy()
    full.paste(out_crop, (0, 0))
    return full


def _mix_rgb(a: tuple[float, ...], b: tuple[float, ...], weight: float) -> tuple[float, ...]:
    w = max(0.0, min(weight, 1.0))
    return tuple(x + (y - x) * w for x, y in zip(a, b, strict=True))


def _sample_rgb(image: Image.Image, x: float, y: float) -> tuple[float, ...]:
    i, j = int(x), int(y)
    return _mix_rgb(
        _mix_rgb(image.getpixel((i, j)), image.getpixel((i + 1, j)), x - i),
        _mix_rgb(image.getpixel((i, j + 1)), image.getpixel((i + 1, j + 1)), x - i),
        y - j,
    )[:3]


def restore_officer_banner(
    stock: Image.Image,
    item: int,
    recipe: dict,
    sky: Image.Image | None = None,
    portrait: Image.Image | None = None,
) -> Image.Image:
    """Restore sky, helmet, shoulder, crown, or staff under the Japanese title on `4063.92-95` (pure Pillow).

    Preserves columns 0..167 byte-for-byte and limits edits strictly to the title polygon mask in rows 57..108.
    """
    crop = stock.crop((0, 0, 336, 112)) if stock.size != (336, 112) else stock.copy()
    sky_crop = sky.crop((0, 0, 336, 112)) if (sky is not None and sky.size != (336, 112)) else sky
    dest = crop.copy()
    guide = _warp_affine(portrait, crop.size, recipe["map"]) if portrait is not None else None
    smooth = crop.filter(ImageFilter.GaussianBlur(1.8))

    for y in range(57, 108):
        t = (y - 61) / 44
        for x in range(173, 333):
            if item in (92, 94):
                mid = 211 if item == 94 else 220
                top_c = _sample_rgb(smooth, max(211, x), 59)
                bot_c = _sample_rgb(smooth, max(mid, x), 105)
                c = _mix_rgb(top_c, bot_c, t)
                if sky_crop is not None:
                    c = _mix_rgb(c, sky_crop.getpixel((x, y))[:3], (x - 254) / 11)
                if item == 92 and guide is not None:
                    r, g, b = guide.getpixel((x, y))[:3]
                    light = max(0.0, min(1.0, (g - 105) / 95))
                    edge = _mix_rgb((r, g, b), c, light)
                    c = _mix_rgb(
                        c,
                        edge,
                        min((224 - x) / 4, (203 + 1.74 * (y - 63) - x) / 5 if y < 78 else 1.0),
                    )
                elif item == 94:
                    off = y - 69
                    edge_x = 205.25 - 0.022 * off**2
                    yy = 62 - abs(off) * 0.27
                    xx = x + 205.25 - 0.022 * (yy - 69) ** 2 - edge_x
                    metal = _sample_rgb(crop, xx, yy) if x < 208 else c
                    c = _mix_rgb(c, metal, (edge_x + 1.5 - x) / 3)
            elif item == 93 and guide is not None:
                r, g, b, alpha = guide.getpixel((x, y))
                u = (x - 205) / 30
                z = (y - 82) / 23
                luma = (r + g + b) / 3
                feat = [
                    1.0, u, z, u * u, u * z, z * z,
                    luma / 128, alpha / 255, (luma - 140) * u / 128, (luma - 140) * z / 128,
                ]
                body = tuple(sum(v * w for v, w in zip(row, feat, strict=True)) for row in recipe["shoulder"])
                skycol = _mix_rgb(_sample_rgb(smooth, max(x, 233), 59), _sample_rgb(smooth, max(x, 233), 105), t)
                c = _mix_rgb(body, skycol, (x - 217) / 20)
            else:
                u = x + 0.47 * (y - 63)
                c = _mix_rgb(_sample_rgb(smooth, 215, 63), _sample_rgb(smooth, 197, 106), t)
                if u > 230:
                    q = x + 0.42 * (y - 63)
                    c = _mix_rgb(
                        _sample_rgb(smooth, max(246, min(280, q)), 60),
                        _sample_rgb(smooth, max(228, q - 18), 105),
                        t,
                    )
                if u < 208:
                    left_x = 193 - 0.204 * (y - 63)
                    metal = _mix_rgb(
                        _sample_rgb(crop, x + 0.204 * (y - 62), 62),
                        _sample_rgb(crop, max(182, x - 0.204 * (105 - y)), 105),
                        t,
                    )
                    c = _mix_rgb(c, metal, (left_x + 1.3 - x) / 2.4)
                if 218 < u < 246:
                    pitch = recipe["pitch"]
                    yy2 = y - pitch * math.ceil((y - 63) / pitch / 4) * 4
                    side = _sample_rgb(crop, u, 62.75)
                    inner = _sample_rgb(crop, u - 0.47 * (yy2 - 63), yy2)
                    shaft = _mix_rgb(side, inner, min((u - 224) / 2, (241 - u) / 3))
                    c = _mix_rgb(c, shaft, min((u - 220) / 4, (245 - u) / 4))
            dest.putpixel((x, y), (*map(_clamp_byte, c), 255))

    mask = Image.new("L", crop.size)
    draw = ImageDraw.Draw(mask)
    for polygon in recipe["contours"]:
        draw.polygon([tuple(pt) for pt in polygon], 255)
    mask = mask.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(0.78))
    if "pitch" in recipe:
        ImageDraw.Draw(mask).rectangle((0, 0, 181, 111), 0)
    out_crop = Image.composite(dest, crop, mask)
    if stock.size == (336, 112):
        return out_crop
    full = stock.copy()
    full.paste(out_crop, (0, 0))
    return full




def restore_banner_shadow(donor: Image.Image, stock: Image.Image, label: Image.Image, cells: int) -> Image.Image:
    """Separate the baked shadow from the donor portrait before drawing the vector name.

    The two releases share portrait coordinates. MOZ has clean RGB outside
    its own title, but its sky is opaque. Recover opacity from the Xbox plate
    and borrow colour only where both titles hide the same detail.
    """
    box = (152, 48, 333, 109)  # Name area inside the 336x112 frame
    alpha = label.getchannel("A").resize((336, 112), Image.Resampling.BOX)
    footprint = alpha.point(lambda a: 255 if a > 8 else 0)
    footprint.paste(0, (280, 0, 336, 51))  # separate type emblem
    # The stock title has 36px cells. The longest titles start further left.
    hidden = Image.new("L", alpha.size)
    hidden.paste(255, (158 if cells == 5 else 175, 58, min(333, 190 + 36 * cells), 102))
    hidden = hidden.filter(ImageFilter.GaussianBlur(2))

    # Sample the first exposed texel along each ray. Exclude the frame and
    # emblem. Inverse square weights favour the closest edge of a silhouette.
    blocked = footprint.filter(ImageFilter.MaxFilter(3))
    blocked.paste(255, (280, 0, 336, 51))
    # The stock title ends above the bottom edge. Use its exposed last
    # scanline as a boundary even for a descender reaching the frame.
    blocked.paste(0, (0, 108, 333, 109))
    occluded, pixels = blocked.load(), donor.load()
    rim = (61, 41, 71, 255)  # Officer rim from render_character_banner
    # Allow one RGB565 red/blue quantization step per channel before
    # trusting a colour match more than spatial proximity.
    noise = len(rim) * 8
    repair = donor.copy()
    dest = repair.load()
    directions = [(dx, dy, dx * dx + dy * dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]
    for y in range(box[1], box[3]):
        for x in range(box[0], box[2]):
            if not footprint.getpixel((x, y)):
                continue
            # At the intersection of both names, distance alone mixes the
            # sky and portrait. Prefer samples that would give the observed
            # donor pixel after compositing the purple rim over them.
            overlap = hidden.getpixel((x, y))
            coverage = alpha.getpixel((x, y)) / 255
            observed = pixels[x, y]
            samples = []
            for dx, dy, step in directions:
                u, v, n = x + dx, y + dy, 1
                while 3 <= u < 333 and 3 <= v <= 108 and occluded[u, v]:
                    u, v, n = u + dx, v + dy, n + 1
                if 3 <= u < 333 and 3 <= v <= 108:
                    sample = pixels[u, v]
                    if v == 108:
                        sample = (*stock.getpixel((u, v))[:3], sample[3])
                    weight = 1 / (n * n * step)
                    if overlap:
                        error = sum(abs(v - (b + coverage * (f - b)))
                                    for v, b, f in zip(observed, sample, rim, strict=True))
                        weight /= (noise + error) ** 2
                    samples.append((weight, sample))
            total = sum(weight for weight, _ in samples)
            dest[x, y] = tuple(round(sum(w * p[k] for w, p in samples) / total) for k in range(4))

    detail = stock.copy()
    detail.putalpha(repair.getchannel("A"))
    patch = Image.composite(repair.crop(box), detail.crop(box), hidden.crop(box))
    # The overlay already includes its soft fringe. Expanding that mask
    # erases intact detail. Retain fallback lettering inside opaque strokes.
    core = alpha.point(lambda a: 255 if a == 255 else 0).filter(ImageFilter.MinFilter(3))
    edge = ImageChops.subtract(footprint, core)
    result = donor.copy()
    result.paste(patch, box, edge.crop(box))
    return result
