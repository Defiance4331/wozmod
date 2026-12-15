"""The developer font comparison must distinguish sampling uncertainty from lost ink."""

from copy import deepcopy

import numpy as np
import pytest
from PIL import Image

from font_fidelity import compare, distance, fill, phase_errors, premult, shape, spans


def test_position_is_ignored_only_for_isolated_shape():
    mask = np.zeros((16, 16))
    mask[2:12, 3:6] = 1
    shifted = np.roll(mask, 2, axis=1)
    assert distance(mask, shifted) == pytest.approx(80)
    assert distance(shape(mask), shape(shifted)) == 0
    shifted[5:9, 5:8] = 0
    assert distance(shape(mask), shape(shifted)) > 0


def test_a_dark_outline_changes_the_composite_without_changing_the_light_ink():
    image = Image.new("RGBA", (5, 5), (255, 255, 255, 0))
    image.putpixel((2, 2), (255, 255, 255, 255))
    outlined = image.copy()
    outlined.putpixel((2, 3), (0, 0, 0, 128))
    assert distance(fill(image), fill(outlined)) == 0
    assert distance(premult(image), premult(outlined)) > 0
    assert not premult(image)[0, 0].any()


def test_touching_letters_are_one_span_and_must_not_be_split_by_guessing():
    assert spans(np.array([[0, 1, 1, 0, 1, 1, 1]])).tolist() == [[1, 3], [4, 7]]


def test_sampling_phases_cover_a_matching_grid_and_reject_missing_ink():
    mask = np.zeros((10, 10))
    mask[2:8, 2:4] = 1
    mask[2:4, 2:8] = 1

    def losses(candidate):
        image = Image.fromarray((candidate * 255).astype("uint8")).convert("RGBA")
        return phase_errors(
            shape(mask), image.resize((30, 30), Image.Resampling.NEAREST), 1
        )

    good = losses(mask)
    assert min(good) == 0 < max(good)
    broken = mask.copy()
    broken[:, 4:] = 0
    assert min(losses(broken)) > max(good)


def test_overlapping_phase_ranges_do_not_claim_a_winner_or_allow_lost_samples():
    baseline = dict(
        glyphs={"a": [5, 9], "b": [1, 3]},
        rows={},
        steps={},
        contours={},
        ambiguous=[],
        repeat_noise={},
    )
    candidate = deepcopy(baseline)
    candidate["glyphs"] = {"a": [3, 5], "b": [4, 5]}
    assert compare(baseline, candidate)["glyphs"] == {
        "a": "overlapping ranges",
        "b": "worse across phases",
    }
    del candidate["glyphs"]["b"]
    with pytest.raises(ValueError, match="coverage"):
        compare(baseline, candidate)


def test_crossbar_step_is_measured_at_the_outline_before_paint(run_font_python):
    from pathlib import Path

    result = run_font_python(
        """
import json, sys
sys.path.insert(0,sys.argv[1])
from font_fidelity import join_step

def step(x):
    edge = [(0,0), ("L",(5,0)), ("L",(5,2)), ("L",(x,2)), ("L",(x,4)), ("L",(0,4))]
    return join_step([edge], (0,0,5,4))

print(json.dumps([step(5),step(3.5)]))
""",
        Path(__file__).resolve().parents[1] / "tools",
    )
    assert result == [0, 1.5]


def test_identical_donor_texels_can_have_large_loss_away_from_native_phase():
    from font_fidelity import sampling_control

    image = Image.new("RGBA", (9, 12), (0, 0, 0, 255))
    image.paste((255, 255, 255, 255), (2, 3, 7, 5))
    losses = sampling_control(image)
    assert losses[0] == 0
    assert sum(v > 0 for v in losses) >= 6


def test_placed_phase_uses_the_label_origin_even_above_the_canvas():
    from font_fidelity import placed_phases

    assert placed_phases(list(range(9)), -2) == [3, 4, 5]
    assert placed_phases(list(range(9)), 5) == [6, 7, 8]


def test_better_average_cannot_hide_a_regression_in_one_styled_label():
    old = dict(
        glyphs={},
        rows={
            "a": dict(ink=10, alpha=10, rgba=10),
            "b": dict(ink=10, alpha=10, rgba=10),
        },
        steps={},
        contours={},
        ambiguous=[],
        repeat_noise={},
        donor_control={"a": [0, 3]},
    )
    new = deepcopy(old)
    new["rows"]["a"]["rgba"] = 1
    new["rows"]["b"]["rgba"] = 11
    assert compare(old, new)["worse_rows"] == {"ink": [], "alpha": [], "rgba": ["b"]}
    new["donor_control"]["a"][1] = 4
    with pytest.raises(ValueError, match="sampling control"):
        compare(old, new)


