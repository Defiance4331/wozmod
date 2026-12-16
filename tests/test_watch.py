"""A preview can choose less work, but it cannot show an obsolete result as current."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from synthetic import git_repo

pytestmark = pytest.mark.linux_only("the interactive verifier runs on the Linux host")
ROOT = Path(__file__).resolve().parents[1]


def test_watch_finds_a_changed_function_without_a_matching_filename(tmp_path):
    repo = git_repo(tmp_path / "repo", {
        "tools/helper.py": "def count(): return 1\n",
        "tests/test_range.py": "from helper import count\ndef test_last(): assert count() == 1\n",
        "tests/test_other.py": "def test_unrelated(): assert False\n",
        "pytest.ini": "[pytest]\npythonpath = tools\n",
    })
    (repo / "tools/helper.py").write_text("def count(): return 0\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST", "WOZMOD_", "GIT_"))}
    run = subprocess.run([sys.executable, ROOT / "tools/watch.py", "--once"], cwd=repo, env=env,
                         capture_output=True, encoding="utf-8")
    assert run.returncode == 1 and "test_last" in run.stdout and "test_unrelated" not in run.stdout
    assert not (repo / "work/verify/passed").exists()


def test_saved_during_a_test_discards_its_result_and_runs_the_latest_bytes(tmp_path):
    repo = git_repo(tmp_path / "repo", {
        "pytest.ini": "[pytest]\npythonpath = tools\n",
        "tools/count.py": "value = 0\n",
        "tests/test_range.py": """from pathlib import Path
import os
from count import value

def test_last():
    if value == 0:
        p = Path('tools/count.py')
        stamp = p.stat().st_mtime_ns
        p.write_text('value = 1\\n', encoding="utf-8")
        os.utime(p, ns=(stamp, stamp))
    assert value == 1
""",
    })
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST", "WOZMOD_", "GIT_"))}
    run = subprocess.run([sys.executable, ROOT / "tools/watch.py", "--once", "tests/test_range.py"],
                         cwd=repo, env=env, capture_output=True, encoding="utf-8", timeout=30)
    assert run.returncode == 0 and "1 passed" in run.stdout and "1 failed" not in run.stdout
    assert "superseded" in run.stdout
