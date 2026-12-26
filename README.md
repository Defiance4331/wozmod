# wozmod

wozmod is an unofficial fan mod for **Musou Orochi Z**, the Japanese PC
release of Warriors Orochi Z. It translates the game into English and adds new
display, frame rate and controller options.

> [!IMPORTANT]
> **Legal notice:** wozmod is an unofficial fan project. It is not affiliated
> with, endorsed by, or sponsored by Koei Tecmo. wozmod does not include or
> distribute game assets: no text, art, audio, video or program code from
> Musou Orochi Z or from the games it reads. You must own copies of all four
> games and supply the files yourself. wozmod contains no decryption code, and
> this project does not help you get game files or decryption programs.

> [!WARNING]
> **Status:** wozmod is in development. Expect bugs.

## What you get

- **English text** across menus, battles, story scenes and Dream briefings.
- **English voices with synced lip movement** from Warriors Orochi and
  Warriors Orochi 2, including Benkei, Sanzang, Dream Mode cutscenes and Dream
  Mode movies. Lines with no English recording keep their Japanese voice with
  English subtitles.
- **Sharp English menus and logos:** crisp high-resolution English lettering on
  menus, HUD, stage names, popups and badges, updated officer banners and
  Dream cards, and the official English Warriors Orochi and Warriors Orochi 2
  logos.
- **English story movies** from the Xbox 360 games, plus English subtitles on
  the ending movies that match the English dub.
- **Separate language switches.** Pick English or Japanese for text and for
  voices independently.
