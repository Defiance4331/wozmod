"""Extra hi-res lettering sheets (Wave 1+: FontForge-authored faces and promoted menus)."""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Iterator

from PIL import Image, ImageOps

from wozmod import resources
from wozmod.formats.linkdata import parse_lzp2
from wozmod.formats.textures import parse_g1t, parse_texture_package
from . import lettering, words
from .hires import HIRES_KEY_ENTRY, HIRES_SCALE, tight_crop
from .imaging import fitted, greyed, ink, recoloured, rgba

# Wave 1: 12 standalone buttonvec rows textures already authored in menu_textures.json
WAVE1_BUTTON_ROWS: tuple[tuple[int, int], ...] = (
    *((4079, item) for item in range(214, 219)),
    (4098, 13),
    (4064, 20), (4064, 21), (4064, 27), (4064, 28),
    (4094, 9), (4094, 10),
)

# Only the pad icon has a separate, unlettered button layer.
WAVE1_BUTTON_OVERLAYS = frozenset({(4069, 13)})

# Wave 1: Sound Test sheets and sound-face badge
WAVE1_SOUND_SHEETS: tuple[int, ...] = (23, 24, 25)
WAVE1_SOUND_BADGE: tuple[int, int] = (4081, 7)
LOCKED_TRACK_LABEL = "???"

# Wave 1: Stage-name & treasure strips (4060.47-76 + aliases, 4094.1, and 4074/4077/4085/4108 137-stage strips)
WAVE1_TREASURE_RANGE = range(47, 77)
WAVE1_FREE_STAGES: tuple[int, int] = (4094, 1)
WAVE1_STAGE_STRIP_ENTRIES: frozenset[int] = frozenset({4074, 4077, 4085, 4108})
_ROOTS_ENTRIES: frozenset[int] = frozenset({
    4060, 4061, 4064, 4068, 4069, 4074, 4077, 4079,
    4080, 4081, 4082, 4085, 4094, 4095, 4098, 4099,
})

# Maximum tile height in stock texels so tile_h * HIRES_SCALE <= 4032 <= UV_CAP (4095)
_MAX_TILE_H = 1344
EXTRA_SPECS = resources.root() / "data/art/hires_extra.json"
_MENUSANS_FF_PATH = resources.root() / "src/wozmod/fonts/ff_outlines/menusans_ff.json"
_MENUSANS_FF_ASSETS: frozenset[str] | None = None
_CALLIG_DIGITS_TEXT = "0123456789"


def _menusans_ff_assets() -> frozenset[str]:
    global _MENUSANS_FF_ASSETS
    if _MENUSANS_FF_ASSETS is None:
        if _MENUSANS_FF_PATH.exists():
            data = json.loads(_MENUSANS_FF_PATH.read_text(encoding="utf-8"))
            _MENUSANS_FF_ASSETS = frozenset(data.get("assets", {}).keys())
        else:
            _MENUSANS_FF_ASSETS = frozenset()
    return _MENUSANS_FF_ASSETS


def _raw_extra_specs() -> dict:
    if not EXTRA_SPECS.exists():
        return {}
    return json.loads(EXTRA_SPECS.read_text(encoding="utf-8"))


def _load_pkg(cache: dict, entries: Path, entry: int):
    if entry not in cache:
        p = entries / f"{entry}.bin"
        if not p.exists():
            cache[entry] = None
        else:
            data = p.read_bytes()
            cache[entry] = parse_texture_package(parse_lzp2(data).decoded if data[:4] == b"LZP2" else data)
    return cache[entry]


def _served_item(cache: dict, entries: Path, entry: int, item: int) -> Image.Image | None:
    pkg = _load_pkg(cache, entries, entry)
    if pkg is None or item >= len(pkg.items) or pkg.items[item].g1t is None:
        return None
    return rgba(pkg.items[item].g1t.textures[0])


def _served_entry_and_key(
    pkg_cache: dict, entries: Path, entry: int, item: int = 0, g1t_at: int | None = None
) -> tuple[Image.Image, int] | None:
    """Return (served RGBA image, 32-bit G1T +4 key) for a package item or lone G1T in `entries`, else None."""
    if g1t_at is not None:
        p = entries / f"{entry}.bin"
        if not p.exists():
            return None
        raw = p.read_bytes()
        data = parse_lzp2(raw).decoded if raw[:4] == b"LZP2" else raw
        if g1t_at + 12 > len(data):
            return None
        size = struct.unpack_from("<I", data, g1t_at + 8)[0]
        g1t_bytes = data[g1t_at : g1t_at + size]
        return rgba(parse_g1t(g1t_bytes).textures[0]), struct.unpack_from("<I", g1t_bytes, 4)[0]
    pkg = _load_pkg(pkg_cache, entries, entry)
    if pkg is None or item >= len(pkg.items) or pkg.items[item].g1t is None:
        return None
    return rgba(pkg.items[item].g1t.textures[0]), struct.unpack_from("<I", pkg.items[item].source, 4)[0]


def _resolve_text(raw) -> str:
    return words.resolved(raw) if isinstance(raw, dict) else str(raw)


def _batch_native_3x(requests: list[tuple[str, str | None, str]]) -> dict[tuple[str, str | None, str], tuple[Image.Image, dict]]:
    """Render unique (style, role, text) tuples at HIRES_SCALE in one menu_batch call."""
    unique: list[tuple[str, str | None, str]] = []
    seen: set[tuple[str, str | None, str]] = set()
    for key in requests:
        if key not in seen:
            seen.add(key)
            unique.append(key)
    if not unique:
        return {}
    payload = [
        {"style": st, "text": text, "scale": HIRES_SCALE, **({"role": role} if role else {})}
        for st, role, text in unique
    ]
    drawn = lettering.native(payload)
    return dict(zip(unique, drawn, strict=True))


