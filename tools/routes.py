"""The route library: the game's screens, how to recognise each on a frame, and the moves between them.

Pure data and planning, with no game I/O: `plan` finds the fewest edges between two screens, `order_screens`
the visit order for a check's screens. `tools/game_harness.py` drives the game along a plan, reading the
game's own cursors for the `*_STEP` values: placeholders it fills, compared by identity (UNLOCK_STEP is a request it
sends as it is).

SCREENS gives each screen the fingerprint `shows` looks for: something drawn at every cursor position and for as long as
the screen is up (`transient`: it comes and goes). An EDGES row is (from, to, steps). A step is (keys or one request,
the screen to wait for), and a bare key list is one step that waits for the destination. The game drops keys sent while
a screen slides in, so an edge that must leave the cursor on an item sends each key as its own step, and a way back ends
with the cursor where the way in starts. Add an edge only after it worked in a run.

The battle edges assume the full-unlock save, whose difficulty starts on CHAOS. Some screens need a stage that has them:
opening-event (40), victory-event (133), story-new-character (107, on the new-game save).
"""

from __future__ import annotations

MENU = "4085.6|4085.5"
MOVIE_CAPTION = {"caller": "0x56a116"}
ARRIVE_GAP = 0.35
PAUSE_SOURCES = {"battle", "story-battle", "story-wei-battle"}


SCREENS = {
    "boot": None,
    "title": {"texture": "4085.0"},
    "attract-demo": {"texture": "4068.0"},
    **{f"menu@{item}": {"texture": MENU} for item in ("story", "option", "free", "dream", "vs", "survival", "gallery")},
    "options": {"texture": "4079.171"},
    "game-settings": {"texture": "4069.14", "without": "4079.149"},
    "options-controller": {"texture": "4069.14", "with": "4079.149"},
    "options-controller-buttons": {"caller": "0x5983cb"},
    "options-graphics": {"caller": "0x56cb92"},
    "options-advanced": {"texture": "4069.14|4069.15", "quad_caller": "0x56bff8"},
    "story-select": {"texture": "4082.30"},
    "story-camp": {"texture": "4060.39"},
    "camp-officers": {"caller": "0x54335f"},
    "camp-weapons": {"texture": "4060.36"},
    "camp-weapon-panel": {"caller": "0x59538a"},
    "camp-customize": {"texture": "4060.14", "without": "4060.39"},
    "camp-growth": {"texture": "4060.2"},
    "camp-growth-points": {"texture": "4060.5"},
    "customize-upgrade-skills": {"caller": "0x533469"},
    "customize-fusion-officers": {"texture": "4060.15", "quad_caller": "0x52d841"},
    "customize-weapon-upgrade": {"texture": "4060.15", "quad_caller": "0x52967d"},
    "story-z-camp": {"texture": "4060.39"},
    "story-z-scenario": {"texture": "4077.30"},
    "story-z-scenario-3": {"texture": "4077.33"},
    "story-z-narration": {"caller": "0x55f31c"},
    "story-z-still": {"caller": "0x59a785"},
    "story-z-still-2": {"caller": "0x59a785"},
    "story-orochi-camp": {"texture": "4060.39"},
    "story-orochi-scenario": {"texture": "4077.62", "with": "4079.158"},
    "story-wei-camp": {"texture": "4060.39"},
    "story-wei-scenario": {"texture": "4077.145"},
    "story-narration": {"caller": "0x561111"},
    "story-wei-pre-battle": {"texture": "4079.168"},
    "story-wei-battle": {"texture": "4079.148"},
    "story-victory-still": {"caller": "0x59c7bd"},
    "gallery-movie-play": {**MOVIE_CAPTION, "transient": True},
    "gallery-movie-two-line": {**MOVIE_CAPTION, "texts": 2, "transient": True},
    "gallery-treasure-guide": {"caller": "0x552f3d"},
    "camp-treasure": {"texture": "4060.43"},
    "customize-weapon-pick": {"texture": "4060.37", "without": "4060.13"},
    "customize-weapon-attributes": {"caller": "0x5956fa"},
    "customize-upgrade-officers": {"box_caller": "0x527957"},
    "customize-upgrade-weapons": {"box_caller": "0x527b76"},
    "customize-upgrade-confirm": {"caller": "0x593eae"},
    "customize-fusion-weapons": {"texture": "4060.6"},
    "customize-fusion-fuse": {"texture": "4060.4"},
    "customize-fusion-effects": {"texture": "4060.7"},
    "customize-fusion-confirm": {"texture": "4060.37", "quad_caller": "0x52ef9e"},
    "dream-select": {"texture": "4094.5"},
    "dream-members": {"texture": "4094.15"},
    "dream-member-select": {"texture": "4061.18"},
    "dream-select-2p": {"texture": "4094.5", "with": "4079.44", "without_caller": "0x54e76f"},
    "dream-member-select-2p": {"texture": "4061.18", "with": "4079.44"},
    "battle-camp-2p": {"texture": "4079.170", "with": "4079.44"},
    "pre-battle-2p": {"texture": "4079.168", "with": "4079.44"},
    "gallery": {"texture": "4079.169", "without": "4064.7|4064.9|4064.17|4079.105|4079.17"},
    "gallery-original-background": {"texture": "4064.7"},
    "gallery-backgrounds": {"texture": "4064.17"},
    "gallery-weapons": {"texture": "4064.9"},
    "gallery-movies": {"caller": "0x556821"},
    "vs-course": {"caller": "0x5a6774"},
    "vs-team-select": {"texture": "4098.11", "without_caller": "0x5a6774"},
    "survival-members": {"caller": "0x54335f"},
    "free-select": {"texture": "4061.18"},
    "battle-camp": {"texture": "4079.170"},
    "briefing": {"caller": "0x548f52"},
    "pre-battle": {"texture": "4079.168"},
    "pre-battle-weapons": {"caller": "0x5950ec"},
    "pre-battle-weapon-panel": {"caller": "0x59538a"},
    "pre-battle-officers": {"caller": "0x536742"},
    "battle": {"texture": "4079.148"},
    "pause": {"texture": "4079.223|4079.168", "without": "4079.44"},
    "battle-history": {"texture": "4080.38"},
    "results": {"texture": "4079.52", "without": "4080.0"},
    "results-discard": {"box_caller": "0x584375"},
    "save-prompt": {"caller": "0x54e76f"},
    "story-stage-camp": {"texture": "4060.39"},
    "story-stage-scenario": {"texture": "|".join(f"4077.{30 + m}" for m in range(137))},
    "story-pre-battle": {"texture": "4079.168"},
    "story-battle": {"texture": "4079.148"},
    "story-team-info": {"texture": "4080.7"},
    "story-officer-page": {"caller": "0x59538a"},
    "free-camp": {"texture": "4060.39"},
    "free-stories": {"texture": "4077.171"},
    "free-chapter": {"caller": "0x588ac8"},
    "free-pre-battle": {"texture": "4079.168"},
    "free-battle": {"texture": "4079.148"},
    "story-stage-narration": {"any": [{"caller": "0x561111"}, {"caller": "0x55f31c"}]},
    "story-stage-talk": {"caller": "0x59a785"},
    "story-victory-talk": {"any": [{"caller": "0x59c7bd"}, {"caller": "0x59a785"}]},
    "ability-acquisition": {"texture": "4080.28"},
    "story-new-character": {"texture": "4074.0", "without": "4079.151|4079.52"},
    "vs-character-select": {"texture": "4099.1"},
    "vs-confirm": {"texture": "4099.20", "without": "4099.1"},
    "vs-battle": {"texture": "4081.8"},
    "vs-pause": {"texture": "4081.40", "without": "4079.44"},
    "opening-event": {"caller": "0x49dace", "transient": True},
    "victory-event": {"caller": "0x49dace", "transient": True},
}


