# Changelog

All notable changes to wozmod are listed here, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and wozmod follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.1] - 2026-12-10

### Fixed

- Above 60 FPS, button presses made on a frame that ran no game tick were lost, so attack strings often stopped
  short and single presses did nothing (about half of them at 165 FPS on a fast display). Every press now counts,
  for both players.
- Above 60 FPS, a Musou attack used up more of the Musou gauge the higher the frame rate, so the gauge emptied far
  sooner and a higher-level officer's bigger gauge bought no extra Musou. It now costs the same at every frame rate.
- Above 60 FPS, many things in battle counted frames instead of time, so they ran faster the higher the frame rate,
  up to four times as fast at 240 FPS. They now run as they do at 60 FPS:
  - lightning in storms struck more often, and the True Musou close-up's camera swung in and circled too fast;
  - Musou cut-ins skipped poses at rates such as 144 and 165 FPS;
  - after a guard was crushed, the stun wore off early, and enemy officers stopped turning toward their target
    too soon;
  - officers and soldiers often stopped turning a degree or more short of where they were turning to, and after a
    slowdown the field filled back up with soldiers four times as fast;
  - AI squads stuck on a wall gave up too soon, and ridden units, a homing officer, squad formations and the
    camera climbing over rising ground moved too fast;
  - some attacks' clones dashed too far and finished too soon;
  - catapults, their shells, chasing hazards, rotating launchers, timed strikes and a spinning prop in one Story Z
    stage aimed, fired, flew, closed in and spun several times as fast;
  - rolling and bouncing shots slowed down and bounced too quickly;
  - a weapon or body that left a crate for a moment could hit it again;
  - officers' battle messages left the screen before their full time.
- Above 60 FPS, effects and HUD animations played too fast or looked thin. They now look as they do at 60 FPS,
  also on a machine that draws fewer frames a second than its FRAME RATE setting:
  - some repeating sparks and puffs showed a quarter of their particles, and projectile trails were a quarter of
    their length;
  - particle effects gave off their secondary effects more often, and particle animations and the rotating hit
    overlay played too fast;
  - effects on officers and projectile effects came too often or faded too soon, and the ray burst, screen
    flashes and Musou charge ribbons played and faded too fast, with short ribbon trails;
  - buff effects appeared more than once, and linked characters' size effects and one kind of cloth changed too
    fast;
  - the partner marker, the radar's second ring and the item roulette of the special stages animated too fast.
- Above 60 FPS, event scenes leapt about a second ahead when they began, with their fire and smoke already grown.
  They now start as they do at 60 FPS.
- After you changed the voice language in Options, soldiers and base captains kept shouting in the old language
  until the game restarted ([#27](https://github.com/Defiance4331/wozmod/issues/27)).
- Text:
  - some battle notices named the wrong officer or army. At the Battle of Honnoji, Kazumasu Takigawa now puts out
    the fire, not Toshiie Maeda, who is not in the battle
    ([#29](https://github.com/Defiance4331/wozmod/issues/29));
  - Cao Zhang, Pang De and Zhang Jiao were misspelled in places;
  - some voiced lines in camp talks and still events cut off before the voice ended, such as Nobunaga's last line
    after the Battle of Honnoji ([#29](https://github.com/Defiance4331/wozmod/issues/29));
  - English briefings, Story Z narration, camp talks and still events typed out slower than the voice. They now
    keep up with it.
- On CHARACTER GROWTH and the weapon customize pages, the translucent strip behind the hint stayed where the
  Japanese hint sat, so the English hint's first letters landed on its faded end. The strip now fits the English
  hint.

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

[Unreleased]: https://github.com/Defiance4331/wozmod/compare/v0.3.1...HEAD
[0.3.1]: https://github.com/Defiance4331/wozmod/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/Defiance4331/wozmod/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/Defiance4331/wozmod/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/Defiance4331/wozmod/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Defiance4331/wozmod/releases/tag/v0.1.0
