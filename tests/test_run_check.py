"""run_check.py and prepare_run.py without a game: fakes stand in for the supervisor and the harness."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.linux_only("run_check drives the game through the Linux game harness")


@pytest.fixture
def tools():
    import game_harness
    import prepare_run
    import run_check
    return SimpleNamespace(prepare_run=prepare_run, run_check=run_check, game_harness=game_harness)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_cached_hash_is_reused_until_the_file_changes(tools, tmp_path, monkeypatch):
    """Bug: a hash cached for a stock file is reused after the file was replaced, so game.sha256 vouches
    for bytes nobody hashed. A replacement with the old size and mtime counts as a change."""
    cache, path = tmp_path / "cache.json", tmp_path / "LINKDATA1.BIN"
    path.write_bytes(b"one")
    assert tools.prepare_run.cached_sha256s([path], cache)[0] == digest(b"one")
    monkeypatch.setattr(tools.prepare_run, "sha256", lambda p: pytest.fail("a cache hit read the file"))
    assert tools.prepare_run.cached_sha256s([path], cache)[0] == digest(b"one")
    monkeypatch.undo()
    stamp = path.stat()
    path.write_bytes(b"two")
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    replaced = tmp_path / "other"
    replaced.write_bytes(b"two")
    os.utime(replaced, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    os.replace(replaced, path)
    assert tools.prepare_run.cached_sha256s([path], cache)[0] == digest(b"two")
    path.write_bytes(b"three!")
    assert tools.prepare_run.cached_sha256s([path], cache)[0] == digest(b"three!")


def staging(tools, tmp_path, monkeypatch, *, stub_template=True) -> SimpleNamespace:
    """A stock backup, an install with its record, a save fixture and a pinned template, all in tmp_path, ready for
    prepare_run.prepare(name, install, None, "s", cache)."""
    work, prep = tmp_path / "work", tools.prepare_run
    stock, install, fixture, template = tmp_path / "stock", tmp_path / "install", work / "saves/s", work / "runtime-tests/_template"
    for name in prep.STOCK_HASHED:
        (stock / name).parent.mkdir(parents=True, exist_ok=True)
        (stock / name).write_bytes(name.encode())
    (stock / "OROCHI_Z.exe").chmod(0o755)
    (install / "wozmod/entries").mkdir(parents=True)
    (install / "wozmod/table.bin").write_bytes(b"table")
    (install / "wozmod/entries/4059.bin").write_bytes(b"entry")
    (template / "prefix").mkdir(parents=True)
    if stub_template:
        monkeypatch.setattr(prep.wine_template, "template", lambda work: template)
    fixture.mkdir(parents=True)
    (fixture / "save.dat").write_bytes(b"save")
    (fixture / "meta.json").write_text(json.dumps({"save_sha256": digest(b"save")}), encoding="utf-8")
    (tmp_path / "harness.toml").write_text(f'stock_backup = "{stock}"\n', encoding="utf-8")
    monkeypatch.setattr(prep, "WORK", work)
    monkeypatch.setattr(prep, "CONFIG", tmp_path / "harness.toml")
    monkeypatch.setattr(prep, "reflink", lambda source, target: shutil.copytree(source, target, symlinks=True)
                        if source.is_dir() else shutil.copy2(source, target))

    (install / "d3d9.dll").write_bytes(b"dll one")
    record(install)
    return SimpleNamespace(stock=stock, install=install, template=template, cache=tmp_path / "cache.json")


def test_staged_game_sha256_covers_every_file_launch_checks_and_follows_a_new_dll(tools, tmp_path, monkeypatch):
    """Bugs: game.sha256 drops a wozmod file, or d3d9.dll is hashed from a stale cache entry, so launch.sh verifies a
    stale build; a stock file is copied (or missing) instead of linked to the read-only backup; the prefix or Steam
    runtime is copied rather than left to the overlay, or the game link or save is missing from it. A file swapped into
    a run is listed and leaves the install's own; a new stock entry is added and listed; any other name the install
    record lacks is refused."""
    prep, staged = tools.prepare_run, staging(tools, tmp_path, monkeypatch)
    stock, install, template, cache = staged.stock, staged.install, staged.template, staged.cache
    root = prep.prepare("one", install, None, "s", cache)
    expected = {"d3d9.dll": digest(b"dll one"), "wozmod/table.bin": digest(b"table"), "wozmod/entries/4059.bin": digest(b"entry"),
                 "wozmod/install.json": digest((install / "wozmod/install.json").read_bytes())}
    assert prep.recorded(root) == expected
    game = root / "game"
    assert sorted(p.name for p in game.iterdir()) == sorted({*(p.name for p in stock.iterdir()), "d3d9.dll", "wozmod"})
    assert all((game / p.name).is_symlink() and (game / p.name).resolve() == p for p in stock.iterdir())
    assert not (game / "d3d9.dll").is_symlink() and (game / "OROCHI_Z.exe").read_bytes() == b"OROCHI_Z.exe"
    written = sorted(p.relative_to(root).as_posix() for part in prep.OVERLAID for p in (root / part).rglob("*")
                     if p.is_symlink() or not p.is_dir())
    assert written == ["prefix/drive_c/Games/Musou Orochi Z", prep.SAVE]
    assert (root / "prefix/drive_c/Games/Musou Orochi Z").resolve() == game
    assert (root / prep.SAVE).read_bytes() == b"save"
    assert json.loads((root / "fixtures.json").read_text(encoding="utf-8"))["overlays"] == {
        part: str(template / part) for part in prep.OVERLAID}
    (install / "d3d9.dll").write_bytes(b"dll two")
    (install / "wozmod/table.bin").write_bytes(b"table 2")
    record(install)
    assert prep.recorded(prep.prepare("two", install, None, "s", cache)) == expected | {"d3d9.dll": digest(b"dll two"), "wozmod/table.bin": digest(b"table 2"),
                                 "wozmod/install.json": digest((install / "wozmod/install.json").read_bytes())}
    (tmp_path / "work.bin").write_bytes(b"working table")
    root = prep.prepare("three", install, None, "s", cache, replace=[f"wozmod/table.bin={tmp_path / 'work.bin'}"])
    assert prep.recorded(root)["wozmod/table.bin"] == digest(b"working table") == digest((root / "game/wozmod/table.bin").read_bytes())
    assert (install / "wozmod/table.bin").read_bytes() == b"table 2"
    assert json.loads((root / "fixtures.json").read_text(encoding="utf-8"))["replaced"] == {"wozmod/table.bin": str(tmp_path / "work.bin")}
    with pytest.raises(ValueError, match="install record"):
        prep.prepare("four", install, None, "s", cache, replace=[f"wozmod/new.bin={tmp_path / 'work.bin'}"])
    root = prep.prepare("five", install, None, "s", cache, replace=[f"wozmod/entries/4102.bin={tmp_path / 'work.bin'}"])
    assert prep.recorded(root)["wozmod/entries/4102.bin"] == digest((root / "game/wozmod/entries/4102.bin").read_bytes())
    assert not (install / "wozmod/entries/4102.bin").exists()


def test_launch_check_hashes_only_mod_files_whose_stamp_moved_and_refuses_a_changed_or_missing_one(
        tools, tmp_path, monkeypatch):
    """Bug: the launch check trusts a rewritten mod file because a stamp exists, refuses a file only touched, or goes
    back to reading the whole multi-GB copy on every launch; or prepare_run.py stages a record it cannot read back."""
    prep, staged = tools.prepare_run, staging(tools, tmp_path, monkeypatch)
    root = prep.prepare("run", staged.install, None, "s", staged.cache)
    game = root / "game"
    monkeypatch.setattr(prep.hashlib, "file_digest", lambda *a: pytest.fail("an unchanged file was read"))
    prep.verify_copy(root, game)
    monkeypatch.undo()
    os.utime(game / "wozmod/table.bin")
    prep.verify_copy(root, game)
    (game / "wozmod/table.bin").write_bytes(b"mud")
    with pytest.raises(ValueError, match="changed"):
        prep.verify_copy(root, game)
    (game / "wozmod/table.bin").unlink()
    with pytest.raises(ValueError, match="lost"):
        prep.verify_copy(root, game)


def test_tools_and_tests_read_the_main_checkouts_harness_toml_from_a_linked_worktree(monkeypatch, linked_worktree):
    """Bug: from a linked worktree, prepare_run.py reads (and stages under) the worktree's own work/, which a fresh
    worktree lacks, while the tests and the game slots use the main checkout's."""
    import runpy

    import checkout
    main, worktree = linked_worktree
    monkeypatch.setattr(checkout, "REPO", worktree)
    monkeypatch.delenv("WOZMOD_HARNESS_CONFIG", raising=False)
    tools_dir, tests_dir = Path(__file__).resolve().parents[1] / "tools", Path(__file__).resolve().parent
    stager = runpy.run_path(str(tools_dir / "prepare_run.py"))
    (main / "work").mkdir(exist_ok=True)
    (main / "work/harness.toml").write_text('[tests]\nWOZMOD_TEST_PATH = "shared"\n', encoding="utf-8")
    monkeypatch.setenv("WOZMOD_TEST_PATH", "previous")
    monkeypatch.delenv("WOZMOD_TEST_PATH")
    runpy.run_path(str(tests_dir / "conftest.py"))
    assert os.environ["WOZMOD_TEST_PATH"] == "shared"
    assert (stager["CONFIG"], stager["WORK"]) == (main / "work/harness.toml", main / "work")



