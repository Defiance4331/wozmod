"""Regression tests for the FontForge-authored outline renderer, batch CLI, recipe integration, and substrates."""
from __future__ import annotations

import hashlib
import importlib
import json
import struct

import pytest
from PIL import Image

from wozmod.art import build, imaging, lettering
from wozmod.art.bundle import read_bundle
from wozmod.formats.textures import G1T_TEXTURE_HEADER, PIXEL_FORMAT_DXT5, G1tTexture

renderer = importlib.import_module("wozmod.art.render")


def test_reversed_counters_do_not_fill_in_under_nonzero_winding(run_font_python):
    """A counter wound like its outer contour disappears in nonzero consumers of the exported face."""
    mismatches = run_font_python("""
import json
import cairo
from wozmod.fonts import ff_core as fc

def append(ctx, family, glyph):
    if family == "simple_badges":
        fc.draw_simple_paths(ctx, glyph)
    else:
        if isinstance(glyph, dict):
            glyph = glyph["outline"] if "outline" in glyph else glyph["contours"]
        fc.draw_contours(ctx, glyph)

def masks_agree(family, glyph):
    ctx = cairo.Context(cairo.RecordingSurface(cairo.CONTENT_ALPHA, None))
    append(ctx, family, glyph)
    x, y, right, bottom = ctx.path_extents()
    if right == x or bottom == y:
        return True  # space

    def draw(ctx):
        ctx.translate(-x, -y)
        append(ctx, family, glyph)

    # Fit each outline to a specimen cell regardless of the master's units per em.
    side = 128
    scale = side / max(right - x, bottom - y)
    masks = [fc.raster_a8(side, side, draw, scale=scale, even_odd=rule) for rule in (False, True)]
    return (masks[0] == masks[1]).all()

bad = []
for path in sorted(fc.OUTLINES_DIR.glob("*.json")):
    data = fc.load_outline_data(path.stem)
    tables = data.get("faces") or data.get("cuts") or {k: data[k] for k in data if k.endswith("glyphs")}
    assert tables, path
    for name, face in tables.items():
        for char, glyph in face.get("glyphs", face).items():
            if not masks_agree(path.stem, glyph):
                bad.append([path.stem, name, char])
print(json.dumps(bad))
""")
    assert mismatches == []


def test_chapter_zero_has_parallel_sides_before_line_slant(run_font_python):
    """Fitting the mirrored letter fragments made the bottom of the zero wider than its top."""
    widths = run_font_python("""
import json
import numpy as np
from wozmod.fonts import ff_core as fc

data = fc.load_outline_data("menusans_ff")
glyph = data["cuts"]["chapters"]["0"]["outline"]
unit = data["units_per_design_unit"]
def draw(ctx):
    ctx.translate(0, 24)
    ctx.scale(1 / unit, -1 / unit)
    fc.draw_contours(ctx, glyph)

mask = fc.raster_a8(60, 80, draw)
# The middle third of the cap lies between the shoulders of the bowl.
def span(row):
    ink = np.flatnonzero(row > 0.5)
    return [int(ink[0]), int(ink[-1])]
print(json.dumps([span(mask[3 * (24 - y)]) for y in (8, 14)]))
""")
    assert widths[0] == widths[1]


def test_extended_strip_keeps_the_donor_rows_and_uses_the_hires_master_below(letters, tmp_path, monkeypatch):
    """The 1x extension used mirrored fragments even when the 3x digit had been corrected."""
    from synthetic import g1t
    from wozmod.formats.textures import parse_g1t

    def texture(power, value):
        return parse_g1t(g1t((PIXEL_FORMAT_DXT5, 7, power, bytes([value]) * (128 << power))))

    def draw(requests, keep):
        [request] = requests
        assert request["asset"] == "4079.159"
        return [(Image.new("RGBA", (384, 3072), "white"), {})]

    from wozmod.art import hires_extra

    specs = tmp_path / "specs.json"
    specs.write_text(json.dumps({"wave2": [{"entry": 4079, "item": 159, "kind": "menusans_fit",
                                            "lines": [{"text": "0"}]}]}), encoding="utf-8")
    monkeypatch.setattr(hires_extra, "EXTRA_SPECS", specs)
    letters(None, ff=draw)
    edit = next(row for row in json.loads(build.MAPPING.read_text(encoding="utf-8"))["textures"]
                if (row["entry"], row.get("item")) == (4079, 159))
    source, target = texture(9, 17), texture(10, 0).textures[0]
    result = build.payload(target, edit, {("wo2-x360", 13): {159: source}}, None)
    split = 8 * 35 * target.width  # eight donor bands at one DXT5 byte per texel
    white = target.encode_rgba(Image.new("RGBA", (128, 1024), "white").tobytes())
    assert result == source.textures[0].payload[:split] + white[split:]


