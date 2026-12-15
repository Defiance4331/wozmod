"""Unified FontForge-outline + Photoshop-paint renderer for all 12 curated UI/HUD/menu/banner families.

Every renderer reads exclusively from `ff_outlines/<family>.json` and caller-supplied text strings,
with zero donor pixel dependencies, zero FontForge runtime dependency, and zero SciPy dependency.
"""
from __future__ import annotations

import cairo
import numpy as np
from PIL import Image

from . import ff_core as fc


def _convolve_2d_small(arr: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """Exact 2D convolution (`mode='constant'`, cval=0) for small odd-sized kernels (e.g. 9x9)."""
    kh, kw = kernel.shape
    ry, rx = kh // 2, kw // 2
    padded = np.pad(arr.astype(np.float32), ((ry, ry), (rx, rx)), mode="constant")
    h, w = arr.shape
    out = np.zeros((h, w), dtype=np.float32)
    # Flip kernel for true convolution (same as scipy.ndimage.convolve)
    kf = kernel[::-1, ::-1]
    for dy in range(kh):
        for dx in range(kw):
            weight = float(kf[dy, dx])
            if weight != 0.0:
                out += weight * padded[dy : dy + h, dx : dx + w]
    return out


# ---------------------------------------------------------------------------
# 1. ActionVec (`4079.175`, `4079.176`, `4079.177`, `4081.42`)
# ---------------------------------------------------------------------------

def render_actionvec(asset: str, text: str, scale: int = 3) -> Image.Image:
    data = fc.load_outline_data("actionvec")
    lay = data["layout"][asset]
    p = data["paint"][asset]
    U = float(data["units_per_pixel"])
    chars = text.replace(" ", "")
    w, h = 512, 64

    def source(extra_r: float) -> np.ndarray:
        stroke_w = float(p.get("face_stroke", 0.0)) + 2.0 * extra_r

        def draw_fn(ctx: cairo.Context) -> None:
            for ch, x in zip(chars, lay["x"], strict=True):
                ctx.save()
                ctx.translate(x, lay["top"])
                ctx.scale(lay["sx"] / U, lay["sy"] / U)
                fc.draw_contours(ctx, data["glyphs"][ch])
                ctx.restore()

        return fc.raster_a8(
            w * scale, h * scale, draw_fn,
            scale=float(scale), stroke=stroke_w * 0.5, even_odd=False, tolerance=0.02,
        )

    f = source(0.0)
    ap = p["alpha"]
    sig = float(ap["sigma"])
    gain = float(ap["gain"])
    bias = float(ap["bias"])
    powr = float(ap["exponent"])
    r = float(ap["stroke_radius"])
    soft = float(ap["stroke_blur"])
    dil = float(ap["glow_spread"])
    opacity = float(ap["glow_opacity"])
    glow = fc.gaussian_blur(source(dil), sig * scale)
    core_src = source(r)
    core = fc.gaussian_blur(core_src, soft * scale) if soft > 0 else core_src
    halo = opacity * np.clip((glow - bias) * gain, 0.0, 1.0) ** powr
    a = core + (1.0 - core) * halo

    stops = np.asarray(p["stops"], dtype=np.float32)
    ys = (np.arange(h * scale, dtype=np.float32) + 0.5) / scale
    g = fc.eval_gradient(ys, stops[:, 0], stops[:, 1:])
    if p["face_blur"] > 0.05:
        f = fc.gaussian_blur(f, p["face_blur"] * scale)
    rim = np.asarray(p["rim"], dtype=np.float32)[None, None, :]
    if p["fade"]:
        rim = rim * np.minimum(1.0, a * p["fade"])[:, :, None]
    rgb = rim + (g - rim) * np.minimum(1.0, f / np.maximum(a, 1e-6))[:, :, None]
    rgba = np.concatenate((rgb, a[:, :, None] * 255.0), axis=2)
    return Image.fromarray(np.clip(np.rint(rgba), 0, 255).astype(np.uint8), "RGBA")


# ---------------------------------------------------------------------------
# 2. Calligraphic Digits (`4079.31` Combo Gold, `4079.30` KO Violet)
# ---------------------------------------------------------------------------

def _paint_ps_glow(cov: np.ndarray, sdf: np.ndarray, p: list[float], scale: int = 3) -> Image.Image:
    fr, fg, fb, fa, rr, rg, rb, r_rim, r_soft, hr, hg, hb, h_dil, h_sig, h_lo, h_hi, h_pow = p
    s_soft = max(0.5 / scale, r_soft)
    t_r = np.clip((sdf - (r_rim - s_soft)) / max(1e-4, 2.0 * s_soft), 0.0, 1.0)
    w_r = 1.0 - t_r * t_r * (3.0 - 2.0 * t_r)
    h_src = np.clip(0.5 - (sdf - h_dil) * scale, 0.0, 1.0) if h_dil > 0.05 else cov
    h_b = fc.gaussian_blur(h_src, h_sig * scale)
    w_h = np.clip((h_b - h_lo) / max(1e-4, h_hi - h_lo), 0.0, 1.0) ** max(0.2, h_pow)

    pm_rgb = np.array([hr, hg, hb], dtype=np.float32)[None, None, :] * w_h[:, :, None]
    pm_a = w_h
    pm_rgb = np.array([rr, rg, rb], dtype=np.float32)[None, None, :] * w_r[:, :, None] + pm_rgb * (1.0 - w_r[:, :, None])
    pm_a = w_r + pm_a * (1.0 - w_r)

    wf = cov.astype(np.float32)
    f_a = wf * float(fa)
    pm_rgb = np.array([fr, fg, fb], dtype=np.float32)[None, None, :] * f_a[:, :, None] + pm_rgb * (1.0 - wf[:, :, None])
    pm_a = f_a + pm_a * (1.0 - wf)
    return fc.straight_rgba(np.concatenate([pm_rgb, pm_a[:, :, None] * 255.0], axis=2))


def render_callig_digits(asset: str, text: str, scale: int = 3) -> Image.Image:
    data = fc.load_outline_data("callig_digits")
    params = data["paint"][asset]
    cw, ch = data["cell_size"]
    tw, th = data.get("canvas_size", [cw * 10, ch])
    digits = text or "0123456789"
    canvas = Image.new("RGBA", (tw * scale, th * scale))
    for idx, ch_digit in enumerate(digits):
        contours = data["glyphs"][ch_digit]
        cov = fc.raster_a8(
            cw * scale, ch * scale,
            lambda ctx, ct=contours: fc.draw_contours(ctx, ct),
            scale=float(scale), even_odd=False, antialias=cairo.ANTIALIAS_BEST,
        )
        sdf = fc.subpixel_sdf(cov, float(scale))
        cell = _paint_ps_glow(cov, sdf, params, scale)
        canvas.paste(cell, (idx * cw * scale, 0))
    return canvas


# ---------------------------------------------------------------------------
# 3. Calligraphic HUD Labels (`4081.1-5`, `4079.32`, `4079.101`, `4060.29`)
# ---------------------------------------------------------------------------

def render_callig_label(asset: str, text: str, scale: int = 3) -> Image.Image:
    data = fc.load_outline_data("callig_labels")
    spec = data["assets"][asset]
    glyphs = data["faces"][spec["face"]]
    w, h = spec["size"]
    chars = text.replace(" ", "")
    placements = spec.get("placements")
    crop = spec["crop"]
    x0, y0 = 0, 0
    x1 = min(w, (crop[2] + 11) // 4 * 4)
    y1 = min(h, crop[3] + 8)
    bw, bh = (x1 - x0) * scale, (y1 - y0) * scale

    def draw_fn(ctx: cairo.Context) -> None:
        if placements is not None:
            for ch, pl in zip(chars, placements, strict=True):
                px, py, sx, sy = pl
                ctx.save()
                ctx.translate(px - x0, py - y0)
                ctx.scale(sx, sy)
                fc.draw_contours(ctx, glyphs[ch])
                ctx.restore()
        else:
            sc = spec["scale"]
            py = spec["y"]
            for ch, px in zip(chars, spec["x"], strict=True):
                ctx.save()
                ctx.translate(px - x0, py - y0)
                ctx.scale(sc, sc)
                fc.draw_contours(ctx, glyphs[ch])
                ctx.restore()

    cov = fc.raster_a8(bw, bh, draw_fn, scale=float(scale), even_odd=True, antialias=cairo.ANTIALIAS_BEST)
    sdf = fc.subpixel_sdf(cov, float(scale))
    p = spec["paint"]
    if len(p) == 19 and p[17:19] == [1, 1]:
        img = _paint_ps_glow(cov, sdf, p[:17], scale)
    else:
        t = np.clip(0.5 + (sdf - p[7]) / (2.0 * max(1.0 / 6.0, p[8])), 0.0, 1.0)
        rim = 1.0 - t * t * (3.0 - 2.0 * t)
        src = np.clip(0.5 - (sdf - p[12]) * scale, 0.0, 1.0) if p[12] > 0.05 else cov
        hb = fc.gaussian_blur(src, p[13] * scale)
        halo = np.clip((hb - p[14]) / max(1e-4, p[15] - p[14]), 0.0, 1.0) ** p[16]
        if len(p) > 19:
            yy = y0 + (np.arange(bh, dtype=np.float32) + 0.5) / scale
            fill = np.stack(
                [np.interp(yy, p[25:], (p[k], p[k + 19], p[k + 22])) for k in range(3)],
                axis=1,
            ).astype(np.float32)[:, None, :]
        else:
            fill = np.array(p[:3], dtype=np.float32)[None, None, :]
        wf = cov * p[3]
        wr = (1.0 - cov) * rim * p[18]
        wh = (1.0 - cov) * (1.0 - rim) * halo * p[17]
        a = wf + wr + wh
        pm_rgb = (
            wf[:, :, None] * fill
            + wr[:, :, None] * np.array(p[4:7], dtype=np.float32)[None, None, :]
            + wh[:, :, None] * np.array(p[9:12], dtype=np.float32)[None, None, :]
        )
        img = fc.straight_rgba(np.concatenate([pm_rgb, a[:, :, None] * 255.0], axis=2))
    out = Image.new("RGBA", (w * scale, h * scale))
    out.paste(img, (x0 * scale, y0 * scale))
    return out


# ---------------------------------------------------------------------------
# 4. Unified Stage Italic Serif (`4076.0-136` + `4110-4250`)
# ---------------------------------------------------------------------------

def _typeset_stage_serif(data: dict, text: str, profile_name: str, w: int, h: int) -> dict:
    """Fallback kerning-table typesetter if an entry has no calibrated layout."""
    U = float(data["units_per_design_unit"])
    glyphs = data["glyphs"]
    kern = data["kerning"]
    space_adv = float(data["space_advance"]) / U
    xs: list[float] = []
    pen = 0.0
    prev = None
    for ch in text:
        if prev is not None:
            pen += float(kern.get(prev + ch, 0.0)) / U
        if ch == " ":
            pen += space_adv
            prev = ch
            continue
        xs.append(pen)
        pen += float(glyphs[ch]["advance"]) / U
        prev = ch
    span = max(1.0, pen)
    pad = 14.0 if profile_name == "card" else 8.0
    sx = min(1.0, (w - 2.0 * pad) / span)
    sy = 1.0
    x0 = (w - span * sx) * 0.5 if profile_name == "card" else 4.5
    baseline = 44.0 if profile_name == "title" else h * 0.68
    return {"x": [x0 + v * sx for v in xs], "sx": sx, "sy": sy, "shear": 0.0, "baseline": baseline}


def render_stage_serif(asset: str, text: str, scale: int = 3, *, profile: str | None = None,
                       size: tuple[int, int] | None = None) -> Image.Image:
    data = fc.load_outline_data("stage_serif")
    U = float(data["units_per_design_unit"])
    entry = data["entries"].get(asset)
    chars = text.replace(" ", "")
    if entry is not None and len(entry["layout"]["x"]) == len(chars):
        prof_name = profile or entry["profile"]
        w, h = size or tuple(entry["size"])
        lay = entry["layout"]
    else:
        prof_name = profile or ("title" if asset.startswith("4076.") else "card")
        w, h = size or (512, 64)
        lay = _typeset_stage_serif(data, text, prof_name, w, h)
    p = data["paint"][prof_name]

    def raster_ss(stroke_r: float) -> np.ndarray:
        ss = scale * 2

        def draw_fn(ctx: cairo.Context) -> None:
            for ch, x in zip(chars, lay["x"], strict=True):
                ctx.save()
                ctx.translate(x, lay["baseline"])
                ctx.transform(cairo.Matrix(lay["sx"] / U, 0.0, lay["shear"] / U, -lay["sy"] / U, 0.0, 0.0))
                fc.draw_contours(ctx, data["glyphs"][ch]["contours"])
                ctx.restore()

        cov6 = fc.raster_a8(
            w * ss, h * ss, draw_fn,
            scale=float(ss), stroke=stroke_r, even_odd=False, tolerance=0.018,
        )
        return fc.box_downsample(cov6, 2)

    f = raster_ss(float(p["face_stroke_radius"]))
    rim = raster_ss(float(p["rim_radius"]))
    a = rim.copy()
    if p["halo"]:
        dil, sigma, lo, gain, powr = p["halo"]
        f1 = fc.box_downsample(f, scale)
        blur = fc.gaussian_blur(f1, float(sigma))
        h1 = np.clip((blur - lo) * gain, 0.0, 1.0) ** powr
        a += (1.0 - a) * fc.bilinear_upscale(h1, scale)
    stops = np.asarray(p["fill"], dtype=np.float32)
    ys = (np.arange(h * scale, dtype=np.float32) + 0.5) / scale
    fill_rgb = fc.eval_gradient(ys, stops[:, 0], stops[:, 1:])
    rim_rgb = np.asarray(p["rim_rgb"], dtype=np.float32)[None, None, :]
    pm_rgb = rim_rgb * a[:, :, None] + (fill_rgb - rim_rgb) * f[:, :, None]
    pm = np.concatenate([pm_rgb, a[:, :, None] * 255.0], axis=2)
    return fc.straight_rgba(pm, fallback_rgb=rim_rgb)


# ---------------------------------------------------------------------------
# 5. Callout Roman Serif & Gold/Difficulty Banners (`4086-4092`, `4665`, `4064.7`, `4080.1/2`, `4085.154`)
# ---------------------------------------------------------------------------

def render_callout_serif(asset: str, text: str, scale: int = 3) -> Image.Image:
    data = fc.load_outline_data("callout_serif")
    spec = data["assets"][asset]
    i = spec["i"]
    face = data["faces"][spec["face"]]
    U = float(face["units"])
    w, h = spec["size"]
    lines_text = text.split("\n")
    if len(lines_text) != len(spec["lines"]):
        lines_text = [text]

    def raster_lines(filter_fn=None) -> np.ndarray:
        ss = scale * 2

        def draw_fn(ctx: cairo.Context) -> None:
            for ltxt, lspec in zip(lines_text, spec["lines"], strict=True):
                chars = ltxt.replace(" ", "")
                for ch, (x, sx, sy) in zip(chars, lspec["placements"], strict=True):
                    if filter_fn is not None and not filter_fn(ch):
                        continue
                    ctx.save()
                    ctx.translate(x, lspec["baseline"])
                    ctx.scale(sx / U, -sy / U)
                    fc.draw_contours(ctx, face["glyphs"][ch])
                    ctx.restore()

        cov6 = fc.raster_a8(w * ss, h * ss, draw_fn, scale=float(ss), even_odd=False, tolerance=0.02)
        return fc.box_downsample(cov6, 2)

    f = raster_lines()
    d = fc.subpixel_sdf(f, float(scale))
    H = h * scale
    ys = (np.arange(H, dtype=np.float32) + 0.5) / scale

    def grad(stops_list):
        st = np.asarray(stops_list, dtype=np.float32)
        return fc.eval_gradient(ys, st[:, 0], st[:, 1:])

    def halo_field() -> np.ndarray:
        k = 5 if i == 11 else (7 if i >= 7 else i)
        z = data["glow_profiles"][str(k)]
        dil, sig = z["p"]
        a1 = np.clip(0.5 + dil - fc.box_downsample(d, scale), 0.0, 1.0)
        h1 = np.interp(fc.gaussian_blur(a1, float(sig)), z["knots"], z["gain"]).astype(np.float32)
        return fc.bilinear_upscale(h1, scale)

    if i == 3:
        y_row = np.minimum(np.arange(H) // (42 * scale), 3)
        f = fc.smoothstep(0.5 + (np.array([-0.043, 0.021, 0.004, 0.03], dtype=np.float32)[y_row, None] - d) / 0.311)
        curvature = np.maximum(0.0, fc.gaussian_blur(d, 2.55) - d)
        fine = fc.gaussian_blur(d, 1.65) - d
        rimdist = (
            d + 9.6 * np.clip(fine, 0.0, None) + 1.95 * fine
            - 1.88 * curvature - 0.79 * np.minimum(fc.gaussian_blur(d, 2.55) - d, 0.0)
        )
        rimdist -= np.array([0.036, -0.022, -0.012, -0.006], dtype=np.float32)[y_row, None]
        alpha = np.interp(
            rimdist,
            [4.0, 4.2, 4.4, 4.6, 4.8, 5.0, 5.2, 5.4],
            [1.0, 0.795, 0.41, 0.285, 0.265, 0.134, 0.028, 0.0],
        ).astype(np.float32)
        fine_rim = d + 1.27 * curvature
        rim = (55.6 + 25.4 * np.sqrt(fc.smoothstep(0.5 + (fine_rim - 2.08) / 0.50)))[:, :, None]
        fill = np.array([254.5, 254.5, 254.5], dtype=np.float32)
        rgb = alpha[:, :, None] * rim + (fill - rim) * f[:, :, None]
        return fc.straight_rgba(np.concatenate([rgb, alpha[:, :, None] * 255.0], axis=2))

    if i < 3:
        r, w_soft, s_curv = [(3.64, 0.73, 3.2), (2.98, 0.1, 2.35), (2.96, 0.1, 2.35)][i]
        curvature = np.maximum(0.0, fc.gaussian_blur(d, 2.55) - d)
        alpha = fc.smoothstep(0.5 + (r - (d + curvature * s_curv)) / (2.0 * w_soft))
        fill = grad([
            [(8, 255, 246, 189), (20, 234, 211, 110), (33, 210, 167, 28)],
            [(11, 253, 251, 225), (32, 211, 193, 119)],
            [(11, 255, 255, 234), (32, 217, 199, 121)],
        ][i])
        rim = np.array([66, 48, 19] if i == 0 else [2, 0, 32], dtype=np.float32)
        rgb = alpha[:, :, None] * rim + (fill - rim) * f[:, :, None]
        return fc.straight_rgba(np.concatenate([rgb, alpha[:, :, None] * 255.0], axis=2))

    if i == 4:
        de = fc.subpixel_sdf(raster_lines(lambda ch: ch == "e"), float(scale))
        dm = fc.subpixel_sdf(raster_lines(lambda ch: ch != "e"), float(scale))
        alt = fc.smoothstep(0.5 + (dm - de) / 2.0)
        amount = fc.gaussian_blur(alt, 9.0)
        a = halo_field() * (1.0 - 0.065 * amount)
        fill = grad([(28, 133, 139, 141), (72, 121, 129, 132), (112, 104, 112, 114)]) - alt[:, :, None] * 9.0
        rc = np.array([235, 236, 237], dtype=np.float32) - alt[:, :, None] * 9.0
        gc = np.array([206, 243, 255], dtype=np.float32)
        gi = np.array([169, 175, 178], dtype=np.float32)
        fa = 0.75 + 0.25 * a
        rim = fc.smoothstep(0.5 + (3.05 - 0.27 * alt - d) / 0.42)
        shade = (1.0 - fc.smoothstep((d - 3.3) / 1.6)) * (1.0 - alt) + alt * fc.smoothstep((3.58 - d) / 0.57)
        boost = 0.29 * fc.smoothstep((7.15 - d) / 1.7) + 0.28 * fc.smoothstep((4.4 - d) / 1.35)
        a = a + (1.0 - a) * (boost * (1.0 - alt) + alt * fc.smoothstep((3.62 - d) / 0.58))
        glow = gc + (gi - gc) * shade[:, :, None]
        alpha = a * (1.0 - rim) + rim + f * (fa - 1.0)
        rgb = glow * (a * (1.0 - rim))[:, :, None] + rc * (rim - f)[:, :, None] + fill * (f * fa)[:, :, None]
        return fc.straight_rgba(np.concatenate([rgb, alpha[:, :, None] * 255.0], axis=2))

    gold = i in (5, 7, 9, 11)
    player = 7 <= i <= 10
    a = halo_field()
    top = 32 if player else (27 if i == 5 else 77)
    end = 116 if player else top + 90
    fill = grad([(top, 182, 112, 32), (end, 151, 46, 54)] if gold else [(top, 125, 125, 125), (end, 72, 72, 72)])
    rc = np.array([254, 242, 154] if gold else [229, 229, 229], dtype=np.float32)
    gc = np.array([255, 166, 82] if gold else [120, 53, 54], dtype=np.float32)
    gi = np.array([223, 141, 63] if gold else [115, 52, 37], dtype=np.float32)
    r, w_soft = ((2.13, 0.18) if gold else (2.14, 0.22)) if player else ((3.31, 0.18) if gold else (3.12, 0.18))
    fa = 0.8
    rim = fc.smoothstep(0.5 + (r - d) / (2.0 * w_soft))
    gl = 1.0 - fc.smoothstep((d - r) / 3.1)
    boost = 1.0 - fc.smoothstep((d - r) / (2.0 if player else 3.6))
    a = a + (1.0 - a) * boost * (0.42 if (not gold and not player) else 0.25)
    glow = gc + (gi - gc) * gl[:, :, None]
    alpha = a * (1.0 - rim) + rim + f * (fa - 1.0)
    rgb = glow * (a * (1.0 - rim))[:, :, None] + rc * (rim - f)[:, :, None] + fill * (f * fa)[:, :, None]
    return fc.straight_rgba(np.concatenate([rgb, alpha[:, :, None] * 255.0], axis=2))


# ---------------------------------------------------------------------------
# 6. Pickups, VS Player Bars & Bold HUD Badges (`4079.143-148`, `4098.12`, `4099.12-14`, `4082.9-10`, `4080.37/42/43`, `4064.6`)
# ---------------------------------------------------------------------------

def _pick_blur(a: np.ndarray, s: float, scale: int = 3) -> np.ndarray:
    return fc.gaussian_blur(a, s * scale) if s > 0.06 else a


def _pick_raster_glyph(contours: list, box: tuple[int, int, int, int], q: list[float],
                       scale: int = 3, stroke: tuple[float, float] | None = None) -> np.ndarray:
    x0, y0, x1, y1 = box
    w, h = (x1 - x0) * scale, (y1 - y0) * scale
    ox, oy, sx, sy, slant = q[:5]
    rsx = q[5] if len(q) > 5 else 0.0
    rsy = q[6] if len(q) > 6 else 0.0
    ysh = q[7] if len(q) > 7 else 0.0

    def draw_it(ctx: cairo.Context) -> None:
        ctx.translate(-x0, -y0)
        ctx.transform(cairo.Matrix(sx, ysh, -slant * sy, sy, ox, oy))
        fc.draw_contours(ctx, contours)

    surf = cairo.ImageSurface(cairo.FORMAT_A8, w, h)
    ctx = cairo.Context(surf)
    ctx.set_tolerance(0.015)
    ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    ctx.scale(scale, scale)
    ctx.save()
    draw_it(ctx)
    ctx.restore()
    ctx.fill_preserve()
    eff_rx = (stroke[0] if stroke else 0.0) + rsx
    eff_ry = (stroke[1] if stroke else 0.0) + rsy
    if abs(eff_rx) > 1e-4 or abs(eff_ry) > 1e-4:
        ctx.save()
        if eff_rx < 0 or eff_ry < 0:
            ctx.set_operator(cairo.OPERATOR_CLEAR)
        rx, ry = abs(eff_rx), abs(eff_ry)
        r = max(rx, ry)
        if r > 0:
            ctx.scale(rx / r if rx > 0 else 1.0, ry / r if ry > 0 else 1.0)
            ctx.set_line_join(cairo.LINE_JOIN_ROUND)
            ctx.set_line_width(2.0 * r)
            ctx.stroke()
        ctx.restore()
    stride = surf.get_stride()
    return np.frombuffer(surf.get_data(), np.uint8).reshape(h, stride)[:, :w].astype(np.float32) / 255.0


def _pick_poly_mask(polys: list, w: int, h: int, scale: int = 3) -> np.ndarray:
    def draw_fn(ctx: cairo.Context) -> None:
        for poly in polys:
            if not poly:
                continue
            ctx.move_to(float(poly[0][0]), float(poly[0][1]))
            for pt in poly[1:]:
                ctx.line_to(float(pt[0]), float(pt[1]))
            ctx.close_path()

    return fc.raster_a8(w * scale, h * scale, draw_fn, scale=float(scale), even_odd=False, tolerance=0.015)


def render_pickup_bar_hud(asset: str, text: str, scale: int = 3) -> Image.Image:
    data = fc.load_outline_data("pickups_bars_hud")
    spec = data["assets"][asset]
    fam = spec["family"]
    glyphs = data["faces"][fam]
    layout_rows = data["layouts"][spec["layout"]]
    chars = text.replace(" ", "").replace("\n", "")
    w_full, h_full = spec["size"]
    w, h = spec["active_size"]

    def compose(stroke: tuple[float, float] | None = None) -> np.ndarray:
        canvas = np.zeros((h * scale, w * scale), dtype=np.float32)
        for ch, q in zip(chars, layout_rows, strict=True):
            ct = glyphs[ch]
            pts = np.array([e[0] for c in ct for e in c["edges"]], dtype=np.float32)
            ox, oy, sx, sy, slant = q[:5]
            ysh = q[7] if len(q) > 7 else 0.0
            xs = ox + sx * pts[:, 0] - slant * sy * pts[:, 1]
            ys = oy + sy * pts[:, 1] + ysh * pts[:, 0]
            bx0 = max(0, int(xs.min()) - 7)
            by0 = max(0, int(ys.min()) - 7)
            bx1 = min(w, int(xs.max()) + 8)
            by1 = min(h, int(ys.max()) + 8)
            if bx1 <= bx0 or by1 <= by0:
                continue
            tile = canvas[by0 * scale : by1 * scale, bx0 * scale : bx1 * scale]
            g = _pick_raster_glyph(ct, (bx0, by0, bx1, by1), q, scale, stroke)
            tile += g * (1.0 - tile)
        return canvas

    def basis_grid(H: int, y_stops: list[float]) -> np.ndarray:
        ys = (np.arange(H, dtype=np.float32) + 0.5) / scale
        return np.array([np.interp(ys, y_stops, col) for col in np.eye(len(y_stops))], dtype=np.float32)

    f = compose()
    H = h * scale
    if fam == "pickup":
        p = spec["stroke"]
        st = compose(tuple(p[:2]))
        sigma, sc_alpha, dy = p[2:]
        v = _pick_blur(st, sigma, scale)
        alpha = np.clip((fc.shift_bilinear(v, scale * dy, 0.0) - 0.5) * sc_alpha + 0.5, 0.0, 1.0)
        rim, stops = spec["palette"]
        y_mod = (np.arange(H, dtype=np.float32) / scale) % spec["row_height"] + 0.5 / scale
        fg = fc.eval_gradient(y_mod, np.asarray(spec["gradient_y"], dtype=np.float32), np.asarray(stops, dtype=np.float32))
        rim_arr = np.asarray(rim, dtype=np.float32)[None, None, :]
        rgb = rim_arr + (fg - rim_arr) * f[:, :, None]
        img = Image.fromarray(np.clip(np.rint(np.concatenate([rgb, alpha[:, :, None] * 255.0], axis=2)), 0, 255).astype(np.uint8), "RGBA")
    elif fam == "vs_bar":
        frame = spec["frame"]
        out_m = _pick_poly_mask([frame["outer"]], w, h, scale)[:, :, None]
        body_m = _pick_poly_mask([frame["body"]], w, h, scale)[:, :, None]
        lip_m = _pick_poly_mask([frame["lip"]], w, h, scale)[:, :, None]
        yy = (np.arange(H, dtype=np.float32)[:, None, None] + 0.5) / scale
        ys_1d = (np.arange(H, dtype=np.float32) + 0.5) / scale
        upper_arr = np.asarray(frame["upper"], dtype=np.float32)
        lower_arr = np.asarray(frame["lower"], dtype=np.float32)
        upper_g = fc.eval_gradient(ys_1d, upper_arr[:, 0], upper_arr[:, 1:])
        lower_g = fc.eval_gradient(ys_1d, lower_arr[:, 0], lower_arr[:, 1:])
        edge_rgb = np.where(
            yy < 1, [253, 252, 249],
            np.where(yy < 2, frame["rim"], np.where(yy >= 28, [255, 255, 255], np.where(yy >= 27, frame["foot"], [241, 240, 242]))),
        ).astype(np.float32)
        ea = np.where(((yy >= 1) & (yy < 2)) | ((yy >= 27) & (yy < 28)), 99.0, 70.0).astype(np.float32)
        ba = np.where(yy < 4, frame["top"], np.where(yy >= 24, frame["bottom"], np.where(yy < 14, frame["side1"], frame["side2"]))).astype(np.float32)
        field = np.where(yy < 14, upper_g, lower_g)
        alpha_f = (out_m - body_m) * ea / 255.0 + body_m * (217.0 / 255.0)
        base = ((out_m - body_m) * ea * edge_rgb + ((body_m - lip_m) * ba + lip_m * field) * 217.0) / (255.0 * 255.0)

        sig, powr, lev, dx, dy, blur_s, con = spec["shadow"]
        sh_src = fc.shift_bilinear(_pick_blur(f, sig, scale), scale * dy, scale * dx)
        shade = (np.clip(sh_src * lev, 0.0, 1.0) ** powr)[:, :, None] * body_m
        fb = _pick_blur(f, blur_s, scale)
        g = np.clip(fb + con * fb * (1.0 - fb), 0.0, 1.0)[:, :, None]
        fg = (basis_grid(H, spec["steel_y"]).T @ np.asarray(spec["steel_rgb"], dtype=np.float32))[:, None, :] / 255.0
        pm_rgb = base * (1.0 - shade) * (1.0 - g) + g * fg
        pm_a = alpha_f + (1.0 - alpha_f) * (shade + g * (1.0 - shade))
        img = fc.straight_rgba(np.concatenate([pm_rgb * 255.0, pm_a * 255.0], axis=2))
    else:
        p = spec["stroke"]
        st = compose(tuple(p[:2]))

        def opacity_fn(st_arr, pp):
            _, _, sigma, gain, boost = pp[:5]
            a = _pick_blur(st_arr, sigma, scale)
            a = np.clip(a * (gain + boost * (1.0 - a)), 0.0, 1.0)
            if len(pp) > 5 and "coverage" not in spec:
                amount, dx, dy, bl = pp[5:9]
                sh = fc.shift_bilinear(_pick_blur(st_arr, bl, scale), scale * dy, scale * dx)
                a += np.clip(sh * amount, 0.0, 1.0) * (1.0 - a)
            return a

        if "coverage" not in spec:
            alpha = opacity_fn(st, p)
            c = np.asarray(spec["palette"], dtype=np.float32)
            bg = c[0][None, None, :]
            fg = fc.eval_gradient(
                (np.arange(H, dtype=np.float32) + 0.5) / scale,
                np.asarray(spec["gradient_y"], dtype=np.float32),
                c[1:],
            )
            rgb = bg + (fg - bg) * f[:, :, None]
            img = Image.fromarray(np.clip(np.rint(np.concatenate([rgb, alpha[:, :, None] * 255.0], axis=2)), 0, 255).astype(np.uint8), "RGBA")
        else:
            a0 = opacity_fn(st, p[:5])
            if len(p) > 5:
                b_a = _pick_blur(a0, p[5], scale)
                alpha = np.clip((b_a - 0.5) * p[6] + 0.5 + p[7], 0.0, 1.0)
            else:
                alpha = a0
            vsig, vgam, vcon, vexp = spec["coverage"][:4]
            vb = _pick_blur(f, vsig, scale)
            vc = _pick_blur(f, 0.39, scale)
            g = np.clip(vb * np.maximum(0.001, vc) ** (vgam - 1.0) + (vcon - 1.0) * vc * (1.0 - vc) * (vc - 0.5), 0.0, 1.0) ** vexp
            c = np.asarray(spec["palette"], dtype=np.float32)
            n_rim = len(spec["rim_y"])
            bg = (basis_grid(H, spec["rim_y"]).T @ c[:n_rim])[:, None, :]
            fg = (basis_grid(H, spec["gradient_y"]).T @ c[n_rim:])[:, None, :]
            rgb = bg + g[:, :, None] * (fg - bg)
            img = Image.fromarray(np.clip(np.rint(np.concatenate([rgb, alpha[:, :, None] * 255.0], axis=2)), 0, 255).astype(np.uint8), "RGBA")

    out = Image.new("RGBA", (w_full * scale, h_full * scale))
    out.paste(img, (0, 0))
    return out


# ---------------------------------------------------------------------------
# 7. HUD Gothic Digits (`4079.52/53/78`, `4060.28`, `4080.50-52`, `4081.6`, `4085.166`)
# ---------------------------------------------------------------------------

def _hud_apply_grid(ch: str, raw_contours: list, item: dict) -> list:
    # Pack on-curve & off-curve points, snap unique x/y anchors, rebuild handles identically to hud.py
    s = []
    pts = []
    for c in raw_contours:
        row = []
        for e in c["edges"]:
            start = len(pts)
            pts.extend(e)
            row.append((start, len(pts)))
        s.append(row)
    orig = np.asarray(pts, dtype=np.float64)
    on = np.array([a for row in s for a, _ in row], dtype=np.int32)
    anchors = orig[on].copy()
    for ax, key in enumerate(("x", "y")):
        uniq = np.unique(anchors[:, ax])
        anchors[:, ax] = np.asarray(item[key], dtype=np.float64)[np.searchsorted(uniq, anchors[:, ax])]
    z = orig.copy()
    z[on] = anchors
    idx_list, st_list, en_list, rat_list, diag_list = [], [], [], [], []
    for row in s:
        for j, (a, b) in enumerate(row):
            if b - a == 1:
                continue
            e_idx = row[(j + 1) % len(row)][0]
            for pt_i, k, l in ((a + 1, a, e_idx), (a + 2, e_idx, a)):
                idx_list.append(pt_i)
                st_list.append(k)
                en_list.append(l)
                d = orig[l] - orig[k]
                rat_list.append(np.divide(orig[pt_i] - orig[k], d, out=np.zeros(2), where=d != 0))
                diag_list.append(ch == "2" and k in (s[0][5][0], s[0][11][0]))
    if idx_list:
        idx_arr = np.array(idx_list, dtype=np.int32)
        st_arr = np.array(st_list, dtype=np.int32)
        en_arr = np.array(en_list, dtype=np.int32)
        ratios = np.asarray(rat_list, dtype=np.float64).reshape(-1, 2)
        diag = np.array(diag_list, dtype=bool)
        adjust = ((ratios > 0) & (ratios < 1)).all(axis=1)
        ratios[~adjust] *= np.asarray(item["tension"], dtype=np.float64)
        vec = ratios * (z[en_arr] - z[st_arr])
        if diag.any():
            sc = np.ptp(anchors, axis=0) / np.ptp(orig[on], axis=0)
            vec[diag] = (orig[idx_arr[diag]] - orig[st_arr[diag]]) * sc
        z[idx_arr] = z[st_arr] + vec
    return [{"edges": [z[a:b].tolist() for a, b in row]} for row in s]


def _hud_smooth_glow(a: np.ndarray, scale: int = 3) -> np.ndarray:
    t = np.repeat(np.repeat(a, scale, 0), scale, 1).astype(np.float32)
    cap = float(a.max())
    if cap <= 0.0:
        return t
    for _ in range(4):
        # Nearest-border Gaussian blur (sigma=0.82)
        rad = 4
        x = np.arange(-rad, rad + 1, dtype=np.float32)
        k = np.exp(-0.5 * (x / 0.82) ** 2)
        k /= k.sum()
        px = np.pad(t, ((0, 0), (rad, rad)), mode="edge")
        tmp = np.zeros_like(t)
        for i, w in enumerate(k):
            tmp += w * px[:, i : i + t.shape[1]]
        py = np.pad(tmp, ((rad, rad), (0, 0)), mode="edge")
        t = np.zeros_like(t)
        for i, w in enumerate(k):
            t += w * py[i : i + tmp.shape[0], :]
        avg = fc.box_downsample(t, scale)
        need = a - avg
        amount = need / np.maximum(np.where(need > 0, cap - avg, avg), 1e-6)
        rate = np.repeat(np.repeat(amount, scale, 0), scale, 1)
        t += np.where(rate > 0, (cap - t) * rate, t * rate)
    return t


def render_hud_gothic(asset: str, scale: int = 3) -> Image.Image:
    data = fc.load_outline_data("hud_gothic")
    spec = data["assets"][asset]
    w, h = spec["cell_width"], spec["cell_height"]
    pr = spec["paint"]
    grid = data["grids"][spec["grid"]]
    paths = {ch: _hud_apply_grid(ch, data["glyphs"][ch], item) for ch, item in grid.items()}

    def grad_01(stops_list):
        ys = np.arange(h * scale, dtype=np.float32) / scale + 0.5 / scale
        tab = np.asarray(stops_list, dtype=np.float32)
        return fc.eval_gradient(ys, tab[:, 0], tab[:, 1:]) / 255.0

    fc_rgb = grad_01(pr["stops"])
    if "rim_stops" in pr:
        bg_rgb = grad_01(pr["rim_stops"])
        outer_rgb = grad_01(pr["outer_stops"])
    else:
        bg_rgb = outer_rgb = np.asarray(pr["rim_rgb"], dtype=np.float32)[None, None, :] / 255.0

    q = pr["glow"]
    r = float(pr["radius"])
    kernel = None
    if q:
        yy, xx = np.abs(np.mgrid[-4:5, -4:5])
        ring = np.maximum(yy, xx)
        kernel = np.asarray(q[1:-2], dtype=np.float32)[ring * (ring + 1) // 2 + np.minimum(yy, xx)]

    def edge_prof(z: np.ndarray, a_p: float, b_p: float) -> np.ndarray:
        if a_p == 0.0 and b_p == 0.0:
            return z
        d = fc.gaussian_blur(z, 1.05)
        return np.clip(z + d * (1.0 - d) * (a_p + b_p * (d - 0.5)), 0.0, 1.0)

    a_p, b_p, ra, rb, ga, gb = pr["edge"]
    tiles = []
    for ch in spec["slots"]:
        if ch is None:
            tiles.append(np.zeros((h * scale, w * scale, 4), dtype=np.float32))
            continue
        ct = paths[ch]
        c = fc.raster_a8(
            w * scale, h * scale, lambda ctx, ct=ct: fc.draw_contours(ctx, ct),
            scale=float(scale), even_odd=True, antialias=cairo.ANTIALIAS_BEST,
        )
        f = edge_prof(c, a_p, b_p)
        if r:
            rim_raw = fc.raster_a8(
                w * scale, h * scale, lambda ctx, ct=ct: fc.draw_contours(ctx, ct),
                scale=float(scale), stroke=r, even_odd=True, antialias=cairo.ANTIALIAS_BEST,
            )
            rim = edge_prof(rim_raw, ra, rb)
        else:
            rim = f
        if q and kernel is not None:
            c1 = fc.box_downsample(c, scale)
            resp = np.clip(c1 + c1 * (1.0 - c1) * (ga + gb * (c1 - 0.5)), 0.0, 1.0)
            field = _convolve_2d_small(resp, kernel)
            if "falloff" in pr:
                lev = np.interp(field, pr["falloff"][0], pr["falloff"][1]).astype(np.float32)
            else:
                lev = np.minimum(np.maximum(field, 0.0) ** q[-2], q[-1]).astype(np.float32)
            glow = _hud_smooth_glow(lev, scale) * (1.0 - rim)
        else:
            glow = np.zeros_like(c)
        pm = np.dstack([
            (fc_rgb - bg_rgb) * f[:, :, None] + bg_rgb * rim[:, :, None] + outer_rgb * glow[:, :, None],
            rim + glow,
        ])
        pm[:, -1] *= 1.0 - scale * (1.0 - float(pr["right"]))
        tiles.append(pm)

    v = np.hstack(tiles)
    a = v[:, :, 3:4]
    rgb = v[:, :, :3] / np.maximum(a, 1e-7)
    rgba = np.concatenate([rgb, a], axis=2) * 255.0
    return Image.fromarray(np.clip(np.rint(rgba), 0, 255).astype(np.uint8), "RGBA")


# ---------------------------------------------------------------------------
# 8. Pure-Text Stock Badges (`4077.29`, `4074.7/8`, `4094.11-13`, `4085.1`, `4079.180`, `4085.2`)
# ---------------------------------------------------------------------------

def render_stock_badge(asset: str, text: str, scale: int = 3) -> Image.Image:
    data = fc.load_outline_data("stock_badges")
    key = "4085.1" if asset == "4079.180" else asset
    spec = data["assets"][key]
    glyphs = data["faces"][spec["face"]]
    w, h = spec["size"]
    l, t, r_b, b = spec["crop"]
    x0 = max(0, l // 4 * 4 - 4)
    y0 = max(0, t // 4 * 4 - 4)
    x1 = min(w, ((r_b + 3) // 4 + 1) * 4)
    y1 = min(h, ((b + 3) // 4 + 1) * 4)
    bw, bh = (x1 - x0) * scale, (y1 - y0) * scale
    chars = text.replace(" ", "")

    c = np.zeros((bh, bw), dtype=np.float32)
    for ch, pl in zip(chars, spec["placements"], strict=True):
        px, py, sx, sy, sl, rx, ry = pl
        ct = glyphs[ch]
        surf = cairo.ImageSurface(cairo.FORMAT_A8, bw, bh)
        ctx = cairo.Context(surf)
        ctx.set_antialias(cairo.ANTIALIAS_BEST)
        ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        ctx.scale(scale, scale)
        ctx.save()
        ctx.translate(px - x0 + sl * (14.0 - py), py - y0)
        ctx.transform(cairo.Matrix(sx, 0.0, -sl * sy, sy, 0.0, 0.0))
        fc.draw_contours(ctx, ct)
        ctx.restore()
        if rx > 0.0 or ry > 0.0:
            ctx.fill_preserve()
            ctx.set_line_join(cairo.LINE_JOIN_ROUND)
            ctx.scale(max(0.001, rx), max(0.001, ry))
            ctx.set_line_width(2.0)
            ctx.stroke()
        else:
            ctx.fill()
        stride = surf.get_stride()
        g = np.frombuffer(surf.get_data(), np.uint8).reshape(bh, stride)[:, :bw].astype(np.float32) / 255.0
        c = np.maximum(c, g)

    # Anti-aliased multi-isocontour signed EDT (matching coats.py)
    d_parts = []
    for thresh in (0.1, 0.3, 0.5, 0.7, 0.9):
        bm = c >= thresh
        d_out = fc.edt_2d(~bm)[0] if bm.any() else np.full_like(c, float(max(bh, bw)))
        d_in = fc.edt_2d(bm)[0] if (~bm).any() else np.full_like(c, float(max(bh, bw)))
        d_parts.append((d_out - d_in + thresh - 0.5) / float(scale))
    d = np.mean(d_parts, axis=0).astype(np.float32)

    gy = spec["gradient_y"]
    n = 12 + 3 * len(gy)
    q_all = spec["paint"]
    q = q_all[:n]
    tail = q_all[n : n + 6]
    gamma, contrast, edge_k, cut, tilt, soften = tail if len(tail) == 6 else [1.0, 1.0, 0.26, 0.0, 0.0, 0.0]
    radius, soft, alpha_r, sig, gain, cap, dil, expo, blur_s = q[:9]
    bg = np.asarray(q[9:12], dtype=np.float32)
    if blur_s > 0.01:
        c = fc.gaussian_blur(c, blur_s * scale)
    if gamma != 1.0 or contrast != 1.0:
        dens = fc.gaussian_blur(c, 1.05)
        c = np.clip(c * np.maximum(dens, 0.001) ** (gamma - 1.0) + (contrast - 1.0) * dens * (1.0 - dens) * (dens - 0.5), 0.0, 1.0)
    a = c
    if radius > 0:
        w_rim = fc.smoothstep(0.5 + (radius - d) / (2.0 * soft)) * alpha_r
        a = c + (1.0 - c) * w_rim
        if key in ("4094.11", "4094.12", "4094.13"):
            f_rep = fc.box_downsample(c, scale).repeat(scale, 0).repeat(scale, 1)
            knock = 1.0 - edge_k * f_rep * (1.0 - f_rep)
            a = a * knock
            c = c * knock
    if sig > 0:
        src = np.clip(0.5 + (dil - d) * scale, 0.0, 1.0) if dil else c
        halo = np.clip((fc.gaussian_blur(src, sig * scale) - cut) * gain, 0.0, 1.0) ** expo
        glow = np.minimum(halo, cap) * (1.0 - a)
    else:
        glow = np.zeros_like(a)

    ys = np.linspace(y0, y1, bh, endpoint=False, dtype=np.float32) + 0.5 / scale
    stops_rgb = np.asarray(q[12:], dtype=np.float32).reshape(-1, 3)
    fc_rgb = fc.eval_gradient(ys, np.asarray(gy, dtype=np.float32), stops_rgb)
    if tilt:
        bg_arr = bg + tilt * np.clip((13.0 - ys) / 7.0, 0.0, 1.0)[:, None, None] * np.array([-1.0, 1.0, 1.0], dtype=np.float32)
    else:
        bg_arr = bg[None, None, :]
    pm_rgb = c[:, :, None] * (fc_rgb - bg_arr) + a[:, :, None] * bg_arr + glow[:, :, None] * bg_arr
    pm_a = (a + glow) * 255.0
    pm = np.concatenate([pm_rgb, pm_a[:, :, None]], axis=2)
    if soften > 0:
        for ch_i in range(4):
            pm[:, :, ch_i] = fc.gaussian_blur(pm[:, :, ch_i], soften * scale)
    img = fc.straight_rgba(pm)
    out = Image.new("RGBA", (w * scale, h * scale))
    out.paste(img, (x0 * scale, y0 * scale))
    return out


# ---------------------------------------------------------------------------
# 9. Simple Geometric Badges & PC Keycaps (`4079.149-150`, `4079.46-48`, `4079.00-16`)
# ---------------------------------------------------------------------------

def _sb_octagon(l: float, t: float, r: float, b: float, k: float) -> list[tuple[float, float]]:
    return [(l + k, t), (r - k, t), (r, t + k), (r, b - k), (r - k, b), (l + k, b), (l, b - k), (l, t + k)]


def _sb_mask(wh: tuple[int, int], paths: list, scale: int = 3, stroke: float = 0.0) -> np.ndarray:
    w, h = wh
    return fc.raster_a8(
        w * scale, h * scale,
        lambda ctx: fc.draw_simple_paths(ctx, paths),
        scale=float(scale), stroke=stroke, even_odd=True, tolerance=0.015,
    )


def _sb_grad(t: np.ndarray, stops: list[float]) -> np.ndarray:
    return np.stack([np.interp(t, stops, v) for v in np.eye(len(stops))], axis=-1).astype(np.float32)


def _sb_keycap_bg(w_cap: int, key_colors: dict, scale: int = 3) -> np.ndarray:
    wh = (32 if w_cap == 30 else 64, 32)
    yy, xx = np.mgrid[: wh[1] * scale, : wh[0] * scale]
    x = (xx + 0.5) / scale
    y = (yy + 0.5) / scale
    u = np.minimum(x, w_cap - x)
    mid = w_cap / 2.0
    top = [(0, 5), (3.5, 1.5)]
    if w_cap == 30:
        top += [(4.7, 0.66), (6.5, 0.38), (14, 0.68), (15, 0.82), (16, 0.68), (23.5, 0.38), (25.3, 0.7), (26.5, 1.5)]
    else:
        top += [(4.5, 1.72), (6.5, 1), (11, 0.58), (16, 0.76), (24, 1), (36, 1), (44, 0.76), (49, 0.68), (53.5, 1), (55.5, 1.72), (56.5, 1.5)]
    a = _sb_mask(wh, [top + [(w_cap, 5), (w_cap, 30), (0, 30)]], scale)
    layers = []

    def facet(poly, t_coord, *stops, opacity=1.0):
        z = _sb_mask(wh, [poly], scale) if poly is not None else np.ones_like(x, dtype=np.float32)
        layers.append((z * opacity, t_coord, stops))

    facet(None, u, 0, 1.5, 2.5, 3.5, 4.5, 5.5, mid)
    for side in (0, 1):
        def face(poly, t_coord, *stops):
            if side:
                poly = [(w_cap - px, py) for px, py in poly]
            facet(poly, t_coord, *stops)

        face([(0, 0), (5, 0), (5, 24), (0, 29)], u, 0.5, 1.5, 2.5, 3.5, 4.5)
        face([(0, 15), (5, 15), (5, 23.5), (0, 24)], u, 0.5, 1.5, 2.5, 3.5, 4.5)
        m, t_c, g = layers.pop()
        layers.append((m * np.interp(y, [15, 20], [0, 1]), t_c, g))
    facet([(0, 28), (3.5, 23), (w_cap - 3.5, 23), (w_cap, 28), (w_cap, 30), (0, 30)], y, 23, 24.5, 25.5, 26.5, 27.5, 28.5, 29.5)
    facet([(4, 23), (w_cap - 4, 23), (w_cap - 4, 28), (4, 28)], y, 23.5, 24.5, 25.5, 26.5, 27.5)
    facet([(4, 23), (w_cap - 4, 23), (w_cap - 4, 28), (4, 28)], y, 23.5, 24.5, 25.5, 26.5, 27.5, opacity=np.interp(u, [mid * 0.25, mid * 0.73], [0, 1]))
    for side in (0, 1):
        def face(poly, t_coord, *stops):
            if side:
                poly = [(w_cap - px, py) for px, py in poly]
            facet(poly, t_coord, *stops)

        face([(0, 23.5), (3, 23.5), (4, 24), (4, 27.8), (1, 30), (0, 30)], u + 0.62 * y, 15, 16, 17, 18, 19, 20, 22)
        face([(0, 23.5), (3.4, 23.5), (4, 24), (4, 27.8), (0, 29)], u + 0.63 * y, 15, 16, 17, 17.7, 18.5, 19, 20, 21, 22)
        face([(2.3, 23.9), (3, 22), (4.3, 22), (4.3, 24.6)], u, 2, 3.5, 4.5)
    facet([(4, 3), (w_cap - 4, 3), (w_cap - 4, 24), (4, 24)], u, 4.5, 5.5, mid * 0.6, mid * 0.85, mid)
    for r_side in (False, True):
        l_s, h_s = (mid, w_cap - 4) if r_side else (4, mid)
        facet([(l_s, 3), (h_s, 3), (h_s, 24), (l_s, 24)], u, 4.5, 5.5, mid * 0.55, mid * 0.85, mid, opacity=np.interp(u, [mid - 3, mid], [1, 0]))
        if w_cap == 30:
            facet([(l_s, 6), (h_s, 6), (h_s, 18), (l_s, 18)], u, 4.5, 5.5, 9, 15,
                  opacity=np.interp(y, [6, 10, 14, 18], [0, 1, 1, 0]) * np.interp(u, [10, 15], [1, 0]))
    facet([(4, 17), (w_cap - 4, 17), (w_cap - 4, 24), (4, 24)], u, 4, 6, mid * 0.65, mid, opacity=np.interp(y, [17, 21], [0, 1]))
    facet([(2, 1), (4, 0), (w_cap - 4, 0), (w_cap - 2, 1), (w_cap - 4, 3), (4, 3)], y, 0, 1.5, 2.5)
    facet([(5, 2), (w_cap - 5, 2), (w_cap - 5, 3), (5, 3)], u, 5, 8, mid)
    for side in (0, 1):
        def face(poly, t_coord, *stops):
            if side:
                poly = [(w_cap - px, py) for px, py in poly]
            facet(poly, t_coord, *stops)

        face([(0, 4), (3, 1), (6, 0), (7, 1), (5, 3), (4, 4)], u, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5)
    d_c = 0.22 if w_cap == 30 else 0.6
    q_c = 7.5 if w_cap == 30 else 9.5
    p_rim = [
        (3.35, 19.5),
        (4.25, 22.9, q_c - 2, 22.35, q_c, 22.95),
        (mid - 2, 23 + d_c, mid - 1, 23 + d_c, mid, 23 + d_c),
        (mid + 1, 23 + d_c, mid + 2, 23 + d_c, w_cap - q_c, 22.95),
        (w_cap - q_c + 2, 22.35, w_cap - 4.25, 22.9, w_cap - 3.35, 19.5),
        (w_cap - 3, 23.9), (w_cap - q_c, 24),
        (w_cap - 1.35 * q_c, 24.1, mid + 4, 24.45 + d_c, mid, 24.45 + d_c),
        (mid - 4, 24.45 + d_c, 1.35 * q_c, 24.1, q_c, 24),
        (3, 23.9),
    ]
    facet(p_rim, u, 3.5, 5, q_c, mid * 0.8, mid)
    for r_side in (False, True):
        l_s, h_s = (w_cap - 4, w_cap - 3) if r_side else (3, 4)
        facet([(l_s, 19), (h_s, 19), (h_s, 24), (l_s, 24)], y, 19, 21, 23.5)

    left = a.copy()
    basis = []
    for m, t_c, stops in layers[::-1]:
        for j, _ in enumerate(stops):
            basis.append(left * m * np.interp(t_c, stops, np.eye(len(stops))[j]))
        left *= 1.0 - m
    B = np.stack(basis, axis=-1).astype(np.float32)
    C = np.asarray(key_colors[str(w_cap)], dtype=np.float32)
    return np.dstack([B @ C, a * 255.0])


def _sb_place(ps: list, box: list[float]) -> list:
    bx, by, bw, bh = box
    out = []
    for contour in ps:
        row = []
        for seg in contour:
            row.append([v * bw + bx if idx % 2 == 0 else v * bh + by for idx, v in enumerate(seg)])
        out.append(row)
    return out


def _sb_unit(ps: list) -> list:
    pts = np.array([[seg[k], seg[k + 1]] for c in ps for seg in c for k in range(0, len(seg), 2)], dtype=np.float64)
    x0, y0 = pts.min(axis=0)
    w, h = np.ptp(pts, axis=0)
    return _sb_place(ps, [-x0 / w, -y0 / h, 1.0 / w, 1.0 / h])


def render_simple_badge(asset: str, text: str, scale: int = 3) -> Image.Image:
    data = fc.load_outline_data("simple_badges")
    spec = data["assets"][asset]
    item = int(asset.split(".")[1])
    fam = {
        "PilotPlayer": "player",
        "PilotOfficer": "officer",
        "PilotKey": "key",
        "PilotPad": "pad",
    }.get(spec["family"], spec["family"])
    face = {ch: _sb_unit(ps) for ch, ps in data["faces"][fam].items()}
    ps = [p for ch, box in zip(text, spec["layout"], strict=True) for p in _sb_place(face[ch], box)]

    if item in (149, 150):
        wh = (64, 32)
    elif item in (46, 47, 48):
        wh = (64, 64)
    elif item in (0, 2, 13):
        wh = (32, 32)
    else:
        wh = (64, 32)

    yy, xx = np.mgrid[: wh[1] * scale, : wh[0] * scale]
    x = (xx + 0.5) / scale
    y = (yy + 0.5) / scale
    f = _sb_mask(wh, ps, scale)
    style = spec["style"]
    colors = spec["colors"]

    if fam == "key":
        w_cap = 30 if wh[0] == 32 else 60
        bg = _sb_keycap_bg(w_cap, data["key_colors"], scale)
        pm = bg * (1.0 - f[:, :, None]) + np.array([247, 247, 249, 255], dtype=np.float32) * f[:, :, None]
        return fc.straight_rgba(pm)

    if fam == "player":
        a = _sb_mask(wh, [_sb_octagon(0, 0, 56, 28, 5.6)], scale)
        panel = _sb_mask(wh, [_sb_octagon(3, 3, 53, 25, 5)], scale)
        shine = _sb_mask(wh, [[(8, 0), (48, 0), (48, 1), (8, 1)], [(8, 25), (48, 25), (48, 26), (8, 26)]], scale)
        if item == 149:
            extra = [
                [(0, 8), (1, 8), (1, 20), (0, 20)], [(53, 8), (54, 8), (54, 20), (53, 20)],
                [(0, 5.6), (5.6, 0), (8, 0), (8, 1), (1, 8), (0, 8)],
                [(48, 25), (53, 20), (54, 20), (54, 21), (49, 26), (48, 26)],
            ]
        else:
            extra = [
                [(2, 8), (3, 8), (3, 20), (2, 20)], [(55, 8), (56, 8), (56, 20), (55, 20)],
                [(2, 8), (8, 2), (8, 3), (3, 8)],
                [(48, 0), (50.4, 0), (56, 5.6), (56, 8), (55, 8), (48, 1)],
                [(2, 20), (3, 20), (8, 25), (8, 26), (7, 26), (2, 21)],
            ]
        shine = np.minimum(1.0, shine + _sb_mask(wh, extra, scale))
        diag = ((x < 8) | (x > 48)) & ((y < 8) | (y > 20))
        edge_d = np.minimum.reduce([x - 3, 53 - x, y - 3, 25 - y, (np.minimum(x, 56 - x) + np.minimum(y, 28 - y) - 11) / 1.414])
        rim = (1.0 - panel) * a
        B = np.stack([rim * (1 - shine) * (~diag), rim * shine * (~diag), rim * diag * (1 - shine), rim * diag * shine], axis=-1)
        r_s, s_s, g_s = style
        shade = np.clip(fc.gaussian_blur(_sb_mask(wh, ps, scale, stroke=r_s), s_s * scale) * g_s, 0.0, 1.0)
        B = np.concatenate([B, _sb_grad(edge_d, [0, 1.5, 4.5, 8]) * (panel * (1 - shade))[:, :, None], (panel * shade)[:, :, None]], axis=-1)
        B = np.concatenate([B * (1 - f)[:, :, None], _sb_grad(y, [6, 14, 22]) * f[:, :, None]], axis=-1)
        pm = np.dstack([B @ np.asarray(colors, dtype=np.float32), a * 255.0])
        return fc.straight_rgba(pm)

    if fam == "officer":
        a = _sb_mask(wh, [_sb_octagon(4.2, 4.2, 44.8, 44.8, 11.4)], scale)
        inner = _sb_mask(wh, [_sb_octagon(5, 5, 44, 44, 10.68)], scale)
        top_m = _sb_mask(wh, [[(15.3, 5), (33.7, 5), (32.9, 7), (16.1, 7)]], scale)
        diag_m = _sb_mask(wh, [[(4, 16), (15.3, 4.7), (16.45, 6.65), (5, 18.1)], [(45, 16), (33.7, 4.7), (32.55, 6.65), (44, 18.1)]], scale)
        bright = np.minimum(1.0, diag_m + top_m)
        base = inner * (1.0 - bright)
        B0 = np.stack([a - inner, base * np.clip(44 - y, 0, 1), base * np.maximum(0, y - 43), inner * bright * (y < 6), inner * bright * (y >= 6) * (1 - diag_m), inner * bright * diag_m * (y >= 6)], axis=-1)
        rc = _sb_grad(y, [14, 21, 30, 36])
        fc_g = _sb_grad(y, [14, 18, 22, 26, 30, 34, 36])
        faces_m = []
        for ch, box, rim_spec in zip(text, spec["layout"], spec["rims"], strict=True):
            ch_ps = _sb_place(face[ch], box)
            rad, dx, dy = rim_spec
            faces_m.append((_sb_mask(wh, ch_ps, scale), _sb_mask(wh, _sb_place(ch_ps, [dx, dy, 1.0, 1.0]), scale, stroke=rad)))
        F = np.maximum.reduce([fv for fv, _ in faces_m])
        R = np.maximum(F, np.maximum.reduce([rv for _, rv in faces_m]))
        r_sum = np.maximum(sum(rv for _, rv in faces_m), 1e-4)
        parts = [B0 * (1.0 - R)[:, :, None]]
        for fv, rv in faces_m:
            parts.append(rc * (np.maximum(0.0, rv - F) * R / r_sum)[:, :, None])
            parts.append(fc_g * fv[:, :, None])
        B = np.concatenate(parts, axis=-1)
        alpha = a + (1.0 - a) * R
        B = B * (alpha / np.maximum(B.sum(axis=2), 1e-6))[:, :, None]
        pm = np.dstack([B @ np.asarray(colors, dtype=np.float32), alpha * 255.0])
        return fc.straight_rgba(pm)

    # Pad text layer only (caller composites over stock pad icon pixels on the right/left)
    r_s, s_s, g_s = style
    a = np.maximum(f, np.clip(fc.gaussian_blur(_sb_mask(wh, ps, scale, stroke=r_s), s_s * scale) * g_s, 0.0, 1.0))
    B = np.stack([a - f, f], axis=-1)
    pm = np.dstack([B @ np.asarray(colors, dtype=np.float32), a * 255.0])
    return fc.straight_rgba(pm)


# ---------------------------------------------------------------------------
# 10. Kingdom Emblems & VS Mode Titles (`4061.0-7`, `4077.10-14`, `4100.0-3`)
# ---------------------------------------------------------------------------

def render_emblem_vs(asset: str, text: str, scale: int = 3) -> Image.Image:
    data = fc.load_outline_data("emblems_vs")
    spec = data["assets"][asset]
    glyphs = data["faces"][spec["face"]]
    cw, ch = spec["canvas"]
    aw, ah = spec["active"]
    chars = text.replace(" ", "")
    lay = spec["layout"]
    p = spec["paint"]

    def cov_for(subset_indices: list[int], radii: list[float]) -> list[np.ndarray]:
        surf = cairo.ImageSurface(cairo.FORMAT_A8, aw * scale, ah * scale)
        ctx = cairo.Context(surf)
        ctx.set_tolerance(0.015)
        ctx.scale(scale, scale)
        for idx in subset_indices:
            g = lay[idx]
            ox, oy = g["origin"]
            sx, sy = g["scale"]
            fc.draw_contours_transformed(ctx, glyphs[chars[idx]], lambda p: (p[0] * sx + ox, p[1] * sy + oy))
        ctx.fill_preserve()
        stride = surf.get_stride()
        grab = lambda: np.frombuffer(surf.get_data(), np.uint8).reshape(ah * scale, stride)[:, : aw * scale].astype(np.float32) / 255.0
        f_cov = grab()
        res = [f_cov]
        for rad in radii:
            ctx.set_operator(cairo.OPERATOR_CLEAR)
            ctx.paint()
            ctx.set_operator(cairo.OPERATOR_OVER)
            ctx.set_line_join(cairo.LINE_JOIN_ROUND)
            ctx.set_line_width(2.0 * abs(rad))
            ctx.stroke_preserve()
            if rad > 0:
                ctx.fill_preserve()
                res.append(grab())
            else:
                res.append(f_cov * (1.0 - grab()))
        return res

    r_rim, op, rg, sg, og = p["rim"]
    all_idx = list(range(len(chars)))
    f, solid, haze = cov_for(all_idx, [r_rim, rg or 3.0])
    rim = solid * op
    if rg:
        rim += (1.0 - solid) * np.minimum(op, fc.gaussian_blur(haze, sg * scale) * og)

    ys = (np.arange(ah * scale, dtype=np.float32) + 0.5) / scale

    def eval_st(st_list):
        st = np.asarray(st_list, dtype=np.float32)
        return fc.eval_gradient(ys, st[:, 0], st[:, 1:])

    fill = np.broadcast_to(eval_st(p["gradients"][0]), (*f.shape, 3)).copy()
    if len(p["gradients"]) > 1:
        for idx, grp in enumerate(p["group"]):
            if grp:
                m = cov_for([idx], [])[0] > 0
                fill = np.where(m[:, :, None], eval_st(p["gradients"][grp]), fill)
    if p["inner_shadow"]:
        sigma, gain, shade = p["inner_shadow"]
        fill = fill - (fill - shade) * (gain * (1.0 - fc.gaussian_blur(f, sigma * scale))[:, :, None])

    a = rim * (1.0 - f) + f
    rgb = 255.0 * (a - f)[:, :, None] + f[:, :, None] * fill
    img = fc.straight_rgba(np.concatenate([rgb, a[:, :, None] * 255.0], axis=2))
    out = Image.new("RGBA", (cw * scale, ch * scale))
    out.paste(img, (0, 0))
    return out


# ---------------------------------------------------------------------------
# 11. MenuSans FF (Stage Select strips + ALL 69 Wave 2 MenuSans items)
# ---------------------------------------------------------------------------

def _menusans_spread(ink: np.ndarray, halo_spec: dict | None) -> np.ndarray:
    if not halo_spec:
        return ink
    q = np.asarray(halo_spec["kernel_quadrant"], dtype=np.float64)
    k = np.pad(q, ((len(q) - 1, 0), (len(q) - 1, 0)), mode="reflect")
    blur = fc.fft_convolve_same(ink, k)
    if "response" in halo_spec:
        resp = halo_spec["response"]
        z = np.interp(blur, np.linspace(0.0, 1.0, len(resp)), resp).astype(np.float32)
    else:
        z = np.where(blur < 1e-7, 0.0, np.clip(blur, 0.0, 1.0) ** halo_spec["power"]).astype(np.float32)
    return np.maximum(ink, z)


def _menusans_typeset_stage(data: dict, text: str, w: int = 512, h: int = 64) -> dict:
    """Fallback typesetter using `menusans_ff` stage cut advances for WO1/Z-only stage strips."""
    glyphs = data["cuts"]["stage"]
    U = float(data["units_per_design_unit"])
    space_adv = float(glyphs[" "]["advance"]) / U
    xs: list[float] = []
    pen = 0.0
    for ch in text:
        if ch == " ":
            pen += space_adv
            continue
        xs.append(pen)
        pen += float(glyphs[ch]["advance"]) / U
    max_room = float(w - 18)
    sx = min(1.0, max_room / max(1.0, pen))
    return {
        "profile": "stage.stage",
        "clip": [0, 0, w, h],
        "sx": sx,
        "sy": 1.0,
        "shear": 0.20,
        "baseline": 29.0,
        "origins": [8.0 + x * sx for x in xs],
    }


def _scenario_line(line: dict, width: int, height: int) -> dict:
    """The scenario heading is assembled from separate sprites in a 35px row.
    The title sprite starts two pixels above the metadata sprites. Individual
    donor fits include raster rounding that would move the line on selection.
    """
    profile = line["profile"]
    if profile == "stage.stage":
        return dict(line, baseline=29, clip=[0, 0, width, height])
    if not profile.startswith(("w2.tag.", "w2.chap.")):
        return line

    top = line["line"] * 35
    layout = dict(line, baseline=top + 27, clip=[0, top, width, top + 35], sy=0.96, shear=0.12)
    if profile.startswith("w2.chap."):
        layout.pop("baselines", None)
        # Shared advances for the prefix and a fixed start for the number.
        prefix = [2, 18, 30.5, 43.5, 55, 64.5, 77.5]
        digits = [93.5, 104] if len(line["origins"]) == 9 else [93.5]
        layout.update(sx=0.85, origins=prefix + digits)
    elif profile.startswith("w2.tag.x_"):
        layout.update(sx=0.85, origins=[1.5, 14])
    return layout


def render_menusans_ff(asset: str, text: str, scale: int = 3, *,
                       size: tuple[int, int] | None = None,
                       profile: str | None = None) -> Image.Image:
    data = fc.load_outline_data("menusans_ff")
    pad = int(data["padding"])
    p_px = pad * scale
    U = float(data["units_per_design_unit"])
    base_y = float(data["baseline"])
    lines_text = text.split("\n")

    asset_spec = data["assets"].get(asset)
    if asset_spec is not None and len(asset_spec["lines"]) == len(lines_text) and all(
        len(t.replace(" ", "")) == len(ln["origins"])
        for t, ln in zip(lines_text, asset_spec["lines"], strict=True)
    ):
        w, h = size or tuple(asset_spec["canvas"])
        lines_spec = asset_spec["lines"]
    else:
        w, h = size or (512, 64)
        lines_spec = [_menusans_typeset_stage(data, lines_text[0], w, h)]
        if profile:
            lines_spec[0]["profile"] = profile

    out = np.zeros((h * scale, w * scale, 4), dtype=np.float32)
    for lspec, ltxt in zip(lines_spec, lines_text, strict=True):
        lspec = _scenario_line(lspec, w, h)
        st = data["profiles"][lspec["profile"]]
        glyphs = data["cuts"][st["cut"]]
        x0, y0, x1, y1 = lspec["clip"]
        sw = (x1 - x0 + 2 * pad) * scale
        sh = (y1 - y0 + 2 * pad) * scale
        origins = lspec["origins"]
        baselines = lspec.get("baselines", [lspec["baseline"]] * len(origins))
        chars = ltxt.replace(" ", "")

        def draw_fn(ctx: cairo.Context, chars=chars, origins=origins, baselines=baselines,
                    lspec=lspec, glyphs=glyphs, y0=y0) -> None:
            for ch, ox, bl in zip(chars, origins, baselines, strict=True):
                g = glyphs[ch]
                bs = float(g["bearing_shift"])
                ctx.save()
                ctx.translate(ox + pad, bl - y0 + pad)
                ctx.transform(cairo.Matrix(lspec["sx"], 0.0, -lspec["shear"], lspec["sy"], 0.0, 0.0))
                ctx.translate(0.0, -base_y)
                fc.draw_contours_transformed(ctx, g["outline"], lambda pt, bs=bs: ((pt[0] - bs) / U, base_y - pt[1] / U))
                ctx.restore()
                ctx.fill()

        # Render each glyph filled into the A8 surface
        surf = cairo.ImageSurface(cairo.FORMAT_A8, sw, sh)
        ctx = cairo.Context(surf)
        ctx.set_tolerance(0.025)
        ctx.scale(scale, scale)
        ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        draw_fn(ctx)
        stride = surf.get_stride()
        u = np.frombuffer(surf.get_data(), np.uint8).reshape(sh, stride)[:, :sw].astype(np.float32) / 255.0

        z = _menusans_spread(u, data["halos"].get(st["halo"]) if st["halo"] else None)
        paint = st["paint"]
        ys = (np.arange(sh, dtype=np.float32) + 0.5) / scale - pad + y0
        if st["panel"]:
            xs = (np.arange(sw, dtype=np.float32) + 0.5) / scale - pad + x0
            pa, pb, pc, pd = st["panel"]
            z = (((xs >= pa) & (xs < pc))[None, :] & ((ys >= pb) & (ys < pd))[:, None]).astype(np.float32)
            u = u * z
            t_coord = ys
        else:
            t_coord = 1.0 + (ys - lspec["baseline"]) / (22.0 * lspec["sy"])

        def eval_colors(cols):
            arr_c = np.asarray(cols, dtype=np.float32)
            if len(arr_c) == 1:
                return arr_c[None, :, :]
            return fc.eval_gradient(t_coord, np.asarray(paint["stops"], dtype=np.float32), arr_c)

        rgb = eval_colors(paint["face"]) * u[:, :, None]
        if paint["rim"]:
            rim_c = eval_colors(paint["rim"])
            if st["outer"]:
                rim_c = np.where(z[:, :, None] < st["outer_transition"], np.asarray(st["outer"], dtype=np.float32), rim_c)
            rgb = rgb + rim_c * (z - u)[:, :, None]
        patch = np.dstack([rgb, z * 255.0])[p_px:-p_px, p_px:-p_px]
        # Alpha-over onto `out` in case multiple lines share a texture
        dst = out[y0 * scale : y1 * scale, x0 * scale : x1 * scale]
        out[y0 * scale : y1 * scale, x0 * scale : x1 * scale] = dst * (1.0 - patch[:, :, 3:4] / 255.0) + patch

    return fc.straight_rgba(out)


# ---------------------------------------------------------------------------
# 12. Character Banners & Dream Cards (`4063.0-95`, `4095.0-95`, Design D)
# ---------------------------------------------------------------------------

_CB_BADGE_CACHE: dict[tuple[str, int], np.ndarray] = {}


def _cb_path_mask(builder, w: int, h: int, scale: int, r: float = 0.0):
    surf = cairo.ImageSurface(cairo.FORMAT_A8, w * scale, h * scale)
    ctx = cairo.Context(surf)
    ctx.scale(scale, scale)
    ctx.set_tolerance(0.01)
    ctx.save()
    builder(ctx)
    ctx.restore()
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    stride = surf.get_stride()

    def grab() -> np.ndarray:
        return (
            np.frombuffer(surf.get_data(), np.uint8)
            .reshape(h * scale, stride)[:, : w * scale]
            .astype(np.float32)
            / 255.0
        )

    ctx.fill_preserve()
    f = grab()
    if r:
        ctx.set_line_width(r * 2.0)
        ctx.stroke()
        return f, grab()
    return f


def _cb_badge_art(label: str, scale: int = 3) -> np.ndarray:
    cache_key = (label, scale)
    if cache_key in _CB_BADGE_CACHE:
        return _CB_BADGE_CACHE[cache_key]
    data = fc.load_outline_data("character_banners")
    t = data["badge_layout"][label]
    glyphs = data["badge_glyphs"]
    w, h = 56, 52

    def octagon(l: float, top: float, r: float, b: float, j: float) -> np.ndarray:
        pts = [
            (l + j, top), (r - j, top), (r, top + j), (r, b - j),
            (r - j, b), (l + j, b), (l, b - j), (l, top + j),
        ]

        def fn(ctx: cairo.Context) -> None:
            for xy in pts:
                ctx.line_to(*xy)
            ctx.close_path()

        return _cb_path_mask(fn, w, h, scale)

    def emblem(ch: str, xywh, r: float):
        pts = np.array([e[0] for ct in glyphs[ch] for e in ct["edges"]], dtype=np.float64)
        bx, by, bw, bh = xywh
        sx, sy = np.array([bw, bh], dtype=np.float64) / np.ptp(pts, axis=0)
        min_x = float(pts[:, 0].min())
        max_y = float(pts[:, 1].max())

        def fn(ctx: cairo.Context) -> None:
            ctx.translate(bx - min_x * sx, by + max_y * sy)
            ctx.scale(sx, -sy)
            fc.draw_contours(ctx, glyphs[ch])

        return _cb_path_mask(fn, w, h, scale, r)

    y = (np.arange(h * scale, dtype=np.float32)[:, None] + 0.5) / scale
    a = octagon(6.7, 6.0, 49.1, 48.0, 11.9)
    inner = octagon(8.5, 7.8, 47.3, 46.2, 10.9)
    light = inner * (1.0 - octagon(10.1, 10.3, 45.7, 44.0, 10.1)) * np.clip((17.0 - y) / 4.0, 0.0, 1.0)
    layers = [a - inner, inner - light, light]
    faces = [
        emblem(ch, params[:4], float(params[4]))
        for ch, params in zip(label, np.asarray(t["p"], dtype=np.float64).reshape(3, 5), strict=True)
    ]
    f = np.maximum.reduce([face[0] for face in faces])
    rim = np.maximum.reduce([face[1] for face in faces])
    a = a + (1.0 - a) * rim
    stops_y = np.array([16.0, 21.0, 27.0, 33.0, 38.0], dtype=np.float32)
    grad = [np.interp(y, stops_y, row).astype(np.float32) for row in np.eye(5, dtype=np.float32)]
    basis = np.stack([layer * (1.0 - rim) for layer in layers] + [rim - f] + [g * f for g in grad], axis=2)
    rgb = basis @ np.asarray(t["colors"], dtype=np.float32)
    out = np.dstack((rgb, a * 255.0)).astype(np.float32)
    _CB_BADGE_CACHE[cache_key] = out
    return out


def render_character_banner(asset: str, text: str, scale: int = 3) -> Image.Image:
    """Render Design D 3x transparent overlay for a `4063.<item>` Officer banner or `4095.<item>` Dream card."""
    data = fc.load_outline_data("character_banners")
    spec = data["assets"][asset]
    d = asset.startswith("4095.")
    auth = bool(spec["authored"])
    top = int(spec.get("top", 0))
    w, h = (196, 196) if d else (336, 112)
    U = float(data["units_per_pixel"])
    S = float(data["slant"])
    glyphs = data["glyphs"]

    lines_text = text.split("\n")
    rs = spec["lines"]
    if len(lines_text) != len(rs):
        raise ValueError(f"character_banners {asset}: expected {len(rs)} lines, got {len(lines_text)}")

    def make_raster(area: tuple[int, int, int, int]):
        ax, ay, aX, aY = area
        aw, ah = aX - ax, aY - ay
        surf = cairo.ImageSurface(cairo.FORMAT_A8, aw * scale, ah * scale)
        ctx = cairo.Context(surf)
        ctx.set_tolerance(0.012)
        ctx.scale(scale, scale)
        ctx.translate(-ax, -ay)
        for line_txt, r in zip(lines_text, rs, strict=True):
            for ch, ox in zip(line_txt.replace(" ", ""), r["x"], strict=True):
                ctx.save()
                ctx.translate(ox, r["bottom"])
                ctx.transform(cairo.Matrix(r["s"] / U, 0.0, (r["g"] - r["s"] * S) / U, -r["h"] / U, 0.0, 0.0))
                fc.draw_contours(ctx, glyphs[ch])
                ctx.restore()
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
        stride = surf.get_stride()

        def mask(weight: float) -> np.ndarray:
            ctx.set_operator(cairo.OPERATOR_CLEAR)
            ctx.paint()
            ctx.set_operator(cairo.OPERATOR_OVER)
            ctx.fill_preserve()
            if abs(weight) > 0.003:
                ctx.set_line_width(2.0 * abs(weight))
                if weight < 0.0:
                    ctx.set_operator(cairo.OPERATOR_CLEAR)
                ctx.stroke_preserve()
            return (
                np.frombuffer(surf.get_data(), np.uint8)
                .reshape(ah * scale, stride)[:, : aw * scale]
                .astype(np.float32)
                / 255.0
            )

        return mask

    area = (0, 100, 196, 196) if (d and auth) else ((0, 136, 196, 224) if d else (152, 36, 336, 112))
    ax, ay, aX, aY = area
    wt = float(np.mean([r["weight"] for r in rs]))
    two = len(rs) > 1
    rim_rgb = np.array([10.0, 8.0, 36.0] if d else [61.0, 41.0, 71.0], dtype=np.float32)
    rim_rgba = np.array([*rim_rgb, 255.0], dtype=np.float32)

    if d:
        stops = (
            [[153, 199], [164, 199], [169, 187], [174, 168], [177, 150], [181, 150], [187, 169], [193, 192], [197, 199]]
            if two else
            [[167, 199], [172, 193], [174, 188], [177, 154], [180, 152], [183, 174], [186, 196], [190, 200]]
        )
    else:
        stops = (
            [[48, 247], [52, 242], [58, 231], [62, 222], [66, 211], [70, 198], [74, 182], [78, 188], [82, 207],
             [86, 219], [90, 230], [95, 236], [100, 246]]
            if two else
            [[75, 247], [79, 241], [82, 224], [85, 205], [89, 183], [91, 185], [93, 217], [98, 238], [103, 244]]
        )
    sx_arr, sy_arr = zip(*stops, strict=True)
    pos = np.arange((aY - ay) * scale, dtype=np.float32) / scale + ay + 0.5 / scale
    pos += ((175.5 if two else 189.5) if d else (70.3 if two else 100.4)) - rs[0]["bottom"]
    grad = np.interp(pos, sx_arr, sy_arr).astype(np.float32)[:, None, None] + np.array(
        [-1.0, 0.0, 7.0 if d else -1.0], dtype=np.float32
    )[None, None, :]

    mask_area = make_raster(area)
    f_area = mask_area(wt)
    sl_y0, sl_y1 = (ay - top) * scale, (aY - top) * scale
    sl_x0, sl_x1 = ax * scale, aX * scale
    dst_h = min(h * scale, sl_y1) - sl_y0

    if auth or not d:
        sig_scale = scale / 3.0
        if d:
            m4 = mask_area(4.0 + wt)
            a_area = (
                0.02 * m4
                + 0.64 * fc.gaussian_blur(m4, 6.6 * sig_scale, mode="symmetric")
                + 0.34 * fc.gaussian_blur(mask_area(4.4 + wt), 5.1 * sig_scale, mode="symmetric")
            )
        else:
            a_area = (
                0.10 * mask_area(2.0 + wt)
                + 0.55 * fc.gaussian_blur(mask_area(1.9 + wt), 3.6 * sig_scale, mode="symmetric")
                + 0.35 * fc.gaussian_blur(mask_area(2.25 + wt), 4.5 * sig_scale, mode="symmetric")
            )
        a_area = np.maximum(a_area, f_area)
        rgb_area = grad * f_area[:, :, None] + rim_rgb * (a_area - f_area)[:, :, None]
        layer = np.zeros((h * scale, w * scale, 4), dtype=np.float32)
        layer[sl_y0 : sl_y0 + dst_h, sl_x0:sl_x1] = np.dstack([rgb_area, a_area * 255.0])[:dst_h]
    else:
        full_F = np.zeros((h * scale, w * scale), dtype=np.float32)
        full_F[sl_y0 : sl_y0 + dst_h, sl_x0:sl_x1] = f_area[:dst_h]
        core = np.zeros((h * scale, w * scale, 4), dtype=np.float32)
        core[sl_y0 : sl_y0 + dst_h, sl_x0:sl_x1, :3] = (grad * f_area[:, :, None])[:dst_h]
        core[sl_y0 : sl_y0 + dst_h, sl_x0:sl_x1, 3] = (f_area * 255.0)[:dst_h]
        mask_full = make_raster((0, top, w, h + top))
        outline = (mask_full(wt + 0.85) + mask_full(wt + 1.1) + mask_full(wt + 1.35)) / 3.0
        layer = core + rim_rgba * ((1.0 - full_F) * outline)[:, :, None]

    if not d:
        badge = _cb_badge_art(spec["badge"], scale)
        bh, bw = badge.shape[:2]
        bx0 = 280 * scale
        dst = layer[:bh, bx0 : bx0 + bw]
        layer[:bh, bx0 : bx0 + bw] = dst * (1.0 - badge[:, :, 3:4] / 255.0) + badge

    return fc.straight_rgba(layer)


# ---------------------------------------------------------------------------
# Unified dispatch
# ---------------------------------------------------------------------------

def render_request(request: dict) -> tuple[Image.Image, dict]:
    """Render one FontForge batch request and return `(RGBA Image, metrics dict)`."""
    family = request["family"]
    asset = request.get("asset", "")
    text = request.get("text", "")
    scale = int(request.get("scale", 3))

    if family == "actionvec":
        img = render_actionvec(asset, text, scale)
    elif family == "callig_digits":
        img = render_callig_digits(asset, text, scale)
    elif family == "callig_labels":
        img = render_callig_label(asset, text, scale)
    elif family == "stage_serif":
        sz = tuple(request["size"]) if "size" in request else None
        img = render_stage_serif(asset, text, scale, profile=request.get("profile"), size=sz)
    elif family == "callout_serif":
        img = render_callout_serif(asset, text, scale)
    elif family == "pickups_bars_hud":
        img = render_pickup_bar_hud(asset, text, scale)
    elif family == "hud_gothic":
        img = render_hud_gothic(asset, scale)
    elif family == "stock_badges":
        img = render_stock_badge(asset, text, scale)
    elif family == "simple_badges":
        img = render_simple_badge(asset, text, scale)
    elif family == "emblems_vs":
        img = render_emblem_vs(asset, text, scale)
    elif family == "menusans_ff":
        sz = tuple(request["size"]) if "size" in request else None
        img = render_menusans_ff(asset, text, scale, size=sz, profile=request.get("profile"))
    elif family == "character_banners":
        img = render_character_banner(asset, text, scale)
    else:
        raise ValueError(f"unknown FontForge family: {family!r}")

    box = img.getbbox()
    metrics = {"size": list(img.size), "ink": list(box) if box else [0, 0, 0, 0]}
    return img, metrics
