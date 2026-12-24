"""The two nodes the runtime builds of a man's older skeleton, beside the stock code that builds them all."""

import os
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
static void put32(u8 *p, u32 v) { memcpy(p, &v, 4); }
static int write_at(u32 va, const u8 *bytes, u32 n) { return memcpy((void *)va, bytes, n), 1; }
static int note_value(const char *text, u32 value) { return 0; }
#include "old_skeleton.h"

enum { NODES = 104, BUILT_BEFORE = 7 };
struct model {
    __declspec(align(16)) u8 slot[0x1B0], shape[0x30], nodes[2][NODES * 0x70];
    struct { float *matrix[2]; u32 done; } link[NODES];
    __declspec(align(16)) float matrices[2][NODES][16];
};
static struct model man_model, other_model;
static u8 *const man = (u8 *)0x9DE420, *const holder = (u8 *)0x9DE420 + 0x2200;
#define BUFFER (*(u32 *)0x140A290)
#define PROGRESS (*(u32 *)0x801AA8)

static u32 seed;
static float within_two(void)
{
    seed ^= seed << 13, seed ^= seed >> 17, seed ^= seed << 5;
    return (seed & 0xffffff) / 4194304.f - 2;
}
static void fill(void *matrices, int numbers)
{
    for (int i = 0; i < numbers; i++)
        ((float *)matrices)[i] = within_two();
}
static void make_model(struct model *m)
{
    memset(m, 0, sizeof *m);
    RP(m->slot, 0x150) = RP(m->slot, 0x154) = m->shape;
    RP(m->slot, 0x158) = RP(m->slot, 0x174) = m->nodes[0], RP(m->slot, 0x15C) = m->nodes[1];
    RP(m->slot, 0x140) = (u8 *)m->matrices[0], RP(m->slot, 0x144) = (u8 *)m->matrices[1];
    RWORD(m->slot, 0x170) = BUILT_BEFORE;
    *(u16 *)(m->shape + 0x1E) = NODES, m->shape[0x21] = 99, m->shape[0x24] = 99, m->shape[0x25] = 4;
    fill(m->slot + 0x100, 16);
    fill(m->matrices, 2 * NODES * 16);
    for (int set = 0; set < 2; set++)
        for (int n = 0; n < NODES; n++) {
            u8 *node = m->nodes[set] + n * 0x70;
            fill(node + 0x20, 16);
            RP(node, 0x60) = n ? m->nodes[set] + (n - 1) / 2 * 0x70 : 0;
            RP(node, 0x64) = (u8 *)&m->link[n];
            m->link[n].matrix[0] = m->matrices[0][n], m->link[n].matrix[1] = m->matrices[1][n];
        }
}

static void plain(void) {}
static void second_set(void) { RWORD(man_model.slot, 0x178) = 2, RP(man_model.slot, 0x174) = man_model.nodes[1]; }
static void no_count(void) { RWORD(man_model.slot, 0x170) = ~0u; }
static void hangs(void) { RP(man_model.slot, 0x164) = other_model.slot, man_model.slot[0x16E] = 30; }
static void run_site(u32 site);
/* He hangs on node 39 of a man who was built before, and who has moved since. */
static void held(void)
{
    RP(man, 0xEA4) = other_model.slot;
    run_site(0x4690DD);
    fill(other_model.slot + 0x100, 16);
    RP(man, 0xEA4) = man_model.slot;
    hangs(), man_model.slot[0x16E] = 39;
    RP(man, 0x1940) = holder, RP(holder, 0xEA4) = other_model.slot;
}
static void held_second_set(void)
{
    RWORD(other_model.slot, 0x178) = 2, RP(other_model.slot, 0x174) = other_model.nodes[1];
    RP(other_model.nodes[1], 39 * 0x70 + 0x60) = other_model.nodes[1] + 2 * 0x70;
    held();
}
static void held_by_a_horse(void)
{
    hangs();
    RP(man, 0x1940) = holder, RP(holder, 0xEA4) = other_model.slot, RWORD(holder, 0xEA0) = 0x92;
}
static void held_by_a_weapon(void) { hangs(), RP(man, 0x1940) = holder, RP(holder, 0xEA4) = man_model.slot; }
static void weapon_first(void) { *(u16 *)(man + 0x1994) = 0xBC; }
static void weapon_last(void) { *(u16 *)(man + 0x1994) = 0xBF; }
static void weapon_left(void) { *(u16 *)(man + 0x1A54) = 0xBD; }
static void horse(void) { RWORD(man, 0xEA0) = 0x92; }
static void few_nodes(void) { man[0xEF5] = 1; }
static void scene(void) { PROGRESS = 0x10000; }
static void other_set(void) { RP(man_model.slot, 0x174) = man_model.nodes[1]; }
static void two_roots(void) { RP(man_model.nodes[0], 0x70 + 0x60) = 0; }
static void part_from_node_5(void) { man_model.shape[0x20] = 5; }