def test_english_plates_survive_under_the_overlay_without_stock_text_erasure():
    """Filling holes left by stock lettering blurred the disc and left fragments in the swirls."""
    from synthetic import g1t
    from wozmod.art.vector import expanded
    from wozmod.formats.textures import parse_g1t, parse_texture_package

    recipes = json.loads(build.MAPPING.read_text(encoding="utf-8"))["textures"]
    # The fourth faction uses the short form from the first disc.
    for entry, first, power, sources in (
        (4081, 27, 7, [(("wo2-x360", 15), 27)]),
        (4098, 1, 8, [(("wo2-x360", 28), i) for i in range(1, 5)]),
        (4077, 10, 8, [(("wo2-x360", 12), i) if i != 9 else (15, 8) for i in range(6, 11)]),
        (4082, 12, 8, [(("wo2-x360", 16), i) if i != 11 else (20, 11) for i in range(8, 13)]),
    ):
        count = len(sources)
        edits = [step for edit in recipes for at, step in expanded(edit)
                 if at == entry and first <= step["item"] < first + count]

        def member(value):
            return g1t((PIXEL_FORMAT_DXT5, power, power, bytes([value]) * (1 << (power * 2))))

        blank = member(0)
        package = (blank + bytes(-len(blank) % 2048)) * (first + count)
        donors = {"mapping": {}}
        expected = []
        for i, (key, index) in enumerate(sources):
            source = parse_g1t(member(i + 1))
            donors.setdefault(key, {})[index] = source
            expected.append(source.textures[0].payload)
        served = parse_texture_package(build.edited_entry(package, edits, donors))
        assert [it.g1t.textures[0].payload for it in served.items[first:]] == expected, entry


def test_pure_numpy_edt_and_blur_preserve_analytic_distance_and_energy(run_font_python):
    """Bug: transposed row/column indices in `edt_2d` shift rim distances asymmetrically, or
    `gaussian_blur` / `fft_convolve_same` drops energy or shifts kernel center by 1 px."""
    result = run_font_python("""
import json, math
import numpy as np
from wozmod.fonts import ff_core as fc

# Analytic 2D EDT against two known feature pixels at (3, 5) and (12, 17)
mask = np.ones((20, 24), dtype=bool)
mask[3, 5] = False
mask[12, 17] = False
dist, iy, ix = fc.edt_2d(mask)
max_err = 0.0
for y in range(20):
    for x in range(24):
        d_exact = min(math.hypot(y - 3, x - 5), math.hypot(y - 12, x - 17))
        max_err = max(max_err, abs(float(dist[y, x]) - d_exact))
        assert not mask[iy[y, x], ix[y, x]]

# Impulse center & total mass for gaussian_blur and fft_convolve_same
imp = np.zeros((21, 21), dtype=np.float32)
imp[10, 10] = 1.0
g = fc.gaussian_blur(imp, 2.0)
k = np.zeros((5, 5), dtype=np.float64)
k[2, 2] = 0.5
k[1, 2] = k[3, 2] = k[2, 1] = k[2, 3] = 0.125
c = fc.fft_convolve_same(imp, k)
print(json.dumps({
    "edt_max_err": max_err,
    "blur_peak": [int(v) for v in np.unravel_index(np.argmax(g), g.shape)],
    "blur_sum": float(g.sum()),
    "conv_center": float(c[10, 10]),
    "conv_neighbor": float(c[9, 10]),
}))
""")
    assert result["edt_max_err"] < 1e-5
    assert result["blur_peak"] == [10, 10]
    assert abs(result["blur_sum"] - 1.0) < 1e-4
    assert abs(result["conv_center"] - 0.5) < 1e-5
    assert abs(result["conv_neighbor"] - 0.125) < 1e-5


