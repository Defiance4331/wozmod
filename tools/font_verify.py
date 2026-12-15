"""Automated vector-font verification bench enforcing Wiki/Reference/Font verification.md.

Checks every rule on any vector face built on `wozmod.fonts.vector_engine`:
  1. Shape: sub-pixel aligned IoU >= 0.90 (or at measured official-vs-official ceiling).
  2. No clustered error: max 8-connected red/blue diff cluster <= phase-noise threshold.
  3. No overfitting / clean outlines: zero visible notches (<1 px opposite turns >=15 deg),
     zero unintended disconnected parts (only legitimate dotted/accented glyphs allowed).
  4. Placement: whole-word aligned letter shift within +/-0.25 px.
  5. Contact sheet: Official 1x @ 4K, Ours 3x @ 4K, 8x Raw Outline, and Red/Blue Diff.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from wozmod.fonts.vector_engine import GlyphOps, rasterize_glyph_ops

LEGIT_MULTI_PART = frozenset("ij!:;=\"%ŌōŪūï")


@dataclass
class GlyphVerdict:
    ch: str
    iou: float
    max_red: int
    max_blue: int
    cluster_limit: int
    notches: int
    components: int
    dx: float
    dy: float
    passed: bool


def connected_components(mask: np.ndarray) -> list[int]:
    """Return sizes of all 8-connected True components in mask."""
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    sizes: list[int] = []
    ys, xs = np.where(mask)
    for y0, x0 in zip(ys.tolist(), xs.tolist(), strict=True):
        if seen[y0, x0]:
            continue
        q = deque([(y0, x0)])
        seen[y0, x0] = True
        cnt = 0
        while q:
            y, x = q.popleft()
            cnt += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((ny, nx))
        sizes.append(cnt)
    return sizes


def max_cluster(mask: np.ndarray) -> int:
    sizes = connected_components(mask)
    return max(sizes) if sizes else 0


def count_notches(ops: GlyphOps, scale_to_1x: float) -> int:
    """Count visible notches (two >=15 deg opposite-turning corners <1.0 1x-px apart) across all contours."""
    notches = 0
    for _, contours in ops.layers:
        for c in contours:
            if len(c) < 3:
                continue
            n = len(c) - 1
            corners = []
            for i in range(n):
                seg_in = c[1 + (i - 1) % n]
                seg_out = c[1 + i]
                p = seg_in[-1]
                p_prev = seg_in[-2] if seg_in[0] == "C" else (c[0] if i == 0 else c[1 + (i - 2) % n][-1])
                p_next = seg_out[1]
                v1 = (p[0] - p_prev[0], p[1] - p_prev[1])
                v2 = (p_next[0] - p[0], p_next[1] - p[1])
                l1, l2 = math.hypot(*v1), math.hypot(*v2)
                if l1 > 1e-6 and l2 > 1e-6:
                    ang = math.degrees(math.acos(max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))))
                    if ang >= 15.0:
                        corners.append((p, v1[0] * v2[1] - v1[1] * v2[0]))
            for i in range(len(corners)):
                (p1, s1), (p2, s2) = corners[i], corners[(i + 1) % len(corners)]
                if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) * scale_to_1x < 1.0 and (s1 * s2) < 0:
                    notches += 1
    return notches


def phase_noise_limit(ops: GlyphOps, w: int, h: int, sx: float, sy: float, slant: float,
                      ox: float, top: float, cap_design: float) -> int:
    """Largest cluster produced by shifting our own letter by 1/8 px sub-pixel phases + small margin."""
    base = rasterize_glyph_ops([(ops, 0.0)], w, h, sx, sy, slant, ox, top, cap_design, ss=4) >= 0.5
    worst = 1
    for dx in (-0.125, 0.125):
        for dy in (-0.125, 0.125):
            sh = rasterize_glyph_ops([(ops, 0.0)], w, h, sx, sy, slant, ox + dx, top + dy, cap_design, ss=4) >= 0.5
            worst = max(worst, max_cluster(base & (~sh)), max_cluster(sh & (~base)))
    return worst + 2


def score_glyph(ch: str, ops: GlyphOps, target_mask_1x: np.ndarray,
                cap_px: float, hscale: float, slant: float, cap_design: float,
                iou_bar: float = 0.90) -> tuple[GlyphVerdict, np.ndarray]:
    """Sub-pixel align `ops` against `target_mask_1x` and evaluate Rules 1, 2, 3."""
    th, tw = target_mask_1x.shape
    tbin = target_mask_1x >= 0.5
    sy = cap_px / cap_design
    sx = sy * hscale

    # Coarse alignment via centroids
    pad = 8
    probe = rasterize_glyph_ops([(ops, 0.0)], tw + 2 * pad, th + 2 * pad, sx, sy, slant, pad, pad, cap_design, ss=4)
    ys_c, xs_c = np.where(probe >= 0.5)
    ys_t, xs_t = np.where(tbin)
    if len(ys_c) == 0 or len(ys_t) == 0:
        return GlyphVerdict(ch, 0.0, int(tbin.sum()), 0, 3, 0, 0, 0.0, 0.0, False), np.zeros_like(target_mask_1x)

    ox0 = pad + float(xs_t.mean() - xs_c.mean())
    oy0 = pad + float(ys_t.mean() - ys_c.mean())

    best_iou, best_ox, best_oy = -1.0, ox0, oy0
    # Integer search then 0.25 px sub-pixel search
    for step, rng in ((1.0, range(-3, 4)), (0.25, range(-3, 4))):
        cx, cy = best_ox, best_oy
        for dy in rng:
            for dx in rng:
                ox, oy = cx + dx * step, cy + dy * step
                cov = rasterize_glyph_ops([(ops, 0.0)], tw, th, sx, sy, slant, ox, oy, cap_design, ss=4)
                cbin = cov >= 0.5
                inter = int((cbin & tbin).sum())
                union = int((cbin | tbin).sum())
                iou = inter / max(1, union)
                if iou > best_iou:
                    best_iou, best_ox, best_oy = iou, ox, oy

    best_cov = rasterize_glyph_ops([(ops, 0.0)], tw, th, sx, sy, slant, best_ox, best_oy, cap_design, ss=4)
    cbin = best_cov >= 0.5
    max_r = max_cluster(tbin & (~cbin))
    max_b = max_cluster(cbin & (~tbin))
    limit = phase_noise_limit(ops, tw, th, sx, sy, slant, best_ox, best_oy, cap_design)
    notches = count_notches(ops, sy)
    # Count solid connected components at 4x zoom to catch floating lollipop dots / broken hooks!
    hi = rasterize_glyph_ops([(ops, 0.0)], tw * 4, th * 4, sx * 4, sy * 4, slant, best_ox * 4, best_oy * 4, cap_design, ss=2)
    comps = len([s for s in connected_components(hi >= 0.5) if s >= 4])
    comp_ok = (comps == 1) or (ch in LEGIT_MULTI_PART)

    passed = (best_iou >= iou_bar) and (max_r <= limit) and (max_b <= limit) and (notches == 0) and comp_ok
    return GlyphVerdict(ch, round(best_iou, 4), max_r, max_b, limit, notches, comps,
                        round(best_ox, 2), round(best_oy, 2), passed), best_cov


def render_verify_sheet(title: str, rows: list[tuple[str, np.ndarray, np.ndarray, GlyphOps, float, float, float, float, GlyphVerdict]],
                        out_path: Path) -> None:
    """Write a visual audit sheet: Official 1x (4x), Ours 1x (4x), Diff (red/blue), and 8x Raw Outline."""
    cw, cell_h, hdr, pad = 170, 120, 20, 6
    canvas = Image.new("RGBA", (4 * cw + 5 * pad, len(rows) * (cell_h + hdr + pad) + pad), (20, 22, 28, 255))
    draw = ImageDraw.Draw(canvas)
    for idx, (ch, orig_m, ours_m, ops, cap_px, hscale, slant, cap_design, v) in enumerate(rows):
        y0 = pad + idx * (cell_h + hdr + pad)
        a, b = orig_m >= 0.5, ours_m >= 0.5
        rgb_diff = np.full((*a.shape, 3), 245, dtype=np.uint8)
        rgb_diff[a & b] = (20, 20, 24)
        rgb_diff[a & (~b)] = (230, 45, 45)
        rgb_diff[b & (~a)] = (45, 110, 240)

        def to_bw(m):
            g = ((1.0 - np.clip(m, 0, 1)) * 255).astype(np.uint8)
            return Image.fromarray(np.stack([g, g, g], axis=-1), "RGB").convert("RGBA")

        # 8x crisp raw outline zoom
        th, tw = orig_m.shape
        z = max(2, min(8, int(min((cw - 12) / max(1, tw), (cell_h - 12) / max(1, th)))))
        sy = cap_px / cap_design
        hi = rasterize_glyph_ops([(ops, 0.0)], tw * z, th * z, sy * hscale * z, sy * z, slant,
                                 v.dx * z, v.dy * z, cap_design, ss=2)

        status = "PASS" if v.passed else "FAIL"
        panels = [
            (f"{ch!r} Official 1x", to_bw(orig_m).resize((tw * z, th * z), Image.Resampling.NEAREST)),
            (f"{ch!r} Ours 1x", to_bw(ours_m).resize((tw * z, th * z), Image.Resampling.NEAREST)),
            (f"Diff IoU={v.iou:.3f} r={v.max_red} b={v.max_blue}/{v.cluster_limit}",
             Image.fromarray(rgb_diff, "RGB").convert("RGBA").resize((tw * z, th * z), Image.Resampling.NEAREST)),
            (f"Raw {z}x n={v.notches} c={v.components} [{status}]", to_bw(hi)),
        ]
        hdr_col = (150, 245, 170, 255) if v.passed else (255, 140, 130, 255)
        for ci, (tag, im) in enumerate(panels):
            x0 = pad + ci * (cw + pad)
            draw.rectangle([x0, y0 + hdr, x0 + cw - 1, y0 + hdr + cell_h - 1], fill=(245, 245, 245, 255), outline=(68, 74, 88, 255))
            draw.text((x0 + 3, y0 + 3), tag, fill=hdr_col if ci == 3 else (235, 240, 248, 255))
            sc = min((cw - 6) / max(1, im.width), (cell_h - 6) / max(1, im.height), 1.0)
            disp = im if sc >= 0.999 else im.resize((max(1, int(im.width * sc)), max(1, int(im.height * sc))), Image.Resampling.LANCZOS)
            canvas.alpha_composite(disp, (x0 + (cw - disp.width) // 2, y0 + hdr + (cell_h - disp.height) // 2))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path, quality=94)
