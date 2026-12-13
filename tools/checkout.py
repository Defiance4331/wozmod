"""The main checkout, from it or any linked worktree. Imports nothing POSIX-only: tests/conftest.py uses it on Windows."""

from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


EXPORTS = ("work", "verify", "trees")  # where tools/verify.py exports a tree to run it: MAIN/work/verify/trees/NAME


def main_checkout() -> Path:
    """The main checkout; a linked worktree's .git file names its folder in the main checkout's .git/worktrees/, and
    an export of a tree (no .git) names it via WOZMOD_MAIN_CHECKOUT for WOZMOD_EXPORT_ROOT or lives in
    MAIN/work/verify/trees/."""
    git = REPO / ".git"
    if git.is_file():
        return Path(git.read_text(encoding="utf-8").removeprefix("gitdir:").strip()).parents[2]
    if not git.exists():
        export_root = os.environ.get("WOZMOD_EXPORT_ROOT")
        main = os.environ.get("WOZMOD_MAIN_CHECKOUT")
        if export_root and main and REPO == Path(export_root).resolve():
            return Path(main)
        if REPO.parent.parts[-3:] == EXPORTS:
            return REPO.parents[3]
    return REPO


def work() -> Path:
    """The developer tools' work/: the main checkout's, from it or any linked worktree, so runs, game slots and caches
    are shared. Made if missing, as in a fresh clone, so no caller has to."""
    folder = main_checkout() / "work"
    folder.mkdir(exist_ok=True)
    return folder


def config() -> Path:
    """The machine's harness.toml: the file WOZMOD_HARNESS_CONFIG names, else work()/harness.toml."""
    return Path(os.environ.get("WOZMOD_HARNESS_CONFIG", work() / "harness.toml"))


def inputs() -> dict[str, str]:
    """The machine's input paths: the [tests] table of config(), with its [tests-windows] table over it under Windows
    (a decryption program there is a Windows build of it), under any WOZMOD_ variable the environment sets."""
    found = config()
    tables = tomllib.loads(found.read_text(encoding="utf-8")) if found.is_file() else {}
    table = tables.get("tests", {}) | (tables.get("tests-windows", {}) if sys.platform == "win32" else {})
    return {name: os.environ.get(name, str(value)) for name, value in table.items()}
