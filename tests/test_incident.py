"""Exercise the Windows producer and the release report reader together."""

import os
from pathlib import Path
import subprocess

import pytest

from wozmod.runtime import diagnostics
from wozmod.install import reports


PROGRAM = r"""
#include <windows.h>
#define REPORT_VERSION 1,2,3
static WCHAR *path(WCHAR *out, const WCHAR *file) { return lstrcpyW(out, file); }
#include "incident.h"
#include "private_dump.h"
#include "crash_log.h"
static LONG WINAPI stop(EXCEPTION_POINTERS *e) { (void)e; ExitProcess(3); }
int main(int argc, char **argv) {
    if (argc > 1 && *argv[1] == 'b') {
        HANDLE lock = CreateFileW(L"session.lock", GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_FLAG_DELETE_ON_CLOSE, NULL);
        if (lock == INVALID_HANDLE_VALUE || incident_open(0) || records) return 7;
        return 0;
    }
    incident_open(0);
    crash_watch(NULL, L"runtime.log", L"runtime.crash.log");
    crash_set_filter(stop);
    private_offer();
    if (argc > 1 && *argv[1] == 'd') {
        lstrcpyW(private_dump.destination, L"private.dmp");
        if (!private_prepare()) return 5;
        RaiseException(EXCEPTION_ACCESS_VIOLATION, 0, 0, NULL);
    }
    if (!records) return 2;
    startup_status.group = 4;
    startup_status.operation = 3;
    startup_problem(REASON_PATCH);
    startup_phase(PHASE_RESTORED);
    incident_warning(WARNING_PAD_OPEN);
    EVENT(SETTING_CHANGE, SET_FPS, 120);
    for (int i = 0; i < 300; i++)
        EVENT(CURSOR, 2, i);
    SNAP(STATE, 2, 1, 107, 0, 0, 0, 0, history_count);
    if (argc > 1 && *argv[1] == 'x')
        RaiseException(EXCEPTION_ACCESS_VIOLATION, 0, 0, NULL);
    if (argc > 1 && *argv[1] == 'k')
        TerminateProcess(GetCurrentProcess(), 4);
    incident_close(1);
    return 0;
}
"""