def slow(screen: str, gap: float = 1.0) -> dict:
    """The screen's fingerprint plus a wait after it shows: it is drawn some time before it takes input."""
    return {**SCREENS[screen], "gap": gap}


def fixed_wait(seconds: float) -> dict:
    """A wait by the clock, for a screen whose fingerprint is drawn already before it comes up: waiting for that would
    end at once."""
    return {"seconds": seconds}


def shows(seen: dict, until: dict) -> bool:
    """Whether the frame seen has the fingerprint until. "|" separates alternatives. With caller, `texts` is the fewest
    texts it draws at once, and `lines` the line count one of them has."""
    if "any" in until:
        return any(shows(seen, one) for one in until["any"])
    drawn = {q["texture"] for q in seen["textures"]}
    if "box_caller" in until:
        return any(b["caller"] in until["box_caller"].split("|") for b in seen.get("boxes", []))
    if "caller" in until:
        drawn_by = [t for t in seen["texts"] if t["caller"] == until["caller"]
                    and ("lines" not in until or t["text"].count("\n") + 1 == until["lines"])]
        return len(drawn_by) >= until.get("texts", 1)
    if "x" in until:
        return any(t["x"] == until["x"] for t in seen["texts"])
    return (not drawn.isdisjoint(until["texture"].split("|")) and drawn.isdisjoint(until.get("without", "").split("|"))
            and (not until.get("with") or until["with"] in drawn)
            and (not until.get("quad_caller") or any(q["caller"] == until["quad_caller"] for q in seen["textures"]))
            and not any(t["caller"] == until.get("without_caller") for t in seen["texts"]))


def screens_shown(seen: dict) -> list[str]:
    """The routed screens whose fingerprint a frame shows (the menu's items as one); none: no route reaches it yet."""
    names = [name.split("@")[0] for name, mark in SCREENS.items() if mark and shows(seen, mark)]
    return list(dict.fromkeys(names))


