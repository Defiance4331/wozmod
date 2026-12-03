"""The route library through its interface: the screen table, fingerprints, plans and check visit orders."""

from __future__ import annotations

import tomllib
from itertools import pairwise
from pathlib import Path

import pytest
import routes


def test_every_screen_plans_a_connected_path_to_every_other_and_to_the_menu():
    """Bugs: a mistyped screen name in an edge leaves a screen unreachable or a planned path broken; a new screen
    routed with no way back fails a check whose order visits it before another screen (the Z talk pages once left
    results-discard unreachable)."""
    names = set(routes.SCREENS)
    assert {n for edge in routes.EDGES for n in edge[:2]} == names
    wrong = []
    for start in names:
        for target in names - {"boot"} | {"menu"}:
            try:
                path = routes.plan(start, target)
            except ValueError:
                if target not in {"title", "attract-demo"}:  # nothing returns to the title or the demo it plays
                    wrong.append((start, target, "no route"))
                continue
            nodes = [start] + [edge[1] for edge in path]
            if not (all(a[1] == b[0] for a, b in pairwise(path)) and (not path or path[0][0] == start)
                    and (nodes[-1].startswith("menu@") if target == "menu" else nodes[-1] == target)):
                wrong.append((start, target, nodes))
    assert not wrong, wrong
    # the tour's own keys: Up Up from STORY MODE, then Return, reach the options
    assert [edge[1] for edge in routes.plan("boot", "options")] == ["title", "menu@story", "menu@option", "options"]


def test_fingerprint_matches_textures_callers_and_exclusions():
    """Bugs: a fingerprint's alternatives, exclusions or extra texture read the wrong way round, so a route waits for a
    screen that is up or stops on its neighbour."""
    seen = {"texts": [{"x": 100, "text": "a", "caller": "0x1"}, {"x": 250, "text": "b", "caller": "0x2"}],
            "textures": [{"texture": "4085.6"}, {"texture": "4080.0"}]}
    assert routes.shows(seen, {"texture": "4085.6"})
    assert routes.shows(seen, {"texture": "4085.5|4085.6"})  # the other boot's wheel art: the tour must not time out
    assert not routes.shows(seen, {"texture": "4085.5|4085.7"})
    assert not routes.shows(seen, {"texture": "4085.6", "without": "4080.0"})
    assert not routes.shows(seen, {"texture": "4085.6", "without": "4081.0|4080.0"})  # any listed texture rules it out
    assert routes.shows(seen, {"texture": "4085.6", "with": "4080.0"})  # a screen told apart by an extra texture
    assert not routes.shows(seen, {"texture": "4085.6", "with": "4081.0"})
    assert routes.shows(seen, {"caller": "0x2"}) and not routes.shows(seen, {"caller": "0x9"})
    assert routes.shows(seen, {"x": 250}) and not routes.shows(seen, {"x": 251})
    # a panel's texture stays drawn once opened; the screen is told from the course screen by a text it hides
    assert routes.shows(seen, {"texture": "4085.6", "without_caller": "0x9"})
    assert not routes.shows(seen, {"texture": "4085.6", "without_caller": "0x2"})
    assert routes.shows(seen, {"any": [{"texture": "4081.0"}, {"caller": "0x1"}]})  # either fingerprint


def test_every_committed_check_names_a_route_screen():
    """Bug: a route name misspelled in a check file fails only at run time, as an unreachable screen."""
    for spec in (Path(__file__).resolve().parents[1] / "data/checks").glob("*.toml"):
        for screen in tomllib.loads(spec.read_text(encoding="utf-8"))["screen"]:
            assert screen["route"] in routes.SCREENS or screen["route"] == "menu", (spec.name, screen["name"])


