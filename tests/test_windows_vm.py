"""tools/windows_vm.py: what counts as a clean run of the game in the Windows machine."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.linux_only("the Windows machine runs on the Linux machine that builds the releases")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

UP = "started 2026-01-02 03:04:05 UTC\ninstalled: English text, hooks 0x0000008c\n"
END = "process exit 0x00000002\n"


def test_a_run_passes_only_on_the_log_of_a_healthy_english_game():
    """Bug: the game reaches a battle and closes with wozmod off, in Japanese, or crashing on the way out, and the
    release gets its receipt all the same."""
    from windows_vm import log_problems

    logs = {"healthy": UP + END, "off": "wozmod is off: it patched nothing\n" + END, "Japanese": UP.replace("English", "Japanese") + END,
            "crash at the end": UP + "crash: exception 0xc0000005\n" + END, "killed": UP, "none": ""}
    assert [name for name, log in logs.items() if not log_problems(log)] == ["healthy"]
