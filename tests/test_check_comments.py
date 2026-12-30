"""The pre-commit comment check refuses what AGENTS.md (Comments) does not keep."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import check_comments
import pytest

CHECK = Path(check_comments.__file__)
CASES = [
    ("a.py", "x = 1  # one\n", [1]),
    ("a.py", "# why\n# more\nx = 1\n", [1]),
    ("a.py", "x = '# text'\ny = f'{x}# text'\n", []),
    ("a.py", '"""Doc."""\n', []),
    ("a.py", "#!/usr/bin/env python3\n", []),
    ("a.py", "x = 1\n#!not a shebang\n", [2]),
    ("a.py", "import x  # noqa: E402  the wheels\n", []),
    ("a.py", "import x  # noqa\n", [1]),
    ("a.py", "# fmt: off\n# why\nx = 1\n", [2]),
    ("a.py", "# /// script\n# dependencies = []\n# ///\n# why\nx = 1\n", [4]),
    ("a.py", "# The stock limit is 36\n# slots (0x44C210).\nx = 1\n", []),
    ("a.py", "# The limit (0x44C210).\nx = 1\n# why\n", [3]),
    ("a.py", "x = 1  # 0x44C210\ny = 2  # two\n", [2]),
    ("a.py", "x = 1  # mask 0xFF\n", [1]),
    ("a.c", "int a; // one\n", [1]),
    ("a.c", "int a;\n/* two\n   lines */\n", [2]),
    ("a.c", "/** Returns 0 when full. */\nint a(void);\n", []),
    ("a.c", "void f(void)\n{\n    /** step */\n}\n", [3]),
    ("a.c", "/********/\n", [1]),
    ("a.c", 'char *s = "/* \\" // */";\n', []),
    ("a.c", "char q = '\"'; // a \" mark\n", [1]),
    ("a.c", "/* https://learn.microsoft.com/x */\n", []),
    ("a.h", "// one\n", [1]),
    ("a.comp", "// one\n", [1]),
    ("a.cu", "// one\n", [1]),
    ("A.java", "class A {\n    /** Doc. */\n    int a; // one\n}\n", [3]),
    ("a.rs", "//! Module.\n/// Item.\nfn a<'a>(b: &'a str) {} // one\n", [3]),
    ("a.rs", "//// banner\n", [1]),
    ("a.rs", 'let a = r#"" // "#;\n', []),
    ("a.toml", "# why\n", []),
]


def test_only_the_kept_kinds_of_comment_pass() -> None:
    """Bugs: a comment marker inside a string is refused, a quote hides the comment after it, a directive or an address
    excuses its neighbours, or a kept kind is refused."""
    wrong = []
    for name, source, expected in CASES:
        lines = [comment.first for comment in check_comments.refused(name, source)]
        if lines != expected:
            wrong.append((name, source, lines))
    assert wrong == []


@pytest.mark.linux_only("the Windows run has no git on its path; the pre-commit hook runs on the contributor's host")
def test_a_commit_answers_only_for_the_comments_it_stages(tmp_path) -> None:
    """Bugs: the working file is read instead of the index, or a comment that lost its proof passes because its own
    line did not change."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}

    def git(*arguments: str) -> None:
        subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *arguments],
                       cwd=tmp_path, env=env, check=True, capture_output=True)

    def check() -> tuple[int, list[str]]:
        run = subprocess.run([sys.executable, str(CHECK)], cwd=tmp_path, env=env, capture_output=True, encoding="utf-8")
        return run.returncode, [line for line in run.stderr.splitlines() if line.startswith("a.py:")]

    path = tmp_path / "a.py"
    git("init", "-q")
    path.write_text("# the limit is 36\n# 0x44C210\nx = 1\n", encoding="utf-8")
    git("add", "a.py")
    git("commit", "-q", "--no-verify", "-m", "proven")

    path.write_text("# the limit is 36\n# 0x44C210\nx = 2\n", encoding="utf-8")
    git("add", "a.py")
    path.write_text("# unstaged\n", encoding="utf-8")
    assert check() == (0, [])

    path.write_text("# the limit is 36\nx = 2\n", encoding="utf-8")
    git("add", "a.py")
    path.write_text("", encoding="utf-8")
    assert check() == (1, ["a.py:1: # the limit is 36"])