def record(install: Path) -> None:
    """The installer's record of every file under install, as `wozmod install` writes it."""
    files = {p.relative_to(install).as_posix(): digest(p.read_bytes())
             for p in [install / "d3d9.dll", *(install / "wozmod").rglob("*")] if p.is_file() and p.name != "install.json"}
    (install / "wozmod/install.json").write_text(json.dumps({"format": 1, "files": files}), encoding="utf-8")


ART = ("wozmod/entries/4059.bin", "wozmod/entries/4060.bin", "wozmod/glyphs.bin", "wozmod/hires.bin",
       "wozmod/prompts-playstation.bin", "wozmod/prompts-xbox.bin")


def test_an_art_build_swaps_exactly_the_installs_menu_art(tools, tmp_path, monkeypatch):
    """Bugs: a file of the art folder that is not the install's menu art (a review file, a table.bin) is staged, or a
    partial art build (one built without --hires) goes in beside the install's older art, so a run mixes two builds;
    or a swapped file is staged with other bytes than the build's."""
    prep, staged = tools.prepare_run, staging(tools, tmp_path, monkeypatch)
    for name in ART:
        (staged.install / name).write_bytes(b"installed " + name.encode())
    record(staged.install)
    folders = {"whole build": ART, "a review file": (*ART, "wozmod/review/notes.json"),
               "a text table": (*ART, "wozmod/table.bin"), "no hires.bin": ART[:3] + ART[4:]}
    outcomes = {}
    for case, names in folders.items():
        folder = tmp_path / "art" / case.replace(" ", "-")
        for name in names:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(b"built " + name.encode())
        try:
            root = prep.prepare(case.replace(" ", "-"), staged.install, None, "s", staged.cache, art=folder)
        except ValueError:
            outcomes[case] = "refused"
            continue
        game = {name: (root / "game" / name).read_bytes() for name in (*ART, "wozmod/table.bin")}
        outcomes[case] = (game == {**{name: b"built " + name.encode() for name in ART}, "wozmod/table.bin": b"table"}
                          and all(prep.recorded(root)[name] == digest(data) for name, data in game.items()))
    assert outcomes == {"whole build": True, "a review file": "refused", "a text table": "refused",
                        "no hires.bin": "refused"}


