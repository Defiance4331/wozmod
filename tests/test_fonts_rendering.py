"""Font rendering regressions through public image interfaces."""

import os
import subprocess

import pytest

GEOMETRY = pytest.mark.skipif(os.environ.get("WOZMOD_FONT_GEOMETRY") != "1",
                              reason="set WOZMOD_FONT_GEOMETRY=1 for outline geometry checks")


def test_shadow_translation_cannot_wrap_pixels_onto_the_opposite_edge(run_font_python):
    actual = run_font_python("""
import json
import numpy as np
from wozmod.fonts.menu_effects import paint
fill = np.zeros((2, 4))
fill[0, 0] = fill[0, 3] = 1
image = paint(fill, lambda dilation: fill,
              {'fill': [255, 255, 255], 'shadow_offset': [1, 1],
               'shadow_fill': [20, 30, 40], 'shadow_alpha': .5}, 1, 1, 1)
print(json.dumps(image.tolist()))
""")
    assert actual == [
        [[255, 255, 255, 255], [0, 0, 0, 0], [0, 0, 0, 0], [255, 255, 255, 255]],
        [[0, 0, 0, 0], [20, 30, 40, 128], [0, 0, 0, 0], [0, 0, 0, 0]],
    ]


def test_latin_cli_cannot_change_the_drawn_cells_or_drop_a_slot(run_font_python):
    result = run_font_python("""
import hashlib,json,sys
from pathlib import Path
import subprocess
from PIL import Image
subprocess.run([sys.executable,'-m','wozmod.fonts.raster','latin.png','--px','24'],
               capture_output=True,text=True,check=True)
image = Image.open('latin.png')
print(json.dumps([list(image.size),hashlib.sha256(image.tobytes()).hexdigest()]))
""")
    assert result == [[2376, 24], "87858af86a1c382624913442dcddfb7c3ff1826739bb065cf6dd876b5986784b"]


def test_menu_batch_cli_cannot_drop_a_request_or_overwrite_its_neighbours(run_font_python):
    result = run_font_python("""
import hashlib,json,sys
from pathlib import Path
import subprocess
from PIL import Image
requests = [{'text':'A','style':'dark.controls'},
            {'text':'W','style':'dark.controls'}]
Path('requests.json').write_text(json.dumps(requests))
subprocess.run([sys.executable,'-m','wozmod.fonts.menu_batch','requests.json','out'],
               capture_output=True,text=True,check=True)
manifest = json.loads(Path('out/manifest.json').read_text())
rows = []
for row in manifest:
    image = Image.open(Path('out') / row['file'])
    rows.append([row['index'],row['file'],row['request'],
                 image.mode,list(image.size) == row['size'],
                 hashlib.sha256(image.tobytes()).hexdigest()])
print(json.dumps(rows))
""")
    assert [row[:5] for row in result] == [
        [0, "000000.png", {"text": "A", "style": "dark.controls"}, "RGBA", True],
        [1, "000001.png", {"text": "W", "style": "dark.controls"}, "RGBA", True],
    ]
    assert result[0][5] != result[1][5]


def test_unknown_style_cannot_silently_render_the_default_menu_face(run_font_python):
    result = run_font_python("""
import json, sys
from wozmod.fonts import menu
try:
    menu.render('Menu', 'dark.misspelling')
except ValueError as error:
    print(json.dumps({'error': str(error)}))
else:
    raise AssertionError('unknown style rendered')
""")
    assert result["error"] == "unknown menu style: 'dark.misspelling'"


