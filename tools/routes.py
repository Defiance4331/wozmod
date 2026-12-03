"""The route library: the game's screens, how to recognise each on a frame, and the moves between them.

Pure data and planning, with no game I/O: `plan` finds the fewest edges between two screens, `order_screens`
the visit order for a check's screens. `tools/game_harness.py` drives the game along a plan, reading the
game's own cursors for the steps marked below as filled by the driver.
"""

from __future__ import annotations

MENU = "4085.6|4085.5"  # the main menu's wheel art, on every cursor position
# seconds a route waits after the screen that ends an edge first shows: a screen is drawn before it takes input
ARRIVE_GAP = 0.6
PAUSE_SOURCES = {"battle", "story-battle", "story-wei-battle"}  # where Escape pauses the battle (START on a pad)


# The route library: the screens the tour has verified, and the moves between them, as a graph.
# `route <screen>` drives the shortest path from where the last route left the game. A screen is
# named as in TOUR; the main menu is one screen per cursor position, since its keys depend on it.
# The battle moves assume the full-unlock save (its difficulty sits on CHAOS; three Lefts reach EASY).
SCREENS = {
    "boot": None,  # a fresh run, before any input
    "title": {"texture": "4085.0"},
    "attract-demo": {"texture": "4068.0"},  # the demo battle the title plays when left idle, its logo top right
    **{f"menu@{item}": {"texture": MENU} for item in ("story", "option", "free", "dream", "vs", "survival", "gallery")},
    "options": {"texture": "4079.171"},
    "game-settings": {"texture": "4069.14", "without": "4079.149"},  # the controller page draws 4069.14 too
    "options-controller": {"texture": "4069.14", "with": "4079.149"},
    "options-controller-buttons": {"caller": "0x5983cb"},  # Button Settings: each action's name (its key 0x598418)
    "options-graphics": {"caller": "0x56cb92"},  # the resolution row's size label
    "options-advanced": {"texture": "4069.14|4069.15", "quad_caller": "0x56bff8"},  # the preset row's plates
    # 4082.30 is drawn on every cursor row (Shu, Wei, Wu, the others, Z) and on no camp screen; the per-row
    # cursor textures (4082.0 to .4) come and go with the row. Proved by run 2026-11-19_1245-route-fix-rows.
    "story-select": {"texture": "4082.30"},
    "story-camp": {"texture": "4060.39"},  # Shu; the camp menu plate, which its submenus do not draw
    "camp-officers": {"caller": "0x54335f"},
    "camp-weapons": {"texture": "4060.36"},
    "camp-weapon-panel": {"caller": "0x59538a"},
    "camp-customize": {"texture": "4060.14", "without": "4060.39"},
    # CHARACTER GROWTH: the officer list under its hint (4060.2), and after an officer its points page (hint 4060.5)
    "camp-growth": {"texture": "4060.2"},
    "camp-growth-points": {"texture": "4060.5"},
    "customize-upgrade-skills": {"caller": "0x533469"},
    # both officer lists draw the same textures and texts; the header plate 4060.15 is drawn by a different stock
    # function in each (the names' x moves with the build: 263 and 284 on one, 258 and 258 on the other)
    "customize-fusion-officers": {"texture": "4060.15", "quad_caller": "0x52d841"},
    "customize-weapon-upgrade": {"texture": "4060.15", "quad_caller": "0x52967d"},
    "story-z-camp": {"texture": "4060.39"},
    "story-z-scenario": {"texture": "4077.30"},  # the strip is 4077.(30 + stage index)
    "story-z-scenario-3": {"texture": "4077.33"},  # three armies
    "story-z-narration": {"caller": "0x55f31c"},
    # the Z still event after the narration, by its page text (its plates are unnamed quads); -2 is one page on
    "story-z-still": {"caller": "0x59a785"},
    "story-z-still-2": {"caller": "0x59a785"},
    # the Orochi and Wei tabs: camps look like Shu's; strips 4077.62 (with the Orochi chapter tag 4079.158) and 4077.145
    "story-orochi-camp": {"texture": "4060.39"},
    "story-orochi-scenario": {"texture": "4077.62", "with": "4079.158"},
    "story-wei-camp": {"texture": "4060.39"},
    "story-wei-scenario": {"texture": "4077.145"},
    "story-narration": {"caller": "0x561111"},  # the main story's (Z's is 0x55f31c); its panel is the stretched one
    # the Wei story battle: the same screens as the Dream ones, but `win` here leads to the victory still, not the results
    "story-wei-pre-battle": {"texture": "4079.168"},
    "story-wei-battle": {"texture": "4079.148"},
    "story-victory-still": {"caller": "0x59c7bd"},  # the main-path still: X360 still plate with a name plate
    # a gallery movie's captions (caller 0x56a116, one draw per line) come and go; a two-line one is two draws at once
    "gallery-movie-play": {"caller": "0x56a116", "transient": True},
    "gallery-movie-two-line": {"caller": "0x56a116", "texts": 2, "transient": True},
    "gallery-treasure-guide": {"caller": "0x552f3d"},
    "camp-treasure": {"texture": "4060.43"},  # the acquired-treasure grid on the upgrade skills page
    "customize-weapon-pick": {"texture": "4060.37", "without": "4060.13"},  # the weapon list before the attribute list
    "customize-weapon-attributes": {"caller": "0x5956fa"},  # the attribute (upgrade skill) list; its text box
    # Upgrade Skills, after a skill is picked: the officer list (its weapon list is FUN_00526db0's frame, resting at 741
    # in stock) and, after an officer, that officer's weapons (the same frame at 227). The boxes are the thumbnails each
    # page draws behind its rows, by a stock caller of its own
    "customize-upgrade-officers": {"box_caller": "0x527957"},
    "customize-upgrade-weapons": {"box_caller": "0x527b76"},
    "customize-fusion-weapons": {"texture": "4060.6"},  # the weapon list of the fusion; several weapons only after `unlock`
    # the fusion's later steps: the second weapon to fuse (strip 4060.4), the effect list with PROCEED (strip 4060.7) and the
    # confirm dialog over the card (the card's BASE WEAPON label drawn by 0x52ef9e only while it is up)
    "customize-fusion-fuse": {"texture": "4060.4"},
    "customize-fusion-effects": {"texture": "4060.7"},
    "customize-fusion-confirm": {"texture": "4060.37", "quad_caller": "0x52ef9e"},
    "dream-select": {"texture": "4094.5"},
    "dream-members": {"texture": "4094.15"},  # the MEMBERS panel over the scenario select: RECOMMENDED or SELECT MEMBERS
    "dream-member-select": {"texture": "4061.18"},  # the character select Free Mode and Survival share
    # Two players (issue 18): "2P JOINED" (4079.44, drawn by 0x590CC3) beside each screen's own fingerprint. F12 at the
    # Dream select joins player 2 (0x548460) and opens a message box (caller 0x54e76f) that takes the next Return.
    "dream-select-2p": {"texture": "4094.5", "with": "4079.44", "without_caller": "0x54e76f"},
    "dream-member-select-2p": {"texture": "4061.18", "with": "4079.44"},  # 1P's select, then 2P's
    "battle-camp-2p": {"texture": "4079.170", "with": "4079.44"},
    "pre-battle-2p": {"texture": "4079.168", "with": "4079.44"},
    "gallery": {"texture": "4079.169", "without": "4064.7|4064.9|4064.17|4079.105|4079.17"},  # sub-pages draw one of these
    "gallery-original-background": {"texture": "4064.7"},
    "gallery-backgrounds": {"texture": "4064.17"},
    "gallery-weapons": {"texture": "4064.9"},
    "gallery-movies": {"caller": "0x556821"},
    "vs-course": {"caller": "0x5a6774"},  # the course blurb, hidden while the match-settings panel is open
    "vs-team-select": {"texture": "4098.11", "without_caller": "0x5a6774"},  # 4098.11 stays drawn after Escape
    "survival-members": {"caller": "0x54335f"},
    "free-select": {"texture": "4061.18"},  # Free Mode's character select; its officer name is caller 0x543382
    "battle-camp": {"texture": "4079.170"},
    "briefing": {"caller": "0x548f52"},  # stock draw caller of the briefing text (its x moves with the build)
    "pre-battle": {"texture": "4079.168"},
    "pre-battle-weapons": {"caller": "0x5950ec"},
    "pre-battle-weapon-panel": {"caller": "0x59538a"},
    "pre-battle-officers": {"caller": "0x536742"},
    "battle": {"texture": "4079.148"},  # the opening dialog is up by then
    # the pre-battle menu draws its frame and 4079.44; the frame is 4079.223 on stage 1 and 4079.168 on stage 40
    "pause": {"texture": "4079.223|4079.168", "without": "4079.44"},
    "battle-history": {"texture": "4080.38"},  # the entries (caller 0x539f9f) are empty at the start of a battle
    "results": {"texture": "4079.52", "without": "4080.0"},
    # the list of weapons to discard, drawn by FUN_00584300 when the officer a battle's drop goes to holds 8 weapons
    "results-discard": {"box_caller": "0x584375"},
    "save-prompt": {"caller": "0x54e76f"},  # message box, cursor on NO
    # any story chapter's camp, chapter screen (one of the strips 4077.30 to 4077.166), pre-battle and battle
    "story-stage-camp": {"texture": "4060.39"},
    "story-stage-scenario": {"texture": "|".join(f"4077.{30 + m}" for m in range(137))},
    "story-pre-battle": {"texture": "4079.168"},
    "story-battle": {"texture": "4079.148"},
    "story-team-info": {"texture": "4080.7"},  # TEAM INFO's officer list on the story pre-battle menu
    "story-officer-page": {"caller": "0x59538a"},  # an officer's page, cursor on ABILITY ACQUISITION
    # the chapter's text pages, --stage picking the chapter: narration (WO1 4073 in chapters 72-131, WO2 4071 in 0-39),
    # the WO2 talk scene after it (4103), and the WO1 camp talk after a won battle (4105)
    # Free Mode (run 2026-10-25_1426-free1): the team's camp, the story list (4077.171 only there), a story's
    # chapters (the armies' names, as on a story chapter), then the pre-battle map and the battle the story uses
    "free-camp": {"texture": "4060.39"},
    "free-stories": {"texture": "4077.171"},
    "free-chapter": {"caller": "0x588ac8"},
    "free-pre-battle": {"texture": "4079.168"},
    "free-battle": {"texture": "4079.148"},
    "story-stage-narration": {"any": [{"caller": "0x561111"}, {"caller": "0x55f31c"}]},
    "story-stage-talk": {"caller": "0x59a785"},
    "story-victory-talk": {"any": [{"caller": "0x59c7bd"}, {"caller": "0x59a785"}]},
    "ability-acquisition": {"texture": "4080.28"},  # the officer's next ability and its conditions
    # NEW CHARACTER, the first page after a chapter's camp talk when an officer joins: the pages after it draw 4074.0
    # too, the results with its 4079.52 and "a new scenario" with the scenario plates 4079.151
    "story-new-character": {"texture": "4074.0", "without": "4079.151|4079.52"},
    # VS: character select (three picks a side, the player picks COM's too), its confirmation, the battle (stage 68,
    # TAG TEAM) and its menu (RETRY / CHANGE CHARACTER / MAIN MENU), which Escape opens mid-match (run vs-a)
    "vs-character-select": {"texture": "4099.1"},
    "vs-confirm": {"texture": "4099.20", "without": "4099.1"},
    "vs-battle": {"texture": "4081.8"},
    "vs-pause": {"texture": "4081.40", "without": "4079.44"},
    # in-engine events with spoken lines: a caption (caller 0x49dace) is up for seconds at a time
    "opening-event": {"caller": "0x49dace", "transient": True},  # after FIGHT, on stages that have one (40)
    "victory-event": {"caller": "0x49dace", "transient": True},  # after `win`, on stages that have one (133)
}