def test_run_starts_from_a_fixture_a_save_file_or_no_save(tools, tmp_path, monkeypatch):
    """Bugs: a save.dat path is looked up only as a fixture name, or staged with other bytes; a fresh-profile run
    (--save none) gets a save anyway, or silently sees the template prefix's save through its overlay."""
    prep, staged = tools.prepare_run, staging(tools, tmp_path, monkeypatch)
    (tmp_path / "edited.dat").write_bytes(b"edited save")
    root = prep.prepare("file", staged.install, None, str(tmp_path / "edited.dat"), staged.cache)
    assert (root / prep.SAVE).read_bytes() == b"edited save"
    assert json.loads((root / "fixtures.json").read_text(encoding="utf-8"))["save"] == {
        "name": str(tmp_path / "edited.dat"), "sha256": digest(b"edited save"), "key_configs": []}
    root = prep.prepare("fresh", staged.install, None, "none", staged.cache)
    assert not (root / prep.SAVE).exists() and (root / prep.SAVE).parent.is_dir()
    assert json.loads((root / "fixtures.json").read_text(encoding="utf-8"))["save"] == {"name": "none", "sha256": None,
                                                                        "key_configs": []}
    (staged.template / prep.SAVE).parent.mkdir(parents=True)
    (staged.template / prep.SAVE).write_bytes(b"template save")
    with pytest.raises(ValueError, match="template prefix holds"):
        prep.prepare("shadowed", staged.install, None, "none", staged.cache)


def test_fixture_key_config_lands_where_the_game_reads_it(tools, tmp_path, monkeypatch):
    """Bugs: a fixture's inputmap1.dat is staged beside save.dat in Savedata/, where the game never reads it, so the
    run keeps the template's map with no pad; or a Key Config edited after export is staged unchecked."""
    prep, staged = tools.prepare_run, staging(tools, tmp_path, monkeypatch)
    fixture = prep.WORK / "saves/s"
    (fixture / "inputmap1.dat").write_bytes(b"pad map")
    meta = json.loads((fixture / "meta.json").read_text(encoding="utf-8"))
    (fixture / "meta.json").write_text(json.dumps({**meta, "inputmap_sha256": {"inputmap1.dat": digest(b"pad map")}}), encoding="utf-8")
    root = prep.prepare("mapped", staged.install, None, "s", staged.cache)
    profile = (root / prep.SAVE).parent.parent
    assert (profile / "inputmap1.dat").read_bytes() == b"pad map"
    assert json.loads((root / "fixtures.json").read_text(encoding="utf-8"))["save"]["key_configs"] == ["inputmap1.dat"]
    (fixture / "inputmap1.dat").write_bytes(b"edited map")
    with pytest.raises(ValueError, match="changed since export"):
        prep.prepare("edited-map", staged.install, None, "s", staged.cache)


@pytest.mark.parametrize("change", ["leftover", "edited", "missing"])
def test_install_that_differs_from_its_installer_record_is_refused(tools, tmp_path, change):
    """Bugs: a run stages a file the installer never wrote (a settings.ini or runtime.log from an earlier launch),
    a hand-edited table.bin, or an install missing a file, so harness evidence shows a build no player has."""
    install = tmp_path / "install"
    (install / "wozmod").mkdir(parents=True)
    (install / "d3d9.dll").write_bytes(b"dll")
    (install / "wozmod/table.bin").write_bytes(b"table")
    record(install)
    assert set(tools.prepare_run.installed_files(install, tmp_path / "cache.json")) == {"d3d9.dll", "wozmod/table.bin"}
    if change == "leftover":
        (install / "wozmod/settings.ini").write_text("[display]\nfps=120\n", encoding="utf-8")
    elif change == "edited":
        (install / "wozmod/table.bin").write_bytes(b"other")
    else:
        (install / "wozmod/table.bin").unlink()
    with pytest.raises(ValueError, match="table.bin|settings.ini"):
        tools.prepare_run.installed_files(install, tmp_path / "cache.json")


class FakeSupervisor:
    def __init__(self, root: Path, reason: str, game_exit: bool = False):
        (root / "slot.json").write_text("{}", encoding="utf-8")
        (root / "evidence").mkdir(parents=True)
        (root / "evidence/exit.json").write_text(json.dumps({"reason": reason}), encoding="utf-8")
        if game_exit:
            (root / "evidence/game-exit.json").write_text(json.dumps({"returncode": 0}), encoding="utf-8")


def args(tmp_path, spec, only=None):
    import game_harness
    (tmp_path / "d3d9.dll").write_bytes(b"MZ" + game_harness.TEST_MAGIC)
    return SimpleNamespace(spec=spec, install=tmp_path, dll=tmp_path / "d3d9.dll", save="s", setting=[], file=[], art=None, pad=None, only=only,
                           name="check")


@pytest.fixture
def spec(tmp_path):
    path = tmp_path / "spec.toml"
    path.write_text('[[screen]]\nname = "a"\nroute = "menu"\n[[screen.assert]]\nkind = "no_cjk"\n', encoding="utf-8")
    return path


def drive_with(tools, tmp_path, monkeypatch, spec, runs, check=0, only=None, game_exit=False):
    """run_check over scripted runs, each its exit reason. Returns (exit code, run directories staged)."""
    staged = []
    monkeypatch.setattr(tools.prepare_run, "WORK", tmp_path / "work")
    monkeypatch.setattr(tools.run_check, "stop", lambda root, proc: None)
    monkeypatch.setattr(tools.run_check.harness, "check", lambda root, spec, only: check)

    def stage(name, install, dll, save, settings=(), replace=(), art=None):
        staged.append(tmp_path / "work/runtime-tests" / name)
        (staged[-1] / "game").mkdir(parents=True)
        (staged[-1] / "game.sha256").write_text("abc  d3d9.dll\n", encoding="utf-8")
        return staged[-1]

    def start(root, pad=False, **_):
        FakeSupervisor(root, runs[len(staged) - 1], game_exit)
        return SimpleNamespace()

    return tools.run_check.run_check(args(tmp_path, spec, only), stage, start), staged


