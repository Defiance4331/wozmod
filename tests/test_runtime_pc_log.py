"""What runtime.log says of the player's PC (runtime/pc_log.h)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PROGRAM = r"""
#include <windows.h>
#include <stdio.h>
static void note_value(const char *s, unsigned value) { value ? printf("%s 0x%08X\n", s, value) : puts(s); }
#include "pc_log.h"
static long __stdcall identify(void *d3d, unsigned adapter, unsigned flags, char *id)
{
    static const unsigned tail[] = {0x000F17CE, 0x0020000F, 0x10DE, 0x2206};
    if (adapter != 1)
        return 0x8876086C;
    memset(id, 'x', 512 + 512 + 32);
    lstrcpyA(id + 512, "NVIDIA GeForce RTX 3080");
    memcpy(id + 512 + 512 + 32, tail, sizeof tail);
    memset(id + 512 + 512 + 32 + sizeof tail, 0, 32);
    return 0;
}
int main(int argc, char **argv)
{
    static void *calls[17] = {[5] = identify};
    void **d3d = calls;
    note_system();
    note_card(&d3d, argc, 144), note_card(&d3d, argc, 60);
    return 0;
}
"""


@pytest.mark.linux_only("runs the log's lines through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_the_log_names_the_pc_once(tmp_path: Path, wine_prefix) -> None:
    """Bugs: the driver's version in the order it lies in memory; the card's fields read at the wrong offsets; the lines
    written again for each device; a card that does not answer left out, or described by what lies on the stack."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    (tmp_path / "pc.c").write_text(PROGRAM, encoding="utf-8")
    runtime = Path(__file__).resolve().parents[1] / "runtime"
    subprocess.run(["i686-w64-mingw32-gcc", "-std=c11", "-O2", "-Wall", "-Werror", "-Wno-unused-function", "-I",
                    str(runtime), "pc.c", "-o", "pc.exe"], cwd=tmp_path, check=True)
    env = wine_prefix()

    def lines(*args: str) -> list[str]:
        return subprocess.run(["wine", "pc.exe", *args], cwd=tmp_path, env=env, check=True, capture_output=True,
                              encoding="utf-8", timeout=120).stdout.splitlines()

    windows, processor, *card = lines()
    assert re.fullmatch(r"system: Windows \d+\.\d+\.\d{4,}, Wine \S+", windows)
    assert re.fullmatch(r"system: \S.*\S, [1-9]\d* logical processors", processor)
    assert card == ["graphics card: NVIDIA GeForce RTX 3080 (10DE:2206), driver 32.15.15.6094", "monitor: 144 Hz"]
    assert lines("other")[2:] == ["graphics card: unknown, 0x8876086C", "monitor: 144 Hz"]
