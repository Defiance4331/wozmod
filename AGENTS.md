# wozmod

A fan mod for Musou Orochi Z, the Japanese Windows PC release (Koei Tecmo,
2009): English text, voices, movies and menu art, plus gameplay and display patches.
Players get a proxy `d3d9.dll` and a `wozmod/` folder beside the stock
`OROCHI_Z.exe`. The installer builds `wozmod/` on the player's machine from
their own copies of Musou Orochi Z, Warriors Orochi Xbox 360, and Warriors
Orochi 2 Xbox 360 and PSP (all USA). No stock file changes.

## Our own work only

The repository and every release hold only our own work: code, translations we
wrote, recipes, hashes, and pointers that name an item in a stock or donor file.
Game content (Japanese text, official English text, art, audio, archive entries
and anything built from them) enters only at build time, read from the player's
copies.

- Key translation rows by a hash of the stock string. A row that uses official
  English stores a pointer to the donor string, never the text.
- In docs, comments and tests, name game text by its id or pointer, not by
  quoting it.
- One exception, by the owner's decision: `data/text/dub_captions.json` holds
  word-for-word transcripts of the English dub in the four WO1 ending movies,
  which no disc captions in English. Add no other transcript without asking.
- `tests/test_repository_hygiene.py` goes red on game files, Japanese text and
  byte dumps. Fix the content that trips it rather than adding an exception.

## Layout

| Path | Holds |
|---|---|
| `runtime/` | C source of `d3d9.dll` |
| `src/wozmod/`, `native/` | build and install tooling (Python, with Rust for the slow parts) |
| `data/` | our authored data: translations, layout rules, art recipes, donor pointers |
| `tools/` | developer-only tools such as the game harness |
| `packaging/` | release build scripts, the release pins (`pins.py`: only a release checks them), the checks on real Windows, and the helpers that publish a release and close its issues |
| `work/` | ignored: stock and donor extracts, builds, disposable game copies |

## Inputs and the game

- Outside pieces ship inside the zip: an install downloads nothing
  (`tests/test_no_downloads.py`).
- Stock and donor files are read-only inputs. Extract and build only under
  `work/`.
- Donor priority, per item: menu art and cinematics use WO2 X360, then
  WO1 X360. Dialogue voices use WO2 X360, then WO1 X360, then WO2 PSP, whose
  lower-quality takes fill only lines neither Xbox 360 disc has. Fonts, attack
  shouts and text use WO1 X360, then WO2 X360, then WO2 PSP. Our authored work fills the gaps, including PC-only
  text such as keyboard and graphics settings. The layout reference (font
  size, boxes) is WO2 X360 only. Music stays stock, except the mix inside
  donor movies.
- Launch the game whenever a task needs it, in a disposable copy under `work/`,
  through `tools/run_check.py` or `tools/game_harness.py run --slot` (two games
  at most on the machine, from any checkout).
  Touch a live installation only when the user names its path and the operation.
- Test in the game against one install per checkout: `work/install/`, a
  reflink copy of the stock game that `wozmod install` wrote into. Reinstall
  into that folder only when the installer's output changes. `tools/run_check.py`
  runs the checkout's runtime by itself, and takes a single-file change with
  `--file`. A successful automated check keeps evidence and hashes and
  drops the staged game. Failed and interactive runs keep it.
  Do not make another install per task or per round. Each one
  costs about 3 GB of disk.
- For a changed static rule, use `uv run python tools/game_harness.py recheck
  --root RUN SPEC` on a saved check. Add `--watch` to repeat on spec saves.
  For a prepared text table, use `preview --root RUN --screen SCREEN --expect
  LABEL TABLE` in a session opened with `tools/run_check.py --to SCREEN`.
  Stop after eight reloads at most. Capture new evidence for new rendering,
  sound, timing or navigation. Start fresh to check startup or a DLL.
- Put disposable experiments in `work/scratch/TASK/`. Keep durable inputs,
  models and handbacks outside scratch. Leave existing research where it is.
  `tools/cleanup.py` previews rebuildable runs, packages, environments and
  caches. Add `--delete` to remove candidates slowly. Scratch needs its own
  explicit `--only scratch`. Unrecognized top-level folders stay untouched.
- Verification shares builds in the main checkout's `work/verify/builds/`.
  Cleanup keeps recently used builds and environments (seven days by default)
  and those needed by main, linked checkouts or their merge bases. Direct
  pytest readers share one read-only output per step per worker.

## Testing

While you work, run the test files your change touches with
`uv run pytest -q FILE...`. Bugs worth naming here are a shifted offset, a dropped
translation row, and an edit over the wrong stock bytes. Test a module through
its interface: the names production code imports from it, or an internal seam
its own tests share when that seam is real. When you change a module's tests,
move each one that imports a name no production code imports onto that
interface. Synthetic bytes in
`tmp_path` cover formats and patch logic. Use stock or donor files only for
what synthetic bytes cannot show, and skip when they are absent. Slow tests run
only behind a `WOZMOD_<NAME>=1` skipif. Input paths come from `[tests]` in
the main checkout's `work/harness.toml`. A test that cannot run on one system
carries `linux_only(reason)` or `real_windows(reason)`, so both systems collect
the same tests.

