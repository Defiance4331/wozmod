#!/usr/bin/env python3
"""Undo historical fixes in isolation and compare the same landing checks on both trees.
Use --list to inspect fixes. A replay never grants a landing receipt or starts a release.
"""
from __future__ import annotations

import argparse
import dataclasses
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import verify

TABLE = "tools/replay.toml"
REPORTED = re.compile(r"Reported in (#\d+(?:(?:,| and) #\d+)*)")
REVERTS = re.compile(r"This reverts commit ([0-9a-f]{7,40})")


@dataclasses.dataclass(frozen=True)
class Fix:
    id: str  # the commit's short id, or the named bug's name
    reason: str  # "#20", "reverts 1234abc", or what the named bug was
    commit: str | None = None
    revert: tuple[str, ...] = ()  # path or path#N,M specs; empty: every path outside tests/
    edits: tuple[tuple[str, str, str], ...] = ()  # (path, old, new): a hand port, or a named bug made again
    why: str = ""


class NotApplied(Exception):
    """The fix cannot be undone on today's tree: why."""


def read(path: Path) -> str:
    """A file's text as it is (UTF-8, its line ends kept, any other byte carried through)."""
    return path.read_bytes().decode("utf-8", "surrogateescape")


def write(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8", "surrogateescape"))


# The fixes


def fixes(repo: Path, tree: str) -> list[Fix]:
    """The fixes on main, oldest first, then the named bugs, with tree's tools/replay.toml applied."""
    rows = tomllib.loads(verify.git(repo, "show", f"{tree}:{TABLE}", check=False) or "").get("fix", [])
    found = []
    for record in verify.git(repo, "log", "--reverse", verify.MAIN, "--format=%H%x1f%s%x1f%B%x1e").split("\x1e"):
        if not record.strip():
            continue
        commit, subject, body = record.strip("\n").split("\x1f")
        last = body.strip().splitlines()[-1].strip() if body.strip() else ""
        reverted = REVERTS.search(body)
        if reported := REPORTED.fullmatch(last):
            reason = reported.group(1)
        elif reverted or subject.startswith('Revert "'):
            reason = f"reverts {reverted.group(1)[:7]}" if reverted else subject
        else:
            continue
        row = next((row for row in rows if commit.startswith(row.get("commit", "-"))), {})
        found.append(Fix(commit[:7], reason, commit, tuple(row.get("revert", ())), _edits(row), _why(row)))
    found += [Fix(row["name"], row["reason"], None, (), _edits(row), _why(row)) for row in rows if "name" in row]
    return found


def _edits(row: dict) -> tuple[tuple[str, str, str], ...]:
    return tuple((each["path"], each["old"], each["new"]) for each in row.get("edit", []))


def _why(row: dict) -> str:
    return " ".join(row.get("why", "").split())


@dataclasses.dataclass
class FileDiff:
    path: str
    head: list[str]  # the lines before its first hunk
    hunks: list[list[str]]  # each from its @@ line on
    binary: bool = False

    @property
    def created(self) -> bool:
        return any(line.startswith("new file mode") for line in self.head)


def parse(text: str) -> list[FileDiff]:
    """A git diff, file by file and hunk by hunk."""
    files: list[FileDiff] = []
    for line in text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            files.append(FileDiff(line.rstrip("\n").split(" b/", 1)[1], [line], []))
        elif line.startswith("@@"):
            files[-1].hunks.append([line])
        elif files[-1].hunks:
            files[-1].hunks[-1].append(line)
        else:
            files[-1].head.append(line)
            files[-1].binary |= line.startswith(("GIT binary patch", "Binary files"))
    return files


def chosen(files: list[FileDiff], specs: tuple[str, ...]) -> list[FileDiff]:
    """The parts of a fix's diff that specs name (path, or path#N,M for those hunks); all but tests/ when none."""
    if not specs:
        return [each for each in files if not each.path.startswith("tests/")]
    wanted: dict[str, set[int] | None] = {}
    for spec in specs:
        path, _, numbers = spec.partition("#")
        wanted[path] = {int(n) for n in numbers.split(",")} if numbers else None
    missing = set(wanted) - {each.path for each in files}
    if missing:
        raise NotApplied(f"tools/replay.toml names paths the commit does not change: {', '.join(sorted(missing))}")
    picked = []
    for each in files:
        if each.path in wanted:
            numbers = wanted[each.path]
            hunks = [h for n, h in enumerate(each.hunks, 1) if numbers is None or n in numbers]
            picked.append(dataclasses.replace(each, hunks=hunks))
    return picked


def commit_diff(repo: Path, commit: str) -> list[FileDiff]:
    run = subprocess.run(["git", "diff", "--no-color", "--no-ext-diff", "--full-index", "--binary", f"{commit}^",
                          commit], cwd=repo, capture_output=True, encoding="utf-8", errors="surrogateescape",
                         check=True)
    return parse(run.stdout)


def kept_tests(repo: Path, fix: Fix) -> list[str]:
    """The tests the fix's commit changed, which the replay keeps as the tree has them."""
    return [each.path for each in commit_diff(repo, fix.commit) if each.path.startswith("tests/")] if fix.commit else []


# Undoing a fix


def _apply(folder: Path, patch: str, check: bool) -> bool:
    return subprocess.run(["git", "apply", "-R", *(["--check"] if check else [])], cwd=folder, input=patch,
                          encoding="utf-8", errors="surrogateescape", capture_output=True).returncode == 0


def _place(lines: list[str], before: list[str], new: list[str], after: list[str], old: list[str]) -> list[str]:
    """lines with the one run of new (the lines a fix wrote) put back to old, found with as much of the context the
    hunk shows around it as still matches; NotApplied when no such run is found exactly once."""
    sides = sorted(((b, a) for b in range(len(before) + 1) for a in range(len(after) + 1)), key=lambda p: -sum(p))
    for b, a in sides:
        if not new and not b + a:
            break  # a deletion to undo needs a place: some context
        needle = before[len(before) - b:] + new + after[:a]
        hits = [i for i in range(len(lines) - len(needle) + 1) if lines[i:i + len(needle)] == needle]
        if len(hits) == 1:
            at = hits[0] + b
            return lines[:at] + old + lines[at + len(new):]
    if not new:
        raise NotApplied("its context is no longer in the file")
    count = sum(lines[i:i + len(new)] == new for i in range(len(lines) - len(new) + 1))
    raise NotApplied(f"its lines occur {count} times, with too little of its context left to tell which" if count else
                     "its lines are no longer in the file")


def port(text: str, hunk: list[str]) -> str:
    """text with one hunk of a fix undone, block by block (a run of removed and added lines between context)."""
    segments: list[list] = []  # [" ", context lines] or ["-", old, new]
    for line in hunk[1:]:
        tag, rest = line[:1], line[1:].rstrip("\n")
        if tag == "\\":
            continue
        if tag == " ":
            if segments and segments[-1][0] == " ":
                segments[-1][1].append(rest)
            else:
                segments.append([" ", [rest]])
        else:
            if not segments or segments[-1][0] != "-":
                segments.append(["-", [], []])
            segments[-1][1 if tag == "-" else 2].append(rest)
    lines = text.split("\n")
    for k, segment in enumerate(segments):
        if segment[0] == "-":
            before = segments[k - 1][1] if k and segments[k - 1][0] == " " else []
            after = segments[k + 1][1] if k + 1 < len(segments) and segments[k + 1][0] == " " else []
            lines = _place(lines, before, segment[2], after, segment[1])
    return "\n".join(lines)


def undo(folder: Path, repo: Path, fix: Fix) -> list[str]:
    """Undo fix in the checkout folder: how each part went ("path#N reverted", "path#N ported", "path edited").
    NotApplied names the first part that cannot be undone; the caller restores the tree then."""
    done = []
    for path, old, new in fix.edits:
        file = folder / path
        text = read(file) if file.is_file() else ""
        if text.count(old) != 1:
            raise NotApplied(f"{path}: the text to change occurs {text.count(old)} times")
        write(file, text.replace(old, new))
        done.append(f"{path} edited")
    if not fix.commit:
        return done
    for each in chosen(commit_diff(repo, fix.commit), fix.revert):
        parts = [each.hunks[i:i + 1] for i in range(len(each.hunks))] if not each.binary and each.hunks else [[]]
        for number, hunks in enumerate(parts, 1):
            patch = "".join(each.head + [line for hunk in hunks for line in hunk])
            name = f"{each.path}#{number}" if hunks else each.path
            if _apply(folder, patch, check=True):
                _apply(folder, patch, check=False)
                done.append(f"{name} reverted")
                continue
            file = folder / each.path
            if each.binary or not hunks or each.created or not file.is_file():
                raise NotApplied(f"{name}: the file changed since the fix")
            try:
                ported = port(read(file), hunks[0])
            except NotApplied as error:
                raise NotApplied(f"{name}: {error}") from None
            write(file, ported)
            done.append(f"{name} ported")
    return done


# The scratch tree


def restore(folder: Path, tree: str) -> None:
    """Put the checkout folder back to tree, whatever was changed or added in it."""
    verify.git(folder, "read-tree", "--reset", "-u", tree)
    verify.git(folder, "checkout-index", "-a", "-f")
    verify.git(folder, "clean", "-fdq")
    if verify.tree_id(folder) != tree:
        raise SystemExit(f"replay: {folder} did not go back to tree {tree[:12]}")


def drop(repo: Path, folder: Path) -> None:
    if (folder / ".git").exists():
        verify.git(repo, "worktree", "remove", "--force", str(folder), check=False)
    shutil.rmtree(folder, ignore_errors=True)


def scratch(repo: Path, tree: str, base: str, folder: Path) -> None:
    """An isolated checkout for undoing the selected fix."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    verify.git(repo, "worktree", "add", "--detach", "--no-checkout", str(folder), base)
    restore(folder, tree)


def judged(red: list[str], red_on_tree: bool, on_tree: list[str]) -> tuple[str, list[str]]:
    """A red tier's verdict: caught by the tests red only with the fix undone; one red on the tree as well (or a red
    with no test named, when the tree is red too) cannot judge it."""
    only = [name for name in red if name not in set(on_tree)]
    if only or (not red and not red_on_tree):
        return "caught", only
    return "cannot judge", red


def replay(repo: Path, tree: str, fix: Fix) -> dict:
    entry = {"kept": kept_tests(repo, fix), "why": fix.why}
    root = verify.work(repo) / "replay"
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        folder = Path(temp) / "undo"
        try:
            scratch(repo, tree, "HEAD", folder)
            entry["how"] = undo(folder, repo, fix)
            undone = verify.tree_id(folder)
        except NotApplied as error:
            return entry | {"verdict": "does not apply", "summary": str(error)}
        finally:
            drop(repo, folder)
    if undone == tree:
        return entry | {"verdict": "does not apply", "summary": "undoing it changes nothing"}
    selection = verify.plan(repo, tree, undone)
    results = verify.execute(repo, undone, selection, replay=True)
    baseline = None
    unjudged = []
    for phase, result in results.items():
        if result["verdict"] == "pass":
            continue
        if baseline is None:
            baseline = verify.execute(repo, tree, selection, replay=True)
        control = baseline[phase]
        verdict, tests = judged(result["failed"], control["verdict"] != "pass", control["failed"])
        if verdict == "caught":
            return entry | dict(verdict=verdict, tests=tests, tier=phase, summary=result["summary"], unjudged=unjudged)
        unjudged.append(result["summary"])
    return entry | dict(verdict="cannot judge" if unjudged else "gap", tests=[], tier=next(reversed(results)),
                        summary=", ".join(unjudged), unjudged=unjudged)


def table(fixes_: list[Fix], found: dict[str, dict]) -> str:
    lines = ["| fix | issue or reason | reverted | first red tier | red tests |", "|---|---|---|---|---|"]
    for fix in fixes_:
        entry = found.get(fix.id)
        if not entry:
            lines.append(f"| {fix.id} | {fix.reason} | | not replayed | |")
            continue
        how = ", ".join(entry.get("how", [])) or "nothing"
        kept = f"; tests kept: {', '.join(entry['kept'])}" if entry.get("kept") else ""
        if entry["verdict"] == "does not apply":
            tier, tests = "does not apply", entry["summary"]
        elif entry["verdict"] == "gap":
            tier, tests = f"none (gap; ran up to {entry['tier']})", "none"
            if entry.get("unjudged"):
                tests += "; cannot judge: " + "; ".join(entry["unjudged"])
        else:
            tier = entry["tier"] + (" (cannot judge)" if entry["verdict"] == "cannot judge" else "")
            tests = ", ".join(entry["tests"]) or entry["summary"]
        lines.append(f"| {fix.id} | {fix.reason} | {how}{kept} | {tier} | {tests} |")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    repo = Path(verify.git(Path.cwd(), "rev-parse", "--show-toplevel"))
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("fixes", nargs="*", help="the fixes to replay (their ids); default: all")
    parser.add_argument("--list", action="store_true", help="list the fixes and what each reverts; run nothing")
    options = parser.parse_args(argv)
    tree = verify.tree_id(repo)
    every = fixes(repo, tree)
    wanted = [fix for fix in every if not options.fixes or fix.id in options.fixes]
    if unknown := set(options.fixes) - {fix.id for fix in every}:
        parser.error(f"no such fix: {', '.join(sorted(unknown))}")
    print(f"tree {tree}: {len(wanted)} fixes")
    if options.list:
        for fix in wanted:
            parts = [f"{path} edited" for path, _, _ in fix.edits]
            parts += [each.path for each in chosen(commit_diff(repo, fix.commit), fix.revert)] if fix.commit else []
            print(f"  {fix.id} ({fix.reason}): {', '.join(parts)}{'; ' + fix.why if fix.why else ''}")
        return 0
    print(table(wanted, {fix.id: replay(repo, tree, fix) for fix in wanted}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
