"""The runtime keeps an interrupted run's log (runtime/crash_log.h) before the next launch overwrites runtime.log, and logs
the session's least free address space (runtime/free_space.h)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RUNTIME = Path(__file__).resolve().parents[1] / "runtime"

RUN = b"started 2026-10-22 08:59:59 UTC\r\n" + b"installed: English text, hooks 0x00000067\r\n" * 4
CLEAN, CRASHED = RUN + b"process exit 0x00000002\r\n", RUN


@pytest.fixture(scope="module")
def wine(wine_prefix) -> dict[str, str]:
    """The environment for the worker's warmed Wine prefix."""
    return wine_prefix()


@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_an_exit_line_before_the_end_cannot_hide_an_interruption(tmp_path: Path, wine: dict[str, str]) -> None:
    """Bugs: the tail is read from the start of the file (a clean log looks crashed), a clean log is kept too, or an
    older runtime.unfinished.log blocks the rename (no MOVEFILE_REPLACE_EXISTING), so the newest crash is lost.
    RUN is longer than 64 bytes, as a real log is, so the exit line lies past the first 64."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    (tmp_path / "keep.c").write_text('#include "crash_log.h"\n'
                                     'int main(void) { keep_unfinished_log(L"runtime.log", L"runtime.unfinished.log"); return 0; }\n', encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=c11", "-O2", "-Wall", "-Werror", "-I", str(RUNTIME),
                    str(tmp_path / "keep.c"), "-o", str(tmp_path / "keep.exe")], check=True)
    cases = {
        "exit followed by more output": ((CLEAN + b"more", None), (None, CLEAN + b"more")),
        "clean": ((CLEAN, None), (CLEAN, None)),
        "crashed": ((CRASHED, None), (None, CRASHED)),
        "crashed after an earlier crash": ((CRASHED, b"older crash"), (None, CRASHED)),
        "clean after an earlier crash": ((CLEAN, b"older crash"), (CLEAN, b"older crash")),
    }
    got = {}
    for name, ((log, crash), _) in cases.items():
        folder = tmp_path / name.replace(" ", "_")
        folder.mkdir()
        (folder / "runtime.log").write_bytes(log)
        if crash is not None:
            (folder / "runtime.unfinished.log").write_bytes(crash)
        subprocess.run(["wine", str(tmp_path / "keep.exe")], cwd=folder, env=wine, check=True, capture_output=True,
                       timeout=60)
        got[name] = tuple((folder / f).read_bytes() if (folder / f).exists() else None
                          for f in ("runtime.log", "runtime.unfinished.log"))
    assert got == {name: after for name, (_, after) in cases.items()}


CRASHER = r"""#include "crash_log.h"
static HANDLE log_file;
static void line(const char *text, const unsigned int *value)
{
    char out[200];
    DWORD n;
    WriteFile(log_file, out, value ? wsprintfA(out, "%s 0x%08x\r\n", text, *value) : wsprintfA(out, "%s\r\n", text), &n, 0);
}
static void counts(void) { line("counted", 0); }
static LONG WINAPI runtime_filter(EXCEPTION_POINTERS *e) { (void)e; ExitProcess(3); }
/* The game's SetUnhandledExceptionFilter import slot, which the DLL points at crash_set_filter. */
static LPTOP_LEVEL_EXCEPTION_FILTER (WINAPI *volatile slot)(LPTOP_LEVEL_EXCEPTION_FILTER) = crash_set_filter;
__attribute__((noinline)) void boom(volatile int *at) { *at = 1; }
__attribute__((noinline)) int peek(volatile int *at) { return *at; }
__attribute__((noinline)) void runtime_exit(void) { slot(0); ExitProcess(4); }
int main(int argc, char **argv)
{
    log_file = CreateFileW(L"runtime.log", GENERIC_WRITE, FILE_SHARE_READ, 0, CREATE_ALWAYS, 0, 0);  /* as the DLL */
    crash_watch(line, L"runtime.log", L"runtime.crash.log");
    crash_counts = counts;
    slot(runtime_filter);  /* the C runtime's start-up filter, set after ours */
    if (argc > 1 && argv[1][0] == 'e')
        runtime_exit();
    if (argc > 1 && argv[1][0] == 'r')
        return peek((volatile int *)0x10);
    {
        void (*volatile pointer)(volatile int *) = boom;  /* a code address on the stack that no call left there */
        pointer((volatile int *)0x10);
    }
    return 0;
}
"""


def _crash(tmp_path: Path, wine: dict[str, str], *args: str) -> tuple[int, list[str], bytes | None, dict[str, range]]:
    """Build CRASHER, run it with args: its exit code, runtime.log's lines, runtime.crash.log as the run left it, and
    each function's range as offsets from the image base the linker chose."""
    for tool in ("i686-w64-mingw32-gcc", "i686-w64-mingw32-nm", "wine"):
        if not shutil.which(tool):
            pytest.skip(f"{tool} absent")
    (tmp_path / "boom.c").write_text(CRASHER, encoding="utf-8")
    exe = tmp_path / "boom.exe"
    subprocess.run(["i686-w64-mingw32-gcc", "-std=c11", "-O1", "-Wall", "-Werror", "-I", str(RUNTIME),
                    str(tmp_path / "boom.c"), "-o", str(exe)], check=True)
    symbols = [s.split() for s in subprocess.run(["i686-w64-mingw32-nm", "-n", str(exe)], check=True,
                                                 capture_output=True, text=True, encoding="utf-8").stdout.splitlines()]
    text = [(int(a, 16), n) for a, kind, n in (s for s in symbols if len(s) == 3) if kind in "Tt"]
    base = next(int(a, 16) for a, _, n in (s for s in symbols if len(s) == 3) if n == "___ImageBase")
    spans = {n: range(a - base, next(b for b, _ in text if b > a) - base) for a, n in text if a < text[-1][0]}
    run = subprocess.run(["wine", str(exe), *args], cwd=tmp_path, env=wine, capture_output=True, timeout=60)
    crash = tmp_path / "runtime.crash.log"
    return (run.returncode, (tmp_path / "runtime.log").read_text(encoding="utf-8").splitlines(),
            crash.read_bytes() if crash.exists() else None, spans)