def test_aligned_glyph_scores_zero_on_exact_donor_and_flags_clustered_missing_ink():
    from font_fidelity import aligned_glyph

    mask = np.zeros((12, 10))
    mask[2:10, 2:4] = 1
    mask[2:4, 2:8] = 1
    donor = Image.fromarray((mask * 255).astype("uint8")).convert("RGBA")
    exact = aligned_glyph(mask, donor.resize((30, 36), Image.Resampling.NEAREST), 1.0)
    assert exact["soft"] == pytest.approx(0.0, abs=1e-6)
    assert exact["bin"] == pytest.approx(0.0, abs=1e-6)
    assert exact["max_red"] == 0 and exact["max_blue"] == 0

    broken = mask.copy()
    broken[2:4, 6:8] = 0
    candidate = Image.fromarray((broken * 255).astype("uint8")).convert("RGBA")
    bad = aligned_glyph(mask, candidate.resize((30, 36), Image.Resampling.NEAREST), 1.0)
    assert bad["soft"] > 10.0 and bad["bin"] > 10.0
    assert bad["max_red"] == 4 and bad["max_blue"] == 0


def test_count_notches_catches_subpixel_step_and_ignores_square_end():
    from font_fidelity import count_notches

    notched = [
        [
            (0, 0),
            ("L", (5, 0)),
            ("L", (5, 2)),
            ("L", (4.5, 2)),
            ("L", (4.5, 4)),
            ("L", (0, 4)),
            ("L", (0, 0)),
        ]
    ]
    square_end = [
        [(0, 0), ("L", (0.5, 0)), ("L", (0.5, 4)), ("L", (0, 4)), ("L", (0, 0))]
    ]
    assert count_notches(notched, 1.0) >= 1
    assert count_notches(square_end, 1.0) == 0


def test_placement_shifts_measures_signed_drift_and_rejects_merged_spans():
    from font_fidelity import placement_shifts

    donor = np.zeros((10, 20))
    donor[2:8, 2:5] = 1
    donor[2:8, 8:11] = 1
    shifted = np.roll(donor, 1, axis=1)
    result = placement_shifts(donor, shifted, 2)
    assert result["signed_mean_dx"] == pytest.approx(1.0)
    assert result["max_abs_dx"] == pytest.approx(1.0)
    assert result["dy"] == pytest.approx(0.0)
    merged = donor.copy()
    merged[2:8, 5:8] = 1
    assert placement_shifts(donor, merged, 2) is None


def test_neogrotesk_round_styles_have_clean_joins_zero_notches_and_flush_B():
    """Catches crossbar step regressions in e, protruding lower B bowl, and outline notches across all round styles."""
    from types import SimpleNamespace
    from font_fidelity import count_notches
    from wozmod.fonts import menu_styles, neogrotesk

    def _axes_from(style_dict):
        raw = style_dict.get("axes", {})
        return SimpleNamespace(
            pen=tuple(raw.get("pen", (0.95, 0.95))),
            w_width=raw.get("w_width", 1.34),
            lower_w_width=raw.get("lower_w_width", 1.14),
            m_width=raw.get("m_width", 1.20),
            x_height=raw.get("x_height", 1.0),
            descender=raw.get("descender", 1.0),
            construction=raw.get("construction", "squared"),
            g_form=raw.get("g_form", "single"),
        )

    ability_axes = _axes_from(menu_styles.STYLES["rounded.ability"])
    assert neogrotesk.params_for_axes(ability_axes) == neogrotesk.DEFAULT_PARAMS

    # Top and bottom bowls of B must align on the exact same right vertical line.
    b_outer = neogrotesk.build_glyph("B")[0]
    max_x = max(pt[0] for seg in b_outer[1:] for pt in seg[1:])
    ys_at_max_x = [seg[-1][1] for seg in b_outer[1:] if abs(seg[-1][0] - max_x) < 1e-4]
    assert any(y < neogrotesk.CAP * 0.45 for y in ys_at_max_x), "upper B bowl must reach right edge"
    assert any(y > neogrotesk.CAP * 0.55 for y in ys_at_max_x), "lower B bowl must reach right edge"

    cap_ms = 17.2
    x_scale = 1.0 / menu_styles.STYLES["rounded.ability"]["width"]
    for name, style in menu_styles.STYLES.items():
        axes = _axes_from(style)
        if axes.construction != "round":
            continue
        glyphs = neogrotesk.build_glyphs(
            neogrotesk.params_for_axes(axes),
            single_g=(axes.g_form == "single"),
            cap_target=cap_ms,
            x_scale=x_scale,
        )
        e_paths, e_box = glyphs["e"]
        assert len(e_paths) == 2, f"{name} e must have one outer contour and one counter"
        assert abs(e_paths[0][0][0] - e_box[2]) < 1e-4, f"{name} e crossbar start must sit flush on right wall"
        scale = style["cap"] / cap_ms
        notched = {ch: n for ch, (paths, _) in glyphs.items() if (n := count_notches(paths, scale)) > 0}
        assert not notched, f"{name} has notched glyphs: {notched}"
