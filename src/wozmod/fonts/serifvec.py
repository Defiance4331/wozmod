"""Transitional Roman Serif (Regular + Bold) built from first principles on `vector_engine`.

Covers Wave 3 chapter/stage cards (4110-4250, Bold Oblique), giant battle callouts
(4086-4092, Regular Condensed with translucent fill + bright rim + luminous glow), and
4064.7 gold TYPE 0-9 (Bold Upright).

Every glyph is built from continuous G1-tangent cubic splines, bracketed serif strokes,
beaked serif arms, and organic teardrop terminals — evaluated with exact boolean CSG and
painted via exact 2D SDF (zero FontForge, zero internal overlap seams, zero detached dots).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path

from .vector_engine import (
    Contour,
    GlyphOps,
    ensure_cw,
    filleted_poly,
    g1_spline,
    oval_contour,
    render_word,
    serif_arm,
    serif_stroke,
    smart_contour,
)

# Master Transitional Roman proportions measured directly from donor cards (4110-4250) & callouts (4086-4088)
CAP = 700.0
ASC = -24.0         # ascenders slightly above cap (h, l, b, d, f, k)
XH = 240.0          # y of x-height line -> x-height = 460 (65.7% of CAP)
DESC = 918.0        # y of descender line -> 218 below baseline (31.1% of CAP)

STYLES: dict[str, dict] = {
    "card": dict(
        cap=32.5, hscale=0.92, slant=0.20, track=18.0, bold=True,
        stops=[(0.0, (24, 44, 76)), (0.5, (16, 32, 57)), (1.0, (12, 24, 46))],
        ring=2.1, ring_col=(255, 255, 255), ring_sigma=0.45,
        glow=4.5, glow_col=(255, 255, 255), glow_sigma=6.2, glow_alpha=0.88,
    ),
    "card_glow": dict(
        cap=31.0, hscale=0.92, slant=0.20, track=18.0, bold=True,
        stops=[(0.0, (24, 44, 76)), (0.5, (16, 32, 57)), (1.0, (12, 24, 46))],
        ring=2.0, ring_col=(255, 255, 255), ring_sigma=0.42,
        glow=3.0, glow_col=(255, 255, 255), glow_sigma=4.0, glow_alpha=0.90,
    ),
    "commence": dict(
        cap=84.0, hscale=0.655, slant=0.0, track=12.0, bold=False,
        stops=[(0.0, (132, 144, 148)), (0.5, (115, 123, 123)), (1.0, (98, 108, 112))],
        fill_alpha=0.90,
        ring=2.6, ring_col=(234, 238, 242), ring_sigma=0.55,
        glow=5.0, glow_col=(206, 243, 255), glow_sigma=8.5, glow_alpha=0.85,
    ),
    "victorious": dict(
        cap=86.0, hscale=0.665, slant=0.0, track=12.0, bold=False,
        stops=[(0.0, (186, 84, 58)), (0.5, (165, 69, 49)), (1.0, (140, 52, 36))],
        fill_alpha=0.80,
        ring=3.2, ring_col=(255, 243, 156), ring_sigma=0.55,
        glow=7.5, glow_col=(255, 166, 82), glow_sigma=7.0, glow_alpha=0.92,
    ),
    "defeat": dict(
        cap=92.0, hscale=0.735, slant=0.0, track=4.0, bold=False,
        stops=[(0.0, (112, 111, 112)), (0.5, (104, 103, 104)), (1.0, (94, 93, 94))],
        fill_alpha=0.80,
        ring=2.6, ring_col=(231, 231, 235), ring_sigma=0.55,
        glow=7.5, glow_col=(128, 48, 38), glow_sigma=8.5, glow_alpha=0.92,
    ),
    "player_gold": dict(
        cap=65.0, hscale=0.96, slant=0.0, track=6.0, bold=False,
        stops=[(0.0, (186, 84, 58)), (0.5, (165, 69, 49)), (1.0, (140, 52, 36))],
        fill_alpha=0.80,
        ring=2.1, ring_col=(255, 243, 156), ring_sigma=0.50,
        glow=6.0, glow_col=(255, 166, 82), glow_sigma=5.5, glow_alpha=0.92,
    ),
    "player_silver": dict(
        cap=65.0, hscale=0.96, slant=0.0, track=6.0, bold=False,
        stops=[(0.0, (112, 111, 112)), (0.5, (104, 103, 104)), (1.0, (94, 93, 94))],
        fill_alpha=0.80,
        ring=2.1, ring_col=(231, 227, 231), ring_sigma=0.50,
        glow=6.0, glow_col=(120, 53, 54), glow_sigma=5.5, glow_alpha=0.92,
    ),
    "type_gold": dict(
        cap=23.8, hscale=1.06, slant=0.0, track=24.0, bold=True,
        stops=[(0.0, (250, 238, 178)), (0.35, (232, 215, 124)), (0.60, (222, 198, 88)),
               (0.82, (214, 182, 58)), (1.0, (202, 168, 30))],
        ring=1.1, ring_col=(54, 38, 14), ring_sigma=0.45,
        glow=2.4, glow_col=(66, 48, 16), glow_sigma=3.0, glow_alpha=0.82,
    ),
}

KERN: dict[str, float] = {
    "Av": -30, "Aw": -25, "Ay": -25, "AW": -35, "AV": -45, "AT": -35,
    "Ta": -45, "Te": -40, "To": -45, "Tr": -35, "Tu": -35, "Ty": -35, "Ti": -15,
    "Va": -45, "Ve": -40, "Vi": -15, "Vo": -45, "Vu": -35,
    "Wa": -35, "We": -30, "Wi": -12, "Wo": -35, "Wu": -25,
    "Ya": -45, "Ye": -40, "Yo": -45, "Yu": -35,
    "Fa": -35, "Fe": -30, "Fo": -35, "Pa": -30, "Po": -25,
    "LT": -45, "LV": -45, "LW": -35, "LY": -45,
    "av": -15, "aw": -12, "ay": -15, "va": -20, "ve": -18, "vo": -20,
    "wa": -18, "we": -15, "wo": -18, "ya": -18, "yo": -18,
    "r,": -30, "r.": -30, "ra": -12, "re": -12, "ro": -14,
    "Ch": -8, "Sh": -8, "Th": -8, "of": -10, "fo": -12, "fe": -12,
}


# ---------------------------------------------------------------------------
# Reusable Transitional Roman Typographic Primitives (pure G1 splines + CSG)
# ---------------------------------------------------------------------------
def _rect(x0: float, y0: float, x1: float, y1: float) -> Contour:
    return ensure_cw([(x0, y0), ("L", (x1, y0)), ("L", (x1, y1)), ("L", (x0, y1)), ("L", (x0, y0))])


def _sstroke(xt: float, xb: float, wt: float, wb: float, y0: float, y1: float,
             top: tuple[float, float] = (0.0, 0.0), bot: tuple[float, float] = (0.0, 0.0),
             sh: float = 24.0, bk: float = 50.0) -> Contour:
    return serif_stroke(xt, xb, wt, wb, y0, y1, top=top, bot=bot,
                        serif=sh * 1.4, send=sh * 0.85, brk=bk, tip=2.0)


def _sarm(x0: float, x1: float, y: float, h: float, *,
          beak: float = 0.0, bw: float = 34.0, bk: float = 56.0, down: bool = True) -> Contour:
    if x0 <= x1:
        if down:
            return serif_arm(x0, x1, y, h, dn=beak, beak_w=bw, brk=bk, tip=2.0)
        return serif_arm(x0, x1, y - h, h, up=beak, beak_w=bw, brk=bk, tip=2.0)
    if down:
        return serif_arm(x1, x0, y, h, left_dn=beak, beak_w=bw, brk=bk, tip=2.0)
    return serif_arm(x1, x0, y - h, h, left_dn=0.0, beak_w=bw, brk=bk, tip=2.0)


def _lc_stem(x: float, y0: float, y1: float, w: float,
             flag: bool = True, foot: tuple[float, float] = (58.0, 58.0),
             sh: float = 22.0, bk: float = 42.0) -> list[Contour]:
    """Lowercase vertical stem with crisp, compact Transitional top-left flag serif + bracketed foot."""
    cx = x + w * 0.5
    base = _sstroke(cx, cx, w, w, y0 + (18.0 if flag else 0.0), y1, top=(0.0, 0.0), bot=foot, sh=sh, bk=bk)
    if not flag:
        return [base]
    # Sharp, compact Times-style slanted top-left flag serif (NO drooping hump!)
    fl = smart_contour([
        (x - 48.0, y0 + 28.0, ("A", 342.0, 38.0, 344.0, 36.0)),
        (x + w * 0.80, y0 - 6.0),
        (x + w, y0 - 6.0),
        (x + w, y0 + 76.0),
        (x, y0 + 76.0, ("A", 270.0, 20.0, 180.0, 20.0)),
        (x - 48.0, y0 + 44.0),
    ])
    return [base, fl]


def _oval_ring(x0: float, y0: float, x1: float, y1: float,
               wl: float, wr: float, ht: float, hb: float,
               tilt: float = 0.0) -> tuple[Contour, Contour]:
    cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    rx, ry = (x1 - x0) * 0.5, (y1 - y0) * 0.5
    kx, ky = rx * 0.555, ry * 0.565
    outer = g1_spline([
        (cx, y0, 0.0, 0.0, kx, kx),
        (x1, cy, 90.0, 90.0, ky, ky),
        (cx, y1, 180.0, 180.0, kx, kx),
        (x0, cy, 270.0, 270.0, ky, ky),
    ])
    ix0, ix1 = x0 + wl, x1 - wr
    iy0, iy1 = y0 + ht, y1 - hb
    icx = (ix0 + ix1) * 0.5
    irx, iry = max(14.0, (ix1 - ix0) * 0.5), max(14.0, (iy1 - iy0) * 0.5)
    ikx, iky = irx * 0.54, iry * 0.56
    inner = g1_spline([
        (icx + tilt, iy0, 0.0, 0.0, ikx, ikx),
        (ix1, cy - tilt * 0.4, 90.0, 90.0, iky, iky),
        (icx - tilt, iy1, 180.0, 180.0, ikx, ikx),
        (ix0, cy + tilt * 0.4, 270.0, 270.0, iky, iky),
    ])
    return outer, inner


def _right_bowl(x_join: float, y0: float, y1: float, x_max: float,
                wr: float, ht: float, hb: float, y_peak: float = 0.0) -> tuple[Contour, Contour]:
    ym = (y0 + y1) * 0.5
    ry = (y1 - y0) * 0.5
    rx = max(24.0, x_max - x_join)
    outer = g1_spline([
        (x_join, y0, 270.0, 0.0, 0.0, rx * 0.64),
        (x_max, ym + ry * y_peak, 90.0, 90.0, ry * 0.58, ry * 0.58),
        (x_join, y1, 180.0, 270.0, rx * 0.64, 0.0),
    ])
    xi = x_join + 24.0
    irx = max(16.0, x_max - wr - xi)
    ryt = max(12.0, ry - ht)
    ryb = max(12.0, ry - hb)
    inner = g1_spline([
        (xi, y0 + ht, 270.0, 0.0, 0.0, irx * 0.58),
        (x_max - wr, ym + ry * y_peak * 0.6, 90.0, 90.0, ryt * 0.56, ryb * 0.56),
        (xi, y1 - hb, 180.0, 270.0, irx * 0.58, 0.0),
    ])
    return outer, inner


def _left_bowl(x_join: float, y0: float, y1: float, x_min: float,
               wl: float, ht: float, hb: float) -> tuple[Contour, Contour]:
    ym = (y0 + y1) * 0.5
    ry = (y1 - y0) * 0.5
    rx = max(24.0, x_join - x_min)
    outer = g1_spline([
        (x_join, y1, 90.0, 180.0, 0.0, rx * 0.64),
        (x_min, ym, 270.0, 270.0, ry * 0.58, ry * 0.58),
        (x_join, y0, 0.0, 90.0, rx * 0.64, 0.0),
    ])
    xi = x_join - 24.0
    irx = max(16.0, xi - (x_min + wl))
    ryt = max(12.0, ry - ht)
    ryb = max(12.0, ry - hb)
    inner = g1_spline([
        (xi, y1 - hb, 90.0, 180.0, 0.0, irx * 0.58),
        (x_min + wl, ym, 270.0, 270.0, ryb * 0.56, ryt * 0.56),
        (xi, y0 + ht, 0.0, 90.0, irx * 0.58, 0.0),
    ])
    return outer, inner


def _shoulder(x_join: float, x_r: float, y_top: float, y_bot: float,
              w_r: float, h_arch: float, foot: tuple[float, float]) -> list[Contour]:
    span = x_r - x_join
    xm = x_join + span * 0.58
    arch = g1_spline([
        (x_join, y_top + 96.0, 240.0, 314.0, 0.0, span * 0.42),
        (xm, y_top - 10.0, 0.0, 0.0, span * 0.28, span * 0.30),
        (x_r + w_r, y_top + 128.0, 90.0, 90.0, 74.0, 0.0),
        (x_r + w_r, y_top + 175.0, 90.0, 180.0, 0.0, 0.0),
        (x_r, y_top + 175.0, 180.0, 270.0, 0.0, 0.0),
        (x_r, y_top + 124.0, 270.0, 270.0, 0.0, 54.0),
        (xm - 18.0, y_top + h_arch + 18.0, 180.0, 180.0, span * 0.22, span * 0.22),
        (x_join, y_top + 132.0, 134.0, 270.0, span * 0.28, 0.0),
    ])
    stem = _sstroke(x_r + w_r * 0.5, x_r + w_r * 0.5, w_r, w_r, y_top + 130.0, y_bot,
                    top=(0.0, 0.0), bot=foot, sh=22.0, bk=42.0)
    return [arch, stem]


def _c_shape(x_l: float, x_r: float, y_t: float, y_b: float,
             wl: float, ht: float, hb: float, top_beak_y: float, bot_tip_y: float,
             beak_w: float = 52.0, is_lc: bool = False) -> Contour:
    ym = (y_t + y_b) * 0.5
    ry = (y_b - y_t) * 0.5
    xm = x_l + (x_r - x_l) * 0.56
    if is_lc:
        # Compact, high-tucked classic Transitional teardrop terminal on lowercase c
        return g1_spline([
            (x_r - 12.0, top_beak_y - 10.0, 265.0, 250.0, 22.0, 34.0),
            (xm + 14.0, y_t, 180.0, 180.0, 102.0, 136.0),
            (x_l, ym, 90.0, 90.0, ry * 0.58, ry * 0.58),
            (xm + 16.0, y_b, 0.0, 0.0, 136.0, 106.0),
            (x_r - 4.0, bot_tip_y, 315.0, 240.0, 62.0, 16.0),
            (x_r - 20.0, bot_tip_y - 22.0, 128.0, 150.0, 16.0, 48.0),
            (xm + 24.0, y_b - hb, 180.0, 180.0, 74.0, 92.0),
            (x_l + wl, ym, 270.0, 270.0, (ry - hb) * 0.56, (ry - ht) * 0.56),
            (xm + 12.0, y_t + ht, 0.0, 0.0, 82.0, 52.0),
            (x_r - beak_w - 22.0, top_beak_y + 2.0, 105.0, 92.0, 26.0, 24.0),
            (x_r - beak_w * 0.52, top_beak_y + 22.0, 0.0, 0.0, 22.0, 22.0),
        ])
    # Uppercase C/G: smooth concave sweep from slightly-lower top-right beak into dome + graceful tapered bottom tail
    return smart_contour([
        (x_r - 10.0, y_t + 30.0),
        (x_r - 36.0, y_t + 30.0, ("A", 222.0, 44.0, 180.0, 115.0)),
        (xm + 12.0, y_t, ("A", 180.0, 165.0, 90.0, ry * 0.58)),
        (x_l, ym, ("A", 90.0, ry * 0.58, 0.0, 165.0)),
        (xm + 18.0, y_b, ("A", 0.0, 128.0, 326.0, 62.0)),
        (x_r - 2.0, bot_tip_y + 18.0, ("A", 326.0, 14.0, 210.0, 14.0)),
        (x_r - 18.0, bot_tip_y + 2.0, ("A", 150.0, 56.0, 180.0, 92.0)),
        (xm + 24.0, y_b - hb, ("A", 180.0, 118.0, 270.0, (ry - hb) * 0.56)),
        (x_l + wl, ym, ("A", 270.0, (ry - ht) * 0.56, 0.0, 108.0)),
        (xm + 10.0, y_t + ht, ("A", 0.0, 82.0, 82.0, 74.0)),
        (x_r - beak_w - 6.0, top_beak_y),
        (x_r - 10.0, top_beak_y),
    ])


def _s_shape(x_l: float, x_r: float, y_t: float, y_b: float,
             w_sp: float, ht: float, hb: float) -> list[Contour]:
    """True inflection-continuous single-contour Transitional Roman S/s (ZERO self-crossing!).

    Traces outer-top -> lower-left spine -> inner-bottom -> bottom-left serif ->
    outer-bottom -> upper-right spine -> inner-top -> top-right serif in one closed loop.
    """
    w = x_r - x_l
    h = y_b - y_t
    xm = x_l + w * 0.50
    ym = y_t + h * 0.49
    c = smart_contour([
        # Top-right beak top -> top outer arch -> upper-left outer belly
        (x_r - 22.0, y_t + 16.0),
        (x_r - 48.0, y_t + 16.0, ("A", 215.0, 32.0, 180.0, w * 0.24)),
        (xm - 8.0, y_t, ("A", 180.0, w * 0.26, 90.0, h * 0.14)),
        (x_l + 20.0, y_t + h * 0.23, ("A", 90.0, h * 0.13, 24.0, w * 0.20)),
        # Flows along LOWER-LEFT side of diagonal spine into INNER wall of lower-right loop!
        (xm - 24.0, ym + h * 0.06, ("A", 24.0, w * 0.20, 90.0, h * 0.11)),
        (x_r - w_sp - 12.0, y_b - h * 0.23, ("A", 90.0, h * 0.11, 180.0, w * 0.20)),
        (xm - 6.0, y_b - hb, ("A", 180.0, w * 0.20, 264.0, h * 0.12)),
        # Bottom-left serif inner-top -> outer-top -> bottom-left corner -> bottom outer arch
        (x_l + 40.0, y_b - h * 0.28),
        (x_l + 14.0, y_b - h * 0.28),
        (x_l + 14.0, y_b - 12.0),
        (x_l + 40.0, y_b - 12.0, ("A", 35.0, 32.0, 0.0, w * 0.24)),
        (xm + 2.0, y_b, ("A", 0.0, w * 0.27, 270.0, h * 0.15)),
        # Lower-right outer belly -> flows along UPPER-RIGHT side of diagonal spine into INNER upper-left loop!
        (x_r - 4.0, y_b - h * 0.23, ("A", 270.0, h * 0.14, 204.0, w * 0.22)),
        (xm + 28.0, ym - h * 0.06, ("A", 204.0, w * 0.20, 270.0, h * 0.11)),
        (x_l + w_sp + 14.0, y_t + h * 0.23, ("A", 270.0, h * 0.10, 0.0, w * 0.19)),
        (xm + 4.0, y_t + ht, ("A", 0.0, w * 0.18, 84.0, h * 0.11)),
        # Top-right serif inner-bottom -> outer-bottom -> closes back to top-right beak top
        (x_r - 48.0, y_t + h * 0.27),
        (x_r - 22.0, y_t + h * 0.27),
    ])
    return [c]


# ---------------------------------------------------------------------------
# Complete Transitional Roman Alphabet (Regular & Bold weight axis)
# ---------------------------------------------------------------------------
def build_glyph(ch: str, bold: bool = True) -> GlyphOps:
    if ch == " ":
        return GlyphOps((), 210.0)

    # Weight parameters: Bold matches 4110-4250 cards & 4064.7 TYPE 0-9; Regular matches 4086-4092 callouts
    S = 136.0 if bold else 112.0      # uppercase primary stem
    H = 44.0 if bold else 36.0        # uppercase hairline / bar
    SL = 118.0 if bold else 98.0      # lowercase primary stem
    HL = 40.0 if bold else 33.0       # lowercase hairline
    SH = 24.0 if bold else 22.0
    SX = 68.0 if bold else 66.0
    SXL = 58.0 if bold else 56.0
    BK = 48.0

    def cap_stem(x, y0=0.0, y1=CAP, w=S, tl=SX, tr=SX, bl=SX, br=SX):
        return _sstroke(x + w * 0.5, x + w * 0.5, w, w, y0, y1, top=(tl, tr), bot=(bl, br), sh=SH, bk=BK)

    # ---- Punctuation & Diacritics ----
    if ch == "-":
        return GlyphOps((("+", (_rect(34, 412, 248, 496),)),), 282.0)

    if ch == ".":
        return GlyphOps((("+", (oval_contour(118, CAP - 60, 60, 60),)),), 236.0)

    if ch == "'":
        ap = g1_spline([
            (116, 12, 0.0, 0.0, 44.0, 44.0), (164, 72, 90.0, 102.0, 40.0, 74.0),
            (72, 224, 150.0, 310.0, 42.0, 36.0), (108, 128, 285.0, 260.0, 38.0, 30.0),
            (66, 68, 270.0, 270.0, 36.0, 38.0),
        ])
        return GlyphOps((("+", (ap,)),), 215.0)

    if ch == "!":
        body = filleted_poly([(102, 0, 12), (216, 0, 12), (180, 488, 6), (138, 488, 6)])
        dot = oval_contour(159, CAP - 58, 58, 58)
        return GlyphOps((("+", (body, dot)),), 318.0)

    if ch == ":":
        return GlyphOps((("+", (oval_contour(124, XH + 62, 58, 58), oval_contour(124, CAP - 58, 58, 58))),), 248.0)

    if ch == "Ō":
        g = build_glyph("O", bold)
        bar = _rect(136, -120, g.advance - 136, -56)
        return GlyphOps((*g.layers, ("+", (bar,))), g.advance)

    if ch == "ō":
        g = build_glyph("o", bold)
        bar = _rect(80, XH - 124, g.advance - 80, XH - 64)
        return GlyphOps((*g.layers, ("+", (bar,))), g.advance)

    if ch == "ū":
        g = build_glyph("u", bold)
        bar = _rect(104, XH - 124, g.advance - 104, XH - 64)
        return GlyphOps((*g.layers, ("+", (bar,))), g.advance)

    # ---- Uppercase A-Z ----
    if ch == "I":
        return GlyphOps((("+", (cap_stem(98, 0, CAP, S, SX, SX, SX, SX),)),), S + 196.0)

    if ch == "H":
        w = 640.0
        l = cap_stem(74, 0, CAP, S, SX, SX, SX, SX)
        r = cap_stem(w - 74 - S, 0, CAP, S, SX, SX, SX, SX)
        bar = _rect(74 + S * 0.4, 314, w - 74 - S * 0.4, 314 + H + 8)
        return GlyphOps((("+", (l, r, bar)),), w)

    if ch == "T":
        w = 556.0
        st = cap_stem((w - S) * 0.5, 18, CAP, S, 0, 0, SX + 14, SX + 14)
        top_l = _sarm(w * 0.5 + 10, 18, 0, H + 6, beak=142.0, bw=34.0, bk=54.0, down=True)
        top_r = _sarm(w * 0.5 - 10, w - 18, 0, H + 6, beak=142.0, bw=34.0, bk=54.0, down=True)
        return GlyphOps((("+", (st, top_l, top_r)),), w)

    if ch == "L":
        w = 524.0
        st = cap_stem(74, 0, CAP, S, SX, SX, SX, 0)
        arm = _sarm(74 + S * 0.4, w - 20, CAP, H + 8, beak=158.0, bw=36.0, bk=62.0, down=False)
        return GlyphOps((("+", (st, arm)),), w)

    if ch == "F":
        w = 508.0
        st = cap_stem(74, 0, CAP, S, SX, 0, SX, SX + 10)
        top = _sarm(74 + S * 0.4, w - 22, 0, H + 6, beak=140.0, bw=34.0, bk=54.0, down=True)
        mid = _sarm(74 + S * 0.4, w - 98, 330, H + 4, beak=72.0, bw=30.0, bk=36.0, down=True)
        mid_u = _sarm(74 + S * 0.4, w - 98, 330 + H + 4, H + 4, beak=72.0, bw=30.0, bk=36.0, down=False)
        return GlyphOps((("+", (st, top, mid, mid_u)),), w)

    if ch == "E":
        w = 532.0
        st = cap_stem(74, 0, CAP, S, SX, 0, SX, 0)
        top = _sarm(74 + S * 0.4, w - 34, 0, H + 6, beak=140.0, bw=34.0, bk=54.0, down=True)
        mid = _sarm(74 + S * 0.4, w - 102, 328, H + 4, beak=72.0, bw=30.0, bk=36.0, down=True)
        mid_u = _sarm(74 + S * 0.4, w - 102, 328 + H + 4, H + 4, beak=72.0, bw=30.0, bk=36.0, down=False)
        bot = _sarm(74 + S * 0.4, w - 18, CAP, H + 8, beak=152.0, bw=36.0, bk=60.0, down=False)
        return GlyphOps((("+", (st, top, mid, mid_u, bot)),), w)

    if ch == "A":
        w = 594.0
        cx = w * 0.50
        left = _sstroke(cx - 12, 96, 58.0, 58.0, -8, CAP, top=(0, 0), bot=(64, 72), sh=SH, bk=44)
        right = _sstroke(cx + 12, w - 118, S, S + 6, -8, CAP, top=(0, 0), bot=(58, 70), sh=SH, bk=44)
        bar = _rect(164, 464, w - 160, 464 + H + 6)
        return GlyphOps((("+", (left, right, bar)),), w)

    if ch == "V":
        w = 548.0
        cx = w * 0.50
        left = _sstroke(114, cx - 10, S + 4, 62.0, 0, CAP + 10, top=(62, 56), bot=(0, 0), sh=SH, bk=42)
        right = _sstroke(w - 94, cx + 10, 56.0, 54.0, 0, CAP + 10, top=(62, 58), bot=(0, 0), sh=SH, bk=42)
        return GlyphOps((("+", (left, right)),), w)

    if ch == "W":
        w = 742.0
        s1 = _sstroke(104, 212, S, 58.0, 0, CAP + 10, top=(58, 48), bot=(0, 0), sh=SH, bk=38)
        s2 = _sstroke(372, 222, 52.0, 52.0, 0, CAP + 10, top=(48, 0), bot=(0, 0), sh=SH, bk=36)
        s3 = _sstroke(384, 524, S, 58.0, 0, CAP + 10, top=(0, 48), bot=(0, 0), sh=SH, bk=38)
        s4 = _sstroke(w - 84, 534, 54.0, 52.0, 0, CAP + 10, top=(58, 52), bot=(0, 0), sh=SH, bk=38)
        return GlyphOps((("+", (s1, s2, s3, s4)),), w)

    if ch == "Y":
        w = 564.0
        cx = w * 0.50
        left = _sstroke(114, cx - 8, S + 4, 74.0, 0, 384, top=(60, 56), bot=(0, 0), sh=SH, bk=42)
        right = _sstroke(w - 96, cx + 8, 58.0, 58.0, 0, 384, top=(62, 56), bot=(0, 0), sh=SH, bk=42)
        st = cap_stem(cx - S * 0.5, 340, CAP, S, 0, 0, SX + 14, SX + 14)
        return GlyphOps((("+", (left, right, st)),), w)

    if ch == "N":
        w = 574.0
        l = _sstroke(98, 98, 58.0, 58.0, 0, CAP, top=(56, 0), bot=(62, 66), sh=SH, bk=44)
        r = _sstroke(w - 98, w - 98, 58.0, 58.0, 0, CAP, top=(62, 62), bot=(0, 0), sh=SH, bk=44)
        diag = _sstroke(126, w - 112, S + 8, S + 6, 0, CAP + 8, top=(0, 0), bot=(0, 0), sh=0, bk=0)
        return GlyphOps((("+", (l, r, diag)),), w)

    if ch == "M":
        w = 696.0
        l = _sstroke(98, 98, 58.0, 58.0, 0, CAP, top=(58, 0), bot=(62, 64), sh=SH, bk=42)
        d1 = _sstroke(136, w * 0.50 - 8, S + 4, 62.0, 0, CAP + 4, top=(0, 0), bot=(0, 0), sh=0, bk=0)
        d2 = _sstroke(w - 142, w * 0.50 + 8, 54.0, 54.0, 0, CAP + 4, top=(0, 0), bot=(0, 0), sh=0, bk=0)
        r = cap_stem(w - 74 - S, 0, CAP, S, 0, SX, SX, SX)
        return GlyphOps((("+", (l, d1, d2, r)),), w)

    if ch == "X":
        w = 588.0
        d1 = _sstroke(128, w - 124, S + 8, S + 8, 0, CAP, top=(60, 56), bot=(56, 62), sh=SH, bk=42)
        d2 = _sstroke(w - 110, 110, 58.0, 58.0, 0, CAP, top=(62, 60), bot=(62, 62), sh=SH, bk=42)
        return GlyphOps((("+", (d1, d2)),), w)

    if ch == "K":
        w = 594.0
        st = cap_stem(74, 0, CAP, S, SX, SX, SX, SX)
        up = _sstroke(w - 110, 162, 58.0, 56.0, 0, 386, top=(62, 62), bot=(0, 0), sh=SH, bk=42)
        dn = _sstroke(242, w - 114, S + 8, S + 8, 286, CAP, top=(0, 0), bot=(48, 68), sh=SH, bk=42)
        return GlyphOps((("+", (st, up, dn)),), w)

    if ch == "Z":
        w = 544.0
        top = _sarm(w - 66, 38, 0, H + 6, beak=148.0, bw=34.0, bk=56.0, down=True)
        bot = _sarm(66, w - 24, CAP, H + 8, beak=162.0, bw=36.0, bk=62.0, down=False)
        diag = _sstroke(w - 108, 108, S + 8, S + 8, 0, CAP, top=(0, 0), bot=(0, 0), sh=0, bk=0)
        return GlyphOps((("+", (top, bot, diag)),), w)

    if ch == "J":
        w = 390.0
        st = cap_stem(w - 86 - S, 0, 535, S, SX, SX, 0, 0)
        hook = g1_spline([
            (w - 86, 510, 270.0, 90.0, 0.0, 128.0),
            (158, CAP + 16, 180.0, 180.0, 116.0, 92.0),
            (30, 622, 270.0, 270.0, 54.0, 48.0),
            (88, 564, 0.0, 0.0, 46.0, 44.0),
            (138, 620, 90.0, 72.0, 38.0, 34.0),
            (176, CAP - 34, 0.0, 0.0, 32.0, 44.0),
            (w - 86 - S, 510, 270.0, 270.0, 92.0, 0.0),
        ])
        return GlyphOps((("+", (st, hook)),), w)

    if ch == "U":
        w = 602.0
        l = cap_stem(74, 0, 468, S, SX, SX, 0, 0)
        r = _sstroke(w - 100, w - 100, 58.0, 58.0, 0, 468, top=(62, 62), bot=(0, 0), sh=SH, bk=44)
        u_bot = g1_spline([
            (74, 445, 270.0, 90.0, 0.0, 152.0),
            (w * 0.50 + 8, CAP + 16, 0.0, 0.0, 144.0, 144.0),
            (w - 72, 445, 270.0, 270.0, 152.0, 0.0),
            (w - 130, 445, 90.0, 90.0, 0.0, 124.0),
            (w * 0.50 + 18, CAP - 44, 180.0, 180.0, 94.0, 94.0),
            (74 + S, 445, 270.0, 270.0, 118.0, 0.0),
        ])
        return GlyphOps((("+", (l, r, u_bot)),), w)

    if ch == "O":
        w = 636.0
        o, i = _oval_ring(34, -16, w - 34, CAP + 16, S + 6, S + 6, H + 2, H + 2)
        return GlyphOps((("+", (o,)), ("-", (i,))), w)

    if ch == "Q":
        w = 636.0
        o, i = _oval_ring(34, -16, w - 34, CAP + 16, S + 6, S + 6, H + 2, H + 2)
        tail = g1_spline([
            (236, 668, 180.0, 32.0, 0.0, 86.0), (456, 760, 0.0, 0.0, 90.0, 90.0),
            (632, 740, 336.0, 130.0, 60.0, 26.0), (456, 846, 180.0, 180.0, 118.0, 118.0),
            (212, 696, 212.0, 270.0, 80.0, 0.0),
        ])
        return GlyphOps((("+", (o, tail)), ("-", (i,))), w)

    if ch == "C":
        w = 576.0
        c = _c_shape(36, w - 36, -16, CAP + 16, S + 6, H + 2, H + 6, 212, CAP - 116, beak_w=46.0, is_lc=False)
        return GlyphOps((("+", (c,)),), w)

    if ch == "G":
        w = 612.0
        c = _c_shape(36, w - 54, -16, CAP + 16, S + 6, H + 2, H + 6, 212, CAP - 42, beak_w=46.0, is_lc=False)
        spur = cap_stem(w - 54 - S, 366, CAP + 4, S, SX - 12, SX - 18, 0, 0)
        return GlyphOps((("+", (c, spur)),), w)

    if ch == "D":
        w = 594.0
        st = cap_stem(74, 0, CAP, S, SX, 0, SX, 0)
        o, i = _right_bowl(74 + S * 0.5, 0, CAP, w - 32, S + 10, H + 2, H + 2)
        return GlyphOps((("+", (st, o)), ("-", (i,))), w)

    if ch == "P":
        w = 524.0
        st = cap_stem(74, 0, CAP, S, SX, 0, SX, SX + 14)
        o, i = _right_bowl(74 + S * 0.5, 0, 392, w - 32, S + 8, H + 2, H)
        return GlyphOps((("+", (st, o)), ("-", (i,))), w)

    if ch == "B":
        w = 548.0
        st = cap_stem(74, 0, CAP, S, SX, 0, SX, 0)
        o1, i1 = _right_bowl(74 + S * 0.5, 0, 356, w - 54, S + 4, H, H - 4)
        o2, i2 = _right_bowl(74 + S * 0.5, 320, CAP, w - 26, S + 12, H - 2, H + 2)
        return GlyphOps((("+", (st, o1, o2)), ("-", (i1, i2))), w)

    if ch == "R":
        w = 576.0
        st = cap_stem(74, 0, CAP, S, SX, 0, SX, SX + 8)
        o, i = _right_bowl(74 + S * 0.5, 0, 380, w - 68, S + 6, H, H - 2)
        leg = _sstroke(300, w - 116, S + 6, S + 8, 344, CAP, top=(0, 0), bot=(28, 74), sh=SH, bk=44)
        return GlyphOps((("+", (st, o, leg)), ("-", (i,))), w)

    if ch == "S":
        w = 488.0
        return GlyphOps((("+", tuple(_s_shape(28, w - 28, -16, CAP + 16, S + 2, H + 2, H + 4))),), w)

    # ---- Lowercase a-z ----
    if ch == "l":
        return GlyphOps((("+", tuple(_lc_stem(88, ASC, CAP, SL, flag=True, foot=(SXL, SXL)))),), SL + 176.0)

    if ch == "i":
        dot = oval_contour(88 + SL * 0.5, 78, 58, 58)
        return GlyphOps((("+", (*_lc_stem(88, XH, CAP, SL, flag=True, foot=(SXL, SXL)), dot)),), SL + 176.0)

    if ch == "j":
        w = 286.0
        st = _lc_stem(102, XH, 748, SL, flag=True, foot=(0, 0))
        dot = oval_contour(102 + SL * 0.5, 78, 58, 58)
        hook = g1_spline([
            (102 + SL, 728, 270.0, 90.0, 0.0, 118.0),
            (58, DESC, 180.0, 180.0, 88.0, 56.0),
            (-16, DESC - 54, 270.0, 270.0, 44.0, 42.0),
            (38, DESC - 106, 0.0, 0.0, 40.0, 38.0),
            (82, DESC - 54, 90.0, 72.0, 32.0, 26.0),
            (102, 728, 270.0, 270.0, 88.0, 0.0),
        ])
        return GlyphOps((("+", (*st, hook, dot)),), w)

    if ch == "t":
        w = 316.0
        stem = g1_spline([
            (148, 108, 180.0, 0.0, 0.0, 0.0), (168, 108, 0.0, 90.0, 0.0, 0.0),
            (168, 592, 90.0, 90.0, 0.0, 58.0), (226, 650, 0.0, 0.0, 34.0, 32.0),
            (282, 620, 316.0, 110.0, 28.0, 22.0), (192, CAP + 12, 180.0, 180.0, 72.0, 66.0),
            (68, 596, 270.0, 270.0, 74.0, 0.0), (68, 272, 270.0, 270.0, 0.0, 0.0),
            (18, 272, 180.0, 270.0, 0.0, 0.0), (18, 246, 270.0, 336.0, 0.0, 62.0),
        ])
        bar = _rect(18, 240, 278, 280)
        return GlyphOps((("+", (stem, bar)),), w)

    if ch == "f":
        # Compact, smooth Transitional Roman 'f' (NO bulbous overhang, NO inner neck pinch!)
        w = 326.0
        st = _sstroke(102 + SL * 0.5, 102 + SL * 0.5, SL, SL, 138, CAP, top=(0, 0), bot=(58, 72), sh=22, bk=42)
        arch = g1_spline([
            (102, 178, 270.0, 270.0, 0.0, 132.0),
            (230, ASC - 4, 0.0, 0.0, 82.0, 64.0),
            (302, 42, 90.0, 90.0, 38.0, 36.0),
            (260, 84, 180.0, 180.0, 32.0, 28.0),
            (226, 44, 248.0, 220.0, 20.0, 24.0),
            (102 + SL, 178, 90.0, 90.0, 78.0, 0.0),
        ])
        bar = _rect(28, XH, 274, XH + 40)
        return GlyphOps((("+", (st, arch, bar)),), w)

    if ch == "r":
        w = 374.0
        st = _lc_stem(74, XH, CAP, SL, flag=True, foot=(SXL, 74.0))
        ear = g1_spline([
            (74 + SL * 0.72, XH + 108, 250.0, 308.0, 0.0, 64.0),
            (280, XH - 10, 0.0, 0.0, 62.0, 52.0), (352, XH + 58, 90.0, 90.0, 48.0, 48.0),
            (296, XH + 124, 180.0, 180.0, 44.0, 42.0), (242, XH + 74, 245.0, 210.0, 32.0, 28.0),
            (74 + SL * 0.85, XH + 178, 138.0, 270.0, 46.0, 0.0),
        ])
        return GlyphOps((("+", (*st, ear)),), w)

    if ch == "n":
        w = 508.0
        l = _lc_stem(70, XH, CAP, SL, flag=True, foot=(56, 50))
        sh = _shoulder(70 + SL * 0.75, w - 70 - SL, XH, CAP, SL, HL + 4, foot=(48, 56))
        return GlyphOps((("+", (*l, *sh)),), w)

    if ch == "h":
        w = 508.0
        l = _lc_stem(70, ASC, CAP, SL, flag=True, foot=(56, 50))
        sh = _shoulder(70 + SL * 0.75, w - 70 - SL, XH, CAP, SL, HL + 4, foot=(48, 56))
        return GlyphOps((("+", (*l, *sh)),), w)

    if ch == "m":
        w = 744.0
        sm = SL - 6.0
        l = _lc_stem(62, XH, CAP, sm, flag=True, foot=(48, 42))
        sh1 = _shoulder(62 + sm * 0.75, 312, XH, CAP, sm, HL + 2, foot=(42, 42))
        sh2 = _shoulder(312 + sm * 0.75, w - 62 - sm, XH, CAP, sm, HL + 2, foot=(42, 48))
        return GlyphOps((("+", (*l, *sh1, *sh2)),), w)

    if ch == "u":
        w = 508.0
        l = _lc_stem(70, XH, CAP - 120, SL, flag=True, foot=(0, 0))
        r = _lc_stem(w - 70 - SL, XH, CAP, SL, flag=True, foot=(0, 56))
        bot = g1_spline([
            (70, CAP - 140, 270.0, 90.0, 0.0, 108.0), (226, CAP + 14, 0.0, 0.0, 102.0, 88.0),
            (w - 70 - SL * 0.65, CAP - 92, 316.0, 270.0, 72.0, 0.0),
            (w - 70 - SL * 0.65, CAP - 134, 90.0, 140.0, 0.0, 52.0),
            (248, CAP - 46, 180.0, 180.0, 68.0, 64.0), (70 + SL, CAP - 140, 270.0, 270.0, 72.0, 0.0),
        ])
        return GlyphOps((("+", (*l, *r, bot)),), w)

    if ch == "o":
        w = 468.0
        o, i = _oval_ring(32, XH - 12, w - 32, CAP + 12, SL + 4, SL + 4, HL + 2, HL + 2)
        return GlyphOps((("+", (o,)), ("-", (i,))), w)

    if ch == "c":
        w = 426.0
        c = _c_shape(32, w - 28, XH - 12, CAP + 12, SL + 4, HL + 2, HL + 6, XH + 92, CAP - 88, beak_w=76.0, is_lc=True)
        return GlyphOps((("+", (c,)),), w)

    if ch == "e":
        # Authentic rounded Transitional Roman 'e' (single smooth oval outer + lower cutout + clean eye counter!)
        w = 448.0
        cx, cy = w * 0.50, (XH - 12 + CAP + 12) * 0.5
        rx, ry = (w - 64) * 0.5, (CAP + 12 - (XH - 12)) * 0.5
        kx, ky = rx * 0.56, ry * 0.57
        # Outer smooth oval broken cleanly on the lower-right below the crossbar (y_bar = XH + 198)
        y_bar = XH + 198.0
        outer = g1_spline([
            (cx, XH - 12, 0.0, 0.0, kx, kx),
            (w - 32, y_bar - 36.0, 90.0, 90.0, ky * 0.80, 30.0),
            (w - 34, y_bar, 90.0, 180.0, 0.0, 0.0),
            (32 + SL, y_bar, 180.0, 90.0, 0.0, 0.0),
            (32 + SL, cy + 28, 90.0, 90.0, 0.0, (ry - HL) * 0.52),
            (cx + 18, CAP - HL - 4, 0.0, 0.0, 88.0, 74.0),
            (w - 50, CAP - 102, 316.0, 230.0, 56.0, 16.0),
            (w - 32, CAP - 78, 128.0, 146.0, 16.0, 62.0),
            (cx + 8, CAP + 12, 180.0, 180.0, 114.0, kx),
            (32, cy, 270.0, 270.0, ky, ky),
        ])
        # Clean D-shaped upper eye counter
        eye = g1_spline([
            (cx - 2, XH + HL - 8, 0.0, 0.0, 68.0, 66.0),
            (w - 32 - SL * 0.88, y_bar - HL + 2, 90.0, 180.0, 64.0, 0.0),
            (32 + SL, y_bar - HL + 2, 180.0, 270.0, 0.0, 68.0),
        ])
        return GlyphOps((("+", (outer,)), ("-", (eye,))), w)

    if ch == "b":
        w = 490.0
        st = _lc_stem(64, ASC, CAP, SL, flag=True, foot=(0, 0))
        o, i = _right_bowl(64 + SL * 0.55, XH - 12, CAP + 12, w - 32, SL + 6, HL + 2, HL + 2)
        return GlyphOps((("+", (*st, o)), ("-", (i,))), w)

    if ch == "p":
        w = 490.0
        st = _lc_stem(64, XH, DESC, SL, flag=True, foot=(56, 64))
        o, i = _right_bowl(64 + SL * 0.55, XH - 12, CAP + 12, w - 32, SL + 6, HL + 2, HL + 2)
        return GlyphOps((("+", (*st, o)), ("-", (i,))), w)

    if ch == "d":
        w = 490.0
        st = _lc_stem(w - 64 - SL, ASC, CAP, SL, flag=True, foot=(0, 56))
        o, i = _left_bowl(w - 64 - SL * 0.55, XH - 12, CAP + 12, 32, SL + 6, HL + 2, HL + 2)
        return GlyphOps((("+", (*st, o)), ("-", (i,))), w)

    if ch == "q":
        w = 490.0
        st = _lc_stem(w - 64 - SL, XH, DESC, SL, flag=False, foot=(60, 56))
        o, i = _left_bowl(w - 64 - SL * 0.55, XH - 12, CAP + 12, 32, SL + 6, HL + 2, HL + 2)
        return GlyphOps((("+", (*st, o)), ("-", (i,))), w)

    if ch == "a":
        # Classic two-story Transitional Roman 'a' — high compact teardrop, generous open throat, crisp lower belly!
        w = 452.0
        arch = g1_spline([
            (126, XH + 84, 90.0, 90.0, 30.0, 30.0),
            (84, XH + 116, 180.0, 180.0, 28.0, 30.0),
            (54, XH + 74, 270.0, 270.0, 46.0, 62.0),
            (226, XH - 12, 0.0, 0.0, 104.0, 112.0),
            (376, XH + 142, 90.0, 90.0, 84.0, 0.0),
            (376, CAP - 56, 90.0, 90.0, 0.0, 38.0),
            (422, CAP - 32, 0.0, 138.0, 28.0, 24.0),
            (344, CAP + 12, 180.0, 180.0, 46.0, 42.0),
            (376 - SL, CAP - 56, 270.0, 270.0, 36.0, 0.0),
            (376 - SL, XH + 134, 270.0, 270.0, 0.0, 70.0),
            (212, XH + 26, 180.0, 180.0, 52.0, 56.0),
            (146, XH + 62, 90.0, 90.0, 26.0, 20.0),
        ])
        belly_o = g1_spline([
            (298, XH + 204, 270.0, 198.0, 0.0, 92.0),
            (34, 578, 90.0, 90.0, 82.0, 84.0),
            (178, CAP + 12, 0.0, 0.0, 90.0, 84.0),
            (302, 616, 324.0, 270.0, 62.0, 0.0),
        ])
        belly_i = g1_spline([
            (376 - SL, XH + 240, 270.0, 200.0, 0.0, 66.0),
            (136, 574, 90.0, 90.0, 50.0, 52.0),
            (214, CAP - 44, 0.0, 0.0, 44.0, 40.0),
            (376 - SL, 594, 326.0, 270.0, 38.0, 0.0),
        ])
        return GlyphOps((("+", (arch, belly_o)), ("-", (belly_i,))), w)

    if ch == "g":
        w = 472.0
        top_o, top_i = _oval_ring(52, XH - 12, 368, 532, 98, 98, 36, 36)
        ear = g1_spline([
            (314, XH + 22, 220.0, 324.0, 0.0, 48.0), (416, XH - 16, 0.0, 0.0, 40.0, 34.0),
            (448, XH + 28, 90.0, 90.0, 32.0, 30.0), (406, XH + 64, 180.0, 180.0, 28.0, 30.0),
            (334, XH + 58, 175.0, 270.0, 30.0, 0.0),
        ])
        neck = g1_spline([
            (128, 498, 180.0, 128.0, 0.0, 48.0), (54, 624, 90.0, 90.0, 44.0, 46.0),
            (186, 706, 0.0, 0.0, 72.0, 76.0), (344, 708, 0.0, 90.0, 70.0, 0.0),
            (344, 636, 270.0, 180.0, 0.0, 70.0), (136, 636, 180.0, 215.0, 56.0, 32.0),
            (108, 600, 270.0, 306.0, 24.0, 36.0), (176, 520, 330.0, 180.0, 34.0, 0.0),
        ])
        loop_o, loop_i = _oval_ring(30, 634, 434, DESC + 12, 78, 94, 66, 44)
        return GlyphOps((("+", (top_o, ear, neck, loop_o)), ("-", (top_i, loop_i))), w)

    if ch == "k":
        w = 486.0
        st = _lc_stem(64, ASC, CAP, SL, flag=True, foot=(56, 60))
        up = _sstroke(w - 88, 158, 54.0, 52.0, XH, 496, top=(54, 56), bot=(0, 0), sh=20, bk=36)
        dn = _sstroke(230, w - 92, SL + 4, SL + 6, 412, CAP, top=(0, 0), bot=(44, 62), sh=22, bk=40)
        return GlyphOps((("+", (*st, up, dn)),), w)

    if ch == "s":
        w = 376.0
        return GlyphOps((("+", tuple(_s_shape(24, w - 24, XH - 12, CAP + 12, SL - 2, HL, HL + 2))),), w)

    if ch == "v":
        w = 436.0
        cx = w * 0.50
        l = _sstroke(94, cx - 8, SL + 4, 56.0, XH, CAP + 10, top=(54, 48), bot=(0, 0), sh=22, bk=36)
        r = _sstroke(w - 80, cx + 8, 52.0, 50.0, XH, CAP + 10, top=(54, 50), bot=(0, 0), sh=22, bk=36)
        return GlyphOps((("+", (l, r)),), w)

    if ch == "w":
        w = 626.0
        s1 = _sstroke(88, 186, SL, 52.0, XH, CAP + 10, top=(50, 44), bot=(0, 0), sh=20, bk=34)
        s2 = _sstroke(312, 194, 48.0, 48.0, XH, CAP + 10, top=(44, 0), bot=(0, 0), sh=20, bk=30)
        s3 = _sstroke(324, 440, SL, 52.0, XH, CAP + 10, top=(0, 44), bot=(0, 0), sh=20, bk=34)
        s4 = _sstroke(w - 76, 448, 50.0, 48.0, XH, CAP + 10, top=(52, 48), bot=(0, 0), sh=20, bk=34)
        return GlyphOps((("+", (s1, s2, s3, s4)),), w)

    if ch == "x":
        w = 456.0
        d1 = _sstroke(108, w - 104, SL + 6, SL + 6, XH, CAP, top=(52, 48), bot=(48, 54), sh=22, bk=36)
        d2 = _sstroke(w - 92, 92, 52.0, 52.0, XH, CAP, top=(54, 52), bot=(54, 54), sh=22, bk=36)
        return GlyphOps((("+", (d1, d2)),), w)

    if ch == "y":
        w = 442.0
        cx = w * 0.50
        l = _sstroke(94, cx - 8, SL + 4, 58.0, XH, CAP, top=(54, 48), bot=(0, 0), sh=22, bk=36)
        r = _sstroke(w - 80, cx + 10, 52.0, 50.0, XH, CAP + 20, top=(54, 50), bot=(0, 0), sh=22, bk=36)
        tail = g1_spline([
            (cx + 34, CAP, 112.0, 112.0, 0.0, 96.0), (110, DESC, 180.0, 180.0, 82.0, 62.0),
            (28, DESC - 58, 270.0, 270.0, 46.0, 44.0), (88, DESC - 106, 0.0, 0.0, 44.0, 40.0),
            (136, DESC - 60, 90.0, 326.0, 34.0, 44.0), (cx - 12, CAP, 294.0, 294.0, 74.0, 0.0),
        ])
        return GlyphOps((("+", (l, r, tail)),), w)

    if ch == "z":
        w = 414.0
        top = _sarm(w - 58, 36, XH, 40, beak=102.0, bw=30.0, bk=42.0, down=True)
        bot = _sarm(58, w - 24, CAP, 44, beak=116.0, bw=32.0, bk=46.0, down=False)
        diag = _sstroke(w - 90, 90, SL + 8, SL + 8, XH, CAP, top=(0, 0), bot=(0, 0), sh=0, bk=0)
        return GlyphOps((("+", (top, bot, diag)),), w)

    # ---- Lining Digits 0-9 (Times New Roman Bold) ----
    if ch == "0":
        w = 480.0
        o, i = _oval_ring(32, -14, w - 32, CAP + 14, S + 2, S + 2, H + 2, H + 2)
        return GlyphOps((("+", (o,)), ("-", (i,))), w)

    if ch == "1":
        w = 468.0
        st = cap_stem(178, -10, CAP, S + 2, 0, 0, 88, 88)
        beak = g1_spline([
            (62, 98, 180.0, 332.0, 0.0, 86.0), (250, -12, 336.0, 0.0, 68.0, 0.0),
            (178 + S + 2, -12, 0.0, 90.0, 0.0, 0.0), (178 + S + 2, 118, 90.0, 180.0, 0.0, 0.0),
            (178, 118, 180.0, 212.0, 0.0, 36.0), (62, 124, 180.0, 270.0, 48.0, 0.0),
        ])
        return GlyphOps((("+", (st, beak)),), w)

    if ch == "2":
        w = 480.0
        body = g1_spline([
            (44, 184, 286.0, 286.0, 0.0, 128.0), (238, -14, 0.0, 0.0, 122.0, 126.0),
            (430, 178, 90.0, 90.0, 116.0, 134.0), (148, CAP - 88, 132.0, 132.0, 152.0, 0.0),
            (34, CAP, 132.0, 180.0, 0.0, 0.0), (34, CAP - 40, 270.0, 314.0, 0.0, 140.0),
            (308, 210, 270.0, 270.0, 142.0, 112.0), (208, 64, 180.0, 180.0, 86.0, 74.0),
            (84, 198, 124.0, 230.0, 72.0, 0.0),
        ])
        bot = _sarm(54, w - 24, CAP, 96, beak=152.0, bw=36.0, bk=58.0, down=False)
        return GlyphOps((("+", (body, bot)),), w)

    if ch == "3":
        w = 472.0
        body = g1_spline([
            (54, 154, 294.0, 294.0, 0.0, 108.0), (222, -14, 0.0, 0.0, 112.0, 112.0),
            (408, 146, 90.0, 90.0, 96.0, 98.0), (288, 314, 166.0, 22.0, 84.0, 96.0),
            (440, 502, 90.0, 90.0, 118.0, 126.0), (206, CAP + 14, 180.0, 180.0, 134.0, 118.0),
            (32, 636, 270.0, 270.0, 52.0, 48.0), (92, 586, 0.0, 0.0, 44.0, 48.0),
            (200, 650, 0.0, 0.0, 78.0, 86.0), (314, 506, 270.0, 270.0, 92.0, 90.0),
            (178, 358, 180.0, 180.0, 74.0, 0.0), (178, 314, 270.0, 0.0, 0.0, 68.0),
            (292, 164, 270.0, 270.0, 72.0, 70.0), (192, 58, 180.0, 180.0, 68.0, 66.0),
            (84, 166, 124.0, 230.0, 54.0, 0.0),
        ])
        return GlyphOps((("+", (body,)),), w)

    if ch == "4":
        w = 486.0
        st = cap_stem(274, -10, CAP, S, 0, 0, 70, 70)
        diag = _sstroke(308, 52, 48.0, 48.0, -10, 466, top=(0, 0), bot=(0, 0), sh=0, bk=0)
        bar = _rect(22, 434, w - 18, 526)
        return GlyphOps((("+", (st, diag, bar)),), w)

    if ch == "5":
        w = 476.0
        top = filleted_poly([(124, 0, 0), (430, 0, 0), (396, 98, 0), (108, 98, 0)])
        neck = filleted_poly([(108, 0, 0), (156, 0, 0), (114, 286, 0), (70, 286, 0)])
        belly = g1_spline([
            (70, 268, 270.0, 0.0, 0.0, 118.0), (236, 238, 0.0, 0.0, 84.0, 118.0),
            (440, 466, 90.0, 90.0, 134.0, 146.0), (208, CAP + 14, 180.0, 180.0, 136.0, 116.0),
            (36, 634, 270.0, 270.0, 52.0, 48.0), (96, 586, 0.0, 0.0, 44.0, 50.0),
            (210, 648, 0.0, 0.0, 78.0, 88.0), (314, 486, 270.0, 270.0, 102.0, 94.0),
            (194, 338, 180.0, 180.0, 84.0, 62.0), (70, 338, 180.0, 270.0, 0.0, 0.0),
        ])
        return GlyphOps((("+", (top, neck, belly)),), w)

    if ch == "6":
        w = 486.0
        spine = g1_spline([
            (434, -14, 180.0, 180.0, 0.0, 208.0), (36, 404, 90.0, 90.0, 218.0, 192.0),
            (256, CAP + 14, 0.0, 0.0, 138.0, 138.0), (452, 474, 270.0, 270.0, 148.0, 142.0),
            (268, 258, 180.0, 180.0, 118.0, 96.0), (146, 332, 136.0, 270.0, 54.0, 142.0),
            (402, 34, 344.0, 344.0, 132.0, 0.0),
        ])
        inner = oval_contour(256, 476, 86.0, 162.0)
        return GlyphOps((("+", (spine,)), ("-", (inner,))), w)

    if ch == "7":
        w = 480.0
        top = _sarm(w - 38, 54, 0, 98, beak=152.0, bw=36.0, bk=54.0, down=True)
        leg = g1_spline([
            (w - 28, 0, 0.0, 108.0, 0.0, 180.0), (242, CAP + 8, 108.0, 180.0, 180.0, 0.0),
            (138, CAP + 8, 180.0, 288.0, 0.0, 180.0), (w - 118, 92, 288.0, 0.0, 180.0, 0.0),
        ])
        return GlyphOps((("+", (top, leg)),), w)

    if ch == "8":
        w = 480.0
        o1, i1 = _oval_ring(52, -14, w - 52, 346, 110, 110, 40, 40)
        o2, i2 = _oval_ring(30, 314, w - 30, CAP + 14, 120, 120, 42, 42)
        return GlyphOps((("+", (o1, o2)), ("-", (i1, i2))), w)

    if ch == "9":
        w = 486.0
        g6 = build_glyph("6", bold)
        def rot180(c: Contour) -> Contour:
            out: Contour = [(w - c[0][0], CAP - c[0][1])]
            for seg in c[1:]:
                if seg[0] == "L":
                    out.append(("L", (w - seg[1][0], CAP - seg[1][1])))
                else:
                    out.append(("C", (w - seg[1][0], CAP - seg[1][1]),
                                (w - seg[2][0], CAP - seg[2][1]),
                                (w - seg[3][0], CAP - seg[3][1])))
            return ensure_cw(out)
        layers = tuple((op, tuple(rot180(c) for c in cs)) for op, cs in g6.layers)
        return GlyphOps(layers, w)

    raise KeyError(f"serifvec has no glyph for {ch!r}")


def render(text: str, scale: float = 1.0, style: str = "card",
           hscale: float | None = None, max_width: float | None = None):
    st = STYLES[style]
    bold = st.get("bold", True)
    return render_word(text, lambda ch: build_glyph(ch, bold=bold), CAP, st, scale=scale,
                       hscale_override=hscale, asc_design=130.0, desc_design=240.0, kern=KERN,
                       max_width_px=max_width)


def _render_batch_item(args: tuple[int, dict, Path]) -> dict:
    idx, req, out_dir = args
    lbl = render(req["text"], float(req.get("scale", 1.0)), req["style"],
                 req.get("hscale"), req.get("max_width"))
    p = out_dir / f"{idx}.png"
    lbl.image.save(p)
    return {"file": p.name, "baseline": lbl.baseline, "ink": list(lbl.ink), "pen": lbl.pen, "advance": lbl.advance}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--batch", type=Path)
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("text", nargs="?")
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--style", default="card", choices=sorted(STYLES))
    args = parser.parse_args()
    if args.batch:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        reqs = json.loads(args.batch.read_text(encoding="utf-8"))
        jobs = [(idx, req, args.out_dir) for idx, req in enumerate(reqs)]
        workers = min(8, os.cpu_count() or 1, len(jobs))
        if workers > 1 and len(jobs) >= 4:
            with ProcessPoolExecutor(max_workers=workers) as ex:
                meta = list(ex.map(_render_batch_item, jobs))
        else:
            meta = [_render_batch_item(j) for j in jobs]
        (args.out_dir / "metrics.json").write_text(json.dumps(meta), encoding="utf-8")
    else:
        render(args.text, args.scale, args.style).emit(args.output)