@pytest.mark.parametrize("second_run_starts", [True, False], ids=["second-run-starts", "never-starts"])
def test_a_run_that_ends_before_the_game_starts_is_retried_twice_in_fresh_run_directories(
        tools, tmp_path, monkeypatch, spec, second_run_starts):
    """Bugs: a pulse start failure (reason unknown, no game) fails the whole check instead of staging a new run; the
    retry loop runs forever, or exits 0 after a game that never started."""
    retries = tools.run_check.RETRIES
    ups = iter([False, True] if second_run_starts else [False] * (retries + 1))
    monkeypatch.setattr(tools.run_check, "wait_up", lambda root, proc: next(ups))
    ends = ["unknown", "stopped"] if second_run_starts else ["unknown"] * (retries + 1)
    code, staged = drive_with(tools, tmp_path, monkeypatch, spec, ends)
    assert (code, len(staged)) == ((0, 2) if second_run_starts else (1, retries + 1))
    assert (staged[-1] / "game").exists() != second_run_starts
    assert (staged[0] / "game").exists()
    assert (staged[-1] / "evidence/run-check.json").exists()
    assert len(set(staged)) == len(staged) and staged[1].name.endswith("-r1")


def test_run_is_never_retried_once_the_game_started(tools, tmp_path, monkeypatch, spec):
    """Bug: a game that crashed before its first frame, or drew a frame and then ended 'unknown' (compositor lost), is
    staged again and hides the failure behind a second run."""
    monkeypatch.setattr(tools.run_check, "wait_up", lambda root, proc: False)
    code, staged = drive_with(tools, tmp_path, monkeypatch, spec, ["crash"] * 3)
    assert code == 1 and len(staged) == 1
    code, staged = drive_with(tools, tmp_path, monkeypatch, spec, ["unknown"] * 3, game_exit=True)
    assert code == 1 and len(staged) == 1
    monkeypatch.setattr(tools.run_check, "wait_up", lambda root, proc: True)
    code, staged = drive_with(tools, tmp_path, monkeypatch, spec, ["unknown"] * 3)
    assert code == 1 and len(staged) == 1


@pytest.mark.parametrize("routed, stopped", [(0, False), (1, True)])
def test_run_routed_with_to_stays_up_unless_the_route_failed(tools, tmp_path, monkeypatch, spec, routed, stopped):
    """Bugs: the game a --to run routed is stopped when run_check exits, so the hand commands that follow find no game;
    a failed route leaves its game holding a slot."""
    monkeypatch.setattr(tools.prepare_run, "WORK", tmp_path / "work")
    monkeypatch.setattr(tools.run_check, "wait_up", lambda root, proc: True)
    monkeypatch.setattr(tools.run_check.harness, "route", lambda root, screen, stage, movie=None, officers=None: routed)
    stops = []
    monkeypatch.setattr(tools.run_check, "stop", lambda root, proc: stops.append(root))

    def stage(name, install, dll, save, settings=(), replace=(), art=None):
        (tmp_path / "work/runtime-tests" / name).mkdir(parents=True)
        return tmp_path / "work/runtime-tests" / name

    def start(root, pad=False, **_):
        FakeSupervisor(root, "stopped")
        return SimpleNamespace()

    options = SimpleNamespace(**vars(args(tmp_path, spec)), to="title", stage=None)
    assert tools.run_check.run_check(options, stage, start) == routed
    assert bool(stops) == stopped


def test_release_dll_given_with_dll_is_refused_before_staging(tools, tmp_path, monkeypatch, spec):
    """Bug: a release d3d9.dll, which has no test mailbox, is staged and booted, and the run waits out its five-minute
    start limit before failing."""
    options = args(tmp_path, spec)
    options.dll = tmp_path / "release.dll"
    options.dll.write_bytes(b"MZ release build")
    staged = []
    assert tools.run_check.run_check(options, lambda *a, **k: staged.append(a), None) == 1
    assert staged == []


@pytest.mark.parametrize("stale_test_build", [False, True])
def test_implicit_dll_always_comes_from_the_checkout(tools, tmp_path, monkeypatch, spec, stale_test_build):
    """Bug: with no --dll, the install's release d3d9.dll is staged (no route or check can answer), or the test build
    is made but the install's DLL is what goes into the run."""
    import game_harness
    monkeypatch.setattr(tools.prepare_run, "WORK", tmp_path / "work")
    options = args(tmp_path, spec)
    options.dll = None
    if not stale_test_build:
        (tmp_path / "d3d9.dll").write_bytes(b"MZ release build")

    def build(install, into):
        assert install == tmp_path
        (into / "d3d9.dll").write_bytes(b"MZ fresh" + game_harness.TEST_MAGIC)
        return into / "d3d9.dll"

    staged = []

    def stage(name, install, dll, save, settings=(), replace=(), art=None):
        staged.append(dll.read_bytes())
        raise ValueError("staged")

    with pytest.raises(ValueError, match="staged"):
        tools.run_check.run_check(options, stage, None, build)
    assert staged[-1] == b"MZ fresh" + game_harness.TEST_MAGIC


def test_misspelt_only_name_fails_before_any_staging(tools, tmp_path, monkeypatch, spec):
    """Bug: the typo is found after a minute of staging and boot (or not at all)."""
    code, staged = drive_with(tools, tmp_path, monkeypatch, spec, [], only="a,zz")
    assert code == 1 and staged == []