Local pytest runs in one process by default. For repeated edits use
`tools/verify.py watch tests/test_menu_sheets.py` or pin a single `FILE::test`.
Omit the target for a suggestion. A preview reports its scope and skips.
It gives no permission to land. Commits lint and check hygiene.
Before landing, squash the change, then use `tools/verify.py --plan --commit HEAD`
to preview and `tools/verify.py --commit HEAD` to run the plan. Main's
`tools/verify_checks.toml` and the installer's dependencies select checks
from both trees. Product and shared tooling changes run the parallel Linux
suite. Independent ordinary and integration checks can overlap on private
copies. Every required case on main must still be accounted for. Required integration tests fail on missing inputs.
Use `tools/verify.py ref text`, `ref art` or `ref voices` for a specific build
and its readers. Replay a historical fix explicitly with `tools/replay.py ID`.

The reference-transaction hook requires a local success receipt matching
main, the candidate tree and the plan. Use `--rerun` for a fresh result.
A run without `--commit` tests a snapshot including untracked files and
cannot authorize a merge. The Windows Python suite is opt-in only. Set
`WOZMOD_WINDOWS=1` for both verification and landing to require it.
Set Windows program paths under `[tests-windows]` in the same harness config.
Targeted Wine probes remain part of the runtime checks. Run
`tools/verify.py release` only at the README's release step.
A release is published only by `packaging/publish_release.py`, after its Windows
zip passed on real Windows: on GitHub (`windows.yml`) and in the local Windows 11
machine (`tools/windows_vm.py`), as the README's release steps say.

Only a run that times something has the machine alone: a benchmark, run
through `python3 tools/bench.py`, and the runs of `tools/verify.py release`
that measure (the timed first install and the played battle's frame rate). A
new test that times the game or a run goes in that release step's `ALONE`.
Time a run once: the owner wants a rough number, not a precise one, so one run
is enough unless the owner asks for more. Every other run
shares the machine at the lowest priority. Run a dev install or an art build through
`python3 tools/machine_lock.py COMMAND`, so it waits while a benchmark
measures. Give a run that may wait for the machine a long timeout (a release
takes about 20 minutes), and stop only runs you started.
Hand back a change players see with the `evidence/contact-sheet.html` that
`tools/run_check.py` writes. On a new clone, run
`git config core.hooksPath tools/githooks`, so the hooks lint each commit and
gate main.

## Comments

Code explains itself: rename, extract or type away a surprise in our own code,
and put the reason for a change in its commit message. A comment stays only as:

- a licence header;
- a docstring or doc comment that states an interface's contract (`///` and
  `//!` in Rust, `/** */` at file scope in C);
- a constraint from outside our code (the stock game, Windows, Direct3D, a
  driver, a compiler, a disc or file format) that carries its proof: an
  `https://` link, or the address in the stock or donor program;
- a tool directive: a shebang, `noqa` with its rule code, `fmt`, `type`, `pragma`.

A test names the bug it catches in its name or docstring. The commit hook
(`tools/check_comments.py`) checks the lines a commit adds or changes in Python,
C, Rust, Java and shader code. Older comments stay until their code changes.

## Commits

Write each one as a short public changelog entry. This format overrides any user-level commit rule.

```
Show the version and redesign the setup window

Players who are not developers could not tell what to pick.

Changes:
- Add -v/--version, and show the version in the window's corner.
- Say why Install is disabled, and what to do after an error.
```

- Subject: sentence case, imperative, at most 72 characters.
- Why: at most two sentences, about what changes for players or contributors.
- Changes: 2 to 6 lines, one behaviour each, in words a player could follow,
  with no blank lines between them.
- Keep test counts, file lists, to-dos, hashes and how the work was organised
  (agents, branches, phases, migrations) in the agent's hand-back.
- Work on a branch merges into main as one squashed commit in this format.
- Do work in progress in a T3 worktree and bring it to main as a commit. The main
  checkout holds only what has landed: git cannot fast-forward main over
  uncommitted edits there, so they hold up every other session's landing.
- A commit that fully fixes a GitHub issue ends with a line such as
  `Reported in #17` or `Reported in #16 and #17`. Publishing the release that
  holds it closes the issue with a link to the release. Never write `Fixes #17`:
  GitHub would close the issue on push, before players can get the fix, and the
  commit hook refuses it.

## Root causes

Fix every defect at its root cause: trace the symptom back to the code, data
or asset that produces it, find out why it is that way, and change that. A
change that only offsets the symptom (a compensating shift, a special case, a
clamp, a widened tolerance, a test exception) is a workaround, and workarounds
are not allowed, even when the result looks right. When the root cause is out of
reach or the real fix needs a decision, report what you found and ask.

## Decisions

Make implementation and workflow decisions yourself. Ask the user about
anything players see or anything that changes what the repo publishes.
