"""The game's heap past its fixed block (runtime/game_heap.h), and the sizes of the fixed blocks."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from wozmod.formats import pe
from wozmod.runtime import layout, runtime_edits

HEAP_CODE = (0x5D3420, 0x5D35E7)
PROGRAM = r"""
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
typedef unsigned int u32; typedef unsigned char u8;
static void note_value(const char *s, u32 value) { printf("%s %u\n", s, value); }
static int write_at(u32 va, const u8 *bytes, u32 n) { memcpy((void *)va, bytes, n); return 1; }
static void put32(u8 *p, u32 v) { memcpy(p, &v, 4); }
EXTEND
#define ROOM 0x100000
#define SPARE 15
static u8 game[0x240000];
static u32 heap[5];
static u8 *room;
static u8 *take(u32 align, u32 size) { return ((u8 *(__attribute__((thiscall)) *)(u32 *, u32, u32))0x5D3500)(heap, align, size); }
static void give(u8 *p) { ((void (__attribute__((thiscall)) *)(u32 *, u8 *))0x5D3550)(heap, p); }
static u32 lent(void)
{
    PROCESS_HEAP_ENTRY e = {0};
    u32 n = 0;
    while (HeapWalk(GetProcessHeap(), &e))
        n += e.wFlags & PROCESS_HEAP_ENTRY_BUSY && e.cbData >= 0x10000;
    return n;
}
int main(int argc, char **argv)
{
    static struct { u8 *p; u32 size; u8 mark; } live[48];
    u32 at, i, j, k, inside = 0, outside = 0, before, held = 0, most = 0;
    char line[96], counted[96];
    u8 *code = (u8 *)0x5D3420;
    DWORD old;
    FILE *f = fopen("heap.bin", "rb");
    if (code < game || code + 0x1C7 > game + sizeof game || !VirtualProtect(code, 0x1C7, PAGE_EXECUTE_READWRITE, &old)
        || !f || !fread(code, 1, 0x1C7, f))
        return puts("no place for the game's code"), 1;
    extend_game_heap();
    room = VirtualAlloc(0, ROOM, MEM_COMMIT, PAGE_READWRITE);
    heap[0] = heap[2] = heap[3] = (u32)room, heap[1] = ROOM, heap[4] = ((u32 *)room)[3] = ROOM - 16;
    if (argc > 1) {
        printf("%p\n", (void *)take(16, 0x7FF00000));
        return 0;
    }
    before = lent();
    srand(1);
    for (i = 0; i < 40000; i++) {
        k = rand() % 48;
        if (live[k].p) {
            for (j = 0; j < live[k].size + SPARE; j++)
                if (live[k].p[j] != live[k].mark)
                    return printf("block %u lost its data\n", i), 1;
            if (live[k].p < room || live[k].p >= room + ROOM)
                held -= live[k].size;
            give(live[k].p), live[k].p = 0;
            continue;
        }
        at = rand() % 8 ? 16 : 64;
        live[k].size = 0x10000 + rand() % 0x8000, live[k].mark = 1 + i % 255;
        if (!(live[k].p = take(at, live[k].size)) || (u32)live[k].p % at)
            return printf("request %u got %p\n", i, live[k].p), 1;
        if (live[k].p >= room && live[k].p < room + ROOM)
            inside++;
        else
            for (outside++, held += live[k].size, most = held > most ? held : most, j = 0; j < live[k].size; j++)
                if (live[k].p[j])
                    return printf("block %u is not zeroed\n", i), 1;
        memset(live[k].p, live[k].mark, live[k].size + SPARE);
    }
    for (k = 0; k < 48; k++)
        give(live[k].p);
    printf("both served %d, free %u, kept %u\n", inside > 1000 && outside > 1000, heap[4], lent() - before);
    wsprintfA(counted, "game heap: %u requests outside its fixed block, at most %u KB at once", outside, (most + 1023) / 1024);
    printf("counted %d, held %u, tells %d\n", (u32)heap_most == most, (u32)heap_bytes, !strcmp(heap_line(line), counted));
    return 0;
}
"""


def _stock() -> tuple[bytes, dict]:
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    image = exe.read_bytes()
    return image, pe.layout(image)


@pytest.fixture(scope="module")
def heap_program(wine_prefix, tmp_path_factory: pytest.TempPathFactory):
    """run(*args): the lines PROGRAM prints, with the game's own heap code at its address."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    image, where = _stock()
    folder = tmp_path_factory.mktemp("heap")
    start = pe.file_offset(where, HEAP_CODE[0])
    (folder / "heap.bin").write_bytes(image[start:start + HEAP_CODE[1] - HEAP_CODE[0]])
    source = layout.C_SOURCE.read_text(encoding="utf-8")
    extend = source[source.index('#include "game_heap.h"'):source.index("/** Opens the voice files.")]
    (folder / "heap.c").write_text(PROGRAM.replace("EXTEND", extend), encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=gnu11", "-O2", "-Wall", "-Werror", "-Wl,--image-base,0x400000",
                    "-Wl,--disable-dynamicbase", "-I", str(layout.C_SOURCE.parent), "heap.c", "-o", "heap.exe"],
                   cwd=folder, check=True)
    env = wine_prefix("winedbg.exe=d;mscoree,mshtml=")

    def run(*args: str) -> list[str]:
        return subprocess.run(["wine", "heap.exe", *args], cwd=folder, env=env, capture_output=True, encoding="utf-8",
                              timeout=120).stdout.splitlines()
    return run


runs_heap = [pytest.mark.linux_only("runs the game's heap through MinGW and Wine"),
             pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")]


class TestFullHeap:
    pytestmark = runs_heap

    def test_it_lends_from_the_process_and_takes_every_block_back(self, heap_program):
        """Bugs: a lent block freed as one of the heap's own (the game's free walks off its list and crashes) or never
        freed; a texture's 64-byte alignment lost; old bytes in a block the game expects clear; fewer spare bytes
        behind a block than the game's own leave, so a write one past the end damages the process heap; the most bytes
        lent at once counts blocks already given back, falls with them, or misses the highest moment."""
        assert heap_program() == ["both served 1, free 1048560, kept 0", "counted 1, held 0, tells 1"]

    def test_it_refuses_as_the_game_did_and_logs_it_when_the_process_is_out_of_memory_too(self, heap_program):
        """Bug: the failed block's address is worked out from 0, so the game writes to a wild address with no line in
        the log to say why it crashed."""
        assert heap_program("refuse") == ["out of memory: the game asked for bytes: 2146435072", "00000000"]


def test_the_game_is_told_the_size_each_fixed_block_has() -> None:
    """Bug: one of a block's two sizes left at the stock value, so the game clears and hands out memory past the
    block's end."""
    from synthetic import X86Machine

    pytest.importorskip("capstone")
    image, where = _stock()
    machine = X86Machine(image, where, runtime_edits.UNUSED_MEMORY)
    blocks = 0x20000

    def pushed(start: int, stop: int) -> int:
        machine.regs.update(esi=blocks, esp=0xFFF00)
        machine.run(start, stop=stop)
        return machine.read(machine.regs["esp"], 4)

    heap, arena = pushed(0x5C9E88, 0x5C9E96), pushed(0x5C9E5C, 0x5C9E63)
    assert (machine.read(blocks + 0x10, 4), pushed(0x5D390D, 0x5D3918)) == (heap, arena)