def test_settings_land_where_the_runtime_reads_them(tools):
    """Bugs: a setting is written under the wrong section or key, or a key is renamed in the C, so the runtime's
    GetPrivateProfile read falls back to its default and a "120 FPS" run plays at 60."""
    import configparser
    import re
    prep = tools.prepare_run
    read = set(re.findall(r'GetPrivateProfile(?:String|Int)W\(L"(\w+)", L"(\w+)"',
                          (prep.REPO / "runtime/english_runtime.c").read_text(encoding="utf-8")))
    ini = configparser.ConfigParser()
    ini.read_string(prep.settings_ini([f"{key}={(allowed or ('70',))[0]}" for key, allowed in prep.SETTINGS.items()]))
    written = {(section, key) for section in ini.sections() for key in ini[section]}
    release_only = {("diagnostics", "raw_log")}
    assert written.isdisjoint(release_only) and written | release_only == read


def test_contact_sheet_shows_each_screens_capture_beside_its_own_rows(tmp_path, monkeypatch):
    """Bug: rows grouped under the wrong screen, or a capture shown for a screen that was never captured,
    makes a FAIL look like it belongs to a screen that passed."""
    import contact_sheet
    from PIL import Image

    Image.new("RGB", (8, 4), "red").save(tmp_path / "a.png")
    report = {"spec": "layout.toml", "rows": [
        {"screen": "a", "assertion": "line_count", "ok": True, "numbers": {}, "capture": None},
        {"screen": "b", "assertion": "fits", "ok": False, "numbers": {"over": 3}, "capture": None},
        {"screen": "a", "assertion": "ink", "ok": True, "numbers": {}, "capture": str(tmp_path / "a.png")},
    ]}
    (tmp_path / "check-report.json").write_text(json.dumps(report), encoding="utf-8")
    page = contact_sheet.write(tmp_path).read_text(encoding="utf-8")

    a, b = page.split("<section>")[1:]
    assert "<h2>a</h2><img" in a and a.count("<li class=PASS>") == 2 and "FAIL" not in a
    assert "<h2>b</h2><p class=none>" in b and "<li class=FAIL><b>FAIL</b> fits {&quot;over&quot;: 3}" in b
    assert "2 screens, 3 rows, 1 failed" in page


def test_wait_up_keeps_waiting_while_the_run_starts_but_fails_at_once_on_a_symlinked_run_path(tools, tmp_path, monkeypatch):
    """Bug: every ValueError counted as "not ready", so a bad run path waited out the whole boot timeout."""
    monkeypatch.setattr(tools.run_check, "POLL", 0.02)
    running = SimpleNamespace(poll=lambda: None)
    root = tmp_path / "run"
    (root / "control").mkdir(parents=True)
    (root / "slot.json").write_text("{}", encoding="utf-8")
    began = time.monotonic()
    assert tools.run_check.wait_up(root, running, 0.15) is False
    assert time.monotonic() - began >= 0.15
    (tmp_path / "link").symlink_to(root)
    with pytest.raises(ValueError, match="symlinks"):
        tools.run_check.wait_up(tmp_path / "link", running, 2)


@pytest.mark.parametrize("video", [True, False])
def test_video_reaches_the_supervisor(tools, tmp_path, monkeypatch, spec, video):
    """Bug: run_check --video is accepted but not passed to `game_harness.py run`, so the game outputs 4K through FSR
    and a recording halves its frame rate."""
    commands = []
    monkeypatch.setattr(tools.prepare_run, "WORK", tmp_path / "work")
    monkeypatch.setattr(tools.run_check.subprocess, "Popen", lambda command, **_: commands.append(command))
    monkeypatch.setattr(tools.run_check, "wait_up", lambda root, proc: True)
    monkeypatch.setattr(tools.run_check.harness, "route", lambda root, screen, stage, movie=None, officers=None: 0)

    def stage(name, install, dll, save, settings=(), replace=(), art=None):
        (tmp_path / "work/runtime-tests" / name).mkdir(parents=True)
        return tmp_path / "work/runtime-tests" / name

    options = SimpleNamespace(**vars(args(tmp_path, spec)), to="title", stage=None, video=video)
    assert tools.run_check.run_check(options, stage) == 0
    assert ["--video" in command for command in commands] == [video]


def test_boot_clock_starts_once_the_run_holds_a_slot_and_the_wait_names_the_holders(tools, tmp_path, monkeypatch,
                                                                                    capsys):
    """Bugs: the wait for a busy slot counts against the boot limit, so a launch behind another game fails as never
    started; or the waiting launch cannot say who holds the slots (a free one listed, or a holder left out)."""
    monkeypatch.setattr(tools.run_check, "POLL", 0.02)
    monkeypatch.setattr(tools.run_check.harness, "work", lambda: tmp_path / "work")
    monkeypatch.setattr(tools.run_check.harness.machine_lock, "work", lambda: tmp_path / "work")
    (tmp_path / "work").mkdir()
    held = tools.run_check.harness.take_slot("their-run")[0]
    assert tools.run_check.harness.slot_holders() == ["their-run (0 min)"]
    root = tmp_path / "work/runtime-tests/r1"
    (root / "control").mkdir(parents=True)
    threading.Timer(0.2, lambda: (root / "slot.json").write_text("{}", encoding="utf-8")).start()
    began = time.monotonic()
    assert tools.run_check.wait_up(root, SimpleNamespace(poll=lambda: None), 0.15) is False
    os.close(held)
    assert time.monotonic() - began >= 0.35
    assert tools.run_check.harness.slot_holders() == []


