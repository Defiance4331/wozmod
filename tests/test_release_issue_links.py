"""A release's changelog and its commits agree on which issues it fixes: `tools/verify.py release` runs the check on
this tree (nothing before it: during development the version's section is still being written)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("close_released_issues", REPO / "packaging/close_released_issues.py")
closing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(closing)

GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
CHANGELOG = """\
# Changelog

## [Unreleased]

## [2.0.0] - 2026-01-02

### Fixed

- A crash. ([#3](https://github.com/o/r/issues/3), [#4](https://github.com/o/r/issues/4))
- A slowdown, still tracked in #6.
- A tool fix. ([#9](https://github.com/o/r/issues/9))

## [1.0.0] - 2026-01-01

- Older. ([#5](https://github.com/o/r/issues/5))
"""


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, env=GIT_ENV, check=True)


def _commit(repo: Path, message: str) -> None:
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)


@pytest.mark.linux_only("the Windows run has no git on its path; releases are built on the Linux host")
def test_the_release_check_names_each_issue_the_changelog_and_the_commits_disagree_on(tmp_path: Path) -> None:
    # Bug: an issue the changelog links as fixed has no `Reported in` line (it stays open, as #26 and #2 did in
    # 0.3.0), or a `Reported in` line has no changelog link (it closes unannounced); or the previous release is the
    # wrong tag (#5, reported before v1.0.0 and linked by its section, is counted for this release, or the commits of
    # an earlier release hide a missing line), or the older section's links count for this one.
    _git(tmp_path, "init", "-q", "-b", "main")
    _commit(tmp_path, "Fix the first crash\n\nReported in #5")
    _git(tmp_path, "tag", "v1.0.0")
    _commit(tmp_path, "Fix a crash\n\nSee #7.\n\nReported in #3")  # #4 and #6 have no line, #7 only a mention
    _commit(tmp_path, "Fix a hang\n\nReported in #6 and #8")  # #8 is not in the changelog
    _git(tmp_path, "tag", "tools")  # not a version tag
    _git(tmp_path, "tag", "v2.0.0")  # the release's own tag may already exist: never its own previous release

    problems = closing.link_problems("2.0.0", CHANGELOG, cwd=str(tmp_path))
    missing_line = [n for n in (3, 4, 6, 9, 5, 7, 8) if any(p.startswith(f"#{n}: the changelog links") for p in problems)]
    unlinked = [n for n in (3, 4, 6, 9, 5, 7, 8) if any(p.startswith(f"#{n}: a commit") for p in problems)]
    assert (missing_line, unlinked, len(problems)) == ([4, 9], [8], 3)

    _commit(tmp_path, "Fix the rest\n\nReported in #4 and #9")
    _git(tmp_path, "tag", "-f", "v2.0.0")
    assert closing.link_problems("2.0.0", CHANGELOG, cwd=str(tmp_path)) == [p for p in problems if p.startswith("#8")]


@pytest.mark.linux_only("releases are built on the Linux host, whose git the Windows run lacks")
@pytest.mark.skipif(not os.environ.get("WOZMOD_RELEASE"), reason="set WOZMOD_RELEASE (the release's check: during "
                    "development the version's changelog section is unfinished)")
def test_this_release_closes_the_issues_its_changelog_links() -> None:
    """Bug: the release's changelog announces a fixed issue that no commit reports (publishing leaves it open for a
    hand close), or a commit reports one the changelog never names."""
    version = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    assert closing.link_problems(version, changelog, cwd=str(REPO)) == []
