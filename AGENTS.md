# wozmod

A fan mod for Musou Orochi Z, the Japanese Windows PC release (Koei Tecmo,
2009): English text, voices, movies and menu art, plus gameplay and display
patches. Players get a proxy `d3d9.dll` (`runtime/`) and a `wozmod/` folder that
the installer builds from their own copies of the game and the donors: Warriors
Orochi (WO1) on Xbox 360, and Warriors Orochi 2 (WO2) on Xbox 360 and PSP. No
stock file changes, and an install downloads nothing.

Before you start, read the doc that matches the task:

- Moving, resizing or wrapping anything on screen: `docs/design-language.md`.
- Adding an ffmpeg option, format or codec, or rebuilding ffmpeg:
  `packaging/ffmpeg/README.md`.
- Setting up a machine, recording the game or auditing speech:
  `docs/linux-development.md`.
- Installing, previewing an edit or releasing: `docs/building.md`.
  A release follows its numbered steps in order.

## Our own work only

The repository and every release hold only our code, translations, recipes and
hashes, and pointers that name an item in a stock or donor file. Game content
(text, art, audio and anything built from them) enters only at build time, from
the player's copies.

- Key translation rows by a hash of the stock string. A row that uses official
  English stores a pointer to the donor string.
- Name game text by its id or pointer everywhere, docs, comments and tests
  included.
- When `tests/test_repository_hygiene.py` goes red, fix the content rather than
  adding an exception.
- `data/text/dub_captions.json` is the only transcript the owner allows. Ask
  before adding another.

## Donor priority

| Item | Order |
|---|---|
| Menu art, cinematics | WO2 X360, WO1 X360 |
| Dialogue voices | WO2 X360, WO1 X360, then WO2 PSP only for lines neither Xbox 360 disc has |
| Fonts, attack shouts, text | WO1 X360, WO2 X360, WO2 PSP |
| Layout reference (font size, boxes) | WO2 X360 only |
| Music | stock, except the mix inside donor movies |

Our authored work fills the gaps, including PC-only text such as keyboard and
graphics settings.

## Running the game and builds

- Stock and donor files are read-only. Extract and build under `work/`, which git
  ignores. Experiments go in `work/scratch/TASK/`; keep inputs, models and
  hand-backs outside scratch.
- Launch the game whenever a task needs it, in a disposable copy under `work/`,
  through `tools/run_check.py` or `tools/game_harness.py`. Touch a live
  installation only when the user names its path and the operation.
- Keep one test install per checkout, `work/install/`: a reflink copy of the stock
  game that `wozmod install` wrote into. `tools/run_check.py` swaps this
  checkout's runtime and any `--file` into each run, so reinstall only when the
  installer's output changes.
- After editing a check or a label, try `tools/game_harness.py recheck` or
  `preview` before a new run.
- Hand back a change players see with the run's `evidence/contact-sheet.html`.
- Run installs and art builds through `python3 tools/machine_lock.py COMMAND`, and
  time things with `python3 tools/bench.py`, once unless the owner asks for more.
  Do not run concurrent `bench.py` or exclusive measuring jobs in parallel
  (funnel them through one queue), and wait on background
  jobs with `python3 tools/wait_job.py` rather than shell `sleep` loops.
  Builds, game runs and verification can wait for a benchmark, so give them a long
  timeout.
- Stop only runs you started, and free disk space with `tools/cleanup.py`.

## Testing

- While you work, run the test files your change touches:
  `uv run pytest -q FILE...`.
- Test a module through the names production code imports from it, or an internal
  seam its own tests share. When you change a module's tests, move those that
  import anything else onto that interface.
- Use synthetic bytes in `tmp_path` for formats and patch logic. Use stock or
  donor files only for what synthetic bytes cannot show, and skip when they are
  absent.
- Put a slow test behind a `WOZMOD_<NAME>=1` skipif and list the name in
  `SWITCHES` in `tools/verify.py`. Add a test that times the game or a run to
  `ALONE` there. Mark one that needs a particular system `linux_only(reason)` or
  `real_windows(reason)`.

## Comments

Code explains itself: rename, extract or type away a surprise in our own code,
and put the reason for a change in its commit message. A comment stays only as:

- a licence header;
- a docstring or doc comment that states an interface's contract (`///` and
  `//!` in Rust, `/** */` at file scope in C);
- a constraint from outside our code (the stock game, Windows, a driver, a
  compiler, a file format) with its proof: an `https://` link, or the address in
  the stock or donor program;
- a tool directive: a shebang, script metadata (PEP 723), `noqa` with its rule code,
  `fmt`, `type`, `pragma`.

A test names the bug it catches in its name or docstring.

## Commits

Write each one as a short public changelog entry, in words a player could
follow. This format overrides any user-level commit rule.

```
Show the version and redesign the setup window

Players who are not developers could not tell what to pick.

Changes:
- Add -v/--version, and show the version in the window's corner.
- Say why Install is disabled, and what to do after an error.
```

- The why is at most two sentences on what changes for players or contributors.
  Each change is one behaviour. How the work was organised and tested goes in the
  hand-back.
- End a commit that fully fixes a GitHub issue with `Reported in #17`.

## Landing

Work in a linked git worktree: uncommitted edits in the main checkout block
other landings. When the change is ready:

1. Squash the branch to one commit on top of main.
2. Run `tools/verify.py --commit HEAD` until it prints `Verified`.
3. Run `git merge --ff-only BRANCH` in the main checkout. The change has landed
   when main's newest commit is yours.