def test_route_fingerprints_tell_the_screens_apart_that_share_textures():
    """Bug: story-select known by the texture of one cursor column times the route out when the cursor sits
    in the other; the match-settings panel's textures stay drawn after Escape, so only a hidden text ends it."""
    def drawn(*textures, callers=()):
        return {"textures": [{"texture": t} for t in textures], "texts": [{"caller": c, "x": 0} for c in callers]}

    screens = routes.SCREENS
    # Bug: story-select is not recognised when the cursor is on a middle row (Wei), which draws 4082.1 and neither
    # 4082.0 nor 4082.4. Frames read from run 2026-11-19_1245-route-fix-rows (the cursor texture beside the common ones).
    common = ["4082.10", "4082.28", "4082.30", "4079.102"]
    for cursor in ("4082.0", "4082.1", "4082.2", "4082.3", "4082.4"):
        assert routes.shows(drawn(cursor, *common), screens["story-select"]), cursor
    camp = drawn("4060.39", "4060.33", "4079.102")
    assert not routes.shows(camp, screens["story-select"])
    panel, course = drawn("4098.11"), drawn("4098.11", callers=["0x5a6774"])
    assert routes.shows(panel, screens["vs-team-select"]) and not routes.shows(course, screens["vs-team-select"])
    assert routes.shows(course, screens["vs-course"]) and not routes.shows(panel, screens["vs-course"])


def test_check_visits_the_nearest_screen_next_and_a_dead_end_last(monkeypatch):
    """Bugs: screens visited in spec order send a route back to the main menu between neighbours; a screen with no
    way out (the discard page here, with its way out cut) is visited before screens that still need the menu."""
    monkeypatch.setattr(routes, "EDGES", [e for e in routes.EDGES if e[:2] != ("results-discard", "save-prompt")])
    pick = lambda start, names: [sc["name"] for sc in routes.order_screens([{"name": n, "route": n} for n in names], start)]
    # from the options: game-settings and options-controller are one or three edges away, vs-course is 5 edges
    assert pick("options", ["vs-course", "game-settings", "options-controller"]) == [
        "game-settings", "options-controller", "vs-course"]
    assert pick("menu@story", ["results-discard", "vs-course", "game-settings"])[-1] == "results-discard"
    # the discard page is as near as the pause menu here and first in spec order, yet it has no way out (cut above)
    assert pick("battle", ["results-discard", "pause"]) == ["pause", "results-discard"]
    assert pick(None, ["vs-course", "game-settings"]) == ["vs-course", "game-settings"]  # position unknown: spec order
    assert pick("options", ["vs-course", "no-such-screen", "game-settings"]) == ["game-settings", "vs-course", "no-such-screen"]


def test_check_orders_a_screen_that_needs_a_stage_through_the_scenario_select():
    """Bug: a screen needing stage 5 is checked on the stage an earlier screen loaded, because the route
    from inside the battle never passes the scenario select that picks the stage."""
    legs = lambda at, loaded, battle: routes.check_legs(at, loaded, "briefing", battle, None)
    assert legs("pause", 40, 45)[0][0] == "dream-select"
    assert legs("pause", 45, 45)[0] == ["briefing"] and legs("pause", 40, None)[0] == ["briefing"]  # the stage it has
    assert legs("menu@dream", None, 45)[3] == 45  # the route plays the stage the screen names
    assert legs("pause", 40, 45)[3] == 45
    # a story chapter's battle fires its script itself, rather than through a Dream battle
    assert routes.check_legs("menu@story", None, "story-battle", 35, 56)[0] == ["story-battle"]
    screens = [{"name": "a", "route": "briefing", "battle": 45}, {"name": "b", "route": "pre-battle"},
               {"name": "c", "route": "pre-battle", "battle": 45}]
    # a loads stage 45; c is next to it on that stage, b (stage 40) goes back to the scenario select, so it comes last
    assert [sc["name"] for sc in routes.order_screens(screens, "menu@dream")] == ["a", "c", "b"]


def test_fingerprint_lines_tells_a_two_line_caption_from_a_one_line_one():
    """Bug: a caller-only fingerprint matches the single-line captions that fill most of a battle opening, so a
    route to the two-line caption stops at the first one."""
    caption = lambda text: {"textures": [], "texts": [{"caller": "0x49dace", "x": 0, "text": text}]}
    two = {"caller": "0x49dace", "lines": 2}
    assert routes.shows(caption("one\ntwo"), two) and not routes.shows(caption("one"), two)
    assert routes.shows(caption("one"), {"caller": "0x49dace"}) and not routes.shows(caption("a\nb\nc"), two)


