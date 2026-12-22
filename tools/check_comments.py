#!/usr/bin/env python3
"""Refuse the staged comments that AGENTS.md (Comments) does not keep. The pre-commit hook runs it.

It reads what is staged and judges only comments on lines the commit adds or changes, so older ones stay until their
code changes. Adjacent comment lines count as one comment: one address or link in it covers all of it. It cannot tell
whether an address or link proves the claim beside it, or whether a docstring states a contract. That is for review.
"""

from __future__ import annotations

import io
import re
import subprocess
import sys
import tokenize
from pathlib import PurePath
from typing import NamedTuple

C_LIKE = {".c", ".h", ".comp", ".cu", ".java", ".rs"}
PROOF = re.compile(r"https?://\S+|\b0x[0-9A-Fa-f]{5,8}\b|\bSPDX-License-Identifier\b|\bCopyright\b")
PYTHON_DIRECTIVE = re.compile(r"#\s*(noqa: [A-Z]+\d+|fmt: (on|off|skip)\b|type: ignore\[|pragma: )")
RUST_DOC = re.compile(r"///(?!/)|//!|/\*[*!]\s")
BLOCK_DOC = re.compile(r"/\*\*\s")
STRING_OR_COMMENT = re.compile(
    r"""\b[bc]?r(?P<hashes>\#*)".*?"(?P=hashes)
      | "(?:\\.|[^"\\])*"
      | '(?:\\.[^'\n]*|[^'\\\n])'
      | (?P<comment>//[^\n]*|/\*.*?\*/)""", re.DOTALL | re.VERBOSE)
HUNK = re.compile(r"^--- .*\n\+\+\+ b/(?P<name>[^\t\n]*)|^@@ -\S+ \+(?P<start>\d+)(?:,(?P<count>\d+))? @@", re.MULTILINE)


class Comment(NamedTuple):
    first: int
    last: int
    text: str
    alone: bool


def _python_comments(source: str) -> list[Comment]:
    return [Comment(token.start[0], token.start[0], token.string, not token.line[:token.start[1]].strip())
            for token in tokenize.generate_tokens(io.StringIO(source).readline)
            if token.type == tokenize.COMMENT
            and not PYTHON_DIRECTIVE.match(token.string)
            and not (token.start == (1, 0) and token.string.startswith("#!"))]


def _c_comments(source: str, suffix: str) -> list[Comment]:
    comments = []
    for match in STRING_OR_COMMENT.finditer(source):
        text = match["comment"]
        if text is None:
            continue
        before = source[source.rfind("\n", 0, match.start()) + 1:match.start()]
        at_file_scope = before == "" or suffix == ".java"
        if RUST_DOC.match(text) if suffix == ".rs" else BLOCK_DOC.match(text) and at_file_scope:
            continue
        first = source.count("\n", 0, match.start()) + 1
        comments.append(Comment(first, first + text.count("\n"), text, not before.strip()))
    return comments


def _joined(comments: list[Comment]) -> list[Comment]:
    joined: list[Comment] = []
    for comment in comments:
        if joined and comment.alone and comment.first == joined[-1].last + 1:
            above = joined.pop()
            comment = Comment(above.first, comment.last, f"{above.text}\n{comment.text}", above.alone)
        joined.append(comment)
    return joined


def refused(name: str, source: str, changed: set[int]) -> list[Comment]:
    """The comments of the file called name that touch a changed line (counted from 1) and that no rule keeps."""
    suffix = PurePath(name).suffix
    if suffix == ".py":
        comments = _python_comments(source)
    elif suffix in C_LIKE:
        comments = _c_comments(source, suffix)
    else:
        return []
    return [comment for comment in _joined(comments)
            if not PROOF.search(comment.text) and not changed.isdisjoint(range(comment.first, comment.last + 1))]


def _git(*arguments: str) -> str:
    return subprocess.run(["git", "-c", "core.quotePath=false", *arguments], check=True, capture_output=True,
                          encoding="utf-8", errors="replace").stdout


def _staged_lines() -> dict[str, set[int]]:
    diff = _git("diff", "--cached", "--unified=0", "--find-renames", "--diff-filter=ACMR", "--no-color", "--no-ext-diff",
                "--src-prefix=a/", "--dst-prefix=b/")
    changed: dict[str, set[int]] = {}
    name = ""
    for match in HUNK.finditer(diff):
        if match["name"] is not None:
            name = match["name"]
        else:
            start = int(match["start"])
            changed.setdefault(name, set()).update(range(start, start + int(match["count"] or 1)))
    return changed


def main() -> int:
    found = [f"{name}:{comment.first}: {comment.text.splitlines()[0]}"
             for name, changed in _staged_lines().items() if PurePath(name).suffix in C_LIKE | {".py"}
             for comment in refused(name, _git("show", f":{name}"), changed)]
    if not found:
        return 0
    print(*found, sep="\n", file=sys.stderr)
    print("Comments refused. Make the code say it, or keep it as AGENTS.md (Comments) allows: a docstring for an "
          "interface's contract, an https link or a game address for an outside constraint.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