def slow(screen: str, gap: float = 1.0) -> dict:
    """The screen's fingerprint plus a wait after it shows: it is drawn some time before it takes input."""
    return {**SCREENS[screen], "gap": gap}


def shows(seen: dict, until: dict) -> bool:
    if "any" in until:  # either fingerprint
        return any(shows(seen, one) for one in until["any"])
    drawn = {q["texture"] for q in seen["textures"]}
    if "box_caller" in until:  # a plain box, such as a banner plate piece; "|" between alternatives
        return any(b["caller"] in until["box_caller"].split("|") for b in seen.get("boxes", []))
    if "caller" in until:  # `lines`: a text of that many lines; `texts`: at least that many texts of the caller at once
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


# A route picks its stage as a player does, on the select screen: no stage is written into the game.
DREAM_STAGES = [*range(40, 68), *range(132, 144)]  # the Dream grid in cursor order, 10 a row (confirm at 0x5486EF)
# The four stories of the story select's left column (0x6D5710): chapter slots 0-7 on the top row, then 16-22 on
# the row below, where slot 16 + b sits under slot 1 + b. The right column is Z sets 0-3 (stages 8j to 8j + 7) and
# Orochi (32-39), one row each.
STORIES = [(107, 121, 90, 96, 82, 79, 108, 130, 76, 117, 88, 98, 127, 72, 125),
           (119, 97, 85, 95, 112, 99, 126, 128, 92, 77, 123, 104, 74, 73, 100),
           (93, 86, 110, 109, 118, 91, 116, 129, 80, 105, 103, 106, 122, 75, 87),
           (81, 124, 115, 89, 84, 94, 102, 131, 114, 83, 78, 120, 111, 113, 101)]