def _space(lines: list[str]) -> list[str]:
    line = r"memory: free address space fell to \d+ MB, its largest block to \d+ MB"
    return [l for l in lines if re.fullmatch(line, l)]


def _values(lines: list[str]) -> dict[str, int]:
    return {l.rsplit(" 0x", 1)[0]: int(l.rsplit(" 0x", 1)[1], 16) for l in lines if " 0x" in l}


@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_crash_is_logged_and_kept_as_it_happens(tmp_path: Path, wine: dict[str, str]) -> None:
    """Bugs: the C runtime's start-up filter, set after ours, replaces it (no crash lines: the game's case), or ours
    drops it (exit code not 3); runtime.crash.log waits for the next start, or its copy fails on the open log's share
    mode; the offset is the absolute address, the stack is walked the wrong way (no caller), a code address no call left
    (a function pointer) is listed as a caller, a system module is named without its folder (so Windows' d3d9.dll reads
    as the game's), the free address space is missing or logged after the copy, or the access is misread."""
    code, lines, crash, spans = _crash(tmp_path, wine)
    value = _values(lines)
    stack = [int(l.rsplit(" 0x", 1)[1], 16) for l in lines if l.startswith("crash: stack holds boom.exe, offset")]
    others = [l for l in lines if l.startswith("crash: stack holds ") and "boom.exe" not in l]
    assert (code, value.get("crash: exception"), value.get("crash: access (0 read, 1 write, 8 run)"),
            value.get("crash: of address"), value.get("crash: in boom.exe, offset") in spans["_boom"],
            any(o in spans["_main"] for o in stack), spans["_boom"].start in stack,
            bool(others) and all("\\" in l for l in others), bool(_space(lines)),
            crash == (tmp_path / "runtime.log").read_bytes()
            ) == (3, 0xC0000005, 1, 0x10, True, True, False, True, True, True), lines


@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_the_c_runtime_ending_the_run_is_logged_and_kept(tmp_path: Path, wine: dict[str, str]) -> None:
    """Bugs: abort or a failed buffer check, which clear the filter and end the run with no exception, leave no line
    and no runtime.crash.log, the line names crash_set_filter's own caller wrongly (not the runtime's exit), or the free
    address space is missing: a C++ allocation that fails ends the run this way."""
    code, lines, crash, spans = _crash(tmp_path, wine, "exit")
    assert (code, "crash: the C runtime is ending the run" in lines,
            _values(lines).get("crash: called from boom.exe, offset") in spans["_runtime_exit"],
            bool(_space(lines)), crash == (tmp_path / "runtime.log").read_bytes()) == (4, True, True, True, True), lines


REGISTERS = ("eax", "ebx", "ecx", "edx", "esi", "edi", "ebp", "esp", "eip")


@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
@pytest.mark.parametrize("end", ["read", "exit"])
def test_what_a_run_counted_is_in_the_kept_log(tmp_path: Path, wine: dict[str, str], end: str) -> None:
    """Bug: the counts are left out of either end, or written after the log is copied, so the player's
    runtime.crash.log lacks them."""
    _, _, crash, _ = _crash(tmp_path, wine, end)
    assert (crash or b"").splitlines().count(b"counted") == 1