@pytest.mark.linux_only("runs a MinGW program under Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
@pytest.mark.parametrize("blocked", [False, True], ids=["normal", "temporary-export-failure"])
def test_fault_survives_a_kill_and_clean_relaunches(tmp_path, wine_prefix, blocked):
    game = tmp_path / "wozmod"
    game.mkdir()
    (game / "incident.c").write_text(diagnostics.header() + PROGRAM, encoding="ascii")
    root = Path(__file__).resolve().parents[1]
    subprocess.run(["i686-w64-mingw32-gcc", "-O2", "-Wall", "-Werror", "-I", str(root / "runtime"),
                    "incident.c", "-o", "incident.exe"], cwd=game, check=True)
    env = wine_prefix()
    folder = game / "reports"
    history = folder / "history"
    history.mkdir(parents=True)
    for i in range(8):
        (history / f"run-20000101-000000-00{i}.txt").touch()
    (history / "notes.txt").write_text("UNTRUSTED_TEXT", encoding="ascii")
    for mode, code in [("x", 3), ("busy", 0), ("k", 4), ("normal", 0), ("normal", 0)]:
        if blocked and mode == "k":
            folder.rename(game / "backup")
            folder.touch()
        result = subprocess.run(["wine", "incident.exe", mode], cwd=game, env=env, timeout=60, capture_output=True)
        assert result.returncode == code, result.stderr
        if blocked and mode == "k":
            assert (game / "pending-fault.bin").is_file()
            assert "exit unconfirmed" in reports.read(tmp_path, "session")
            folder.unlink()
            (game / "backup").rename(folder)
    assert "Bug report" in (folder / "HOW TO REPORT A BUG.txt").read_text(encoding="ascii")
    crash = (folder / "last-crash.txt").read_text(encoding="ascii")
    assert crash.startswith("Game crashed") and "exception 0xc0000005" in crash
    assert "incident.exe" not in crash and "UNTRUSTED_TEXT" not in crash
    assert "Frame rate set to 120" in crash
    assert "Settings, row 12\n" in crash and "173 transitions omitted" in crash
    assert "overwritten at least 45" in crash and "row=299" in crash
    assert (folder / "last-unconfirmed-exit.txt").read_text(encoding="ascii").startswith("Exit unconfirmed")
    assert (folder / "latest.txt").read_text(encoding="ascii").startswith("Game closed normally")
    assert len(list(history.glob("run-*.txt"))) == 8 and (history / "notes.txt").exists()
    assert crash in [path.read_text(encoding="ascii") for path in history.glob("run-*.txt")]
    assert not (folder / "writing.tmp").exists()
    assert "Settings, row" not in reports.read(tmp_path, "fault", gameplay=False)
    text = reports.read(tmp_path, "fault")
    assert "Frame rate set to 120" in text
    for output in (text, crash):
        assert "A controller could not be opened." in output
        assert "Patch failed: display and interface, checking changes (error 0)" in output
    assert "Frame rate" not in reports.read(tmp_path, "fault", hardware=False)
    assert "173 transitions omitted" in text and "Settings, row 12\n" in text
    assert "exception 0xc0000005" in text and "stage=107" in text
    assert "row=299" in text and "row=12\n" not in text and "incident.exe" not in text
    assert "exit unconfirmed" in reports.read(tmp_path, "unfinished")
    assert "normal exit" in reports.read(tmp_path, "previous")
    assert not (game / "private.dmp").exists()
    assert not (game / "session.lock").exists()
    run = subprocess.run(["wine", "incident.exe", "dump"], cwd=game, env=env, timeout=60, capture_output=True)
    assert run.returncode == 3
    assert (game / "private.dmp").read_bytes()[:4] == b"MDMP"


@pytest.mark.linux_only("runs a MinGW program under Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_failed_commit_restores_overlapping_changes_and_each_pages_original_permissions(tmp_path, wine_prefix):
    source = r"""
#include <windows.h>
#include <stdio.h>
static int mode, protects, flushes;
static BOOL WINAPI protect(void *base, SIZE_T size, DWORD flags, DWORD *old) {
    protects++;
    if ((mode == 1 && protects == 2) || (mode == 3 && protects == 4)) {
        SetLastError(ERROR_ACCESS_DENIED);
        return FALSE;
    }
    return VirtualProtect(base, size, flags, old);
}
static BOOL WINAPI flush(HANDLE process, const void *address, SIZE_T size) {
    flushes++;
    if ((mode == 2 && flushes == 1) || mode == 4) {
        SetLastError(ERROR_WRITE_FAULT);
        return FALSE;
    }
    return FlushInstructionCache(process, address, size);
}
#define VirtualProtect protect
#define FlushInstructionCache flush
#include "patch_group.h"
#undef VirtualProtect
int main(void) {
    SYSTEM_INFO info;
    GetSystemInfo(&info);
    DWORD n = info.dwPageSize, old;
    BYTE *p = VirtualAlloc(NULL, 2*n, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!p) return 10;
    const int expected[] = {PATCH_OK, PATCH_ACCESS, PATCH_FLUSH, PATCH_PROTECTION, PATCH_UNSAFE};
    for (mode = 0; mode < 5; mode++) {
        if (!VirtualProtect(p, 2*n, PAGE_READWRITE, &old)) return 11;
        memset(p, 0, 2*n);
        if (!VirtualProtect(p, n, PAGE_READONLY, &old) ||
            !VirtualProtect(p+n, n, PAGE_EXECUTE_READ, &old)) return 12;
        protects = flushes = 0;
        struct patch_group g = {.executable = 1, .category = 2};
        patch_stage(&g, p+n-2, "abcdef", 6);
        g.category = 3;
        patch_stage(&g, p+n, "WXYZ", 4);
        int result = patch_finish(&g, 1);
        MEMORY_BASIC_INFORMATION a,b;
        VirtualQuery(p, &a, sizeof a);
        VirtualQuery(p+n, &b, sizeof b);
        printf("%d %d %lu %lu\n", mode, result, a.Protect, b.Protect);
        if (result != expected[mode] || a.Protect != PAGE_READONLY || b.Protect != PAGE_EXECUTE_READ ||
            (mode == 1 && (g.category != 2 || flushes))) return 20+mode;
        for (DWORD i=0; i<2*n; i++)
            if (p[i] != (!mode && i >= n-2 && i < n+4 ? "abWXYZ"[i-(n-2)] : 0)) return 30+mode;
    }
    return 0;
}
"""
    (tmp_path / "patch.c").write_text(source, encoding="ascii")
    include = Path(__file__).resolve().parents[1] / "runtime"
    subprocess.run(["i686-w64-mingw32-gcc", "-O2", "-Wall", "-Werror", "-I", str(include),
                    "patch.c", "-o", "patch.exe"], cwd=tmp_path, check=True)
    subprocess.run(["wine", "patch.exe"], cwd=tmp_path, env=wine_prefix(), timeout=60, check=True)
