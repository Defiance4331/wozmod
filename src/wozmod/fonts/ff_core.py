"""Shared FontForge-outline loading, Cairo rasterization, and pure-NumPy paint primitives.

Runs under the font Python (Cairo + NumPy + Pillow, no FontForge or SciPy required at render time).
"""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path

import cairo
import numpy as np
from PIL import Image

OUTLINES_DIR = Path(__file__).resolve().parent / "ff_outlines"


@cache
def load_outline_data(name: str) -> dict:
    """Load a curated JSON outline or preset file from `ff_outlines/<name>.json`."""
    path = OUTLINES_DIR / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def draw_simple_paths(ctx: cairo.Context, paths: list) -> None:
    """Draw `simple_badges` paths `[[[x0, y0], [x1, y1] | [c1x, c1y, c2x, c2y, x1, y1], ...]]`."""
    for path in paths:
        if not path:
            continue
        ctx.move_to(float(path[0][0]), float(path[0][1]))
        for seg in path[1:]:
            if len(seg) == 2:
                ctx.line_to(float(seg[0]), float(seg[1]))
            else:
                ctx.curve_to(
                    float(seg[0]), float(seg[1]),
                    float(seg[2]), float(seg[3]),
                    float(seg[4]), float(seg[5]),
                )
        ctx.close_path()


def draw_contours(ctx: cairo.Context, contours: list) -> None:
    """Append closed linear and cubic contours in the master's coordinate system."""
    draw_contours_transformed(ctx, contours, lambda point: point)


def draw_contours_transformed(
    ctx: cairo.Context,
    contours: list,
    point_fn,
) -> None:
    """Append closed contours after mapping every `(x, y)` control point with `point_fn`."""
    for contour in contours:
        # Emblems call their all-cubic edge lists "cubics". Compact masters omit the wrapper.
        edges = contour
        if isinstance(contour, dict):
            edges = contour["edges"] if "edges" in contour else contour["cubics"]
        if not edges:
            continue
        ctx.move_to(*point_fn(edges[0][0]))
        n = len(edges)
        for i, edge in enumerate(edges):
            end = point_fn(edges[(i + 1) % n][0])
            if len(edge) == 1:
                ctx.line_to(*end)
            else:
                ctx.curve_to(*point_fn(edge[1]), *point_fn(edge[2]), *end)
        ctx.close_path()


def raster_a8(
    w: int,
    h: int,
    draw_fn,
    *,
    scale: float = 3.0,
    stroke: float = 0.0,
    stroke_aspect: float = 1.0,
    even_odd: bool = True,
    tolerance: float = 0.02,
    antialias: int = cairo.ANTIALIAS_DEFAULT,
) -> np.ndarray:
    """Rasterize vector geometry into a float32 `[0, 1]` coverage buffer of shape `(h, w)`."""
    surf = cairo.ImageSurface(cairo.FORMAT_A8, w, h)
    ctx = cairo.Context(surf)
    ctx.set_tolerance(tolerance)
    if antialias != cairo.ANTIALIAS_DEFAULT:
        ctx.set_antialias(antialias)
    if even_odd:
        ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
    if scale != 1.0:
        ctx.scale(scale, scale)
    draw_fn(ctx)
    if stroke > 0.0:
        ctx.save()
        if stroke_aspect != 1.0:
            ctx.scale(stroke_aspect, 1.0)
        ctx.set_line_join(cairo.LINE_JOIN_ROUND)
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_line_width(stroke * 2.0)
        ctx.stroke_preserve()
        ctx.restore()
    ctx.fill()
    stride = surf.get_stride()
    return (
        np.frombuffer(surf.get_data(), np.uint8)
        .reshape(h, stride)[:, :w]
        .astype(np.float32)
        / 255.0
    )


