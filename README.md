# wozmod

wozmod is an unofficial fan mod for **Musou Orochi Z**, the Japanese PC
release of Warriors Orochi Z. It translates the game into English and adds new
options.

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

- **English text** in menus, battles and story scenes. Most lines are the
  official English from Warriors Orochi and Warriors Orochi 2. The rest was
  translated for wozmod.
- **English voices** from the same games. Lines with no English recording keep
  their Japanese voice.
- **English menu art** in the style of the original menus, drawn sharper on
  large screens.
- **English story movies** from the Xbox 360 games, where they have English
  voices or text.
- **A language switch.** Choose English or Japanese for text and for voices.
- **High frame rates** in battles and cutscenes: 120, 144, 165 or 240
  FPS, or your monitor's refresh rate.
- **A wider field of view**, up to 150%.
- **More screen sizes**, up to the size of your monitor, and a borderless
  window mode.
- **Controller support through SDL3** with Xbox, PlayStation and Nintendo Switch prompts
  and the Warriors Orochi 2 controls. A new
  controller is set up at once, with the camera on the right stick, even when
  you connect it after the game starts, and a controller that disconnects and
  comes back keeps your button settings.
- **Closing the game window quits the game** at once.

## What you need

1. **Musou Orochi Z for Windows** (the Japanese release), a copy you own,
   installed, version 1.00 without the 1.01 update: wozmod adds that update's
   sound and menu fixes itself. Other mods can stay. If one changed a part of
   the game that wozmod reads, wozmod names it and changes nothing.
2. **Your own copies of these three games:**
   - **Warriors Orochi for Xbox 360** (the US release), as a disc image
     (`.iso`).
   - **Warriors Orochi 2 for Xbox 360** (the US release), as a disc image
     (`.iso`).
   - **Warriors Orochi 2 for PSP** (the US release), as a disc image (`.iso`).

   wozmod reads the official English text, art and voices from these games
   when you install it. They cannot be included, because they belong to Koei
   Tecmo. You need all three.
