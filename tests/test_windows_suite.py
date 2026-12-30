"""tools/windows_suite.py: which Windows environment a tree gets, and what a run's results say."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.linux_only("tools/windows_suite.py drives Wine from the Linux host and locks with fcntl")
if sys.platform == "linux":
    import windows_suite


def _tree(root: Path) -> Path:
    for name, text in {"uv.lock": "lock", windows_suite.PIN: "{}",
                       "native/Cargo.toml": "cargo", "native/src/lib.rs": "codecs", "native/target/built": "old"}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def test_the_environment_is_rebuilt_exactly_when_what_it_is_built_from_changes(tmp_path, monkeypatch):
    """Bug: the key leaves out a file the environment is built from, so a run tests the old codecs against the new
    Python (the stale 0.3.0 wheel); or it hashes the build output in native/target/, so every build rebuilds it."""
    compiler = {"version": "rustc 1.0"}
    monkeypatch.setattr(windows_suite, "rustc", lambda tree: compiler["version"])
    tree = _tree(tmp_path)
    first = windows_suite.key(tree)
    changes = {"native/src/lib.rs": True, "native/Cargo.toml": True, "uv.lock": True, windows_suite.PIN: True,
               "native/target/built": False, "rustc": True}
    rebuilt = {}
    for name in changes:
        if name == "rustc":
            compiler["version"] = "rustc 2.0"
        else:
            before = (tree / name).read_text(encoding="utf-8")
            (tree / name).write_text(before + " edited", encoding="utf-8")
        rebuilt[name] = windows_suite.key(tree) != first
        if name == "rustc":
            compiler["version"] = "rustc 1.0"
        else:
            (tree / name).write_text(before, encoding="utf-8")
    assert rebuilt == changes


def test_a_run_counts_errors_and_failures_as_broken_and_lists_each_skip_reason(tmp_path):
    """Bug: an error (a fixture or collection that broke) is not counted, so the run reports success."""
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<testsuites><testsuite><testcase classname="t" name="ok"/>'
        '<testcase classname="t" name="bad"><failure message="assert 1 == 2">tb</failure></testcase>'
        '<testcase classname="t" name="setup"><error message="fixture broke">tb</error></testcase>'
        '<testcase classname="t" name="off"><skipped message="Linux only: why">s</skipped></testcase>'
        '</testsuite></testsuites>', encoding="utf-8")
    text, broken = windows_suite.summary(junit)
    assert broken == 2
    assert text.splitlines() == ["1 passed, 1 failure, 1 error, 1 skipped", "FAILURE t::bad: assert 1 == 2",
                                 "ERROR t::setup: fixture broke", "skips:", "     1 Linux only: why"]


def test_a_list_of_release_zips_reaches_windows_python_as_one_path_each(tmp_path):
    """Bug: WOZMOD_RELEASE goes into Wine joined by the host's ":", which Windows Python does not split, so the release
    scan of both zips opens one missing file (the 0.3.0 release run)."""
    zips = [tmp_path / "wozmod-linux.zip", tmp_path / "wozmod-windows.zip"]
    found = windows_suite.path_lists({"WOZMOD_RELEASE": ":".join(map(str, zips)), "WOZMOD_GAME": str(tmp_path)})
    assert list(found) == ["WOZMOD_RELEASE"]
    assert [Path(p.removeprefix("Z:").replace("\\", "/")) for p in found["WOZMOD_RELEASE"].split(";")] == zips


def test_environment_caps_retained_environments_and_clears_pycache_on_rebuild(tmp_path, monkeypatch):
    """Bug: pruning only drops environments older than 7 days and only on a new build, so rapid builds accumulate
    ~2 GiB environments without bound and stale pycache entries never clear."""
    import os
    import time

    envs = tmp_path / "windows-env"
    envs.mkdir()
    now = time.time()

    def make_env(name: str, days_ago: float) -> Path:
        folder = envs / name
        folder.mkdir()
        (folder / "env.json").write_text("{}", encoding="utf-8")
        used = folder / "used"
        used.write_text("", encoding="utf-8")
        ts = now - days_ago * 86400
        os.utime(used, (ts, ts))
        return folder

    make_env("oldest", 5.0)
    make_env("middle", 3.0)
    make_env("recent", 1.0)
    active = make_env("active", 0.5)
    pycache = envs / "pycache/stale"
    pycache.mkdir(parents=True)
    (pycache / "a.pyc").write_bytes(b"x")

    monkeypatch.setattr(windows_suite, "ENVS", envs)
    monkeypatch.setattr(windows_suite, "key", lambda tree: "active")
    assert windows_suite.environment(tmp_path) == active
    remaining = sorted(p.name for p in envs.iterdir() if (p / "env.json").is_file())
    assert remaining == ["active", "recent"]

    monkeypatch.setattr(windows_suite, "key", lambda tree: "brandnew")
    monkeypatch.setattr(windows_suite, "_build", lambda tree, out: (out.mkdir(), (out / "env.json").write_text("{}", encoding="utf-8")))
    built = windows_suite.environment(tmp_path)
    assert built == envs / "brandnew"
    remaining = sorted(p.name for p in envs.iterdir() if (p / "env.json").is_file())
    assert remaining == ["active", "brandnew"]
    assert not (envs / "pycache").exists()


def test_run_puts_wine_temp_in_tmp_and_disables_bytecode_writes(tmp_path, monkeypatch):
    """Bug: Wine pytest writes tmp_path trees into the NVMe run prefix and dumps gigabytes of throwaway .pyc files
    into work/windows-env/pycache instead of using /tmp and skipping bytecode writes."""
    import contextlib
    import subprocess

    env_dir = tmp_path / "env"
    env_dir.mkdir()
    (env_dir / "env.json").write_text('{"rustc": "rustc 1.0"}', encoding="utf-8")
    copy_dir = tmp_path / "runs/abc"
    copy_dir.mkdir(parents=True)
    lock_file = copy_dir.with_suffix(".lock")
    lock_file.write_text("", encoding="utf-8")
    out_dir = tmp_path / "out"
    seen: dict[str, str] = {}

    @contextlib.contextmanager
    def fake_wine(prefix, log):
        yield {}

    def fake_run(cmd, cwd, env, stdout, stderr):
        seen.update(env)
        seen["_cmd"] = cmd
        (out_dir / "junit.xml").write_text('<testsuites><testsuite><testcase classname="t" name="ok"/></testsuite></testsuites>',
                                           encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(windows_suite, "environment", lambda tree: env_dir)
    monkeypatch.setattr(windows_suite, "_copy", lambda runs, pfx: (copy_dir, lock_file.open("r", encoding="utf-8")))
    monkeypatch.setattr(windows_suite, "_wine", fake_wine)
    monkeypatch.setattr(windows_suite.subprocess, "run", fake_run)

    assert windows_suite.run(tmp_path, out_dir, []) == 0
    assert seen.get("PYTHONDONTWRITEBYTECODE") == "1"
    assert "PYTHONPYCACHEPREFIX" not in seen
    assert seen["TEMP"].startswith("Z:\\tmp\\wozmod-win-tmp-")
    assert seen["TMP"] == seen["TEMP"]
    assert "-p" in seen["_cmd"] and "no:hypothesispytest" in seen["_cmd"]
    assert "-n" in seen["_cmd"] and "--dist" in seen["_cmd"] and "loadgroup" in seen["_cmd"]
    assert "-n" not in windows_suite._pytest_args(["tests/test_one.py"])
    assert windows_suite._pytest_args(["-n0"]) == ["-p", "no:hypothesispytest", "-n0"]
    temp_host = Path(seen["TEMP"].removeprefix("Z:").replace("\\", "/"))
    assert not temp_host.exists()