def test_a_launch_waiting_behind_a_measuring_run_names_the_machine_lock_and_who_is_ahead(tools, tmp_path,
                                                                                         monkeypatch, capsys):
    """Bugs: a launch queued for the machine (behind a benchmark, or the first-come line) reports that it waits for a
    game slot "held by nobody now"; or it counts shared runs ahead of it, which it would go in beside, as waits; or a
    launch that ends while run_check reads what it waits for is reported as waiting for a free game slot."""
    import subprocess
    import sys

    monkeypatch.setattr(tools.run_check, "POLL", 0.02)
    lock = tools.run_check.harness.machine_lock
    monkeypatch.setattr(lock, "work", lambda: tmp_path / "work")
    monkeypatch.delenv(lock.HELD, raising=False)
    (tmp_path / "work").mkdir()
    heavy = lock.hold("measure", "bench", 0.01)
    line = tmp_path / "work" / lock.LINE

    def wait_for(predicate) -> None:
        deadline = time.monotonic() + 5
        while not predicate():
            assert time.monotonic() < deadline
            time.sleep(0.01)

    shared, install = [], []
    threading.Thread(target=lambda: shared.append(lock.hold("test", "a test run", 0.01)), daemon=True).start()
    wait_for(lambda: line.is_dir() and any(p.name.endswith("-test") and not p.name.startswith(".") for p in line.iterdir()))
    threading.Thread(target=lambda: install.append(lock.hold("measure", "bench run 2", 0.01)), daemon=True).start()
    wait_for(lambda: any(p.name.endswith("-measure") and not p.name.startswith(".") for p in line.iterdir()))
    launch = subprocess.Popen([sys.executable, "-c", (
        f"import sys, time; sys.path.insert(0, {str(Path(lock.__file__).parent)!r}); import machine_lock; "
        f"machine_lock.work = lambda: __import__('pathlib').Path({str(tmp_path / 'work')!r}); "
        "machine_lock.hold('game', 'the game', 0.01); time.sleep(30)")], env={k: v for k, v in os.environ.items() if k != lock.HELD})
    try:
        wait_for(lambda: lock.waits(launch.pid) is not None)
        root = tmp_path / "work/runtime-tests/r1"
        root.mkdir(parents=True)
        reads, waits = [], lock.waits

        def ends_on_the_second_read(pid):
            reads.append(pid)
            if len(reads) == 2:
                launch.kill()
                launch.wait()
            return waits(pid)

        monkeypatch.setattr(lock, "waits", ends_on_the_second_read)
        assert tools.run_check.wait_slot(root, launch, 0.08) is False
    finally:
        launch.kill()
        launch.wait()
        os.close(heavy)
        for waiter in (shared, install):
            deadline = time.monotonic() + 5
            while not waiter and time.monotonic() < deadline:
                time.sleep(0.01)
            os.close(waiter[0])
    said = [line for line in capsys.readouterr().err.splitlines() if line.startswith("run_check:")]
    holder = f"bench (pid {os.getpid()}, in {os.getcwd()}) (0 min)"
    assert said and set(said) == {f"run_check: waiting for the machine, held by {holder}; 1 run(s) wait ahead"}


def test_ab_runs_a_on_the_install_as_it_stands_and_b_with_the_swaps_and_exits_on_b(tools, tmp_path, monkeypatch):
    """Bugs: a swap leaks into run A, so both sides show the working build; B is staged without its swaps; A's FAIL
    rows (the state the swap fixes) fail the A/B run."""
    spec = tmp_path / "spec.toml"
    spec.write_text('[[screen]]\nname = "s"\nroute = "menu"\n[[screen.assert]]\nkind = "no_cjk"\n', encoding="utf-8")
    seen = {}

    def run(args, stage):
        root = stage(args.name)
        (root / "evidence").mkdir(parents=True)
        (root / "evidence/check-report.json").write_text(json.dumps({"spec": str(spec), "rows": [
            {"screen": "s", "assertion": "no_cjk", "ok": args.name.endswith("-b"), "numbers": {}, "capture": None}]}), encoding="utf-8")
        seen[args.name] = (args.dll, args.file, args.art)
        return 0 if args.name.endswith("-b") else 1

    dll, file = tmp_path / "test.dll", ["wozmod/table.bin=new.bin"]
    args = SimpleNamespace(spec=spec, name="x", dll=dll, file=file, art=tmp_path / "art", to=None, ab="install",
                           setting=[])
    code = tools.run_check.ab(args, run, stage=lambda name: tmp_path / name)
    assert code == 0
    assert seen == {"x-a": (None, [], None), "x-b": (dll, file, tmp_path / "art")}
    assert (tmp_path / "x-b/evidence/ab-sheet.html").is_file()


def test_ab_stock_runs_a_as_the_stock_game_whatever_language_the_caller_set(tools, tmp_path):
    """Bug: --ab stock stages A with the mod's art still served, so A still draws English lettering from hires.bin
    over the stock texture (runtime/english_runtime.c:2800), or a caller's language.text=english is read first.
    The runtime reads the first [language] text= of settings.ini; japanese turns off its hires rows and entries."""
    spec = tmp_path / "spec.toml"
    spec.write_text('[[screen]]\nname = "s"\nroute = "menu"\n[[screen.assert]]\nkind = "no_cjk"\n', encoding="utf-8")
    texts = {}

    def run(args, stage):
        ini = tools.prepare_run.settings_ini(args.setting)
        texts[args.name[-1]] = next((line.split("=")[1] for line in ini.splitlines() if line.startswith("text=")), None)
        return 0

    args = SimpleNamespace(spec=spec, name="x", dll=None, file=["wozmod/entries/1.bin=n.bin"], art=None, to=None,
                           ab="stock", setting=["language.text=english", "display.fps=120"])
    tools.run_check.ab(args, run, stage=lambda name: tmp_path / name)
    assert texts == {"a": "japanese", "b": "english"}


