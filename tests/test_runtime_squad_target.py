"""The runtime's choice of the enemy a squad fights beside the stock code it stands in for."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from wozmod.formats import pe
from wozmod.runtime import layout

PROGRAM = r'''
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
typedef unsigned char u8; typedef unsigned short u16; typedef unsigned int u32;
static u8 game[0x1120000];
#define RP(x, n) (*(u8 **)((u8 *)(x) + (n)))
#define RWORD(x, n) (*(u32 *)((u8 *)(x) + (n)))
#define RFLOAT(x, n) (*(float *)((u8 *)(x) + (n)))
DEFINES
#include "motion_sampler.h"
#include "squad_target.h"
static void put32(u8 *p, u32 v) { memcpy(p, &v, 4); }
static int write_at(u32 va, const u8 *bytes, u32 n) { return memcpy((void *)va, bytes, n), 1; }
static void note_value(const char *text, u32 value) {}
INSTALL

static u32 seed = 1;
static u32 below(u32 n) { return seed ^= seed << 13, seed ^= seed >> 17, seed ^= seed << 5, seed % n; }
static u32 sometimes(u32 one_in, u32 bits) { return below(one_in) ? 0 : bits; }

enum { WIDTH = 200, ROUTES = 3 };
static struct { u8 cells[WIDTH][128]; } records;
static u8 floor_of[2][16] = {[1] = {[9] = 1}};
static u8 *cells[32 * 32];
static u16 (*steps)[256 * WIDTH];
static u8 map[0x5c], kinds[4][0x24];

/* A place near the middle of the field, often on the edge of a cell. */
static float place(u32 spread)
{
    float at = spread == 0 ? (float)below(9000) - 4500 : 40000 + (float)below(spread);
    return below(3) ? at : (float)((int)at / 1000 * 1000) - (below(3) == 0) * .0078125f;
}
static void make_battle(int i)
{
    static const u32 spreads[] = {6000, 20000, 60000, 0};
    static const u32 no_target[] = {2, 0x40000, 0x100000, 0x400000, 0x800000};
    const u32 spread = spreads[i % 4];
    seed = i + 1;
    memset(&records, 0, sizeof records), memset(cells, 0, sizeof cells);
    for (int c = 0; c < 32 * 32; c++) {
        if (!below(12))
            continue;
        u8 *record = cells[c] = records.cells[c % WIDTH];
        RP(record, 0) = floor_of[i / 4 % 2];
        RWORD(record, 0x14) = sometimes(9, 2) | (below(4) ? 0x20 : 0);
        for (int team = 0; team < 3; team++)
            record[8 + team] = below(7), *(u16 *)(record + 12 + 2 * team) = below(30);
    }
    RP(map, 4) = (u8 *)cells, RP(map, 0x54) = (u8 *)&records, map[0x58] = WIDTH, RP(0x89ac70, 0) = map;
    for (int route = 0; route < ROUTES; route++) {
        RP(map, 8 + 4 * route) = (u8 *)steps[route];
        for (int n = 0; n < 256 * WIDTH; n++)
            steps[route][n] = below(8) << 12 | (below(9) ? below(11) : 0xfff);
    }
    for (int k = 0; k < 4; k++)
        kinds[k][0x19] = k, RWORD(kinds[k], 0x20) = 4 << k;
    for (int n = 0; n < 222; n++) {
        u8 *unit = (u8 *)0x7ddc30 + 0xd0 * n;
        RP(unit, 0x68) = kinds[below(4)], RWORD(unit, 8) = below(2);
        RWORD(unit, 0xbc) = 1 | sometimes(2, 0x2000) | sometimes(6, 0x800);
    }
    for (int n = 0; n < SQUADS; n++) {
        u8 *s = SQUAD(n);
        memset(s, 0, 0x88);
        for (int at = 0x28; at < 0x40; at += 4)
            RFLOAT(s, at) = place(spread);
        RWORD(s, 0x14) = below(222), *(u16 *)(s + 0x70) = below(ROUTES);
        s[0x74] = below(9), s[0x77] = below(3), s[0x78] = below(4), s[0x79] = below(7);
        SQUAD_FLAGS(s) = (below(9) ? 1 : 0) | sometimes(4, no_target[below(5)]) | sometimes(4, 0x20000)
                         | sometimes(3, 0x4000000) | sometimes(60, 0x8000) | sometimes(60, 0x10) | sometimes(5, 0x80);
        RWORD(s, 0x84) = sometimes(9, 2) | sometimes(2, 0x80000) | sometimes(2, 0x100000) | sometimes(5, 8);
    }
}

enum { BATTLES = 400 };
int main(void)
{
    DWORD was;
    const u16 word = 0x7f;
    const u8 *(*fights)[BATTLES][SQUADS] = calloc(2, sizeof *fights);
    FILE *image = fopen("game.bin", "rb");
    if (!image || !fights || !(steps = calloc(ROUTES, sizeof *steps)) || (u32)game > 0x400000 || !VirtualProtect((void *)0x400000, 0x1000000, PAGE_EXECUTE_READWRITE, &was)
        || !fread((void *)0x400000, 1, 0x1000000, image))
        return 1;
    RWORD(0x1413110, 0) = 1;
    __asm__ volatile("fldcw %0" : : "m"(word));
    for (int ours = 0; ours < 2; ours++) {
        for (int i = 0; i < BATTLES; i++) {
            make_battle(i);
            for (int n = 0; n < SQUADS; n++)
                fights[ours][i][n] = ((const u8 *(*)(const u8 *))0x43ccb0)(SQUAD(n));
        }
        if (!ours)
            squad_target_install(), *(u8 *)0x43ccb7 = 0xcc;
    }
    int differ = 0, found[7] = {0};
    for (int i = 0; i < BATTLES; i++) {
        make_battle(i);
        for (int n = 0; n < SQUADS; n++)
            differ += fights[0][i][n] != fights[1][i][n], found[SQUAD(n)[0x79]] += !!fights[0][i][n];
    }
    printf("differ %d\n", differ);
    for (int order = 0; order < 7; order++)
        printf("found%d %d\n", order, found[order]);
    return 0;
}
'''


@pytest.mark.linux_only("runs the stock code and the runtime's through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_squad_picks_the_enemy_the_game_picks(tmp_path, wine_prefix):
    """Bugs: an order gets another reach or number of steps; an enemy on the edge of its reach, left of the map, on a
    closed or missing cell is taken or passed over; a flag that rules an enemy out is forgotten; a squad with a post
    looks from its own place; an officer's squad does not come first; the last of two as near wins; a squad on the
    field looks no farther than one off it; a call still goes to the stock code."""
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
    (tmp_path / "game.bin").write_bytes(image)
    source = layout.C_SOURCE.read_text(encoding="utf-8")
    install = "\n".join(re.search(rf"^static int {name}\(.*?\)\n\{{.*?^\}}$", source, re.M | re.S)[0]
                        for name in ("replace_function", "squad_target_install"))
    defines = "\n".join(re.findall(r"^#define SQUAD(?:S|_FLAGS|_ON_FIELD|)\b.*$", source, re.M))
    (tmp_path / "target.c").write_text(PROGRAM.replace("DEFINES", defines).replace("INSTALL", install), encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=c11", "-O2", "-w", "-Wl,--image-base,0x300000",
                    "-Wl,--disable-dynamicbase", "-I", str(layout.C_SOURCE.parent), "target.c", "-o", "target.exe"],
                   cwd=tmp_path, check=True)
    env = wine_prefix("winedbg.exe=d;mscoree,mshtml=")
    done = subprocess.run(["wine", "target.exe"], cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=120)
    seen = {name: int(value) for name, value in (line.split() for line in done.stdout.splitlines())}
    assert seen.pop("differ", None) == 0
    assert len(seen) == 7 and min(seen.values()) > 500, seen