@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_read_crash_logs_its_zero_access_code_and_the_registers(tmp_path: Path, wine: dict[str, str]) -> None:
    """Bugs: a read's access code 0 dropped from its line (the 0x4A96B9 crash read as a write); a register missing,
    or another's value logged under its name (eip not the crash address, esp off the stack, no register holding the
    bad pointer 0x10 the read went through)."""
    code, lines, _, spans = _crash(tmp_path, wine, "read")
    value = _values(lines)
    access = [l for l in lines if l.startswith("crash: access (0 read, 1 write, 8 run)")]
    general = [value.get(f"crash: {r}") for r in REGISTERS[:7]]
    assert (code, access, value.get("crash: of address"), [r for r in REGISTERS if f"crash: {r}" not in value],
            value.get("crash: eip") == value.get("crash: address"), value.get("crash: in boom.exe, offset") in spans["_peek"],
            0x10 in general, 0x10000 <= value.get("crash: esp", 0) < 0x80000000
            ) == (3, ["crash: access (0 read, 1 write, 8 run) 0x00000000"], 0x10, [], True, True, True, True), lines


SPACE = r"""#include "free_space.h"
#include <stdio.h>
#define MB (1u << 20)
static DWORD told, asked;
static BOOL WINAPI status(MEMORYSTATUSEX *s) { asked++; s->ullAvailVirtual = told; return TRUE; }
static DWORD reservable(void)  /* the largest block Windows itself will hand out */
{
    DWORD low = 0, high = 0x8000;
    while (high - low > 1) {
        DWORD middle = (low + high) / 2;
        void *p = VirtualAlloc(0, middle << 16, MEM_RESERVE, PAGE_NOACCESS);
        if (p)
            VirtualFree(p, 0, MEM_RELEASE), low = middle;
        else
            high = middle;
    }
    return low << 16;
}
static int near_to(DWORD a, DWORD b) { return a - b + MB / 2 < MB; }
int main(void)
{
    char line[96];
    DWORD first, total, taken, block;
    void *held;
    setvbuf(stdout, 0, _IONBF, 0);
    free_space_watch();
    printf("wine's total %d\n", !!free_space_status);
    printf("unread %d\n", !free_space_line(line));
    first = reservable();
    free_space_frame(5000, 7);
    total = free_space_least;
    printf("loading %d\n", near_to(free_space_block, first));
    taken = first / 4 * 3 & ~0xFFFFu;
    held = VirtualAlloc(0, taken, MEM_RESERVE, PAGE_NOACCESS);
    block = reservable();
    free_space_frame(5999, 8);
    printf("within a second %d\n", near_to(free_space_block, first));
    free_space_frame(8000, 8);
    printf("battle %d\n", near_to(free_space_block, first));
    free_space_frame(8001, 0);
    printf("counter reset %d\n", near_to(free_space_block, first));
    free_space_frame(8002, 1);
    printf("lower %d %d\n", near_to(free_space_block, block), near_to(free_space_least, total - taken));
    VirtualFree(held, 0, MEM_RELEASE);
    free_space_frame(20000, 2);
    printf("kept %d %d\n", near_to(free_space_block, block), near_to(free_space_least, total - taken));
    free_space_status = status, told = 100 * MB;
    free_space_frame(30000, 2), told = 50 * MB, free_space_frame(30999, 2);
    printf("total %lu %lu\n", free_space_least / MB, asked);
    told = 0xF0000000, free_space_frame(31000, 2);
    printf("total kept %lu %lu\n", free_space_least / MB, asked);
    free_space_block = 70 * MB + 1;
    puts(free_space_line(line));
    return 0;
}
"""


@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_the_least_free_space_is_kept_and_walked_only_on_a_loading_screen(tmp_path: Path, wine: dict[str, str]) -> None:
    """Bugs: the slow walk runs in a battle, on the counter's reset, or on every loading frame; the lows follow the
    latest reading up; the walk stops early, counts reserved regions as free, or misses the largest block; the total
    is asked on every frame, or of Wine, which answers with resident memory; the line shows bytes, or a low nobody
    read."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    (tmp_path / "space.c").write_text(SPACE, encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=c11", "-O2", "-Wall", "-Werror", "-I", str(RUNTIME),
                    str(tmp_path / "space.c"), "-o", str(tmp_path / "space.exe")], check=True)
    run = subprocess.run(["wine", str(tmp_path / "space.exe")], env=wine, check=True, capture_output=True, text=True,
                         encoding="utf-8", timeout=60)
    assert run.stdout.splitlines() == [
        "wine's total 0", "unread 1", "loading 1", "within a second 1", "battle 1", "counter reset 1", "lower 1 1",
        "kept 1 1", "total 100 1", "total kept 100 2", "memory: free address space fell to 100 MB, its largest block to 70 MB"]