- **High frame rates** in battles and cutscenes (120, 144, 165 or 240 FPS, or
  your monitor's refresh rate) with normal game speed, effects and timing,
  plus a VSync toggle.
- **Extended single-player draw distance and crowds (`Full+`):** triple how far
  you see terrain and troops, and keep more nearby foot soldiers active in big
  fights.
- **Display options:** wider field of view (up to 150%), more resolutions (up
  to your monitor's size) and borderless fullscreen.
- **Plug-and-play controller support** with sharp Xbox, PlayStation and
  Nintendo Switch button prompts (up to 4K), stick icons in the Move List and
  the Warriors Orochi 2 controls. Controllers work right away when plugged in
  (even after the game starts), keep your button settings across reconnects,
  and have lower input delay.
- **Cleaner battle audio:** no crackling in loud fights, clearer dialogue over
  music and sound effects, and even volume sliders.
- **Safe, reversible setup:** includes the official 1.01 update's sound and
  menu fixes without changing your original game files, works offline, and
  uninstalls cleanly.

## What you need

- **Musou Orochi Z for Windows** (the Japanese release), a copy you own,
  installed at **version 1.00** (without the 1.01 update; wozmod adds that
  update's sound and menu fixes itself). Other mods can stay. If another mod
  changed a file part that wozmod reads, setup names it and leaves your game
  untouched.
- **Three game disc images (`.iso`) from copies you own** (wozmod reads the
  official English text, art and voices from them during setup):
  - **Warriors Orochi for Xbox 360** (the US release)
  - **Warriors Orochi 2 for Xbox 360** (the US release)
  - **Warriors Orochi 2 for PSP** (the US release)
- **A decryption program for the Xbox 360 files, and one for the PSP file.**
  Each disc's main program file is encrypted, and wozmod does not decrypt
  files itself. Give wozmod the programs you already have, and it runs them
  on the files below:

  | Game | File on the disc image |
  |---|---|
  | Warriors Orochi for Xbox 360 | `default.xex` |
  | Warriors Orochi 2 for Xbox 360 | `default.xex` |
  | Warriors Orochi 2 for PSP | `PSP_GAME/SYSDIR/EBOOT.BIN` |

  One Xbox 360 program handles both Xbox 360 discs. If a disc image already
  contains the decrypted file, wozmod uses it automatically and needs no
  program for that game. If you already have a decrypted file on disk, you can
  pick that instead. Before changing anything, wozmod checks that each file is
  the exact one it expects.
- **PC requirements:** Windows 10 or later, or Linux with Steam (Proton) or
  Wine. Leave about **4 GB of free disk space** for the mod (plus a little
  extra while installing). **8 GB of RAM** is recommended; on machines with
  less free memory, setup slows itself down automatically so your PC stays
  usable.

### Tested decryption programs

These programs have been tested to produce files that wozmod accepts. Other
programs may not work.

| Game file | Program |
|---|---|
| Warriors Orochi 2 for PSP, `EBOOT.BIN` | pspdecrypt |
| Warriors Orochi for Xbox 360, `default.xex` | xex2ool or XexTool |
| Warriors Orochi 2 for Xbox 360, `default.xex` | xex2ool or XexTool |

The installer checks the file a program produces, so any version that gives
the right file works, and a wrong file is refused.

No tool is shipped, provided or endorsed with wozmod, and no legal claim is made
about using one. wozmod only runs the program you choose, on files from your own
disc images.

## Install

1. Download the release for your system (Windows or Linux) from the
   **Releases** page, and unzip it anywhere.
2. Open **`wozmod-setup`**. (The zip also contains `wozmod` for terminal
   users; see [Use the terminal instead](#use-the-terminal-instead).)
3. Click **Browse...** next to each item:
   - **1. Your game:** your Musou Orochi Z folder.
   - **2. Your disc images:** the `.iso` for each of the three games.
   - **3. Your decryption programs:** the Xbox 360 program and the PSP
     program. (To pick already decrypted files instead, open **Advanced: use
     decrypted files instead**.)

   Each row checks your file right away and shows a tick when it is valid. If
   something is wrong, setup tells you why.
4. Click **Install**. Setup builds the English files on your PC. Expect about
   **5 minutes** (longer on a slow drive); the bar shows progress and time
   left. Clicking **Cancel** before files are placed stops cleanly and leaves
   your game folder untouched.
5. On Linux, complete [Extra steps on Linux](#extra-steps-on-linux).

Launch the game as usual. English text and voices are already on; check the
in-game [Settings](#settings) to see the other options you can change. wozmod
remembers your file choices for next time.

### Extra steps on Linux

Wine and Proton ignore wozmod unless you tell them to load it.

- **On Steam (Proton):** open the game's properties and paste this into
  **Launch Options**:

  ```
  WINEDLLOVERRIDES="d3d9=n,b" DXVK_CONFIG="d3d9.cachedWriteOnlyBuffers = True" %command%
  ```

- **On Lutris, Heroic or another launcher:** add those same two environment
  variables in the game's settings: `WINEDLLOVERRIDES=d3d9=n,b` and
  `DXVK_CONFIG=d3d9.cachedWriteOnlyBuffers = True`.
- **With plain Wine:** set those same two variables before running
  `OROCHI_Z.exe`.

The `DXVK_CONFIG` part fixes a game bug where some battles slow down to one
frame per second (even without wozmod).

### Update

Download and unzip the new release, then open its **`wozmod-setup`**. Your
previous file choices are already filled in, and the button says
**Update from** your version **to** the new one. Your settings stay intact,
unchanged files are reused to save time, and any missing or broken files are
repaired automatically.

### Uninstall

Open **`wozmod-setup`** and click **Uninstall**. It asks whether to keep your
wozmod settings. You can also delete `d3d9.dll` and the `wozmod` folder from
your game folder directly. Your game and saves are untouched.

## Settings

Open **Options**, then **Game Settings**. wozmod adds:

| Setting | What it does |
|---|---|
| TEXT LANGUAGE | English or Japanese. Takes effect the next time you start the game. |
| VOICE LANGUAGE | English or Japanese. Takes effect from the next spoken line. |
| FIELD OF VIEW | 100% (original) to 150%. |
| FRAME RATE | 60, 120, 144, 165 or 240 FPS, or MONITOR (your monitor's refresh rate), in battles and cutscenes. Movies keep their original frame rate. |
| VSYNC | ON caps the frame rate to your monitor's refresh rate to avoid screen tearing. OFF runs uncapped. |

The original **FRAME SKIP** row is removed: frame skip is always on, so a slow
frame never slows down the game itself.

At 240 FPS or higher with **VSYNC** off, you can trade a little input
responsiveness for more even frame spacing. With the game closed, add
`smooth_pacing=1` under `[display]` in `wozmod/settings.ini`. This uses part
of the frame limiter's wait before showing each finished frame. It cannot
speed up a frame that already takes too long. Remove the line to restore
the default timing.

In **Options**, then **Graphics**, wozmod changes:

| Setting | What it does |
|---|---|
| RESOLUTION | Sizes from 1280x720 up to your monitor's size. |
| DISPLAY MODE | WINDOWED, BORDERLESS (fullscreen without a window frame) or FULLSCREEN. |

In **Graphics → Advanced**, set **Quality** to **Customize** to unlock two
extra **Full+** options in single player (enable either one or both):

- **Fog Distance** triples how far you can see terrain, troops and objects
  while keeping each stage's normal fog look.
- **Characters** keeps nearby foot soldiers moving and fighting beyond the
  original display limit, so troops do not pop out in big fights. More enemies
  can hit you at once.

With both on **Full+**, you can see distant formations march before they reach
the battle around you. Soldiers outside the active battle area cannot hit you
or be hit by your attacks.

Both options need more processing power, and split screen keeps the original
limits. Choices are stored in `wozmod/settings.ini`; your save file keeps the
normal `Full` setting so it still loads without the mod.

## Troubleshooting

- **"Windows protected your PC" popup when opening wozmod.** wozmod is not
  code-signed, so Windows does not recognize the publisher. Click
  **More info**, then **Run anyway**.
- **The game is still in Japanese and the new settings are missing.** Make
  sure `d3d9.dll` is in the same folder as `OROCHI_Z.exe`. On Linux, add the
  variables from [Extra steps on Linux](#extra-steps-on-linux). If those are
  in place, open `wozmod/runtime.log`: if it ends with `wozmod is off`, check
  the matching `"refused"` line right above it:
  - **`refused: OROCHI_Z.exe is not version 1.00`** means the 1.01 update (or
    another version) is installed. Reinstall the game from its disc without
    the update, then run wozmod again.
  - **`refused: frame rate, the code differs from stock at …`** (or another
    feature name) means another mod changed `OROCHI_Z.exe` where wozmod
    patches it. wozmod turns itself off completely rather than running half
    broken. Restore the original `OROCHI_Z.exe` or remove that mod.
  - **Any other `refused:` line** means a file wozmod needs did not match, so
    the game is running unmodified. If it names a file inside `wozmod`, run
    `wozmod-setup` again to repair it.
- **Black screen on startup (Linux).** The game needs to start in its own
  folder. If you added it to Steam as a non-Steam game, set **Start In** to
  the game folder.
- **PlayStation or Nintendo controller shows Xbox buttons.** Steam Input is
  turning your controller into an Xbox controller. Turn Steam Input off for
  this game to see the matching icons, or leave it on if you prefer Steam's
  settings.
- **Reporting a bug or crash.** In setup, select the game folder and click
  **Report a problem**. Pick the affected run or the last setup failure.
  Review the summary and scroll down for technical details. You can omit
  hardware and gameplay details from both sections before you save.
  Attach just the saved text file to your issue and say what went
  wrong and what you expected. Nothing is uploaded automatically.
  Keep raw logs, saves and memory dumps private.

The latest run can still be open. An unconfirmed exit can mean the game
was closed from outside. After restarting, check the previous crash or
unconfirmed exit. The game keeps one local record of each kind and the
previous normal exit. Each holds at most 256 recent events plus summaries.
Older versions cannot produce these reports. Setup failures are kept
separately on this computer.

To preview from the terminal, run `wozmod report --game GAME_FOLDER`.
Choose `--session previous`, `--session fault`, or `--session unfinished`
for an earlier run. Use `wozmod report --session setup` for setup failures.
Add `--no-hardware` or `--no-gameplay` to omit details. Add
`--output wozmod-report.txt` to save to a new file.

**Private debugging on Windows.** Only when investigating a repeatable
crash privately, run `wozmod private-dump`. The next launch asks you to
confirm once when graphics start. Choose No or run
`wozmod private-dump --cancel` before launch to cancel. If the game catches
an exception after confirmation it tries to write
`%LOCALAPPDATA%\wozmod\private.dmp`. This file can contain personal
information and game data. Never post it publicly. The report tool
cannot read it. Delete it manually after use. An existing dump blocks
new captures.

## Use the terminal instead

<details>
<summary>Show command-line instructions</summary>

`wozmod` does the same job as the setup window from a terminal. Run `wozmod`
inside the release folder to follow interactive prompts (it remembers your
files just like the window does), or pass everything in one command:

```
wozmod install --game "<Musou Orochi Z folder>" \
  --wo1-x360 <Warriors Orochi 360 .iso> --wo2-x360 <Warriors Orochi 2 360 .iso> \
  --wo2-psp <Warriors Orochi 2 PSP .iso> \
  --x360-tool <decryption program for default.xex> \
  --psp-tool <decryption program for EBOOT.BIN>
```

- **Already decrypted files:** use `--wo1-x360-file`, `--wo2-x360-file` or
  `--wo2-psp-file` instead of `--x360-tool` or `--psp-tool`. Pass one or the
  other, not both; if a disc image already holds the decrypted file, wozmod
  stops and says so.
- **Update:** run the same command with the new release. Add `--force` to
  reinstall the same version or go back to an older one.
- **Uninstall:** run `wozmod uninstall --game "<Musou Orochi Z folder>"`. Add
  `--remove-settings` to also delete your settings and log, or
  `--keep-settings` to keep them without asking.
- **Fewer CPU cores:** set `WOZMOD_JOBS`, for example `WOZMOD_JOBS=2`.
- **Version:** `wozmod --version`.

The Linux variables in [Extra steps on Linux](#extra-steps-on-linux) apply
here too.

</details>

## Build from source

See [docs/building.md](docs/building.md) for instructions on building wozmod
from source, running tests and making releases.

## Legal

See also the legal notice at the top. Game and company names identify
compatibility and the games that wozmod needs. The installer reads your
copies on your own computer and builds the English files there. Nothing from
the games leaves your computer or comes with wozmod.

The English menu lettering is original artwork: vector letters drawn for
wozmod to match the look of the official menus, which the release ships
rendered, together with the outlines of wozmod's own in-game text face. It
contains no font files or images from any game, and it is covered by the same
licence as the rest of wozmod.

The controller button prompts are original artwork too, drawn by wozmod's own
code. They show which button to press. PlayStation, DualShock and
DualSense are trademarks of Sony Interactive Entertainment, and Xbox is a
trademark of Microsoft. wozmod is not affiliated with, endorsed by, or
sponsored by Sony Interactive Entertainment, Nintendo or Microsoft.

wozmod is free software under the [GNU General Public License v3.0 or later](LICENSE).