@GEOMETRY
def test_stage_short_descender_does_not_leak_into_banner_or_wo1(run_font_python):
    """The old short cut must leave all three production faces at full depth."""
    result = run_font_python("""
import json, sys
import numpy as np
from wozmod.fonts import menu, wo1vec
def signature():
    font = wo1vec.make(only='gmW')
    points = [[(p.x,p.y,p.on_curve) for c in font[ord(ch)].foreground for p in c]
              for ch in 'gmW']
    font.close()
    return points
def letter(style, ch):
    recipe = dict(menu.STYLES[style], cap=20, width=1, scale=8,
                  ring=0, glow=0, fill=(0,0,0))
    recipe.pop('gradient', None)
    for field in ('shadow_offset', 'shadow_sigma', 'shadow_fill', 'shadow_alpha'):
        recipe.pop(field, None)
    image = menu.render(ch, recipe)
    alpha = np.asarray(image)[...,3]/255.
    rows = alpha.max(1)
    first, last = np.flatnonzero(rows>.1)[[0, -1]]
    baseline = image.info["baseline"]
    return np.asarray(image), [float(baseline-first-1+rows[first])/8, float(last+rows[last]-baseline)/8]
original = signature()
banner_before, _ = letter('banner.large', 'g')
short = menu.style_for('stage.stage')
short['axes']['descender'] = 0.5
menu.render('g', short)
full = [letter('banner.large', c)[1] for c in 'gjpqy']
stage = [letter('stage.stage', c)[1] for c in 'gjpqy']
banner_after, _ = letter('banner.large', 'g')
print(json.dumps(dict(wo1_unchanged=original==signature(),
                     banner_unchanged=bool(np.array_equal(banner_before,banner_after)),
                     full=full, stage=stage)))
""")
    assert result["wo1_unchanged"] and result["banner_unchanged"]
    # Match the crown of the g and all five tails within one raster pixel at 8x.
    assert result["stage"][0][0] == pytest.approx(result["full"][0][0], abs=1 / 8)
    for stage, full in zip(result["stage"], result["full"], strict=True):
        assert stage[1] == pytest.approx(full[1], abs=1 / 8)


def test_long_menu_label_widens_its_box_without_condensing_each_letter(run_font_python):
    result = run_font_python("""
import json, sys
import numpy as np
from wozmod.fonts import menu
st = dict(menu.STYLES['dark.pause'], fill=(0,0,0), track=0,
          cap=17.2, width=1, ring=0)
one = menu.render('H', st)
many = menu.render('H'*80, st)
def widths(image):
    alpha = np.asarray(image)[...,3]
    occupied = alpha.max(0)>0
    changes = np.diff(np.r_[False,occupied,False].astype(int))
    return np.flatnonzero(changes==-1)-np.flatnonzero(changes==1)
print(json.dumps(dict(one=widths(one).tolist(), many=widths(many).tolist(),
                     size=many.width, one_mass=float(np.asarray(one)[...,3].sum()),
                     mean_mass=float(np.asarray(many)[...,3].sum())/80)))
""")
    assert len(result["many"]) == 80
    # Native pixel support changes by one texel with phase. Integrated area
    # catches actual geometric condensation without requiring hinted phases.
    assert abs(result["mean_mass"] / result["one_mass"] - 1) < 0.002
    assert result["size"] > 1000


@GEOMETRY
def test_light_menu_i_cannot_keep_a_medium_weight_rectangular_dot(run_font_python):
    result = run_font_python("""
import json, sys
import numpy as np
from wozmod.fonts import menu
recipe = dict(menu.STYLES['dark.pause'], cap=20, width=1, scale=8, fill=(0,0,0))
def mass(gain):
    st = dict(recipe, axes=dict(recipe['axes'], pen=(gain,gain)))
    im = menu.render('i',st)
    dot = np.asarray(im)[:int(im.info['baseline']-20*8*.79),:,3]
    return float(dot.sum())
print(json.dumps({'ratio': mass(.65)/mass(1.)}))
""")
    assert abs(result["ratio"] - 0.65**2) < 0.02


@GEOMETRY
def test_lowercase_w_width_axis_cannot_widen_capital_W(run_font_python):
    result = run_font_python("""
import json, sys
import numpy as np
from wozmod.fonts import menu
recipe = menu.STYLES['dark.help']
def image(ch,gain):
    st = dict(recipe,axes=dict(recipe['axes'],lower_w_width=gain))
    return np.asarray(menu.render(ch,st))
print(json.dumps(dict(capital_same=bool(np.array_equal(image('W',1),image('W',1.3))),
                     small_widths=[image('w',g).shape[1] for g in (1,1.3)])))
""")
    assert result["capital_same"]
    assert result["small_widths"][1] > result["small_widths"][0]


