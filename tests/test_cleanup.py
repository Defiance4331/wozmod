"""The manual cleanup (tools/cleanup.py): what it deletes from a hand-built checkout, and what it never does."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.linux_only("tools/cleanup.py is a Linux developer tool that locks with fcntl")
if sys.platform == "linux":  # cleanup imports fcntl, so elsewhere it cannot load
    import cleanup
    import verify

NOW = time.time()


from synthetic import git_repo, git_run


def _git(*args: str, cwd: Path) -> str:
    return git_run(cwd, *args).stdout


def _folder(path: Path, days: float, files: int = 1) -> Path:
    """A folder last changed `days` ago, with a few files."""
    path.mkdir(parents=True)
    for n in range(files):
        (path / f"f{n}").write_bytes(b"x" * 100)
    os.utime(path, (NOW - days * cleanup.DAY,) * 2)
    return path


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """A main checkout with one commit on main, and no process using any of it."""
    monkeypatch.delenv("WOZMOD_HARNESS_CONFIG", raising=False)
    monkeypatch.setattr(cleanup, "pace", lambda path: None)
    monkeypatch.setattr(cleanup, "processes", lambda: [])
    root = git_repo(tmp_path / "repo", {"tracked.txt": "one\n"}, message="first")
    (root / "work/runtime-tests").mkdir(parents=True)
    return root


def _clean(repo: Path, *args: str) -> int:
    return cleanup.main(["--repo", str(repo), "--delete", *args])


@pytest.mark.parametrize("ages, keep_runs, kept", [
    ({"a": 6.9, "b": 7.1, "c": 30}, "0", ["a"]),
    ({"old": 40, "older": 50, "newest": 20, "second": 30}, "2", ["newest", "second"]),
], ids=["day-cut", "keep-newest"])
def test_runs_go_past_keep_days_except_the_newest_keep_runs(repo, ages, keep_runs, kept):
    # Bugs: an off-by-one in the 7-day cut-off (N - 1 or N + 1 days) deletes a 6.9-day run or keeps a 7.1-day one; or
    # the newest-K cut sorts the wrong way (keeps the oldest K) or keeps one too few or too many.
    runs = repo / "work/runtime-tests"
    for name, days in ages.items():
        _folder(runs / name, days)
    assert _clean(repo, "--only", "runs", "--keep-days", "7", "--keep-runs", keep_runs) == 0
    assert sorted(p.name for p in runs.iterdir()) == kept


def test_a_run_a_process_uses_is_kept(repo, monkeypatch):
    # Bug: the live-process check is skipped or matches the wrong path, and a running game's run is deleted.
    runs = repo / "work/runtime-tests"
    live, dead = runs / "live", _folder(runs / "dead", 30)
    _folder(live / "game", 30)
    os.utime(live, (NOW - 30 * cleanup.DAY,) * 2)
    monkeypatch.setattr(cleanup, "processes", lambda: [(4242, [str(live / "game"), "/usr/bin/wine"])])
    assert _clean(repo, "--only", "runs", "--keep-runs", "0") == 0
    assert live.is_dir() and not dead.exists()


def test_protected_paths_are_never_deleted(repo):
    # Bug: a path named in harness.toml or compose.yml, or one that holds or sits inside one, is deleted because
    # only exact matches are checked; or the run template goes with the old runs.
    work = repo / "work"
    old = {name: _folder(work / name, 60) for name in (
        "runtime-tests/_template", "runtime-tests/named-inside", "runtime-tests/holds-input",
        "package/zips", "package/zips-r2", "package/zips-r3", "package/player", "package/player-r2",
        "lettering-cache/older")}
    _folder(work / "lettering-cache/newer", 1)
    _folder(work / "runtime-tests/holds-input/donors", 60)
    (work / "harness.toml").write_text(
        f'[tests]\nWOZMOD_DONORS = "{work}/runtime-tests/holds-input/donors"\n'
        f'WOZMOD_GAME = "{work}/runtime-tests/named-inside"\n'
        f'[more]\nlist = ["{work}/package/player", "{work}/lettering-cache"]\n', encoding="utf-8")
    (work / "winvm").mkdir()
    (work / "winvm/compose.yml").write_text(
        "services:\n  win11:\n    volumes:\n      - ../package/zips-r2/w.zip:/shared/in/w.zip:ro\n", encoding="utf-8")
    assert _clean(repo, "--keep-runs", "0") == 0
    gone = sorted(name for name, path in old.items() if not path.exists())
    assert gone == ["package/zips"]  # zips-r3 is the newest round; player-r2 the newest player round


def test_older_package_rounds_go_by_round_number(repo):
    # Bug: rounds are ordered by name, so r10 sorts before r9 and the newest round is deleted.
    package = repo / "work/package"
    for name in ("player", "player-r9", "player-r10", "player-win", "vm-r5"):
        _folder(package / name, 1)
    assert _clean(repo, "--only", "packages") == 0
    assert sorted(p.name for p in package.iterdir()) == ["player-r10", "player-win", "vm-r5"]


def test_caches_keep_the_newest_renderer_folder(repo):
    # Bug: the oldest renderer folder is kept, or the install test's game copy is left.
    work = repo / "work"
    for path, days in (("lettering-cache/k1", 2), ("lettering-cache/k2", 4), ("install-e2e", 1)):
        _folder(work / path, days)
    assert _clean(repo, "--only", "lettering-cache,install-e2e") == 0
    assert sorted(p.name for p in (work / "lettering-cache").iterdir()) == ["k1"]
    assert not (work / "install-e2e").exists()


def test_delete_removes_folders_overlayfs_left_unreadable(repo):
    # Bug: the delete does not give mode-000 overlay work folders u+rwx first and fails on every new-style run.
    run = _folder(repo / "work/runtime-tests/run", 30)
    locked = run / "overlay-work/prefix/work"
    locked.mkdir(parents=True)
    (locked.parent / "x").write_text("x", encoding="utf-8")
    locked.chmod(0)
    os.utime(run, (NOW - 30 * cleanup.DAY,) * 2)
    assert _clean(repo, "--only", "runs", "--keep-runs", "0") == 0
    assert not run.exists()


def test_a_dry_run_lists_candidates_and_deletes_nothing(repo, capsys):
    # Bug: the default deletes, or a candidate is deleted without being listed.
    run = _folder(repo / "work/runtime-tests/old", 30)
    assert cleanup.main(["--repo", str(repo), "--keep-runs", "0"]) == 0
    assert run.is_dir() and "work/runtime-tests/old" in capsys.readouterr().out


def _linked(repo: Path, name: str) -> Path:
    """A linked checkout of main, beside repo."""
    path = repo.parent / name
    _git("worktree", "add", "-q", "--detach", str(path), "main", cwd=repo)
    return path


REFERENCE = """import hashlib, json, os, pathlib
data = pathlib.Path("data.txt").read_bytes()
bundle = pathlib.Path(os.environ["WOZMOD_LETTERING"]).read_bytes()
print(json.dumps({"text": hashlib.sha256(data).hexdigest(), "art": hashlib.sha256(bundle).hexdigest()}))
"""


def test_only_reference_builds_no_live_tree_keys_are_listed(repo, monkeypatch):
    # Bug: a live linked checkout's reference build is listed for deletion: its key is worked out from its HEAD instead
    # of its files as they are now, or the linked checkouts are left out and only main's keys are kept; or an old build, an
    # environment no tree uses, or what a stopped run left is never listed.
    import hashlib

    for name, text in {"tools/reference.py": REFERENCE, "uv.lock": "lock\n", "data.txt": "main\n"}.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    _git("add", ".", cwd=repo)
    _git("commit", "-q", "-m", "keys", cwd=repo)
    edited = _linked(repo, "edited")
    (edited / "data.txt").write_text("edited\n", encoding="utf-8")  # not committed
    (edited / "data/art").mkdir(parents=True)
    (edited / "data/art/lettering.json").write_text("alternate", encoding="utf-8")
    machine = repo / "work/default.zip"
    machine.write_text("default", encoding="utf-8")
    (repo / "work/harness.toml").write_text(f'[tests]\nWOZMOD_LETTERING = "{machine}"\n', encoding="utf-8")
    monkeypatch.delenv("WOZMOD_LETTERING", raising=False)
    environment = verify.venv_folder(repo, _git("rev-parse", "main^{tree}", cwd=repo).strip())
    (environment / "bin").mkdir(parents=True)
    python = environment / "bin/python"  # without site: the project's own wozmod would shadow the tree's
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" -S "$@"\n', encoding="utf-8")
    python.chmod(0o755)
    builds = repo / "work/verify/builds/text"
    key = lambda text: hashlib.sha256(text.encode("utf-8")).hexdigest()  # noqa: E731
    bundles = builds.parent / "lettering"
    bundles.mkdir(parents=True)
    (bundles / f"{key('alternate')}.zip").write_text("render", encoding="utf-8")
    for name in (key("main\n"), key("edited\n"), key("gone\n"), f"{key('gone')}.partial"):
        folder = _folder(builds / name, 30)
        (folder / "build.json").write_text("{}", encoding="utf-8")
        os.utime(folder, (NOW - 30 * cleanup.DAY,) * 2)
    art = _folder(builds.parent / "art" / key("render"), 30)
    (art / "build.json").write_text("{}", encoding="utf-8")
    os.utime(art, (NOW - 30 * cleanup.DAY,) * 2)
    stale = _folder(repo / "work/verify/venvs/0123456789abcdef", 30)
    found = cleanup.plan(repo, {"verify"}, 7, 10, table=[], now=NOW)
    assert sorted(i.path.relative_to(repo / "work/verify").as_posix() for i in found if not i.kept) == sorted([
        f"builds/text/{key('gone\n')}", f"builds/text/{key('gone')}.partial", stale.relative_to(repo / "work/verify").as_posix()])


def test_what_verify_left_is_kept_while_a_run_holds_the_machine_shared(repo):
    # Bug: cleanup probes the machine lock shared, so it sees only measuring runs, and deletes an export or an
    # environment a build, a test run or the background Windows run (which hold it shared) is using.
    import fcntl

    _folder(repo / "work/verify/trees/0123456789abcdef.4242", 30)
    (repo / "work/.machine.lock").write_bytes(b"")
    with open(repo / "work/.machine.lock", "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        held = cleanup.plan(repo, {"verify"}, 7, 10, table=[], now=NOW)
    free = cleanup.plan(repo, {"verify"}, 7, 10, table=[], now=NOW)
    assert [i.kept for i in held] == ["a run holds work/.machine.lock"] and [i.kept for i in free] == [""]


def test_windows_env_keeps_newest_two_and_respects_active_locks(repo):
    # Bug: windows-env cleanup deletes an active build/run environment, deletes shared dl/cargo-target caches,
    # or leaves excess environments, .partial folders, and stale pycache behind.
    import fcntl

    root = repo / "work/windows-env"
    for name, days in (("env-old", 5), ("env-mid", 3), ("env-new", 1)):
        env = _folder(root / name, days)
        (env / "env.json").write_text("{}", encoding="utf-8")
        used = env / "used"
        used.write_text("", encoding="utf-8")
        os.utime(used, (NOW - days * cleanup.DAY,) * 2)
    _folder(root / "crashed.partial", 2)
    _folder(root / "pycache", 2)
    _folder(root / "dl", 30)
    _folder(root / "cargo-target", 30)

    (root / ".build.lock").write_bytes(b"")
    with open(root / ".build.lock", "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        held = cleanup.plan(repo, {"windows-env"}, 7, 10, table=[], now=NOW)
    assert all(i.kept for i in held)

    assert _clean(repo, "--only", "windows-env") == 0
    assert sorted(p.name for p in root.iterdir() if p.is_dir()) == ["cargo-target", "dl", "env-mid", "env-new"]


def test_scratch_requires_a_named_task_and_explicit_selection(repo):
    work = repo / "work"
    old = _folder(work / "scratch/old", 30)
    kept = [_folder(work / name, 30) for name in (
        "psp-bwe", "install-e2e-research", "scratch/tool", "verify/builds/art/notes")]
    kept.append(_folder(work / "scratch/new", 1))
    (work / "harness.toml").write_text(f'[tests]\nTOOL = "{work}/scratch/tool/bin"\n', encoding="utf-8")
    assert _clean(repo) == 0 and old.exists()
    assert _clean(repo, "--only", "scratch") == 0
    assert not old.exists() and all(folder.exists() for folder in kept)


def test_cleanup_cannot_follow_a_scratch_alias_into_research(repo):
    work = repo / "work"
    research = _folder(work / "personal/project", 30)
    (work / "scratch").symlink_to(research.parent)
    assert _clean(repo, "--only", "scratch") == 0 and research.exists()


def test_no_native_environment_does_not_make_an_old_build_disposable(repo):
    build = _folder(repo / "work/verify/builds/voices" / ("a" * 64), 30)
    (build / "build.json").write_text("{}", encoding="utf-8")
    os.utime(build, (NOW - 30 * cleanup.DAY,) * 2)
    assert _clean(repo, "--only", "verify") == 0 and build.exists()


def test_new_run_or_changed_export_after_planning_survives_cleanup(repo):
    import fcntl

    export = _folder(repo / "work/verify/trees/tmp12345678", 30)
    item, = cleanup.plan(repo, {"verify"}, 7, 10)
    assert not item.kept
    with (repo / "work/.machine.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        cleanup.delete(item, repo)
        assert export.exists()
    os.utime(export)
    cleanup.delete(item, repo)
    assert export.exists()


def test_layered_disk_counts_physical_drives_instead_of_partitions(tmp_path):
    mapper = tmp_path / "dm-1/slaves"
    mapper.mkdir(parents=True)
    for name in ("sda", "sdb"):
        drive = tmp_path / name
        (drive / "slaves").mkdir(parents=True)
        part = drive / (name + "1")
        part.mkdir()
        (part / "partition").touch()
        (mapper / part.name).symlink_to(part)
    assert cleanup.backing_disks(mapper.parent) == {"sda", "sdb"}