3. **A decryption program for the Xbox 360 files, and one for the PSP
   file.** The program files of the three games are encrypted on the disc,
   and wozmod does not decrypt files. One program serves both Xbox 360
   discs. Bring the programs, and wozmod runs each one on the file from your
   disc image:

   | Game | File on the disc image |
   |---|---|
   | Warriors Orochi for Xbox 360 | `default.xex` |
   | Warriors Orochi 2 for Xbox 360 | `default.xex` |
   | Warriors Orochi 2 for PSP | `PSP_GAME/SYSDIR/EBOOT.BIN` |

   wozmod was tested with the programs listed under
   [Tested decryption programs](#tested-decryption-programs). Other programs
   may not work.

   If a disc image already holds the decrypted file, wozmod uses it and needs
   no program for that game. If you already have a decrypted file, you can
   give it instead of the program.

   wozmod checks what the program makes against a fixed hash. If it is not
   the file wozmod needs, wozmod says so before it changes anything.
4. **Windows 10 or later**, or **Linux** with Steam (Proton) or Wine.

### Tested decryption programs

These programs have been tested to produce files that wozmod accepts:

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
   **Releases** page, and unzip it to any folder. It holds two programs that
   do the same job: `wozmod-setup`, a window, and `wozmod`, for a terminal.
   Most players want `wozmod-setup`. To use the terminal instead, see
   [Use the terminal instead](#use-the-terminal-instead).
2. Open `wozmod-setup`.
3. Pick your files. Click **Browse...** next to each one:
   - **1. Your game:** the Musou Orochi Z folder.
   - **2. Your disc images:** the disc image of each of the three games.
   - **3. Your decryption programs:** the program for the Xbox 360 files,
     and the one for the PSP file, from "What you need".

   wozmod checks each file when you pick it. For a decryption program, it
   runs the program on the file from your disc image. A tick means the file
   is right. If it is wrong, the window says why. To give an already
   decrypted file instead of a program, open
   **Advanced: use decrypted files instead**.
4. Click **Install**. wozmod builds the English files on your computer. This
   takes about five minutes, longer on a slow disk. The window shows the progress and the time left.
   Until wozmod starts placing files, **Cancel** stops the install and leaves
   the game folder as it was. When it is done, the window says so.
5. On Linux, also follow [Extra steps on Linux](#extra-steps-on-linux).

Then start the game as usual, and choose your languages in
[Settings](#settings). wozmod remembers your files for next time.

### Extra steps on Linux

Wine ignores wozmod unless you tell it to load it. Add this line to the
**Launch Options** of the game in Steam:

```
WINEDLLOVERRIDES="d3d9=n,b" DXVK_CONFIG="d3d9.cachedWriteOnlyBuffers = True" %command%
```

The `DXVK_CONFIG` part is for the game itself, with or without wozmod. Without
it, some battles slow down to one frame per second.

### Update

Unzip the new release and open its `wozmod-setup`. Your files are already
filled in, and the button says **Update from** your version **to** the new
one. Your settings stay. Setup checks the installed files and keeps matching
text, art, voices and movies. Different computers can produce slightly different
voice files. Setup can also keep those when the voice program and its inputs
are unchanged. Missing or damaged files trigger a repair.

### Uninstall

Open `wozmod-setup` and click **Uninstall**. It asks whether to keep your
wozmod settings. Or delete `d3d9.dll` and the `wozmod` folder from the game
folder yourself. Your game and your saves stay as they were.

## Settings

Open **Options**, then **Game Settings**. wozmod adds these rows:

| Row | What it does |
|---|---|
| TEXT LANGUAGE | English or Japanese. The change applies the next time you start the game. |
| VOICE LANGUAGE | English or Japanese. The change applies from the next line. |
| FIELD OF VIEW | 100% (original) to 150%. |
| FRAME RATE | 60, 120, 144, 165 or 240 FPS, or MONITOR (your monitor's refresh rate), in battles and cutscenes. Movies keep their own frame rate. |
| VSYNC | ON waits for each refresh of the monitor, so the frame rate stays at most its refresh rate. OFF does not wait. |

The stock FRAME SKIP row is gone: frame skip is always on, so a slow frame never slows the game down.

In **Options**, then **Graphics**, wozmod changes these rows:

| Row | What it does |
|---|---|
| RESOLUTION | Sizes from 1280x720 up to the size of the monitor the game is on. |
| DISPLAY MODE | WINDOWED, BORDERLESS (a window without a frame that covers the monitor) or FULLSCREEN. |

In **Graphics → Advanced**, set **Quality** to **Customize**. Two rows
offer **Full+** in single player. You can enable either one or both.

- **Fog Distance** triples the viewing distance for terrain, troops and
  objects. Distant scenery stays clearer while the game keeps its
  stage-specific fog rules.
- **Characters** lets nearby foot soldiers keep moving and fighting beyond
  the original display limit. More enemies can hit you at once.

With both rows set to **Full+**, you can see distant formations march before
they enter the battle around you. Soldiers beyond the active battle area
cannot fight you or be hit by your attacks.

Longer views and larger crowds can take more processing power. Split screen
keeps the original limits. wozmod remembers each choice in
`wozmod/settings.ini`. The game saves the ordinary Full value so the save
still works without the mod.

## Troubleshooting

- **Windows says "Windows protected your PC" when you open wozmod.** wozmod
  is not signed, so Windows does not know the publisher. Click **More info**,
  then **Run anyway**.
- **The game is still in Japanese, and the new settings are missing.** The game
  did not load wozmod, or wozmod turned itself off. Make sure that `d3d9.dll`
  is in the same folder as `OROCHI_Z.exe`. On Linux, add the launch options from
  [Extra steps on Linux](#extra-steps-on-linux). If `wozmod/runtime.log` ends
  with "wozmod is off", the entries below explain the "refused" lines before it.
- **`wozmod/runtime.log` says "refused: OROCHI_Z.exe is not version 1.00".**
  Your `OROCHI_Z.exe` is another version, such as the 1.01 update. wozmod needs
  version 1.00, and adds the update's sound and menu fixes itself. Reinstall the
  game from its disc without the update. Then install wozmod again.
- **`wozmod/runtime.log` says "refused: frame rate, the code differs from
  stock at …"** (or another feature in place of frame rate). Another mod changed
  `OROCHI_Z.exe` where wozmod patches it. wozmod works only with all of its
  changes, so it turned itself off and the game runs as it was. Put back the
  original `OROCHI_Z.exe`, or remove that mod.
- **`wozmod/runtime.log` has another line that starts with "refused".** Something
  wozmod needs did not match, so it turned itself off and the game runs as it
  was. If the line names a file in the `wozmod` folder, install wozmod again.
- **The screen stays black at start (Linux).** The game must start in its own
  folder. If you added it to Steam as a non-Steam game, set **Start In** to the
  game folder.
- **Your PlayStation or Nintendo controller shows Xbox buttons.** Steam Input is on for the
  game, and it shows the game an Xbox controller. Turn Steam Input off for the
  game to see the original button labels, or leave it on if you prefer its settings.
- **You want to report a bug.** Open an issue on GitHub and attach
  `wozmod/runtime.log`. For a controller problem, it records each controller
  that connects or disconnects, and each switch between keyboard and
  controller. If the game crashed or froze, also attach
  `wozmod/runtime.crash.log`. wozmod keeps the log of the last run that crashed
  in that file, so you can start the game again before you report.

## Use the terminal instead

`wozmod` does the same as the setup window, in a terminal. Open a terminal in
the release folder and run `wozmod`. It asks whether to install or uninstall,
then asks for each file. It remembers your files, as the window does.

To give everything in one command:

```
wozmod install --game "<Musou Orochi Z folder>" \
  --wo1-x360 <Warriors Orochi 360 .iso> --wo2-x360 <Warriors Orochi 2 360 .iso> \
  --wo2-psp <Warriors Orochi 2 PSP .iso> \
  --x360-tool <decryption program for default.xex> \
  --psp-tool <decryption program for EBOOT.BIN>
```

- **Already decrypted files:** use `--wo1-x360-file`, `--wo2-x360-file` or
  `--wo2-psp-file` in place of `--x360-tool` or `--psp-tool`. Give one or the
  other: if you give a file and the program it stands in for, or a file your
  disc image already holds, wozmod says so and stops.
- **Update:** run the same command with the new release. To reinstall the
  same version, or go back to an older one, add `--force`.
- **Uninstall:** run `wozmod uninstall --game "<Musou Orochi Z folder>"`. Add
  `--remove-settings` to also delete your wozmod settings and log, or
  `--keep-settings` to keep them without being asked.
- **Fewer processor cores:** set `WOZMOD_JOBS`, for example `WOZMOD_JOBS=2`.
- **Version:** `wozmod --version`.

The Linux launch options in
[Extra steps on Linux](#extra-steps-on-linux) apply here too.

## Build from source

Install [uv](https://docs.astral.sh/uv/) and [ffmpeg](https://ffmpeg.org/),
and [Rust](https://rustup.rs) for the faster native build. wozmod needs
Python 3.14 or later, which uv installs if it is missing. In the repository folder:

- `git config core.hooksPath tools/githooks` sets up a new clone, so commits are
  checked and main accepts only verified ones.
- `uv run --extra native wozmod install ...` installs, with the options
  above, plus `--lettering` and `--dll` (the two release files, which the
  repository does not hold), and `--speech` and `--separator` (the speech
  model folder and the Dream voice model folder that a release carries).
- `uv run wozmod-setup` opens the window.
- `uv run pytest -q tests/test_checkout.py` runs one file in one process.
- `tools/verify.py watch tests/test_menu_sheets.py` checks that file on each
  save. Use `--once` for one current answer, or leave off the file to try
  the previous failure, an edited test or a unique reference. If there
  are several matches, pick one. Ctrl+C stops the watcher.
- `uv run python tools/game_harness.py recheck --root RUN --watch SPEC`
  checks edits to a static rule against a saved run. To preview a new
  label, start `uv run python tools/run_check.py --install work/install
  --to free-select`, then use `uv run python tools/game_harness.py preview
  --root RUN --screen free-select --expect LABEL TABLE` with a rebuilt
  table. End the session with `uv run python tools/game_harness.py stop
  --root RUN`. Restart after eight reloads or a change to the DLL.
- `tools/verify.py --plan` previews checks for the working tree. Before landing,
  `tools/verify.py --commit HEAD` verifies the committed files against main.
  Only this complete check can authorize a merge. The plan combines the
  checks required by main with any added by the candidate and follows
  installer inputs to the builds and tests that use them.
  Set `WOZMOD_WINDOWS=1` to include the Windows Python suite, also optional at release.
  Give the Windows paths to the disc tools in `[tests-windows]` in the
  main checkout's `work/harness.toml`.

Without `--extra native`, or with `WOZMOD_NATIVE=0`, wozmod uses its slower
Python code, and builds the same files.

Releases are built on the developer machine: the DLL build reads the stock game, the lettering render needs
Docker and Bubblewrap (it draws with a pinned FontForge, which `tools/sdk/prepare-renderer` sets up on first
use), and the proven ffmpeg and voice library live in `work/release-assets/` (`packaging/ffmpeg/README.md`).
Run `uv sync --extra native --group build`, then:

1. `uv run python packaging/release_assets.py --build --game <stock folder> --donors <donors folder>` makes
   `d3d9.dll` and `lettering.zip` in `work/release-assets/` and writes their pins in `packaging/pins.json`, which
   the release commit carries. This step also caches the pinned x86 SDL3 archive and extracts
   `SDL3.dll` and its licence. Keep them beside the proxy for packaging.
2. Set `WOZMOD_GAME` and `WOZMOD_DONORS` in the main checkout's `work/harness.toml` under `[tests]`
   to the stock folder and the extracted donors with their checked programs. Each packaging command
   runs its staged installer workers once on these private inputs with default settings. Leave worker
   overrides such as `WOZMOD_DREAM_ENGINE` unset. Temporary outputs stay under `work/` and are removed
   after hashing. Only the fingerprints go into the installer metadata. Run each build through
   `python3 tools/machine_lock.py`.

   For Linux use the generic x86-64 python-build-standalone build named in
   `packaging/python/linux/licences.json`. Set `UV_PROJECT_ENVIRONMENT=work/freeze` and run
   `uv sync --frozen --group build --python <path to that Python>` in a clean shell without
   `LD_LIBRARY_PATH`. Install GCC 16, binutils, bsdtar, curl and Rust with rust-src and rust-docs.
   The [Linux release SDK](packaging/ffmpeg/README.md#linux-release-sdk) is prepared automatically.
   `work/freeze/bin/python packaging/build.py --assets work/release-assets --speech <speech model folder> --separator
   work/release-assets/dream-voice` builds the Linux zip, and `packaging/build_windows.sh --assets
   work/release-assets --speech <speech model folder> --separator work/release-assets/dream-voice` the Windows one
   (below). Both go to `build/packaging/`, each with the licence notices of the third-party code in it
   in `licenses/` (`packaging/notices.py`, which says what to do when it stops the build on a new Python). The Dream
   voice separator's folder is made once, and again only when its pins change:
   `python packaging/separator_runtime.py` fetches ONNX Runtime as `packaging/pins.json` pins it,
   `uv run --group model python packaging/separator_model.py <MelBandRoformer.ckpt> work/release-assets/dream-voice`
   makes the model from the pinned checkpoint, and
   `uv run python packaging/separator_kernels.py` compiles the Vulkan shaders with the pinned compiler.
3. `WOZMOD_RELEASE=$(ls build/packaging/wozmod-<version>-*.zip | paste -sd:) tools/verify.py release` runs the full
   Linux suite, including the timed install and battle, and scans both zips for game files and game text. `<version>` is `version` in `pyproject.toml`
   (the folder also keeps earlier releases' zips, which the glob must skip). Run it only now: before step 1 it
   fails on the `d3d9.dll` pin, and before step 2 on the zip scan, which has no zips to read. It takes about 20
   minutes.
4. Push the release commit to main, then make the draft release for that commit, with both zips:
   `gh release create v<version> --draft --target $(git rev-parse HEAD) build/packaging/wozmod-<version>-*.zip`.
5. Test the draft's Windows zip on real Windows, in both places. They can run at the same time.
   - `gh workflow run windows.yml -f tag=v<version>` checks it on GitHub's Windows machines, which hold no game files:
     the test suite, both programs in the zip, and `d3d9.dll` drawing through Direct3D 9 in a stand-in for the game
     (`packaging/windows_check.py`).
   - `uv run python tools/windows_vm.py build/packaging/wozmod-<version>-windows.zip` installs it from the discs in the
     local Windows 11 virtual machine, plays into a battle, reads the logs and shuts the machine down. It takes about
     11 minutes. A failed run names the step and keeps its screenshots in `work/winvm/runs/`.
6. `uv run python packaging/publish_release.py <version>` publishes the draft. It refuses until this exact zip has
   passed both checks: a zip built again needs both again. Do not use GitHub's Publish button, which checks nothing.

Publishing the draft then closes each issue that a commit since the previous release names on a
`Reported in #N` line, with a comment that links the release (`.github/workflows/close-issues.yml`).
Step 3 first checks that this version's `CHANGELOG.md` section links exactly those issues, so a fix the changelog
announces is never left open and none is closed unannounced.

### Build the Windows zip on Linux

`packaging/build_windows.sh --assets <release assets folder> --speech <speech model folder>
--separator <Dream voice separator folder>` (the same inputs as `packaging/build.py`) builds
the Windows zip on Linux, under Wine, with no GitHub workflow. It built the
published v0.1.0 Windows zip. The header of the script lists what it needs
(Wine, uv, rustup, curl and MinGW).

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
