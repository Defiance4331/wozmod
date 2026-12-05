"""Headerraster rendering support."""
import argparse
import math
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import headervec as V
from .menu_effects import Label, canvas, coverage, gradient, ink_layout, outline_table, rgba_image
from .word_key import word_key

FILL = ((0.00, (255.3, 254.0, 235.2)), (0.10, (250.1, 246.0, 220.5)), (0.19, (247.1, 242.2, 212.8)),
        (0.30, (242.8, 236.4, 201.0)), (0.41, (238.9, 230.3, 188.4)), (0.51, (233.5, 221.5, 175.4)),
        (0.61, (231.0, 216.0, 162.1)), (0.70, (225.7, 210.2, 150.7)), (0.79, (221.2, 203.5, 139.8)),
        (0.89, (217.4, 200.3, 130.6)), (1.00, (213.3, 192.0, 116.3)))
EDGE_RGB = (2, 0, 33)
EDGE = 2.925
EDGE_Y = 3.025


@lru_cache(maxsize=2)
def glyphs(text=None):


    if text is not None and word_key(text) not in V.ROW_PARAMS:
        return glyphs()
    params = V.ROW_PARAMS.get(word_key(text), {}) if text is not None else {}
    return outline_table(V, lambda ch: V.layer(ch, params.get(ch)),
                         upright=lambda ch: V.layer(ch, params.get(ch), slant=0.0))


def layout(text, ref=None):


    return ink_layout(text, V, glyphs(text), V.SETS.get(f"{word_key(text)}@{ref}", V.SETS.get(word_key(text))))


def render(text, scale=1.0, hscale=1.0, ref=None):
    g = glyphs(text)
    placed, advance = layout(text, ref)
    s, sx = scale, scale * hscale
    px, py = (math.ceil(e * s) + 2 for e in (EDGE, EDGE_Y))
    w, h, baseline, ox, ink, draw, _ = canvas(placed, g, V.CAP, s, hscale=hscale, pad_x=px, pad_y=py)
    F = coverage(draw, w, h)
    O = np.maximum(coverage(draw, w, h, EDGE * s, EDGE_Y * s), F)
    depth = ((np.arange(h) + 0.5) - (baseline - V.CAP * s)) / s / V.CAP
    fill = gradient(depth, FILL)
    pre = F[..., None] * fill[:, None, :] + (O - F)[..., None] * np.array(EDGE_RGB, float)
    return Label(rgba_image(pre, O), baseline, ink, ox, advance * sx)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("text")
    parser.add_argument("output", type=Path)
    parser.add_argument("--scale", type=float, default=1.0, help="device px per official 1x texel")
    parser.add_argument("--hscale", type=float, default=1.0, help="horizontal condensing, for A/B only")
    parser.add_argument("--ref", help="official sheet, e.g. 1.13 or 17.34")
    args = parser.parse_args()
    label = render(args.text, args.scale, args.hscale, args.ref)
    label.emit(args.output)
