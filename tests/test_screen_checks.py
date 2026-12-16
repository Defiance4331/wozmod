"""Layout assertions over screen JSON and capture PNGs, on synthetic input in tmp_path."""

from __future__ import annotations

from pathlib import Path

import pytest
import screen_checks as sc
from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]


def text(x, y, width, string="abc", caller="0x1"):
    return {"x": x, "y": y, "width": width, "text": string, "caller": caller}


def quad(key, x, y, w, h):
    return {"texture": key, "x": x, "y": y, "width": w, "height": h, "caller": "0x2", "count": 1}


def screen(texts=(), textures=()):
    return {"texts": list(texts), "textures": list(textures)}


def canvas(width=1280, bg=90):
    return Image.new("RGB", (width, width * 9 // 16), (bg, bg, bg))


def test_text_touching_a_quad_passes_and_one_pixel_of_overlap_fails():
    """Bug: `<=` in the intersection test flags a name that starts exactly where the thumbnail ends."""
    q = [quad("1.1", 107, 300, 42, 38)]
    assert sc.text_clear_of_quad(screen([text(149, 304, 100)], q), None, "1.1").ok
    c = sc.text_clear_of_quad(screen([text(148, 304, 100)], q), None, "1.1")
    assert not c.ok and c.numbers["hits"][0]["overlap_w"] == 1


def test_wrapped_second_line_counts_toward_the_text_rect():
    """Bug: rect height from one line only, so a wrapped line that lands on the next block goes unseen."""
    one = screen([text(549, 413, 500, "a"), text(549, 451, 800, "b")])
    two = screen([text(549, 413, 500, "a\nb"), text(549, 451, 800, "c")])
    assert sc.text_clear_of_text(one, {"caller": "0x1"}).ok is True
    assert not sc.text_clear_of_text(two, {"match": "^a"}, {"match": "^c"}).ok


def test_one_text_drawn_by_two_callers_is_not_its_own_overlap():
    """Bug: the runtime logs each text twice (draw site and wrapper); pairing them reports a false collision."""
    s = screen([text(10, 10, 100, "same", "0xa"), text(10, 10, 100, "same", "0xb")])
    assert sc.text_clear_of_text(s, None, allow_empty=True).ok
    assert len(sc.select_texts(s)) == 1


def test_selector_that_matches_nothing_fails_unless_allowed():
    """Bug: a wrong caller on the wrong screen passes every layout check vacuously."""
    s = screen([text(0, 0, 10)], [quad("1.1", 0, 0, 5, 5)])
    assert not sc.text_clear_of_quad(s, {"caller": "0xnone"}, "1.1").ok
    assert not sc.text_clear_of_quad(s, None, "9.9").ok
    assert sc.text_clear_of_quad(s, {"caller": "0xnone"}, "1.1", allow_empty=True).ok


def test_quad_key_wildcard_and_identical_quad_rows_count_once():
    """Bug: a duplicated quad row doubles the hits; `key.*` must cover every member of a package."""
    s = screen([], [quad("4064.5", 0, 0, 1, 1), quad("4064.5", 0, 0, 1, 1), quad("4064.7", 5, 0, 1, 1), quad("4065.5", 0, 0, 1, 1)])
    assert len(sc.select_quads(s, "4064.*")) == 2


def test_text_past_the_edge_is_reported_with_the_excess():
    """Bug: narration drawn as one long line passes when only x is compared to the edge."""
    c = sc.text_within_edge(screen([text(360, 507, 2565)]), None)
    assert not c.ok and c.numbers["worst_over"] == 2565 + 360 - 1280
    assert sc.text_within_edge(screen([text(200, 507, 1080)]), None).ok


def test_text_is_measured_against_the_panel_drawn_on_its_rows():
    """Bug: a list is measured against one fixed edge (the other text mode's panel), or by its start only, so a count
    one pixel past the panel this mode draws passes; a box by the same caller on other rows must not hold it."""
    panel = {"x": 307, "y": 140, "width": 203, "height": 261, "caller": "0x533305", "count": 1}
    lower = {"x": 0, "y": 500, "width": 1280, "height": 100, "caller": "0x533305", "count": 1}
    shown = lambda width, y=195: {"texts": [text(408, y, width)], "boxes": [panel, lower]}
    assert sc.text_within_box(shown(102), None, "0x533305").ok  # ends on the panel's right edge, 510
    c = sc.text_within_box(shown(103), None, "0x533305")
    assert not c.ok and c.numbers["outside"][0]["right_end"] == 511
    assert not sc.text_within_box(shown(102, y=420), None, "0x533305").ok
    assert not sc.text_within_box(shown(102), None, "0x999").ok


def test_the_weapon_rows_pips_are_measured_against_the_frame_that_holds_the_row():
    """Bug: a list whose frame did not grow with the wider weapon row keeps its names inside the frame while the pips
    hang 50 px outside it, so a names-only check passes the overflow; a pip of another caller must not count."""
    frame = {"x": 232, "y": 252, "width": 366, "height": 390, "caller": "0x584375", "count": 1}
    pip = lambda x, caller="0x59518b": {**quad("4079.81", x, 308, 14, 14), "caller": caller}
    shown = lambda *pips: {"texts": [], "boxes": [frame], "textures": list(pips)}
    assert sc.quad_within_box(shown(pip(584)), "4079.81", "0x584375").ok  # ends on the frame's right edge, 598
    c = sc.quad_within_box(shown(pip(585)), "4079.81", "0x584375")
    assert not c.ok and c.numbers["outside"][0]["right_end"] == 599
    assert sc.quad_within_box(shown(pip(584), pip(900, "0x1")), "4079.81", "0x584375", caller="0x59518b").ok
    assert not sc.quad_within_box(shown(pip(584)), "4079.81", "0x999").ok


def test_a_box_past_either_safe_edge_fails_and_only_named_full_width_art_is_exempt():
    """Bug: the weapon card at 627, 645 wide, ends at 1272, inside the 1280 screen but 56 past the safe edge 1216;
    the old screen-edge check passed it. A box starting left of 64 breaks the same rule on the other side."""
    def box(x, width, caller="0x5955c8"):
        return {"x": x, "y": 160, "width": width, "height": 224, "caller": caller, "count": 1}
    c = sc.box_within_safe_area({"boxes": [box(560, 645), box(627, 645), box(56, 400, "0x5951f3")]})
    assert not c.ok and c.numbers["outside"] == [{"caller": "0x5955c8", "x": 627, "right": 1272},
                                                 {"caller": "0x5951f3", "x": 56, "right": 456}]
    assert sc.box_within_safe_area({"boxes": [box(64, 1152)]}).ok  # both edges exactly on the safe area
    assert sc.box_within_safe_area({"boxes": [box(560, 645), box(0, 1280, "0x58d319")]}).ok  # the backdrop
    assert not sc.box_within_safe_area({"boxes": [box(0, 1280, "0x999")]}).ok  # any other full-width box
    assert not sc.box_within_safe_area({"boxes": [box(0, 1280, "0x58d319")]}).ok  # nothing left to check


def test_a_text_past_either_safe_edge_fails():
    """Bug: a battle notice centred in its 1224 lane runs x 28..1252, and a Dream summary ends at 1218, past the safe
    area's 1216; the screen-edge check passed both."""
    assert sc.text_within_safe_area({"texts": [text(64, 527, 1152)]}, None).ok  # both edges exactly on it
    c = sc.text_within_safe_area({"texts": [text(28, 527, 1224), text(980, 408, 238)]}, None)
    assert not c.ok and c.numbers["outside"] == [{"text_at": (28, 527), "right_end": 1252},
                                                 {"text_at": (980, 408), "right_end": 1218}]


def test_a_name_one_px_off_the_inset_in_its_own_row_plate_fails():
    """Bug: the officer lists draw names 7 in and the weapon rows 11 in, against the 10 of section 4; or the check
    measures from the list's frame (drawn by the same caller, further left) instead of the row's own plate."""
    def plate(x, y, width=321, caller="0x595b10"):
        return {"x": x, "y": y, "width": width, "height": 38, "caller": caller, "count": 1}
    frame = plate(496, 100, 337, "0x595b10") | {"height": 400}  # the list's frame around the rows, same caller
    rows = [plate(504, 120), plate(504, 162)]
    shown = lambda *names: {"texts": list(names), "boxes": [frame, *rows]}
    assert sc.text_inset(shown(text(514, 128, 90), text(514, 170, 90)), None, "0x595b10").ok
    c = sc.text_inset(shown(text(514, 128, 90), text(511, 170, 90)), None, "0x595b10")
    assert not c.ok and c.numbers["off"] == [{"text_at": (511, 170), "inset": 7}]
    assert not sc.text_inset(shown(text(515, 128, 90)), None, "0x595b10").ok  # 11 in
    assert not sc.text_inset(shown(text(514, 600, 90)), {"caller": "0x1"}, "0x595b10").ok  # on no plate
    unlogged = {"texts": [text(511, 182, 124)], "boxes": [plate(482, 140, 321, "0x595ace") | {"height": 402}]}
    assert not sc.text_inset(unlogged, None, "0x595ace", plate_x=22).ok  # 29 into the frame: 7 into the plate
    assert sc.text_inset(unlogged | {"texts": [text(514, 182, 124), text(100, 182, 50)]}, None, "0x595ace",
                         plate_x=22).ok  # with no selector, only the texts on the frame


def test_squished_text_is_measured_by_its_ink_not_its_reported_width():
    """Bug: the JSON width is taken before the lane squish, so a name squished to end at its lane edge fails
    the lane and the thumbnail checks; trimming must still see a name that is really drawn under the thumbnail."""
    img = canvas(1920)
    d = ImageDraw.Draw(img)
    d.rectangle((300, 760, 300 + 449, 775), fill=(240, 240, 240))  # layout (200,500): ink 300 layout px wide
    reported = screen([text(200, 500, 500)], [quad("1.1", 520, 495, 60, 40)])  # pre-squish width 500 reaches the quad
    assert not sc.text_within_edge(reported, None, edge=520).ok and not sc.text_clear_of_quad(reported, None, "1.1").ok
    c = sc.text_within_edge(reported, None, edge=505, img=img)
    assert c.ok and c.numbers["right_ends"] == [500] and c.numbers["reported_ends"] == [700]
    assert sc.text_clear_of_quad(reported, None, "1.1", img=img).ok
    d.rectangle((300, 760, 300 + 449 + 300, 775), fill=(240, 240, 240))  # unsquished: the ink runs on to the quad
    assert not sc.text_clear_of_quad(reported, None, "1.1", img=img).ok


def test_ink_false_judges_a_typed_out_page_by_its_reported_width():
    """Bug: a narration page captured mid-reveal shows only its first word, so ink-based trimming passes a
    page whose full text runs past the edge."""
    img = canvas(1920)
    ImageDraw.Draw(img).rectangle((300, 760, 449, 775), fill=(240, 240, 240))  # only the start is drawn yet
    page = screen([text(200, 507, 1200)])
    assert sc.text_within_edge(page, None, edge=942, img=img).ok  # the trimmed ink ends at 300
    c = sc.text_within_edge(page, None, edge=942, img=img, ink=False)
    assert not c.ok and c.numbers["right_ends"] == [1400]


def test_text_position_flags_the_prompt_bar_that_slid_and_honours_the_tolerance():
    """Bug: the bar ending at 1184 (the old build) passes because only `x` is read, or a 1 px tolerance is read as exclusive."""
    bar = {"caller": "0x55dfd8"}
    fixed = screen([text(1007, 652, 185, caller="0x55dfd8")])
    old = screen([text(999, 652, 185, caller="0x55dfd8")])
    assert sc.text_position(fixed, bar, y=652, right=1192).ok
    c = sc.text_position(old, bar, y=652, right=1192)
    assert not c.ok and c.numbers["bad"] == [{"x": 999, "y": 652, "right": 1184}]
    assert sc.text_position(screen([text(1007, 653, 186, caller="0x55dfd8")]), bar, y=652, right=1192).ok  # 1 px off
    assert not sc.text_position(screen([text(1007, 654, 185, caller="0x55dfd8")]), bar, y=652).ok


def test_quad_position_flags_the_skill_squares_left_at_the_old_x_and_a_condensed_label():
    """Bug: squares drawn at 886 (the X360 lane) or a label condensed to 56 px pass, because quads are never measured
    or only the first of a row is."""
    row = [quad("4079.82", 1014, 300, 24, 24), quad("4079.82", 1014, 340, 24, 24)]
    assert sc.quad_position(screen(textures=row), "4079.82", x=1014).ok
    c = sc.quad_position(screen(textures=row[:1] + [quad("4079.82", 886, 340, 24, 24)]), "4079.82", x=1014)
    assert not c.ok and c.numbers["bad"] == [{"x": 886, "y": 340, "width": 24, "height": 24}]
    grid = [quad("4079.82", x, y, 14, 14) for x in (1014, 1029) for y in (160, 175)]
    assert sc.quad_position(screen(textures=grid), "4079.82", left=1014).ok
    assert not sc.quad_position(screen(textures=[dict(q, x=q["x"] - 128) for q in grid]), "4079.82", left=1014).ok
    assert not sc.quad_position(screen(textures=[quad("4079.83", 500, 300, 56, 20)]), "4079.83", width=96).ok
    assert sc.quad_position(screen(textures=[quad("4079.83", 500, 300, 97, 20)]), "4079.83", width=96).ok  # 1 px tol
    # A plain box by its caller (the battle notice's bar), not another caller's box of the right height.
    bars = {"boxes": [{"x": 0, "y": 484, "width": 1224, "height": 86, "caller": "0x550e8f"},
                      {"x": 0, "y": 498, "width": 1224, "height": 58, "caller": "0x1"}]}
    assert not sc.quad_position(bars, box="0x550e8f", height=58).ok
    assert sc.quad_position(bars, box="0x550e8f", height=86).ok


def test_line_count_bounds_use_newlines():
    """Bug: CONDITIONS wrapping to two lines goes unnoticed when width alone is compared."""
    s = screen([text(0, 0, 50, "a\nb")])
    assert not sc.line_count(s, None, max=1).ok
    assert sc.line_count(s, None, max=2).ok


def test_cjk_is_flagged_but_pad_button_glyphs_are_not():
    """Bug: a range that swallows the private-use button icons flags every prompt bar; one that skips kana misses leftovers."""
    kana, kanji, wide = chr(0x30c6), chr(0x6f22), chr(0xff21)
    bad = screen([text(0, 0, 9, kana), text(0, 9, 9, kanji), text(0, 18, 9, wide), text(0, 27, 9, "OK")])
    c = sc.no_cjk(bad)
    assert not c.ok and [b["at"] for b in c.numbers["bad"]] == [(0, 0), (0, 9), (0, 18)]
    assert sc.no_cjk(screen([text(0, 0, 9, "Yew  Elm")])).ok


def test_text_ink_is_looked_for_at_capture_scale():
    """Bug: reading the rect at layout coordinates on a 1.5x capture finds the empty top-left and calls drawn text invisible."""
    img = canvas(1920)
    ImageDraw.Draw(img).rectangle((300, 750, 600, 770), fill=(240, 240, 240))  # layout (200,500)+
    s = screen([text(200, 500, 200)])
    assert sc.text_has_ink(s, img, None).ok
    assert not sc.text_has_ink(screen([text(700, 500, 200)]), img, None).ok  # same size rect elsewhere: nothing


def test_label_ink_on_the_quad_edge_fails_and_a_gap_passes():
    """Bug: comparing the wrong column (x instead of x-1, or outside against outside) misses a label cut at its quad."""
    s = screen([], [quad("4064.5", 100, 100, 200, 40)])
    cut, ok = canvas(), canvas()
    ImageDraw.Draw(cut).rectangle((250, 105, 299, 135), fill=(0, 0, 0))   # touches x=299, the last column
    ImageDraw.Draw(ok).rectangle((250, 105, 290, 135), fill=(0, 0, 0))    # ends 8 px short
    c = sc.ink_clear_of_quad_edge(s, cut, "4064.5")
    assert not c.ok and c.numbers["quads"][0]["cut_rows"] == 31
    assert sc.ink_clear_of_quad_edge(s, ok, "4064.5").ok


def test_hint_ink_is_measured_where_it_is_drawn_against_its_strip_body():
    """Bug: the runtime moved a camp hint's quad after its strip was drawn, so the first letters sat on the strip's
    fade while the logged quad still lay on the body. The check must measure the ink in the capture, words and all,
    and not take in dark scenery running through the strip's faded end."""
    hint = dict(quad("4060.2", 650, 88, 548, 28), caller="0x53326a")
    s = {"texts": [], "textures": [hint], "boxes": [{"x": 650, "y": 87, "width": 572, "height": 30,
                                                     "caller": "0x533234", "count": 1}]}

    def drawn(first):  # words at 1.5x from layout x `first` to 1175, 8 apart, and dark hair, one lock through the fade
        img = canvas(1920, bg=200)
        d = ImageDraw.Draw(img)
        d.rectangle((round(520 * 1.5), 100, round(560 * 1.5), 200), fill=(40, 40, 40))
        d.rectangle((round(636 * 1.5), 100, round(644 * 1.5), 200), fill=(40, 40, 40))  # through the strip's fade
        x = first
        while x < 1175:
            d.rectangle((round(x * 1.5), 138, round(min(x + 60, 1175) * 1.5) - 1, 166), fill=(58, 58, 58))
            x += 68
        return img

    good = sc.ink_within_strip(s, drawn(654), "4060.*")
    assert good.ok and good.numbers["strips"][0]["ink"] == pytest.approx([654, 1175], abs=1)  # one capture px
    assert good.numbers["strips"][0]["padding"] == pytest.approx([22, 71], abs=1)
    moved = sc.ink_within_strip(s, drawn(610), "4060.*")
    assert not moved.ok and moved.numbers["strips"][0]["ink"][0] == pytest.approx(610, abs=1)


def test_strip_fade_keeps_its_gap_from_the_page_title_ink():
    """Bug: the title gap measured from the hint's ink instead of the strip's visible start (its fade under the
    title's last letter passes), or dark scenery in the rest of the title's quad read as the title's ink."""
    hint = dict(quad("4060.10", 600, 88, 576, 28), caller="0x53326a")
    title = quad("4060.33", 149, 52, 556, 56)

    def drawn(title_end):  # two title words (18 apart) ending at `title_end`, scenery near the title quad's end
        img = canvas(1920, bg=200)
        d = ImageDraw.Draw(img)
        for x0, x1 in ((200, 380), (398, title_end)):
            d.rectangle((round(x0 * 1.5), 90, round(x1 * 1.5) - 1, 125), fill=(10, 10, 10))
        d.rectangle((round(680 * 1.5), 80, round(700 * 1.5), 128), fill=(40, 40, 40))
        d.rectangle((round(605 * 1.5), 138, round(1175 * 1.5) - 1, 166), fill=(58, 58, 58))  # hint ink
        return img

    s = {"texts": [], "textures": [hint, title], "boxes": [{"x": 600, "y": 87, "width": 600, "height": 30,
                                                            "caller": "0x533234", "count": 1}]}
    clear = sc.ink_within_strip(s, drawn(568), "4060.*", title="4060.33")  # visible start 582: 14 clear
    assert clear.ok and clear.numbers["strips"][0]["title_ink_end"] == pytest.approx(568, abs=1)
    under = sc.ink_within_strip(s, drawn(575), "4060.*", title="4060.33")  # ink 30 clear, fade 7 clear
    assert not under.ok and under.numbers["strips"][0]["title_gap"] == pytest.approx(7, abs=1)


def _plate(img, box, ink):
    d = ImageDraw.Draw(img)
    d.rectangle((box[0], 440, box[1], 520), fill=(10, 10, 10))
    d.rectangle((ink[0], 462, ink[1], 480), fill=(240, 240, 240))


def test_name_centre_is_measured_against_the_dark_box_and_overflow_fails():
    """Bug: centring against the text rect instead of the ink/box, or ignoring ink that spills past the plate."""
    s = screen([text(300, 460, 200)])
    centred, shifted, spill = canvas(), canvas(), canvas()
    _plate(centred, (200, 600), (300, 500))
    _plate(shifted, (200, 600), (230, 430))
    _plate(spill, (200, 450), (300, 500))
    c = sc.text_centred_in_box(s, centred, None)
    assert c.ok and c.numbers["texts"][0]["box"] == (200, 600)
    assert not sc.text_centred_in_box(screen([text(230, 460, 200)]), shifted, None).ok
    o = sc.text_centred_in_box(s, spill, None)
    assert not o.ok and o.numbers["texts"][0]["gap_r"] < 0


class Driver:
    def __init__(self, tmp_path, fail_route=None, wait_ok=True):
        self.tmp, self.fail_route, self.wait_ok, self.log = tmp_path, fail_route, wait_ok, []

    def route(self, name, **kw):
        self.log.append(("route", name, kw))
        if name == self.fail_route:
            raise RuntimeError("stuck")

    def keys(self, names):
        self.log.append(("keys", names))

    def notice(self, text):
        self.log.append(("notice", text))

    def wait(self, cond):
        self.log.append(("wait", cond))
        return self.wait_ok

    def screen(self):
        return screen([text(10, 10, 40, "a\nb")], [])

    def capture(self):
        self.log.append(("capture",))
        path = self.tmp / "cap.png"
        canvas().save(path)
        return path


SPEC = [
    {"name": "one", "route": "r1", "assert": [{"kind": "line_count", "max": 1}]},
    {"name": "two", "route": "r2", "assert": [{"kind": "text_has_ink", "text": {"caller": "0x1"}}]},
]


def test_runner_reports_each_screen_and_a_failed_route_does_not_stop_the_rest(tmp_path):
    """Bug: an exception in one route aborts the table, or the capture path is dropped from image checks."""
    d = Driver(tmp_path, fail_route="r1")
    rows = sc.run_spec(SPEC, d)
    assert [(r.screen, r.assertion, r.ok) for r in rows] == [("one", "reach", False), ("two", "text_has_ink", False)]
    assert rows[0].capture is None and rows[1].capture == str(tmp_path / "cap.png")


def test_spawn_row_passes_only_when_that_many_more_troops_stand_near_the_player(tmp_path):
    """Bug: the row compares the near count itself to the troops asked, so troops already fighting near the player
    pass a spawn that put none there, or it trusts the runtime's own spawned count."""
    replies = iter([
        {"asked": 50, "spawned": 52, "near_before": 20, "near_after": 72},  # placed where asked
        {"asked": 50, "spawned": 52, "near_before": 60, "near_after": 62},  # reported, but not near the player
        {"asked": 50, "spawned": 26, "near_before": 0, "near_after": 60},  # the stage ran out of squads
    ])
    d = Driver(tmp_path)
    d.spawn = lambda count: next(replies)
    spec = [{"name": f"s{i}", "route": "battle", "spawn": 50} for i in range(3)]
    assert [(r.screen, r.assertion, r.ok) for r in sc.run_spec(spec, d)] == [
        ("s0", "spawn", True), ("s1", "spawn", False), ("s2", "spawn", False)]


def test_runner_skips_the_capture_when_no_assertion_reads_pixels_and_stops_on_wait_timeout(tmp_path):
    """Bug: capturing for every screen slows a tour; running assertions on a screen that never appeared reports false numbers."""
    d = Driver(tmp_path)
    rows = sc.run_spec([SPEC[0]], d)
    assert not rows[0].ok and rows[0].numbers["lines"] == [2] and ("capture",) not in d.log
    late = Driver(tmp_path, wait_ok=False)
    rows = sc.run_spec([{**SPEC[0], "wait": {"caller": "0x1"}}], late)
    assert [(r.assertion, r.ok) for r in rows] == [("wait", False)]


def test_runner_presses_a_screens_keys_and_posts_its_notices_after_its_route_and_before_reading_it(tmp_path):
    """Bug: the keys or the notice are dropped or sent before the route, so every gallery stop reads the first
    artwork and the calibration notice is posted outside the battle; one notice's text is posted letter by letter;
    a list's next notice is posted before the screen's wait finds the one before it on screen, so the second
    replaces the first before its bar was drawn."""
    wait = {"caller": "0x1"}
    d = Driver(tmp_path)
    sc.run_spec([{**SPEC[0], "keys": ["Right", "Down"], "notice": "nnn", "wait": wait}], d)
    assert d.log[1:] == [("keys", ["Right", "Down"]), ("notice", "nnn"), ("wait", wait)]
    d = Driver(tmp_path)
    sc.run_spec([{**SPEC[0], "notice": ["two rows", "one row"], "wait": wait}], d)
    assert d.log[1:] == [("notice", "two rows"), ("wait", wait), ("notice", "one row"), ("wait", wait)]


def test_spec_loader_rejects_unknown_kinds_and_keys_and_accepts_every_committed_spec(tmp_path):
    """Bug: a typo'd assertion kind or key is silently skipped, so the check never runs."""
    for body in ('[[screen]]\nname="a"\nroute="r"\n[[screen.assert]]\nkind="nope"\n',
                 '[[screen]]\nname="a"\nroute="r"\nrout="x"\n',
                 '[[screen]]\nname="a"\nroute="r"\npress=["Return"]\n'):
        p = tmp_path / "bad.toml"
        p.write_text(body, encoding="utf-8")
        with pytest.raises(ValueError):
            sc.load_spec(p)
    for p in (REPO / "data" / "checks").glob("*.toml"):
        assert sc.load_spec(p)


def test_spec_loader_refuses_a_caller_inside_the_runtime_dll(tmp_path):
    """Bug: a spec selects text by a runtime DLL address, which moves with every build, so the
    check matches nothing on the next build instead of measuring the screen."""
    p = tmp_path / "dll.toml"
    p.write_text('[[screen]]\nname="a"\nroute="r"\n[[screen.assert]]\nkind="line_count"\nmax=1\n'
                 'text={caller="0x680051e3"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="inside the runtime DLL"):
        sc.load_spec(p)


def test_a_banner_name_is_selected_by_its_plate_and_an_overhead_tag_crossing_the_row_is_not():
    # Catches the banner check reading an overhead officer tag that drifts across the banner's row (it failed with
    # the tag's right end, 1064), or picking up the dialog text elsewhere on screen.
    s = {**screen([text(964, 307, 239, "Name"), text(164, 470, 702, "dialog"), text(875, 288, 191, "Tag above"),
                   text(691, 332, 191, "Tag left")], []),
         "boxes": [{"x": 894, "y": 303, "width": 28, "height": 35, "caller": "0x5501dd", "count": 1}]}
    assert [t["text"] for t in sc._texts(s, {"on_plate": "0x5501dd|0x55006b"})] == ["Name"]
    assert sc._texts(s, {"on_plate": "0x550211"}) == []


def text_line(letters):
    """A 1080p capture of one text line at layout (100, 100): each letter a dark block (x, width, bottom row)
    on a light plate, 28 capture px tall from row 162; the screen JSON for it."""
    img = Image.new("RGB", (1920, 1080), (240, 240, 240))
    d = ImageDraw.Draw(img)
    for x, w, bottom in letters:
        d.rectangle((x, 162, x + w - 1, bottom - 1), fill=(40, 40, 40))
    return screen([text(100, 100, 220, "abcdefgh")], []), img


def test_a_bold_stem_among_regular_ones_is_reported_and_a_one_pixel_difference_is_not():
    # Catches the bold "n": one letter's stems drawn 3 px where the line's are 2 (a 50% jump). A 4 px stem among
    # 3 px ones looks the same to the user and must pass, or every line of today's text fails.
    regular = [(160 + 20 * i, 3, 190) for i in range(8)]
    s, img = text_line(regular[:4] + [(240, 5, 190)] + regular[5:])
    c = sc.text_stems_even(s, img, None)
    assert not c.ok and c.numbers["lines"][0]["odd"] == [5]
    s, img = text_line(regular[:4] + [(240, 4, 190)] + regular[5:])
    assert sc.text_stems_even(s, img, None).ok


def test_a_letter_off_the_line_is_reported_and_a_descender_is_not():
    # Catches the raised "iz": letters ending a pixel or two above or below the rest. A g or p hangs below on
    # purpose and must pass.
    on = [(160 + 20 * i, 10, 190) for i in range(8)]
    s, img = text_line(on[:3] + [(220, 10, 192)] + on[4:])
    c = sc.text_on_one_line(s, img, None)
    assert not c.ok and c.numbers["lines"][0]["off"] == [2.0]
    s, img = text_line(on[:3] + [(220, 10, 197)] + on[4:])
    assert sc.text_on_one_line(s, img, None).ok


def test_a_border_running_under_the_text_does_not_join_its_letters():
    # Catches the prompt bar's bottom border, inside the text's rect, joining every letter into one run, so the
    # line has no letters to judge and a low letter goes unreported.
    on = [(160 + 20 * i, 10, 190) for i in range(8)]
    s, img = text_line(on[:3] + [(220, 10, 192)] + on[4:])
    ImageDraw.Draw(img).rectangle((140, 193, 480, 194), fill=(180, 180, 180))  # a faint border in the rect, under the text
    c = sc.text_on_one_line(s, img, None)
    assert not c.ok and c.numbers["lines"][0]["off"] == [2.0]


def test_a_caption_line_is_checked_centred_by_the_width_table_not_by_a_fixed_start():
    # Catches a centring check pinned to a start x worked out with old letter widths: it fails a correctly centred
    # line once the widths change, and passes an off-centre one that happens to start there.
    from wozmod.runtime.latin_font import ADVANCES
    order = [chr(c) for c in range(0x20, 0x7E)]
    line = "Opening Movie [02Two]"
    width = sum(ADVANCES[order.index(c)] * 28 // 24 for c in "Opening Movie Two")  # a 28 px cell, each rounded down
    centred = screen([text(640 - width // 2, 616, 0, line, "0x56a116")], [])
    shifted = screen([text(640 - width // 2 + 9, 616, 0, line, "0x56a116")], [])
    assert sc.text_position(centred, {"caller": "0x56a116"}, centre=640, cell=28).ok
    assert not sc.text_position(shifted, {"caller": "0x56a116"}, centre=640, cell=28).ok
    assert not sc.text_position(centred, {"caller": "0x56a116"}, centre=640).ok  # measured at the wrong cell


def test_a_summary_is_checked_at_its_letter_cell_not_by_how_many_lines_it_fills():
    # Catches a site drawn at a smaller cell than the stock one: its lines still fit the column, and how many lines a
    # summary fills depends on the letter widths, so only the width the game reports at the cell can tell.
    from wozmod.runtime.latin_font import ADVANCES
    order = [chr(c) for c in range(0x20, 0x7E)]
    lines = ["Mm Mm Mm", "ii"]
    width = {cell: max(sum(ADVANCES[order.index(c)] * cell // 24 for c in line) for line in lines) for cell in (21, 24)}
    stock = screen([text(980, 408, width[24], "\n".join(lines))])
    smaller = screen([text(980, 408, width[21], "\n".join(lines))])
    assert sc.text_cell(stock, None, cell=24).ok
    assert not sc.text_cell(smaller, None, cell=24).ok


def test_a_dream_summary_condenses_into_its_lane_only_when_its_lines_cannot_fit():
    # Catches a check that ignores the lane's fallback either way: one that still asks the full width of a summary the
    # runtime must condense (it needs more than 7 lines at the lane), or one that lets a summary that fits be condensed.
    from wozmod.runtime.latin_font import width
    from wozmod.runtime.text_lanes import lane
    word, dream = "Mmmmmmmmm", lane("dream")  # two do not fit the lane, so each word takes a line
    pair = f"{word} {word}"
    assert width(word, 24) < dream.width < width(pair, 24)
    fits = "\n".join([word] * dream.lines)
    too_long = "\n".join([pair] * ((dream.lines + 2) // 2))  # drawn from the runtime's wider wrap
    cell = lambda shown, w: sc.text_cell(screen([text(980, 408, w, shown)]), None, cell=24, lane="dream").ok
    assert cell(fits, width(word, 24)) and not cell(fits, width(word, 24) - 8)
    assert cell(too_long, dream.width - 3) and not cell(too_long, width(pair, 24))


@pytest.mark.parametrize("size, area", [((3440, 1440), (440, 0, 2560, 1440)), ((1920, 1200), (0, 60, 1920, 1080)),
                                        ((3840, 2160), (0, 0, 3840, 2160))])
def test_checks_measure_the_centred_16_9_area_of_a_wider_or_taller_capture(size, area):
    """Bug: an ultrawide or 16:10 capture is measured from its corner, so every rect lands one bar off."""
    x, y, w, h = area
    img = Image.new("RGB", size, (0, 0, 0))
    ImageDraw.Draw(img).rectangle((x, y, x + w - 1, y + h - 1), fill=(90, 90, 90))
    cropped = sc.layout_area(img)
    assert cropped.size == (w, h) and cropped.getextrema() == ((90, 90),) * 3


def test_borderless_fails_when_its_device_is_full_screen():
    """Bug: borderless reached the display setup as mode 2, read as full screen, so the device was exclusive and
    Alt+Tab minimised the game."""
    full_screen_device = "display: device windowed\r\ndisplay: reset windowed 0x00000001\r\n"
    windowed_device = "display: device windowed 0x00000001\r\ndisplay: reset windowed 0x00000001\r\n"
    assert not sc.device_matches_mode(full_screen_device, "[display]\nmode=borderless\n").ok
    assert sc.device_matches_mode(windowed_device, "[display]\nmode=borderless\n").ok
    assert sc.device_matches_mode("display: device windowed\r\n", "[display]\nmode=fullscreen\n").ok


def test_lips_follow_voice_needs_a_stalled_line_and_none_off_its_voice():
    """Bugs: the check passes a run where no voiced line stalled (op 16 never reached the game, or the scene had no
    voice), so it proves nothing; or it misses a line whose mouths ended off their voice."""
    stalled = "lip test: stalled the game 1 s into voice id 0x00000b75\r\n"
    off = "lips off their voice: id B75, start gap 0.0, end drift -2.9 lip frames\r\n"
    assert sc.lips_follow_voice("ready\r\n" + stalled + stalled.replace("b75", "b76"), "").numbers == {
        "stalled": ["00000b75", "00000b76"], "off": []}
    assert sc.lips_follow_voice(stalled, "").ok
    assert not sc.lips_follow_voice("ready\r\n", "").ok
    assert not sc.lips_follow_voice(stalled + off, "").ok


def test_a_centred_page_is_checked_at_the_y_of_its_own_line_count():
    """Bug: the narration box is checked at one y whatever its line count (the runtime centres the lines on y 531),
    or a page one line over its box passes. Oracle: cell 24 and pitch 36 by hand, centred on 531, half way between
    the stretched panel's edge lines (438.4 + 26 and 619.7 - 23): 4 lines start at 531 - (24 + 3 * 36) // 2 = 465,
    3 lines at 483."""
    page = lambda y, lines: screen([text(160, y, 900, "\n".join(["a"] * lines), caller="0x561111")])  # noqa: E731
    assert sc.text_box(page(465, 4), "narration", ink=False).ok
    assert sc.text_box(page(483, 3), "narration", ink=False).ok
    assert not sc.text_box(page(483, 4), "narration", ink=False).ok
    assert not sc.text_box(page(447, 5), "narration", ink=False).ok


def test_specs_require_an_unambiguous_observation_and_a_real_check(tmp_path):
    screen = '[[screen]]\nname="a"\nroute="menu"\n'
    checked = screen + '[[screen.assert]]\nkind="line_count"\nmax=1\n'
    spec = tmp_path / "check.toml"
    for source in ("", "[[screens]]\n", screen, checked * 2, checked.replace("max", "maximum")):
        spec.write_text(source, encoding="utf-8")
        with pytest.raises(ValueError):
            sc.load_spec(spec)
