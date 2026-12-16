"""Layout assertions over one runtime `screen` JSON and its capture PNG.

Pure functions: no game, no harness. Text and quads are in 1280x720 layout
pixels; the capture's centred 16:9 area (`layout_area`) is `scale = width / 1280`
times larger (1.5 at 1920x1080, 2560 px wide in a 3440x1440 capture).
A text entry has no height, so its rect is one glyph row (`TEXT_H`) plus
`LINE_PITCH` per extra line, measured on the real captures. Its `width` is the
width before the runtime squishes it into a lane, so the rect-based checks take
the capture and shrink the rect to the ink actually drawn (`drawn_texts`).

Every check returns a `Check` with the measured numbers. A selector that
matches nothing fails the check (a vacuous pass on the wrong screen hides a
bug); pass `allow_empty=True` to accept it.

`run_spec` drives a spec (see `data/checks/`) through a driver with the
methods `route`, `wait`, `screen`, `capture` and returns result rows.
"""

from __future__ import annotations

import fnmatch
import inspect
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from wozmod.runtime import layout, text_boxes, text_lanes
from wozmod.runtime.english_runtime import DLL_BASE
from wozmod.runtime.latin_font import width as _table_width
from wozmod.runtime.runtime_edits import SAFE_LEFT, SAFE_RIGHT

LAYOUT_W, LAYOUT_H = 1280, 720
TEXT_H = 28  # one glyph row, layout px
LINE_PITCH = 36  # baseline step of a wrapped line, layout px
CJK = re.compile(r"[\u3000-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef]")


@dataclass
class Check:
    ok: bool
    numbers: dict[str, Any] = field(default_factory=dict)


@dataclass
class Row:
    screen: str
    assertion: str
    ok: bool
    numbers: dict[str, Any]
    capture: str | None


# ---- selectors -------------------------------------------------------------

def select_texts(screen: dict, caller: str | None = None, match: str | None = None,
                 x: int | None = None, y: int | None = None) -> list[dict]:
    """Texts by draw caller, regex and/or draw position. Rows repeated by a second caller
    (same x, y, text) count once, keeping the first."""
    seen, out = set(), []
    for t in screen.get("texts", []):
        if caller and t["caller"].lower() != caller.lower():
            continue
        if (x is not None and t["x"] != x) or (y is not None and t["y"] != y):
            continue
        if match and not re.search(match, t["text"]):
            continue
        key = (t["x"], t["y"], t["text"])
        if key not in seen:
            seen.add(key)
            out.append(t)
    return out


def select_quads(screen: dict, key: str) -> list[dict]:
    """Texture quads by `key.member`; fnmatch wildcards allowed (`4064.*`). Identical quads count once."""
    seen, out = set(), []
    for q in screen.get("textures", []):
        k = (q["texture"], q["x"], q["y"], q["width"], q["height"])
        if k not in seen and fnmatch.fnmatchcase(q["texture"], key):
            seen.add(k)
            out.append(q)
    return out


def _texts(screen: dict, sel: dict | None) -> list[dict]:
    """`on_plate` ("|" between callers) keeps the texts drawn on a plate whose pieces are plain boxes by one of
    those callers: a text starting right of a piece with its top inside the piece, as the in-battle banner draws
    its name. Overhead name tags that drift across the banner's row start left of the piece or above or below it."""
    sel = sel or {}
    found = select_texts(screen, sel.get("caller"), sel.get("match"), sel.get("x"), sel.get("y"))
    if sel.get("on_plate"):
        pieces = [b for b in screen.get("boxes", []) if b["caller"] in sel["on_plate"].split("|")]
        found = [t for t in found if any(b["y"] <= t["y"] < b["y"] + b["height"] and t["x"] >= b["x"] + b["width"]
                                         for b in pieces)]
    return found


def text_rect(t: dict) -> tuple[int, int, int, int]:
    lines = t["text"].count("\n") + 1
    return t["x"], t["y"], t["x"] + t["width"], t["y"] + TEXT_H + (lines - 1) * LINE_PITCH


def _quad_rect(q: dict) -> tuple[int, int, int, int]:
    return q["x"], q["y"], q["x"] + q["width"], q["y"] + q["height"]


def _inter(a, b) -> tuple[int, int, int, int] | None:
    r = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return r if r[0] < r[2] and r[1] < r[3] else None


def _empty(what: str, allow_empty: bool) -> Check:
    return Check(allow_empty, {"matched": 0, "selector": what})


# ---- image helpers ---------------------------------------------------------

def _scale(img: Image.Image) -> float:
    return img.width / LAYOUT_W


