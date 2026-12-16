"""tools/replay.py: which commits are fixes, how a fix is undone on today's tree, and how a red tier is judged."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.linux_only("tools/replay.py drives tools/verify.py, which locks with fcntl")
if sys.platform == "linux":  # verify imports fcntl, so elsewhere it cannot load
    import replay
    import verify


from synthetic import git_commit as _commit, git_repo, git_run


def _git(repo: Path, *arguments: str) -> str:
    return git_run(repo, *arguments).stdout


def _repository(root: Path) -> Path:
    return git_repo(root, message=None)


def _lines(*lines: str) -> str:
    return "".join(f"{line}\n" for line in lines)


def test_every_commit_ending_reported_in_and_every_revert_is_a_fix(tmp_path):
    # Bug: a fix that names two issues ("Reported in #3 and #4") or a revert commit is left out, so it is never
    # replayed and its gap never shows; or a commit that mentions an issue mid-message is taken for a fix.
    repo = _repository(tmp_path / "repo")
    _commit(repo, "Start", {"a.txt": "a\n"})
    two = _commit(repo, "Fix two\n\nChanges:\n- Both.\n\nReported in #3 and #4", {"a.txt": "b\n"})
    _commit(repo, "Mention\n\nReported in #5 is still open, see below.\n\nChanges:\n- None.", {"b.txt": "c\n"})
    _git(repo, "revert", "--no-edit", two)
    reverted = _git(repo, "rev-parse", "HEAD").strip()
    found = {fix.id: fix.reason for fix in replay.fixes(repo, _git(repo, "rev-parse", "HEAD^{tree}").strip())}
    assert found == {two[:7]: "#3 and #4", reverted[:7]: f"reverts {two[:7]}"}


def test_a_fix_is_put_back_exactly_where_its_lines_still_are(tmp_path):
    # Bug: a hunk whose context changed since the fix is put back at a second place its lines also occur, or with the
    # line it replaced left out; or a fix whose lines were rewritten since is undone anyway.
    repo = _repository(tmp_path / "repo")
    _commit(repo, "Start", {"a.txt": _lines(*"abcdefgh"), "b.txt": _lines(*"mnop", "q", "r")})
    fix = _commit(repo, "Fix\n\nReported in #1", {"a.txt": _lines(*"abcd", "FIX", "e", "f", "G2", "h"),
                                                  "b.txt": _lines(*"mnop", "dup", "q", "r")})
    rewritten = _commit(repo, "Fix b\n\nReported in #2", {"b.txt": _lines(*"mnop", "dup", "q", "r", "X")})
    # since: a's context before FIX and b's around dup change, b gains a second dup, and X is rewritten
    _commit(repo, "Later", {"a.txt": _lines("top", "a", "b", "c2", "d", "FIX", "e", "f", "G2", "h"),
                            "b.txt": _lines("dup", *"mno", "p2", "dup", "q2", "r", "Y")})
    replay.undo(repo, repo, replay.Fix("a", "#1", fix, ("a.txt",)))
    assert (repo / "a.txt").read_text(encoding="utf-8") == _lines("top", "a", "b", "c2", "d", "e", "f", "g", "h")
    for fixed, why in ((fix, "its lines occur 2 times"), (rewritten, "its lines are no longer in the file")):
        with pytest.raises(replay.NotApplied, match=why):
            replay.undo(repo, repo, replay.Fix("b", "#", fixed, ("b.txt",)))


def test_a_fix_that_no_longer_applies_is_reported_so_and_never_tested_half_undone(tmp_path, monkeypatch):
    # Bug: a revert that applies to one file but not the other is tested half done, and the broken tree it leaves
    # goes red, so the fix is reported as caught; or the scratch worktree is left behind.
    repo = _repository(tmp_path / "repo")
    _commit(repo, "Start", {"x.txt": _lines(*"abc"), "y.txt": _lines(*"klm")})
    half = _commit(repo, "Fix both\n\nReported in #7", {"x.txt": _lines("a", "FIX", "b", "c"),
                                                        "y.txt": _lines("k", "FIY", "l", "m")})
    whole = _commit(repo, "Fix x\n\nReported in #8", {"x.txt": _lines("a", "FIX", "b", "c", "WHOLE")})
    _commit(repo, "Later", {"y.txt": _lines("k", "FIY rewritten", "l", "m")})
    tree = _git(repo, "rev-parse", "HEAD^{tree}").strip()
    tested = []

    monkeypatch.setattr(verify, "plan", lambda *args: {})

    def execute(repo, on, selection, replay):
        tested.append(on)
        return {"fast": dict(verdict="fail" if on != tree else "pass", failed=["test_y"] if on != tree else [],
                             passed=["test_y"] if on == tree else [], summary="fake")}

    monkeypatch.setattr(verify, "execute", execute)
    found = {fix.id: replay.replay(repo, tree, fix) for fix in replay.fixes(repo, tree)}
    assert [(e["verdict"], e.get("tier"), e.get("tests")) for e in found.values()] == [
        ("does not apply", None, None), ("caught", "fast", ["test_y"])]
    assert len(tested) == 2 and tested[0] != tree and tested[1] == tree  # the whole fix, then the tree itself
    assert (found[half[:7]]["summary"], found[whole[:7]]["how"]) == (
        "y.txt#1: its lines are no longer in the file", ["x.txt#1 reverted"])
    assert _git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_a_test_already_red_on_the_tree_does_not_count_as_catching_the_fix(tmp_path, monkeypatch):
    repo = _repository(tmp_path / "repo")
    _commit(repo, "Start", {"x.txt": _lines(*"abc")})
    _commit(repo, "Fix x\n\nReported in #8", {"x.txt": _lines("a", "FIX", "b", "c")})
    tree = _git(repo, "rev-parse", "HEAD^{tree}").strip()
    fix = next(iter(replay.fixes(repo, tree)))
    monkeypatch.setattr(verify, "plan", lambda *args: {})

    def execute(repo, on, selection, replay):
        return {"fast": dict(verdict="fail", passed=["unrelated"], failed=["same"], summary="fake")}

    monkeypatch.setattr(verify, "execute", execute)
    assert replay.replay(repo, tree, fix)["verdict"] == "cannot judge"
