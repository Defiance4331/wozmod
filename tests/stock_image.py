"""Runs a C program that holds the stock game's image at its own addresses, so that a test can call stock code."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from wozmod.formats import pe
from wozmod.runtime import layout

LOAD_IMAGE = r'''
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
typedef unsigned char u8; typedef unsigned short u16; typedef unsigned int u32;
static u8 game[0x1320000];
static void put32(u8 *p, u32 v) { memcpy(p, &v, 4); }
static int write_at(u32 va, const u8 *bytes, u32 n) { return memcpy((void *)va, bytes, n), 1; }
static void note_value(const char *text, u32 value) {}
/** Loads the stock image. Returns 0 when game does not cover its addresses, as when another large static comes first. */
static int load_image(void)
{
    DWORD was;
    FILE *image = fopen("game.bin", "rb");
    return image && (u32)game <= 0x400000 && VirtualProtect((void *)0x400000, 0x1000000, PAGE_EXECUTE_READWRITE, &was)
           && fread((void *)0x400000, 1, 0x1000000, image);
}
/** The x87 as the caller finds it: control word, and which registers hold a number. */
static u32 x87(void)
{
    u32 state[7];
    __asm__ volatile("fnstenv %0; fldenv %0" : "+m"(state));
    return (state[0] & 0xffff) << 16 | (state[2] & 0xffff);
}
'''


def c_functions(*names: str) -> str:
    """These functions of the runtime's main C file, which return an int."""
    source = layout.C_SOURCE.read_text(encoding="utf-8")
    return "\n".join(re.search(rf"^static int {name}\([^)]*\)\n\{{.*?^\}}$", source, re.M | re.S)[0] for name in names)


def c_edits(edits: list) -> str:
    """The statements that write a list of edits into the image."""
    return "\n".join(f'memcpy((void *){va:#x}, (const u8[]){{{",".join(map(str, after))}}}, {len(after)});'
                     for va, _, after in edits)


def run_in_stock_image(folder: Path, program: str, wine_prefix) -> dict[str, int]:
    """The "name number" lines that the program, which starts with LOAD_IMAGE, prints. Skips without the game, MinGW or
    Wine."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    stock = exe.read_bytes()
    image = bytearray()
    for section in pe.layout(stock)["sections"]:
        image[section["rva"]:] = bytes(section["rva"] - len(image)) if section["rva"] > len(image) else b""
        image += stock[section["raw"]:section["raw"] + section["raw_size"]]
    (folder / "game.bin").write_bytes(image)
    (folder / "program.c").write_text(program, encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=c11", "-O2", "-w", "-Wl,--image-base,0x100000",
                    "-Wl,--disable-dynamicbase", "-I", str(layout.C_SOURCE.parent), "program.c", "-o", "program.exe"],
                   cwd=folder, check=True)
    env = wine_prefix("winedbg.exe=d;mscoree,mshtml=")
    done = subprocess.run(["wine", "program.exe"], cwd=folder, env=env, capture_output=True, encoding="utf-8", timeout=120)
    return {name: int(value) for name, value in (line.split() for line in done.stdout.splitlines())}