static const struct {
    const char *name;
    void (*change)(void);
    int two;
} cases[] = {{"plain", plain, 1}, {"second_set", second_set, 1}, {"no_count", no_count, 1},
             {"held", held}, {"held_second_set", held_second_set},
             {"held_by_a_horse", held_by_a_horse}, {"held_by_a_weapon", held_by_a_weapon},
             {"hangs", hangs}, {"weapon_first", weapon_first},
             {"weapon_last", weapon_last}, {"weapon_left", weapon_left}, {"horse", horse}, {"few_nodes", few_nodes},
             {"scene", scene}, {"other_set", other_set}, {"two_roots", two_roots}};

/* Runs the game's own instructions at 0x4690DD (build) or 0x4690F0 (copy) up to 0x4690FF, where a ret was put. */
static int kept_registers;
static void run_site(u32 site)
{
    u32 kind = man[0xEF5], kept;
    __asm__ volatile("pushl %%ebp\n\tmovl %[man], %%ebp\n\tmovl $0x11111111, %%ebx\n\tmovl $0x22222222, %%esi\n\t"
                     "movl $0x33333333, %%edi\n\tcall 1f\n\tjmp 2f\n1:\tcmpl $0x4690DD, %%ecx\n\tjne 3f\n\tpushl $0\n"
                     "3:\txorl %%eax, %%eax\n\tjmp *%%ecx\n"
                     "2:\txorl %%eax, %%eax\n\tcmpl %[man], %%ebp\n\tjne 4f\n\tcmpl $0x11111111, %%ebx\n\tjne 4f\n\t"
                     "cmpl $0x22222222, %%esi\n\tjne 4f\n\tcmpl $0x33333333, %%edi\n\tjne 4f\n\tincl %%eax\n"
                     "4:\tpopl %%ebp"
                     : "=a"(kept), "+c"(site), "+d"(kind) : [man] "i"(0x9DE420) : "ebx", "esi", "edi", "memory", "cc");
    kept_registers &= kept;
}

static void strike(int c, void (*also)(void), u32 site, struct model *seen)
{
    seed = 7 + c, BUFFER = c & 1, PROGRESS = 0;
    memset(man, 0, 2 * 0x2200);
    make_model(&other_model), make_model(&man_model);
    fill((void *)0x140A2F0, 16);
    RP(man, 0xEA4) = man_model.slot;
    cases[c].change(), also();
    run_site(site);
    memcpy(seen, &man_model, sizeof *seen);
}
static int same_two(const struct model *a, const struct model *b)
{
    return !memcmp(a->slot, b->slot, sizeof a->slot) && !memcmp(a->matrices[0], b->matrices[0], 128)
        && !memcmp(a->matrices[1], b->matrices[1], 128);
}