def test_ab_sheet_pairs_each_screens_a_and_b_captures_by_name_cropped_in_layout_px(tmp_path):
    """Bugs: the A and B images trade places; pairs are matched by position, so a screen run A never reached shifts
    every later pair; the crop box is read as capture px on a 2x capture and shows a quarter of the region."""
    import base64
    import io

    import contact_sheet
    from PIL import Image

    def capture(path: Path, corner: str) -> str:
        image = Image.new("RGB", (2560, 1440), "red")
        image.paste(corner, (0, 0, 1280, 720))
        image.save(path)
        return str(path)

    def report(folder: Path, captures: dict[str, str]) -> Path:
        folder.mkdir()
        rows = [{"screen": n, "assertion": "ink", "ok": True, "numbers": {}, "capture": c} for n, c in captures.items()]
        (folder / "check-report.json").write_text(json.dumps({"spec": "layout.toml", "rows": rows}), encoding="utf-8")
        return folder

    a = report(tmp_path / "a", {"late": capture(tmp_path / "a.png", "green")})
    b = report(tmp_path / "b", {"early": capture(tmp_path / "b1.png", "blue"), "late": capture(tmp_path / "b2.png", "blue")})
    page = contact_sheet.write_ab(a, b, {"late": [0, 0, 640, 360]}).read_text(encoding="utf-8")

    def images(section: str) -> list[tuple[tuple[int, int], tuple[int, int, int]]]:
        found = []
        for data in section.split("src='data:image/jpeg;base64,")[1:]:
            image = Image.open(io.BytesIO(base64.b64decode(data.split("'")[0])))
            found.append((image.size, image.getpixel((image.width // 2, image.height // 2))))
        return found

    def near(pixel, colour) -> bool:
        return all(abs(p - c) < 40 for p, c in zip(pixel, colour, strict=True))

    early, late = page.split("<section>")[1:]
    assert "<h2>early</h2>" in early and "this run did not reach the screen" in early.split("<figure>")[1]
    [(size, pixel)] = images(early)
    assert size == (960, 540) and near(pixel, (255, 0, 0))
    (a_size, a_pixel), (b_size, b_pixel) = images(late)
    assert a_size == b_size == (960, 540) and near(a_pixel, (0, 128, 0)) and near(b_pixel, (0, 0, 255))


def test_entries_dir_swaps_each_rebuilt_entry_over_the_installed_one(tools, tmp_path, monkeypatch):
    """Bug: a rebuilt menu-art entry goes in under the wrong installed path, so the run quietly shows the old art."""
    built = tmp_path / "entries"
    built.mkdir()
    for ordinal in (4074, 4104):
        (built / f"{ordinal}.bin").write_bytes(b"x")
    seen = []
    monkeypatch.setattr(tools.run_check, "run_check", lambda args: seen.append(args.file) or 0)
    assert tools.run_check.main(["--install", str(tmp_path), "--entries-dir", str(built)]) == 0
    assert seen == [[f"wozmod/entries/{n}.bin={built / f'{n}.bin'}" for n in (4074, 4104)]]


def test_startup_refusal_reports_the_incompatible_file_without_polling(tools, tmp_path, monkeypatch):
    (tmp_path / "slot.json").touch()
    folder = tmp_path / "game/wozmod"
    folder.mkdir(parents=True)
    (folder / "runtime.log").write_text("refused: hires.bin\nwozmod is off: it patched nothing\n", encoding="utf-8")
    monkeypatch.setattr(tools.game_harness, "send", lambda *a: pytest.fail("refused startup has no mailbox"))
    with pytest.raises(ValueError, match="hires.bin"):
        tools.run_check.wait_up(tmp_path, SimpleNamespace(poll=lambda: None))


def test_wrong_art_is_reported_before_taking_a_game_slot(tools, tmp_path, spec, monkeypatch):
    monkeypatch.setattr(tools.prepare_run, "WORK", tmp_path)
    options = args(tmp_path, spec)
    options.dll = None

    def stage(*args, **kwargs):
        folder = tmp_path / "game/wozmod"
        folder.mkdir(parents=True)
        (folder / "hires.bin").write_bytes(b"obsolete")
        return tmp_path

    with pytest.raises(ValueError, match="hires.bin"):
        tools.run_check.run_check(options, stage, lambda *a, **k: pytest.fail("started the game"), lambda *a: None)


@pytest.fixture
def wine_staging(tools, tmp_path, monkeypatch):
    """Stage through the actual prefix builder with synthetic Wine programs and DLLs."""
    from fake_program import program

    staged = staging(tools, tmp_path, monkeypatch, stub_template=False)
    binaries = tmp_path / "bin"
    program(binaries / "wine", "print('wine-11')")
    program(binaries / "wineserver", "")
    program(binaries / "xvfb-run", """
import getpass, os, sys
from pathlib import Path
assert sys.argv[2:] == ['wineboot', '-i']
drive = Path(os.environ['WINEPREFIX']) / 'drive_c'
(drive / 'windows/syswow64').mkdir(parents=True)
(drive / 'users' / getpass.getuser()).mkdir(parents=True)
""")
    monkeypatch.setenv("PATH", str(binaries))
    dxvk = tmp_path / "dxvk"
    dxvk.mkdir()
    monkeypatch.setenv("WOZMOD_DXVK", str(dxvk))
    for name in ("dxgi.dll", "d3d9.dll"):
        (dxvk / name).write_bytes(b"original")
    return staged


@pytest.mark.parametrize("drift", ["self-updating launcher", "proton updated", "set up by another proton",
                                   "steam updated", "unpatched proton"])
def test_template_a_launch_would_rebuild_is_refused(tools, wine_staging, drift):
    """Bug: a Wine launch reuses or modifies an old template file that an existing checkout can still have."""
    staged = wine_staging
    legacy = staged.template / {
        "self-updating launcher": "launch.sh",
        "proton updated": "proton/files/share/wine/wine.inf",
        "set up by another proton": "prefix/config_info",
        "steam updated": "steamrt/run",
        "unpatched proton": "proton/proton",
    }[drift]
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text(drift, encoding="utf-8")
    root = tools.prepare_run.prepare("fresh", staged.install, None, "s", staged.cache)
    script = (root / "launch.sh").read_text(encoding="utf-8")
    prefix = Path(json.loads((root / "fixtures.json").read_bytes())["overlays"]["prefix"])
    assert "exec wine " in script and "proton" not in script.lower()
    assert prefix != staged.template / "prefix"
    assert (prefix / "drive_c/windows/syswow64/dxgi.dll").read_bytes() == b"original"
    assert legacy.read_text(encoding="utf-8") == drift


def test_patched_proton_keeps_identical_dlls_and_replaces_changed_ones(tools, wine_staging, tmp_path):
    """An unchanged DLL keeps its inode. A changed one reaches new runs without changing active ones."""
    staged = wine_staging

    def library(name):
        root = tools.prepare_run.prepare(name, staged.install, None, "s", staged.cache)
        prefix = json.loads((root / "fixtures.json").read_bytes())["overlays"]["prefix"]
        return Path(prefix) / "drive_c/windows/syswow64/d3d9.dll"

    original = library("first")
    assert original.samefile(library("same"))
    (tmp_path / "dxvk/d3d9.dll").write_bytes(b"updated")
    assert library("changed").read_bytes() == b"updated"
    assert original.read_bytes() == b"original"


def test_a_proton_whose_try_copy_changed_is_not_patched(tools, wine_staging, tmp_path):
    """A foreign launcher's copy routine must stay untouched even when Wine setup fails."""
    staged = wine_staging
    script = staged.template / "proton/proton"
    script.parent.mkdir()
    script.write_bytes(b"def try_copy(*args): raise RuntimeError")
    (tmp_path / "dxvk/dxgi.dll").unlink()
    with pytest.raises(FileNotFoundError, match="dxgi.dll"):
        tools.prepare_run.prepare("broken", staged.install, None, "s", staged.cache)
    assert script.read_bytes() == b"def try_copy(*args): raise RuntimeError"
    assert not (staged.template.parent / "broken").exists()


def test_session_reuses_loaded_battle_and_exits_to_menu_on_stage_or_display_change(tools, tmp_path, monkeypatch):
    """Bugs: Session.enter() either re-routes on the same stage and settings (losing warm reuse), or fails to leave
    a loaded battle to menu before changing stage-load settings or switching stages, or leaves measure/game dirty on
    exit or error."""
    monkeypatch.setattr(tools.prepare_run, "WORK", tmp_path)
    (tmp_path / "runtime-tests").mkdir()
    install = tmp_path / "install"
    install.mkdir()
    dll = tmp_path / "d3d9.dll"
    dll.write_bytes(tools.game_harness.TEST_MAGIC)

    state = {"at": "boot", "fps": 60, "all_characters": False, "long_distance": False}
    events: list[tuple] = []

    def stage(name, *a, **k):
        root = tmp_path / "runtime-tests" / name
        (root / "game").mkdir(parents=True)
        (root / "evidence").mkdir()
        return root

    def start(root, pad=None, **kwargs):
        events.append(("start", kwargs.get("hz")))
        return SimpleNamespace(poll=lambda: None)

    def fake_stop(root, proc):
        events.append(("stop", root.name))
        (root / "evidence/exit.json").write_text('{"reason":"stopped"}', encoding="utf-8")

    def fake_route(root, target, stage=None, movie=None, officers=None):
        events.append(("route", state["at"], target, stage))
        state["at"] = "menu@dream" if target == "menu" else target
        return 0

    def fake_ask(root, request, timeout=30):
        if request["action"] == "display":
            if "fps" in request:
                state["fps"] = request["fps"]
            for key in ("all_characters", "long_distance"):
                if key in request and request[key] != state[key]:
                    assert state["at"] not in tools.run_check.LOADED_SCREENS
                    state[key] = request[key]
            events.append(("display", state["at"], {k: request[k] for k in request if k != "action"}))
            return {"fps": state["fps"], "all_characters": state["all_characters"],
                    "long_distance": state["long_distance"]}
        if request["action"] == "wait-frames":
            events.append(("wait-frames", request["frames"]))
            return {"frames": request["frames"], "from": 10, "to": 10 + request["frames"]}
        raise AssertionError(request)

    def fake_measure(root, on, what="", timeout=600):
        events.append(("measure", on, what))
        return {"ok": True, "exclusive": on}

    monkeypatch.setattr(tools.run_check, "wait_up", lambda root, proc: True)
    monkeypatch.setattr(tools.run_check, "stop", fake_stop)
    monkeypatch.setattr(tools.run_check.harness, "route_position", lambda root: state["at"])
    monkeypatch.setattr(tools.run_check.harness, "route", fake_route)
    monkeypatch.setattr(tools.run_check.harness, "ask", fake_ask)
    monkeypatch.setattr(tools.run_check.harness, "request_measure", fake_measure)

    with tools.run_check.Session(install, dll=dll, hz=240, name="warm", stage=stage, start=start) as s:
        root = s.root
        s.enter("battle", stage=45, fps=240, all_characters=True, long_distance=True)
        s.enter("battle", stage=45, fps=60)
        s.wait_frames(3)
        s.enter("battle", stage=45, all_characters=False, long_distance=False)
        s.enter("battle", stage=135)
        s.enter("battle", stage=135, clean=True)
        with pytest.raises(RuntimeError, match="probe failed"):
            with s.measure("crowd-135"):
                raise RuntimeError("probe failed")
    assert not (root / "game").exists()
    assert events == [
        ("start", 240),
        ("display", "boot", {}),
        ("display", "boot", {"fps": 240, "all_characters": True, "long_distance": True}),
        ("route", "boot", "battle", 45),
        ("display", "battle", {"fps": 60}),
        ("wait-frames", 3),
        ("display", "battle", {}),
        ("route", "battle", "menu", None),
        ("display", "menu@dream", {"all_characters": False, "long_distance": False}),
        ("route", "menu@dream", "battle", 45),
        ("route", "battle", "menu", None),
        ("route", "menu@dream", "battle", 135),
        ("route", "battle", "menu", None),
        ("route", "menu@dream", "battle", 135),
        ("measure", True, "crowd-135"),
        ("measure", False, ""),
        ("stop", root.name),
    ]

    state["at"] = "boot"
    with pytest.raises(RuntimeError, match="keep game"):
        with tools.run_check.Session(install, dll=dll, name="err", stage=stage, start=start) as s2:
            err_root = s2.root
            raise RuntimeError("keep game")
    assert (err_root / "game").is_dir()