def _batch_ff_3x(requests: list[dict]) -> dict[str, tuple[Image.Image, dict]]:
    """Render unique FontForge batch requests at HIRES_SCALE in one `lettering.ff` call."""
    unique: list[dict] = []
    keys: list[str] = []
    seen: set[str] = set()
    for req in requests:
        k = lettering.key(req)
        if k not in seen:
            seen.add(k)
            keys.append(k)
            unique.append(req)
    if not unique:
        return {}
    drawn = lettering.ff(unique)
    return dict(zip(keys, drawn, strict=True))


def _condense_to_room(label: Image.Image, metrics: dict, room_px: float) -> tuple[Image.Image, dict]:
    box = label.getbbox()
    if box is None or (box[2] - box[0]) <= room_px:
        return label, metrics
    natural = metrics.get("fill") or metrics["ink"][::2]
    width = natural[1] - natural[0]
    target = width * (room_px / (box[2] - box[0]))
    return lettering.condense(label, metrics, target)


def _place_native_3x(canvas: Image.Image, label: Image.Image, metrics: dict,
                     left_1x: float, baseline_1x: float) -> None:
    x = round(left_1x * HIRES_SCALE - metrics["ink"][0])
    y = round(baseline_1x * HIRES_SCALE - metrics["baseline"])
    box = label.getbbox()
    if box is None:
        return
    if x + box[0] < 0:
        x = -box[0]
    if y + box[1] < 0:
        y = -box[1]
    canvas.alpha_composite(label, (x, y))


