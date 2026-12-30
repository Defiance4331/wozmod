# Changelog

All notable changes to wozmod are listed here, newest first.

## [Unreleased]

## [0.4.0] - 2026-12-30

### Added

- Two **Full+** options under **Graphics → Advanced** (set **Quality** to **Customize**) for single-player
  battles:
  - **Fog Distance → Full+** triples how far you can see terrain, troops and objects while keeping each stage's
    fog look.
  - **Characters → Full+** keeps nearby foot soldiers moving and fighting beyond the original display limit, so
    troops do not disappear in crowded fights. More enemies can hit you at once.
  - With both set to **Full+**, distant formations march into view before entering the battle around you.
    Distant soldiers follow bridges and go around walls. They can keep fighting as you approach, but
    you can only hit each other once they enter the active battle area. Loading a saved battle keeps
    the original placement.
  - Split screen keeps the original limits. Choices are saved in `wozmod/settings.ini`, while your save file keeps
    the normal `Full` value.
- Nintendo Switch button prompts (`A`/`B`/`X`/`Y`, `L`/`R`/`ZL`/`ZR`, `+`/`-`, and `L`/`R` stick icons) for
  Switch Pro, Joy-Con and similar controllers.
- Much sharper English lettering on menus, the HUD, stage names, chapters, battle popups, item pickups and
  completion badges, so everything stays crisp on large screens.
- Updated officer banners and Dream cards with original Warriors Orochi 2 portraits (or PSP portraits for
  officers not in Warriors Orochi 2) and sharp names on top. Mode, VS and kingdom emblem plates keep their
  original art.
- With English text enabled, finishing a Warriors Orochi 1 or 2 story plays that game's English credits.
  Orochi's own ending keeps the Musou Orochi Z credits.
- Automatic [bug reports](docs/reporting-bugs.md) in `wozmod/reports`. After a crash or forced exit,
  start the game once more to recover the report. Nothing is uploaded automatically.

### Changed

- Most controllers now work out of the box with the camera on the right stick, and other joysticks can still be
  mapped manually. Each controller is tracked separately when switching button prompts or reconnecting.
- Menus use sharper artwork without bloating load times or memory.
- Crowded battles use less memory and take less work to draw, especially with Full+ enabled.
- Installing is much faster, and Linux releases now run on older Linux systems.
- Updates are faster too: matching text, art, voices and movies are kept in place, and missing or damaged files
  are repaired automatically.

### Fixed

