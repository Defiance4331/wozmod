"""Direct-contour Neo-Grotesk parametric typeface for MenuSans round styles.

Design space: y runs down from cap line (y=0) to baseline (y=CAP=20.0).
Every glyph emits closed Cairo-ready contours directly (outer CW, holes CCW) with
no stroke-expansion or FontForge overlap merge, eliminating butt-cap notches and
steps across all weights.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import math


CAP = 20.0


@dataclass(frozen=True)
class FaceParams:
    """Shared geometric grammar for the Neo-Grotesk round base face."""

    # Vertical metrics (in CAP=20.0 units, baseline at y=20.0)
    x_height: float = 14.28875
    overshoot: float = 0.214
    cap_overshoot: float = 0.52
    descender: float = 5.5375
    baseline_y: float = 0.163
    t_top: float = 1.84875
    t_bar_y: float = 5.965
    dot_top: float = 0.0
    dot_h: float = 3.40625

    # Shared stroke weights (vertical & horizontal, cap vs lowercase)
    cap_v: float = 3.2375
    cap_h: float = 3.00
    low_v: float = 2.8575
    low_h: float = 2.6175
    diag_cap: float = 3.44375
    diag_low: float = 2.90125
    thin_stem: float = 2.85

    # Bowl / arch curve grammar (shared across all round glyphs)
    k_out: float = 0.585
    k_in: float = 0.5865
    bowl_flat: float = 0.1805
    arch_k: float = 0.664
    join_dip: float = 1.45625
    e_bar_y: float = 12.495
    e_bar_h: float = 2.30
    e_gap: float = 1.43
    c_gap_top: float = 5.378
    c_gap_bot: float = 5.5625
    C_gap_top: float = 7.37075
    C_gap_bot: float = 6.9125
    k_arm_y: float = 0.4142
    k_join_x: float = 0.351
    r_arm_thick: float = 1.10

    # Lowercase widths (in CAP=20 units at style width=1.0)
    w_o: float = 13.79175
    w_round: float = 12.8525  # a, b, c, d, e, p, q
    w_n: float = 12.1455  # h, n, u
    w_m: float = 19.19025
    w_r: float = 8.3625
    w_s: float = 12.15
    w_t: float = 9.4735
    w_f: float = 9.25
    w_v: float = 14.17875
    w_w: float = 19.6005
    w_x: float = 13.00
    w_y: float = 14.24375
    w_z: float = 12.10
    w_k: float = 12.1705
    w_g: float = 14.23

    # Uppercase widths
    w_A: float = 19.757
    w_B: float = 16.30
    w_C: float = 17.234
    w_D: float = 17.35
    w_E: float = 15.10
    w_F: float = 14.402
    w_G: float = 17.65
    w_H: float = 17.05
    w_I: float = 3.475
    w_J: float = 12.60
    w_K: float = 17.122
    w_L: float = 13.85
    w_M: float = 20.15
    w_N: float = 17.05
    w_O: float = 17.95
    w_P: float = 15.95
    w_Q: float = 17.95
    w_R: float = 17.15
    w_S: float = 15.95
    w_T: float = 15.80
    w_U: float = 16.95
    w_V: float = 19.34525
    w_W: float = 23.60
    w_X: float = 17.45
    w_Y: float = 17.25
    w_Z: float = 15.85

    # Digit box width
    w_digit: float = 13.80

    # Edge-class sidebearings (in CAP=20 units)
    sb_straight: float = 2.042
    sb_round: float = 1.198
    sb_open: float = 0.752
    sb_diag: float = 0.758
    sb_narrow: float = 1.690
    sb_cap_left: float = 1.350
    sb_cap_right: float = 1.134

    # Shared structural proportions
    A_bar_y: float = 13.48425
    F_bar_y: float = 10.065
    P_waist_y: float = 11.630
    B_waist_y: float = 8.95
    S_waist_y: float = 9.65
    s_waist_y: float = 12.45
    s_top_cut: float = 0.285
    s_bot_cut: float = 0.318
    s_slope: float = 0.16
    s_spine_thick: float = 1.05
    s_k_out: float = 0.65
    s_k_in: float = 0.59
    s_spine_pull: float = 0.94
    a_waist_y: float = 11.98375
    g_upper_frac: float = 0.3332
    g_lower_top: float = 17.09125
    w_valley: float = 0.2778
    y_foot: float = -0.017

    def to_dict(self) -> dict:
        return asdict(self)


def _sample_contour(c, steps: int = 8) -> list[tuple[float, float]]:
    pts = [c[0]]
    p0 = c[0]
    for seg in c[1:]:
        if seg[0] == "L":
            p0 = seg[1]
            pts.append(p0)
        else:
            p1, p2, p3 = seg[1], seg[2], seg[3]
            for i in range(1, steps + 1):
                t = i / steps
                mt = 1.0 - t
                pts.append(
                    (
                        mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0],
                        mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1],
                    )
                )
            p0 = p3
    return pts


def _signed_area(c) -> float:
    pts = _sample_contour(c)
    area = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def _reverse_contour(c):
    segs = c[1:]
    end = segs[-1][-1]
    out = [end]
    for i in range(len(segs) - 1, -1, -1):
        seg = segs[i]
        prev = c[0] if i == 0 else segs[i - 1][-1]
        if seg[0] == "L":
            out.append(("L", prev))
        else:
            out.append(("C", seg[2], seg[1], prev))
    return out


def _clean_contour(c, *, hole: bool = False):
    """Drop zero-length segments and enforce CW (outer) or CCW (hole) winding."""
    out = [c[0]]
    cur = c[0]
    for seg in c[1:]:
        nxt = seg[-1]
        if seg[0] == "L" and math.hypot(nxt[0] - cur[0], nxt[1] - cur[1]) < 1e-6:
            continue
        out.append(seg)
        cur = nxt
    if math.hypot(cur[0] - out[0][0], cur[1] - out[0][1]) > 1e-6:
        out.append(("L", out[0]))
    area = _signed_area(out)
    if (hole and area > 0) or (not hole and area < 0):
        out = _reverse_contour(out)
    return out


def _bbox(paths) -> tuple[float, float, float, float]:
    xs, ys = [], []
    for c in paths:
        for x, y in _sample_contour(c, steps=16):
            xs.append(x)
            ys.append(y)
    return (min(xs), min(ys), max(xs), max(ys))


def _rect(x0: float, y0: float, x1: float, y1: float, *, hole: bool = False):
    return _clean_contour(
        [(x0, y0), ("L", (x1, y0)), ("L", (x1, y1)), ("L", (x0, y1)), ("L", (x0, y0))],
        hole=hole,
    )


def _poly(pts: list[tuple[float, float]], *, hole: bool = False):
    c = [pts[0]] + [("L", p) for p in pts[1:]] + [("L", pts[0])]
    return _clean_contour(c, hole=hole)


def _translate_paths(paths, dx: float = 0.0, dy: float = 0.0):
    if not dx and not dy:
        return paths
    return [
        [(c[0][0] + dx, c[0][1] + dy)]
        + [(seg[0], *((x + dx, y + dy) for x, y in seg[1:])) for seg in c[1:]]
        for c in paths
    ]


def _stadium_oval(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    flat: float,
    k: float,
    *,
    hole: bool = False,
):
    """Smooth straight-sided Neo-Grotesk oval (CW outer, CCW hole)."""
    xm = 0.5 * (x0 + x1)
    ym = 0.5 * (y0 + y1)
    rx = 0.5 * (x1 - x0)
    ry = 0.5 * (y1 - y0)
    sf = max(0.0, min(0.45, flat)) * ry
    yt = ym - sf
    yb = ym + sf
    ry_c = max(0.05, yt - y0)
    kx = rx * k
    ky = ry_c * k
    c = [
        (xm, y0),
        ("C", (xm + kx, y0), (x1, yt - ky), (x1, yt)),
        ("L", (x1, yb)),
        ("C", (x1, yb + ky), (xm + kx, y1), (xm, y1)),
        ("C", (xm - kx, y1), (x0, yb + ky), (x0, yb)),
        ("L", (x0, yt)),
        ("C", (x0, yt - ky), (xm - kx, y0), (xm, y0)),
    ]
    return _clean_contour(c, hole=hole)


def _d_bowl_counter(x_left: float, x_right: float, y_top: float, y_bot: float, r_frac: float, k: float):
    """D-shaped inner counter for B, D, P, R (CCW hole)."""
    ym = 0.5 * (y_top + y_bot)
    ry = 0.5 * (y_bot - y_top)
    rx = max(0.2, min((x_right - x_left) * r_frac, ry * 1.15))
    xs = x_right - rx
    ky = ry * k
    kx = rx * k
    c = [
        (x_left, y_top),
        ("L", (xs, y_top)),
        ("C", (xs + kx, y_top), (x_right, ym - ky), (x_right, ym)),
        ("C", (x_right, ym + ky), (xs + kx, y_bot), (xs, y_bot)),
        ("L", (x_left, y_bot)),
        ("L", (x_left, y_top)),
    ]
    return _clean_contour(c, hole=True)


def _diag_line_x(x0: float, y0: float, x1: float, y1: float, y: float) -> float:
    return x0 + (x1 - x0) * (y - y0) / (y1 - y0)


def _intersect_lines(p1, p2, p3, p4):
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-9:
        return p2
    px = ((x1 * y2 - y1 * x2) * (x3 - x4) - (x1 - x2) * (x3 * y4 - y3 * x4)) / den
    py = ((x1 * y2 - y1 * x2) * (y3 - y4) - (y1 - y2) * (x3 * y4 - y3 * x4)) / den
    return (px, py)


def _capsule_bar(x0: float, y0: float, x1: float, y1: float, thickness: float):
    """Parallelogram stroke between (x0,y0) and (x1,y1) of perpendicular width `thickness`."""
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return _rect(x0 - thickness / 2, y0 - thickness / 2, x0 + thickness / 2, y0 + thickness / 2)
    nx, ny = -dy / length * (thickness / 2), dx / length * (thickness / 2)
    return _poly([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)])


# ---------------------------------------------------------------------------
# Lowercase builders
# ---------------------------------------------------------------------------


def _build_e(p: FaceParams):
    w = p.w_round
    xt = CAP - p.x_height - p.overshoot
    yb = CAP + p.overshoot
    h = yb - xt
    sv, sh = p.low_v, p.low_h
    bar_h = p.e_bar_h
    bar_c = p.e_bar_y
    bar_t = bar_c - bar_h / 2
    bar_b = bar_c + bar_h / 2
    end_y = min(yb - sh - 0.3, bar_b + p.e_gap)

    xm, ym = w / 2, (xt + yb) / 2
    rx, ry = w / 2, h / 2
    sf = max(0.0, min(0.35, p.bowl_flat)) * ry
    yt_out = min(bar_t - 0.2, ym - sf)
    yb_out = max(end_y + 0.1, ym + sf)
    ry_t = max(0.2, yt_out - xt)
    ry_b = max(0.2, yb - yb_out)

    ix0, ix1 = sv, w - sv
    ixm = w / 2
    irx = max(0.3, (ix1 - ix0) / 2)
    ib_in = max(end_y + 0.05, yb - sh - (yb - yb_out) * 0.65)
    iry_b = max(0.2, (yb - sh) - ib_in)

    outer = _clean_contour(
        [
            (w, bar_b),
            ("L", (ix0, bar_b)),
            ("L", (ix0, ib_in)),
            ("C", (ix0, ib_in + iry_b * p.k_in), (ixm - irx * p.k_in, yb - sh), (ixm, yb - sh)),
            ("C", (ixm + irx * p.k_in, yb - sh), (ix1, ib_in + iry_b * p.k_in), (ix1, ib_in)),
            ("L", (ix1, end_y)),
            ("L", (w, end_y)),
            ("L", (w, yb_out)),
            ("C", (w, yb_out + ry_b * p.k_out), (xm + rx * p.k_out, yb), (xm, yb)),
            ("C", (xm - rx * p.k_out, yb), (0.0, yb_out + ry_b * p.k_out), (0.0, yb_out)),
            ("L", (0.0, yt_out)),
            ("C", (0.0, yt_out - ry_t * p.k_out), (xm - rx * p.k_out, xt), (xm, xt)),
            ("C", (xm + rx * p.k_out, xt), (w, yt_out - ry_t * p.k_out), (w, yt_out)),
            ("L", (w, bar_b)),
        ],
        hole=False,
    )

    it_in = min(bar_t - 0.1, xt + sh + (yt_out - xt) * 0.65)
    iry_t = max(0.2, it_in - (xt + sh))
    inner = _clean_contour(
        [
            (ix0, bar_t),
            ("L", (ix1, bar_t)),
            ("L", (ix1, it_in)),
            ("C", (ix1, it_in - iry_t * p.k_in), (ixm + irx * p.k_in, xt + sh), (ixm, xt + sh)),
            ("C", (ixm - irx * p.k_in, xt + sh), (ix0, it_in - iry_t * p.k_in), (ix0, it_in)),
            ("L", (ix0, bar_t)),
        ],
        hole=True,
    )
    return [outer, inner]


def _build_c(p: FaceParams):
    w = p.w_round
    xt = CAP - p.x_height - p.overshoot
    yb = CAP + p.overshoot
    h = yb - xt
    sv, sh = p.low_v, p.low_h
    xm, ym = w / 2, (xt + yb) / 2
    rx, ry = w / 2, h / 2
    sf = max(0.0, min(0.35, p.bowl_flat)) * ry
    top_cut = xt + p.c_gap_top
    bot_cut = yb - p.c_gap_bot
    yt_out = min(top_cut - 0.15, ym - sf)
    yb_out = max(bot_cut + 0.15, ym + sf)
    ry_t = max(0.2, yt_out - xt)
    ry_b = max(0.2, yb - yb_out)

    ix0, ix1 = sv, w - sv
    irx = max(0.3, (ix1 - ix0) / 2)
    it_in = min(top_cut - 0.1, xt + sh + (yt_out - xt) * 0.65)
    ib_in = max(bot_cut + 0.1, yb - sh - (yb - yb_out) * 0.65)
    iry_t = max(0.2, it_in - (xt + sh))
    iry_b = max(0.2, (yb - sh) - ib_in)

    c = _clean_contour(
        [
            (w, top_cut),
            ("L", (ix1, top_cut)),
            ("L", (ix1, it_in)),
            ("C", (ix1, it_in - iry_t * p.k_in), (xm + irx * p.k_in, xt + sh), (xm, xt + sh)),
            ("C", (xm - irx * p.k_in, xt + sh), (ix0, it_in - iry_t * p.k_in), (ix0, it_in)),
            ("L", (ix0, ib_in)),
            ("C", (ix0, ib_in + iry_b * p.k_in), (xm - irx * p.k_in, yb - sh), (xm, yb - sh)),
            ("C", (xm + irx * p.k_in, yb - sh), (ix1, ib_in + iry_b * p.k_in), (ix1, ib_in)),
            ("L", (ix1, bot_cut)),
            ("L", (w, bot_cut)),
            ("L", (w, yb_out)),
            ("C", (w, yb_out + ry_b * p.k_out), (xm + rx * p.k_out, yb), (xm, yb)),
            ("C", (xm - rx * p.k_out, yb), (0.0, yb_out + ry_b * p.k_out), (0.0, yb_out)),
            ("L", (0.0, yt_out)),
            ("C", (0.0, yt_out - ry_t * p.k_out), (xm - rx * p.k_out, xt), (xm, xt)),
            ("C", (xm + rx * p.k_out, xt), (w, yt_out - ry_t * p.k_out), (w, yt_out)),
            ("L", (w, top_cut)),
        ],
        hole=False,
    )
    return [c]


def _build_o(p: FaceParams):
    w = p.w_o
    xt = CAP - p.x_height - p.overshoot
    yb = CAP + p.overshoot
    sv, sh = p.low_v, p.low_h
    outer = _stadium_oval(0.0, xt, w, yb, p.bowl_flat, p.k_out, hole=False)
    inner = _stadium_oval(sv, xt + sh, w - sv, yb - sh, p.bowl_flat * 0.85, p.k_in, hole=True)
    return [outer, inner]


def _build_bdpq(ch: str, p: FaceParams):
    """Single-piece clean outer contour + oval counter for b, d, p, q."""
    w = p.w_round
    xt_flat = CAP - p.x_height
    xt = xt_flat - p.overshoot
    yb = CAP + p.overshoot
    sv, sh = p.low_v, p.low_h
    ym = (xt + yb) / 2
    ry = (yb - xt) / 2
    sf = max(0.0, min(0.32, p.bowl_flat)) * ry
    yt_s = ym - sf
    yb_s = ym + sf
    ry_c = max(0.2, yt_s - xt)

    stem_top = 0.0 if ch in "bd" else xt_flat
    stem_bot = CAP if ch in "bd" else CAP + p.descender
    right_stem = ch in "dq"
    crotch = p.join_dip

    def build_p_like(top_y, bot_y):
        bx_mid = sv + (w - sv) * 0.44
        rx_r = w - bx_mid
        rx_l = bx_mid - sv
        c_top = xt + crotch
        c_bot = yb - crotch
        pts = [
            (0.0, top_y),
            ("L", (sv, top_y)),
            ("L", (sv, c_top)),
            ("C", (sv + rx_l * 0.35, xt + sh * 0.25), (bx_mid - rx_l * p.k_out, xt), (bx_mid, xt)),
            ("C", (bx_mid + rx_r * p.k_out, xt), (w, yt_s - ry_c * p.k_out), (w, yt_s)),
            ("L", (w, yb_s)),
            ("C", (w, yb_s + ry_c * p.k_out), (bx_mid + rx_r * p.k_out, yb), (bx_mid, yb)),
            ("C", (bx_mid - rx_l * p.k_out, yb), (sv + rx_l * 0.35, yb - sh * 0.25), (sv, c_bot)),
            ("L", (sv, bot_y)),
            ("L", (0.0, bot_y)),
            ("L", (0.0, top_y)),
        ]
        inner = _stadium_oval(sv, xt + sh, w - sv, yb - sh, p.bowl_flat * 0.8, p.k_in, hole=True)
        return [_clean_contour(pts, hole=False), inner]

    paths = build_p_like(stem_top, stem_bot)
    if right_stem:
        mirrored = []
        for idx, c in enumerate(paths):
            nc = [(w - c[0][0], c[0][1])]
            for seg in c[1:]:
                nc.append((seg[0], *((w - x, y) for x, y in seg[1:])))
            mirrored.append(_clean_contour(nc, hole=(idx > 0)))
        paths = mirrored
    return paths


def _build_hnm(ch: str, p: FaceParams):
    sv, sh = p.low_v, p.low_h
    xt_flat = CAP - p.x_height
    xt = xt_flat - p.overshoot
    stem_top = 0.0 if ch == "h" else xt_flat
    arches = 2 if ch == "m" else 1
    w = p.w_m if ch == "m" else p.w_n
    crotch = p.join_dip

    if arches == 1:
        ax_mid = sv + (w - sv) * 0.45
        rx_r = w - ax_mid
        rx_l = ax_mid - sv
        arch_end_y = xt + (w - sv) * 0.50
        ry_out = max(0.3, arch_end_y - xt)
        ix0, ix1 = sv, w - sv
        ixm = (ix0 + ix1) / 2
        irx = max(0.3, (ix1 - ix0) / 2)
        iy_top = xt + sh
        iy_drop = iy_top + irx * 0.95
        c = _clean_contour(
            [
                (0.0, stem_top),
                ("L", (sv, stem_top)),
                ("L", (sv, xt + crotch)),
                ("C", (sv + rx_l * 0.35, xt + sh * 0.25), (ax_mid - rx_l * p.arch_k, xt), (ax_mid, xt)),
                ("C", (ax_mid + rx_r * p.arch_k, xt), (w, arch_end_y - ry_out * p.arch_k), (w, arch_end_y)),
                ("L", (w, CAP)),
                ("L", (ix1, CAP)),
                ("L", (ix1, iy_drop)),
                ("C", (ix1, iy_drop - (iy_drop - iy_top) * p.k_in), (ixm + irx * p.k_in, iy_top), (ixm, iy_top)),
                ("C", (ixm - irx * p.k_in, iy_top), (ix0, iy_drop - (iy_drop - iy_top) * p.k_in), (ix0, iy_drop)),
                ("L", (ix0, CAP)),
                ("L", (0.0, CAP)),
                ("L", (0.0, stem_top)),
            ],
            hole=False,
        )
        return [c]

    m_sv = min(sv * 0.96, w * 0.24)
    mid_l = (w - m_sv) / 2
    mid_r = mid_l + m_sv
    a1_mid = m_sv + (mid_r - m_sv) * 0.48
    a2_mid = mid_r + (w - mid_r) * 0.48
    rx1_l, rx1_r = a1_mid - m_sv, mid_r - a1_mid
    rx2_l, rx2_r = a2_mid - mid_r, w - a2_mid
    end_y = xt + (w - mid_r) * 0.56
    ry_out = max(0.3, end_y - xt)
    iy_top = xt + sh

    def inner_arch(x0, x1):
        xm = (x0 + x1) / 2
        rx = max(0.25, (x1 - x0) / 2)
        yd = iy_top + rx * 1.1
        return [
            ("L", (x1, yd)),
            ("C", (x1, yd - (yd - iy_top) * p.k_in), (xm + rx * p.k_in, iy_top), (xm, iy_top)),
            ("C", (xm - rx * p.k_in, iy_top), (x0, yd - (yd - iy_top) * p.k_in), (x0, yd)),
            ("L", (x0, CAP)),
        ]

    c = _clean_contour(
        [
            (0.0, stem_top),
            ("L", (m_sv, stem_top)),
            ("L", (m_sv, xt + crotch)),
            ("C", (m_sv + rx1_l * 0.35, xt + sh * 0.25), (a1_mid - rx1_l * p.arch_k, xt), (a1_mid, xt)),
            ("C", (a1_mid + rx1_r * p.arch_k, xt), (mid_r - m_sv * 0.15, xt + crotch * 0.85), (mid_r, xt + crotch)),
            ("C", (mid_r + rx2_l * 0.35, xt + sh * 0.25), (a2_mid - rx2_l * p.arch_k, xt), (a2_mid, xt)),
            ("C", (a2_mid + rx2_r * p.arch_k, xt), (w, end_y - ry_out * p.arch_k), (w, end_y)),
            ("L", (w, CAP)),
            ("L", (w - m_sv, CAP)),
            *inner_arch(mid_r, w - m_sv),
            ("L", (mid_l, CAP)),
            *inner_arch(m_sv, mid_l),
            ("L", (0.0, CAP)),
            ("L", (0.0, stem_top)),
        ],
        hole=False,
    )
    return [c]


def _build_u(p: FaceParams):
    n_paths = _build_hnm("n", p)
    w = p.w_n
    xt_flat = CAP - p.x_height
    cy = xt_flat + CAP
    out = []
    for c in n_paths:
        nc = [(w - c[0][0], cy - c[0][1])]
        for seg in c[1:]:
            nc.append((seg[0], *((w - x, cy - y) for x, y in seg[1:])))
        out.append(_clean_contour(nc, hole=False))
    return out


def _build_r(p: FaceParams):
    w = p.w_r
    sv, sh = p.low_v, p.low_h * p.r_arm_thick
    xt_flat = CAP - p.x_height
    xt = xt_flat - p.overshoot
    crotch = p.join_dip * 1.15
    ax = sv + (w - sv) * 0.62
    rx_l = max(0.3, ax - sv)
    ix_drop = xt + sh + (w - sv) * 0.55
    c = _clean_contour(
        [
            (0.0, xt_flat),
            ("L", (sv, xt_flat)),
            ("L", (sv, xt + crotch)),
            ("C", (sv + rx_l * 0.35, xt + sh * 0.2), (ax - rx_l * p.arch_k, xt), (ax, xt)),
            ("L", (w, xt + 0.10)),
            ("L", (w, xt + sh + 0.10)),
            ("L", (ax, xt + sh)),
            ("C", (sv + rx_l * 0.45, xt + sh), (sv, ix_drop - (ix_drop - xt - sh) * 0.55), (sv, ix_drop)),
            ("L", (sv, CAP)),
            ("L", (0.0, CAP)),
            ("L", (0.0, xt_flat)),
        ],
        hole=False,
    )
    return [c]


def _build_t(p: FaceParams):
    w = p.w_t
    sv, sh = p.low_v, p.low_h
    bar_t = p.t_bar_y
    bar_b = bar_t + sh
    sx = w * 0.30
    yb = CAP + p.overshoot
    r_out = min(w - sx, 3.6)
    r_in = max(0.6, r_out - sh)
    c = _clean_contour(
        [
            (sx, p.t_top),
            ("L", (sx + sv, p.t_top)),
            ("L", (sx + sv, bar_t)),
            ("L", (w, bar_t)),
            ("L", (w, bar_b)),
            ("L", (sx + sv, bar_b)),
            ("L", (sx + sv, yb - sh - r_in)),
            ("C", (sx + sv, yb - sh - r_in * 0.35), (sx + sv + r_in * 0.35, yb - sh), (sx + sv + r_in, yb - sh)),
            ("L", (w, yb - sh)),
            ("L", (w, yb)),
            ("L", (sx + r_out, yb)),
            ("C", (sx + r_out * (1 - p.k_out), yb), (sx, yb - r_out * (1 - p.k_out)), (sx, yb - r_out)),
            ("L", (sx, bar_b)),
            ("L", (0.0, bar_b)),
            ("L", (0.0, bar_t)),
            ("L", (sx, bar_t)),
            ("L", (sx, p.t_top)),
        ],
        hole=False,
    )
    return [c]


def _build_f(p: FaceParams):
    w = p.w_f
    sv, sh = p.low_v, p.low_h
    bar_t = p.t_bar_y
    bar_b = bar_t + sh
    sx = w * 0.31
    yt = -p.overshoot
    r_out = min(w - sx, 4.1)
    r_in = max(0.5, r_out - sh)
    c = _clean_contour(
        [
            (sx + r_out, yt),
            ("L", (w, yt)),
            ("L", (w, yt + sh)),
            ("L", (sx + sv + r_in, yt + sh)),
            ("C", (sx + sv + r_in * 0.35, yt + sh), (sx + sv, yt + sh + r_in * 0.35), (sx + sv, yt + sh + r_in)),
            ("L", (sx + sv, bar_t)),
            ("L", (w, bar_t)),
            ("L", (w, bar_b)),
            ("L", (sx + sv, bar_b)),
            ("L", (sx + sv, CAP)),
            ("L", (sx, CAP)),
            ("L", (sx, bar_b)),
            ("L", (0.0, bar_b)),
            ("L", (0.0, bar_t)),
            ("L", (sx, bar_t)),
            ("L", (sx, yt + r_out)),
            ("C", (sx, yt + r_out * (1 - p.k_out)), (sx + r_out * (1 - p.k_out), yt), (sx + r_out, yt)),
        ],
        hole=False,
    )
    return [c]


def _build_i_l_I(ch: str, p: FaceParams):
    if ch == "I":
        return [_rect(0.0, 0.0, p.w_I, CAP)]
    if ch == "l":
        return [_rect(0.0, 0.0, p.thin_stem, CAP)]
    dw = max(p.low_v * 1.12, p.cap_v * 1.00)
    sw = max(p.thin_stem * 1.02, p.low_v * 1.04)
    dx = (dw - sw) / 2
    dot = _rect(0.0, p.dot_top, dw, p.dot_top + p.dot_h)
    stem = _rect(dx, CAP - p.x_height, dx + sw, CAP)
    return [dot, stem]


def _build_j(p: FaceParams):
    sv, sh = p.low_v, p.low_h
    dw = max(sv * 1.08, p.cap_v * 0.98)
    xt = CAP - p.x_height
    yb = CAP + p.descender
    w = sv + 3.2
    sx = w - sv
    r_out = min(w, 3.8)
    r_in = max(0.5, r_out - sh)
    dot = _rect(sx - (dw - sv) / 2, p.dot_top, sx + (dw + sv) / 2, p.dot_top + p.dot_h)
    hook = _clean_contour(
        [
            (sx, xt),
            ("L", (w, xt)),
            ("L", (w, yb - r_out)),
            ("C", (w, yb - r_out * (1 - p.k_out)), (w - r_out * (1 - p.k_out), yb), (w - r_out, yb)),
            ("L", (0.0, yb)),
            ("L", (0.0, yb - sh)),
            ("L", (sx - r_in, yb - sh)),
            ("C", (sx - r_in * 0.35, yb - sh), (sx, yb - sh - r_in * 0.35), (sx, yb - sh - r_in)),
            ("L", (sx, xt)),
        ],
        hole=False,
    )
    return [dot, hook]


def _build_a(p: FaceParams):
    w = p.w_round
    xt = CAP - p.x_height - p.overshoot
    yb = CAP + p.overshoot
    h = yb - xt
    sv, sh = p.low_v, p.low_h
    xm = w * 0.50
    stem_l = w - sv
    top_end_y = xt + h * 0.34
    waist_y = p.a_waist_y
    lb_mid = (waist_y + yb) / 2

    outer = _clean_contour(
        [
            (0.60, top_end_y),
            ("C", (0.65, xt + h * 0.08), (xm - w * 0.26, xt), (xm, xt)),
            ("C", (xm + w * 0.28, xt), (w, xt + h * 0.09), (w, xt + h * 0.31)),
            ("L", (w, CAP)),
            ("L", (stem_l, CAP)),
            ("L", (stem_l, yb - max(1.30, p.join_dip * 0.92))),
            ("C", (stem_l - 1.2, yb - 0.1), (w * 0.56, yb), (w * 0.39, yb)),
            ("C", (w * 0.14, yb), (0.0, yb - h * 0.12), (0.0, lb_mid)),
            ("C", (0.0, waist_y + 0.10), (w * 0.20, waist_y - 0.45), (stem_l, waist_y - 0.50)),
            ("L", (stem_l, xt + h * 0.30)),
            ("C", (stem_l, xt + sh * 1.10), (xm + w * 0.18, xt + sh), (xm, xt + sh)),
            ("C", (xm - w * 0.18, xt + sh), (0.60 + sv * 0.96, xt + sh * 1.15), (0.60 + sv * 0.96, top_end_y)),
            ("L", (0.60, top_end_y)),
        ],
        hole=False,
    )

    in_t = waist_y + sh * 0.55
    in_b = yb - sh
    in_ym = (in_t + in_b) / 2
    inner = _clean_contour(
        [
            (stem_l, in_t),
            ("L", (stem_l, in_b - 0.9)),
            ("C", (stem_l - 0.9, in_b), (w * 0.50, in_b), (w * 0.41, in_b)),
            ("C", (sv + 0.5, in_b), (sv * 0.94, in_ym + (in_b - in_ym) * 0.58), (sv * 0.94, in_ym)),
            ("C", (sv * 0.94, in_t + 0.15), (w * 0.35, in_t), (stem_l, in_t)),
        ],
        hole=True,
    )
    return [outer, inner]


def _build_g(p: FaceParams, single_storey: bool = False):
    if single_storey:
        # Clean single-storey Neo-Grotesk 'g' (bowl + descender hook)
        w = p.w_round
        xt_flat = CAP - p.x_height
        xt = xt_flat - p.overshoot
        yb_bowl = CAP + p.overshoot
        yb = CAP + p.descender
        sv, sh = p.low_v, p.low_h
        # Right stem with curved bottom hook turning left
        ym = (xt + yb_bowl) / 2
        ry = (yb_bowl - xt) / 2
        sf = max(0.0, min(0.28, p.bowl_flat)) * ry
        yt_s, yb_s = ym - sf, ym + sf
        ry_c = max(0.2, yt_s - xt)
        crotch = p.join_dip
        bx_mid = (w - sv) * 0.56
        rx_l = bx_mid
        rx_r = (w - sv) - bx_mid
        r_hook = min(w * 0.48, (yb - CAP) * 0.85)
        hook_end = w * 0.12
        outer = _clean_contour(
            [
                (w, xt_flat),
                ("L", (w, yb - r_hook)),
                ("C", (w, yb - r_hook * (1 - p.k_out)), (w - r_hook * (1 - p.k_out), yb), (w - r_hook, yb)),
                ("L", (hook_end, yb)),
                ("L", (hook_end, yb - sh)),
                ("L", (w - sv - max(0.5, r_hook - sh), yb - sh)),
                ("C", (w - sv - 0.5, yb - sh), (w - sv, yb - sh - 0.5), (w - sv, yb - r_hook)),
                ("L", (w - sv, yb_bowl - crotch)),
                ("C", (w - sv - rx_r * 0.35, yb_bowl - sh * 0.25), (bx_mid + rx_r * p.k_out, yb_bowl), (bx_mid, yb_bowl)),
                ("C", (bx_mid - rx_l * p.k_out, yb_bowl), (0.0, yb_s + ry_c * p.k_out), (0.0, yb_s)),
                ("L", (0.0, yt_s)),
                ("C", (0.0, yt_s - ry_c * p.k_out), (bx_mid - rx_l * p.k_out, xt), (bx_mid, xt)),
                ("C", (bx_mid + rx_r * p.k_out, xt), (w - sv - rx_r * 0.35, xt + sh * 0.25), (w - sv, xt + crotch)),
                ("L", (w - sv, xt_flat)),
                ("L", (w, xt_flat)),
            ],
            hole=False,
        )
        inner = _stadium_oval(sv, xt + sh, w - sv, yb_bowl - sh, p.bowl_flat * 0.8, p.k_in, hole=True)
        return [outer, inner]

    w = p.w_g
    xt = CAP - p.x_height - p.overshoot
    yb = CAP + p.descender
    sv, sh = p.low_v * 0.88, p.low_h * 0.82

    u_l, u_r = w * 0.06, w * 0.85
    u_t, u_b = xt, CAP - p.x_height * p.g_upper_frac
    l_l, l_r = 0.0, w * 0.96
    l_t, l_b = p.g_lower_top, yb

    upper_out = _stadium_oval(u_l, u_t, u_r, u_b, 0.18, p.k_out, hole=False)
    upper_in = _stadium_oval(u_l + sv, u_t + sh, u_r - sv, u_b - sh, 0.12, p.k_in, hole=True)
    ear = _rect(u_r - sv * 0.9, u_t, w, u_t + sh * 0.95)
    link_mid_y = 0.5 * (u_b + l_t)
    link_x_out = l_l + w * 0.05
    link_x_in = link_x_out + sv * 0.92
    link = _clean_contour(
        [
            (u_l + (u_r - u_l) * 0.38, u_b - sh * 0.9),
            ("L", (u_l + (u_r - u_l) * 0.44, u_b - 0.1)),
            ("C", (link_x_in + 0.3, u_b + 0.1), (link_x_in, link_mid_y - 0.6), (link_x_in, link_mid_y)),
            ("C", (link_x_in, link_mid_y + 0.7), (link_x_in + 0.6, l_t + 0.05), (l_l + (l_r - l_l) * 0.46, l_t + 0.05)),
            ("L", (l_l + (l_r - l_l) * 0.42, l_t + sh * 0.95)),
            ("C", (link_x_out + 0.4, l_t + sh * 0.6), (link_x_out, link_mid_y + 1.0), (link_x_out, link_mid_y)),
            ("C", (link_x_out, link_mid_y - 1.0), (link_x_out + 0.5, u_b - sh * 0.6), (u_l + (u_r - u_l) * 0.38, u_b - sh * 0.9)),
        ],
        hole=False,
    )
    lower_out = _stadium_oval(l_l, l_t, l_r, l_b, 0.18, p.k_out, hole=False)
    lower_in = _stadium_oval(l_l + sv, l_t + sh, l_r - sv, l_b - sh, 0.10, p.k_in, hole=True)
    return [upper_out, upper_in, ear, link, lower_out, lower_in]


# ---------------------------------------------------------------------------
# Uppercase & shared-case builders
# ---------------------------------------------------------------------------


def _build_C_G(ch: str, p: FaceParams):
    is_g = ch == "G"
    w = p.w_G if is_g else p.w_C
    yt = -p.overshoot
    yb = CAP + p.overshoot
    h = yb - yt
    sv, sh = p.cap_v, p.cap_h
    xm, ym = w / 2, (yt + yb) / 2
    rx, ry = w / 2, h / 2
    sf = max(0.0, min(0.35, p.bowl_flat)) * ry
    top_cut = yt + p.C_gap_top
    bot_cut = yb - p.C_gap_bot
    yt_out = min(top_cut - 0.2, ym - sf)
    yb_out = max(bot_cut + 0.2, ym + sf)
    ry_t = max(0.2, yt_out - yt)
    ry_b = max(0.2, yb - yb_out)

    ix0, ix1 = sv, w - sv
    irx = max(0.3, (ix1 - ix0) / 2)
    it_in = min(top_cut - 0.15, yt + sh + (yt_out - yt) * 0.65)
    ib_in = max(bot_cut + 0.15, yb - sh - (yb - yb_out) * 0.65)
    iry_t = max(0.2, it_in - (yt + sh))
    iry_b = max(0.2, (yb - sh) - ib_in)

    if not is_g:
        c = _clean_contour(
            [
                (w, top_cut),
                ("L", (ix1, top_cut)),
                ("L", (ix1, it_in)),
                ("C", (ix1, it_in - iry_t * p.k_in), (xm + irx * p.k_in, yt + sh), (xm, yt + sh)),
                ("C", (xm - irx * p.k_in, yt + sh), (ix0, it_in - iry_t * p.k_in), (ix0, it_in)),
                ("L", (ix0, ib_in)),
                ("C", (ix0, ib_in + iry_b * p.k_in), (xm - irx * p.k_in, yb - sh), (xm, yb - sh)),
                ("C", (xm + irx * p.k_in, yb - sh), (ix1, ib_in + iry_b * p.k_in), (ix1, ib_in)),
                ("L", (ix1, bot_cut)),
                ("L", (w, bot_cut)),
                ("L", (w, yb_out)),
                ("C", (w, yb_out + ry_b * p.k_out), (xm + rx * p.k_out, yb), (xm, yb)),
                ("C", (xm - rx * p.k_out, yb), (0.0, yb_out + ry_b * p.k_out), (0.0, yb_out)),
                ("L", (0.0, yt_out)),
                ("C", (0.0, yt_out - ry_t * p.k_out), (xm - rx * p.k_out, yt), (xm, yt)),
                ("C", (xm + rx * p.k_out, yt), (w, yt_out - ry_t * p.k_out), (w, yt_out)),
                ("L", (w, top_cut)),
            ],
            hole=False,
        )
        return [c]

    # 'G': continuous contour with horizontal spur at y=CAP*0.50 and vertical right stem to CAP
    bar_t = CAP * 0.48
    bar_b = bar_t + sh
    bar_l = xm + 0.2
    c = _clean_contour(
        [
            (w, top_cut),
            ("L", (ix1, top_cut)),
            ("L", (ix1, it_in)),
            ("C", (ix1, it_in - iry_t * p.k_in), (xm + irx * p.k_in, yt + sh), (xm, yt + sh)),
            ("C", (xm - irx * p.k_in, yt + sh), (ix0, it_in - iry_t * p.k_in), (ix0, it_in)),
            ("L", (ix0, ib_in)),
            ("C", (ix0, ib_in + iry_b * p.k_in), (xm - irx * p.k_in, yb - sh), (xm, yb - sh)),
            ("C", (xm + irx * p.k_in, yb - sh), (ix1, ib_in + iry_b * p.k_in), (ix1, ib_in)),
            ("L", (ix1, bar_b)),
            ("L", (bar_l, bar_b)),
            ("L", (bar_l, bar_t)),
            ("L", (w, bar_t)),
            ("L", (w, CAP)),
            ("L", (w - sv * 0.85, CAP)),
            ("L", (w - sv * 0.95, yb - 1.5)),
            ("C", (w - sv * 1.4, yb - 0.1), (xm + rx * 0.55, yb), (xm, yb)),
            ("C", (xm - rx * p.k_out, yb), (0.0, yb_out + ry_b * p.k_out), (0.0, yb_out)),
            ("L", (0.0, yt_out)),
            ("C", (0.0, yt_out - ry_t * p.k_out), (xm - rx * p.k_out, yt), (xm, yt)),
            ("C", (xm + rx * p.k_out, yt), (w, yt_out - ry_t * p.k_out), (w, yt_out)),
            ("L", (w, top_cut)),
        ],
        hole=False,
    )
    return [c]


def _build_O_Q(ch: str, p: FaceParams):
    w = p.w_Q if ch == "Q" else p.w_O
    yt = -p.overshoot
    yb = CAP + p.overshoot
    sv, sh = p.cap_v, p.cap_h
    outer = _stadium_oval(0.0, yt, w, yb, p.bowl_flat, p.k_out, hole=False)
    inner = _stadium_oval(sv, yt + sh, w - sv, yb - sh, p.bowl_flat * 0.85, p.k_in, hole=True)
    if ch == "O":
        return [outer, inner]
    tail = _capsule_bar(w * 0.58, CAP * 0.72, w * 0.98, CAP + 1.85, sh * 0.95)
    return [outer, inner, tail]


def _build_D(p: FaceParams):
    w = p.w_D
    sv, sh = p.cap_v, p.cap_h
    ym = CAP / 2
    ry = CAP / 2
    sf = max(0.0, min(0.30, p.bowl_flat)) * ry
    yt_s, yb_s = ym - sf, ym + sf
    ry_c = max(0.3, yt_s)
    rx = min((w - sv) * 0.62, ry_c * 1.15)
    xs = w - rx
    outer = _clean_contour(
        [
            (0.0, 0.0),
            ("L", (xs, 0.0)),
            ("C", (xs + rx * p.k_out, 0.0), (w, yt_s - ry_c * p.k_out), (w, yt_s)),
            ("L", (w, yb_s)),
            ("C", (w, yb_s + ry_c * p.k_out), (xs + rx * p.k_out, CAP), (xs, CAP)),
            ("L", (0.0, CAP)),
            ("L", (0.0, 0.0)),
        ],
        hole=False,
    )
    inner = _d_bowl_counter(sv, w - sv, sh, CAP - sh, 0.60, p.k_in)
    return [outer, inner]


def _build_E_F_H_L_T(ch: str, p: FaceParams):
    sv, sh = p.cap_v, p.cap_h
    if ch == "T":
        w = p.w_T
        xm = w / 2
        sx0, sx1 = xm - sv / 2, xm + sv / 2
        return [
            _poly(
                [(0.0, 0.0), (w, 0.0), (w, sh), (sx1, sh), (sx1, CAP), (sx0, CAP), (sx0, sh), (0.0, sh)]
            )
        ]
    if ch == "L":
        w = p.w_L
        return [_poly([(0.0, 0.0), (sv, 0.0), (sv, CAP - sh), (w, CAP - sh), (w, CAP), (0.0, CAP)])]
    if ch == "H":
        w = p.w_H
        mt = p.F_bar_y - sh / 2
        mb = p.F_bar_y + sh / 2
        return [
            _poly(
                [
                    (0.0, 0.0), (sv, 0.0), (sv, mt), (w - sv, mt), (w - sv, 0.0), (w, 0.0),
                    (w, CAP), (w - sv, CAP), (w - sv, mb), (sv, mb), (sv, CAP), (0.0, CAP),
                ]
            )
        ]
    if ch == "F":
        w = p.w_F
        mw = w * 0.89
        mt = p.F_bar_y - sh / 2
        mb = p.F_bar_y + sh / 2
        return [
            _poly(
                [
                    (0.0, 0.0), (w, 0.0), (w, sh), (sv, sh), (sv, mt), (mw, mt),
                    (mw, mb), (sv, mb), (sv, CAP), (0.0, CAP),
                ]
            )
        ]
    # 'E'
    w = p.w_E
    mw = w * 0.88
    mt = p.F_bar_y - sh / 2
    mb = p.F_bar_y + sh / 2
    return [
        _poly(
            [
                (0.0, 0.0), (w, 0.0), (w, sh), (sv, sh), (sv, mt), (mw, mt),
                (mw, mb), (sv, mb), (sv, CAP - sh), (w, CAP - sh), (w, CAP), (0.0, CAP),
            ]
        )
    ]


def _build_J_U(ch: str, p: FaceParams):
    sv, sh = p.cap_v, p.cap_h
    yb = CAP + p.overshoot
    if ch == "J":
        w = p.w_J
        xm = w / 2
        rx = w / 2
        ry = min(w * 0.56, CAP * 0.36)
        yt_c = yb - ry
        ix0, ix1 = sv, w - sv
        irx = max(0.3, (ix1 - ix0) / 2)
        iry = max(0.3, ry - sh)
        top_l = yb - ry * 1.05
        return [
            _clean_contour(
                [
                    (w - sv, 0.0),
                    ("L", (w, 0.0)),
                    ("L", (w, yt_c)),
                    ("C", (w, yt_c + ry * p.k_out), (xm + rx * p.k_out, yb), (xm, yb)),
                    ("C", (xm - rx * p.k_out, yb), (0.0, yt_c + ry * p.k_out), (0.0, yt_c)),
                    ("L", (0.0, top_l)),
                    ("L", (sv, top_l)),
                    ("L", (sv, yb - sh - iry)),
                    ("C", (sv, yb - sh - iry * (1 - p.k_in)), (xm - irx * p.k_in, yb - sh), (xm, yb - sh)),
                    ("C", (xm + irx * p.k_in, yb - sh), (ix1, yb - sh - iry * (1 - p.k_in)), (ix1, yb - sh - iry)),
                    ("L", (ix1, 0.0)),
                ],
                hole=False,
            )
        ]
    # 'U'
    w = p.w_U
    xm = w / 2
    rx = w / 2
    ry = min(w * 0.48, CAP * 0.40)
    yt_c = yb - ry
    ix0, ix1 = sv, w - sv
    irx = max(0.3, (ix1 - ix0) / 2)
    iry = max(0.3, ry - sh)
    return [
        _clean_contour(
            [
                (0.0, 0.0),
                ("L", (sv, 0.0)),
                ("L", (sv, yb - sh - iry)),
                ("C", (sv, yb - sh - iry * (1 - p.k_in)), (xm - irx * p.k_in, yb - sh), (xm, yb - sh)),
                ("C", (xm + irx * p.k_in, yb - sh), (ix1, yb - sh - iry * (1 - p.k_in)), (ix1, yb - sh - iry)),
                ("L", (ix1, 0.0)),
                ("L", (w, 0.0)),
                ("L", (w, yt_c)),
                ("C", (w, yt_c + ry * p.k_out), (xm + rx * p.k_out, yb), (xm, yb)),
                ("C", (xm - rx * p.k_out, yb), (0.0, yt_c + ry * p.k_out), (0.0, yt_c)),
                ("L", (0.0, 0.0)),
            ],
            hole=False,
        )
    ]


def _build_P_B_R(ch: str, p: FaceParams):
    sv, sh = p.cap_v, p.cap_h
    if ch == "P":
        w = p.w_P
        wb = p.P_waist_y + sh / 2
        ym = wb / 2
        ry = wb / 2
        rx = min((w - sv) * 0.56, ry * 1.05)
        xs = w - rx
        outer = _clean_contour(
            [
                (0.0, 0.0),
                ("L", (xs, 0.0)),
                ("C", (xs + rx * p.k_out, 0.0), (w, ym - ry * p.k_out), (w, ym)),
                ("C", (w, ym + ry * p.k_out), (xs + rx * p.k_out, wb), (xs, wb)),
                ("L", (sv, wb)),
                ("L", (sv, CAP)),
                ("L", (0.0, CAP)),
                ("L", (0.0, 0.0)),
            ],
            hole=False,
        )
        inner = _d_bowl_counter(sv, w - sv, sh, wb - sh, 0.55, p.k_in)
        return [outer, inner]

    if ch == "B":
        w = p.w_B
        wc = p.B_waist_y
        # Top and bottom bowls share the same right alignment line `w`,
        # each with a crisp straight vertical tangent and symmetric waist indent.
        flat_frac = max(0.0, min(0.28, p.bowl_flat * 0.65))

        b1_bot = wc + sh * 0.30
        ym1 = b1_bot / 2
        sf1 = ym1 * flat_frac
        y1_t, y1_b = ym1 - sf1, ym1 + sf1
        ry1_c = max(0.25, y1_t)
        rx1 = min((w - sv) * 0.50, ry1_c * 1.15)
        xs1 = w - rx1

        b2_top = wc - sh * 0.30
        ym2 = (b2_top + CAP) / 2
        sf2 = (CAP - ym2) * flat_frac
        y2_t, y2_b = ym2 - sf2, ym2 + sf2
        ry2_c = max(0.25, CAP - y2_b)
        rx2 = min((w - sv) * 0.50, ry2_c * 1.15)
        xs2 = w - rx2

        waist_x = w - min(rx1, rx2) * 0.36
        outer = _clean_contour(
            [
                (0.0, 0.0),
                ("L", (xs1, 0.0)),
                ("C", (xs1 + rx1 * p.k_out, 0.0), (w, y1_t - ry1_c * p.k_out), (w, y1_t)),
                ("L", (w, y1_b)),
                ("C", (w, y1_b + (wc - y1_b) * 0.60), (waist_x + (w - waist_x) * 0.62, wc - 0.35), (waist_x, wc)),
                ("C", (waist_x + (w - waist_x) * 0.62, wc + 0.35), (w, y2_t - (y2_t - wc) * 0.60), (w, y2_t)),
                ("L", (w, y2_b)),
                ("C", (w, y2_b + ry2_c * p.k_out), (xs2 + rx2 * p.k_out, CAP), (xs2, CAP)),
                ("L", (0.0, CAP)),
                ("L", (0.0, 0.0)),
            ],
            hole=False,
        )
        in1 = _d_bowl_counter(sv, w - sv, sh, wc - sh * 0.45, 0.52, p.k_in)
        in2 = _d_bowl_counter(sv, w - sv, wc + sh * 0.45, CAP - sh, 0.52, p.k_in)
        return [outer, in1, in2]

    # 'R'
    w = p.w_R
    w_bowl = w * 0.89
    wb = p.P_waist_y + sh / 2
    ym = wb / 2
    ry = wb / 2
    rx = min((w_bowl - sv) * 0.56, ry * 1.05)
    xs = w_bowl - rx
    leg_top_l = w_bowl * 0.54
    leg_top_r = min(w_bowl - 0.4, leg_top_l + p.diag_cap * 1.12)
    leg_bot_r = w
    leg_bot_l = w - p.diag_cap * 1.14
    meet_y = wb - 0.55
    meet_x = leg_top_r
    outer = _clean_contour(
        [
            (0.0, 0.0),
            ("L", (xs, 0.0)),
            ("C", (xs + rx * p.k_out, 0.0), (w_bowl, ym - ry * p.k_out), (w_bowl, ym)),
            ("C", (w_bowl, ym + ry * p.k_out * 0.85), (meet_x + (w_bowl - meet_x) * 0.65, meet_y), (meet_x, meet_y)),
            ("L", (leg_bot_r, CAP)),
            ("L", (leg_bot_l, CAP)),
            ("L", (leg_top_l, wb)),
            ("L", (sv, wb)),
            ("L", (sv, CAP)),
            ("L", (0.0, CAP)),
            ("L", (0.0, 0.0)),
        ],
        hole=False,
    )
    inner = _d_bowl_counter(sv, w_bowl - sv, sh, wb - sh, 0.55, p.k_in)
    return [outer, inner]


def _build_M_N(ch: str, p: FaceParams):
    sv = p.cap_v
    if ch == "N":
        w = p.w_N
        sd = p.diag_cap * 0.96
        # Centerline of diagonal runs from (sv * 0.85, 0) to (w - sv * 0.85, CAP)
        x_t, x_b = sv * 0.85, w - sv * 0.85
        dx_c = x_b - x_t
        # Horizontal half-width of a stroke of perpendicular width `sd`
        hh = 0.5 * sd * math.hypot(1.0, dx_c / CAP)
        # Upper edge of diagonal: (x_t + hh, 0) -> (x_b + hh, CAP)
        # Lower edge of diagonal: (x_t - hh, 0) -> (x_b - hh, CAP)
        # Intersect upper edge with inner right stem x = w - sv
        top_r_x = min(w - sv - 0.2, x_t + hh)
        y_meet_r = CAP * (w - sv - (x_t + hh)) / dx_c
        y_meet_r = max(2.0, min(CAP - 1.5, y_meet_r))
        # Intersect lower edge with inner left stem x = sv
        bot_l_x = max(sv + 0.2, x_b - hh)
        y_meet_l = CAP * (sv - (x_t - hh)) / dx_c
        y_meet_l = max(1.5, min(CAP - 2.0, y_meet_l))
        return [
            _poly(
                [
                    (0.0, 0.0), (top_r_x, 0.0), (w - sv, y_meet_r), (w - sv, 0.0), (w, 0.0),
                    (w, CAP), (bot_l_x, CAP), (sv, y_meet_l), (sv, CAP), (0.0, CAP),
                ]
            )
        ]

    # 'M'
    w = p.w_M
    sv_m = sv * 0.94
    xm = w / 2
    sd = p.diag_cap * 0.92
    dx_h = sd * 1.05
    # Left & right vertical stems + central V descending to CAP
    v_bot_h = sv_m * 0.56
    # Outer top meets of V: (sv_m + dx_h*0.55, 0) and (w - sv_m - dx_h*0.55, 0)
    top_l = sv_m * 1.38
    top_r = w - top_l
    crotch = _intersect_lines((top_l, 0.0), (xm - v_bot_h + dx_h, CAP), (top_r, 0.0), (xm + v_bot_h - dx_h, CAP))
    # Inner leg meets on left/right stems
    in_l = _intersect_lines((sv_m, CAP * 0.24), (xm - v_bot_h, CAP), (sv_m, 0.0), (sv_m, CAP))
    in_r = _intersect_lines((w - sv_m, CAP * 0.24), (xm + v_bot_h, CAP), (w - sv_m, 0.0), (w - sv_m, CAP))
    return [
        _poly(
            [
                (0.0, 0.0), (top_l, 0.0), crotch, (top_r, 0.0), (w, 0.0),
                (w, CAP), (w - sv_m, CAP), in_r, (xm + v_bot_h, CAP), (xm - v_bot_h, CAP),
                in_l, (sv_m, CAP), (0.0, CAP),
            ]
        )
    ]


def _build_A(p: FaceParams):
    w = p.w_A
    xm = w / 2
    sd = p.diag_cap
    sh = p.cap_h
    apex_half = sd * 0.44
    lx_top, rx_top = xm - apex_half, xm + apex_half
    dx_h = sd * math.hypot(1.0, (lx_top / CAP)) * 0.94
    bar_t = p.A_bar_y - sh / 2
    bar_b = p.A_bar_y + sh / 2

    bl_in = dx_h
    br_in = w - dx_h
    l_bar_b = _diag_line_x(lx_top + dx_h, 0.0, bl_in, CAP, bar_b)
    r_bar_b = _diag_line_x(rx_top - dx_h, 0.0, br_in, CAP, bar_b)

    outer = _poly(
        [(lx_top, 0.0), (rx_top, 0.0), (w, CAP), (br_in, CAP), (r_bar_b, bar_b), (l_bar_b, bar_b), (bl_in, CAP), (0.0, CAP)]
    )
    l_bar_t = _diag_line_x(lx_top + dx_h, 0.0, bl_in, CAP, bar_t)
    r_bar_t = _diag_line_x(rx_top - dx_h, 0.0, br_in, CAP, bar_t)
    apex_in = _intersect_lines((lx_top + dx_h, 0.0), (bl_in, CAP), (rx_top - dx_h, 0.0), (br_in, CAP))
    inner = _poly([apex_in, (r_bar_t, bar_t), (l_bar_t, bar_t)], hole=True)
    return [outer, inner]


def _build_V_v(ch: str, p: FaceParams):
    is_cap = ch == "V"
    w = p.w_V if is_cap else p.w_v
    yt = 0.0 if is_cap else CAP - p.x_height
    h = CAP - yt
    sd = p.diag_cap if is_cap else p.diag_low * 1.03
    xm = w / 2
    foot_half = sd * (0.55 if is_cap else 0.56)
    lx_bot, rx_bot = xm - foot_half, xm + foot_half
    dx_h = sd * math.hypot(1.0, (lx_bot / h))
    crotch = _intersect_lines((dx_h, yt), (lx_bot + dx_h, CAP), (w - dx_h, yt), (rx_bot - dx_h, CAP))
    return [_poly([(0.0, yt), (dx_h, yt), crotch, (w - dx_h, yt), (w, yt), (rx_bot, CAP), (lx_bot, CAP)])]


def _build_W_w(ch: str, p: FaceParams):
    is_cap = ch == "W"
    w = p.w_W if is_cap else p.w_w
    yt = 0.0 if is_cap else CAP - p.x_height
    h = CAP - yt
    sd = (p.diag_cap if is_cap else p.diag_low) * 0.87
    xm = w / 2
    fh = sd * 0.62
    c1, c2 = w * p.w_valley, w * (1.0 - p.w_valley)
    dx_out = sd * math.hypot(1.0, ((c1 - fh) / h)) * 0.96
    ap_h = sd * 0.62
    dx_in = sd * math.hypot(1.0, ((xm - c1) / h)) * 0.92
    cl = _intersect_lines((dx_out, yt), (c1 - fh + dx_out, CAP), (xm - ap_h, yt), (c1 + fh - dx_in, CAP))
    cr = _intersect_lines((xm + ap_h, yt), (c2 - fh + dx_in, CAP), (w - dx_out, yt), (c2 + fh - dx_out, CAP))
    cm = _intersect_lines((xm - ap_h + dx_in, yt), (c1 + fh, CAP), (xm + ap_h - dx_in, yt), (c2 - fh, CAP))
    return [
        _poly(
            [
                (0.0, yt), (dx_out, yt), cl, (xm - ap_h, yt), (xm + ap_h, yt), cr, (w - dx_out, yt), (w, yt),
                (c2 + fh, CAP), (c2 - fh, CAP), cm, (c1 + fh, CAP), (c1 - fh, CAP),
            ]
        )
    ]


def _build_X_x(ch: str, p: FaceParams):
    is_cap = ch == "X"
    w = p.w_X if is_cap else p.w_x
    yt = 0.0 if is_cap else CAP - p.x_height
    h = CAP - yt
    sd = p.diag_cap if is_cap else p.diag_low
    dx_h = sd * math.hypot(1.0, (w - sd) / h) * 0.94
    # Two clean crossing diagonals merged via exact 12-vertex polygon!
    l1_out = ((0.0, yt), (w - dx_h, CAP))
    l1_in = ((dx_h, yt), (w, CAP))
    l2_out = ((w, yt), (dx_h, CAP))
    l2_in = ((w - dx_h, yt), (0.0, CAP))
    top_c = _intersect_lines(*l1_in, *l2_in)
    right_c = _intersect_lines(*l1_in, *l2_out)
    bot_c = _intersect_lines(*l1_out, *l2_out)
    left_c = _intersect_lines(*l1_out, *l2_in)
    return [
        _poly(
            [
                (0.0, yt), (dx_h, yt), top_c, (w - dx_h, yt), (w, yt), right_c,
                (w, CAP), (w - dx_h, CAP), bot_c, (dx_h, CAP), (0.0, CAP), left_c,
            ]
        )
    ]


def _build_Y(p: FaceParams):
    w = p.w_Y
    xm = w / 2
    sv = p.cap_v
    sd = p.diag_cap
    fork_y = CAP * 0.56
    dx_h = sd * math.hypot(1.0, (xm - sv / 2) / fork_y) * 0.94
    crotch = _intersect_lines((dx_h, 0.0), (xm, fork_y - 1.2), (w - dx_h, 0.0), (xm, fork_y - 1.2))
    return [
        _poly(
            [
                (0.0, 0.0), (dx_h, 0.0), crotch, (w - dx_h, 0.0), (w, 0.0),
                (xm + sv / 2, fork_y), (xm + sv / 2, CAP), (xm - sv / 2, CAP), (xm - sv / 2, fork_y),
            ]
        )
    ]


def _build_y(p: FaceParams):
    w = p.w_y
    yt = CAP - p.x_height
    yb = CAP + p.descender
    sd = p.diag_low
    dx_h = sd * 1.15
    r_top_l, r_top_r = w - dx_h, w
    r_base_r = w * 0.56
    r_base_l = r_base_r - dx_h
    l_base_l = w * 0.38
    l_base_r = l_base_l + dx_h
    crotch = _intersect_lines((dx_h, yt), (l_base_r, CAP), (r_top_l, yt), (r_base_l, CAP))
    join_l = _intersect_lines((0.0, yt), (l_base_l, CAP), (r_top_l, yt), (r_base_l, CAP))

    foot_x = w * p.y_foot
    turn_r_y = yb - p.low_h * 1.25
    x_turn_r = _diag_line_x(r_top_r, yt, r_base_r, CAP, turn_r_y)
    turn_l_y = yb - p.low_h - 1.15
    x_turn_l = _diag_line_x(r_top_l, yt, r_base_l, CAP, turn_l_y)
    return [
        _clean_contour(
            [
                (0.0, yt),
                ("L", (dx_h, yt)),
                ("L", crotch),
                ("L", (r_top_l, yt)),
                ("L", (r_top_r, yt)),
                ("L", (x_turn_r, turn_r_y)),
                ("C", (x_turn_r - 1.0, yb), (foot_x + 2.2, yb), (foot_x, yb)),
                ("L", (foot_x, yb - p.low_h)),
                ("L", (max(foot_x + 0.5, x_turn_l - 1.8), yb - p.low_h)),
                ("C", (x_turn_l - 0.7, yb - p.low_h), (x_turn_l - 0.1, turn_l_y + 0.5), (x_turn_l, turn_l_y)),
                ("L", join_l),
                ("L", (0.0, yt)),
            ],
            hole=False,
        )
    ]


def _build_Z_z(ch: str, p: FaceParams):
    is_cap = ch == "Z"
    w = p.w_Z if is_cap else p.w_z
    yt = 0.0 if is_cap else CAP - p.x_height
    h = CAP - yt
    sh = p.cap_h if is_cap else p.low_h
    sd = p.diag_cap if is_cap else p.diag_low
    dx_h = sd * math.hypot(1.0, (w - sd) / h) * 0.92
    # Clean single 10-vertex closed polygon for Z/z (zero notches!)
    top_in = _diag_line_x(w - dx_h, yt + sh, 0.0, CAP - sh, yt + sh)
    bot_in = _diag_line_x(w, yt + sh, dx_h, CAP - sh, CAP - sh)
    return [
        _poly(
            [
                (0.0, yt), (w, yt), (w, yt + sh), (bot_in, CAP - sh), (w, CAP - sh), (w, CAP),
                (0.0, CAP), (0.0, CAP - sh), (top_in, yt + sh), (0.0, yt + sh),
            ]
        )
    ]


def _build_K_k(ch: str, p: FaceParams):
    is_cap = ch == "K"
    w = p.w_K if is_cap else p.w_k
    sv = p.cap_v if is_cap else p.low_v
    sd = p.diag_cap if is_cap else p.diag_low
    top_arm_y = 0.0 if is_cap else CAP - p.x_height
    arm_h = CAP - top_arm_y
    dx_h = sd * (1.28 if is_cap else 1.18)

    hit_u_top = top_arm_y + arm_h * p.k_arm_y
    hit_u_bot = hit_u_top + dx_h * 0.90
    arm_join_x = sv + (w - sv) * p.k_join_x
    t_join = (arm_join_x - sv) / (w - sv)
    arm_join_y = hit_u_bot + t_join * (top_arm_y - hit_u_bot)
    in_join_x = sv + (w - sv) * max(0.05, p.k_join_x - 0.19)
    t_in = (in_join_x - sv) / (w - sv)
    in_join_y = hit_u_bot + t_in * (top_arm_y - hit_u_bot) + 0.35

    return [
        _poly(
            [
                (0.0, 0.0), (sv, 0.0), (sv, hit_u_top), (w - dx_h, top_arm_y), (w, top_arm_y),
                (arm_join_x, arm_join_y), (w, CAP), (w - dx_h * 0.96, CAP), (in_join_x, in_join_y),
                (sv, min(CAP - 0.5, in_join_y + 1.15)), (sv, CAP), (0.0, CAP),
            ]
        )
    ]


def _build_S_s(ch: str, p: FaceParams):
    """G1-smooth Neo-Grotesk S / s contour with continuous diagonal spine."""
    is_cap = ch == "S"
    w = p.w_S if is_cap else p.w_s
    ov = p.cap_overshoot if is_cap else p.overshoot
    yt = (-ov) if is_cap else (CAP - p.x_height - ov)
    yb = CAP + ov
    h = yb - yt
    sv = p.cap_v if is_cap else p.low_v
    sh = p.cap_h if is_cap else p.low_h
    wc = p.S_waist_y if is_cap else p.s_waist_y

    xm = w * 0.50
    top_l = w * 0.015
    top_r = w * 0.985
    bot_l = 0.0
    bot_r = w
    xm_t = 0.5 * (top_l + top_r)
    xm_b = 0.5 * (bot_l + bot_r)

    top_cut = p.s_top_cut * (0.95 if is_cap else 1.08)
    top_end_y = yt + h * top_cut
    bot_end_y = yb - h * p.s_bot_cut

    ul_y = yt + (wc - yt) * 0.54
    lr_y = wc + (yb - wc) * 0.48

    ix_tl = top_l + sv * 0.96
    ix_tr = top_r - sv * 0.96
    ix_bl = bot_l + sv * 0.96
    ix_br = bot_r - sv * 0.96

    slope = p.s_slope
    norm = math.hypot(1.0, slope)
    half_t = 0.5 * sh * p.s_spine_thick
    ux = xm + half_t * (slope / norm)
    uy = wc - half_t * (1.0 / norm)
    lx = xm - half_t * (slope / norm)
    ly = wc + half_t * (1.0 / norm)

    tx, ty = 1.0 / norm, slope / norm
    pull_in = w * p.s_spine_pull * 0.32
    pull_out = w * p.s_spine_pull * 0.36
    ko, ki = p.s_k_out, p.s_k_in

    rx_tl_o, rx_tr_o = xm_t - top_l, top_r - xm_t
    ry_t_o, ry_tr_o = ul_y - yt, max(0.3, top_end_y - yt)

    rx_tl_i, rx_tr_i = max(0.3, xm_t - ix_tl), max(0.3, ix_tr - xm_t)
    ul_in_y = max(yt + sh + 0.4, ul_y - sh * 0.05)
    ry_tl_i = max(0.3, ul_in_y - (yt + sh))
    ry_tr_i = max(0.3, top_end_y - (yt + sh))

    rx_bl_o, rx_br_o = xm_b - bot_l, bot_r - xm_b
    ry_b_o, ry_bl_o = yb - lr_y, max(0.3, yb - bot_end_y)

    rx_bl_i, rx_br_i = max(0.3, xm_b - ix_bl), max(0.3, ix_br - xm_b)
    lr_in_y = min(yb - sh - 0.4, lr_y + sh * 0.05)
    ry_br_i = max(0.3, (yb - sh) - lr_in_y)
    ry_bl_i = max(0.3, (yb - sh) - bot_end_y)

    return [
        _clean_contour(
            [
                (top_r, top_end_y),
                ("L", (ix_tr, top_end_y)),
                ("C", (ix_tr, top_end_y - ry_tr_i * ki), (xm_t + rx_tr_i * ki, yt + sh), (xm_t, yt + sh)),
                ("C", (xm_t - rx_tl_i * ki, yt + sh), (ix_tl, ul_in_y - ry_tl_i * ki), (ix_tl, ul_in_y)),
                ("C", (ix_tl, ul_in_y + (uy - ul_in_y) * 0.58), (ux - tx * pull_in, uy - ty * pull_in), (ux, uy)),
                ("C", (ux + tx * pull_out, uy + ty * pull_out), (bot_r, lr_y - (lr_y - uy) * 0.62), (bot_r, lr_y)),
                ("C", (bot_r, lr_y + ry_b_o * ko), (xm_b + rx_br_o * ko, yb), (xm_b, yb)),
                ("C", (xm_b - rx_bl_o * ko, yb), (bot_l, bot_end_y + ry_bl_o * ko), (bot_l, bot_end_y)),
                ("L", (ix_bl, bot_end_y)),
                ("C", (ix_bl, bot_end_y + ry_bl_i * ki), (xm_b - rx_bl_i * ki, yb - sh), (xm_b, yb - sh)),
                ("C", (xm_b + rx_br_i * ki, yb - sh), (ix_br, lr_in_y + ry_br_i * ki), (ix_br, lr_in_y)),
                ("C", (ix_br, lr_in_y - (lr_in_y - ly) * 0.58), (lx + tx * pull_in, ly + ty * pull_in), (lx, ly)),
                ("C", (lx - tx * pull_out, ly - ty * pull_out), (top_l, ul_y + (ly - ul_y) * 0.62), (top_l, ul_y)),
                ("C", (top_l, ul_y - ry_t_o * ko), (xm_t - rx_tl_o * ko, yt), (xm_t, yt)),
                ("C", (xm_t + rx_tr_o * ko, yt), (top_r, top_end_y - ry_tr_o * ko), (top_r, top_end_y)),
            ],
            hole=False,
        )
    ]


# ---------------------------------------------------------------------------
# Digits 0-9 (clean Neo-Grotesk tabular proportions, zero notches)
# ---------------------------------------------------------------------------


def _build_digit(ch: str, p: FaceParams):
    w = p.w_digit
    yt = -p.overshoot
    yb = CAP + p.overshoot
    h = yb - yt
    sv, sh = p.cap_v * 0.94, p.cap_h * 0.92
    xm = w / 2

    if ch == "0":
        return [
            _stadium_oval(0.0, yt, w, yb, 0.28, p.k_out, hole=False),
            _stadium_oval(sv, yt + sh, w - sv, yb - sh, 0.24, p.k_in, hole=True),
        ]

    if ch == "1":
        sx = w * 0.56
        return [
            _poly(
                [
                    (sx, 0.0), (sx + sv, 0.0), (sx + sv, CAP), (sx, CAP),
                    (sx, sh * 1.65), (w * 0.18, sh * 2.10), (w * 0.18, sh * 1.25), (sx, 0.0),
                ]
            )
        ]

    if ch == "2":
        top_end = yt + h * 0.33
        r_top = h * 0.28
        outer = _clean_contour(
            [
                (w * 0.06, top_end),
                ("C", (w * 0.08, yt + h * 0.08), (xm - w * 0.28, yt), (xm, yt)),
                ("C", (xm + w * 0.30, yt), (w, yt + h * 0.09), (w, yt + r_top)),
                ("C", (w, yt + h * 0.44), (w * 0.80, CAP * 0.56), (w * 0.46, CAP * 0.72)),
                ("L", (w * 0.36, CAP - sh)),
                ("L", (w, CAP - sh)),
                ("L", (w, CAP)),
                ("L", (0.0, CAP)),
                ("L", (0.0, CAP - sh * 0.95)),
                ("C", (w * 0.06, CAP * 0.74), (w * 0.30, CAP * 0.62), (w * 0.54, CAP * 0.50)),
                ("C", (w - sv, CAP * 0.41), (w - sv, yt + r_top + 0.4), (w - sv, yt + r_top)),
                ("C", (w - sv, yt + sh * 1.1), (xm + w * 0.18, yt + sh), (xm, yt + sh)),
                ("C", (xm - w * 0.18, yt + sh), (w * 0.06 + sv * 0.95, yt + sh * 1.15), (w * 0.06 + sv * 0.95, top_end)),
                ("L", (w * 0.06, top_end)),
            ],
            hole=False,
        )
        return [outer]

    if ch == "3":
        wc = CAP * 0.47
        top_end = yt + h * 0.28
        bot_end = yb - h * 0.29
        ym1 = (yt + wc) / 2
        ym2 = (wc + yb) / 2
        bar_l = w * 0.38
        w_t = w * 0.94
        return [
            _clean_contour(
                [
                    (w * 0.08, top_end),
                    ("C", (w * 0.10, yt + h * 0.06), (xm - w * 0.26, yt), (xm, yt)),
                    ("C", (xm + w * 0.28, yt), (w_t, ym1 - h * 0.16), (w_t, ym1)),
                    ("C", (w_t, ym1 + h * 0.14), (w * 0.82, wc - 0.5), (w * 0.72, wc)),
                    ("C", (w * 0.86, wc + 0.5), (w, ym2 - h * 0.16), (w, ym2)),
                    ("C", (w, ym2 + h * 0.16), (xm + w * 0.30, yb), (xm, yb)),
                    ("C", (xm - w * 0.30, yb), (0.0, yb - h * 0.08), (0.0, bot_end)),
                    ("L", (sv * 0.95, bot_end)),
                    ("C", (sv * 0.95, yb - sh * 1.1), (xm - w * 0.18, yb - sh), (xm, yb - sh)),
                    ("C", (xm + w * 0.22, yb - sh), (w - sv, ym2 + h * 0.10), (w - sv, ym2)),
                    ("C", (w - sv, wc + sh * 0.65), (w * 0.68, wc + sh * 0.48), (bar_l, wc + sh * 0.48)),
                    ("L", (bar_l, wc - sh * 0.48)),
                    ("C", (w * 0.64, wc - sh * 0.48), (w_t - sv, wc - sh * 0.65), (w_t - sv, ym1)),
                    ("C", (w_t - sv, yt + sh * 1.1), (xm + w * 0.18, yt + sh), (xm, yt + sh)),
                    ("C", (xm - w * 0.18, yt + sh), (w * 0.08 + sv * 0.95, yt + sh * 1.1), (w * 0.08 + sv * 0.95, top_end)),
                    ("L", (w * 0.08, top_end)),
                ],
                hole=False,
            )
        ]

    if ch == "4":
        sx = w * 0.62
        bar_b = CAP * 0.74
        bar_t = bar_b - sh
        outer = _poly(
            [
                (sx, 0.0), (sx + sv, 0.0), (sx + sv, bar_t), (w, bar_t), (w, bar_b),
                (sx + sv, bar_b), (sx + sv, CAP), (sx, CAP), (sx, bar_b), (0.0, bar_b), (0.0, bar_t),
            ]
        )
        # Triangle counter inside 4
        inner = _poly([(sx, 4.2), (sx, bar_t), (3.4, bar_t)], hole=True)
        return [outer, inner]

    if ch == "5":
        bar_y = CAP * 0.44
        bot_end = yb - h * 0.28
        ym2 = (bar_y + yb) / 2
        return [
            _clean_contour(
                [
                    (w * 0.14, 0.0),
                    ("L", (w * 0.94, 0.0)),
                    ("L", (w * 0.94, sh)),
                    ("L", (w * 0.14 + sv * 0.95, sh)),
                    ("L", (w * 0.10 + sv * 0.95, bar_y - sh * 0.35)),
                    ("C", (w * 0.36, bar_y - sh * 0.9), (xm + w * 0.06, bar_y - sh * 0.95), (xm + 0.3, bar_y - sh * 0.95)),
                    ("C", (xm + w * 0.32, bar_y - sh * 0.95), (w, ym2 - h * 0.16), (w, ym2)),
                    ("C", (w, ym2 + h * 0.18), (xm + w * 0.30, yb), (xm, yb)),
                    ("C", (xm - w * 0.30, yb), (0.0, yb - h * 0.08), (0.0, bot_end)),
                    ("L", (sv * 0.95, bot_end)),
                    ("C", (sv * 0.95, yb - sh * 1.1), (xm - w * 0.18, yb - sh), (xm, yb - sh)),
                    ("C", (xm + w * 0.22, yb - sh), (w - sv, ym2 + h * 0.10), (w - sv, ym2)),
                    ("C", (w - sv, bar_y + sh * 0.25), (xm + w * 0.15, bar_y + sh * 0.1), (xm, bar_y + sh * 0.1)),
                    ("C", (w * 0.28, bar_y + sh * 0.1), (w * 0.16, bar_y + sh * 0.45), (w * 0.08, bar_y + sh * 0.75)),
                    ("L", (w * 0.14, 0.0)),
                ],
                hole=False,
            )
        ]

    if ch == "6":
        # Clean continuous 6 (top arch opening right + round lower bowl)
        top_cut = yt + h * 0.26
        bowl_t = CAP * 0.39
        ym2 = (bowl_t + yb) / 2
        ry2 = (yb - bowl_t) / 2
        outer = _clean_contour(
            [
                (w * 0.94, top_cut),
                ("L", (w * 0.94 - sv * 0.95, top_cut)),
                ("C", (w * 0.94 - sv * 0.95, yt + sh * 1.1), (xm + w * 0.18, yt + sh), (xm + 0.3, yt + sh)),
                ("C", (sv * 1.15, yt + sh), (sv, CAP * 0.26), (sv, bowl_t + 0.6)),
                ("C", (sv + w * 0.16, bowl_t - 0.1), (xm, bowl_t), (xm + 0.3, bowl_t)),
                ("C", (xm + w * 0.30, bowl_t), (w, ym2 - ry2 * p.k_out), (w, ym2)),
                ("C", (w, ym2 + ry2 * p.k_out), (xm + w * 0.30, yb), (xm, yb)),
                ("C", (xm - w * 0.32, yb), (0.0, ym2 + ry2 * p.k_out), (0.0, ym2)),
                ("L", (0.0, CAP * 0.42)),
                ("C", (0.0, yt + h * 0.14), (xm - w * 0.26, yt), (xm + 0.3, yt)),
                ("C", (xm + w * 0.28, yt), (w * 0.94, yt + h * 0.08), (w * 0.94, top_cut)),
            ],
            hole=False,
        )
        inner = _stadium_oval(sv, bowl_t + sh, w - sv, yb - sh, 0.15, p.k_in, hole=True)
        return [outer, inner]

    if ch == "9":
        # Exact 180-degree rotation of '6'
        six = _build_digit("6", p)
        out = []
        for idx, c in enumerate(six):
            nc = [(w - c[0][0], CAP - c[0][1])]
            for seg in c[1:]:
                nc.append((seg[0], *((w - x, CAP - y) for x, y in seg[1:])))
            out.append(_clean_contour(nc, hole=(idx > 0)))
        return out

    if ch == "7":
        return [
            _poly(
                [
                    (0.0, 0.0), (w, 0.0), (w, sh * 0.95), (w * 0.44, CAP),
                    (w * 0.44 - sv * 1.05, CAP), (w - sv * 1.05, sh), (0.0, sh),
                ]
            )
        ]

    # '8': two stacked symmetric bowls meeting cleanly at wc
    wc = CAP * 0.47
    w_t = w * 0.94
    tx0 = (w - w_t) / 2
    tx1 = tx0 + w_t
    ym1 = (yt + wc) / 2
    ry1 = ym1 - yt
    ym2 = (wc + yb) / 2
    ry2 = yb - ym2
    wx_l = tx0 + w_t * 0.15
    wx_r = tx1 - w_t * 0.15
    outer = _clean_contour(
        [
            (xm, yt),
            ("C", (xm + (w_t / 2) * p.k_out, yt), (tx1, ym1 - ry1 * p.k_out), (tx1, ym1)),
            ("C", (tx1, ym1 + ry1 * 0.72), (wx_r + 1.0, wc - 0.35), (wx_r, wc)),
            ("C", (wx_r + 1.3, wc + 0.35), (w, ym2 - ry2 * 0.72), (w, ym2)),
            ("C", (w, ym2 + ry2 * p.k_out), (xm + (w / 2) * p.k_out, yb), (xm, yb)),
            ("C", (xm - (w / 2) * p.k_out, yb), (0.0, ym2 + ry2 * p.k_out), (0.0, ym2)),
            ("C", (0.0, ym2 - ry2 * 0.72), (wx_l - 1.3, wc + 0.35), (wx_l, wc)),
            ("C", (wx_l - 1.0, wc - 0.35), (tx0, ym1 + ry1 * 0.72), (tx0, ym1)),
            ("C", (tx0, ym1 - ry1 * p.k_out), (xm - (w_t / 2) * p.k_out, yt), (xm, yt)),
        ],
        hole=False,
    )
    in1 = _stadium_oval(tx0 + sv, yt + sh, tx1 - sv, wc - sh * 0.42, 0.10, p.k_in, hole=True)
    in2 = _stadium_oval(sv, wc + sh * 0.42, w - sv, yb - sh, 0.12, p.k_in, hole=True)
    return [outer, in1, in2]


# ---------------------------------------------------------------------------
# Accented Latin & Punctuation (full 96-character MenuSans coverage)
# ---------------------------------------------------------------------------


def _build_punct(ch: str, p: FaceParams):
    sv, sh = p.low_v, p.low_h
    cw = p.cap_v
    xt = CAP - p.x_height

    if ch == ".":
        return [_rect(0.0, CAP - sh * 1.15, sv * 1.08, CAP)]
    if ch == ",":
        dw = sv * 1.08
        return [
            _poly(
                [
                    (0.3, CAP - sh * 1.15), (dw, CAP - sh * 1.15), (dw, CAP),
                    (dw * 0.45, CAP + 2.6), (0.0, CAP + 2.6), (0.3, CAP),
                ]
            )
        ]
    if ch == ":":
        dw = sv * 1.08
        return [_rect(0.0, xt + 1.4, dw, xt + 1.4 + sh * 1.1), _rect(0.0, CAP - sh * 1.15, dw, CAP)]
    if ch == ";":
        dw = sv * 1.08
        return [_rect(0.3, xt + 1.4, dw, xt + 1.4 + sh * 1.1), *_build_punct(",", p)]
    if ch == "!":
        dw = cw * 1.02
        return [_rect(0.0, 0.0, dw, CAP - sh * 1.95), _rect(0.0, CAP - sh * 1.15, dw, CAP)]
    if ch == "?":
        w = 13.0
        xm = w / 2
        yt = -p.overshoot
        top_end = 5.4
        stem_l, stem_r = xm - sv / 2, xm + sv / 2
        hook = _clean_contour(
            [
                (0.4, top_end),
                ("C", (0.5, 1.2), (xm - 3.6, yt), (xm, yt)),
                ("C", (xm + 3.8, yt), (w, 1.4), (w, 5.1)),
                ("C", (w, 8.2), (stem_r + 2.0, 9.6), (stem_r, 11.4)),
                ("L", (stem_r, CAP - sh * 1.95)),
                ("L", (stem_l, CAP - sh * 1.95)),
                ("L", (stem_l, 11.0)),
                ("C", (stem_l, 8.6), (w - sv, 7.6), (w - sv, 5.1)),
                ("C", (w - sv, sh * 1.05), (xm + 2.2, sh), (xm, sh)),
                ("C", (xm - 2.2, sh), (0.4 + sv, sh * 1.1), (0.4 + sv, top_end)),
                ("L", (0.4, top_end)),
            ],
            hole=False,
        )
        dot = _rect(stem_l, CAP - sh * 1.15, stem_r, CAP)
        return [hook, dot]
    if ch == "-":
        return [_rect(0.0, CAP * 0.56 - sh / 2, 8.6, CAP * 0.56 + sh / 2)]
    if ch == "−":
        return [_rect(0.0, CAP * 0.52 - sh / 2, 12.2, CAP * 0.52 + sh / 2)]
    if ch == "_":
        return [_rect(0.0, CAP + 1.0, 12.8, CAP + 1.0 + sh * 0.85)]
    if ch == "+":
        w = 13.0
        xm = w / 2
        ym = CAP * 0.54
        return [
            _poly(
                [
                    (xm - sv / 2, ym - w / 2), (xm + sv / 2, ym - w / 2), (xm + sv / 2, ym - sh / 2),
                    (w, ym - sh / 2), (w, ym + sh / 2), (xm + sv / 2, ym + sh / 2),
                    (xm + sv / 2, ym + w / 2), (xm - sv / 2, ym + w / 2), (xm - sv / 2, ym + sh / 2),
                    (0.0, ym + sh / 2), (0.0, ym - sh / 2), (xm - sv / 2, ym - sh / 2),
                ]
            )
        ]
    if ch == "=":
        w = 13.0
        ym = CAP * 0.54
        gap = 2.6
        return [
            _rect(0.0, ym - gap - sh / 2, w, ym - gap + sh / 2),
            _rect(0.0, ym + gap - sh / 2, w, ym + gap + sh / 2),
        ]
    if ch == "/":
        return [_poly([(6.4, 0.0), (6.4 + sv, 0.0), (sv, CAP), (0.0, CAP)])]
    if ch in "()":
        w = 6.8
        t = sv * 0.84
        yt, yb = -0.8, CAP + 2.2
        ym = (yt + yb) / 2
        if ch == "(":
            return [
                _clean_contour(
                    [
                        (w - t * 0.85, yt),
                        ("L", (w, yt)),
                        ("C", (w - 2.3, yt + 3.4), (t, ym - 4.4), (t, ym)),
                        ("C", (t, ym + 4.4), (w - 2.3, yb - 3.4), (w, yb)),
                        ("L", (w - t * 0.85, yb)),
                        ("C", (w - t * 0.85 - 2.6, yb - 3.5), (0.0, ym + 4.6), (0.0, ym)),
                        ("C", (0.0, ym - 4.6), (w - t * 0.85 - 2.6, yt + 3.5), (w - t * 0.85, yt)),
                    ],
                    hole=False,
                )
            ]
        # Mirror '(' -> ')'
        left = _build_punct("(", p)[0]
        nc = [(w - left[0][0], left[0][1])] + [(seg[0], *((w - x, y) for x, y in seg[1:])) for seg in left[1:]]
        return [_clean_contour(nc, hole=False)]
    if ch == "[":
        w = 6.8
        yt, yb = -0.5, CAP + 2.0
        return [_poly([(0.0, yt), (w, yt), (w, yt + sh * 0.85), (sv * 0.88, yt + sh * 0.85), (sv * 0.88, yb - sh * 0.85), (w, yb - sh * 0.85), (w, yb), (0.0, yb)])]
    if ch == "]":
        w = 6.8
        left = _build_punct("[", p)[0]
        nc = [(w - left[0][0], left[0][1])] + [(seg[0], *((w - x, y) for x, y in seg[1:])) for seg in left[1:]]
        return [_clean_contour(nc, hole=False)]
    if ch == "'":
        return [_rect(0.0, 0.0, sv * 0.88, 6.2)]
    if ch == '"':
        s = sv * 0.86
        return [_rect(0.0, 0.0, s, 6.2), _rect(s + 2.0, 0.0, 2 * s + 2.0, 6.2)]
    if ch == "’":
        s = sv * 0.96
        return [
            _clean_contour(
                [
                    (0.6, 0.0), ("L", (s + 0.6, 0.0)), ("L", (s + 0.6, 3.0)),
                    ("C", (s + 0.6, 5.2), (2.2, 6.8), (0.2, 7.2)),
                    ("L", (0.2, 5.6)),
                    ("C", (1.2, 5.2), (1.3, 4.4), (1.3, 3.4)),
                    ("C", (1.3, 2.2), (0.6, 1.4), (0.6, 0.0)),
                ],
                hole=False,
            )
        ]
    if ch == "”":
        q1 = _build_punct("’", p)
        return q1 + _translate_paths(q1, dx=5.4)
    if ch == "%":
        w = 17.8
        r = 3.6
        t_in = 1.65
        c1 = _stadium_oval(0.0, 0.0, 2 * r, 2 * r, 0.05, 0.55, hole=False)
        c1_in = _stadium_oval(t_in, t_in, 2 * r - t_in, 2 * r - t_in, 0.05, 0.55, hole=True)
        c2 = _stadium_oval(w - 2 * r, CAP - 2 * r, w, CAP, 0.05, 0.55, hole=False)
        c2_in = _stadium_oval(w - 2 * r + t_in, CAP - 2 * r + t_in, w - t_in, CAP - t_in, 0.05, 0.55, hole=True)
        slash = _poly([(w - 4.4, 0.0), (w - 4.4 + sv * 0.82, 0.0), (4.4 + sv * 0.82, CAP), (4.4, CAP)])
        return [c1, c1_in, c2, c2_in, slash]
    if ch == "#":
        w = 14.5
        s = sv * 0.82
        b1 = _poly([(3.8, 0.0), (3.8 + s, 0.0), (2.2 + s, CAP), (2.2, CAP)])
        b2 = _poly([(9.4, 0.0), (9.4 + s, 0.0), (7.8 + s, CAP), (7.8, CAP)])
        h1 = _rect(0.4, 5.6, w, 5.6 + sh * 0.85)
        h2 = _rect(0.0, 12.6, w - 0.4, 12.6 + sh * 0.85)
        return [b1, b2, h1, h2]
    if ch == "$":
        s_paths = _build_S_s("S", p)
        w = p.w_S
        bar = _rect(w / 2 - sv * 0.45, -2.0, w / 2 + sv * 0.45, CAP + 2.0)
        return [*s_paths, bar]
    if ch == "&":
        w = 16.5
        # Clean overlapping figure-8 Neo-Grotesk ampersand
        top_out = _stadium_oval(2.4, -p.overshoot, 12.2, 9.8, 0.10, 0.56, hole=False)
        top_in = _stadium_oval(2.4 + sv * 0.88, sh * 0.85, 12.2 - sv * 0.88, 9.8 - sh * 0.85, 0.05, 0.56, hole=True)
        bot_out = _stadium_oval(0.0, 8.6, 13.4, CAP + p.overshoot, 0.12, 0.56, hole=False)
        bot_in = _stadium_oval(sv * 0.92, 8.6 + sh * 0.88, 13.4 - sv * 0.92, CAP - sh * 0.88, 0.05, 0.56, hole=True)
        leg = _capsule_bar(5.8, 9.4, w - 1.0, CAP - 0.4, sv * 0.94)
        arm = _capsule_bar(14.8, 10.2, 10.6, 17.4, sv * 0.88)
        return [top_out, top_in, bot_out, bot_in, leg, arm]
    if ch == "*":
        w = 10.4
        cx, cy = w / 2, 5.2
        r = 4.6
        arms = []
        for k in range(3):
            ang = math.pi / 2 + k * math.pi / 3
            dx, dy = r * math.cos(ang), r * math.sin(ang)
            arms.append(_capsule_bar(cx - dx, cy - dy, cx + dx, cy + dy, sh * 0.72))
        return arms
    if ch in "<>":
        w = 12.2
        ym = CAP * 0.54
        r = 6.0
        if ch == "<":
            return [
                _poly(
                    [
                        (w, ym - r), (w, ym - r + sh), (sv * 1.15, ym), (w, ym + r - sh),
                        (w, ym + r), (0.0, ym + sh * 0.48), (0.0, ym - sh * 0.48),
                    ]
                )
            ]
        left = _build_punct("<", p)[0]
        nc = [(w - left[0][0], left[0][1])] + [(seg[0], *((w - x, y) for x, y in seg[1:])) for seg in left[1:]]
        return [_clean_contour(nc, hole=False)]
    if ch == "^":
        w = 12.0
        xm = w / 2
        return [_poly([(xm - sv * 0.45, 0.0), (xm + sv * 0.45, 0.0), (w, 8.2), (w - sv * 0.95, 8.2), (xm, 2.5), (sv * 0.95, 8.2), (0.0, 8.2)])]
    if ch == "@":
        w = 19.2
        t = max(1.6, sv * 0.66)
        yt, yb = -p.overshoot, CAP + p.overshoot
        xm, ym = w / 2, (yt + yb) / 2
        rx, ry = w / 2, (yb - yt) / 2
        # Clean open outer ring (gap at bottom-right) + inner 'a' bowl + right vertical stem
        ring = _clean_contour(
            [
                (w - 2.4, yb - 2.4),
                ("C", (w - 4.8, yb - 0.3), (xm + rx * 0.55, yb), (xm, yb)),
                ("C", (xm - rx * 0.58, yb), (0.0, ym + ry * 0.58), (0.0, ym)),
                ("C", (0.0, ym - ry * 0.58), (xm - rx * 0.58, yt), (xm, yt)),
                ("C", (xm + rx * 0.58, yt), (w, ym - ry * 0.58), (w, ym - 0.4)),
                ("L", (w, ym + 3.2)),
                ("C", (w, ym + 5.0), (w - 1.4, ym + 6.0), (w - 3.2, ym + 6.0)),
                ("C", (w - 4.4, ym + 6.0), (w - 5.2, ym + 5.2), (w - 5.2, ym + 3.8)),
                ("L", (w - 5.2, ym - 4.4)),
                ("L", (w - 5.2 - t, ym - 4.4)),
                ("L", (w - 5.2 - t, ym + 4.0)),
                ("C", (w - 5.2 - t, ym + 6.4), (w - 4.2, ym + 7.4), (w - 3.0, ym + 7.4)),
                ("C", (w - 0.2, ym + 7.4), (w - t, ym + 5.4), (w - t, ym + 3.2)),
                ("L", (w - t, ym - 0.4)),
                ("C", (w - t, ym - (ry - t) * 0.58), (xm + (rx - t) * 0.58, yt + t), (xm, yt + t)),
                ("C", (xm - (rx - t) * 0.58, yt + t), (t, ym - (ry - t) * 0.58), (t, ym)),
                ("C", (t, ym + (ry - t) * 0.58), (xm - (rx - t) * 0.58, yb - t), (xm, yb - t)),
                ("C", (xm + (rx - t) * 0.48, yb - t), (w - 5.0, yb - t - 0.4), (w - 3.2, yb - 3.6)),
                ("L", (w - 2.4, yb - 2.4)),
            ],
            hole=False,
        )
        core_out = _stadium_oval(4.4, 5.2, w - 5.2, 15.0, 0.10, 0.56, hole=False)
        core_in = _stadium_oval(4.4 + t, 5.2 + t, w - 5.2 - t, 15.0 - t, 0.05, 0.56, hole=True)
        return [ring, core_out, core_in]
    if ch == "ï":
        sw = max(p.thin_stem * 1.02, p.low_v * 1.04)
        dw = 2.45
        gap = 2.2
        total_w = 2 * dw + gap
        sx = (total_w - sw) / 2
        d1 = _rect(0.0, p.dot_top, dw, p.dot_top + p.dot_h * 0.9)
        d2 = _rect(dw + gap, p.dot_top, total_w, p.dot_top + p.dot_h * 0.9)
        stem = _rect(sx, xt, sx + sw, CAP)
        return [d1, d2, stem]
    if ch == "Ō":
        base = _build_O_Q("O", p)
        bar = _rect(p.w_O * 0.20, -3.2, p.w_O * 0.80, -3.2 + sh * 0.82)
        return [*base, bar]
    if ch == "ō":
        base = _build_o(p)
        bar = _rect(p.w_o * 0.18, xt - 3.2, p.w_o * 0.82, xt - 3.2 + sh * 0.80)
        return [*base, bar]
    if ch == "Ū":
        base = _build_J_U("U", p)
        bar = _rect(p.w_U * 0.20, -3.2, p.w_U * 0.80, -3.2 + sh * 0.82)
        return [*base, bar]
    if ch == "ū":
        base = _build_u(p)
        bar = _rect(p.w_n * 0.15, xt - 3.2, p.w_n * 0.85, xt - 3.2 + sh * 0.80)
        return [*base, bar]
    raise KeyError(f"neogrotesk has no glyph for {ch!r}")


# Edge classes for sidebearing assignment across all 96 characters
_EDGE_CLASS: dict[str, tuple[str, str]] = {
    "A": ("diag", "diag"), "B": ("cap_left", "cap_right"), "C": ("round", "open"),
    "D": ("cap_left", "round"), "E": ("cap_left", "open"), "F": ("cap_left", "open"),
    "G": ("round", "cap_right"), "H": ("cap_left", "cap_left"), "I": ("narrow", "narrow"),
    "J": ("open", "cap_left"), "K": ("cap_left", "diag"), "L": ("cap_left", "open"),
    "M": ("cap_left", "cap_left"), "N": ("cap_left", "cap_left"), "O": ("round", "round"),
    "P": ("cap_left", "cap_right"), "Q": ("round", "round"), "R": ("cap_left", "diag"),
    "S": ("round", "cap_right"), "T": ("diag", "diag"), "U": ("cap_left", "cap_left"),
    "V": ("diag", "diag"), "W": ("diag", "diag"), "X": ("diag", "diag"),
    "Y": ("diag", "diag"), "Z": ("open", "open"),
    "a": ("round", "straight"), "b": ("straight", "round"), "c": ("round", "open"),
    "d": ("round", "straight"), "e": ("round", "round"), "f": ("open", "open"),
    "g": ("round", "round"), "h": ("straight", "straight"), "i": ("narrow", "narrow"),
    "j": ("open", "narrow"), "k": ("straight", "diag"), "l": ("narrow", "narrow"),
    "m": ("straight", "straight"), "n": ("straight", "straight"), "o": ("round", "round"),
    "p": ("straight", "round"), "q": ("round", "straight"), "r": ("straight", "open"),
    "s": ("round", "round"), "t": ("open", "open"), "u": ("straight", "straight"),
    "v": ("diag", "diag"), "w": ("diag", "diag"), "x": ("diag", "diag"),
    "y": ("diag", "diag"), "z": ("open", "open"),
    "ï": ("narrow", "narrow"), "Ō": ("round", "round"), "ō": ("round", "round"),
    "Ū": ("cap_left", "cap_left"), "ū": ("straight", "straight"),
}

ALL_CHARS = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz"
    "0123456789"
    "!\"#$%&'()*+,-./:;<=>?@[]^_"
    "ïŌōŪū’”−"
)


DEFAULT_PARAMS = FaceParams()


def sidebearings(ch: str, p: FaceParams = DEFAULT_PARAMS) -> tuple[float, float]:
    table = {
        "straight": p.sb_straight,
        "round": p.sb_round,
        "open": p.sb_open,
        "diag": p.sb_diag,
        "narrow": p.sb_narrow,
        "cap_left": p.sb_cap_left,
        "cap_right": p.sb_cap_right,
    }
    lc, rc = _EDGE_CLASS.get(ch, ("round", "round"))
    return table[lc], table[rc]


def params_for_axes(axes) -> FaceParams:
    """Adapt default FaceParams smoothly to a menusans.Axes instance."""
    base = FaceParams()
    # Default rounded.ability pen is (1.35, 0.95). Isotropic pens (p0 == p1)
    # scale horizontal and vertical strokes together so light/bold weights stay balanced.
    px_gain = max(0.55, min(1.45, axes.pen[0] / 1.35))
    if abs(axes.pen[0] - axes.pen[1]) < 1e-6:
        py_gain = px_gain
    else:
        py_gain = max(0.55, min(1.45, axes.pen[1] / 0.95))
    xh_gain = max(0.75, min(1.18, axes.x_height / 0.94))
    desc_gain = max(0.45, min(1.45, axes.descender))
    w_gain = max(0.80, min(1.30, axes.w_width / 1.34))
    lw_gain = max(0.80, min(1.30, axes.lower_w_width / 1.27))
    m_gain = max(0.80, min(1.30, axes.m_width / 1.20))

    # Clamp stroke thickness so counters stay cleanly open even at bold w4.ko weight!
    cap_v = min(base.w_P * 0.29, base.cap_v * px_gain)
    cap_h = min(4.2, base.cap_h * py_gain)
    low_v = min(base.w_round * 0.31, base.low_v * px_gain)
    low_h = min(3.7, base.low_h * py_gain)
    xh = min(16.6, base.x_height * xh_gain)
    xh_scale = xh / base.x_height
    return replace(
        base,
        x_height=xh,
        descender=base.descender * desc_gain,
        t_bar_y=CAP - (CAP - base.t_bar_y) * xh_scale,
        dot_h=min(4.2, base.dot_h * py_gain),
        cap_v=cap_v,
        cap_h=cap_h,
        low_v=low_v,
        low_h=low_h,
        diag_cap=min(4.6, base.diag_cap * px_gain),
        diag_low=min(4.0, base.diag_low * px_gain),
        thin_stem=min(4.2, base.thin_stem * px_gain),
        e_bar_y=CAP - (CAP - base.e_bar_y) * xh_scale,
        e_bar_h=min(3.4, base.e_bar_h * py_gain),
        w_m=base.w_m * m_gain,
        w_w=base.w_w * lw_gain,
        w_I=min(4.8, base.w_I * px_gain),
        w_M=base.w_M * m_gain,
        w_W=base.w_W * w_gain,
    )


def build_glyph(ch: str, p: FaceParams = DEFAULT_PARAMS, *, single_g: bool = False):
    if ch == "A":
        return _build_A(p)
    if ch in "BPR":
        return _build_P_B_R(ch, p)
    if ch in "CG":
        return _build_C_G(ch, p)
    if ch == "D":
        return _build_D(p)
    if ch in "EFHLT":
        return _build_E_F_H_L_T(ch, p)
    if ch in "Il":
        return _build_i_l_I(ch, p)
    if ch in "JU":
        return _build_J_U(ch, p)
    if ch in "Kk":
        return _build_K_k(ch, p)
    if ch in "MN":
        return _build_M_N(ch, p)
    if ch in "OQ":
        return _build_O_Q(ch, p)
    if ch in "Ss":
        return _build_S_s(ch, p)
    if ch in "Vv":
        return _build_V_v(ch, p)
    if ch in "Ww":
        return _build_W_w(ch, p)
    if ch in "Xx":
        return _build_X_x(ch, p)
    if ch == "Y":
        return _build_Y(p)
    if ch in "Zz":
        return _build_Z_z(ch, p)
    if ch == "a":
        return _build_a(p)
    if ch in "bdpq":
        return _build_bdpq(ch, p)
    if ch == "c":
        return _build_c(p)
    if ch == "e":
        return _build_e(p)
    if ch == "f":
        return _build_f(p)
    if ch == "g":
        return _build_g(p, single_storey=single_g)
    if ch in "hnm":
        return _build_hnm(ch, p)
    if ch == "i":
        return _build_i_l_I("i", p)
    if ch == "j":
        return _build_j(p)
    if ch == "o":
        return _build_o(p)
    if ch == "r":
        return _build_r(p)
    if ch == "t":
        return _build_t(p)
    if ch == "u":
        return _build_u(p)
    if ch == "y":
        return _build_y(p)
    if ch in "0123456789":
        return _build_digit(ch, p)
    return _build_punct(ch, p)


def build_glyphs(
    p: FaceParams = DEFAULT_PARAMS,
    *,
    single_g: bool = False,
    cap_target: float = 17.2,
    x_scale: float = 1.0,
) -> dict[str, tuple[list, tuple[float, float, float, float]]]:
    """Emit all 96 MenuSans glyphs as {ch: (paths, box)} scaled to `cap_target`."""
    sy = cap_target / CAP
    sx = sy * x_scale
    dy = p.baseline_y
    out: dict[str, tuple[list, tuple[float, float, float, float]]] = {}
    for ch in ALL_CHARS:
        paths = build_glyph(ch, p, single_g=single_g)
        if dy:
            paths = _translate_paths(paths, dy=dy)
        scaled = [
            [(c[0][0] * sx, c[0][1] * sy)]
            + [(seg[0], *((x * sx, y * sy) for x, y in seg[1:])) for seg in c[1:]]
            for c in paths
        ]
        out[ch] = (scaled, _bbox(scaled))
    return out
