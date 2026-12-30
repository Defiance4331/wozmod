"""Exercise the Windows producer and the release report reader together."""

import os
from pathlib import Path
import subprocess

import pytest

from wozmod.install import reports


PROGRAM = r"""
#include <windows.h>
#define REPORT_VERSION 1,2,3
static WCHAR *path(WCHAR *out, const WCHAR *file) { return lstrcpyW(out, file); }
#include "incident.h"
#include "private_dump.h"
#include "crash_log.h"
static void line(const char *text, const unsigned *value) { (void)text; (void)value; }
static LONG WINAPI stop(EXCEPTION_POINTERS *e) { (void)e; ExitProcess(3); }
int main(int argc, char **argv) {
    incident_open(0);
    crash_watch(line, L"runtime.log", L"runtime.crash.log");
    crash_set_filter(stop);
    private_offer();
    if (argc > 1 && *argv[1] == 'd') {
        lstrcpyW(private_dump.destination, L"private.dmp");
        if (!private_prepare()) return 5;
        RaiseException(EXCEPTION_ACCESS_VIOLATION, 0, 0, NULL);
    }
    if (!records) return 2;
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
def test_fault_survives_a_kill_and_clean_relaunches(tmp_path, wine_prefix):
    game = tmp_path / "wozmod"
    game.mkdir()
    (game / "incident.c").write_text(PROGRAM, encoding="ascii")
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
    for mode, code in [("x", 3), ("k", 4), ("normal", 0), ("normal", 0)]:
        result = subprocess.run(["wine", "incident.exe", mode], cwd=game, env=env, timeout=60, capture_output=True)
        assert result.returncode == code, result.stderr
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
    assert "Frame rate" not in reports.read(tmp_path, "fault", hardware=False)
    assert "173 transitions omitted" in text and "Settings, row 12\n" in text
    assert "exception 0xc0000005" in text and "stage=107" in text
    assert "row=299" in text and "row=12\n" not in text and "incident.exe" not in text
    assert "exit unconfirmed" in reports.read(tmp_path, "unfinished")
    assert "normal exit" in reports.read(tmp_path, "previous")
    assert not (game / "private.dmp").exists()
    run = subprocess.run(["wine", "incident.exe", "dump"], cwd=game, env=env, timeout=60, capture_output=True)
    assert run.returncode == 3
    assert (game / "private.dmp").read_bytes()[:4] == b"MDMP"
