"""Unified pure-Python typographic vector outline + exact 2D SDF rendering engine.

Zero FontForge dependency:
- Builds museum-grade typographic contours from three minimal-knot geometric primitives:
  1. `g1_spline(nodes)`: G1-continuous tangent-locked cubic Bezier loops.
  2. `filleted_poly(pts)`: Exact straight-edged polygons with clamped smooth circular/cubic fillets.
  3. `serif_stroke(...)` / `serif_arm(...)` / `tapered_blade(...)`: Clean typographic strokes.
- Evaluates exact boolean CSG (union of solids, subtraction of counters) on 8x supersampled Cairo
  coverage — eliminating FontForge `removeOverlap()` crashes and internal overlap stroke seams.
- Paints fills (opaque or translucent), multi-stop vertical/specular gradients, single/double rings,
  outer borders, Gaussian glows, and drop shadows from an exact O(W*H) Felzenszwalb-Huttenlocher 2D
  Signed Distance Field (pure NumPy, zero scipy dependency).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import cairo
import numpy as np
from PIL import Image

from .menu_effects import Label, blur, rgba_image

Contour = list  # [start_xy, ("L", end_xy) | ("C", c1, c2, end_xy), ...]


@dataclass(frozen=True)
class GlyphOps:
    """Boolean layer sequence for one glyph: list of (op, contours) where op is '+' (union) or '-' (subtract)."""
    layers: tuple[tuple[str, tuple[Contour, ...]], ...]
    advance: float
    bbox: tuple[float, float, float, float] = field(default=(0.0, 0.0, 0.0, 0.0))


# ---------------------------------------------------------------------------
# 1. Clean Minimal-Knot Typographic Primitives (y-down design coordinates)
# ---------------------------------------------------------------------------
def _signed_area_xy(pts: list[tuple[float, float]]) -> float:
    n = len(pts)
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))


def ensure_cw(contour: Contour) -> Contour:
    """Force a closed contour to positive signed area (clockwise in y-down coords) so NONZERO unions cleanly."""
    pts = [contour[0]]
    for seg in contour[1:]:
        if seg[0] == "L":
            pts.append(seg[1])
        else:
            # Sample midpoint for accurate area sign on curved contours
            p0 = pts[-1]
            p1, p2, p3 = seg[1], seg[2], seg[3]
            mid = (0.125 * p0[0] + 0.375 * p1[0] + 0.375 * p2[0] + 0.125 * p3[0],
                   0.125 * p0[1] + 0.375 * p1[1] + 0.375 * p2[1] + 0.125 * p3[1])
            pts.extend([mid, p3])
    if _signed_area_xy(pts) >= 0:
        return contour
    # Reverse contour segments
    rev: list = [contour[-1][-1]]
    prev = contour[0]
    segs = []
    for seg in contour[1:]:
        segs.append((prev, seg))
        prev = seg[-1]
    for start, seg in reversed(segs):
        if seg[0] == "L":
            rev.append(("L", start))
        else:
            rev.append(("C", seg[2], seg[1], start))
    return rev


def g1_spline(nodes: list[tuple[float, float, float, float, float, float]]) -> Contour:
    """Closed cubic-Bezier contour from G1 tangent-locked nodes: (x, y, ang_in_deg, ang_out_deg, h_in, h_out).

    Angles are in degrees (0 = +x right, 90 = +y down, 180 = -x left, 270 = -y up).
    When h_out == 0 and next h_in == 0, emits an exact 2-point straight line ('L').
    """
    n = len(nodes)
    segs: Contour = [(float(nodes[0][0]), float(nodes[0][1]))]
    for i in range(n):
        x0, y0, _, ao, _, ho = nodes[i]
        x1, y1, ai, _, hi, _ = nodes[(i + 1) % n]
        if ho <= 1e-6 and hi <= 1e-6:
            segs.append(("L", (float(x1), float(y1))))
        else:
            ra0 = math.radians(ao)
            ra1 = math.radians(ai)
            c1 = (x0 + ho * math.cos(ra0), y0 + ho * math.sin(ra0))
            c2 = (x1 - hi * math.cos(ra1), y1 - hi * math.sin(ra1))
            segs.append(("C", c1, c2, (float(x1), float(y1))))
    return ensure_cw(segs)


def smart_contour(nodes: list[tuple]) -> Contour:
    """Single closed boundary contour mixing straight edges, bowed calligraphic edges, and tangent-locked arcs.

    Each item starts at (x, y) and specifies the outgoing segment to the next vertex:
      (x, y)                           -> straight line
      (x, y, bow)                      -> monotonic cubic bowed outward by `bow` (>0 outward on CW y-down)
      (x, y, ('A', a0, h0, a1, h1))    -> cubic arc with departure angle a0 (deg), h0 and arrival angle a1, h1
      (x, y, ('C', c1x, c1y, c2x, c2y))-> explicit cubic control points
    """
    n = len(nodes)
    segs: Contour = [(float(nodes[0][0]), float(nodes[0][1]))]
    for i in range(n):
        cur = nodes[i]
        nxt = nodes[(i + 1) % n]
        x0, y0 = float(cur[0]), float(cur[1])
        x1, y1 = float(nxt[0]), float(nxt[1])
        spec = cur[2] if len(cur) > 2 else 0.0
        if isinstance(spec, (int, float)):
            bow = float(spec)
            dx, dy = x1 - x0, y1 - y0
            L = math.hypot(dx, dy)
            if abs(bow) <= 1e-6 or L <= 1e-6:
                segs.append(("L", (x1, y1)))
            else:
                nx, ny = dy / L, -dx / L  # outward normal on CW y-down contour
                c1 = (x0 + dx * (1.0 / 3.0) + nx * bow, y0 + dy * (1.0 / 3.0) + ny * bow)
                c2 = (x0 + dx * (2.0 / 3.0) + nx * bow, y0 + dy * (2.0 / 3.0) + ny * bow)
                segs.append(("C", c1, c2, (x1, y1)))
        elif spec[0] == "A":
            _, a0, h0, a1, h1 = spec
            r0, r1 = math.radians(a0), math.radians(a1)
            c1 = (x0 + h0 * math.cos(r0), y0 + h0 * math.sin(r0))
            c2 = (x1 - h1 * math.cos(r1), y1 - h1 * math.sin(r1))
            segs.append(("C", c1, c2, (x1, y1)))
        elif spec[0] == "C":
            segs.append(("C", (float(spec[1]), float(spec[2])), (float(spec[3]), float(spec[4])), (x1, y1)))
        else:
            raise ValueError(f"Unknown smart_contour segment spec: {spec!r}")
    return ensure_cw(segs)


def filleted_poly(pts: list[tuple[float, ...]]) -> Contour:
    """Closed polygon of (x, y[, radius]) vertices with exact clamped cubic-arc corner fillets."""
    xy = [(float(p[0]), float(p[1])) for p in pts]
    r = [float(p[2]) if len(p) > 2 else 0.0 for p in pts]
    n = len(xy)

    def req_dist(i: int) -> float:
        if r[i] <= 1e-6:
            return 0.0
        ax, ay = xy[(i - 1) % n]
        vx, vy = xy[i]
        bx, by = xy[(i + 1) % n]
        la, lb = math.hypot(ax - vx, ay - vy), math.hypot(bx - vx, by - vy)
        if la < 1e-9 or lb < 1e-9:
            return 0.0
        c = max(-1.0, min(1.0, ((ax - vx) * (bx - vx) + (ay - vy) * (by - vy)) / (la * lb)))
        th = math.acos(c)
        if th < 1e-3 or abs(th - math.pi) < 1e-3:
            return 0.0
        return r[i] / math.tan(th / 2.0)

    d = [req_dist(i) for i in range(n)]
    k = [1.0] * n
    for i in range(n):
        j = (i + 1) % n
        need, have = d[i] + d[j], math.dist(xy[i], xy[j])
        if need > have and need > 1e-9:
            scale = have / need * 0.99
            k[i] = min(k[i], scale)
            k[j] = min(k[j], scale)

    def fillet_at(i: int):
        ri = r[i] * k[i]
        if ri <= 1e-6:
            return None
        ax, ay = xy[(i - 1) % n]
        vx, vy = xy[i]
        bx, by = xy[(i + 1) % n]
        la, lb = math.hypot(ax - vx, ay - vy), math.hypot(bx - vx, by - vy)
        u1 = ((ax - vx) / la, (ay - vy) / la)
        u2 = ((bx - vx) / lb, (by - vy) / lb)
        th = math.acos(max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1])))
        if th < 1e-3 or abs(th - math.pi) < 1e-3:
            return None
        dist = ri / math.tan(th / 2.0)
        h = (4.0 / 3.0) * math.tan((math.pi - th) / 4.0) * ri
        p1 = (vx + u1[0] * dist, vy + u1[1] * dist)
        p2 = (vx + u2[0] * dist, vy + u2[1] * dist)
        c1 = (p1[0] - u1[0] * h, p1[1] - u1[1] * h)
        c2 = (p2[0] - u2[0] * h, p2[1] - u2[1] * h)
        return p1, c1, c2, p2

    f0 = fillet_at(0)
    start = f0[3] if f0 else xy[0]
    segs: Contour = [start]
    for i in range(1, n):
        fi = fillet_at(i)
        if fi is None:
            segs.append(("L", xy[i]))
        else:
            p1, c1, c2, p2 = fi
            segs.append(("L", p1))
            segs.append(("C", c1, c2, p2))
    if f0 is None:
        segs.append(("L", start))
    else:
        p1, c1, c2, p2 = f0
        segs.append(("L", p1))
        segs.append(("C", c1, c2, p2))
    return ensure_cw(segs)


def serif_stroke(xt: float, xb: float, wt: float, wb: float, y0: float, y1: float,
                 top: tuple[float, float], bot: tuple[float, float], *,
                 serif: float, send: float, brk: float, tip: float = 0.0) -> Contour:
    """Vertical or slanted tapered serif stroke with exact straight edges and smooth cubic fillet brackets."""
    def L(y: float) -> float:
        return xt - wt / 2.0 + (xb - wb / 2.0 - xt + wt / 2.0) * (y - y0) / (y1 - y0)

    def R(y: float) -> float:
        return xt + wt / 2.0 + (xb + wb / 2.0 - xt - wt / 2.0) * (y - y0) / (y1 - y0)

    (tl, tr), (bl, br) = top, bot
    pts: list[tuple[float, ...]] = [(L(y0) - tl, y0, tip if tl else 0.0)]
    if tr:
        pts += [(R(y0) + tr, y0, tip), (R(y0) + tr, y0 + send, tip), (R(y0 + serif), y0 + serif, brk)]
    else:
        pts += [(R(y0), y0)]
    if br:
        pts += [(R(y1 - serif), y1 - serif, brk), (R(y1) + br, y1 - send, tip), (R(y1) + br, y1, tip)]
    else:
        pts += [(R(y1), y1)]
    if bl:
        pts += [(L(y1) - bl, y1, tip), (L(y1) - bl, y1 - send, tip), (L(y1 - serif), y1 - serif, brk)]
    else:
        pts += [(L(y1), y1)]
    if tl:
        pts += [(L(y0 + serif), y0 + serif, brk), (L(y0) - tl, y0 + send, tip)]
    return filleted_poly(pts)


def serif_arm(x0: float, x1: float, y: float, h: float, *,
              up: float = 0.0, dn: float = 0.0, left_dn: float = 0.0,
              beak_w: float = 3.0, brk: float = 6.0, tip: float = 0.0) -> Contour:
    """Horizontal serif arm with smooth bracketed vertical beaks (for E, F, L, T, Z)."""
    pts: list[tuple[float, ...]] = [(x0, y)]
    if up > 0:
        pts += [(x1 - beak_w, y, brk), (x1 - tip * 0.5, y - up, tip), (x1, y - up, tip)]
    else:
        pts += [(x1, y)]
    if dn > 0:
        pts += [(x1, y + h + dn, tip), (x1 - beak_w * 0.45, y + h + dn, tip), (x1 - beak_w, y + h, brk)]
    else:
        pts += [(x1, y + h)]
    if left_dn > 0:
        pts += [(x0 + beak_w, y + h, brk), (x0 + beak_w * 0.45, y + h + left_dn, tip), (x0, y + h + left_dn, tip)]
    else:
        pts += [(x0, y + h)]
    return filleted_poly(pts)


def tapered_blade(p0: tuple[float, float], p1: tuple[float, float],
                  w0: float, w1: float, waist: float = 0.0, tip_flare: float = 0.0) -> Contour:
    """Dynamic waisted/tapered calligraphic stroke from p0 (width w0) to p1 (width w1).

    `waist` pulls the stroke sides slightly inward at midpoint (subtle organic flare at ends).
    """
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    ln = max(1e-6, math.hypot(dx, dy))
    tx, ty = dx / ln, dy / ln
    nx, ny = -ty, tx
    a0, a1 = (p0[0] + nx * w0 * 0.5, p0[1] + ny * w0 * 0.5), (p1[0] + nx * w1 * 0.5, p1[1] + ny * w1 * 0.5)
    b1, b0 = (p1[0] - nx * w1 * 0.5, p1[1] - ny * w1 * 0.5), (p0[0] - nx * w0 * 0.5, p0[1] - ny * w0 * 0.5)
    if abs(waist) < 1e-4 and abs(tip_flare) < 1e-4:
        return ensure_cw([a0, ("L", a1), ("L", b1), ("L", b0), ("L", a0)])
    # Smooth quadratic-as-cubic inward waist along both sides
    m_a = ((a0[0] + a1[0]) * 0.5 - nx * waist, (a0[1] + a1[1]) * 0.5 - ny * waist)
    m_b = ((b0[0] + b1[0]) * 0.5 + nx * waist, (b0[1] + b1[1]) * 0.5 + ny * waist)
    c1a = (a0[0] + 2.0 / 3.0 * (m_a[0] - a0[0]), a0[1] + 2.0 / 3.0 * (m_a[1] - a0[1]))
    c2a = (a1[0] + 2.0 / 3.0 * (m_a[0] - a1[0]), a1[1] + 2.0 / 3.0 * (m_a[1] - a1[1]))
    c1b = (b1[0] + 2.0 / 3.0 * (m_b[0] - b1[0]), b1[1] + 2.0 / 3.0 * (m_b[1] - b1[1]))
    c2b = (b0[0] + 2.0 / 3.0 * (m_b[0] - b0[0]), b0[1] + 2.0 / 3.0 * (m_b[1] - b0[1]))
    return ensure_cw([a0, ("C", c1a, c2a, a1), ("L", b1), ("C", c1b, c2b, b0), ("L", a0)])


def oval_contour(cx: float, cy: float, rx: float, ry: float) -> Contour:
    """Exact 4-node G1 smooth ellipse contour (CW in y-down)."""
    kx, ky = rx * 0.55228475, ry * 0.55228475
    return g1_spline([
        (cx, cy - ry, 0.0, 0.0, kx, kx),
        (cx + rx, cy, 90.0, 90.0, ky, ky),
        (cx, cy + ry, 180.0, 180.0, kx, kx),
        (cx - rx, cy, 270.0, 270.0, ky, ky),
    ])


def contour_bounds(contours: list[Contour]) -> tuple[float, float, float, float]:
    """Tight control-point bounding box (x0, y0, x1, y1) of contours."""
    xs, ys = [], []
    for c in contours:
        if not c:
            continue
        xs.append(c[0][0])
        ys.append(c[0][1])
        for seg in c[1:]:
            if seg[0] == "L":
                xs.append(seg[1][0])
                ys.append(seg[1][1])
            else:
                p0 = (xs[-1], ys[-1])
                p1, p2, p3 = seg[1], seg[2], seg[3]
                for t in (0.25, 0.5, 0.75, 1.0):
                    om = 1.0 - t
                    xs.append(om**3 * p0[0] + 3 * om**2 * t * p1[0] + 3 * om * t**2 * p2[0] + t**3 * p3[0])
                    ys.append(om**3 * p0[1] + 3 * om**2 * t * p1[1] + 3 * om * t**2 * p2[1] + t**3 * p3[1])
    if not xs:
        return (0.0, 0.0, 0.0, 0.0)
    return (min(xs), min(ys), max(xs), max(ys))


# ---------------------------------------------------------------------------
# 2. Exact Boolean CSG Supersampled Rasterizer (ZERO FontForge!)
# ---------------------------------------------------------------------------
def _trace_contours(ctx: cairo.Context, contours: tuple[Contour, ...] | list[Contour], ox: float) -> None:
    for c in contours:
        if not c:
            continue
        ctx.move_to(ox + c[0][0], c[0][1])
        for seg in c[1:]:
            if seg[0] == "L":
                ctx.line_to(ox + seg[1][0], seg[1][1])
            else:
                ctx.curve_to(ox + seg[1][0], seg[1][1], ox + seg[2][0], seg[2][1], ox + seg[3][0], seg[3][1])
        ctx.close_path()


def _raster_layer(placed_contours: list[tuple[tuple[Contour, ...], float]],
                  w: int, h: int, sx: float, sy: float, slant: float,
                  ox_px: float, top_px: float, cap_design: float, ss: int = 4) -> np.ndarray:
    surf = cairo.ImageSurface(cairo.FORMAT_A8, w * ss, h * ss)
    ctx = cairo.Context(surf)
    ctx.set_fill_rule(cairo.FILL_RULE_WINDING)
    ctx.set_source_rgba(0, 0, 0, 1)
    ctx.scale(ss, ss)
    ctx.translate(ox_px, top_px)
    ctx.transform(cairo.Matrix(sx, 0.0, -slant * sx, sy, slant * cap_design * sx, 0.0))
    for contours, gx in placed_contours:
        _trace_contours(ctx, contours, gx)
    ctx.fill()
    surf.flush()
    buf = np.frombuffer(surf.get_data(), dtype=np.uint8).reshape(h * ss, surf.get_stride())[:, :w * ss]
    return buf.reshape(h, ss, w, ss).mean(axis=(1, 3)) / 255.0


def rasterize_glyph_ops(placed: list[tuple[GlyphOps, float]],
                        w: int, h: int, sx: float, sy: float, slant: float,
                        ox_px: float, top_px: float, cap_design: float, ss: int = 4) -> np.ndarray:
    """Evaluate exact boolean CSG layers ('+' union, '-' subtract) across all placed glyphs."""
    max_layers = max((len(g.layers) for g, _ in placed), default=0)
    cov = np.zeros((h, w), dtype=np.float64)
    for li in range(max_layers):
        adds = [(g.layers[li][1], gx) for g, gx in placed if li < len(g.layers) and g.layers[li][0] == "+"]
        subs = [(g.layers[li][1], gx) for g, gx in placed if li < len(g.layers) and g.layers[li][0] == "-"]
        if adds:
            a = _raster_layer(adds, w, h, sx, sy, slant, ox_px, top_px, cap_design, ss)
            cov = np.maximum(cov, a)
        if subs:
            s = _raster_layer(subs, w, h, sx, sy, slant, ox_px, top_px, cap_design, ss)
            cov = np.clip(cov - s, 0.0, 1.0)
    return cov


# ---------------------------------------------------------------------------
# 3. Exact 2D Euclidean Distance Transform & Unified SDF Style Renderer
#    Felzenszwalb & Huttenlocher (2012), pure NumPy O(W*H), zero scipy!
# ---------------------------------------------------------------------------
def _edt_1d(f: np.ndarray) -> np.ndarray:
    n, m = f.shape
    v = np.zeros((n, m), dtype=np.int32)
    z = np.zeros((n + 1, m), dtype=np.float64)
    k = np.zeros(m, dtype=np.int32)
    z[0, :] = -1e18
    z[1, :] = 1e18
    cols = np.arange(m)
    for q in range(1, n):
        fq = f[q]
        q2 = float(q * q)
        while True:
            vk = v[k, cols]
            s = ((fq + q2) - (f[vk, cols] + vk * vk)) / (2.0 * (q - vk))
            back = (s <= z[k, cols]) & (k > 0)
            if not back.any():
                break
            k[back] -= 1
        vk = v[k, cols]
        s = ((fq + q2) - (f[vk, cols] + vk * vk)) / (2.0 * (q - vk))
        k += 1
        v[k, cols] = q
        z[k, cols] = s
        z[k + 1, cols] = 1e18
    out = np.empty_like(f)
    k[:] = 0
    for q in range(n):
        while True:
            adv = z[k + 1, cols] < q
            if not adv.any():
                break
            k[adv] += 1
        vk = v[k, cols]
        d = q - vk
        out[q] = d * d + f[vk, cols]
    return out


def edt_2d(binary_fg: np.ndarray) -> np.ndarray:
    f = np.where(binary_fg, 0.0, 1e12)
    return np.sqrt(np.maximum(0.0, _edt_1d(_edt_1d(f).T).T))


def sdf_from_coverage(cov: np.ndarray) -> np.ndarray:
    """Exact sub-pixel signed distance (negative inside, positive outside) from supersampled coverage [0..1]."""
    fg = cov >= 0.5
    if not fg.any():
        return np.full(cov.shape, 1e6, dtype=np.float64)
    if fg.all():
        return np.full(cov.shape, -1e6, dtype=np.float64)
    d_out = edt_2d(fg)
    d_in = edt_2d(~fg)
    sdf = np.where(fg, -np.maximum(0.0, d_in - 0.5), np.maximum(0.0, d_out - 0.5))
    boundary = (cov > 0.01) & (cov < 0.99)
    return np.where(boundary, 0.5 - cov, sdf)


def render_sdf(fill_cov: np.ndarray, st: dict, scale: float, top_px: float, cap_px: float) -> Image.Image:
    """Paint opaque/translucent fill + gradient + crisp rings + glow + shadow via exact SDF (zero seams)."""
    h, w = fill_cov.shape
    s = float(scale)
    F = np.clip(fill_cov, 0.0, 1.0)
    sdf = sdf_from_coverage(F)

    # Ring 1 (inner crisp rim)
    ring_r = st.get("ring", 0.0) * s
    if ring_r > 0:
        R1 = np.clip(0.5 + (ring_r - sdf), 0.0, 1.0)
        if st.get("ring_sigma", 0.0) > 0.05:
            R1 = blur(R1, st["ring_sigma"] * s)
    else:
        R1 = np.zeros_like(F)

    # Optional Ring 2 (outer border outside Ring 1)
    ring2_r = st.get("ring2", 0.0) * s
    if ring2_r > 0:
        R2 = np.clip(0.5 + (ring2_r - sdf), 0.0, 1.0)
        if st.get("ring2_sigma", 0.0) > 0.05:
            R2 = blur(R2, st["ring2_sigma"] * s)
    else:
        R2 = np.zeros_like(F)

    # Outer Gaussian glow
    glow_r = st.get("glow", 0.0) * s
    if glow_r > 0:
        G = np.clip(0.5 + (glow_r - sdf), 0.0, 1.0)
        if st.get("glow_sigma", 0.0) > 0:
            G = np.clip(st.get("glow_k", 1.0) * blur(G, st["glow_sigma"] * s), 0.0, 1.0)
    else:
        G = np.zeros_like(F)

    # Fill gradient
    t = np.clip(((np.arange(h) + 0.5) - top_px) / max(1.0, cap_px), 0.0, 1.0)
    if "stops" in st:
        pts = [p for p, _ in st["stops"]]
        fill_rgb = np.stack([np.interp(t, pts, [c[i] for _, c in st["stops"]]) for i in range(3)], 1)[:, None, :]
    else:
        fill_rgb = ((1.0 - t)[:, None, None] * np.array(st["fill_top"], float)
                    + t[:, None, None] * np.array(st["fill_bot"], float))

    ring1_rgb = np.array(st.get("ring_col", (255, 255, 255)), float)
    ring2_rgb = np.array(st.get("ring2_col", (0, 0, 0)), float)
    glow_rgb = np.array(st.get("glow_col", (255, 255, 255)), float)

    a_fill = F * st.get("fill_alpha", 1.0)
    a_r1 = (1.0 - F) * R1
    m1 = np.maximum(F, R1)
    a_r2 = (1.0 - m1) * R2
    m2 = np.maximum(m1, R2)
    a_glow = (1.0 - m2) * G

    alpha = np.clip(a_fill + a_r1 + a_r2 + a_glow, 0.0, 1.0)
    pre = (a_fill[..., None] * fill_rgb
           + a_r1[..., None] * ring1_rgb
           + a_r2[..., None] * ring2_rgb
           + a_glow[..., None] * glow_rgb)
    return rgba_image(pre, alpha)


def render_word(text: str, glyph_fn, cap_design: float, st: dict, scale: float = 1.0,
                hscale_override: float | None = None, asc_design: float = 0.0,
                desc_design: float = 0.0, kern: dict[str, float] | None = None,
                max_width_px: float | None = None) -> Label:
    """Lay out and render `text` via exact CSG + 2D SDF at true typographic metrics (no bitmap stretching)."""
    s = float(scale)
    cap_px = st["cap"] * s
    sy = cap_px / cap_design
    hs = st.get("hscale", 1.0) if hscale_override is None else float(hscale_override)
    slant = st.get("slant", 0.0)
    track = st.get("track", 0.0)

    placed: list[tuple[GlyphOps, float]] = []
    pen = 0.0
    prev = ""
    for ch in text:
        if prev and kern:
            pen += kern.get(prev + ch, 0.0)
        g = glyph_fn(ch)
        if g.layers:
            placed.append((g, pen))
        pen += g.advance + track
        prev = ch
    if placed:
        pen -= track

    pad = math.ceil((max(st.get("ring", 0.0), st.get("ring2", 0.0), st.get("glow", 0.0))
                     + 3.0 * st.get("glow_sigma", 0.0) + 2.0) * s) + 4
    halo_px = (max(st.get("ring", 0.0), st.get("ring2", 0.0), st.get("glow", 0.0))
               + 2.4 * st.get("glow_sigma", 0.0)) * s
    if max_width_px is not None and pen > 0:
        avail = max(8.0, float(max_width_px) - 2.0 * halo_px)
        nat_w = (pen + abs(slant) * cap_design) * sy * hs
        if nat_w > avail:
            hs *= max(0.30, avail / nat_w)
    sx = sy * hs
    asc_px = math.ceil(abs(asc_design) * sy)
    desc_px = math.ceil(max(0.0, desc_design) * sy)
    sl_extra = math.ceil(abs(slant) * (cap_design + abs(asc_design) + desc_design) * sx) + 4
    w = max(8, math.ceil(pen * sx) + 2 * pad + sl_extra)
    h = max(8, math.ceil(cap_px) + asc_px + desc_px + 2 * pad)
    ox_px = float(pad + (sl_extra if slant > 0 else 0))
    top_px = float(pad + asc_px)
    baseline = top_px + cap_px

    cov = rasterize_glyph_ops(placed, w, h, sx, sy, slant, ox_px, top_px, cap_design, ss=4)
    im = render_sdf(cov, st, s, top_px, cap_px)
    bb = im.getbbox() or (0, 0, w, h)
    return Label(im, baseline, bb, ox_px, pen * sx)
