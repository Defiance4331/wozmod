"""Labelraster rendering support."""
import argparse
import math
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import labelvec as V
from .menu_effects import Label, blur, canvas, coverage, ink_layout, outline_table, pen_layout, rgba_image
from .word_key import word_key

FILL_A = 0.908100490

FILL_GREY = [26.70312, 26.70312, 28.75937, 35.95625, 45.20938, 55.49062, 65.77187, 68.85625, 79.1375,
             80.16562, 75.025, 71.94062, 61.65937, 55.49062, 46.2375, 38.0125, 34.92813, 30.81562]
HALO_R, HALO_SIGMA, HALO_K, HALO_GREY = 0.84, 1.28, 0.82, 249


@lru_cache(maxsize=1)
def glyphs():

    return outline_table(V, V.layer)


def layout(text):
    g, key = glyphs(), word_key(text)
    lefts = V.SETS.get(key)
    if lefts is not None:
        return ink_layout(text, V, g, lefts)
    return pen_layout(text, V, g, *V.ROWS.get(key, (0.0, V.SPACE)))


def render(text, scale=1.0):
    g = glyphs()
    placed, advance = layout(text)
    s = scale
    pad = math.ceil((HALO_R + 3 * HALO_SIGMA) * s) + 1
    w, h, baseline, ox, ink, draw, _ = canvas(placed, g, V.CAP, s, pad_x=pad, pad_y=pad, asc=17.5, desc=0.3)
    F = coverage(draw, w, h)
    H = np.clip(HALO_K * blur(coverage(draw, w, h, HALO_R * s), HALO_SIGMA * s), 0, 1)
    depth = ((np.arange(h) + 0.5) - (baseline - V.CAP * s)) / s
    grey = np.interp(depth, np.arange(len(FILL_GREY)) + 0.1, FILL_GREY)[:, None]
    alpha = FILL_A * F + (1 - F) * H
    pre = (FILL_A * F * grey + (1 - F) * H * HALO_GREY)[..., None].repeat(3, axis=-1)
    return Label(rgba_image(pre, alpha), baseline, ink, ox, advance * s)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("text")
    parser.add_argument("output", type=Path)
    parser.add_argument("--scale", type=float, default=1.0, help="device px per official 1x texel")
    args = parser.parse_args()
    label = render(args.text, args.scale)
    label.emit(args.output)