def _emit_tiled(entry: int, item: int, art: Image.Image, stock_w: int, stock_h: int,
                band_h: int, tile_h: int = _MAX_TILE_H, overlay: bool = False):
    """Split a tall texture into crop tiles (each <= tile_h stock texels tall) that fit within UV_CAP at 3x."""
    step = (tile_h // band_h) * band_h if band_h else tile_h
    for y0 in range(0, stock_h, step):
        y1 = min(stock_h, y0 + step)
        slice_art = art.crop((0, y0 * HIRES_SCALE, stock_w * HIRES_SCALE, y1 * HIRES_SCALE))
        box = slice_art.getbbox()
        if box is None:
            continue
        cx0 = max(0, box[0] // HIRES_SCALE - 2)
        cy0 = max(0, y0 + box[1] // HIRES_SCALE - 2)
        cx1 = min(stock_w, -(-box[2] // HIRES_SCALE) + 2)
        cy1 = min(y1, y0 + -(-box[3] // HIRES_SCALE) + 2)
        cw, ch = cx1 - cx0, cy1 - cy0
        if cw <= 0 or ch <= 0:
            continue
        yield (
            dict(entry=entry, item=item, w=stock_w, h=stock_h, band=band_h, per_col=0,
                 overlay=overlay, right_grow=False, minimum=0, crop=(cx0, cy0, cw, ch)),
            art, stock_w, band_h, 0,
        )


def _emit_cropped(entry: int, item: int, art: Image.Image, stock_w: int, stock_h: int,
                  overlay: bool = False):
    crop = tight_crop(art, stock_w, stock_h, pad=2)
    yield (
        dict(entry=entry, item=item, w=stock_w, h=stock_h, band=stock_h, per_col=0,
             overlay=overlay, right_grow=False, minimum=0, crop=crop),
        art, stock_w, stock_h, 0,
    )


def _pad_to_canvas(art: Image.Image, sw: int, sh: int) -> Image.Image:
    target = (sw * HIRES_SCALE, sh * HIRES_SCALE)
    if art.size == target:
        return art
    canvas = Image.new("RGBA", target)
    canvas.paste(art.crop((0, 0, min(art.width, target[0]), min(art.height, target[1]))), (0, 0))
    return canvas


def _button_draw_overlay(edit: dict, served: Image.Image) -> Image.Image:
    """Render the button label at HIRES_SCALE over the stock pad icon."""
    w, h = served.width, served.height
    art = Image.new("RGBA", (w * HIRES_SCALE, h * HIRES_SCALE))
    for spec in edit.get("draw", []):
        if "button" not in spec:
            continue
        text = _resolve_text(spec["text"])
        label, _ = lettering.button(text, HIRES_SCALE, 0.0, spec["button"])
        pad = math.ceil(3 * spec["glow"][0] * HIRES_SCALE) if "glow" in spec and "at" in spec else 0
        piece = recoloured(ImageOps.expand(label, pad) if pad else label, spec, scale=HIRES_SCALE)
        cropped = piece.crop(ink(piece))
        into = [v * HIRES_SCALE for v in spec["into"]]
        art.alpha_composite(fitted(cropped, w * HIRES_SCALE, h * HIRES_SCALE, into,
                                   spec.get("left", True), spec.get("shrink", False)))
    return recoloured(art, edit, scale=HIRES_SCALE)


def wave1_hires_sheets(entries: Path, mapping: dict, donors: dict, squeeze: bool,
                       *, vector_art_fn, hires_texts_fn, sound_rows_fn) -> Iterator[tuple]:
    """Yield Wave 1 hi-res sheets (buttonvec, sound.sound, treasures, free stages, and FontForge stage strips)."""
    pkg_cache: dict = {}
    edit_by_key = {(e["entry"], e.get("item")): e for e in mapping.get("textures", [])}

    # 1. Wave 1A: 12 standalone buttonvec rows textures
    for entry, item in WAVE1_BUTTON_ROWS:
        edit = edit_by_key.get((entry, item))
        served = _served_item(pkg_cache, entries, entry, item) if edit is not None else None
        if served is None:
            continue
        texts = hires_texts_fn(edit, mapping, donors)
        art = vector_art_fn(edit, served, texts, HIRES_SCALE, None, squeeze)
        art = recoloured(art, edit, scale=HIRES_SCALE)
        yield from _emit_cropped(entry, item, art, served.width, served.height)

    # 2. Wave 1B: pad icon with a button label
    for entry, item in sorted(WAVE1_BUTTON_OVERLAYS):
        edit = edit_by_key.get((entry, item))
        served = _served_item(pkg_cache, entries, entry, item) if edit is not None else None
        if served is None:
            continue
        art = _button_draw_overlay(edit, served)
        yield from _emit_cropped(entry, item, art, served.width, served.height, overlay=True)

    # Collect Wave 1 native requests (sound.sound, treasure strips, free stages)
    batch_reqs: list[tuple[str, str | None, str]] = []

    sound_rows_by_item = {}
    for item in WAVE1_SOUND_SHEETS:
        if (4069, item) in edit_by_key and _served_item(pkg_cache, entries, 4069, item) is not None:
            rows = sound_rows_fn(mapping, item)
            sound_rows_by_item[item] = rows
            for r in rows:
                batch_reqs.append(("sound.sound", None, _resolve_text(r["text"])))
                if item == 25:
                    batch_reqs.append(("sound.sound", None, f"{r['row'] + 1:02d}."))
            if item == 25:
                batch_reqs.append(("sound.sound", None, LOCKED_TRACK_LABEL))

    badge_edit = edit_by_key.get(WAVE1_SOUND_BADGE)
    badge_served = _served_item(pkg_cache, entries, *WAVE1_SOUND_BADGE) if badge_edit else None
    if badge_served is not None:
        for spec in badge_edit.get("draw", []):
            if spec.get("face") == "sound":
                batch_reqs.append(("sound.sound", None, _resolve_text(spec["text"])))

    treasure_edits = []
    for item in WAVE1_TREASURE_RANGE:
        edit = edit_by_key.get((4060, item))
        if edit and _served_item(pkg_cache, entries, 4060, item) is not None:
            treasure_edits.append(edit)
            for spec in edit.get("draw", []):
                if spec.get("face") == "stage":
                    batch_reqs.append(("stage.stage", None, _resolve_text(spec["text"])))

    free_edit = edit_by_key.get(WAVE1_FREE_STAGES)
    free_served = _served_item(pkg_cache, entries, *WAVE1_FREE_STAGES) if free_edit else None
    if free_served is not None:
        for spec in free_edit.get("draw", []):
            if spec.get("face") == "stage":
                batch_reqs.append(("stage.stage", None, _resolve_text(spec["text"])))

    labels_3x = _batch_native_3x(batch_reqs)

    # 3. Wave 1C: Sound Test sheets (4069.23, 24, 25) + 4081.7 / 4085.167 badge
    for item, rows in sound_rows_by_item.items():
        served = _served_item(pkg_cache, entries, 4069, item)
        art = Image.new("RGBA", (served.width * HIRES_SCALE, served.height * HIRES_SCALE))
        for r in rows:
            if item == 25:
                num_lbl, num_met = labels_3x[("sound.sound", None, f"{r['row'] + 1:02d}.")]
                _place_native_3x(art, num_lbl, num_met, 3.0, float(32 + 42 * r["row"]))
            lbl, met = labels_3x[("sound.sound", None, _resolve_text(r["text"]))]
            room = ((614 if item == 25 else 600) - r["at"][0]) * HIRES_SCALE
            lbl, met = _condense_to_room(lbl, met, room)
            _place_native_3x(art, lbl, met, r["at"][0], r["at"][1])
        if item == 25:
            q_lbl, q_met = labels_3x[("sound.sound", None, LOCKED_TRACK_LABEL)]
            _place_native_3x(art, q_lbl, q_met, 60.0, float(32 + 42 * 70))
        yield from _emit_tiled(4069, item, art, served.width, served.height, band_h=42)

    if badge_served is not None:
        art = Image.new("RGBA", (badge_served.width * HIRES_SCALE, badge_served.height * HIRES_SCALE))
        for spec in badge_edit.get("draw", []):
            if spec.get("face") == "sound":
                lbl, _ = labels_3x[("sound.sound", None, _resolve_text(spec["text"]))]
                piece = recoloured(lbl, spec, scale=HIRES_SCALE)
                into = [v * HIRES_SCALE for v in spec["into"]]
                art.alpha_composite(fitted(piece.crop(ink(piece)), art.width, art.height, into,
                                           spec.get("left", True), spec.get("shrink", False)))
        art = recoloured(art, badge_edit, scale=HIRES_SCALE)
        for target_e, target_i in [WAVE1_SOUND_BADGE, *(tuple(a) for a in badge_edit.get("also", []))]:
            if _served_item(pkg_cache, entries, target_e, target_i) is not None:
                yield from _emit_cropped(target_e, target_i, art, badge_served.width, badge_served.height)

    # 4. Wave 1D: Treasure strips (4060.47-76 + aliases)
    for edit in treasure_edits:
        item = edit["item"]
        served = _served_item(pkg_cache, entries, 4060, item)
        art = Image.new("RGBA", (served.width * HIRES_SCALE, served.height * HIRES_SCALE))
        for spec in edit.get("draw", []):
            if spec.get("face") == "stage":
                lbl, _ = labels_3x[("stage.stage", None, _resolve_text(spec["text"]))]
                into = [v * HIRES_SCALE for v in spec["into"]]
                art.alpha_composite(fitted(lbl.crop(ink(lbl)), art.width, art.height, into,
                                           spec.get("left", True), spec.get("shrink", False)))
        art = recoloured(art, edit, scale=HIRES_SCALE)
        for target_e, target_i in [(4060, item), *(tuple(a) for a in edit.get("also", []))]:
            if _served_item(pkg_cache, entries, target_e, target_i) is not None:
                yield from _emit_cropped(target_e, target_i, art, served.width, served.height)

    # 5. Wave 1E: Free Mode 40-stage list (4094.1, 512x4096 -> 2 crop tiles)
    if free_served is not None:
        art = Image.new("RGBA", (free_served.width * HIRES_SCALE, free_served.height * HIRES_SCALE))
        for spec in free_edit.get("draw", []):
            if spec.get("face") == "stage":
                lbl, met = labels_3x[("stage.stage", None, _resolve_text(spec["text"]))]
                room = (free_served.width - spec["at"][0] - 4) * HIRES_SCALE
                lbl, met = _condense_to_room(lbl, met, room)
                _place_native_3x(art, lbl, met, spec["at"][0], spec["at"][1])
        art = recoloured(art, free_edit, scale=HIRES_SCALE)
        yield from _emit_tiled(4094, 1, art, free_served.width, free_served.height, band_h=56)

    # 6. Wave 1F: 137 x 4 = 548 Stage Name strips (4074, 4077, 4085, and 4108 via HIRES_KEY_ENTRY)
    # Rendered with our FontForge MenuSans master (`menusans_ff`, 1.23% DXT5 mean)!
    stages = mapping.get("stage_names", {})
    stage_names = [_resolve_text(n) for n in stages.get("names", [])]
    active_strips = [
        s for s in stages.get("strips", [])
        if s["entry"] in WAVE1_STAGE_STRIP_ENTRIES
        and _served_item(pkg_cache, entries, s["entry"], s["item"]) is not None
    ]
    if not active_strips:
        return

    ff_reqs: list[dict] = []
    req_by_idx: dict[int, dict] = {}
    max_count = max(s["count"] for s in active_strips)
    for k, text in enumerate(stage_names[:max_count]):
        req = {
            "family": "menusans_ff",
            "asset": f"4074.{13 + k}",
            "text": text,
            "scale": HIRES_SCALE,
            "size": [512, 64],
            "profile": "stage.stage",
        }
        req_by_idx[k] = req
        ff_reqs.append(req)
    ff_layers = _batch_ff_3x(ff_reqs)

    stage_art_cache: dict[tuple[int, int, int], Image.Image] = {}
    seen_keys: set[int] = set()
    for strip in active_strips:
        entry, first_item, count = strip["entry"], strip["item"], strip["count"]
        sw, sh = strip.get("size", [512, 64])
        for k in range(count):
            if k not in req_by_idx:
                continue
            ckey = (k, sw, sh)
            if ckey not in stage_art_cache:
                img, _ = ff_layers[lettering.key(req_by_idx[k])]
                stage_art_cache[ckey] = _pad_to_canvas(img, sw, sh)
            art = stage_art_cache[ckey]
            if entry in _ROOTS_ENTRIES:
                yield from _emit_cropped(entry, first_item + k, art, sw, sh)
            else:
                found = _served_entry_and_key(pkg_cache, entries, entry, first_item + k)
                if found is None:
                    continue
                _, g1t_key = found
                if g1t_key in seen_keys:
                    continue
                seen_keys.add(g1t_key)
                yield from _emit_cropped(HIRES_KEY_ENTRY, g1t_key, art, sw, sh)


def _wave2_text(spec: dict) -> str | None:
    kind = spec["kind"]
    if kind == "menusans_fit":
        return "\n".join(line["text"] for line in spec["lines"])
    if kind == "menusans_pill":
        return spec["text"]
    return None


def _menusans_request(spec: dict, size) -> dict:
    return {"family": "menusans_ff", "asset": f"{spec['entry']}.{spec['item']}",
            "text": _wave2_text(spec), "scale": HIRES_SCALE, "size": list(size)}


def menusans_strip(edit: dict) -> Image.Image:
    """The 1x extension of a donor strip uses the hires lettering layer, including its line layout."""
    spec = next(row for row in _raw_extra_specs()["wave2"]
                if (row["entry"], row["item"]) == (edit["entry"], edit["item"]))
    request = _menusans_request(words.resolved(spec), edit["size"])
    [(layer, _)] = lettering.ff([request])
    return layer.resize(tuple(edit["size"]), Image.Resampling.BOX)


def wave2_hires_sheets(entries: Path) -> Iterator[tuple]:
    """Yield Wave 2 hi-res sheets (FontForge MenuSans for all 69 calibrated Wave 2 items, plus mainvec/valuevec)."""
    if words.DONORS is None:
        return
    raw_specs = _raw_extra_specs().get("wave2", [])
    if not raw_specs:
        return
    pkg_cache: dict = {}
    ff_assets = _menusans_ff_assets()
    # 4080.1, 4080.2, 4085.154 are upgraded to FontForge Callout/Difficulty Serif in Wave 3
    moved_to_wave3 = {(4080, 1), (4080, 2), (4085, 154)}

    ff_reqs: list[dict] = []
    batch_reqs: list[tuple[str, str | None, str]] = []
    active_specs: list[tuple[dict, Image.Image, dict | None]] = []
    for raw_spec in raw_specs:
        e, i = raw_spec["entry"], raw_spec["item"]
        if (e, i) in moved_to_wave3:
            continue
        served = _served_item(pkg_cache, entries, e, i)
        if served is None or served.getbbox() is None:
            continue
        spec = words.resolved(raw_spec)
        aid = f"{e}.{i}"
        if aid in ff_assets and spec["kind"] in ("menusans_fit", "menusans_pill"):
            req = _menusans_request(spec, served.size)
            ff_reqs.append(req)
            active_specs.append((spec, served, req))
            continue
        active_specs.append((spec, served, None))
        kind = spec["kind"]
        if kind == "menusans_fit":
            for line in spec["lines"]:
                batch_reqs.append((spec["style"], None, line["text"]))
        elif kind == "menusans_cells":
            for ch in spec["chars"]:
                if ch != " ":
                    batch_reqs.append((spec["style"], None, ch))
        elif kind == "menusans_pill":
            batch_reqs.append((spec["style"], None, spec["text"]))

    if not active_specs:
        return
    ff_layers = _batch_ff_3x(ff_reqs)
    labels_3x = _batch_native_3x(batch_reqs)
    pill_bg_cache: dict[tuple[int, int, tuple[int, int, int, int]], Image.Image] = {}

    for spec, served, ff_req in active_specs:
        entry, item, kind = spec["entry"], spec["item"], spec["kind"]
        if ff_req is not None:
            img, _ = ff_layers[lettering.key(ff_req)]
            art = _pad_to_canvas(img, served.width, served.height)
        else:
            art = Image.new("RGBA", (served.width * HIRES_SCALE, served.height * HIRES_SCALE))
            if kind == "menusans_fit":
                for line in spec["lines"]:
                    lbl, _ = labels_3x[(spec["style"], None, line["text"])]
                    box = ink(lbl)
                    if box is None:
                        continue
                    into = [v * HIRES_SCALE for v in line["into"]]
                    art.alpha_composite(fitted(lbl.crop(box), art.width, art.height, into,
                                               line.get("left", False), True))
            elif kind == "menusans_cells":
                x0, cw, y0, y1 = spec["x0"], spec["cell_w"], spec["y0"], spec["y1"]
                ref_lbl, ref_met = labels_3x[(spec["style"], None, "0")]
                ref_box = ink(ref_lbl)
                cell_h = (y1 - y0) * HIRES_SCALE
                scale_y = cell_h / max(1, (ref_box[3] - ref_box[1])) if ref_box else 1.0
                shared_base_y = y0 * HIRES_SCALE + (ref_met["baseline"] - ref_box[1]) * scale_y if ref_box else y1 * HIRES_SCALE
                for idx, ch in enumerate(spec["chars"]):
                    if ch == " ":
                        continue
                    lbl, met = labels_3x[(spec["style"], None, ch)]
                    box = ink(lbl)
                    if box is None:
                        continue
                    glyph = lbl.crop(box)
                    gw = min(cw * HIRES_SCALE - 2, max(1, round(glyph.width * scale_y)))
                    gh = max(1, round(glyph.height * scale_y))
                    scaled_g = glyph.resize((gw, gh), Image.Resampling.LANCZOS)
                    cx = max(0, min(art.width - gw, round((x0 + (idx + 0.5) * cw) * HIRES_SCALE - gw / 2)))
                    cy = max(0, min(art.height - gh, round(shared_base_y - (met["baseline"] - box[1]) * scale_y)))
                    art.alpha_composite(scaled_g, (cx, cy))
            elif kind == "menusans_pill":
                bg_e, bg_i = spec["bg"]
                box_1x = tuple(spec["box"])
                bg_key = (bg_e, bg_i, box_1x)
                if bg_key not in pill_bg_cache:
                    bg_src = _served_item(pkg_cache, entries, bg_e, bg_i)
                    if bg_src is None:
                        continue
                    crop_bg = bg_src.crop(box_1x)
                    pill_bg_cache[bg_key] = crop_bg.resize(
                        (crop_bg.width * HIRES_SCALE, crop_bg.height * HIRES_SCALE),
                        Image.Resampling.BICUBIC,
                    )
                art.paste(pill_bg_cache[bg_key], (box_1x[0] * HIRES_SCALE, box_1x[1] * HIRES_SCALE))
                lbl, _ = labels_3x[(spec["style"], None, spec["text"])]
                ink_box = ink(lbl)
                if ink_box is not None:
                    pad_x, pad_y = 2 * HIRES_SCALE, 3 * HIRES_SCALE
                    into = [
                        box_1x[0] * HIRES_SCALE + pad_x, box_1x[1] * HIRES_SCALE + pad_y,
                        box_1x[2] * HIRES_SCALE - pad_x, box_1x[3] * HIRES_SCALE - pad_y,
                    ]
                    art.alpha_composite(fitted(lbl.crop(ink_box), art.width, art.height, into, False, True))
            elif kind == "mainvec_fit":
                lbl, _ = lettering.header(spec["text"], HIRES_SCALE, "wozmod.fonts.mainraster", "--style", spec["style"])
                box = ink(lbl)
                if box is not None:
                    into = [v * HIRES_SCALE for v in spec["into"]]
                    art.alpha_composite(fitted(lbl.crop(box), art.width, art.height, into, False, True))
            elif kind == "valuevec_fit":
                for line in spec["lines"]:
                    lbl, _ = lettering.header(line["text"], HIRES_SCALE, "wozmod.fonts.valueraster", "--look", spec["look"])
                    box = ink(lbl)
                    if box is not None:
                        into = [v * HIRES_SCALE for v in line["into"]]
                        art.alpha_composite(fitted(lbl.crop(box), art.width, art.height, into, False, True))
            else:
                continue

        targets = [(entry, item), *(tuple(a) for a in spec.get("also", []))]
        for target_e, target_i in targets:
            if _served_item(pkg_cache, entries, target_e, target_i) is not None:
                yield from _emit_cropped(target_e, target_i, art, served.width, served.height)


def wo1_card_texts(mapping: dict, extra: dict) -> dict[int, str]:
    """Derived WO1 chapter card titles (`Chapter X <stage name>`) shared with art.render._text_index."""
    stage_names = [_resolve_text(n) for n in mapping.get("stage_names", {}).get("names", [])]
    w3 = extra.get("wave3", {})
    return {
        entry: f"{pref[0]}{pref[1]} {stage_names[idx]}"
        for entry, pref, idx in w3.get("wo1_cards", [])
        if idx < len(stage_names)
    }


def ff_joined_texts(extra: dict) -> list[str]:
    """Multi-line joined strings rendered by `lettering.ff` so `render._text_index` resolves them cleanly."""
    out: list[str] = [_CALLIG_DIGITS_TEXT]
    for spec in extra.get("wave2", []):
        if spec.get("kind") == "menusans_fit" and len(spec.get("lines", [])) > 1:
            out.append("\n".join(line["text"] for line in spec["lines"]))
    ff_ext = extra.get("ff_extra", {})
    for sb in ff_ext.get("serif_banners", []):
        if "lines" in sb:
            out.append("\n".join(sb["lines"]))
    for cb in ff_ext.get("character_banners", []):
        if "lines" in cb:
            out.append("\n".join(cb["lines"]))
    tg = extra.get("wave3", {}).get("type_gold")
    if tg:
        out.append(f"{tg['word']} 0123456789")
    return out


def wave3_hires_sheets(entries: Path, mapping: dict) -> Iterator[tuple]:
    """Yield Wave 3 hi-res sheets (FontForge Roman/Banner/Difficulty Serif callouts + all 277 Stage Italic Serif)."""
    if words.DONORS is None:
        return
    raw_all = _raw_extra_specs()
    raw_w3 = raw_all.get("wave3")
    if not raw_w3:
        return
    has_real_entries = (entries / "4086.bin").exists() or (entries / "4110.bin").exists() or (entries / "4064.bin").exists()
    if not has_real_entries:
        return
    pkg_cache: dict = {}
    w3 = words.resolved(raw_w3)
    ff_ext = words.resolved(raw_all.get("ff_extra", {}))
    ff_reqs: list[dict] = []

    # 1. Giant callouts (4086-4092, 4665) via FontForge `callout_serif`
    callout_jobs: list[tuple[int, int, int, dict]] = []
    for c in w3.get("callouts", []):
        found = _served_entry_and_key(pkg_cache, entries, c["entry"], c["item"], g1t_at=c.get("g1t_at"))
        if found is not None:
            served, g1t_key = found
            sw, sh = served.width, served.height
        elif "g1t_key" in c:
            g1t_key, (sw, sh) = c["g1t_key"], c["size"]
        else:
            continue
        req = {
            "family": "callout_serif",
            "asset": f"{c['entry']}.{c['item']}",
            "text": c["text"],
            "scale": HIRES_SCALE,
        }
        callout_jobs.append((g1t_key, sw, sh, req))
        ff_reqs.append(req)

    # 2. 4064.7 TYPE 0-9 + 4080.1/2 VICTORY/DEFEAT + 4085.154 EASY/NORMAL/HARD/CHAOS
    banner_jobs: list[tuple[list[tuple[int, int]], int, int, dict]] = []
    tg = w3.get("type_gold")
    tg_served = _served_item(pkg_cache, entries, tg["entry"], tg["item"]) if tg else None
    if tg_served is not None and tg_served.getbbox() is not None:
        req = {
            "family": "callout_serif",
            "asset": "4064.7",
            "text": f"{tg['word']} 0123456789",
            "scale": HIRES_SCALE,
        }
        banner_jobs.append(([(tg["entry"], tg["item"])], tg_served.width, tg_served.height, req))
        ff_reqs.append(req)

    for sb in ff_ext.get("serif_banners", []):
        served = _served_item(pkg_cache, entries, sb["entry"], sb["item"])
        if served is None or served.getbbox() is None:
            continue
        txt = "\n".join(sb["lines"]) if "lines" in sb else sb["text"]
        req = {
            "family": "callout_serif",
            "asset": sb["asset"],
            "text": txt,
            "scale": HIRES_SCALE,
        }
        targets = [(sb["entry"], sb["item"]), *(tuple(a) for a in sb.get("also", []))]
        banner_jobs.append((targets, served.width, served.height, req))
        ff_reqs.append(req)

    # 3. 140 Chapter & Stage cards (4110-4250) + 137 Pre-battle Stage Titles (4076.0-136) via `stage_serif`
    by_wo1 = {tuple(r["wo1-x360"]): _resolve_text(r["texts"][0])
              for r in mapping.get("faces", {}).get("card", {}).get("rows", []) if "wo1-x360" in r}
    wo1_extra = wo1_card_texts(mapping, {"wave3": w3})

    serif_key_jobs: list[tuple[int, int, int, dict]] = []
    for edit in mapping.get("textures", []):
        entry = edit["entry"]
        item = edit.get("item", 0)
        text = None
        if 4110 <= entry <= 4149 and item == 0:
            text = _resolve_text(edit["rows"][0][0]["text"])
        elif 4150 <= entry <= 4189 and item == 1:
            text = _resolve_text(edit["draw"][0]["text"])
        elif 4191 <= entry <= 4250 and item == 0:
            if entry in wo1_extra:
                text = wo1_extra[entry]
            elif "wo1-x360" in edit and tuple(edit["wo1-x360"]) in by_wo1:
                text = by_wo1[tuple(edit["wo1-x360"])]
            elif "rows" in edit:
                text = _resolve_text(edit["rows"][0][0]["text"])
        if not text:
            continue
        found = _served_entry_and_key(pkg_cache, entries, entry, item)
        if found is None:
            continue
        served, g1t_key = found
        if served.getbbox() is None:
            continue
        req = {
            "family": "stage_serif",
            "asset": f"{entry}.{item}",
            "text": text,
            "profile": "card",
            "size": [served.width, served.height],
            "scale": HIRES_SCALE,
        }
        serif_key_jobs.append((g1t_key, served.width, served.height, req))
        ff_reqs.append(req)

    # 137 pre-battle stage titles (4076.0-136, matched by live G1T +4 key via HIRES_KEY_ENTRY)
    stage_names = [_resolve_text(n) for n in mapping.get("stage_names", {}).get("names", [])]
    if (entries / "4076.bin").exists():
        for k, text in enumerate(stage_names):
            found = _served_entry_and_key(pkg_cache, entries, 4076, k)
            if found is None:
                continue
            served, g1t_key = found
            if served.getbbox() is None:
                continue
            req = {
                "family": "stage_serif",
                "asset": f"4076.{k}",
                "text": text,
                "profile": "title",
                "size": [served.width, served.height],
                "scale": HIRES_SCALE,
            }
            serif_key_jobs.append((g1t_key, served.width, served.height, req))
            ff_reqs.append(req)

    ff_layers = _batch_ff_3x(ff_reqs)

    seen_keys: set[int] = set()
    for g1t_key, sw, sh, req in callout_jobs:
        if g1t_key in seen_keys:
            continue
        seen_keys.add(g1t_key)
        img, _ = ff_layers[lettering.key(req)]
        yield from _emit_cropped(HIRES_KEY_ENTRY, g1t_key, _pad_to_canvas(img, sw, sh), sw, sh)

    for targets, sw, sh, req in banner_jobs:
        img, _ = ff_layers[lettering.key(req)]
        art = _pad_to_canvas(img, sw, sh)
        for te, ti in targets:
            if _served_item(pkg_cache, entries, te, ti) is not None:
                yield from _emit_cropped(te, ti, art, sw, sh)

    for g1t_key, sw, sh, req in serif_key_jobs:
        if g1t_key in seen_keys:
            continue
        seen_keys.add(g1t_key)
        img, _ = ff_layers[lettering.key(req)]
        yield from _emit_cropped(HIRES_KEY_ENTRY, g1t_key, _pad_to_canvas(img, sw, sh), sw, sh)


def _preserve_pad_icon(art: Image.Image, served: Image.Image, item: int) -> Image.Image:
    """Composite the untouched original stock pad icon pixels onto the 3x text canvas (4079.14-16)."""
    src3 = served.resize((served.width * HIRES_SCALE, served.height * HIRES_SCALE), Image.Resampling.NEAREST)
    out = art.copy()
    opx = out.load()
    spx = src3.load()
    w3, h3 = min(out.width, src3.width), min(out.height, src3.height)
    for y3 in range(h3):
        y1 = y3 // HIRES_SCALE
        for x3 in range(w3):
            x1 = x3 // HIRES_SCALE
            if item == 14:
                keep = (x1 >= 35) or (y1 >= 7 and x1 >= 34) or (y1 >= 14 and x1 >= 33) or (y1 >= 15 and x1 >= 31) or (y1 >= 16)
            else:
                keep = x1 >= 28
            if keep:
                opx[x3, y3] = spx[x3, y3]
    return out


def wave4_hires_sheets(entries: Path, mapping: dict) -> Iterator[tuple]:
    """Yield Wave 4 hi-res sheets (ActionVec, Callig digits/labels, Pickups/VS bars/Bold HUD,
    HUD Gothic digits, Stock badges, Simple badges & PC keycaps, Kingdom emblems, VS titles,
    and all 192 Design D Character Officer banners & Dream cards via HIRES_OVERLAY)."""
    if words.DONORS is None:
        return

    raw_all = _raw_extra_specs()
    has_real_entries = (entries / "4079.bin").exists() or (entries / "4095.bin").exists() or (entries / "4063.bin").exists()
    if not has_real_entries:
        return
    pkg_cache: dict = {}
    t79 = _served_item(pkg_cache, entries, 4079, 175)
    has_real_4079 = t79 is not None and t79.getbbox() is not None

    ff_ext = words.resolved(raw_all.get("ff_extra", {}))
    raw_w4a = raw_all.get("wave4a", [])
    ff_reqs: list[dict] = []

    # Collect all Wave 4A FontForge jobs
    root_jobs: list[tuple[list[tuple[int, int]], int, int, dict, bool, dict]] = []
    key_jobs: list[tuple[int, int, int, dict, bool, dict]] = []

    if has_real_4079:
        # 1. ActionVec 4 banners (from wave4a action_fit entries)
        for raw_spec in raw_w4a:
            if raw_spec.get("kind") != "action_fit":
                continue
            spec = words.resolved(raw_spec)
            e, i = spec["entry"], spec["item"]
            served = _served_item(pkg_cache, entries, e, i)
            sw, sh = (served.width, served.height) if served is not None else tuple(spec.get("size", [512, 64]))
            req = {"family": "actionvec", "asset": f"{e}.{i}", "text": spec["text"], "scale": HIRES_SCALE}
            ff_reqs.append(req)
            root_jobs.append(([(e, i)], sw, sh, req, False, {}))

        # 2. Calligraphic digits (4079.31 Gold, 4079.30 Violet)
        for cd in ff_ext.get("callig_digits", []):
            e, i = cd["entry"], cd["item"]
            served = _served_item(pkg_cache, entries, e, i)
            if served is None:
                continue
            req = {"family": "callig_digits", "asset": cd["asset"], "text": _CALLIG_DIGITS_TEXT, "scale": HIRES_SCALE}
            ff_reqs.append(req)
            root_jobs.append(([(e, i)], served.width, served.height, req, False, {}))

        # 3. Calligraphic HUD labels (8 assets)
        for cl in ff_ext.get("callig_labels", []):
            e, i = cl["entry"], cl["item"]
            served = _served_item(pkg_cache, entries, e, i)
            if served is None:
                continue
            req = {"family": "callig_labels", "asset": cl["asset"], "text": cl["text"], "scale": HIRES_SCALE}
            ff_reqs.append(req)
            root_jobs.append(([(e, i)], served.width, served.height, req, False, {}))

        # 4. Pickups, VS Player Bars & Bold HUD badges (16 assets)
        for pb in ff_ext.get("pickups_bars", []):
            e, i = pb["entry"], pb["item"]
            served = _served_item(pkg_cache, entries, e, i)
            if served is None:
                continue
            req = {"family": "pickups_bars_hud", "asset": pb["asset"], "text": pb["text"], "scale": HIRES_SCALE}
            ff_reqs.append(req)
            root_jobs.append(([(e, i)], served.width, served.height, req, False, {}))

        # 5. HUD Gothic digit strips (9 assets, preserving slot 12 on 4079.52/53)
        for hg in ff_ext.get("hud_gothic", []):
            e, i = hg["entry"], hg["item"]
            served = _served_item(pkg_cache, entries, e, i)
            if served is None:
                continue
            req = {"family": "hud_gothic", "asset": hg["asset"], "scale": HIRES_SCALE}
            ff_reqs.append(req)
            opts = {"preserve_slot12": served} if hg.get("preserve_slot12") else {}
            root_jobs.append(([(e, i)], served.width, served.height, req, False, opts))

        # 6. Pure-text stock badges (8 unique + 4079.180 alias)
        for sb in ff_ext.get("stock_badges", []):
            e, i = sb["entry"], sb["item"]
            served = _served_item(pkg_cache, entries, e, i)
            if served is None:
                continue
            req = {"family": "stock_badges", "asset": sb["asset"], "text": sb["text"], "scale": HIRES_SCALE}
            ff_reqs.append(req)
            targets = [(e, i), *(tuple(a) for a in sb.get("also", []))]
            root_jobs.append((targets, served.width, served.height, req, False, {}))

        # 7. Simple geometric badges & PC keycaps (16 assets; 4079.00-16 use HIRES_KEY_ENTRY!)
        for sm in ff_ext.get("simple_badges", []):
            e, i = sm["entry"], sm["item"]
            found = _served_entry_and_key(pkg_cache, entries, e, i)
            if found is None:
                continue
            served, g1t_key = found
            req = {"family": "simple_badges", "asset": sm["asset"], "text": sm["text"], "scale": HIRES_SCALE}
            ff_reqs.append(req)
            opts = {"preserve_icon": (served, i)} if sm.get("preserve_icon") else {}
            if sm.get("use_g1t_key"):
                key_jobs.append((g1t_key, served.width, served.height, req, False, opts))
            else:
                root_jobs.append(([(e, i)], served.width, served.height, req, False, opts))

        # 8. Kingdom emblems, mode titles and their matching plates
        for emb in ff_ext.get("emblems", []):
            aid = emb["asset"]
            e_str, i_str = aid.split(".")
            e, i = int(e_str), int(i_str)
            req = {"family": emb.get("family", "emblems_vs"), "asset": aid,
                   "text": emb["text"], "scale": HIRES_SCALE}
            if "plate" in emb:
                # A title and its disc share the same word, with separate typesetting.
                pe, pi = map(int, emb["plate"].split("."))
                plate = _served_item(pkg_cache, entries, pe, pi)
                if plate is not None:
                    plate_req = dict(req, asset=emb["plate"])
                    ff_reqs.append(plate_req)
                    root_jobs.append(([(pe, pi)], plate.width, plate.height, plate_req, True, {}))
            if e in _ROOTS_ENTRIES:
                served = _served_item(pkg_cache, entries, e, i)
                if served is None:
                    continue
                ff_reqs.append(req)
                targets = [(e, i)]
                for al in emb.get("aliases", []):
                    ae, ai = (int(x) for x in al.split("."))
                    if _served_item(pkg_cache, entries, ae, ai) is not None:
                        targets.append((ae, ai))
                root_jobs.append((targets, served.width, served.height, req, emb["overlay"], {}))
                # Also emit greyed-out 3x overlay for 4077.15-19 and 4082.17-21!
                if emb["overlay"] and e == 4077 and 10 <= i <= 14:
                    grey_targets = []
                    for ge, gi in ((4077, i + 5), (4082, i + 7)):
                        if _served_item(pkg_cache, entries, ge, gi) is not None:
                            grey_targets.append((ge, gi))
                    if grey_targets:
                        root_jobs.append((grey_targets, served.width, served.height, req, True, {"greyed": True}))
            else:
                found = _served_entry_and_key(pkg_cache, entries, e, i)
                if found is None:
                    continue
                served, g1t_key = found
                ff_reqs.append(req)
                key_jobs.append((g1t_key, served.width, served.height, req, False, {}))

    # 9. Wave 4B: All 192 Character Officer banners (4063.0-95) and Dream cards (4095.0-95) via FontForge Design D
    # (174 native WO2 textures stay 100% untouched at 1x; 18 stock-only textures use surgical 1x restoration.)
    for cb in ff_ext.get("character_banners", []):
        e, i = cb["entry"], cb["item"]
        txt = "\n".join(cb["lines"])
        if e == 4095:
            served = _served_item(pkg_cache, entries, 4095, i)
            if served is None:
                continue
            req = {"family": "character_banners", "asset": f"4095.{i}", "text": txt, "scale": HIRES_SCALE}
            ff_reqs.append(req)
            root_jobs.append(([(4095, i)], served.width, served.height, req, True, {}))
        elif e == 4063:
            found = _served_entry_and_key(pkg_cache, entries, 4063, i)
            if found is None:
                continue
            served, g1t_key = found
            req = {"family": "character_banners", "asset": f"4063.{i}", "text": txt, "scale": HIRES_SCALE}
            ff_reqs.append(req)
            key_jobs.append((g1t_key, served.width, served.height, req, True, {}))

    ff_layers = _batch_ff_3x(ff_reqs) if ff_reqs else {}

    def finalize_art(req: dict, sw: int, sh: int, opts: dict) -> Image.Image:
        img, _ = ff_layers[lettering.key(req)]
        art = _pad_to_canvas(img, sw, sh)
        if "preserve_slot12" in opts:
            served = opts["preserve_slot12"]
            slot12 = served.crop((12 * 21, 0, 13 * 21, 32)).resize((21 * HIRES_SCALE, 32 * HIRES_SCALE), Image.Resampling.LANCZOS)
            art.paste(slot12, (12 * 21 * HIRES_SCALE, 0))
        if "preserve_icon" in opts:
            served, item_id = opts["preserve_icon"]
            art = _preserve_pad_icon(art, served, item_id)
        if opts.get("greyed"):
            art = greyed(art)
        return art

    for targets, sw, sh, req, overlay, opts in root_jobs:
        art = finalize_art(req, sw, sh, opts)
        for te, ti in targets:
            if _served_item(pkg_cache, entries, te, ti) is not None:
                yield from _emit_cropped(te, ti, art, sw, sh, overlay=overlay)

    seen_keys: set[int] = set()
    for g1t_key, sw, sh, req, overlay, opts in key_jobs:
        if g1t_key in seen_keys:
            continue
        seen_keys.add(g1t_key)
        art = finalize_art(req, sw, sh, opts)
        yield from _emit_cropped(HIRES_KEY_ENTRY, g1t_key, art, sw, sh, overlay=overlay)
