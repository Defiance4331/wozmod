"""Tests for the pure-Python CSG + Exact 2D SDF vector engine and its faces (`actionvec`, `serifvec`)."""
from __future__ import annotations


def test_csg_union_subtraction_and_smart_contour_bow_orientation(run_font_python):
    """Bug: broken winding rule or swapped normal sign in `smart_contour` leaves holes filled,
    creates internal stroke seams, or bows outward curves inward."""
    res = run_font_python("""
import json
from wozmod.fonts import vector_engine as ve

outer = ve.smart_contour([(100, 100), (500, 100), (500, 500), (100, 500)])
hole = ve.smart_contour([(220, 220), (380, 220), (380, 380), (220, 380)])
ops = ve.GlyphOps((("+", (outer,)), ("-", (hole,))), 600.0)
cov = ve.rasterize_glyph_ops([(ops, 0.0)], 64, 64, 0.1, 0.1, 0.0, 2.0, 2.0, 600.0, ss=4)

straight = ve.smart_contour([(100, 100), (500, 100), (500, 500), (100, 500)])
bow_out = ve.smart_contour([(100, 100, 40.0), (500, 100, 40.0), (500, 500, 40.0), (100, 500, 40.0)])
bow_in = ve.smart_contour([(100, 100, -40.0), (500, 100, -40.0), (500, 500, -40.0), (100, 500, -40.0)])
area = lambda c: float(ve.rasterize_glyph_ops([(ve.GlyphOps((("+", (c,)),), 600.0), 0.0)],
                                              64, 64, 0.1, 0.1, 0.0, 2.0, 2.0, 600.0, ss=2).sum())
print(json.dumps({
    "center": float(cov[32, 32]),
    "ring": float(cov[32, 16]),
    "areas": [area(bow_in), area(straight), area(bow_out)],
}))
""")
    assert res["center"] < 0.01
    assert res["ring"] > 0.99
    assert res["areas"][0] < res["areas"][1] < res["areas"][2]


def test_exact_2d_edt_and_sdf_accuracy_on_disc(run_font_python):
    """Bug: swapped x/y transpose or broken parabola hull in `edt_2d` produces warped/anisotropic
    outlines or miter spikes instead of exact Euclidean distances."""
    res = run_font_python("""
import json, numpy as np
from wozmod.fonts import vector_engine as ve

h, w = 80, 96
yy, xx = np.mgrid[0:h, 0:w]
cx, cy, r = 47.5, 39.5, 18.0
dist_true = np.hypot(xx - cx, yy - cy) - r
cov = np.clip(0.5 - dist_true, 0.0, 1.0)
sdf = ve.sdf_from_coverage(cov)
band = (np.abs(dist_true) <= 12.0) & (np.abs(dist_true) >= 1.5)
print(json.dumps({
    "max_err": float(np.max(np.abs(sdf[band] - dist_true[band]))),
    "center": float(sdf[int(cy), int(cx)]),
    "outer": float(sdf[int(cy), int(cx + r + 8)]),
}))
""")
    assert res["max_err"] < 0.65, f"2D SDF drifted from Euclidean distance by {res['max_err']:.3f} px"
    assert res["center"] < -16.5
    assert abs(res["outer"] - 7.5) < 0.25


def test_vector_space_max_width_condensing_keeps_cap_height_and_fits_box(run_font_python):
    """Bug: `max_width_px` either fails to condense horizontally or scales cap height down too,
    leaving long stage titles clipped or visibly shorter than sibling titles."""
    res = run_font_python("""
import json
from wozmod.fonts import serifvec

short = serifvec.render("Chapter 1", scale=1.0, style="card")
long_unfit = serifvec.render("Chapter 7-X Struggle for Nan Zhong", scale=1.0, style="card")
target_w = 320.0
long_fit = serifvec.render("Chapter 7-X Struggle for Nan Zhong", scale=1.0, style="card", max_width=target_w)
print(json.dumps({
    "cap_h": short.ink[3] - short.ink[1],
    "unfit_w": long_unfit.ink[2] - long_unfit.ink[0],
    "fit_w": long_fit.ink[2] - long_fit.ink[0],
    "fit_h": long_fit.ink[3] - long_fit.ink[1],
}))
""")
    assert res["unfit_w"] > 320.0
    assert res["fit_w"] <= 332.0
    assert abs(res["fit_h"] - res["cap_h"]) <= 14


def test_actionvec_and_serifvec_glyph_topology_has_zero_detached_blobs(run_font_python):
    """Bug: a detached decorative dot, self-crossing spine, or broken joint splits a single-part
    letter into multiple disconnected islands at high zoom."""
    bad = run_font_python("""
import json, numpy as np
from wozmod.fonts import actionvec, serifvec, vector_engine as ve

def count_components(mask):
    h, w = mask.shape
    vis = np.zeros_like(mask, dtype=bool)
    n = 0
    for y in range(h):
        for x in range(w):
            if mask[y, x] and not vis[y, x]:
                n += 1
                st = [(y, x)]
                vis[y, x] = True
                while st:
                    cy, cx = st.pop()
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            ny, nx = cy + dy, cx + dx
                            if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not vis[ny, nx]:
                                vis[ny, nx] = True
                                st.append((ny, nx))
    return n

bad = []
for ch in "ABCDEGIKLNOPQRTUVWY":
    ops = actionvec.build_glyph(ch)
    cov = ve.rasterize_glyph_ops([(ops, 0.0)], 96, 96, 0.08, 0.08, 0.132, 18.0, 14.0, actionvec.CAP, ss=2)
    c = count_components(cov >= 0.5)
    if c != 1:
        bad.append(["actionvec", ch, c])

multi = set("ij!:\\u014c\\u014d\\u016b")
for bold in (True, False):
    for ch in "-.'!:0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz\\u014c\\u014d\\u016b":
        ops = serifvec.build_glyph(ch, bold=bold)
        cov = ve.rasterize_glyph_ops([(ops, 0.0)], 96, 96, 0.06, 0.06, 0.0, 18.0, 18.0, serifvec.CAP, ss=2)
        c = count_components(cov >= 0.5)
        expected = 2 if ch in multi else 1
        if c != expected:
            bad.append([f"serifvec(bold={bold})", ch, f"got {c} expected {expected}"])
print(json.dumps(bad))
""")
    assert not bad, f"Broken glyph topology: {bad}"


def test_serif_s_spine_has_solid_unpinched_waist_in_regular_and_bold(run_font_python):
    """Bug: swapped outer/inner spine control points on an inflection curve cross in a bowtie,
    pinching the middle of S/s to zero width."""
    widths = run_font_python("""
import json, numpy as np
from wozmod.fonts import serifvec, vector_engine as ve

out = {}
for ch in ("S", "s"):
    for bold in (False, True):
        ops = serifvec.build_glyph(ch, bold=bold)
        cov = ve.rasterize_glyph_ops([(ops, 0.0)], 96, 96, 0.10, 0.10, 0.0, 18.0, 14.0, serifvec.CAP, ss=2)
        mask = cov >= 0.5
        ys = np.where(mask.any(axis=1))[0]
        y_lo, y_hi = int(ys[0] + 0.25 * (ys[-1] - ys[0])), int(ys[0] + 0.75 * (ys[-1] - ys[0]))
        min_row_px = min(int(mask[y].sum()) for y in range(y_lo, y_hi + 1))
        out[f"{ch}_{bold}"] = min_row_px
print(json.dumps(out))
""")
    for key, min_px in widths.items():
        assert min_px >= 4, f"Pinched/self-crossing waist on {key}: min row ink = {min_px} px"
