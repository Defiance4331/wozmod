"""Calligraphic wedge-flared Action Display Caps built on `vector_engine` (exact CSG + 2D SDF).

Covers 4079.175 (LEVEL UP), 4079.176 (ABILITY ACQUIRED), 4079.177 (ATTACKER LEVEL UP),
and 4081.42 (WRONG WAY).

Every glyph is constructed as a SINGLE continuous closed outer boundary contour (plus
exact topological hole counters only for A, B, D, O, P, Q, R) using `smart_contour` and
`g1_spline`, evaluated with exact boolean CSG and painted via exact 2D SDF. Single-boundary
topology eliminates joint cuts, protruding bars, and stepped apexes by construction.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .vector_engine import (
    Contour,
    GlyphOps,
    contour_bounds,
    g1_spline,
    render_word,
    smart_contour,
)

CAP = 700.0
SLANT = 0.132

STYLES: dict[str, dict] = {
    "level_up": dict(
        cap=42.0, hscale=1.225, slant=SLANT, track=74.0,
        stops=[(0.0, (222, 211, 140)), (0.20, (241, 231, 159)), (0.38, (255, 255, 196)),
               (0.52, (255, 255, 234)), (0.68, (255, 251, 178)), (0.85, (239, 231, 156)),
               (1.0, (222, 215, 140))],
        ring=2.7, ring_col=(24, 24, 24), ring_sigma=0.75,
    ),
    "ability": dict(
        cap=42.0, hscale=0.825, slant=SLANT, track=66.0,
        stops=[(0.0, (140, 211, 222)), (0.20, (165, 239, 247)), (0.38, (192, 255, 255)),
               (0.52, (255, 255, 255)), (0.68, (186, 251, 255)), (0.85, (165, 235, 247)),
               (1.0, (148, 221, 231))],
        ring=2.7, ring_col=(24, 24, 24), ring_sigma=0.75,
    ),
    "attacker": dict(
        cap=42.5, hscale=0.715, slant=SLANT, track=76.0,
        stops=[(0.0, (222, 190, 140)), (0.20, (247, 211, 156)), (0.38, (255, 242, 192)),
               (0.52, (255, 255, 231)), (0.68, (255, 227, 173)), (0.85, (239, 207, 156)),
               (1.0, (222, 186, 132))],
        ring=2.7, ring_col=(27, 26, 27), ring_sigma=0.75,
    ),
    "wrong_way": dict(
        cap=42.0, hscale=0.950, slant=SLANT, track=56.0,
        stops=[(0.0, (255, 123, 90)), (0.20, (255, 134, 99)), (0.38, (255, 194, 166)),
               (0.52, (255, 255, 247)), (0.68, (255, 170, 140)), (0.85, (255, 130, 99)),
               (1.0, (255, 122, 90))],
        ring=2.7, ring_col=(27, 26, 24), ring_sigma=0.75,
    ),
}

# Single-boundary-contour parameters fitted to the 42 px donor silhouettes (mean IoU ~0.94, 0 notches, 1 comp).
_PARAMS: dict[str, tuple[float, ...]] = {
    "A": (243.67, 375.02, 629.08, 518.79, 542.0, 516.0, 444.0, 448.0, -30.91, -0.69, -1.33, 299.28, 174.15),
    "B": (150.52, 40.35, 135.12, 313.03, -1.47, 315.7, 326.59, 519.89, -0.12, 538.28, -0.08, 142.82, 154.63, 52.38, 9.15, 60.0, 61.15, 167.0, 0.98, 0.43, 0.33, 0.62),
    "C": (-9.62, 346.4, -22.0, 690.0, 575.81, 19.37, 530.16, 161.62, 492.0, 672.0, 153.68, 77.7, 68.0, 132.95, 252.25, 131.0, 306.6),
    "D": (149.09, 70.77, 108.85, 319.21, -0.29, 585.0, -0.05, 0.55, 0.58, 0.81, 0.59, 164.3, 440.97, 88.73, 630.72, 0.93, 0.42),
    "E": (147.53, 59.51, 495.0, -14.79, 134.18, 173.26, 101.43, 320.19, 443.14, 255.64, 403.93, 363.7, 158.71, 568.19, 512.72, 618.49),
    "G": (-21.0, 378.88, -7.05, 709.56, 572.38, 44.29, 521.28, 184.0, 145.49, 64.34, 52.41, 588.14, 305.81, 238.04, 387.81, 450.63, 442.0, 550.08, 171.88, 232.79, 188.35, 315.0),
    "I": (158.93, 110.0, 8.06, -3.58),
    "K": (169.15, 128.63, 192.16, 261.12, 380.74, 565.23, 38.8, 328.87, 260.87, 532.25, 184.85, 377.25, -0.75, 13.66),
    "L": (158.91, 146.65, 562.81, 478.24, 614.76, -0.75, 0.61, 5.49),
    "N": (-0.42, 146.47, 419.55, 367.84, 550.0, -8.0, 484.37, 137.03, 174.97, 26.88, -0.48, 7.85),
    "O": (-18.76, 613.71, -4.14, 713.8, 144.98, 145.0, 68.15, 71.0, 142.75, 210.0, 13.93, -41.38, 8.75),
    "P": (152.18, 28.74, 112.34, 291.27, 1.47, 550.0, -0.22, 412.78, 0.70, 0.51, 0.65, 172.94, 395.0, 54.36, 373.98, 162.0),
    "Q": (224.83, 513.45, 388.89, 432.19, 546.25, 831.45),
    "R": (145.0, 44.54, 103.79, 344.5, 2.38, 545.89, -0.18, 368.0, 353.0, 548.0, 14.0, 191.47, 385.04, 163.0, -12.23, 0.28, 173.27, 401.45, 49.9, 342.09, 0.63, 0.55),
    "T": (5.96, 0.85, 555.09, 53.12, 340.21, 86.48, 295.0, 180.56, 181.54, 108.33, 130.27, 2.82),
    "U": (155.25, 43.02, 157.0, 441.52, 289.27, 648.3, 447.5, 395.94, 565.0, -8.0, 547.0, 564.34, 708.67),
    "V": (-30.38, 131.96, 235.96, 541.63, 560.0, -8.0, 317.22, 174.04, 1.5, 11.33),
    "W": (-23.2, 139.92, 205.16, 442.4, 343.45, 471.37, 95.5, 565.28, 409.3, 804.0, -8.0, 597.38, 372.2, 260.26, 157.25, 3.04),
    "Y": (-33.82, 133.61, 252.07, 356.38, 556.0, -8.0, 341.17, 468.08, 305.9, 204.0, 189.39, 474.58, 1.45),
}

KERN: dict[str, float] = {
    "AT": -35.0, "TA": -45.0, "AV": -25.0, "VA": -25.0,
    "TY": -40.0, "AC": -25.0, "WA": -45.0, "AY": -45.0,
    "LV": -30.0, "LE": -15.0, "UP": -15.0, "YA": -30.0,
}


def _shift_contour(c: Contour, dx: float) -> Contour:
    out: Contour = [(c[0][0] + dx, c[0][1])]
    for seg in c[1:]:
        if seg[0] == "L":
            out.append(("L", (seg[1][0] + dx, seg[1][1])))
        else:
            out.append(("C", (seg[1][0] + dx, seg[1][1]), (seg[2][0] + dx, seg[2][1]), (seg[3][0] + dx, seg[3][1])))
    return out


def _normalize_ops(layers: tuple[tuple[str, tuple[Contour, ...]], ...], lsb: float = 14.0, rsb: float = 14.0) -> GlyphOps:
    pos = [c for op, cs in layers if op == "+" for c in cs]
    x0, _, x1, _ = contour_bounds(pos)
    dx = lsb - x0
    shifted = tuple((op, tuple(_shift_contour(c, dx) for c in cs)) for op, cs in layers)
    return GlyphOps(shifted, (x1 - x0) + lsb + rsb)


def _build_raw_o() -> tuple[tuple[str, tuple[Contour, ...]], ...]:
    x_l, x_r, y_t, y_b, thick_l, thick_r, thin_t, thin_b, h_x, h_y, shift, i_shift, y_tilt = _PARAMS["O"]
    cx, cy = (x_l + x_r) * 0.5, (y_t + y_b) * 0.5
    outer = g1_spline([
        (cx + shift, y_t, 0.0, 0.0, h_x, h_x),
        (x_r, cy - y_tilt, 90.0, 90.0, h_y, h_y),
        (cx - shift, y_b, 180.0, 180.0, h_x, h_x),
        (x_l, cy + y_tilt, 270.0, 270.0, h_y, h_y),
    ])
    ix_l, ix_r = x_l + thick_l, x_r - thick_r
    iy_t, iy_b = y_t + thin_t, y_b - thin_b
    icx = (ix_l + ix_r) * 0.5
    ihx, ihy = max(20.0, (ix_r - ix_l) * 0.38), max(20.0, (iy_b - iy_t) * 0.34)
    inner = g1_spline([
        (icx + i_shift, iy_t, 0.0, 0.0, ihx, ihx),
        (ix_r, cy - y_tilt * 0.8, 90.0, 90.0, ihy, ihy),
        (icx - i_shift, iy_b, 180.0, 180.0, ihx, ihx),
        (ix_l, cy + y_tilt * 0.8, 270.0, 270.0, ihy, ihy),
    ])
    return (("+", (outer,)), ("-", (inner,)))


def build_glyph(ch: str) -> GlyphOps:
    if ch == " ":
        return GlyphOps((), 240.0)
    if ch not in _PARAMS:
        raise KeyError(f"actionvec has no glyph for {ch!r}")
    p = _PARAMS[ch]

    if ch == "I":
        w_t, w_b, bow_l, bow_r = p
        c = smart_contour([(32.0, 0.0), (32.0 + w_t, 0.0, bow_r), (32.0 + w_b, CAP), (32.0, CAP, bow_l)])
        return _normalize_ops((("+", (c,)),), 24, 24)

    if ch == "L":
        wt, x_in, y_in, tip_x, tip_y, bow_t, bow_b, bow_l = p
        c = smart_contour([(32.0, 0.0), (32.0 + wt, 0.0, -4.0), (x_in, y_in, bow_t), (tip_x, tip_y, bow_b), (32.0, CAP + 2.0, bow_l)])
        return _normalize_ops((("+", (c,)),), 14, 10)

    if ch == "T":
        bar_tl_x, bar_y0, tip_x, tip_y, rc_x, rc_y, sb_r, sb_l, lc_x, lc_y, bar_bl_y, bow_b = p
        c = smart_contour([(bar_tl_x, bar_y0), (tip_x, tip_y, bow_b), (rc_x, rc_y), (sb_r, CAP), (sb_l, CAP), (lc_x, lc_y), (bar_tl_x, bar_bl_y)])
        return _normalize_ops((("+", (c,)),), 8, 8)

    if ch == "E":
        wt, y_dip, top_r, top_y0, top_y1, cr1_x, cr1_y, mid_y0, mid_r, mid_y0r, mid_y1r, mid_y1, cr2_x, cr2_y, bot_tip_x, bot_tip_y = p
        c = smart_contour([
            (32.0, 0.0), (32.0 + wt, 0.0), (32.0 + wt, y_dip, -6.0), (top_r, top_y0),
            (top_r - 18.0, top_y1, -6.0), (cr1_x, cr1_y), (cr1_x - 4.0, mid_y0, -4.0), (mid_r, mid_y0r),
            (mid_r - 16.0, mid_y1r, -4.0), (cr2_x, mid_y1), (cr2_x - 6.0, cr2_y, -8.0),
            (bot_tip_x, bot_tip_y, -8.0), (32.0, CAP + 2.0),
        ])
        return _normalize_ops((("+", (c,)),), 14, 14)

    if ch == "A":
        tl_x, tr_x, br_x, br_in_x, bb_l, bb_r, bt_l, bt_r, bl_x, bow_r, bow_l, hole_x, hole_y = p
        lerp = lambda a, b, t: a + (b - a) * t
        r_leg_b = lerp(hole_x, br_in_x, (bb_r - hole_y) / max(10.0, CAP - hole_y))
        r_leg_t = lerp(hole_x, br_in_x, (bt_r - hole_y) / max(10.0, CAP - hole_y))
        l_leg_b = lerp(hole_x, bl_x + 34.0, (bb_l - hole_y) / max(10.0, CAP - hole_y))
        l_leg_t = lerp(hole_x, bl_x + 34.0, (bt_l - hole_y) / max(10.0, CAP - hole_y))
        outer = smart_contour([
            (tl_x, 0.0), (tr_x, 0.0, bow_r), (br_x, CAP), (br_in_x, CAP),
            (r_leg_b, bb_r, -3.0), (l_leg_b, bb_l), (bl_x, CAP + 2.0, bow_l),
        ])
        inner = smart_contour([(hole_x, hole_y), (r_leg_t, bt_r), (l_leg_t, bt_l)])
        return _normalize_ops((("+", (outer,)), ("-", (inner,))), 8, 12)

    if ch == "K":
        wt, wb, ct_x, ct_y, arm_tl_x, arm_tr_x, arm_tr_y, j_x, j_y, leg_tip_x, cb_x, cb_y, bow_u, bow_l = p
        c = smart_contour([
            (32.0, 0.0), (32.0 + wt, 0.0), (ct_x, ct_y, bow_u), (arm_tl_x, -4.0),
            (arm_tr_x, arm_tr_y, -8.0), (j_x, j_y, bow_l), (leg_tip_x, CAP + 2.0, -6.0),
            (cb_x, cb_y), (32.0 + wb, CAP), (32.0, CAP),
        ])
        return _normalize_ops((("+", (c,)),), 14, 12)

    if ch == "V":
        tl_x, tl_r, vin_x, vin_y, tr_x, tr_y, br_x, bl_x, bow_r, bow_l = p
        c = smart_contour([(tl_x, 0.0), (tl_r, 0.0), (vin_x, vin_y, -2.0), (tr_x, tr_y, bow_r), (br_x, CAP + 2.0), (bl_x, CAP + 2.0, bow_l)])
        return _normalize_ops((("+", (c,)),), 8, 8)

    if ch == "Y":
        tl_x, tl_r, vin_x, vin_y, tr_x, tr_y, cr_x, cr_y, sb_r, sb_l, cl_x, cl_y, bow_r = p
        c = smart_contour([(tl_x, 0.0), (tl_r, 0.0), (vin_x, vin_y, -6.0), (tr_x, tr_y, bow_r), (cr_x, cr_y), (sb_r, CAP), (sb_l, CAP), (cl_x, cl_y)])
        return _normalize_ops((("+", (c,)),), 8, 8)

    if ch == "N":
        tl_x, tl_r, vbr_x, vbr_y, tr_x, tr_y, br_x, ctl_x, ctl_y, bl_x, bow_r, bow_l = p
        c = smart_contour([(tl_x, 0.0), (tl_r, 0.0), (vbr_x, vbr_y, -6.0), (tr_x, tr_y, bow_r), (br_x, CAP + 4.0), (ctl_x, ctl_y), (bl_x, CAP + 4.0, bow_l)])
        return _normalize_ops((("+", (c,)),), 14, 12)

    if ch == "W":
        tl_x, tl_r, v1_x, v1_y, mtl_x, mtr_x, m_y, v2_x, v2_y, tr_x, tr_y, br_x, mc_x, mc_y, bl_x, bow_r = p
        c = smart_contour([
            (tl_x, 0.0), (tl_r, 0.0), (v1_x, v1_y), (mtl_x, m_y), (mtr_x, m_y),
            (v2_x, v2_y, -6.0), (tr_x, tr_y, bow_r), (br_x, CAP + 4.0), (mc_x, mc_y), (bl_x, CAP + 4.0),
        ])
        return _normalize_ops((("+", (c,)),), 8, 8)

    if ch == "P":
        wt, y_dip, wb, x_top_pk, y_top_pk, bx_max, by_peak, by_bot, h_top, h_bot, hy, ix_l, ix_r, iy_t, iy_b, stem_jx = p
        ym = ry = by_bot * 0.5
        outer = smart_contour([
            (32.0, 0.0), (32.0 + wt, 0.0),
            (32.0 + wt, y_dip, ("A", 352.0, (x_top_pk - 32.0 - wt) * 0.55, 0.0, (x_top_pk - 32.0 - wt) * 0.45)),
            (x_top_pk, y_top_pk, ("A", 0.0, (bx_max - x_top_pk) * h_top, 90.0, ry * hy)),
            (bx_max, ym + ry * by_peak, ("A", 90.0, ry * hy, 180.0, (bx_max - stem_jx) * h_bot)),
            (stem_jx, by_bot), (32.0 + wb, CAP), (32.0, CAP),
        ])
        irx, iry, iym = max(14.0, ix_r - ix_l), max(12.0, (iy_b - iy_t) * 0.5), (iy_t + iy_b) * 0.5
        inner = g1_spline([
            (ix_l, iy_t, 270.0, 0.0, 0.0, irx * h_top),
            (ix_r, iym + iry * by_peak * 0.7, 90.0, 90.0, iry * hy, iry * hy),
            (ix_l, iy_b, 180.0, 270.0, irx * h_bot, 0.0),
        ])
        return _normalize_ops((("+", (outer,)), ("-", (inner,))), 14, 12)

    if ch == "D":
        wt, y_dip, xb_j, x_top_pk, y_top_pk, bx_max, by_peak, h_top, h_bot, hy_t, hy_b, ix_l, ix_r, iy_t, iy_b, ih_t, ih_b = p
        ym = ry = CAP * 0.5
        outer = smart_contour([
            (32.0, 0.0), (32.0 + wt, 0.0),
            (32.0 + wt, y_dip, ("A", 352.0, (x_top_pk - 32.0 - wt) * 0.55, 0.0, (x_top_pk - 32.0 - wt) * 0.45)),
            (x_top_pk, y_top_pk, ("A", 0.0, (bx_max - x_top_pk) * h_top, 90.0, ry * hy_t)),
            (bx_max, ym + ry * by_peak, ("A", 90.0, ry * hy_b, 180.0, (bx_max - xb_j) * h_bot)),
            (xb_j, CAP), (32.0, CAP),
        ])
        irx, iry, iym = max(14.0, ix_r - ix_l), max(12.0, (iy_b - iy_t) * 0.5), (iy_t + iy_b) * 0.5
        inner = g1_spline([
            (ix_l, iy_t, 270.0, 0.0, 0.0, irx * ih_t),
            (ix_r, iym + iry * by_peak * 0.7, 90.0, 90.0, iry * hy_t, iry * hy_b),
            (ix_l, iy_b, 180.0, 270.0, irx * ih_b, 0.0),
        ])
        return _normalize_ops((("+", (outer,)), ("-", (inner,))), 14, 14)

    if ch == "B":
        wt, y_dip, xb_j, x_top_pk, y_top_pk, ymid, wx, x1, yp1, x2, yp2, th1, th2, tt1, tb1, tt2, tb2, ix_l, h1, h2, hy1, hy2 = p
        ry1, ry2 = ymid * 0.5, (CAP - ymid) * 0.5
        outer = smart_contour([
            (32.0, 0.0), (32.0 + wt, 0.0),
            (32.0 + wt, y_dip, ("A", 352.0, (x_top_pk - 32.0 - wt) * 0.55, 0.0, (x_top_pk - 32.0 - wt) * 0.45)),
            (x_top_pk, y_top_pk, ("A", 0.0, (x1 - x_top_pk) * h1, 90.0, ry1 * hy1)),
            (x1, ry1 + ry1 * yp1, ("A", 90.0, ry1 * hy1, 175.0, (x1 - wx) * 0.62)),
            (wx, ymid, ("A", 5.0, (x2 - wx) * 0.62, 90.0, ry2 * hy2)),
            (x2, ymid + ry2 + ry2 * yp2, ("A", 90.0, ry2 * hy2, 180.0, (x2 - xb_j) * h2)),
            (xb_j, CAP), (32.0, CAP),
        ])
        i1_r = max(ix_l + 24.0, x1 - th1)
        i1_ym, i1_ry = (tt1 + (ymid - tb1)) * 0.5, max(12.0, (ymid - tb1 - tt1) * 0.5)
        inner1 = g1_spline([
            (ix_l, tt1, 270.0, 0.0, 0.0, (i1_r - ix_l) * h1),
            (i1_r, i1_ym, 90.0, 90.0, i1_ry * hy1, i1_ry * hy1),
            (ix_l, ymid - tb1, 180.0, 270.0, (i1_r - ix_l) * 0.60, 0.0),
        ])
        i2_r = max(ix_l + 24.0, x2 - th2)
        i2_ym, i2_ry = (ymid + tt2 + (CAP - tb2)) * 0.5, max(12.0, (CAP - tb2 - (ymid + tt2)) * 0.5)
        inner2 = g1_spline([
            (ix_l, ymid + tt2, 270.0, 0.0, 0.0, (i2_r - ix_l) * 0.60),
            (i2_r, i2_ym, 90.0, 90.0, i2_ry * hy2, i2_ry * hy2),
            (ix_l, CAP - tb2, 180.0, 270.0, (i2_r - ix_l) * h2, 0.0),
        ])
        return _normalize_ops((("+", (outer,)), ("-", (inner1, inner2))), 14, 14)

    if ch == "R":
        wt, y_dip, wb, x_top_pk, y_top_pk, bx_max, by_peak, wy_out, wx_out, leg_r_x, leg_w, cr_x, cr_y, stem_jx, bow_lo, bow_li, ix_l, ix_r, iy_t, iy_b, h_top, hy = p
        ym = ry = wy_out * 0.5
        outer = smart_contour([
            (32.0, 0.0), (32.0 + wt, 0.0),
            (32.0 + wt, y_dip, ("A", 352.0, (x_top_pk - 32.0 - wt) * 0.55, 0.0, (x_top_pk - 32.0 - wt) * 0.45)),
            (x_top_pk, y_top_pk, ("A", 0.0, (bx_max - x_top_pk) * h_top, 90.0, ry * hy)),
            (bx_max, ym + ry * by_peak, ("A", 90.0, ry * hy, 155.0, (bx_max - wx_out) * 0.62)),
            (wx_out, wy_out, bow_lo), (leg_r_x, CAP + 2.0), (leg_r_x - leg_w, CAP + 2.0, bow_li),
            (cr_x, cr_y), (stem_jx, cr_y + 18.0), (32.0 + wb, CAP), (32.0, CAP),
        ])
        irx, iry, iym = max(14.0, ix_r - ix_l), max(12.0, (iy_b - iy_t) * 0.5), (iy_t + iy_b) * 0.5
        inner = g1_spline([
            (ix_l, iy_t, 270.0, 0.0, 0.0, irx * h_top),
            (ix_r, iym + iry * by_peak * 0.6, 90.0, 90.0, iry * hy, iry * hy),
            (ix_l, iy_b, 180.0, 270.0, irx * 0.60, 0.0),
        ])
        return _normalize_ops((("+", (outer,)), ("-", (inner,))), 14, 12)

    if ch == "C":
        x_l, y_l, y_t, y_b, top_x, top_y, hook_x, hook_y, bot_x, bot_y, thick_l, thin_t, thin_b, hy_ot, hy_ob, hy_i, mid_x = p
        c_shape = g1_spline([
            (top_x, top_y, 115.0, 200.0, 0.0, 95.0),
            (mid_x, y_t, 180.0, 180.0, 125.0, 165.0),
            (x_l, y_l, 90.0, 90.0, hy_ot, hy_ob),
            (mid_x + 12.0, y_b, 0.0, 0.0, 160.0, 115.0),
            (bot_x, bot_y, 174.0, 186.0, 72.0, 90.0),
            (mid_x + 4.0, y_b - thin_b, 180.0, 180.0, 88.0, 115.0),
            (x_l + thick_l, y_l, 270.0, 270.0, hy_i, hy_i),
            (mid_x + 8.0, y_t + thin_t, 0.0, 0.0, 105.0, 88.0),
            (hook_x, hook_y, 28.0, 295.0, 44.0, 0.0),
        ])
        return _normalize_ops((("+", (c_shape,)),), 12, 12)

    if ch == "G":
        x_l, y_l, y_t, y_b, top_x, top_y, hook_x, hook_y, thick_l, thin_t, thin_b, sp_xr, sp_yr, sp_xl, sp_yl, sp_xi, sp_yi, br_x, hy_ot, hy_ob, hy_i, mid_x = p
        c = smart_contour([
            (top_x, top_y, ("A", 200.0, 95.0, 180.0, 125.0)),
            (mid_x, y_t, ("A", 180.0, 165.0, 90.0, hy_ot)),
            (x_l, y_l, ("A", 90.0, hy_ob, 0.0, 165.0)),
            (mid_x + 24.0, y_b, ("A", 0.0, 100.0, 180.0, 0.0)),
            (br_x, y_b - 6.0), (sp_xr, sp_yr), (sp_xl, sp_yl), (sp_xi, sp_yi),
            (br_x - 108.0, y_b - thin_b - 10.0, ("A", 180.0, 75.0, 180.0, 90.0)),
            (mid_x + 12.0, y_b - thin_b, ("A", 180.0, 115.0, 270.0, hy_i)),
            (x_l + thick_l, y_l, ("A", 270.0, hy_i, 0.0, 105.0)),
            (mid_x + 8.0, y_t + thin_t, ("A", 0.0, 88.0, 28.0, 44.0)),
            (hook_x, hook_y),
        ])
        return _normalize_ops((("+", (c,)),), 12, 14)

    if ch == "U":
        wt, l_x, l_mid_x, l_mid_y, bot_x, bot_y_in, r_mid_x, r_mid_y, r_top_x, r_top_y, r_out_x, r_out_y, bot_out_y = p
        outer = g1_spline([
            (l_x, 0.0, 270.0, 0.0, 0.0, 0.0), (l_x + wt, 0.0, 0.0, 94.0, 0.0, 160.0),
            (l_mid_x, l_mid_y, 94.0, 92.0, 145.0, 120.0), (bot_x, bot_y_in, 0.0, 0.0, 88.0, 98.0),
            (r_mid_x, r_mid_y, 286.0, 284.0, 115.0, 145.0), (r_top_x, r_top_y, 282.0, 110.0, 145.0, 180.0),
            (r_out_x, r_out_y, 114.0, 126.0, 145.0, 125.0), (bot_x - 16.0, bot_out_y, 180.0, 180.0, 145.0, 145.0),
            (l_x - 6.0, l_mid_y + 16.0, 270.0, 272.0, 140.0, 160.0),
        ])
        return _normalize_ops((("+", (outer,)),), 14, 10)

    if ch == "O":
        return _normalize_ops(_build_raw_o(), 12, 12)

    if ch == "Q":
        t_x0, t_y0, t_x1, t_y1, t_x2, t_y2 = p
        tail = g1_spline([
            (t_x0, t_y0, 220.0, 25.0, 0.0, 55.0),
            (t_x1, t_y1, 320.0, 78.0, 45.0, 100.0),
            (t_x2, t_y2, 80.0, 240.0, 95.0, 105.0),
        ])
        return _normalize_ops((*_build_raw_o(), ("+", (tail,))), 12, 12)

    raise KeyError(f"actionvec has no glyph for {ch!r}")


def render(text: str, scale: float = 1.0, style: str = "level_up",
           hscale: float | None = None, max_width: float | None = None):
    return render_word(text, build_glyph, CAP, STYLES[style], scale=scale,
                       hscale_override=hscale, asc_design=72.0, desc_design=140.0, kern=KERN,
                       max_width_px=max_width)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--batch", type=Path)
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("text", nargs="?")
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--style", default="level_up", choices=sorted(STYLES))
    args = parser.parse_args()
    if args.batch:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        reqs = json.loads(args.batch.read_text(encoding="utf-8"))
        meta = []
        for idx, req in enumerate(reqs):
            lbl = render(req["text"], float(req.get("scale", 1.0)), req["style"],
                         req.get("hscale"), req.get("max_width"))
            p = args.out_dir / f"{idx}.png"
            lbl.image.save(p)
            meta.append({"file": p.name, "baseline": lbl.baseline, "ink": list(lbl.ink), "pen": lbl.pen, "advance": lbl.advance})
        (args.out_dir / "metrics.json").write_text(json.dumps(meta), encoding="utf-8")
    else:
        render(args.text, args.scale, args.style).emit(args.output)