def test_narrow_figure_one_cannot_change_the_digit_pitch(run_font_python):
    result = run_font_python("""
import json, sys
import numpy as np
from wozmod.fonts import menu
recipe = dict(menu.STYLES['sound.sound'],cap=17.2,width=1,track=0,
              fill=(0,0,0))
def pitch(text):
    a = np.asarray(menu.render(text,recipe))[...,3]/255.
    profile = a.sum(0)
    changes = np.diff(np.r_[False,profile>0,False].astype(int))
    spans = zip(np.flatnonzero(changes==1),np.flatnonzero(changes==-1))
    centres = [float((np.arange(lo,hi)*profile[lo:hi]).sum()/profile[lo:hi].sum())
               for lo,hi in spans]
    if len(centres)!=2: raise AssertionError('two separated figures expected')
    return centres[1]-centres[0]
print(json.dumps({'one':pitch('11'),'two':pitch('22')}))
""")
    assert abs(result["one"] - 18) < 0.02
    assert abs(result["two"] - 18) < 0.02


def test_figures_double_quote_cannot_collapse_its_blank_display_cell_before_plus(run_font_python):
    result = run_font_python("""
import json, sys
import numpy as np
from wozmod.fonts import menu
recipe = dict(menu.STYLES['rounded.figures'], scale=8, ring=0, sigma=0,
              fill=(0,0,0))
recipe.pop('bands')
alpha = np.asarray(menu.render('”+', recipe))[...,3]
profile = alpha.sum(0)
changes = np.diff(np.r_[False,profile>0,False].astype(int))
spans = list(zip(np.flatnonzero(changes==1),np.flatnonzero(changes==-1)))
if len(spans)!=3: raise AssertionError('two quote strokes and one plus expected')
centres = [float((np.arange(lo,hi)*profile[lo:hi]).sum()/profile[lo:hi].sum())/8
           for lo,hi in spans]
print(json.dumps({'quote_to_plus':centres[2]-(centres[0]+centres[1])/2}))
""")
    # Two 21-texel cells plus the symbol offsets.
    assert abs(result["quote_to_plus"] - 43.4951) < 0.15


@GEOMETRY
def test_italic_Y_overhang_cannot_push_the_following_u_away_at_the_baseline(run_font_python):
    result = run_font_python("""
import json, sys
import numpy as np
from wozmod.fonts import menu
recipe = dict(menu.STYLES['banner.small'],cap=17.2,width=1,scale=16,
              fill=(0,0,0),ring=0,glow=0)
def gap(slant):
    st = dict(recipe,axes=dict(recipe['axes'],slant=slant))
    image = menu.render('Yu',st)
    row = np.asarray(image)[int(image.info['baseline']-.75*16),:,3]/255.
    transitions = np.diff(np.r_[False,row>.1,False].astype(int))
    spans = list(zip(np.flatnonzero(transitions==1),np.flatnonzero(transitions==-1)))
    if len(spans)!=2: raise AssertionError('Y and u must remain separated')
    left = spans[1][0]+1-row[spans[1][0]]
    right = spans[0][1]-1+row[spans[0][1]-1]
    return float((left-right)/16)
print(json.dumps({'upright':gap(0),'italic':gap(.2)}))
""")
    assert abs(result["italic"] - result["upright"]) < 0.08