def layout_area(img: Image.Image) -> Image.Image:
    """The capture's centred 16:9 area, where the runtime puts the layout on a wider or taller screen (bars or edge
    HUD outside it); a 16:9 capture comes back whole."""
    w, h = img.size
    aw, ah = (h * 16 // 9, h) if w * 9 >= h * 16 else (w, w * 9 // 16)
    x, y = (w - aw) // 2, (h - ah) // 2
    return img if (aw, ah) == (w, h) else img.crop((x, y, x + aw, y + ah))


def _cap(rect, s: float, img: Image.Image) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = (round(v * s) for v in rect)
    return max(x0, 0), max(y0, 0), min(x1, img.width), min(y1, img.height)


class _Gray:
    """Luminance of a capture, indexed in capture px."""

    def __init__(self, img: Image.Image):
        self.w, self.h = img.size
        self.b = img.convert("L").tobytes()

    def at(self, x: int, y: int) -> int:
        return self.b[y * self.w + x]

    def box(self, x0: int, y0: int, x1: int, y1: int) -> list[list[int]]:
        return [list(self.b[y * self.w + x0:y * self.w + x1]) for y in range(y0, y1)]


def drawn_texts(texts: list[dict], img: Image.Image | None, delta: int = 60, gap: int = 18) -> list[dict]:
    """Copies of `texts` whose `width` is the ink drawn, never more than the reported width.
    The screen JSON measures a text before the runtime squishes it into its lane, so a squished
    name still reports its full width. Ink: capture pixels more than `delta` from the rect's median
    luminance; it ends at the first blank run of `gap` capture px (wider than a space). Without a
    capture, or with no ink found, the reported width stands.
    Shortcut: a busy background or a neighbour closer than `gap` keeps the reported width (a
    conservative false overlap); upgrade to the runtime reporting the squished width."""
    if img is None:
        return texts
    g, s, out = _Gray(img), _scale(img), []
    for t in texts:
        x0, y0, x1, y1 = _cap(text_rect(t), s, img)
        box = g.box(x0, y0, x1, y1) if x1 > x0 and y1 > y0 else []
        px = sorted(v for row in box for v in row)
        med, last, blank = (px[len(px) // 2] if px else 0), None, 0
        for i in range(x1 - x0):
            if any(abs(row[i] - med) > delta for row in box):
                last, blank = i, 0
            else:
                blank += 1
                if last is not None and blank >= gap:
                    break
        width = t["width"] if last is None else min(t["width"], round((x0 + last + 1) / s) - t["x"])
        out.append({**t, "width": width, "reported_width": t["width"]})
    return out


# ---- assertions ------------------------------------------------------------

def text_clear_of_quad(screen: dict, text: dict | None, quad: str, allow_empty: bool = False, *,
                       img: Image.Image | None = None) -> Check:
    """No selected text rect intersects a quad (weapon thumbnail over a name,
    RECORD TIME plate over the army line). With `img`, a text counts as wide as its drawn ink."""
    ts, qs = drawn_texts(_texts(screen, text), img), select_quads(screen, quad)
    if not ts or not qs:
        return _empty(f"texts={len(ts)} quads={len(qs)}", allow_empty)
    hits = [
        {"text_at": (t["x"], t["y"]), "quad": q["texture"], "overlap": r, "overlap_w": r[2] - r[0], "overlap_h": r[3] - r[1]}
        for t in ts for q in qs if (r := _inter(text_rect(t), _quad_rect(q)))
    ]
    return Check(not hits, {"texts": len(ts), "quads": len(qs), "hits": hits})


def text_clear_of_text(screen: dict, text: dict | None, other: dict | None = None, allow_empty: bool = False, *,
                       img: Image.Image | None = None) -> Check:
    """Rects of two text selections do not intersect (CONDITIONS over RULES).
    `other` defaults to `text`, so each pair inside one selection is checked.
    With `img`, a text counts as wide as its drawn ink."""
    a = drawn_texts(_texts(screen, text), img)
    b = a if other is None else drawn_texts(_texts(screen, other), img)
    if not a or not b:
        return _empty(f"a={len(a)} b={len(b)}", allow_empty)
    hits = []
    for i, t in enumerate(a):
        for j, u in enumerate(b):
            if other is None and j <= i:
                continue
            if t is u:
                continue
            if r := _inter(text_rect(t), text_rect(u)):
                hits.append({"a_at": (t["x"], t["y"]), "b_at": (u["x"], u["y"]), "overlap_h": r[3] - r[1], "overlap_w": r[2] - r[0]})
    return Check(not hits, {"a": len(a), "b": len(b), "hits": hits})


def line_count(screen: dict, text: dict | None = None, *, max: int, min: int = 1, allow_empty: bool = False) -> Check:
    """Each selected text has between `min` and `max` lines (newlines + 1)."""
    ts = _texts(screen, text)
    if not ts:
        return _empty("texts=0", allow_empty)
    counts = [t["text"].count("\n") + 1 for t in ts]
    return Check(all(min <= c <= max for c in counts), {"lines": counts, "min": min, "max": max})


def text_within_edge(screen: dict, text: dict | None, edge: int = LAYOUT_W, allow_empty: bool = False, *,
                     img: Image.Image | None = None, ink: bool = True) -> Check:
    """Text ends at or before `edge` (narration drawn as one long line; a lane's right end).
    With `img`, a text ends where its drawn ink ends; `ink=False` keeps the reported width, for a text
    the game reveals letter by letter (the capture then shows only the start of it)."""
    ts = drawn_texts(_texts(screen, text), img if ink else None)
    if not ts:
        return _empty("texts=0", allow_empty)
    ends = [t["x"] + t["width"] for t in ts]
    return Check(max(ends) <= edge, {"right_ends": ends, "edge": edge, "worst_over": max(0, max(ends) - edge),
                                     "reported_ends": [t["x"] + t.get("reported_width", t["width"]) for t in ts]})


def text_within_safe_area(screen: dict, text: dict | None, allow_empty: bool = False, *,
                          img: Image.Image | None = None, ink: bool = True) -> Check:
    """Each selected text starts and ends inside the safe area's x range (docs/design-language.md, Text lanes): a
    notice or caption centred on the screen, or a column near its edge. With `img`, a text spans its drawn ink."""
    ts = drawn_texts(_texts(screen, text), img if ink else None)
    if not ts:
        return _empty("texts=0", allow_empty)
    outside = [{"text_at": (t["x"], t["y"]), "right_end": t["x"] + t["width"]} for t in ts
               if t["x"] < SAFE_LEFT or t["x"] + t["width"] > SAFE_RIGHT]
    return Check(not outside, {"texts": len(ts), "safe": (SAFE_LEFT, SAFE_RIGHT), "outside": outside})


def text_within_box(screen: dict, text: dict | None, box: str, allow_empty: bool = False, *,
                    img: Image.Image | None = None, ink: bool = True) -> Check:
    """Each selected text starts and ends inside a box drawn by caller `box` whose height holds its y: a list's
    names inside the panel that text mode draws, wherever that panel is. With `img`, a text ends where its ink ends."""
    ts = drawn_texts(_texts(screen, text), img if ink else None)
    bs = [b for b in screen.get("boxes", []) if b["caller"].lower() == box.lower()]
    if not ts or not bs:
        return _empty(f"texts={len(ts)} boxes={len(bs)}", allow_empty)
    outside = []
    for t in ts:
        rows = [b for b in bs if b["y"] <= t["y"] < b["y"] + b["height"]]
        if not any(b["x"] <= t["x"] and t["x"] + t["width"] <= b["x"] + b["width"] for b in rows):
            outside.append({"text_at": (t["x"], t["y"]), "right_end": t["x"] + t["width"],
                            "boxes": [(b["x"], b["x"] + b["width"]) for b in rows]})
    return Check(not outside, {"texts": len(ts), "boxes": [(b["x"], b["y"], b["width"], b["height"]) for b in bs],
                               "outside": outside})


def quad_within_box(screen: dict, quad: str, box: str, caller: str | None = None, allow_empty: bool = False) -> Check:
    """Each quad of texture `quad` (drawn by `caller`, when given) starts and ends inside a box drawn by caller `box`
    whose height holds the quad's top: the weapon row's pips inside the list frame that holds the row. The names
    can sit inside a frame while the pips, 416 px from the row's left edge, hang outside it."""
    qs = [q for q in select_quads(screen, quad) if caller is None or q["caller"].lower() == caller.lower()]
    bs = [b for b in screen.get("boxes", []) if b["caller"].lower() == box.lower()]
    if not qs or not bs:
        return _empty(f"quads={len(qs)} boxes={len(bs)}", allow_empty)
    outside = []
    for q in qs:
        rows = [b for b in bs if b["y"] <= q["y"] < b["y"] + b["height"]]
        if not any(b["x"] <= q["x"] and q["x"] + q["width"] <= b["x"] + b["width"] for b in rows):
            outside.append({"quad_at": (q["x"], q["y"]), "right_end": q["x"] + q["width"],
                            "boxes": [(b["x"], b["x"] + b["width"]) for b in rows]})
    return Check(not outside, {"quads": len(qs), "boxes": [(b["x"], b["y"], b["width"], b["height"]) for b in bs],
                               "outside": outside})


# docs/design-language.md, section 4: a list's names start this far inside their plates.
TEXT_INSET = 10


def text_inset(screen: dict, text: dict | None = None, box: str = "", inset: int = TEXT_INSET, plate_x: int = 0,
               tol: float = 0.5, allow_empty: bool = False) -> Check:
    """Each selected text starts `inset` px right of the left edge of its plate: the nearest box drawn by caller
    `box` that starts at or left of the text and whose height holds its y (a row's plate, not the list's frame
    around it, when one caller draws both). `plate_x`: where a list draws its rows' plates in the logged frame when
    the plates themselves are not logged (the Weapon pages' officer list, 0x595AA0). With no `text` selector, the
    texts that start on such a box (names the runtime draws, whose caller is in the DLL)."""
    bs = [b for b in screen.get("boxes", []) if b["caller"].lower() == box.lower()]
    on = lambda t, b: b["y"] <= t["y"] < b["y"] + b["height"] and b["x"] <= t["x"] < b["x"] + b["width"]
    ts = [t for t in _texts(screen, text) if text is not None or any(on(t, b) for b in bs)]
    if not ts or not bs:
        return _empty(f"texts={len(ts)} boxes={len(bs)}", allow_empty)
    off, insets = [], []
    for t in ts:
        plates = [b for b in bs if on(t, b)]
        got = round(t["x"] - max(b["x"] for b in plates) - plate_x, 2) if plates else None
        insets.append(got)
        if got is None or abs(got - inset) > tol:
            off.append({"text_at": (t["x"], t["y"]), "inset": got})
    return Check(not off, {"texts": len(ts), "inset": inset, "insets": sorted(set(insets), key=str), "off": off})


# Stock full-width art that keeps its stock place (docs/design-language.md, section 2): box caller -> what it is.
SAFE_AREA_FULL_WIDTH = {
    "0x58d319": "the camp menus' full-screen backdrop (0x58D270), 1280 x 720",
    "0x537919": "the pre-battle menu's full-screen backdrop (0x5378E0), left half 640 x 720",
    "0x537958": "the same backdrop's mirrored right half",
    "0x585874": "the battle results' full-screen backdrop (0x585830), 1280 x 720",
}


def box_within_safe_area(screen: dict, allow_empty: bool = False) -> Check:
    """Every logged box on the screen (frames, plates, thumbnails, cursors) lies within the safe area's x range
    (docs/design-language.md, section 2), but the stock full-width art in SAFE_AREA_FULL_WIDTH."""
    bs = [b for b in screen.get("boxes", []) if b["caller"].lower() not in SAFE_AREA_FULL_WIDTH]
    if not bs:
        return _empty("boxes=0", allow_empty)
    outside = [{"caller": b["caller"], "x": b["x"], "right": b["x"] + b["width"]} for b in bs
               if b["x"] < SAFE_LEFT or b["x"] + b["width"] > SAFE_RIGHT]
    return Check(not outside, {"boxes": len(bs), "safe": (SAFE_LEFT, SAFE_RIGHT), "outside": outside})


def text_position(screen: dict, text: dict | None, x: int | None = None, y: int | None = None,
                  right: int | None = None, centre: int | None = None, cell: int = 24, tol: int = 1,
                  allow_empty: bool = False) -> Check:
    """Every selected text sits at the given layout `x`, `y` or reported right end (`x + width`), within `tol`
    (the prompt bar at y 652 ending at 1192; a name column at its row x). `centre`: the line's middle, its width
    from the game's width table (the game centres a caption on that width), so the rule holds whatever the letter
    widths are; `cell` is the letter cell the site measures at. Skipped fields are not checked."""
    ts = _texts(screen, text)
    if not ts:
        return _empty("texts=0", allow_empty)
    want = {"x": x, "y": y, "right": right, "centre": centre}
    seen = [{"x": t["x"], "y": t["y"], "right": t["x"] + t["width"],
             **({"centre": t["x"] + _table_width(t["text"], cell) / 2} if centre is not None else {})} for t in ts]
    bad = [s for s in seen if any(v is not None and abs(s[k] - v) > tol for k, v in want.items())]
    return Check(not bad, {"texts": len(ts), "want": {k: v for k, v in want.items() if v is not None}, "tol": tol,
                           "bad": bad})


def text_box(screen: dict, box: str, allow_empty: bool = False, *, img: Image.Image | None = None,
             ink: bool = True, tol: int = 1) -> Check:
    """The page a box shows (wozmod.runtime.text_boxes, by its kind), selected by the box's draw: at the box's x and
    first-line y (centred lines: the y for their own count), in at most its lines, and ending by its wrap (`ink=False`
    keeps the reported width, for a page the game types out letter by letter)."""
    b = text_boxes.box(box)
    sel = {"caller": hex(layout.DEFINES[b.site])}
    ts = _texts(screen, sel)
    if not ts:
        return _empty("texts=0", allow_empty)
    seen = [{"x": t["x"], "y": t["y"], "lines": t["text"].count("\n") + 1} for t in ts]
    bad = [s for s in seen if abs(s["x"] - b.x) > tol or abs(s["y"] - b.first_line(s["lines"])) > tol
           or s["lines"] > b.lines]
    right = b.x + min(b.wrap, b.width)
    edge = text_within_edge(screen, sel, right, img=img, ink=ink)
    return Check(not bad and edge.ok, {"box": box, "want": {"x": b.x, "y": b.y, "lines": b.lines,
                                                            "edge": right},
                                       "bad": bad, "right_ends": edge.numbers["right_ends"]})


def text_cell(screen: dict, text: dict | None, cell: int, lane: str | None = None, tol: int = 1,
              allow_empty: bool = False) -> Check:
    """Every selected text's reported width is its widest line's width from the game's width table at `cell` px
    letters: the site keeps that letter cell (the dream summary at the stock 24, not a smaller cell that also fits).
    `lane` names the site's text lane (wozmod.runtime.text_lanes, by kind): a text too long for the lane's lines at
    its width takes the condensed fallback (fit_lines), so its reported width is at most the lane's instead."""
    ts = _texts(screen, text)
    if not ts:
        return _empty("texts=0", allow_empty)
    column = text_lanes.lane(lane) if lane else None
    seen = [{"width": t["width"], "table": max(_table_width(line, cell) for line in t["text"].split("\n")),
             **({"lane": column.width} if column and not column.fits(t["text"]) else {})} for t in ts]
    bad = [s for s in seen if (s["width"] > s["lane"] + tol if "lane" in s else abs(s["width"] - s["table"]) > tol)]
    return Check(not bad, {"texts": len(ts), "cell": cell, "tol": tol, "bad": bad})


def quad_position(screen: dict, quad: str | None = None, x: int | None = None, y: int | None = None,
                  width: int | None = None, height: int | None = None, left: int | None = None, tol: int = 1,
                  box: str | None = None, allow_empty: bool = False) -> Check:
    """Every quad of texture `quad`, or every plain box drawn by caller `box`, sits at the given layout `x`, `y` and
    has the given `width`, `height`, within `tol` (a strip title at its row; a tag at its size; a battle notice's bar
    at its height). `left` is the leftmost quad's x, for a grid such as the weapon row's skill squares (columns from
    x 1014). Skipped fields are not checked."""
    if (quad is None) == (box is None):
        raise ValueError("quad_position takes a texture `quad` or a box caller `box`")
    qs = select_quads(screen, quad) if box is None else [b for b in screen.get("boxes", []) if b["caller"] == box]
    if not qs:
        return _empty("quads=0", allow_empty)
    want = {"x": x, "y": y, "width": width, "height": height}
    bad = [{k: q[k] for k in want} for q in qs if any(v is not None and abs(q[k] - v) > tol for k, v in want.items())]
    leftmost = min(q["x"] for q in qs)
    ok = not bad and (left is None or abs(leftmost - left) <= tol)
    want["left"] = left
    return Check(ok, {"quads": len(qs), "want": {k: v for k, v in want.items() if v is not None}, "tol": tol,
                      "bad": bad, "left": leftmost})


def no_cjk(screen: dict, text: dict | None = None, allow_empty: bool = False) -> Check:
    """No Japanese or fullwidth character in drawn text. Reports where, not what."""
    ts = _texts(screen, text)
    if not ts:
        return _empty("texts=0", allow_empty)
    bad = [{"at": (t["x"], t["y"]), "caller": t["caller"], "chars": len(CJK.findall(t["text"]))} for t in ts if CJK.search(t["text"])]
    return Check(not bad, {"texts": len(ts), "bad": bad})


def text_has_ink(screen: dict, img: Image.Image, text: dict | None, delta: int = 60, min_pixels: int = 20,
                 allow_empty: bool = False) -> Check:
    """Something is drawn inside each reported text rect: at least `min_pixels`
    capture pixels differ from the rect's median luminance by more than `delta`.
    Shortcut: a busy scene behind the text can fake ink; use on plain panels."""
    ts = _texts(screen, text)
    if not ts:
        return _empty("texts=0", allow_empty)
    g, s = _Gray(img), _scale(img)
    counts = []
    for t in ts:
        x0, y0, x1, y1 = _cap(text_rect(t), s, img)
        px = sorted(v for row in g.box(x0, y0, x1, y1) for v in row)
        med = px[len(px) // 2] if px else 0
        counts.append(sum(1 for v in px if abs(v - med) > delta))
    return Check(all(c >= min_pixels for c in counts), {"ink_pixels": counts, "min_pixels": min_pixels})


_SIDES = {  # side -> (inside point, outside point) of edge pixel `e` at position `p` along it
    "right": lambda r, p, k: ((r[2] - 1, p), (r[2] - 1 + k, p)),
    "left": lambda r, p, k: ((r[0], p), (r[0] - k, p)),
    "bottom": lambda r, p, k: ((p, r[3] - 1), (p, r[3] - 1 + k)),
    "top": lambda r, p, k: ((p, r[1]), (p, r[1] - k)),
}


def ink_clear_of_quad_edge(screen: dict, img: Image.Image, quad: str, side: str = "right", delta: int = 60,
                           gap: int = 4, min_rows: int = 3, allow_empty: bool = False) -> Check:
    """Art in a quad does not run into its `side` edge (label cut at its quad).
    A pixel row counts as cut when the last pixel inside differs from the pixel
    `gap` capture px outside by more than `delta`. Fails at `min_rows` such rows."""
    qs = select_quads(screen, quad)
    if not qs:
        return _empty("quads=0", allow_empty)
    g, s = _Gray(img), _scale(img)
    cut = []
    for q in qs:
        r = _cap(_quad_rect(q), s, img)
        along = range(r[1], r[3]) if side in ("left", "right") else range(r[0], r[2])
        n = 0
        for p in along:
            (ix, iy), (ox, oy) = _SIDES[side](r, p, gap)
            if 0 <= ox < g.w and 0 <= oy < g.h and abs(g.at(ix, iy) - g.at(ox, oy)) > delta:
                n += 1
        cut.append({"quad_at": (q["x"], q["y"]), "cut_rows": n})
    return Check(all(c["cut_rows"] < min_rows for c in cut), {"side": side, "quads": cut, "min_rows": min_rows})


def _ink_span(g: "_Gray", x0: int, x1: int, y0: int, y1: int, seed: int, dark: int, gap: int) -> tuple[int, int] | None:
    """The capture columns x0..x1 of one run of ink through rows y0..y1, grown from the ink column nearest `seed`:
    a column counts as ink with two pixels darker than `dark`, unless nine in ten of its rows are, which is scenery
    (hair, say) seen through the strip's faded end, as no letter fills its row's height; the run bridges gaps up to
    `gap` columns (the spaces between words: up to 10 layout px at cell 24)."""
    rows = g.box(x0, y0, x1, y1)
    count = [sum(row[i] < dark for row in rows) for i in range(x1 - x0)]
    ink = [x0 + i for i, n in enumerate(count) if 2 <= n < 0.9 * len(rows)]
    if not ink:
        return None
    k = min(range(len(ink)), key=lambda i: abs(ink[i] - seed))
    left = right = k
    while left > 0 and ink[left] - ink[left - 1] <= gap:
        left -= 1
    while right < len(ink) - 1 and ink[right + 1] - ink[right] <= gap:
        right += 1
    return ink[left], ink[right] + 1


def ink_within_strip(screen: dict, img: Image.Image, quad: str = "4060.*", strip: str = "0x533234",
                     left_fade: int = 18, right_fade: int = 24, dark: int = 90, gap: int = 11,
                     title: str | None = None, clear: float = 14, title_gap: int = 24,
                     allow_empty: bool = False) -> Check:
    """A camp hint's ink lies on the solid body of the strip drawn behind it (docs/design-language.md, Hint line).
    The strip is the plain box its test hook logs for 0x532420 (`strip`: that call's return address in 0x533200),
    its body only; its fades (stock 0x533200's 18 and 24) count for the padding reported, not for the pass. The ink
    is measured in the capture, in the hint quad's rows, from the quad's middle out, so a quad moved after the strip
    was drawn shows. Fails when the ink starts before the body or ends past it, or, with `title` (the page title's
    quad), when the strip's visible start (its left fade included) comes within `clear` of the title's ink, measured
    in the title's rows above the strip, grown from its quad's middle across word spaces up to `title_gap` (so
    scenery seen through the rest of the title's quad stays out)."""
    strips = [b for b in screen.get("boxes", []) if b["caller"] == strip]
    hints = [q for q in select_quads(screen, quad) if q.get("caller") == "0x53326a"]
    if not strips or not hints:
        return _empty(f"strips={len(strips)} hints={len(hints)}", allow_empty)
    g, sc = _Gray(img), _scale(img)
    title_end = None
    if title is not None:
        titles = select_quads(screen, title)
        if not titles:
            return _empty(f"titles=0 ({title})", allow_empty)
        t = titles[0]
        x0, y0, x1, y1 = _cap((t["x"], t["y"], t["x"] + t["width"], min(t["y"] + t["height"], min(b["y"] for b in strips))),
                              sc, img)
        span = _ink_span(g, x0, x1, y0, y1, (x0 + x1) // 2, dark, round(title_gap * sc))
        if span is None:
            return Check(False, {"title": title, "error": "no title ink"})
        title_end = round(span[1] / sc, 1)
    found = []
    for b in strips:
        hint = next((q for q in hints if b["x"] <= q["x"] + q["width"] / 2 <= b["x"] + b["width"]), hints[0])
        visible = (b["x"] - left_fade, b["x"] + b["width"] + right_fade)
        margin = 80  # look this far past the strip both ways, so ink run off it is still measured
        x0, y0, x1, y1 = _cap((visible[0] - margin, hint["y"], visible[1] + margin, hint["y"] + hint["height"]), sc, img)
        span = _ink_span(g, x0, x1, y0, y1, round((hint["x"] + hint["width"] / 2) * sc), dark, round(gap * sc))
        if span is None:
            found.append({"hint": hint["texture"], "body": [b["x"], b["x"] + b["width"]], "ink": None, "ok": False})
            continue
        ink = [round(span[0] / sc, 1), round(span[1] / sc, 1)]
        row = {"hint": hint["texture"], "body": [b["x"], b["x"] + b["width"]], "visible": list(visible),
               "ink": ink, "padding": [round(ink[0] - visible[0], 1), round(visible[1] - ink[1], 1)],
               "ok": b["x"] <= ink[0] and ink[1] <= b["x"] + b["width"]}
        if title_end is not None:
            row |= {"title_ink_end": title_end, "title_gap": round(visible[0] - title_end, 1)}
            row["ok"] = row["ok"] and row["title_gap"] >= clear
        found.append(row)
    return Check(all(f["ok"] for f in found), {"strips": found})


def text_centred_in_box(screen: dict, img: Image.Image, text: dict | None, tol: float = 3.0, dark: int = 40,
                        ink: int = 120, pad: int = 4, allow_empty: bool = False) -> Check:
    """Text ink is centred in its plate's dark box (+-`tol` layout px) and inside it.
    Ink: luminance > `ink` inside the text rect. Box: the widest run of pixels
    darker than `dark` that holds the ink, on the rows `pad` capture px above
    and below the ink (the slanted plate ends drop out of the intersection)."""
    ts = _texts(screen, text)
    if not ts:
        return _empty("texts=0", allow_empty)
    g, s = _Gray(img), _scale(img)
    out = []
    for t in ts:
        x0, y0, x1, y1 = _cap((t["x"], t["y"], t["x"] + t["width"], t["y"] + TEXT_H), s, img)
        cols = [x for x in range(x0, x1) if any(v > ink for v in (g.at(x, y) for y in range(y0, y1)))]
        rows = [y for y in range(y0, y1) if any(g.at(x, y) > ink for x in range(x0, x1))]
        if not cols:
            out.append({"at": (t["x"], t["y"]), "error": "no ink", "ok": False})
            continue
        i0, i1, yt, yb = cols[0], cols[-1], rows[0] - pad, rows[-1] + pad
        if yt < 0 or yb >= g.h:
            out.append({"at": (t["x"], t["y"]), "error": "no rows around ink", "ok": False})
            continue
        runs: list[list[int]] = []
        for x in range(g.w):
            if g.at(x, yt) < dark and g.at(x, yb) < dark:
                if runs and x == runs[-1][1] + 1:
                    runs[-1][1] = x
                else:
                    runs.append([x, x])
        runs = [r for r in runs if r[0] <= (i0 + i1) // 2 <= r[1]] or [r for r in runs if r[0] <= i1 and r[1] >= i0]
        if not runs:
            out.append({"at": (t["x"], t["y"]), "error": "no dark box", "ok": False})
            continue
        b0, b1 = max(runs, key=lambda r: r[1] - r[0])
        off = ((i0 + i1) - (b0 + b1)) / 2 / s
        row = {"at": (t["x"], t["y"]), "box": (b0, b1), "ink": (i0, i1), "gap_l": i0 - b0, "gap_r": b1 - i1,
               "off_layout": round(off, 1), "ok": abs(off) <= tol and i0 >= b0 and i1 <= b1}
        out.append(row)
    return Check(all(o["ok"] for o in out), {"tol": tol, "texts": out})


STOCK_LAYOUT = Path(__file__).resolve().parents[1] / "data/checks/stock_layout.json"


def stock_layout(screen: dict, img: Image.Image, stock: str, allow: list[list[str]] = (),
                 structure: Path = STOCK_LAYOUT) -> Check:
    """The layout relations learned from the stock game's screen `stock` (tools/layout_rules.py) still hold.
    `allow` lists [rule, element] pairs we changed on purpose."""
    import json
    import layout_rules  # imports this module, so not at the top

    relations = json.loads(Path(structure).read_text(encoding="utf-8")).get(stock) if Path(structure).is_file() else None
    if not relations:
        return Check(False, {"error": f"no stock relations for {stock!r}; learn them on the stock game"})
    broken = layout_rules.check(screen, relations, img, {tuple(a) for a in allow})
    return Check(not broken, {"stock": stock, "relations": len(relations), "broken": broken})


# ---- glyph form: stems and baseline of drawn text ---------------------------
# A text line's ink, as coverage 0..1 against its own background, then measured the way a reader sees it: the
# vertical stems through a band low in the letters (under the crossbars, above the bottom bars), each as the
# columns inked in every row of the band; and each letter's bottom edge. A part-covered last row counts by its
# coverage, so a letter one pixel low reads as one pixel low whatever the phase.

STEM_BAND = (0.72, 0.9)  # of the way from the top of the tallest letters to the baseline
STEM_RISE = 0.45  # a stem runs straight from here (inside the x-height) down through the band
INK_CONTRAST = 60  # luminance between ink and background below which a line is not measured


def _line_coverage(g: "_Gray", x0: int, y0: int, x1: int, y1: int) -> list[list[float]] | None:
    box = g.box(x0, y0, x1, y1)
    px = sorted(v for row in box for v in row)
    if not px:
        return None
    bg, lo, hi = px[len(px) // 2], px[len(px) // 100], px[-1 - len(px) // 100]
    fg = hi if hi - bg >= bg - lo else lo  # light text on a dark plate, or dark on light
    if abs(fg - bg) < INK_CONTRAST:
        return None
    return [[min(1.0, max(0.0, (v - bg) / (fg - bg))) for v in row] for row in box]


def _runs(flags: list[bool]) -> list[tuple[int, int]]:
    out, start = [], None
    for i, v in enumerate(flags + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i))
            start = None
    return out


def _text_lines(screen: dict, img: Image.Image, text: dict | None):
    """(text, line number, coverage, body top, baseline) for each drawn line of the selected texts."""
    g, s = _Gray(img), _scale(img)
    for t in _texts(screen, text):
        for n, line in enumerate(t["text"].split("\n")):
            y = t["y"] + LINE_PITCH * n
            x0, y0, x1, y1 = _cap((t["x"] - 3, y - 3, t["x"] + t["width"] + 3, y + TEXT_H + 2), s, img)
            cov = _line_coverage(g, x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None
            if not cov or not line.strip():
                continue
            counts = [sum(v >= 0.6 for v in row) for row in cov]
            body = [i for i, c in enumerate(counts) if c >= 0.3 * max(counts)]  # descenders, accents: thin rows
            if len(body) >= 4:
                yield t, n, cov, body[0], body[-1] + 1


def _stems(cov: list[list[float]], top: int, base: int) -> list[int]:
    """Solid widths of the line's vertical stems: column runs inked in every band row whose edges run straight
    down from the middle of the letter (a slanted, round or crossing stroke, such as a w's, moves)."""
    rise = cov[top + int(STEM_RISE * (base - top)): top + -int(-STEM_BAND[1] * (base - top))]
    band = cov[top + int(STEM_BAND[0] * (base - top)): top + -int(-STEM_BAND[1] * (base - top))]
    if not band:
        return []
    col = [min(row[x] for row in band) for x in range(len(band[0]))]
    out = []
    for a, b in _runs([v > 0.05 for v in col]):
        if max(col[a:b]) < 0.9:
            continue
        core = a + max(range(b - a), key=lambda i: col[a + i])
        lefts, rights = [], []
        for row in rise:
            l = r = core
            while l > 0 and row[l - 1] >= 0.5:
                l -= 1
            while r < len(row) - 1 and row[r + 1] >= 0.5:
                r += 1
            lefts.append(l), rights.append(r)
        if max(lefts) == min(lefts) and max(rights) == min(rights):  # one straight stroke down from mid-letter
            out.append(sum(v >= 0.6 for v in col[a:b]))
    return out


def text_stems_even(screen: dict, img: Image.Image, text: dict | None, jump: float = 0.4,
                    allow_empty: bool = False) -> Check:
    """Every vertical stem of each line is as wide as the line's usual stem: a stem `jump` (a fraction) wider or
    narrower, and a pixel or more off, reads as a bold or thin letter (a 3 px stem among 2 px ones)."""
    lines = []
    for t, n, cov, top, base in _text_lines(screen, img, text):
        stems = _stems(cov, top, base)
        if len(stems) < 3:
            continue
        usual = sorted(stems)[len(stems) // 2]
        stems = [w for w in stems if w <= 1.8 * usual]  # two touching stems, a bar met edge-on
        odd = [w for w in stems if abs(w - usual) >= 1 and abs(w - usual) > jump * usual]
        lines.append({"at": (t["x"], t["y"]), "line": n, "usual": usual, "stems": len(stems), "odd": odd})
    if not lines:
        return _empty("lines=0", allow_empty)
    return Check(not any(l["odd"] for l in lines), {"jump": jump, "lines": lines})


def text_on_one_line(screen: dict, img: Image.Image, text: dict | None, level: float = 1.0, hang: float = 2.5,
                     allow_empty: bool = False) -> Check:
    """Every letter of each line ends on the line: its bottom edge within `level` capture px of the line's usual
    bottom. Letters further down than `hang` px hang below it by design (g, p, y) and are not judged; dots,
    quotes and dashes are too small to judge."""
    lines = []
    for t, n, cov, top, base in _text_lines(screen, img, text):
        h, feet = base - top, []
        # the letters' own rows: a plate's border above or below the text would join every letter into one run
        cov = cov[max(0, top - h // 2): base - int(-hang) + 1]  # a row past the deepest letter judged
        for a, b in _runs([max(row[x] for row in cov) >= 0.2 for x in range(len(cov[0]))]):
            prof = [max(row[a:b]) for row in cov]
            full = [i for i, v in enumerate(prof) if v >= 0.95]
            if not full or full[-1] - full[0] + 1 < 0.4 * h or prof[-1] >= 0.2:  # too small, or hangs past `hang`
                continue
            last = full[-1]
            feet.append(last + 1 + (prof[last + 1] if last + 1 < len(prof) else 0.0))
        if len(feet) < 3:
            continue
        usual = sorted(feet)[len(feet) // 2]
        off = [round(f - usual, 2) for f in feet if level <= abs(f - usual) <= hang]
        lines.append({"at": (t["x"], t["y"]), "line": n, "letters": len(feet), "off": off})
    if not lines:
        return _empty("lines=0", allow_empty)
    return Check(not any(l["off"] for l in lines), {"level": level, "lines": lines})


def device_matches_mode(log: str, settings: str) -> Check:
    """Every D3D device the game made or reset is windowed unless settings.ini says fullscreen (a log build's
    runtime.log). Borderless once reached the game's display setup as mode 2, which it reads as full screen."""
    mode = re.search(r"^mode=(\w+)", settings, re.M)
    if not mode:
        return Check(False, {"error": "settings.ini names no display mode"})
    want = int(mode.group(1).lower() != "fullscreen")
    # note() leaves out a zero value
    got = [int(v or "0", 16) for v in re.findall(r"^display: (?:device|reset) windowed(?: 0x([0-9a-f]+))?\r?$",
                                                    log, re.M)]
    return Check(bool(got) and all(g == want for g in got), {"mode": mode.group(1), "want": want, "windowed": got})


def lips_follow_voice(log: str, settings: str) -> Check:
    """Voiced event lines' mouths kept time with their voices through a stall in each (a --test build's runtime.log,
    with op 16 set): at least one line stalled, and no line's mouths ended off its voice (lip_clock.h's report)."""
    stalled = re.findall(r"^lip test: stalled the game 1 s into voice id 0x([0-9a-f]+)\r?$", log, re.M)
    off = re.findall(r"^lips off their voice: (.*?)\r?$", log, re.M)
    return Check(bool(stalled) and not off, {"stalled": stalled, "off": off})


def route_capture(screen: dict, img: Image.Image) -> Check:
    """Smoke check only. Reaching the screen and obtaining a readable capture is the whole claim."""
    return Check(True, {"size": list(img.size)})


# kind -> (function, needs the capture)
ASSERTIONS: dict[str, tuple[Callable[..., Check], bool]] = {
    "route_capture": (route_capture, True),
    "text_clear_of_quad": (text_clear_of_quad, False),
    "text_clear_of_text": (text_clear_of_text, False),
    "line_count": (line_count, False),
    "text_within_edge": (text_within_edge, False),
    "text_within_box": (text_within_box, False),
    "quad_within_box": (quad_within_box, False),
    "box_within_safe_area": (box_within_safe_area, False),
    "text_within_safe_area": (text_within_safe_area, False),
    "text_inset": (text_inset, False),
    "text_position": (text_position, False),
    "text_box": (text_box, False),
    "text_cell": (text_cell, False),
    "quad_position": (quad_position, False),
    "no_cjk": (no_cjk, False),
    "text_has_ink": (text_has_ink, True),
    "ink_clear_of_quad_edge": (ink_clear_of_quad_edge, True),
    "ink_within_strip": (ink_within_strip, True),
    "text_centred_in_box": (text_centred_in_box, True),
    "stock_layout": (stock_layout, True),
    "text_stems_even": (text_stems_even, True),
    "text_on_one_line": (text_on_one_line, True),
    "device_matches_mode": (device_matches_mode, False),
    "lips_follow_voice": (lips_follow_voice, False),
}
RUN_FILES = {"device_matches_mode", "lips_follow_voice"}  # read the run's runtime.log and settings.ini, not the screen
# read the screen's `listen` recording and settings.ini (tools/voice_checks.py), loaded only when a spec uses one
HEARD = {"lines_in_english", "movie_voice"}
# take the capture as `img=`
INK_WIDTH = {"text_clear_of_quad", "text_clear_of_text", "text_within_edge", "text_within_box", "text_box",
             "text_within_safe_area"}
SCREEN_KEYS = {"name", "route", "fixture", "battle", "movie", "script", "spawn", "keys", "notice", "wait", "lip_test", "listen",
               "assert", "crop"}  # crop: [x0, y0, x1, y1] layout px, the region an A/B contact sheet shows


# ---- spec and runner -------------------------------------------------------

def load_spec(path: Path, only: list[str] | None = None) -> list[dict]:
    """Read a check file and reject unknown keys or assertion kinds before any run."""
    document = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    screens = document.get("screen")
    if set(document) != {"screen"} or not isinstance(screens, list) or not screens:
        raise ValueError("expected a nonempty list of [[screen]] entries")
    names = set()
    for sc in screens:
        if not isinstance(sc, dict) or not all(isinstance(sc.get(k), str) and sc[k].strip() for k in ("name", "route")):
            raise ValueError("each screen needs a name and a route")
        if sc["name"] in names:
            raise ValueError(f"duplicate screen {sc['name']}")
        names.add(sc["name"])
    if only is not None:
        if unknown := sorted(set(only) - names):
            raise ValueError(f"no screen {', '.join(unknown)} in {path.name}")
        screens = [sc for sc in screens if sc["name"] in only]
    if not any(sc.get("assert") or sc.get("spawn") for sc in screens):
        raise ValueError("no checks selected")
    for sc in screens:
        extra = set(sc) - SCREEN_KEYS
        if extra or "name" not in sc or "route" not in sc:
            raise ValueError(f"screen {sc.get('name')!r}: needs name and route, unknown keys {sorted(extra)}")
        crop = sc.get("crop", [0, 0, LAYOUT_W, LAYOUT_H])
        if not (len(crop) == 4 and all(isinstance(v, int) for v in crop)
                and 0 <= crop[0] < crop[2] <= LAYOUT_W and 0 <= crop[1] < crop[3] <= LAYOUT_H):
            raise ValueError(f"screen {sc['name']!r}: crop is [x0, y0, x1, y1] in layout px, inside {LAYOUT_W}x{LAYOUT_H}")
        if set(sc.get("listen", {})) - {"seconds", "scene", "stock"} or ("listen" in sc and "seconds" not in sc["listen"]):
            raise ValueError(f"screen {sc['name']!r}: listen takes seconds, an optional scene and stock")
        if sc.get("listen", {}).get("stock") and "scene" not in sc["listen"]:
            raise ValueError(f"screen {sc['name']!r}: listen's stock pass replays a scene")
        if not isinstance(sc.get("assert", []), list):
            raise ValueError("expected [[screen.assert]] entries")
        for a in sc.get("assert", []):
            if not isinstance(a, dict) or not isinstance(a.get("kind"), str):
                raise ValueError("each assertion needs a kind")
            if a.get("kind") in HEARD and "listen" not in sc:
                raise ValueError(f"screen {sc['name']!r}: {a['kind']} needs the screen's listen recording")
            if a.get("kind") not in ASSERTIONS and a.get("kind") not in HEARD:
                raise ValueError(f"screen {sc['name']!r}: unknown assertion kind {a.get('kind')!r}")
            kind = a["kind"]
            if kind in HEARD:
                import voice_checks

                fn, pair = getattr(voice_checks, kind), True
            else:
                fn, pair = ASSERTIONS[kind]
            args = (None, None) if pair or kind in RUN_FILES else (None,)
            try:
                inspect.signature(fn).bind(*args, **{k: v for k, v in a.items() if k != "kind"},
                                           **({"img": None} if kind in INK_WIDTH else {}))
            except TypeError as exc:
                raise ValueError(f"{sc['name']} {kind}: {exc}") from exc
            if a["kind"] == "text_box" and a.get("box") not in text_boxes.BOXES:
                raise ValueError(f"screen {sc['name']!r}: unknown text box {a.get('box')!r}")
            for sel in (a.get("text"), a.get("other")):
                # callers inside our DLL move with every build; a spec must name stock code or a position
                if isinstance(sel, dict) and int(sel.get("caller", "0"), 16) >= DLL_BASE:
                    raise ValueError(f"screen {sc['name']!r}: caller {sel['caller']} is inside the runtime DLL; "
                                     "select by a stock caller or by x/y")
    return screens


def run_spec(screens: list[dict], driver, seen: dict | None = None) -> list[Row]:
    """Reach each screen through the driver, capture it, run its assertions; `seen` collects each screen's JSON
    and capture by screen name.
    Driver: route(name, fixture=None, battle=None, script=None[, movie]), lip_test(stall, event_clock=False),
    listen(seconds, scene=None, stock=False) -> dict (voice_checks reads it), keys(names),
    notice(text),
    wait(cond: dict) -> bool, screen() -> dict, capture() -> path, spawn(count) -> dict (the harness's spawn reply)."""
    rows: list[Row] = []
    for sc in screens:
        name = sc["name"]
        try:
            if sc.get("lip_test"):  # op 16, before the route: the scenes on the way stall in each voiced line
                driver.lip_test(**sc["lip_test"])
            driver.route(sc["route"], fixture=sc.get("fixture"), battle=sc.get("battle"), script=sc.get("script"),
                         **({"movie": sc["movie"]} if "movie" in sc else {}))
            heard = driver.listen(**sc["listen"]) if sc.get("listen") else None  # the game's audio, captions polled
            if sc.get("spawn"):  # enemy troops around the player; the row passes when that many more stand near
                got = driver.spawn(sc["spawn"])
                rows.append(Row(name, "spawn", got["spawned"] >= got["asked"]
                                and got["near_after"] - got["near_before"] >= got["asked"], got, None))
            if sc.get("keys"):  # pressed after the route, from wherever the screen's cursor was left
                driver.keys(sc["keys"])
            # A battle notice of the check's own text, drawn as the game draws its notices. A list shows them in turn,
            # each one after the screen's wait finds the one before it on screen, while its window is still up.
            notices = [sc["notice"]] if isinstance(sc.get("notice"), str) else sc.get("notice", [])
            for n, text in enumerate(notices):
                if n and sc.get("wait") and not driver.wait(dict(sc["wait"])):
                    raise TimeoutError(f"notice {n} of {len(notices)} was not drawn before the next")
                driver.notice(text)
            if sc.get("wait") and not driver.wait(dict(sc["wait"])):
                rows.append(Row(name, "wait", False, {"wait": sc["wait"]}, None))
                continue
            data, png = driver.screen(), None
            if any(a["kind"] not in HEARD and (ASSERTIONS[a["kind"]][1] or a["kind"] in INK_WIDTH)
                   for a in sc.get("assert", [])):
                png = str(driver.capture())
        except Exception as e:  # a failed route must not hide the other screens
            rows.append(Row(name, "reach", False, {"error": f"{type(e).__name__}: {e}"}, None))
            continue
        img = layout_area(Image.open(png).convert("RGB")) if png else None
        if seen is not None:
            seen[name] = (data, img)
        rows.extend(judge(sc, data, png, img, getattr(driver, "root", None), heard))
    return rows


def judge(sc: dict, data: dict, png: str | None, img: Image.Image | None,
          root: Path | None = None, heard: dict | None = None) -> list[Row]:
    """Apply the same assertions to a live or saved observation."""
    name, rows = sc["name"], []
    for a in sc.get("assert", []):
        params = {k: v for k, v in a.items() if k != "kind"}
        if root is None and a["kind"] in HEARD | RUN_FILES | {"route_capture"}:
            raise ValueError(f"{name}: {a['kind']} requires a live check")
        if img is None and a["kind"] not in HEARD and (ASSERTIONS[a["kind"]][1] or a["kind"] in INK_WIDTH):
            raise ValueError(f"{name}: missing capture")
        if a["kind"] in HEARD:
            import voice_checks

            settings = Path(root) / "game/wozmod/settings.ini"
            try:
                c = getattr(voice_checks, a["kind"])(heard, settings.read_text(encoding="utf-8") if settings.is_file() else "",
                                                     **params)
            except Exception as e:  # one screen's failed analysis must not hide the others
                c = Check(False, {"error": f"{type(e).__name__}: {e}"})
            rows.append(Row(name, a["kind"], c.ok, c.numbers, None))
            continue
        fn, needs_img = ASSERTIONS[a["kind"]]
        if a["kind"] in RUN_FILES:
            files = Path(root) / "game/wozmod"
            settings = files / "settings.ini"  # absent with the installed defaults: no --setting staged it
            c = fn((files / "runtime.log").read_text(errors="replace", encoding="utf-8"),
                   settings.read_text(encoding="utf-8") if settings.is_file() else "", **params)
        else:
            c = fn(data, img, **params) if needs_img else fn(data, **params, **({"img": img} if a["kind"] in INK_WIDTH else {}))
        rows.append(Row(name, a["kind"], c.ok, c.numbers, png if needs_img or a["kind"] in INK_WIDTH else None))
    return rows


def format_table(rows: list[Row]) -> str:
    return "\n".join(f"{'PASS' if r.ok else 'FAIL'}  {r.screen}  {r.assertion}  {r.numbers}" for r in rows)