- Night skies stay dark during the opening flyover with bloom enabled, including at Chi Bi
  ([#34](https://github.com/Defiance4331/wozmod/issues/34)).
- Chained projectiles and battles using more than 2 GB of memory under Proton no longer crash the game.
- If part of the mod fails to apply at startup, wozmod undoes that part cleanly instead of leaving it
  half-applied and notes what went wrong in the bug report.
- Hair, plumes and capes swing smoothly through frame drops and above 60 FPS instead of streaking or snapping
  straight.
- Pausing and finishing a battle above 60 FPS fade smoothly to black instead of cutting straight to the menu.
- Controller and keyboard inputs respond one frame sooner in both English and Japanese modes.
- During True Musou close-ups, officers grip their weapon handles cleanly instead of missing the handle or
  clipping their fingers through it, including two of Gyūki's club handles. Every other move keeps its original
  animation.
- Allies attack the enemy commander normally instead of taking tiny steps without swinging, while still leaving
  the finishing blow to you.
- On stages with tall minimaps, battle dialogue now sits below sliding minimap notifications so the speaker on
  the right is no longer covered. Both speakers stay level, and longer lines grow downward.
- In Dream Mode cutscenes, English lines start right before their first sound so characters keep their mouths
  shut until they speak, as Xing Cai does at Clash at Shizugatake
  ([#32](https://github.com/Defiance4331/wozmod/issues/32)).
- Nine treasure hints now match Musou Orochi Z, including the ambush at Yang Ping Gate, the enemy defeats at
  Kanegasaki, the gate objectives at Cheng Du and Nagashino, and timing, personal credit and multiple targets in
  five other hints ([#30](https://github.com/Defiance4331/wozmod/issues/30)).
- In event scenes, facial expressions stay in step with English lines instead of lagging behind when a line's
  length differs from the Japanese.
- Weapon upgrade, added skill and fusion prompts use the full width beside the list so they fit cleanly in
  two lines.
- Soldiers' overhead HP bars stay above their heads at every distance instead of sliding down onto their necks
  when far away, while named officers keep their bar below their name.

## [0.3.1] - 2026-12-10

### Fixed

- Above 60 FPS, the game now plays as it does at 60 FPS:
  - Every button press counts, for both players. Presses made on a frame that ran no game tick were lost, so
    attack strings often stopped short (about half of all presses at 165 FPS).
  - A Musou attack costs the same share of the gauge at every frame rate. It emptied the gauge far sooner the
    higher the frame rate.
  - Battle keeps its normal timing. Storm lightning, the True Musou camera, Musou cut-ins, turning, stuns, soldier
    refills, AI squads, ridden units, formations, clones, catapults and other stage hazards, bouncing shots, crate
    hits and battle messages had run faster, ended sooner or happened more often the higher the frame rate, up to
    four times as fast at 240 FPS.
  - Effects and HUD animations look and move as they should, also on a machine that draws fewer frames a second
    than its FRAME RATE setting. Sparks, puffs and trails had shown only a quarter of themselves, buff effects
    doubled up, and particles, flashes, Musou ribbons, the hit overlay, cloth, the partner marker, the radar and
    the item roulette played too fast.
  - Event scenes start at their beginning, instead of about a second ahead with their fire and smoke already grown.
- Soldiers and base captains switch to the voice language you choose in Options straight away, instead of keeping
  the old one until the game restarts ([#27](https://github.com/Defiance4331/wozmod/issues/27)).
- Battle notices name the right officer or army, such as Kazumasu Takigawa putting out the fire at the Battle of
  Honnoji ([#29](https://github.com/Defiance4331/wozmod/issues/29)).
- Voiced lines in camp talks and still events no longer cut off before the voice ends
  ([#29](https://github.com/Defiance4331/wozmod/issues/29)).
- English briefings, Story Z narration, camp talks and still events type out in step with the voice.
- Cao Zhang, Pang De and Zhang Jiao are no longer misspelled in places.
- On CHARACTER GROWTH and the weapon customize pages, the hint's background strip fits the English hint.

## [0.3.0] - 2026-11-22

### Added

- The twelve Dream stage cutscenes are voiced in English, taken from Warriors Orochi 2 for PSP, with mouths that
  move to the English words.
- Some Dream Mode stages play different lines depending on the officers you take. Lines that only Musou Orochi Z
  wrote, for teams Warriors Orochi 2 never used, have no English recording, so they play in Japanese with English
  subtitles. Take the recommended officers to hear the stage in English.
- The two Dream Mode movies are voiced in English.
- 28 more battle quotes are voiced in English.
- The menus show the official English Warriors Orochi and Warriors Orochi 2 logos, and the title and loading
  screens show the English Warriors Orochi logo.

### Changed

- Big battles no longer crackle or distort. With many enemies fighting at once, the sound used to get louder than
  your speakers could play, so it clipped. The game now leaves room for loud moments, which makes it a little
  quieter overall, about as loud as other PC games.
- Spoken lines are louder against the music and sound effects. While a character speaks in battle, the music dips
  as much as in the original game, and sound effects dip a little more, so voices stay clear.
- The BGM, SE and Voice sliders change the volume evenly at every step. A slider you had lowered now sounds quieter
  than before.
- Nearby enemy hits, grunts and cries are easier to hear in big fights.
  ([#11](https://github.com/Defiance4331/wozmod/issues/11))
- The installer uses about half as much memory, so computers with 8 to 16 GB install faster.
- The installer now prepares the English Dream voices: under a minute with a graphics card, or about 7 minutes
  without one.

### Fixed

- Crashes:
  - when two players start Orochi X's Dream battle with some teams
    ([#18](https://github.com/Defiance4331/wozmod/issues/18));
  - when switching characters during a Musou above 60 FPS;
  - a rare crash when a group of soldiers set off from outside the map;
  - at the opening logos while XSplit was capturing the game.
- Above 60 FPS:
  - burning ground drained health faster the higher the frame rate
    ([#20](https://github.com/Defiance4331/wozmod/issues/20));
  - the True Musou close-up and team cut-ins lost their fiery backdrop
    ([#12](https://github.com/Defiance4331/wozmod/issues/12));
  - the first True Musou shout came at the wrong moment.
- Sound:
  - some cutscenes played with no voice, such as the He Fei scene in the Orochi story
    ([#26](https://github.com/Defiance4331/wozmod/issues/26));
  - English lines taken from Warriors Orochi 2 for PSP crackled and started slightly after their subtitles;
  - some English attack shouts were much louder than others;
  - music and sound effects stayed quiet after you fell, or defeated the enemy commander, while someone was speaking.
- Mouths in cutscenes keep time with the voice, and English lines that had no mouth timing now move with the words.
- Text:
  - long strategy lines in battle ran off the end of their strip;
  - some text ran off the screen or was squeezed to fit its box;
  - the X (Square) button prompt had a wide gap before its word.
- The game would not start after a Windows reinstall or under another Windows account. If the installer can't fix
  the files itself, it asks you to run it once as administrator.
- Battles slowed down badly on AMD graphics cards with Resizable BAR on
  ([#2](https://github.com/Defiance4331/wozmod/issues/2)).

## [0.2.1] - 2026-10-30

### Added

- If the game crashes, `wozmod/runtime.log` and `wozmod/runtime.crash.log` say what went wrong and where.

### Fixed

- Xbox One and Xbox Series controllers work on Windows: A confirms, B cancels, the D-pad moves the cursor and the
  Xbox button prompts show. They were taken for unknown controllers, with Y as confirm, X as cancel and no D-pad.
  Other controllers that Windows treats as Xbox controllers are recognised the same way.
  ([#9](https://github.com/Defiance4331/wozmod/issues/9), [#13](https://github.com/Defiance4331/wozmod/issues/13))
- A controller that is unplugged and plugged back in works again as soon as you press a button, whatever kind it
  is. ([#13](https://github.com/Defiance4331/wozmod/issues/13))
- A crash when a new officer joins your forces after a story battle.
  ([#10](https://github.com/Defiance4331/wozmod/issues/10))

## [0.2.0] - 2026-10-29

### Added

- Battles and cutscenes truly run at 60, 120, 144, 165 or 240 FPS, or at your monitor's refresh rate, with the
  game's normal speed, sounds and effects. Game Settings has a VSYNC switch.
- DualShock 4 and DualSense controllers work without extra software, with PlayStation-style default buttons and
  button names.
- New Xbox and PlayStation button prompts, sharp up to 4K, with stick icons in the Move List. Other controllers show
  English button names in Button Settings.
- Hundreds of Dream stage lines that neither Xbox 360 release voices play their English voice from Warriors
  Orochi 2 for PSP, and the twelve Musou Orochi Z Dream briefings are voiced in English.
- Benkei and Sanzang speak English: their select voices, battle quotes and shouts. Every officer has their own
  English shouts.
- The four Warriors Orochi ending movies have English subtitles that follow the English dub while English voices
  are on.
- wozmod can be installed alongside other mods. It checks only the parts of the game files it uses, and if another
  mod changed one of them, it stops and tells you which file or feature.
- If a game file or the game's code is not what wozmod expects, it turns itself off completely and says why in
  `wozmod/runtime.log`. After a crash, that log is kept as `wozmod/runtime.crash.log`.
- The setup window tells you plainly if your game has the 1.01 update, which wozmod does not support, and how to
  use version 1.00 instead.

### Changed

- Story text (camp talk, chapter narration, Story Z talk and Dream briefings) is drawn at one consistent size, in
  boxes sized to fit it.
- More official English wording, including stage titles, Life Gauge conditions, ten PSP scene subtitles and the
  Upgrade Skills instructions. Twin weapons have their own names, and the last 18 untranslated program messages are
  in English.
- Updates rebuild only what changed and leave unchanged files in place, so they are faster and need less free disk
  space.
- Command-line installs: the disc options are now `--wo1-x360`, `--wo2-x360` and `--wo2-psp` (and
  `--wo2-x360-file`, `--wo2-psp-file`). The discs you chose with 0.1.0 are remembered.

### Removed

- The FRAME SKIP setting: frame skip is always on, so a slow frame never slows the game down.

### Fixed

- A crash on the Ability Acquisition screen, and the same kind of problem with very long officer names and the
  allied-force effect line.
- On the Ability Acquisition screen, a condition with a time limit (defeat a number of enemies within a number of
  minutes) no longer swaps the two numbers.
- With English voices on, movie, cutscene, camp-talk and stage subtitles show the line the voice says, in time with
  it.
- Weapon names are no longer squeezed: every weapon list and weapon card is laid out again to fit inside the screen.
- Outlined text, such as battle subtitles, has an even outline, and tall letters are no longer cut off at the top.
- Controller buttons no longer stick or get lost while a stick is moving.
- A controller connected after the game starts, or one that disconnects and comes back, keeps your saved button
  settings.
- Fixes from the official 1.01 patch now apply to 1.00: the falling-rock sound that kept looping stops after three
  seconds, two menu drawing glitches are gone, and the Upgrade Skills icons sit in the right place.
- The installer no longer fails when antivirus software briefly holds a temporary file.

## [0.1.0] - 2026-10-19

First release of wozmod.

[Unreleased]: https://github.com/Defiance4331/wozmod/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/Defiance4331/wozmod/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/Defiance4331/wozmod/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/Defiance4331/wozmod/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/Defiance4331/wozmod/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/Defiance4331/wozmod/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Defiance4331/wozmod/releases/tag/v0.1.0