# Steps the driver fills (game_harness.route), compared by identity: a stage's keys from --stage, or a cursor
# moved a key at a time while the driver reads the game's own cursor.
DREAM_STEP, STORY_STEP, CHAPTER_STEP = {"stage": "dream"}, {"stage": "story"}, {"stage": "chapter"}  # filled by route
MOVIE_STEP = {"pick": "movie"}  # filled by route: the cursor moves to --movie
NARRATION_STEP = {"pick": "narration"}  # filled by route: wait for the chapter's narration, as its stage needs
OFFICER_STEP = {"pick": "officers"}  # filled by route: the team --officer names
TEAMS_STEP = {"pick": "teams"}  # filled by route: player 1's three --officer names, then player 2's
FREE_STAGE_STEP = {"pick": "free stage"}  # filled by route: the story and chapter of --stage
CAMP_NEXT_STEP = {"pick": "camp next"}  # filled by route: the camp cursor moves to NEXT
STORY_FIRST_STEP = {"pick": "story first"}  # filled by route: the story select cursor moves to Shu
DISCARD_STEP = {"pick": "discard"}  # filled by route: the played officer holds 8 weapons and a ninth drops
UPGRADE_STEP = {"pick": "upgrade"}  # filled by route: skill 0 is makeable from the first officer's first weapon


def title_index(stage: int) -> int:
    """The stage's title index m, shared by every stage-name texture: the chapter strip is 4077.(30 + m)."""
    return stage if stage < 68 else stage - 4 if stage <= 128 else 124 if stage <= 131 else stage - 7


def wrapped(delta: int, size: int, ahead: str, back: str) -> list[str]:
    """The fewest keys that move a cursor ``delta`` places on a wrapping row or column of ``size``."""
    delta %= size
    return [ahead] * delta if delta <= size // 2 else [back] * (size - delta)