def test_fingerprint_texts_tells_a_two_line_movie_caption_from_a_single_line():
    """Bug: a movie's two-line caption is two texts of one caller (y 616 and 652 on one build, 600 and 636 on the
    other), so a caller-only fingerprint stops the route at the first single-line caption, and one by y fits one build."""
    drawn = lambda *ys: {"textures": [], "texts": [{"caller": "0x56a116", "x": 0, "y": y, "text": "t"} for y in ys]}
    two = routes.SCREENS["gallery-movie-two-line"]
    assert routes.shows(drawn(616, 652), two) and routes.shows(drawn(600, 636), two) and not routes.shows(drawn(652), two)
    assert routes.shows(drawn(652), routes.SCREENS["gallery-movie-play"])


def test_fingerprint_quad_caller_tells_two_screens_that_draw_the_same_textures_and_texts():
    """Bug: the weapon upgrade and the fusion officer lists look alike to a texture or text fingerprint, so the
    route for one is satisfied by the other (a fingerprint by the names' x was right on one build, wrong on the other)."""
    drawn = lambda caller: {"texts": [], "textures": [{"texture": "4060.15", "caller": caller}, {"texture": "4060.3", "caller": "0x53326a"}]}
    fusion, upgrade = routes.SCREENS["customize-fusion-officers"], routes.SCREENS["customize-weapon-upgrade"]
    assert routes.shows(drawn("0x52d841"), fusion) and not routes.shows(drawn("0x52d841"), upgrade)
    assert routes.shows(drawn("0x52967d"), upgrade) and not routes.shows(drawn("0x52967d"), fusion)


def test_check_visits_the_unlocking_screen_after_the_screens_that_need_the_plain_save():
    """Bug: the fusion weapon list (its route sends `unlock`: four weapons per officer) is visited before a weapon
    screen that is checked against the save's own weapons; and the story chain is visited out of order."""
    pick = lambda start, names: [sc["name"] for sc in routes.order_screens([{"name": n, "route": n} for n in names], start)]
    # equally near the fusion officers, and first in spec order, yet it unlocks
    assert pick("customize-fusion-officers", ["customize-fusion-weapons", "camp-customize"]) == [
        "camp-customize", "customize-fusion-weapons"]
    assert pick("story-wei-scenario", ["story-victory-still", "story-narration", "story-wei-battle", "story-wei-pre-battle"]) == [
        "story-narration", "story-wei-pre-battle", "story-wei-battle", "story-victory-still"]


def test_stage_keys_land_on_every_stage_by_the_games_own_cursor_rules():
    """Bugs: a Left where a Right belongs, a row and a column swapped, or a story stage put in the wrong slot, so a
    route confirms another stage than the one it names. The oracle replays the keys with the select screens' rules
    (Dream 0x548200: a row of 10 wraps, Up and Down step 10 over 40; chapter screen 0x58BC50: slot c sits over c + 15)."""
    def dream(cursor, keys):
        for key in keys:
            row, col = divmod(cursor, 10)
            col = (col + {"Right": 1, "Left": -1}.get(key, 0)) % 10
            row = (row + {"Down": 1, "Up": -1}.get(key, 0)) % 4
            cursor = row * 10 + col
        return cursor
    stages = [s for c in range(40) for s in [c + 40 if c < 28 else c + 104]]
    wrong = [(start, stage) for start in range(40) for stage in stages
             if stages[dream(start, routes.dream_keys(stage, start))] != stage]
    assert not wrong
    left = routes.STORIES
    for stage in [*range(40), *range(72, 132)]:
        rows, chapter = routes.story_keys(stage)
        column = 1 if "Right" in rows else 0
        row = (rows.count("Down") - rows.count("Up")) % (5 if column else 4)
        slot = chapter.count("Right") + 15 * chapter.count("Down")
        if column == 0:
            got = left[row][slot if slot < 8 else slot - 8]
        else:
            got = 32 + slot if row == 4 else 8 * row + slot
        assert got == stage, (stage, rows, chapter)
    with pytest.raises(ValueError):
        routes.dream_keys(1, 0)
    with pytest.raises(ValueError):
        routes.story_keys(45)