# 0x5486D7-0x5486EF loads stage 40 + cursor below cursor 28, and 104 + cursor from there on.
DREAM_STAGES = [*range(40, 68), *range(132, 144)]
# Slots 0-7, then 16-22, of the stock table's 23-byte rows at 0x6D5710. Slots 8-15 are Z chapters.
STORIES = [(107, 121, 90, 96, 82, 79, 108, 130, 76, 117, 88, 98, 127, 72, 125),
           (119, 97, 85, 95, 112, 99, 126, 128, 92, 77, 123, 104, 74, 73, 100),
           (93, 86, 110, 109, 118, 91, 116, 129, 80, 105, 103, 106, 122, 75, 87),
           (81, 124, 115, 89, 84, 94, 102, 131, 114, 83, 78, 120, 111, 113, 101)]
DREAM_STEP, STORY_STEP, CHAPTER_STEP = {"stage": "dream"}, {"stage": "story"}, {"stage": "chapter"}
MOVIE_STEP = {"pick": "movie"}
NARRATION_STEP = {"pick": "narration"}
OFFICER_STEP = {"pick": "officers"}
TEAMS_STEP = {"pick": "teams"}
FREE_STAGE_STEP = {"pick": "free stage"}
CAMP_NEXT_STEP = {"pick": "camp next"}
STORY_FIRST_STEP = {"pick": "story first"}
DISCARD_STEP = {"pick": "discard"}
UPGRADE_STEP = {"pick": "upgrade"}


def title_index(stage: int) -> int:
    """The stage's title index m, shared by every stage-name texture: the chapter strip is 4077.(30 + m)."""
    return stage if stage < 68 else stage - 4 if stage <= 128 else 124 if stage <= 131 else stage - 7


def wrapped(delta: int, size: int, ahead: str, back: str) -> list[str]:
    """The fewest keys that move a cursor ``delta`` places on a wrapping row or column of ``size``."""
    delta %= size
    return [ahead] * delta if delta <= size // 2 else [back] * (size - delta)


def check_dream_stage(stage: int) -> None:
    if stage not in DREAM_STAGES:
        raise ValueError(f"stage {stage} is not a Dream scenario; Dream stages are 40-67 and 132-143")