def test_ff_batch_preserves_order_and_rejects_unknown_family(run_font_python):
    """Bug: `ff_batch` drops or reorders requests across families, or silently accepts an unknown family."""
    result = run_font_python("""
import json, subprocess, sys
from pathlib import Path
from PIL import Image

reqs = [
    {"family": "hud_gothic", "asset": "4060.28", "scale": 3},
    {"family": "simple_badges", "asset": "4079.149", "text": "1P", "scale": 3},
]
Path("reqs.json").write_text(json.dumps(reqs), encoding="utf-8")
subprocess.run([sys.executable, "-m", "wozmod.fonts.ff_batch", "reqs.json", "out"], capture_output=True, check=True)
manifest = json.loads(Path("out/manifest.json").read_text(encoding="utf-8"))
sizes = [list(Image.open(Path("out") / row["file"]).size) for row in manifest]

Path("bad.json").write_text(json.dumps([{"family": "nonexistent_face"}]), encoding="utf-8")
bad = subprocess.run([sys.executable, "-m", "wozmod.fonts.ff_batch", "bad.json", "out_bad"], capture_output=True)
print(json.dumps({"count": len(manifest), "indices": [r["index"] for r in manifest], "sizes": sizes, "bad_rc": bad.returncode}))
""")
    assert result["count"] == 2
    assert result["indices"] == [0, 1]
    assert all(w > 0 and h > 0 for w, h in result["sizes"])
    assert result["bad_rc"] != 0


def test_ff_request_roundtrips_through_lettering_recipe_without_leaking_text(tmp_path, monkeypatch, letters):
    """Bug: `render.write_recipe` writes raw `text` for `kind='ff'` requests into `lettering.json`, or
    `render.render` drops/rejects valid `ff` requests when packing `lettering.zip`."""
    source = tmp_path / "text.json"
    source.write_text(json.dumps({"banner": "TEST LABEL"}), encoding="utf-8")
    monkeypatch.setattr(renderer, "TEXT_SOURCES", (source,))
    recipe = tmp_path / "recipe.json"
    monkeypatch.setattr(renderer, "RECIPE", recipe)
    req = {
        "kind": "ff",
        "family": "stage_serif",
        "asset": "4076.0",
        "text": "TEST LABEL",
        "profile": "title",
        "size": [512, 64],
        "scale": 3,
    }
    trace = tmp_path / "trace"
    trace.mkdir()
    ident = lettering.key(req)
    (trace / f"{ident}.json").write_text(json.dumps(req), encoding="utf-8")
    (trace / f"{ident}.pixels").touch()

    assert renderer.write_recipe([trace]) == 1
    assert "TEST LABEL" not in recipe.read_text(encoding="utf-8")

    observed = []

    def fake_ff(requests):
        observed.extend(requests)
        return [(Image.new("RGBA", (12, 6), (200, 180, 100, 255)), {"size": [12, 6], "ink": [0, 0, 12, 6]})
                for _ in requests]

    letters(None, native=lambda r: [], serif=lambda r: [], action=lambda r: [], ff=fake_ff, outlines=lambda _: b"o")
    bundle = tmp_path / "letters.zip"
    renderer.render(bundle, jobs=1)
    layers, _ = read_bundle(bundle, hashlib.sha256(recipe.read_bytes()).hexdigest())
    assert ident in layers
    assert observed == [{k: v for k, v in req.items() if k != "kind"}]


def test_psp_clut_decode_roundtrip_and_rejects_bad_header():
    """Bug: `psp_dream_portraits` miscomputes palette/row offsets or accepts a corrupt CLUT header."""
    w, h = 4, 2
    pixels = bytes([0, 1, 2, 3, 3, 2, 1, 0])
    palette = bytearray(1024)
    colors = [(10, 20, 30, 255), (40, 50, 60, 128), (70, 80, 90, 0), (200, 150, 100, 179)]
    for idx, rgba in enumerate(colors):
        palette[idx * 4 : idx * 4 + 4] = bytes(rgba)
    tex = struct.pack("<6HI", 0x1002, 1, 1, 1024, w, h, len(pixels)) + pixels + bytes(palette)
    # Member-9 style table: count=1, offset=8
    blob = struct.pack("<II", 1, 8) + tex
    decoded = imaging.psp_dream_portraits(blob, [0])[0]
    assert decoded.size == (w, h)
    assert [decoded.getpixel((x, 0)) for x in range(w)] == colors
    assert [decoded.getpixel((x, 1)) for x in range(w)] == list(reversed(colors))

    bad = struct.pack("<6HI", 0x9999, 1, 1, 1024, w, h, len(pixels)) + pixels + bytes(palette)
    with pytest.raises(ValueError, match="unsupported PSP CLUT header"):
        imaging.decode_psp_clut(bad, 0)