@GEOMETRY
def test_banner_outline_does_not_draw_dark_pixels_inside_neighboring_glyph_fill(run_font_python):
    """Closely set names retain their fill colours when the renderer paints purple edges."""
    result = run_font_python("""
import json, sys
import numpy as np
from PIL import Image, ImageFilter
from wozmod.fonts import menu
rows = []
for style in ('banner.small', 'banner.large'):
    st = dict(menu.STYLES[style], scale=4)
    for text in ('minimum', 'ammonium', 'mnmn'):
        outlined = menu.render(text, st)
        bare = menu.render(text, dict(st, ring=0, glow=0, sigma=0))
        core = bare.getchannel('A').point(lambda a: 255 if a >= 254 else 0).filter(ImageFilter.MinFilter(9))
        mask = Image.new('L', outlined.size)
        mask.paste(core, (round(outlined.info['pen']-bare.info['pen']),
                          round(outlined.info['baseline']-bare.info['baseline'])))
        pixels = np.asarray(outlined)
        on = np.asarray(mask)>0
        expected = Image.new('RGBA', outlined.size)
        expected.paste(bare, (round(outlined.info['pen']-bare.info['pen']),
                              round(outlined.info['baseline']-bare.info['baseline'])))
        difference = np.abs(pixels[:,:,:3].astype(int)-np.asarray(expected)[:,:,:3].astype(int))
        rows.append(dict(style=style, text=text, core=int(on.sum()),
                         dark=int((on & (difference.max(2)>1)).sum())))
print(json.dumps(rows))
""")
    assert all(row["core"] > 0 and row["dark"] == 0 for row in result), result


def test_the_games_width_table_is_the_spacing_of_the_current_font(run_font_python):
    # Catches a font edit that leaves the stored width table (latin_font.ADVANCES) stale, so the game steps by
    # widths spaced for the old letter shapes.
    result = run_font_python("""
import json
from wozmod.fonts import raster, side_spacing
from wozmod.runtime.latin_font import ADVANCES, OFFICIAL
spacing = side_spacing.font_spacing()
print(json.dumps({ch: [spacing[ch][0] if ch in spacing else OFFICIAL[i], ADVANCES[i]]
                  for i, ch in enumerate(raster.CHARS)}))
""")
    assert {ch: v for ch, v in result.items() if v[0] != v[1]} == {}


def test_pixel_aligned_strokes_keep_both_sides_of_the_outline(run_font_python):
    result = run_font_python("""
import json
import numpy as np
from wozmod.fonts import ff_core

mask = np.zeros((20, 20), dtype=np.float32)
mask[4:16, 4:16] = 1
mask[4, 4] = 0.5  # Only the corner is antialiased.
d = ff_core.subpixel_sdf(mask, scale=1)
print(json.dumps([d[10, 14:18].tolist(), d[14:18, 10].tolist()]))
""")
    assert result == [[-1.5, -0.5, 0.5, 1.5]] * 2


def test_concurrent_entries_draw_the_same_pixels_and_metrics_as_standalone_labels(font_python):
    """A previous style or a neighbour's reply must never change the next texture."""
    from wozmod.art import lettering
    from wozmod.workers import ordered_map

    def label(index):
        if index == 0:
            image, metrics = lettering.header("ALDER", 1, "wozmod.fonts.menu", "--style", "dark.camp",
                                              "--role", "purple")
        else:
            image, metrics = lettering.button("ALDER", 1, track=0.5)
        return image.size, image.tobytes(), metrics

    expected = [label(0), label(1)]

    @lettering.rendering_entry()
    def entry(first):
        return [label(first), label(1 - first), label(first)]

    for first, drawn in enumerate(ordered_map(entry, [0, 1], 2)):
        assert drawn == [expected[first], expected[1 - first], expected[first]]


def test_a_failed_label_aborts_its_entry_and_the_next_entry_can_render(font_python):
    from wozmod.art import lettering

    with pytest.raises(subprocess.CalledProcessError):
        with lettering.rendering_entry():
            lettering.button("ALDER", 1)
            lettering.header("ALDER", 1, "wozmod.fonts.menu", "--style", "missing")
    with lettering.rendering_entry():
        image, metrics = lettering.button("ALDER", 1)
    assert image.getbbox() and metrics["ink"][2] > metrics["ink"][0]