def dream_keys(stage: int, cursor: int) -> list[str]:
    check_dream_stage(stage)
    target = DREAM_STAGES.index(stage)
    return (wrapped(target % 10 - cursor % 10, 10, "Right", "Left")
            + wrapped(target // 10 - cursor // 10, 4, "Down", "Up"))


def check_story_stage(stage: int) -> None:
    if stage >= 40 and not any(stage in chapters for chapters in STORIES):
        raise ValueError(f"stage {stage} is not a story chapter; story stages are 0-39 and 72-131")


def story_keys(stage: int) -> tuple[list[str], list[str]]:
    """The story select keys from its first row (Shu), then the chapter keys from the first chapter."""
    check_story_stage(stage)
    if stage < 32:
        return ["Right"] + ["Down"] * (stage // 8), ["Right"] * (stage % 8)
    if stage < 40:
        return ["Right", "Up"], ["Right"] * (stage - 32)
    row, chapters = next((row, chapters) for row, chapters in enumerate(STORIES) if stage in chapters)
    slot = chapters.index(stage)
    return ["Down"] * row, ["Right"] * slot if slot < 8 else ["Right"] * (slot - 7) + ["Down"]


def strip(stage: int) -> dict:
    return {"texture": f"4077.{30 + title_index(stage)}"}


SKIP_BATTLE_SCENE = ["space"]
UNLOCK_STEP = {"action": "unlock"}


def pre_battle_exit(menu: str) -> list:
    """MAIN MENU on a pre-battle screen: Up wraps to it; a prompt whose cursor starts on NO names the title screen
    but leads to the main menu, cursor on the mode that was played."""
    return [*[([key], None) for key in ("Up", "Up")], (["Return"], slow("save-prompt")),
            (["Left"], None), (["Return"], SCREENS[menu])]


def battle_exit(menu: str) -> list:
    """Pause, MAIN MENU, then the battle-lost warning (cursor on NO again), as `pause` to menu@dream does."""
    return [(["Escape"], SCREENS["pause"]),
            *[([key], None) for key in ("Up", "Up")], (["Return"], slow("save-prompt")),
            (["Left"], None), (["Return"], fixed_wait(1.0)),
            (["Left"], None), (["Return"], SCREENS[menu])]


STORY_RESULTS_EXIT = [(["Escape"], {**slow("results", 1.0), "every": 1}), (["Return"], slow("save-prompt")),
                      (["Return"], None), (["Return"], SCREENS["story-stage-camp"])]


EDGES = [
    ("boot", "title", [(["Escape"], {**SCREENS["title"], "every": 1})]),
    ("title", "menu@story", ["Return"]),
    ("title", "attract-demo", [([], SCREENS["attract-demo"])]),
    ("attract-demo", "title", [(["Return"], SCREENS["title"])]),
    ("menu@story", "menu@option", ["Up", "Up"]),
    ("menu@option", "menu@story", ["Down", "Down"]),
    ("menu@story", "menu@dream", ["Down", "Down"]),
    ("menu@dream", "menu@story", ["Up", "Up"]),
    ("menu@dream", "menu@gallery", ["Down", "Down", "Down"]),
    ("menu@gallery", "menu@dream", ["Up", "Up", "Up"]),
    ("menu@option", "options", ["Return"]),
    ("options", "game-settings", ["Return"]),
    ("game-settings", "menu@option", ["Escape", "Escape"]),
    ("menu@story", "story-select", [(["Return"], {**SCREENS["story-select"], "gap": ARRIVE_GAP}),
                                    (STORY_FIRST_STEP, None)]),
    ("story-select", "story-camp", ["Return"]),
    ("story-camp", "story-select", ["Escape"]),
    ("story-select", "menu@story", ["Escape"]),
    ("menu@dream", "dream-select", ["Return"]),
    ("dream-select", "menu@dream", ["Escape"]),
    ("menu@gallery", "gallery", ["Return"]),
    ("gallery", "menu@gallery", ["Escape"]),
    ("dream-select", "battle-camp", [(DREAM_STEP, None), *[([key], None) for key in ("Return", "Left", "Left", "Left",
                                                                                 "Return")],
                                     (["Return"], slow("battle-camp", 1.0))]),
    ("dream-select", "dream-members", [(DREAM_STEP, None), *[([key], None) for key in ("Return", "Left", "Left", "Left")],
                                       (["Return"], SCREENS["dream-members"])]),
    ("dream-members", "battle-camp", [(["Return"], slow("battle-camp", 1.0))]),
    ("dream-members", "dream-member-select", ["Right", "Return"]),
    ("dream-member-select", "battle-camp", [(OFFICER_STEP, None), (["Return"], slow("battle-camp", 1.0))]),
    ("dream-select", "dream-select-2p", [(["F12"], {"caller": "0x54e76f"}), (["Return"], SCREENS["dream-select-2p"])]),
    ("dream-select-2p", "dream-member-select-2p", [(DREAM_STEP, None),
                                                   *[([key], None) for key in ("Return", "Left", "Left", "Left")],
                                                   (["Return"], SCREENS["dream-members"]),
                                                   (["Right", "Return"], SCREENS["dream-member-select-2p"])]),
    ("dream-member-select-2p", "battle-camp-2p", [(TEAMS_STEP, None), ([], slow("battle-camp-2p", 1.0))]),
    # The keyboard drives both players, and the camp menu (0x535140) gives a key to player 1 until player 1 has confirmed.
    ("battle-camp-2p", "pre-battle-2p", [*[([key], None) for key in ("Up", "Return", "Up")],
                                         (["Return"], SCREENS["briefing"]),
                                         (["Escape"], SCREENS["pre-battle-2p"])]),
    ("pre-battle-2p", "battle", [*[([key], None) for key in ("Up", "Return", "Up", "Return")],
                                 (SKIP_BATTLE_SCENE, {**slow("battle", 1.5), "every": 1})]),
    ("battle-camp", "briefing", [(["Up", "Return"], {"any": [SCREENS["briefing"], MOVIE_CAPTION]}),
                                 (["Escape"], {**SCREENS["briefing"], "every": 1})]),
    ("briefing", "pre-battle", ["Escape"]),
    ("pre-battle", "battle", [(["Up", "Return"], None), (SKIP_BATTLE_SCENE, {**slow("battle", 1.5), "every": 1})]),
    ("battle", "pause", ["Escape"]),
    ("pause", "battle", ["Escape"]),
    ("vs-team-select", "vs-character-select", ["Return"]),
    ("vs-character-select", "vs-confirm", [*[([key], None) for key in ("Return", "Right", "Return", "Down", "Return",
                                                                      "Return", "Right", "Return", "Right")],
                                           (["Return"], SCREENS["vs-confirm"])]),
    ("vs-confirm", "vs-battle", [(["Return"], slow("vs-battle", 1.5))]),
    ("vs-battle", "vs-pause", ["Escape"]),
    ("vs-pause", "menu@vs", [(["Up"], None), (["Return"], slow("save-prompt")),
                             (["Left"], None), (["Return"], slow("menu@vs", 2.0))]),
    ("pre-battle", "opening-event", [(["Up", "Return"], {**SCREENS["opening-event"], "gap": 0})]),
    ("opening-event", "battle", [([], slow("battle", 1.5))]),
    ("battle", "victory-event", [({"action": "win"}, {**SCREENS["victory-event"], "gap": 0})]),
    ("victory-event", "results", [(["Escape"], {**slow("results", 1.0), "every": 1})]),
    ("pre-battle", "menu@dream", [*[([key], None) for key in ("Up", "Up")], (["Return"], slow("save-prompt")),
                                  (["Left"], None), (["Return"], SCREENS["menu@dream"])]),
    ("pause", "menu@dream", [*[([key], None) for key in ("Up", "Up")], (["Return"], slow("save-prompt")),
                             (["Left"], None), (["Return"], fixed_wait(1.0)),
                             (["Left"], None), (["Return"], SCREENS["menu@dream"])]),
    ("battle", "results", [({"action": "win"}, {"any": [SCREENS["results"], {"caller": "0x49dace"}]}),
                           (["Escape"], {**slow("results", 1.0), "every": 1})]),
    ("battle", "results-discard", [(DISCARD_STEP, None),
                                   ({"action": "win"}, {"any": [SCREENS["results"], {"caller": "0x49dace"}]}),
                                   (["Escape"], {**slow("results", 1.0), "every": 1}),
                                   (["Return"], {"caller": "0x585242", "gap": 1.5}),
                                   (["Return"], SCREENS["results-discard"])]),
    ("results-discard", "save-prompt", [(["Return"], {"caller": "0x585242", "gap": 1.5}),
                                        (["Return"], {"caller": "0x585242", "gap": 1.5}),
                                        (["Return"], SCREENS["save-prompt"])]),
    ("results", "save-prompt", ["Return"]),
    ("save-prompt", "menu@dream", [(["Return"], None), (["Return"], SCREENS["menu@dream"])]),
    ("menu@story", "menu@vs", ["Down", "Down", "Down"]),
    ("menu@vs", "menu@story", ["Up", "Up", "Up"]),
    ("menu@vs", "menu@survival", ["Down"]),
    ("menu@survival", "menu@vs", ["Up"]),
    ("menu@vs", "vs-course", ["Return"]),
    ("vs-course", "menu@vs", ["Escape"]),
    ("vs-course", "vs-team-select", ["Return"]),
    ("vs-team-select", "vs-course", ["Escape"]),
    ("menu@dream", "menu@free", ["Up"]),
    ("menu@free", "menu@dream", ["Down"]),
    ("menu@free", "free-select", ["Return"]),
    ("free-select", "menu@free", ["Escape"]),
    ("menu@survival", "survival-members", ["Return"]),
    ("survival-members", "menu@survival", ["Escape"]),
    ("options", "options-controller", ["Down", "Return", "Return"]),
    ("options-controller", "options", [(["Escape"], None), (["Escape"], None), (["Up"], None)]),
    ("options-controller", "options-controller-buttons", ["Down", "Down", "Down", "Return"]),
    ("options-controller-buttons", "options-controller", [(["Escape"], SCREENS["options-controller"]),
                                                          (["Up"], None), (["Up"], None), (["Up"], None)]),
    ("options", "options-graphics", ["Down", "Down", "Down", "Return"]),
    ("options-graphics", "options", [(["Escape"], None), (["Up", "Up", "Up"], None)]),
    ("options-graphics", "options-advanced", ["Down", "Down", "Down", "Return"]),
    ("options-advanced", "options-graphics", [(["Escape"], None)]),
    ("gallery", "gallery-backgrounds", ["Return", "Return"]),
    ("gallery-backgrounds", "gallery", ["Escape", "Escape"]),
    ("gallery", "gallery-original-background", ["Down", "Return"]),
    ("gallery-original-background", "gallery", ["Escape", "Up"]),
    ("gallery", "gallery-weapons", ["Down", "Down", "Return"]),
    ("gallery-weapons", "gallery", ["Escape", "Up", "Up"]),
    ("gallery", "gallery-movies", ["Down", "Down", "Down", "Return"]),
    ("gallery-movies", "gallery", ["Escape", "Up", "Up", "Up"]),
    ("story-select", "story-z-camp", ["Right", "Return"]),
    ("story-z-camp", "story-select", [(["Escape"], None), (["Left"], {"texture": "4082.0"})]),
    ("story-camp", "camp-officers", ["Return"]),
    ("camp-officers", "story-camp", ["Escape"]),
    ("story-camp", "camp-weapons", ["Down", "Return"]),
    ("camp-weapons", "story-camp", ["Escape", "Up"]),
    ("camp-weapons", "camp-weapon-panel", ["Return"]),
    ("camp-weapon-panel", "camp-weapons", ["Escape"]),
    ("story-camp", "camp-customize", ["Down", "Down", "Down", "Down", "Return"]),
    ("camp-customize", "story-camp", ["Escape", "Down", "Down"]),
    ("story-camp", "camp-growth", ["Down", "Down", "Down", "Return"]),
    ("camp-growth", "story-camp", ["Escape", "Up", "Up", "Up"]),
    ("camp-growth", "camp-growth-points", ["Return"]),
    ("camp-growth-points", "camp-growth", ["Escape"]),
    ("camp-customize", "customize-upgrade-skills", ["Return"]),
    ("customize-upgrade-skills", "camp-customize", ["Escape"]),
    ("camp-customize", "customize-upgrade-officers", [(UNLOCK_STEP, None), (UPGRADE_STEP, None),
                                                      (["Return"], {**SCREENS["customize-upgrade-skills"], "gap": 1.0}),
                                                      (["Return"], SCREENS["customize-upgrade-officers"])]),
    ("customize-upgrade-officers", "customize-upgrade-weapons", ["Return"]),
    ("customize-upgrade-weapons", "customize-upgrade-officers", ["Escape"]),
    ("customize-upgrade-weapons", "customize-upgrade-confirm", ["Return"]),
    ("customize-upgrade-confirm", "customize-upgrade-skills", ["Escape"]),
    ("customize-upgrade-officers", "customize-upgrade-skills", [(["Escape"], fixed_wait(1.5))]),
    ("camp-customize", "customize-fusion-officers", ["Down", "Return"]),
    ("customize-fusion-officers", "camp-customize", ["Escape", "Up"]),
    ("camp-customize", "customize-weapon-upgrade", ["Down", "Down", "Return"]),
    ("customize-weapon-upgrade", "camp-customize", ["Escape", "Up", "Up"]),
    ("story-z-camp", "story-z-scenario", ["Up", "Return"]),
    ("story-z-scenario", "story-z-camp", ["Escape", "Down"]),
    ("story-z-scenario", "story-z-scenario-3", ["Right", "Right", "Right"]),
    ("story-z-scenario-3", "story-z-scenario", ["Left", "Left", "Left"]),
    ("story-z-scenario", "story-z-narration", [(["Right"], None), (["Return"], None),
                                              (["Left", "Left", "Left", "Return"], SCREENS["story-z-narration"])]),
    ("story-z-narration", "story-z-still", [(["Return"], {**SCREENS["story-z-still"], "every": 2})]),
    ("story-z-still", "story-z-still-2", [(["Return"], fixed_wait(3)), ([], SCREENS["story-z-still-2"])]),
    ("story-select", "story-orochi-camp", ["Right", "Up", "Return"]),
    ("story-orochi-camp", "story-select", [(["Escape"], None), (["Left"], {"texture": "4082.0"})]),
    ("story-orochi-camp", "story-orochi-scenario", ["Up", "Return"]),
    ("story-orochi-scenario", "story-orochi-camp", ["Escape", "Down"]),
    ("story-select", "story-wei-camp", ["Down", "Return"]),
    ("story-wei-camp", "story-select", [(["Escape"], None), (["Up"], {"texture": "4082.0"})]),
    ("story-wei-camp", "story-wei-scenario", ["Up", "Return"]),
    ("story-wei-scenario", "story-wei-camp", ["Escape", "Down"]),
    ("story-wei-scenario", "story-narration", [(["Return"], None), (["Left", "Left", "Left", "Return"], None),
                                               (["Escape"], {**SCREENS["story-narration"], "every": 1})]),
    ("story-narration", "story-wei-pre-battle", ["Escape"]),
    ("story-wei-pre-battle", "story-wei-battle", [(["Up", "Return"], None), (SKIP_BATTLE_SCENE, {**slow("story-wei-battle", 1.5), "every": 1})]),
    ("story-wei-battle", "story-victory-still", [({"action": "win"}, None), (SKIP_BATTLE_SCENE, {**SCREENS["story-victory-still"], "every": 1})]),
    ("gallery", "gallery-treasure-guide", ["Down", "Down", "Down", "Down", "Return"]),
    ("gallery-treasure-guide", "gallery", ["Escape", "Up", "Up", "Up", "Up"]),
    ("gallery-movies", "gallery-movie-play", [(MOVIE_STEP, None),
                                              (["Return"], {**SCREENS["gallery-movie-play"], "gap": 0})]),
    ("gallery-movies", "gallery-movie-two-line", [(["Right"] * 19 + ["Left"] * 3 + ["Return"],
                                                  {**SCREENS["gallery-movie-two-line"], "gap": 0})]),
    ("gallery-movie-play", "gallery-movies", ["Escape"]),
    ("gallery-movie-two-line", "gallery-movies", ["Escape"]),
    ("customize-weapon-upgrade", "customize-weapon-pick", ["Return"]),
    ("customize-weapon-pick", "customize-weapon-upgrade", ["Escape"]),
    ("customize-weapon-pick", "customize-weapon-attributes", ["Return"]),
    ("customize-weapon-attributes", "customize-weapon-pick", ["Escape"]),
    ("customize-fusion-officers", "customize-fusion-weapons", [(UNLOCK_STEP, None), (["Return"], SCREENS["customize-fusion-weapons"])]),
    ("customize-fusion-weapons", "customize-fusion-officers", ["Escape"]),
    ("customize-fusion-weapons", "customize-fusion-fuse", ["Return"]),
    ("customize-fusion-fuse", "customize-fusion-weapons", ["Escape"]),
    ("customize-fusion-fuse", "customize-fusion-effects", ["Down", "Return"]),
    ("customize-fusion-effects", "customize-fusion-weapons", ["Escape"]),
    ("customize-fusion-effects", "customize-fusion-confirm", [(["Return"], {"seconds": 1.0}),
                                                              (["Down", "Down", "Return"], SCREENS["customize-fusion-confirm"])]),
    ("customize-fusion-confirm", "customize-fusion-effects", ["Escape"]),
    ("customize-upgrade-skills", "camp-treasure", ["Tab"]),
    ("camp-treasure", "customize-upgrade-skills", ["Escape"]),
    ("pre-battle", "pre-battle-weapons", ["Return"]),
    ("pre-battle-weapons", "pre-battle", ["Escape"]),
    ("pre-battle-weapons", "pre-battle-weapon-panel", ["Return"]),
    ("pre-battle-weapon-panel", "pre-battle-weapons", ["Escape"]),
    ("pre-battle", "pre-battle-officers", ["Down", "Down", "Down", "Down", "Return"]),
    ("pre-battle-officers", "pre-battle", ["Escape", "Down", "Down", "Down"]),
    ("pause", "battle-history", ["Down", "Down", "Down", "Return"]),
    ("battle-history", "pause", ["Escape", "Up", "Up", "Up"]),
    ("story-select", "story-stage-camp", [(STORY_STEP, None), (["Return"], SCREENS["story-stage-camp"])]),
    ("story-stage-camp", "story-stage-scenario", [(CAMP_NEXT_STEP, None),
                                                  (["Return"], slow("story-stage-scenario", ARRIVE_GAP)),
                                                  (CHAPTER_STEP, None)]),
    ("story-stage-scenario", "story-pre-battle", [(["Return"], None), (["Left", "Left", "Left", "Return"], None),
                                                  (["Escape"], {**SCREENS["story-pre-battle"], "every": 1})]),
    ("story-pre-battle", "story-battle", [(["Up", "Return"], None), (SKIP_BATTLE_SCENE, {**slow("story-battle", 1.5), "every": 1})]),
    ("free-select", "free-camp", [(OFFICER_STEP, None), ([], slow("free-camp", ARRIVE_GAP))]),
    ("free-camp", "free-stories", [(["Up", "Return"], slow("free-stories", ARRIVE_GAP))]),
    ("free-stories", "free-chapter", [(FREE_STAGE_STEP, None)]),
    ("free-chapter", "free-pre-battle", [(["Return"], None), (["Return"], slow("free-pre-battle", ARRIVE_GAP))]),
    ("free-pre-battle", "free-battle", [(["Up", "Return"], None), (SKIP_BATTLE_SCENE, {**slow("free-battle", 1.5), "every": 1})]),
    ("story-stage-scenario", "story-stage-narration", [(["Return"], None), (["Left", "Left", "Left", "Return"], None),
                                                       (NARRATION_STEP, None)]),
    ("story-stage-scenario", "story-stage-talk", [(["Return"], None), (["Left", "Left", "Left", "Return"], None),
                                                  (["Return"], {**SCREENS["story-stage-talk"], "every": 1})]),
    ("story-stage-narration", "story-stage-talk", [(["Return"], {**SCREENS["story-stage-talk"], "every": 1})]),
    ("story-stage-narration", "story-pre-battle", [(["Escape"], {**SCREENS["story-pre-battle"], "every": 1})]),
    ("story-stage-talk", "story-pre-battle", [(["Escape"], {**SCREENS["story-pre-battle"], "every": 1})]),
    ("story-battle", "story-victory-talk", [({"action": "win"}, None), (SKIP_BATTLE_SCENE, {**SCREENS["story-victory-talk"], "every": 1})]),
    ("story-victory-talk", "story-new-character", ["Escape"]),
    ("story-pre-battle", "story-team-info", ["Down", "Down", "Return"]),
    ("story-team-info", "story-officer-page", ["Return"]),
    ("story-officer-page", "ability-acquisition", ["Return"]),
    ("ability-acquisition", "story-officer-page", ["Escape"]),
    ("story-officer-page", "story-team-info", ["Escape"]),
    ("story-team-info", "story-pre-battle", [(["Escape"], SCREENS["story-pre-battle"]), (["Up"], None),
                                             (["Up"], None)]),
    ("story-z-still-2", "story-pre-battle", [(["Escape"], {**SCREENS["story-pre-battle"], "every": 1})]),
    ("story-pre-battle", "menu@story", pre_battle_exit("menu@story")),
    ("story-wei-pre-battle", "menu@story", pre_battle_exit("menu@story")),
    ("free-pre-battle", "menu@free", pre_battle_exit("menu@free")),
    ("story-battle", "menu@story", battle_exit("menu@story")),
    ("story-wei-battle", "menu@story", battle_exit("menu@story")),
    ("free-battle", "menu@free", battle_exit("menu@free")),
    ("story-victory-still", "story-stage-camp", STORY_RESULTS_EXIT),
    ("story-victory-talk", "story-stage-camp", STORY_RESULTS_EXIT),
    ("story-new-character", "story-stage-camp", [(["Return"], {**slow("results", 1.0), "every": 1}),
                                                 (["Return"], {"seconds": 3.0}), (["Return"], {"seconds": 3.0}),
                                                 (["Return"], slow("save-prompt")), (["Return"], None),
                                                 (["Return"], SCREENS["story-stage-camp"])]),
    ("story-stage-camp", "menu@story", [(["Escape"], {"texture": "4082.28"}), (["Escape"], SCREENS["menu@story"])]),
    ("free-chapter", "free-stories", ["Escape"]),
    ("free-stories", "free-camp", ["Escape"]),
    ("free-camp", "free-select", ["Escape"]),
]
EDGES = [(source, destination, [(steps, SCREENS[destination])] if isinstance(steps[0], str) else steps)
         for source, destination, steps in EDGES]


def plan(start: str, target: str) -> list[tuple]:
    """The fewest edges from start to target; target "menu" is any main-menu cursor position."""
    goal = (lambda node: node.startswith("menu@")) if target == "menu" else (lambda node: node == target)
    if target != "menu" and target not in SCREENS:
        raise ValueError(f"no screen {target!r} in the route library")
    paths, frontier = {start: []}, [start]
    while frontier:
        node = frontier.pop(0)
        if goal(node):
            return paths[node]
        for edge in EDGES:
            if edge[0] == node and edge[1] not in paths:
                paths[edge[1]] = paths[node] + [edge]
                frontier.append(edge[1])
    raise ValueError(f"no route from {start} to {target}")


def require_reachable(screen: str) -> None:
    """Raise ValueError unless a route leads to screen from a fresh boot."""
    plan("boot", screen)


def _stage_chain() -> set[str]:
    """The screens from the Dream scenario's team page to the save prompt, where the stage picked
    at the scenario select is already loaded: those reachable from battle-camp without the title or a menu."""
    seen, todo = {"battle-camp"}, ["battle-camp"]
    while todo:
        node = todo.pop()
        for source, destination, _ in EDGES:
            if source == node and destination != "title" and not destination.startswith("menu@") and destination not in seen:
                seen.add(destination)
                todo.append(destination)
    return seen


def check_legs(position: str, loaded: int | None, name: str, battle: int | None, script: int | None) -> tuple:
    """The route screens a check screen goes through, from ``position`` with stage ``loaded`` in the
    battle chain: (legs, edge count, end position, loaded stage after, whether it unlocks the officers' weapons,
    which changes every weapon screen after it). A script fires in the battle, so a
    screen with one goes there first; a screen needing another stage than the loaded one goes back through the
    Dream scenario select first. Raises ValueError when a leg has no route."""
    need = DREAM_STAGES[0] if battle is None else battle
    legs = ["dream-select"] if position in _stage_chain() and loaded != need else []
    legs += ["battle"] if script is not None and name not in PAUSE_SOURCES else []
    legs.append(name)
    cost, unlocks = 0, False
    for leg in legs:
        path = plan(position, leg)
        keys = [step[0] for edge in path for step in edge[2]]
        cost += len(path)
        unlocks |= any(k is UNLOCK_STEP for k in keys)
        if any(k is DREAM_STEP for k in keys):
            loaded = need
        position = path[-1][1] if path else position
    return legs, cost, position, loaded, unlocks


def order_screens(screens: list[dict], position: str | None) -> list[dict]:
    """Greedy visit order for a check: the screen with the fewest route edges from where the last one
    ended, a screen that ends where no route leads back to the menu after all others, a screen
    whose route unlocks the officers' weapons (the fusion weapon list) after all that leave the save as it is,
    spec order breaking ties. Screens with no route from here keep spec order at the end."""
    left, order, loaded = list(enumerate(screens)), [], None
    while position is not None and left:
        options = []
        for index, sc in left:
            try:
                legs, cost, end, after, unlocks = check_legs(position, loaded, sc["route"], sc.get("battle"), sc.get("script"))
            except ValueError:
                continue
            try:
                plan(end, "menu")
                dead_end = False
            except ValueError:
                dead_end = True
            options.append((dead_end, unlocks, cost, index, end, after))
        if not options:
            break
        _, _, _, index, position, loaded = min(options)
        order.append(screens[index])
        left = [(i, sc) for i, sc in left if i != index]
    return order + [sc for _, sc in left]
