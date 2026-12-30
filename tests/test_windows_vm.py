"""tools/windows_vm.py: what counts as a clean run of the game in the Windows machine."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.linux_only("the Windows machine runs on the Linux machine that builds the releases")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

def test_only_a_fresh_english_run_with_active_patches_and_no_fault_can_pass():
    from wozmod.runtime import diagnostics

    report = "Game closed normally\nwozmod started\nStarted 2026-01-02 03:04:05.000 UTC\n"

    def check(phase=5, japanese=0, fault=False, closed=True, text=report, warnings=0):
        data = bytearray(diagnostics.SIZE)

        def put(slot, kind, *values):
            diagnostics.ROW.pack_into(data, slot * 64, slot + 1, 0, kind, *values, *[0] * (12 - len(values)), slot + 1)

        put(0, 1, diagnostics.MAGIC, 0, 4, 0, 0, 2026, 1, 2, 3, 4, 5)
        put(3, 4, japanese, 0, 0, 0, 0, 1)
        put(14, 31, phase)
        put(400, 32, warnings)
        if closed:
            put(9, 10, 2)
        if fault:
            put(8, 9, 1)
        return diagnostics.release_problems(data, text)

    cases = {"healthy": check(), "raw": check(warnings=1), "unknown": check(warnings=1 << 31), "failed": check(phase=4), "Japanese": check(japanese=1),
             "crash": check(fault=True), "forced exit": check(closed=False), "old": check(text=report.replace("2026", "2025"))}
    assert [name for name, problems in cases.items() if not problems] == ["healthy"]


def test_read_script_allows_shared_writers_on_open_logs():
    """Bug: [IO.File]::ReadAllBytes opens with FileShare.Read only and fails with a sharing violation whenever
    OROCHI_Z.exe still holds session.bin open for writing."""
    from windows_vm import read_script

    script = read_script("C:\\Games\\MOZ\\wozmod\\session.bin")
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
