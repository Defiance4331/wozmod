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


def test_read_script_allows_shared_writers_on_open_logs():
    """Bug: [IO.File]::ReadAllBytes opens with FileShare.Read only and fails with a sharing violation whenever
    OROCHI_Z.exe still holds runtime.log open for writing."""
    from windows_vm import read_script

    script = read_script("C:\\Games\\MOZ\\wozmod\\runtime.log")
    assert "ReadAllBytes" not in script
    assert "[IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete" in script
    assert "finally { $ms.Dispose(); $fs.Dispose() }" in script


def test_machine_start_scales_cpu_cores_and_supports_probe_resolution(tmp_path, monkeypatch):
    """Bugs: CPU_CORES stays capped at 8 on 32-thread hosts, or probe callers cannot pass a smaller resolution while
    keeping 1920x1080 as the release default."""
    import windows_vm

    disk = tmp_path / "storage/win11"
    disk.mkdir(parents=True)
    (disk / "data.img").write_bytes(b"")
    monkeypatch.setattr(windows_vm, "folder", lambda: tmp_path)
    monkeypatch.setattr(windows_vm.os, "process_cpu_count", lambda: 32)
    seen = []
    monkeypatch.setattr(windows_vm.subprocess, "run", lambda cmd, **kw: seen.append(cmd))
    windows_vm.Machine.start({})
    windows_vm.Machine.start({}, width=640, height=480, cpu_cores=6)
    assert "--env=CPU_CORES=16" in seen[0] and "--env=WIDTH=1920" in seen[0] and "--env=VGA=virtio,xres=1920,yres=1080" in seen[0]
    assert "--env=CPU_CORES=6" in seen[1] and "--env=WIDTH=640" in seen[1] and "--env=VGA=virtio,xres=640,yres=480" in seen[1]
