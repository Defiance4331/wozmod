# Building from source

Install [uv](https://docs.astral.sh/uv/) and [ffmpeg](https://ffmpeg.org/),
and [Rust](https://rustup.rs) for the faster native build. wozmod needs
Python 3.14 or later, which uv installs if it is missing. In the repository folder:

- `git config core.hooksPath tools/githooks` sets up a new clone, so commits are
  checked and main accepts only verified ones.
- `uv run --extra native wozmod install ...` installs, with the options
  from the [README's terminal section](../README.md#use-the-terminal-instead),
  plus `--lettering` and `--dll` (the two release files, which the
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

## Building a release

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

   For Linux use the generic x86-64 `install_only_stripped` python-build-standalone build named in
   `packaging/python/linux/licences.json`. Set `UV_PROJECT_ENVIRONMENT=work/freeze` and run
   `uv sync --frozen --group build --python <path to that Python>` in a clean shell without
   `LD_LIBRARY_PATH`. Install GCC 16, binutils, bsdtar, curl and Rust with rust-src and rust-docs.
   The [Linux release SDK](../packaging/ffmpeg/README.md#linux-release-sdk) is prepared automatically.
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
     local Windows 11 virtual machine, plays into a battle, checks the player report and shuts the machine down. It takes about
     11 minutes. A failed run names the step and keeps its screenshots in `work/winvm/runs/`.
6. `uv run python packaging/publish_release.py <version>` publishes the draft. It refuses until this exact zip has
   passed both checks: a zip built again needs both again. Do not use GitHub's Publish button, which checks nothing.

Publishing the draft then closes each issue that a commit since the previous release names on a
`Reported in #N` line, with a comment that links the release (`.github/workflows/close-issues.yml`).
Step 3 first checks that this version's `CHANGELOG.md` section links exactly those issues, so a fix the changelog
announces is never left open and none is closed unannounced.

## Build the Windows zip on Linux

`packaging/build_windows.sh --assets <release assets folder> --speech <speech model folder>
--separator <Dream voice separator folder>` (the same inputs as `packaging/build.py`) builds
the Windows zip on Linux, under Wine, with no GitHub workflow. It built the
published v0.1.0 Windows zip. The header of the script lists what it needs
(Wine, uv, rustup, curl and MinGW).

## Private runtime diagnostics

Normal releases write local [player reports](reporting-bugs.md) automatically.
The Windows stand-in must draw through the proxy and report a safe refusal
because its code differs from the game. The Windows game check requires
English patches to be active. Both checks require a matching report from
that run, a normal exit and no private logs.

For private debugging of a release, put this in the game’s `wozmod/settings.ini`
before starting it.

```ini
[diagnostics]
raw_log=1
```

Remove the line or set it to `0` when finished. The switch persists across
launches and upgrades. Test, logging and boot tracing builds enable the log
themselves. This switch cannot enable test controls or memory dumps.

Keep `runtime.log` private. A recorded crash can also produce
`runtime.crash.log`. The next diagnostic launch moves a log without a
closing line to `runtime.unfinished.log`. A forced exit can cause that too.
Normal launches leave these files alone, so they may be old. Delete them
after debugging. Uninstalling with settings removal also deletes them.
Copy any reports you need before downgrading. Older versions cannot read
the new binary recording.

### Private crash dumps (Windows)

Only when investigating a repeatable crash privately, run `wozmod private-dump`.
The next launch asks you to confirm once when graphics start. Choose No or run
`wozmod private-dump --cancel` before launch to cancel. If the game catches an
exception after confirmation, it tries to write `%LOCALAPPDATA%\wozmod\private.dmp`.
This file can contain personal information and game data. Never post it publicly,
and delete it manually after use. An existing dump blocks new captures.