def box_downsample(arr: np.ndarray, factor: int = 3) -> np.ndarray:
    """Exact area-average downsampling by an integer factor along height and width."""
    h, w = arr.shape[:2]
    return arr.reshape(h // factor, factor, w // factor, factor, *arr.shape[2:]).mean((1, 3))


def gaussian_blur(arr: np.ndarray, sigma: float, *, truncate: float = 4.0, mode: str = "constant") -> np.ndarray:
    """Separable 2D Gaussian blur (`mode='constant'` or `'symmetric'`) in pure NumPy."""
    if sigma <= 1e-6:
        return arr.astype(np.float32, copy=True)
    radius = max(1, int(truncate * sigma + 0.5))
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    kernel = np.exp(-0.5 * (x / sigma) ** 2)
    kernel /= kernel.sum()
    k = kernel.astype(np.float32)
    a = np.asarray(arr, dtype=np.float32)
    # Convolve along rows (axis=1)
    padded_x = np.pad(a, ((0, 0), (radius, radius)), mode=mode)
    tmp = np.zeros_like(a, dtype=np.float32)
    for idx, weight in enumerate(k):
        tmp += weight * padded_x[:, idx : idx + a.shape[1]]
    # Convolve along columns (axis=0)
    padded_y = np.pad(tmp, ((radius, radius), (0, 0)), mode=mode)
    out = np.zeros_like(a, dtype=np.float32)
    for idx, weight in enumerate(k):
        out += weight * padded_y[idx : idx + a.shape[0], :]
    return out


def fft_convolve_same(arr: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    """Exact 2D linear convolution (`mode='same'`) via pure NumPy real FFT."""
    ah, aw = arr.shape
    kh, kw = kernel.shape
    fh = 1 << (ah + kh - 2).bit_length()
    fw = 1 << (aw + kw - 2).bit_length()
    conv = np.fft.irfft2(
        np.fft.rfft2(arr.astype(np.float64), s=(fh, fw))
        * np.fft.rfft2(kernel.astype(np.float64), s=(fh, fw)),
        s=(fh, fw),
    )
    y0 = (kh - 1) // 2
    x0 = (kw - 1) // 2
    return conv[y0 : y0 + ah, x0 : x0 + aw].astype(np.float32)


def _edt_1d(f: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Exact 1D squared Euclidean distance transform (Felzenszwalb & Huttenlocher) along axis 0.

    Input `f` has shape `(n, m)` of float64 squared distances (`INF` where non-feature).
    Returns `(dist_sq, argmin_idx)` each of shape `(n, m)`.
    """
    n, m = f.shape
    v = np.zeros((n, m), dtype=np.int32)
    z = np.empty((n + 1, m), dtype=np.float64)
    k = np.zeros(m, dtype=np.int32)
    z[0, :] = -np.inf
    z[1, :] = np.inf
    cols = np.arange(m)
    for q in range(1, n):
        fq = f[q]
        while True:
            vk = v[k, cols]
            s = ((fq + q * q) - (f[vk, cols] + vk * vk)) / (2.0 * (q - vk))
            back = (k > 0) & (s <= z[k, cols])
            if not back.any():
                break
            k[back] -= 1
        vk = v[k, cols]
        s = ((fq + q * q) - (f[vk, cols] + vk * vk)) / (2.0 * (q - vk))
        k += 1
        v[k, cols] = q
        z[k, cols] = s
        z[k + 1, cols] = np.inf
    out = np.empty((n, m), dtype=np.float64)
    arg = np.empty((n, m), dtype=np.int32)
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
        arg[q] = vk
    return out, arg


def edt_2d(mask: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Exact 2D Euclidean distance transform (`scipy.ndimage.distance_transform_edt` equivalent).

    Distances are computed from every `True` pixel in `mask` to the nearest `False` pixel.
    Returns `(dist, nearest_y, nearest_x)`.
    """
    m = np.asarray(mask, dtype=bool)
    h, w = m.shape
    inf = float(h * h + w * w + 1)
    f = np.where(m, inf, 0.0)
    # Pass 1: along rows (y axis)
    d1, ay = _edt_1d(f)
    # Pass 2: along columns (x axis)
    d2_t, ax_t = _edt_1d(d1.T)
    dist = np.sqrt(np.maximum(0.0, d2_t.T)).astype(np.float32)
    ax = ax_t.T
    rows = np.arange(h)[:, None]
    nearest_y = ay[rows, ax]
    return dist, nearest_y, ax


def subpixel_sdf(cov: np.ndarray, scale: float = 3.0) -> np.ndarray:
    """Subpixel signed distance field in 1x pixels (`<0` inside fill, `>0` outside)."""
    edge = (cov > 0.001) & (cov < 0.999)
    # A contour exactly on a pixel boundary produces no fractional coverage.
    # Seed both sides of each such crossing. The coverage correction below
    # then places the boundary half a pixel from either centre.
    for axis in (0, 1):
        change = np.abs(np.diff(cov, axis=axis)) == 1
        sides = edge.swapaxes(0, axis)
        sides[:-1] |= change.swapaxes(0, axis)
        sides[1:] |= change.swapaxes(0, axis)
    if not edge.any():
        h, w = cov.shape
        return np.where(cov > 0.5, -float(max(h, w)), float(max(h, w))).astype(np.float32)
    d, iy, ix = edt_2d(~edge)
    return ((np.where(cov > 0.5, -d, d) + 0.5 - cov[iy, ix]) / scale).astype(np.float32)


def smoothstep(t: np.ndarray) -> np.ndarray:
    z = np.clip(t, 0.0, 1.0)
    return z * z * (3.0 - 2.0 * z)


def eval_gradient(coords: np.ndarray, stops: np.ndarray, colors: np.ndarray) -> np.ndarray:
    """Evaluate a 1D RGB gradient ramp at `coords`, returning shape `(len(coords), 1, 3)`."""
    return np.stack(
        [np.interp(coords, stops, colors[:, ch]) for ch in range(3)],
        axis=1,
    ).astype(np.float32)[:, None, :]


def straight_rgba(pm: np.ndarray, fallback_rgb: np.ndarray | None = None) -> Image.Image:
    """Convert premultiplied float32 RGBA `(h, w, 4)` in `[0, 255]` to a straight uint8 PIL Image."""
    a = pm[:, :, 3:4]
    rgb = pm[:, :, :3] * 255.0 / np.maximum(a, 1e-6)
    if fallback_rgb is not None:
        rgb = np.where(a > 0.5, rgb, fallback_rgb)
    else:
        rgb = np.where(a > 0.5, rgb, 0.0)
    out = np.concatenate((rgb, a), axis=2)
    return Image.fromarray(np.clip(np.rint(out), 0, 255).astype(np.uint8), "RGBA")


def bilinear_upscale(field: np.ndarray, scale: int = 3) -> np.ndarray:
    """Bilinearly upscale a float32 2D field by an integer scale factor."""
    h, w = field.shape
    return np.asarray(
        Image.fromarray(field.astype(np.float32)).resize(
            (w * scale, h * scale), Image.Resampling.BILINEAR
        ),
        dtype=np.float32,
    )


def shift_bilinear(arr: np.ndarray, dy: float, dx: float) -> np.ndarray:
    """Shift a 2D float32 array by `(dy, dx)` with bilinear interpolation and nearest border clamp."""
    h, w = arr.shape
    y = np.clip(np.arange(h, dtype=np.float32) - dy, 0.0, h - 1.0)
    x = np.clip(np.arange(w, dtype=np.float32) - dx, 0.0, w - 1.0)
    y0 = np.floor(y).astype(np.int32)
    x0 = np.floor(x).astype(np.int32)
    y1 = np.minimum(y0 + 1, h - 1)
    x1 = np.minimum(x0 + 1, w - 1)
    wy = (y - y0)[:, None]
    wx = (x - x0)[None, :]
    return (
        arr[y0[:, None], x0[None, :]] * (1.0 - wy) * (1.0 - wx)
        + arr[y0[:, None], x1[None, :]] * (1.0 - wy) * wx
        + arr[y1[:, None], x0[None, :]] * wy * (1.0 - wx)
        + arr[y1[:, None], x1[None, :]] * wy * wx
    ).astype(np.float32)


def round_coord(v: float) -> float:
    """Round floating-point outline coordinates cleanly for compact deterministic JSON."""
    r = round(float(v), 4)
    return 0.0 if r == 0.0 else r