enum { CASES = sizeof cases / sizeof *cases };
int main(void)
{
    struct model *stock[2] = {calloc(CASES, sizeof(struct model)), calloc(CASES, sizeof(struct model))};
    static struct model stock_part, before, ours;
    DWORD was;
    unsigned short word = 0x7F;
    FILE *image = fopen("game.bin", "rb");
    if (!image || !stock[0] || !stock[1] || (u32)game > 0x400000 || !VirtualProtect((void *)0x400000, 0x1000000, PAGE_EXECUTE_READWRITE, &was)
        || !fread((void *)0x400000, 1, 0x1000000, image))
        return 1;
    __asm__ volatile("fldcw %0" : : "m"(word));
    *(u8 *)0x4690FF = 0xC3;
    /* The matrix product, which the game picks for the processor as it starts. */
    *(u32 *)0x7AB2E4 = 0x5EB394;
    /* The step of the count, where the frame rate's gate goes. */
    *(u8 *)0x4BC670 = 3;
    kept_registers = 1;
    for (int c = 0; c < CASES; c++)
        strike(c, plain, 0x4690DD, &stock[0][c]), strike(c, plain, 0x4690F0, &stock[1][c]);
    strike(0, part_from_node_5, 0x4690F0, &stock_part);
    printf("harness %d\n", kept_registers && RWORD(stock[0][0].slot, 0x170) == BUILT_BEFORE + 3);
    old_skeleton_install();
    for (int c = 0; c < CASES; c++) {
        strike(c, plain, 0x4690FF, &before);
        for (int copy = 0; copy < 2; copy++) {
            strike(c, plain, copy ? 0x4690F0 : 0x4690DD, &ours);
            int whole = !memcmp(&stock[copy][c], &ours, sizeof ours);
            int untouched = !memcmp(ours.matrices[c & 1][2], before.matrices[c & 1][2], (NODES - 2) * 64);
            printf("%s_%s %d\n", copy ? "copy" : "build", cases[c].name,
                   cases[c].two ? same_two(&stock[copy][c], &ours) && untouched : whole);
        }
    }
    strike(0, part_from_node_5, 0x4690F0, &ours);
    printf("copy_part_from_node_5 %d\n", !memcmp(&stock_part, &ours, sizeof ours));
    printf("registers %d\n", kept_registers);
    return 0;
}
'''


@pytest.fixture(scope="module")
def beside_stock(tmp_path_factory, wine_prefix) -> dict[str, int]:
    """Which checks hold, with both the stock code and the runtime's run in the game's own image on the same input."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    folder = tmp_path_factory.mktemp("old_skeleton")
    stock = exe.read_bytes()
    image = bytearray()
    for section in pe.layout(stock)["sections"]:
        image[section["rva"]:] = bytes(section["rva"] - len(image)) if section["rva"] > len(image) else b""
        image += stock[section["raw"]:section["raw"] + section["raw_size"]]
    (folder / "game.bin").write_bytes(image)
    (folder / "skeleton.c").write_text(PROGRAM, encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=c11", "-O2", "-w", "-Wl,--image-base,0x300000",
                    "-Wl,--disable-dynamicbase", "-I", str(layout.C_SOURCE.parent), "skeleton.c", "-o", "skeleton.exe"],
                   cwd=folder, check=True)
    env = wine_prefix("winedbg.exe=d;mscoree,mshtml=")
    done = subprocess.run(["wine", "skeleton.exe"], cwd=folder, env=env, capture_output=True, encoding="utf-8",
                          timeout=120)
    return {name: int(value) for name, value in (line.split() for line in done.stdout.splitlines())}


pytestmark = [pytest.mark.linux_only("runs the stock code and the runtime's through MinGW and Wine"),
              pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")]


def test_a_man_keeps_the_nodes_a_battle_reads_and_builds_no_others(beside_stock):
    """Bugs: a held man hangs on a node that his holder no longer builds, or on one built from where the holder stands
    now and not from the pose the game would read; a node of a horse or a weapon is built anew under a man who hangs
    on it; a man who hangs on a horse, carries weapon 0xBC to 0xBF in either hand, or stands in a scene loses the
    nodes that are read; one of his first two nodes differs from the game's; the count of builds goes round the game's
    own step, where the frame rate's gate sits, or runs over; a plain man gets the whole skeleton built, at the old
    cost; the caller loses a register."""
    assert len(beside_stock) == 35 and [name for name, held in beside_stock.items() if not held] == []