def dream_keys(stage: int, cursor: int) -> list[str]:
    if stage not in DREAM_STAGES:
        raise ValueError(f"stage {stage} is not a Dream scenario; Dream stages are 40-67 and 132-143")
    target = DREAM_STAGES.index(stage)
    return (wrapped(target % 10 - cursor % 10, 10, "Right", "Left")
            + wrapped(target // 10 - cursor // 10, 4, "Down", "Up"))


def story_keys(stage: int) -> tuple[list[str], list[str]]:
    """The story select keys from its first row (Shu), then the chapter keys from the first chapter."""
    if stage < 32:
        return ["Right"] + ["Down"] * (stage // 8), ["Right"] * (stage % 8)
    if stage < 40:
        return ["Right", "Up"], ["Right"] * (stage - 32)
    for row, chapters in enumerate(STORIES):
        if stage in chapters:
            slot = chapters.index(stage)
            return ["Down"] * row, ["Right"] * slot if slot < 8 else ["Right"] * (slot - 7) + ["Down"]
    raise ValueError(f"stage {stage} is not a story chapter; story stages are 0-39 and 72-131")


def strip(stage: int) -> dict:
    return {"texture": f"4077.{30 + title_index(stage)}"}


# Space skips a battle's opening and closing scenes (about 70 s and 25 s in chapter 107); it plays no battle action and
# does not turn a talk page (run 2026-10-25_1512-skipkeys; Escape and Return skip neither)
SKIP = ["space"]
UNLOCK_STEP = {"action": "unlock"}  # every officer gets four weapons: the rest of the run is no longer the plain save


def pre_battle_exit(menu: str) -> list:
    """MAIN MENU on a pre-battle screen: Up wraps to it; a prompt whose cursor starts on NO names the title screen
    but leads to the main menu, cursor on the mode that was played."""
    return [*[([key], None) for key in ("Up", "Up")], (["Return"], slow("save-prompt")),
            (["Left"], None), (["Return"], SCREENS[menu])]


def battle_exit(menu: str) -> list:
    """Pause, MAIN MENU, then the battle-lost warning (cursor on NO again), as `pause` to menu@dream does."""
    return [(["Escape"], SCREENS["pause"]),
            *[([key], None) for key in ("Up", "Up")], (["Return"], slow("save-prompt")),
            (["Left"], None), (["Return"], {"seconds": 1.0}),
            (["Left"], None), (["Return"], SCREENS[menu])]


STORY_RESULTS_EXIT = [(["Escape"], {**slow("results", 2.0), "every": 3}), (["Return"], slow("save-prompt")),
                      (["Return"], None), (["Return"], SCREENS["story-stage-camp"])]


# (from, to, steps): each step is (keys or one request, screen to wait for); a bare key list is one
# step that waits for the destination screen. A move up a level that leaves a submenu cursor on the
# item it opened ends with the keys that put the cursor back, so the move down works again.
# An edge enters this table only after it worked in a run; each group names its run (2026-10-11_
# runs, since removed from work/runtime-tests/). A back edge that sends several keys sends a key that a
# menu still sliding in drops, so one that has to leave the cursor on an item sends each key as its
# own step. A fingerprint that is only drawn while a screen slides in (not steady) breaks the next route.
# Drop an edge that fails twice.
EDGES = [
    # the tour, 0202-tour; 0207-B
    ("boot", "title", [(["Escape"], {**SCREENS["title"], "every": 4})]),  # skips the logos and movie
    ("title", "menu@story", ["Return"]),
    # idle at the title until the demo plays (about 15 s, past the loading screen 4067), 2026-11-23_1707-z-logo3-b
    ("title", "attract-demo", [([], SCREENS["attract-demo"])]),
    ("attract-demo", "title", [(["Return"], SCREENS["title"])]),  # any key ends the demo
    ("menu@story", "menu@option", ["Up", "Up"]),
    ("menu@option", "menu@story", ["Down", "Down"]),
    ("menu@story", "menu@dream", ["Down", "Down"]),
    ("menu@dream", "menu@story", ["Up", "Up"]),
    ("menu@dream", "menu@gallery", ["Down", "Down", "Down"]),
    ("menu@gallery", "menu@dream", ["Up", "Up", "Up"]),
    ("menu@option", "options", ["Return"]),
    ("options", "game-settings", ["Return"]),
    ("game-settings", "menu@option", ["Escape", "Escape"]),
    # the select opens on the story last entered or played; the camp edges back put the cursor on Shu by its texture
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
                                     (["Return"], slow("battle-camp", 2.0))]),  # first scenario, EASY, team; the story camp's plates fade out for seconds after its fingerprint shows
    # issue 18 (runs 2026-11-12_2207-i18-fp, 2026-11-12_2210-i18-route): the MEMBERS panel after the difficulty and the
    # member select it opens. Shift_L (Random) fills a slot at random; the edge picks --officer as Free Mode's does,
    # then Return confirms the three. Only a cleared stage offers the panel (inferred: stage 143 set uncleared skipped
    # it, run 2026-11-12_2200-i18-uncleared); full-unlock has every stage cleared
    ("dream-select", "dream-members", [(DREAM_STEP, None), *[([key], None) for key in ("Return", "Left", "Left", "Left")],
                                       (["Return"], SCREENS["dream-members"])]),
    ("dream-members", "battle-camp", [(["Return"], slow("battle-camp", 2.0))]),  # RECOMMENDED
    ("dream-members", "dream-member-select", ["Right", "Return"]),  # SELECT MEMBERS
    ("dream-member-select", "battle-camp", [(OFFICER_STEP, None), (["Return"], slow("battle-camp", 2.0))]),  # --officer
    # issue 18 (run 2026-11-12_2352-i18-2p-route): two players. The camp and the pre-battle read each player's menu
    # word (0x5ADC60) in turn and act on the first that has input, and the keyboard drives both (player 2's default
    # keys are the arrows, 0x5E27C0), so the keys go to player 1 until player 1 has confirmed NEXT or FIGHT; the step
    # goes on once both have (camp state [0xC268D8] +0x20, +0x24; 0x535140). Player 2's cursor starts on ABILITIES
    # (camp) or WEAPON (pre-battle), and Up wraps it to the last row.
    ("dream-select", "dream-select-2p", [(["F12"], {"caller": "0x54e76f"}), (["Return"], SCREENS["dream-select-2p"])]),
    ("dream-select-2p", "dream-member-select-2p", [(DREAM_STEP, None),
                                                   *[([key], None) for key in ("Return", "Left", "Left", "Left")],
                                                   (["Return"], SCREENS["dream-members"]),
                                                   (["Right", "Return"], SCREENS["dream-member-select-2p"])]),
    ("dream-member-select-2p", "battle-camp-2p", [(TEAMS_STEP, None), ([], slow("battle-camp-2p", 2.0))]),  # --officer x6
    ("battle-camp-2p", "pre-battle-2p", [*[([key], None) for key in ("Up", "Return", "Up")],  # both on NEXT
                                         (["Return"], SCREENS["briefing"]),
                                         (["Escape"], SCREENS["pre-battle-2p"])]),
    ("pre-battle-2p", "battle", [*[([key], None) for key in ("Up", "Return", "Up", "Return")],  # both on FIGHT
                                 (SKIP, {**slow("battle", 3.0), "every": 3})]),
    # NEXT. Some scenarios play a movie first (stage 140: movie201, its first caption 17 s in, still running 90 s in;
    # runs 2026-11-15_2259-fixes-e410, 2026-11-16_0003-dc-camp140): the camp stays drawn under it, so the step waits
    # for the briefing or the movie's caption, and Escape then skips the movie, as at boot. With no movie the
    # briefing is up already and the Escape step sends nothing.
    ("battle-camp", "briefing", [(["Up", "Return"], {"any": [SCREENS["briefing"], {"caller": "0x56a116"}]}),
                                 (["Escape"], {**SCREENS["briefing"], "every": 3})]),
    ("briefing", "pre-battle", ["Escape"]),
    # FIGHT; the battle's fingerprint shows at its first frame, and the first Escape in the next seconds is lost
    ("pre-battle", "battle", [(["Up", "Return"], None), (SKIP, {**slow("battle", 3.0), "every": 3})]),
    ("battle", "pause", ["Escape"]),
    ("pause", "battle", ["Escape"]),
    # VS: a row refuses a character it already has; Down changes the force, so the third pick is another force's
    ("vs-team-select", "vs-character-select", ["Return"]),
    ("vs-character-select", "vs-confirm", [*[([key], None) for key in ("Return", "Right", "Return", "Down", "Return",
                                                                      "Return", "Right", "Return", "Right")],
                                           (["Return"], SCREENS["vs-confirm"])]),
    ("vs-confirm", "vs-battle", [(["Return"], slow("vs-battle", 3.0))]),
    ("vs-battle", "vs-pause", ["Escape"]),
    # MAIN MENU is the last item, and the cursor starts on the first: Up wraps to it (Down Down hit CHANGE CHARACTER
    # in the menu Escape opens mid-match, run fid-vsback)
    ("vs-pause", "menu@vs", [(["Up"], None), (["Return"], slow("save-prompt")),
                             (["Left"], None), (["Return"], slow("menu@vs", 3.0))]),
    # the events play themselves: the battle follows the opening one, and Escape skips the victory one (run fid-win)
    ("pre-battle", "opening-event", [(["Up", "Return"], {**SCREENS["opening-event"], "gap": 0})]),
    ("opening-event", "battle", [([], slow("battle", 3.0))]),
    ("battle", "victory-event", [({"action": "win"}, {**SCREENS["victory-event"], "gap": 0})]),
    ("victory-event", "results", [(["Escape"], {**slow("results", 2.0), "every": 3})]),
    # MAIN MENU ends the battle after a prompt whose cursor starts on NO; it names the title screen but leads to the
    # main menu, cursor on DREAM MODE (run fid-exit)
    ("pre-battle", "menu@dream", [*[([key], None) for key in ("Up", "Up")], (["Return"], slow("save-prompt")),
                                  (["Left"], None), (["Return"], SCREENS["menu@dream"])]),
    # from a battle a second prompt, cursor on NO again, warns that the battle is lost unless it was saved (fid-exit2)
    ("pause", "menu@dream", [*[([key], None) for key in ("Up", "Up")], (["Return"], slow("save-prompt")),
                             (["Left"], None), (["Return"], {"seconds": 1.0}),
                             (["Left"], None), (["Return"], SCREENS["menu@dream"])]),
    # the results screen takes no input while it counts up; a stage's victory event (caption caller 0x49dace) comes
    # first and waits, and Escape skips it as a player can (run fid-win, stage 133)
    ("battle", "results", [({"action": "win"}, {"any": [SCREENS["results"], {"caller": "0x49dace"}]}),
                           (["Escape"], {**slow("results", 2.0), "every": 3})]),
    # the drops are stand-ins for the records a weapon pickup writes, one per officer (stage_discard); each Return waits
    # for its screen to take input (the weapon-acquired page is caller 0x585242). Runs wlr-discard and wlr-en
    ("battle", "results-discard", [(DISCARD_STEP, None),
                                   ({"action": "win"}, {"any": [SCREENS["results"], {"caller": "0x49dace"}]}),
                                   (["Escape"], {**slow("results", 2.0), "every": 3}),
                                   (["Return"], {"caller": "0x585242", "gap": 1.5}),
                                   (["Return"], SCREENS["results-discard"])]),
    # after the pick the other two officers' weapon-acquired pages follow, one Return each, then the save prompt
    # (run ds-3rec; a drop for the played officer alone leaves the next officer's page empty and it never accepts input)
    ("results-discard", "save-prompt", [(["Return"], {"caller": "0x585242", "gap": 1.5}),
                                        (["Return"], {"caller": "0x585242", "gap": 1.5}),
                                        (["Return"], SCREENS["save-prompt"])]),
    ("results", "save-prompt", ["Return"]),
    ("save-prompt", "menu@dream", [(["Return"], None), (["Return"], SCREENS["menu@dream"])]),
    # 1107-B: VS and Survival menus, the options pages
    ("menu@story", "menu@vs", ["Down", "Down", "Down"]),
    ("menu@vs", "menu@story", ["Up", "Up", "Up"]),
    ("menu@vs", "menu@survival", ["Down"]),
    ("menu@survival", "menu@vs", ["Up"]),
    ("menu@vs", "vs-course", ["Return"]),
    ("vs-course", "menu@vs", ["Escape"]),
    ("vs-course", "vs-team-select", ["Return"]),
    ("vs-team-select", "vs-course", ["Escape"]),
    # Free Mode, the item above DREAM MODE (runs sanzang-fix, 2026-10-24_1558-sanzang-route)
    ("menu@dream", "menu@free", ["Up"]),
    ("menu@free", "menu@dream", ["Down"]),
    ("menu@free", "free-select", ["Return"]),
    ("free-select", "menu@free", ["Escape"]),
    ("menu@survival", "survival-members", ["Return"]),
    ("survival-members", "menu@survival", ["Escape"]),
    ("options", "options-controller", ["Down", "Return", "Return"]),  # also 0207-B
    ("options-controller", "options", [(["Escape"], None), (["Escape"], None), (["Up"], None)]),  # a sub list sits between; Up undoes the Down
    # 2026-10-25_1641-controls: Button Settings, the fourth row; `screen` there lists every binding as text
    ("options-controller", "options-controller-buttons", ["Down", "Down", "Down", "Return"]),
    ("options-controller-buttons", "options-controller", [(["Escape"], SCREENS["options-controller"]),
                                                          (["Up"], None), (["Up"], None), (["Up"], None)]),
    ("options", "options-graphics", ["Down", "Down", "Down", "Return"]),
    ("options-graphics", "options", [(["Escape"], None), (["Up", "Up", "Up"], None)]),
    # from the first row; in a window (the harness) the cursor skips the greyed BRIGHTNESS row
    ("options-graphics", "options-advanced", ["Down", "Down", "Down", "Return"]),
    ("options-advanced", "options-graphics", [(["Escape"], None)]),
    # 0211-B2: the gallery pages
    ("gallery", "gallery-backgrounds", ["Return", "Return"]),
    ("gallery-backgrounds", "gallery", ["Escape", "Escape"]),
    ("gallery", "gallery-original-background", ["Down", "Return"]),
    ("gallery-original-background", "gallery", ["Escape", "Up"]),
    ("gallery", "gallery-weapons", ["Down", "Down", "Return"]),
    ("gallery-weapons", "gallery", ["Escape", "Up", "Up"]),
    ("gallery", "gallery-movies", ["Down", "Down", "Down", "Return"]),
    ("gallery-movies", "gallery", ["Escape", "Up", "Up", "Up"]),
    # 1107-C, 1107-C2, 1107-C4: the Shu camp and its pages
    ("story-select", "story-z-camp", ["Right", "Return"]),
    ("story-z-camp", "story-select", [(["Escape"], None), (["Left"], {"texture": "4082.0"})]),  # left column
    ("story-camp", "camp-officers", ["Return"]),
    ("camp-officers", "story-camp", ["Escape"]),
    ("story-camp", "camp-weapons", ["Down", "Return"]),
    ("camp-weapons", "story-camp", ["Escape", "Up"]),
    ("camp-weapons", "camp-weapon-panel", ["Return"]),
    ("camp-weapon-panel", "camp-weapons", ["Escape"]),
    ("story-camp", "camp-customize", ["Down", "Down", "Down", "Down", "Return"]),
    ("camp-customize", "story-camp", ["Escape", "Down", "Down"]),
    # run 2026-12-03_2309-hs-before: CHARACTER GROWTH is the camp's fourth row; Escape leaves the cursor on it
    ("story-camp", "camp-growth", ["Down", "Down", "Down", "Return"]),
    ("camp-growth", "story-camp", ["Escape", "Up", "Up", "Up"]),
    ("camp-growth", "camp-growth-points", ["Return"]),
    ("camp-growth-points", "camp-growth", ["Escape"]),
    ("camp-customize", "customize-upgrade-skills", ["Return"]),
    ("customize-upgrade-skills", "camp-customize", ["Escape"]),
    # runs wlr-upgrade and wlr-en: `unlock`, skill 0's count 0 and effect 0 on officer 0's weapon, then OK on the skill list
    # and OK on the first officer
    ("camp-customize", "customize-upgrade-officers", [(UNLOCK_STEP, None), (UPGRADE_STEP, None),
                                                      (["Return"], {**SCREENS["customize-upgrade-skills"], "gap": 1.0}),
                                                      (["Return"], SCREENS["customize-upgrade-officers"])]),
    ("customize-upgrade-officers", "customize-upgrade-weapons", ["Return"]),
    ("customize-upgrade-weapons", "customize-upgrade-officers", ["Escape"]),
    # the skill list's names stay drawn under the officer page, so Escape waits a fixed time instead of for them
    ("customize-upgrade-officers", "customize-upgrade-skills", [(["Escape"], {"seconds": 1.5})]),
    ("camp-customize", "customize-fusion-officers", ["Down", "Return"]),
    ("customize-fusion-officers", "camp-customize", ["Escape", "Up"]),
    ("camp-customize", "customize-weapon-upgrade", ["Down", "Down", "Return"]),
    ("customize-weapon-upgrade", "camp-customize", ["Escape", "Up", "Up"]),
    # 1107-C2, 1107-C4: the Z camp and its scenario select (Z narration is a dead end)
    ("story-z-camp", "story-z-scenario", ["Up", "Return"]),  # NEXT
    ("story-z-scenario", "story-z-camp", ["Escape", "Down"]),
    ("story-z-scenario", "story-z-scenario-3", ["Right", "Right", "Right"]),
    ("story-z-scenario-3", "story-z-scenario", ["Left", "Left", "Left"]),
    ("story-z-scenario", "story-z-narration", [(["Right"], None), (["Return"], None),
                                              (["Left", "Left", "Left", "Return"], SCREENS["story-z-narration"])]),
    # fixups3 runs (see work/fixups3/HANDOFF.md): the Z still pages after the narration, also dead ends
    ("story-z-narration", "story-z-still", [(["Return"], {**SCREENS["story-z-still"], "every": 2})]),
    ("story-z-still", "story-z-still-2", [(["Return"], {"seconds": 3}), ([], SCREENS["story-z-still-2"])]),
    # run zz-ex8, zz-routes-*: the Orochi and Wei tabs; the Wei narration, its battle and the victory still (all no way back)
    ("story-select", "story-orochi-camp", ["Right", "Up", "Return"]),
    ("story-orochi-camp", "story-select", [(["Escape"], None), (["Left"], {"texture": "4082.0"})]),
    ("story-orochi-camp", "story-orochi-scenario", ["Up", "Return"]),  # NEXT
    ("story-orochi-scenario", "story-orochi-camp", ["Escape", "Down"]),
    ("story-select", "story-wei-camp", ["Down", "Return"]),
    ("story-wei-camp", "story-select", [(["Escape"], None), (["Up"], {"texture": "4082.0"})]),
    ("story-wei-camp", "story-wei-scenario", ["Up", "Return"]),
    ("story-wei-scenario", "story-wei-camp", ["Escape", "Down"]),
    # difficulty page, EASY, then the opening movies: Escape skips one each, so it is resent until the narration shows
    ("story-wei-scenario", "story-narration", [(["Return"], None), (["Left", "Left", "Left", "Return"], None),
                                               (["Escape"], {**SCREENS["story-narration"], "every": 3})]),
    ("story-narration", "story-wei-pre-battle", ["Escape"]),  # End
    ("story-wei-pre-battle", "story-wei-battle", [(["Up", "Return"], None), (SKIP, {**slow("story-wei-battle", 3.0), "every": 3})]),
    ("story-wei-battle", "story-victory-still", [({"action": "win"}, None), (SKIP, {**SCREENS["story-victory-still"], "every": 3})]),
    # the gallery's treasure guide, and movies by position (Left or Right x19 reaches the first or last of the 19)
    ("gallery", "gallery-treasure-guide", ["Down", "Down", "Down", "Down", "Return"]),
    ("gallery-treasure-guide", "gallery", ["Escape", "Up", "Up", "Up", "Up"]),
    ("gallery-movies", "gallery-movie-play", [(MOVIE_STEP, None),
                                              (["Return"], {**SCREENS["gallery-movie-play"], "gap": 0})]),
    ("gallery-movies", "gallery-movie-two-line", [(["Right"] * 19 + ["Left"] * 3 + ["Return"],
                                                  {**SCREENS["gallery-movie-two-line"], "gap": 0})]),
    ("gallery-movie-play", "gallery-movies", ["Escape"]),
    ("gallery-movie-two-line", "gallery-movies", ["Escape"]),
    # customize: the weapon upgrade's weapon and attribute lists; the fusion's weapons (`unlock` gives four each); the treasure grid
    ("customize-weapon-upgrade", "customize-weapon-pick", ["Return"]),
    ("customize-weapon-pick", "customize-weapon-upgrade", ["Escape"]),
    ("customize-weapon-pick", "customize-weapon-attributes", ["Return"]),
    ("customize-weapon-attributes", "customize-weapon-pick", ["Escape"]),
    ("customize-fusion-officers", "customize-fusion-weapons", [(UNLOCK_STEP, None), (["Return"], SCREENS["customize-fusion-weapons"])]),
    ("customize-fusion-weapons", "customize-fusion-officers", ["Escape"]),
    # run fusion-cell-2 (2026-10-28): after `unlock` the first weapon is the base, Great Spear the weapon to fuse, Add Attack
    # (300, within the 647 growth points) the effect; Escape on the effects goes back to the base weapon, not the second step
    ("customize-fusion-weapons", "customize-fusion-fuse", ["Return"]),
    ("customize-fusion-fuse", "customize-fusion-weapons", ["Escape"]),
    ("customize-fusion-fuse", "customize-fusion-effects", ["Down", "Return"]),
    ("customize-fusion-effects", "customize-fusion-weapons", ["Escape"]),
    ("customize-fusion-effects", "customize-fusion-confirm", [(["Return"], {"seconds": 1.0}),
                                                              (["Down", "Down", "Return"], SCREENS["customize-fusion-confirm"])]),
    ("customize-fusion-confirm", "customize-fusion-effects", ["Escape"]),
    ("customize-upgrade-skills", "camp-treasure", ["Tab"]),
    ("camp-treasure", "customize-upgrade-skills", ["Escape"]),
    # 1107-D, 1107-D2, 1107-D3: the pre-battle pages and the pause pages
    ("pre-battle", "pre-battle-weapons", ["Return"]),
    ("pre-battle-weapons", "pre-battle", ["Escape"]),
    ("pre-battle-weapons", "pre-battle-weapon-panel", ["Return"]),
    ("pre-battle-weapon-panel", "pre-battle-weapons", ["Escape"]),
    ("pre-battle", "pre-battle-officers", ["Down", "Down", "Down", "Down", "Return"]),
    ("pre-battle-officers", "pre-battle", ["Escape", "Down", "Down", "Down"]),  # 7 items: 4 + 3 wraps to the top
    ("pause", "battle-history", ["Down", "Down", "Down", "Return"]),
    ("battle-history", "pause", ["Escape", "Up", "Up", "Up"]),
    # any story chapter, picked on its chapter screen (no way back: a run plays one story chapter)
    ("story-select", "story-stage-camp", [(STORY_STEP, None), (["Return"], SCREENS["story-stage-camp"])]),
    # NEXT, then the chapter's strip; keys sent while the chapter screen slides in are lost (run v-s76)
    ("story-stage-camp", "story-stage-scenario", [(CAMP_NEXT_STEP, None),
                                                  (["Return"], slow("story-stage-scenario", ARRIVE_GAP)),
                                                  (CHAPTER_STEP, None)]),
    # difficulty page, EASY, then any opening movie, narration or still page until the pre-battle screen
    ("story-stage-scenario", "story-pre-battle", [(["Return"], None), (["Left", "Left", "Left", "Return"], None),
                                                  (["Escape"], {**SCREENS["story-pre-battle"], "every": 3})]),
    ("story-pre-battle", "story-battle", [(["Up", "Return"], None), (SKIP, {**slow("story-battle", 3.0), "every": 3})]),
    # Free Mode: three officers (each Return fills the next team slot), NEXT, the story and chapter, Return twice (the
    # second takes the difficulty the cursor starts on), then the battle (run 2026-10-25_1426-free1)
    ("free-select", "free-camp", [(OFFICER_STEP, None), ([], slow("free-camp", ARRIVE_GAP))]),
    ("free-camp", "free-stories", [(["Up", "Return"], slow("free-stories", ARRIVE_GAP))]),
    ("free-stories", "free-chapter", [(FREE_STAGE_STEP, None)]),
    ("free-chapter", "free-pre-battle", [(["Return"], None), (["Return"], slow("free-pre-battle", ARRIVE_GAP))]),
    ("free-pre-battle", "free-battle", [(["Up", "Return"], None), (SKIP, {**slow("free-battle", 3.0), "every": 3})]),
    # a chapter's pages: Escape skips any opening movie until the narration shows; Return (Next) pages through any
    # narration to the talk. Chapters differ: Z chapter 0 has a talk and no narration (run 2026-10-25_1413-ztalk)
    ("story-stage-scenario", "story-stage-narration", [(["Return"], None), (["Left", "Left", "Left", "Return"], None),
                                                       (NARRATION_STEP, None)]),
    ("story-stage-scenario", "story-stage-talk", [(["Return"], None), (["Left", "Left", "Left", "Return"], None),
                                                  (["Return"], {**SCREENS["story-stage-talk"], "every": 2})]),
    ("story-stage-narration", "story-stage-talk", [(["Return"], {**SCREENS["story-stage-talk"], "every": 2})]),
    ("story-stage-narration", "story-pre-battle", [(["Escape"], {**SCREENS["story-pre-battle"], "every": 3})]),
    ("story-stage-talk", "story-pre-battle", [(["Escape"], {**SCREENS["story-pre-battle"], "every": 3})]),
    ("story-battle", "story-victory-talk", [({"action": "win"}, None), (SKIP, {**SCREENS["story-victory-talk"], "every": 3})]),
    # End on the talk, on a save where the chapter adds an officer: --save new-game, --stage 107 adds Ginchiyo Tachibana
    # (run 2026-10-30_1220-rc-ng1). Its page draws the post-battle panel 0x582E10, where v0.2.0 crashed.
    ("story-victory-talk", "story-new-character", ["Escape"]),
    # 2026-10-22_2103-route-ability: Ability Acquisition of the first officer (the save picks which ability shows:
    # work/saves/ability-next-N); TEAM INFO is the third item, so the way back moves the cursor up to the top
    ("story-pre-battle", "story-team-info", ["Down", "Down", "Return"]),
    ("story-team-info", "story-officer-page", ["Return"]),
    ("story-officer-page", "ability-acquisition", ["Return"]),
    ("ability-acquisition", "story-officer-page", ["Escape"]),
    ("story-officer-page", "story-team-info", ["Escape"]),
    ("story-team-info", "story-pre-battle", [(["Escape"], SCREENS["story-pre-battle"]), (["Up"], None),
                                             (["Up"], None)]),
    # Ways out of the story and Free Mode dead ends, so that a check can visit its screens in any order (runs
    # 2026-11-13_0028-rg-z, _0028-rg-wei, _0030-rg-wb, _0030-rg-fb, _0032-rg-vs, _0046-rg-fc). The Z talk pages
    # (story-z-still-2 is the last of them) end on the pre-battle screen when skipped, as a chapter's talk does
    ("story-z-still-2", "story-pre-battle", [(["Escape"], {**SCREENS["story-pre-battle"], "every": 3})]),
    # a pre-battle screen's MAIN MENU leads to the menu of its mode, cursor on that mode (the dream edge above, in each mode)
    ("story-pre-battle", "menu@story", pre_battle_exit("menu@story")),
    ("story-wei-pre-battle", "menu@story", pre_battle_exit("menu@story")),
    ("free-pre-battle", "menu@free", pre_battle_exit("menu@free")),
    # a battle's pause menu: MAIN MENU, then both prompts (the `pause` to menu@dream edge above, in each mode)
    ("story-battle", "menu@story", battle_exit("menu@story")),
    ("story-wei-battle", "menu@story", battle_exit("menu@story")),
    ("free-battle", "menu@free", battle_exit("menu@free")),
    # after a chapter's victory: Escape skips the talk or still to the results; the save prompt (cursor on NO) names
    # an overwrite, then a cancelled save, and the chapter's camp follows
    ("story-victory-still", "story-stage-camp", STORY_RESULTS_EXIT),
    ("story-victory-talk", "story-stage-camp", STORY_RESULTS_EXIT),
    # the chapter select opens on the chapter just played, so its fingerprint is the plates every cursor position draws
    # (4082.28), not 4082.0|4082.4; the main menu is one Escape on, whichever chapter the cursor is on
    # a chapter that adds an officer (run 2026-11-13_1045-rg-qn, --save new-game): Next shows the results, which take
    # Next after they count up, then a page that a new scenario is available, which needs two Nexts, then the save prompt
    ("story-new-character", "story-stage-camp", [(["Return"], {**slow("results", 2.0), "every": 3}),
                                                 (["Return"], {"seconds": 3.0}), (["Return"], {"seconds": 3.0}),
                                                 (["Return"], slow("save-prompt")), (["Return"], None),
                                                 (["Return"], SCREENS["story-stage-camp"])]),
    ("story-stage-camp", "menu@story", [(["Escape"], {"texture": "4082.28"}), (["Escape"], SCREENS["menu@story"])]),
    # Free Mode backs out one page per Escape: chapter, stories, camp, the character select
    ("free-chapter", "free-stories", ["Escape"]),
    ("free-stories", "free-camp", ["Escape"]),
    ("free-camp", "free-select", ["Escape"]),
]
EDGES = [(source, destination, [(steps, SCREENS[destination])] if isinstance(steps[0], str) else steps)
         for source, destination, steps in EDGES]  # every edge as its steps: a bare key list waits for its destination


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
    legs += ["battle"] if script is not None and name not in PAUSE_SOURCES else []  # a battle the script can fire in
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