def test_restore_dream_card_and_officer_banner_preserve_untouched_bands_and_alpha_cap():
    """Bug: `restore_dream_card` leaks edits outside rows 123..174 or leaves alpha above the 179 plateau;
    or `restore_officer_banner` alters protected portrait columns 0..167."""
    # Synthetic 196x196 Dream card with opaque title ink in rows 140..155
    stock_card = Image.new("RGBA", (196, 196), (40, 50, 60, 179))
    stock_card.paste((240, 240, 240, 255), (70, 140, 126, 156))
    ref_card = Image.new("RGBA", (196, 196), (40, 50, 60, 179))
    psp_portrait = Image.new("RGBA", (196, 196), (90, 110, 130, 255))
    recipe_card = {
        "map": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0],
        "color": [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]],
    }
    restored_card = imaging.restore_dream_card(stock_card, psp_portrait, ref_card, recipe_card)
    assert restored_card.crop((0, 0, 196, 120)).tobytes() == stock_card.crop((0, 0, 196, 120)).tobytes()
    assert restored_card.crop((0, 175, 196, 196)).tobytes() == stock_card.crop((0, 175, 196, 196)).tobytes()
    assert restored_card.getchannel("A").getextrema()[1] == 179
    assert restored_card.getpixel((98, 148)) == (90, 110, 130, 179)

    # Synthetic 336x112 Officer banner with title polygon on the right side
    stock_banner = Image.new("RGBA", (336, 112), (80, 100, 140, 255))
    stock_banner.paste((250, 250, 250, 255), (220, 70, 260, 95))
    sky = Image.new("RGBA", (336, 112), (80, 100, 140, 255))
    recipe_banner = {"contours": [[[218, 68], [262, 68], [262, 97], [218, 97]]]}
    restored_banner = imaging.restore_officer_banner(stock_banner, 94, recipe_banner, sky, None)
    assert restored_banner.crop((0, 0, 168, 112)).tobytes() == stock_banner.crop((0, 0, 168, 112)).tobytes()
    assert restored_banner.getpixel((240, 82))[0] < 140  # white ink replaced by sky


def test_banner_payload_preserves_untouched_dxt5_blocks():
    """Bug: `build.payload` re-encodes untouched 4x4 DXT5 blocks on officer banners, causing generational BC3 loss
    on the untouched left portrait half, or copies the wrong block index when row/column indices are transposed."""
    w, h = 64, 8
    blocks = (w // 4) * (h // 4)
    # Build a valid DXT5 texture where left blocks have distinct sentinel bytes and right block holds white lettering
    before = Image.new("RGBA", (w, h), (30, 60, 90, 255))
    before.paste((240, 240, 240, 255), (56, 4, 64, 8))
    hdr = G1T_TEXTURE_HEADER.pack(0x10, PIXEL_FORMAT_DXT5, 0x36, 0)
    raw_dxt = G1tTexture(0, 0, 8 + blocks * 16, 1, PIXEL_FORMAT_DXT5, w, h, 0, hdr + b"\x00" * (blocks * 16)).encode_rgba(before.tobytes())
    # Stamp distinct sentinel bytes into block (bx=0, by=0) which is well outside the right-side erase box
    mut = bytearray(raw_dxt)
    mut[:16] = b"\x00\x00\x00\x00\x00\x00\x00\x00\x1f\x00\x00\x00\xaa\xaa\xaa\xaa"
    tex = G1tTexture(0, 0, 8 + len(mut), 1, PIXEL_FORMAT_DXT5, w, h, 0, hdr + bytes(mut))
    donor_tex = G1tTexture(0, 0, 8 + len(raw_dxt), 1, PIXEL_FORMAT_DXT5, w, h, 0, hdr + raw_dxt)
    donors = {
        ("wo2-x360", 3): {0: type("G", (), {"textures": [donor_tex]})()},
        ("moz", 4063): {0: type("G", (), {"textures": [donor_tex]})()},
    }
    edit = {
        "entry": 4063,
        "item": 99,
        "texture": 0,
        "banner": {
            "erase": [56, 4, 64, 8],
            "badge": {"wo2-x360": [3, 0, 0], "against": [4063, 0, 0], "box": [56, 0, 64, 4]},
        },
    }
    out = build.payload(tex, edit, donors, None)
    assert out[:16] == bytes(mut[:16])
    assert out[-16:] != bytes(mut[-16:])
