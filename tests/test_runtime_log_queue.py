"""The queue that takes a test build's many log lines off the game's threads (runtime/log_queue.h)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RUNTIME = Path(__file__).resolve().parents[1] / "runtime"

BUSY_DISK = r"""#include <windows.h>
#include <stdio.h>
static HANDLE disk;
static BOOL busy_write(HANDLE file, const void *from, DWORD length, DWORD *written, OVERLAPPED *at)
{
    (void)file, (void)at;
    WaitForSingleObject(disk, INFINITE);
    *written = fwrite(from, 1, length, stdout);
    return TRUE;
}
#define WriteFile busy_write
#include "log_queue.h"
enum { THREADS = 3, LINES = 2000, TOO_MANY = 6000 };
static void add(int who, int k)
{
    char line[80];
    log_queue_add(0, line, sprintf(line, "%d %05d%*s|\n", who, k, who * 9, ""));
}
static DWORD WINAPI adder(void *who)
{
    for (int k = 0; k < LINES; k++) {
        add((int)who, k);
        if (k % 100 == 99)
            Sleep(10);
    }
    return 0;
}
int main(void)
{
    HANDLE all[THREADS];
    disk = CreateEventA(0, TRUE, FALSE, 0);
    for (int i = 0; i < THREADS; i++)
        all[i] = CreateThread(0, 0, adder, (void *)(i + 1), 0, 0);
    if (WaitForMultipleObjects(THREADS, all, TRUE, 10000) == WAIT_TIMEOUT)
        ExitProcess(2);
    for (int k = 0; k < TOO_MANY; k++)
        add(4, k);
    SetEvent(disk);
    Sleep(10 * LOG_QUEUE_MS);
    return 0;
}
"""


@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_busy_disk_holds_up_no_thread_that_logs(tmp_path: Path, wine_prefix) -> None:
    """Bugs: the adding thread writes the file itself, or the lock it takes is held while the disk is waited for, so a frame
    waits with it; a change of halves drops, doubles or reorders lines; a full queue tears a line or hides the loss."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    (tmp_path / "queue.c").write_text(BUSY_DISK, encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=gnu11", "-O2", "-Wall", "-Wno-parentheses", "-Werror", "-I", str(RUNTIME),
                    str(tmp_path / "queue.c"), "-o", str(tmp_path / "queue.exe")], check=True)
    run = subprocess.run(["wine", str(tmp_path / "queue.exe")], env=wine_prefix(), capture_output=True, text=True,
                         encoding="utf-8", timeout=60)
    assert run.returncode == 0, "a thread that logs waited for the disk"
    lines = [line for line in run.stdout.splitlines() if line]
    order = {who: [int(m[1]) for line in lines if (m := re.fullmatch(rf"{who} (\d+) {{{who * 9}}}\|", line))] for who in (1, 2, 3, 4)}
    kept = order.pop(4)
    assert order == {who: list(range(2000)) for who in (1, 2, 3)}, len(lines)
    assert (kept, lines[-1]) == (list(range(len(kept))), f"log lines lost: {6000 - len(kept)}") and len(kept) < 6000
