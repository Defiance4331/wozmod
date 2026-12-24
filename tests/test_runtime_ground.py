"""The runtime's ground layers (runtime/ground.h) beside the stock emitter they stand in for."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from wozmod.formats import pe
from wozmod.runtime import layout
from wozmod.runtime.draw_distance import DRAW_DISTANCE

PROGRAM = r'''
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
typedef unsigned char u8; typedef unsigned short u16; typedef unsigned int u32;
static u8 game[0x1130000];
#include "ring_upload.h"
typedef long(__stdcall *com1)(void *);
typedef long(__stdcall *com2)(void *, u32);
#define COM(object, slot, n) ((com##n)(*(void ***)(object))[slot])
enum { UNKNOWN_RELEASE = 2, BUFFER_GET_DEVICE = 3, DEVICE_CREATE_VERTEX_BUFFER = 26 };
struct frame { u32 ebx, ebp, esi, edi, esp, arg[4]; };
static void note_value(const char *text, u32 value) {}
#define VISIBILITY_GRID GRID_AT
#define VISIBILITY_LIMITS LIMITS_AT
#define GROUND_RING_ROOM ROOM_BYTES
#include "ground.h"
#define AT(type, va) (*(type *)(va))

static u32 seed = 1;
static u32 below(u32 n) { return seed ^= seed << 13, seed ^= seed >> 17, seed ^= seed << 5, seed % n; }

enum { WIDTH = 250, STRIDE = WIDTH + 1, TILES = 600, COLOURS = 512, BLOCK = GROUND_CELLS * GROUND_QUAD_BYTES + 144 };
_Static_assert(BLOCK <= GROUND_RING_ROOM, "a ring holds a whole layer");

/* A vertex buffer, whose Lock hands out its own memory. */
struct buffer { void **methods; u8 *bytes; };
static int sent, refuse;
static long __stdcall buffer_lock(struct buffer *b, u32 offset, u32 size, void **out, u32 flags)
{
    if (refuse)
        return -1;
    memset(b->bytes, 0xEE, 4096);
    return *out = b->bytes + offset, sent++, 0;
}
static long __stdcall buffer_unlock(struct buffer *b) { return 0; }
static long __stdcall buffer_desc(struct buffer *b, u32 *d) { return d[2] = RU_DYNAMIC, d[4] = GROUND_RING_ROOM, 0; }
static void *methods[14] = {[RU_LOCK] = buffer_lock, [RU_UNLOCK] = buffer_unlock, [RU_DESC] = buffer_desc};

/* The scene's 18 rings and all they own, once for the stock code and once for ours. */
static struct world {
    struct ground_ring rings[18];
    struct ground_buffer record[18];
    struct buffer buffer[18];
    float box[8];
} worlds[2];
#define SCENE_RINGS ((struct ground_ring *)(GROUND_SCENE + 0x5144))
static struct terrain_cell *cells;
static struct terrain_tile *tiles;
static u32 room = BLOCK, limit = GROUND_CELLS;

static void water(void)
{
    struct ground_ring *r = ground_ring(GROUND_SET, 0);
    *r->cursor++ = (struct ground_command){5, 0, 4, 0, 4};
    memset(r->next, 0x44, GROUND_QUAD_BYTES), r->last = r->next, r->next += GROUND_QUAD_BYTES;
}

/* One gather, as 0x4AEDC0 makes it: open the rings of a set, fill them, close and sort them. */
static void gather(int ours, int wet, int dry)
{
    struct world *w = worlds + ours;
    memcpy(SCENE_RINGS, w->rings, sizeof w->rings);
    float *box = (float *)GROUND_BOUNDS;
    for (int i = 0; i < 8; i++)
        box[i] = i % 4 == 3 ? 1 : i < 4 ? 1e10f : -1e10f;
    for (int i = 0; i < 6; i++) {
        struct ground_ring *r = ground_ring(GROUND_SET, i);
        struct ground_buffer *g = r->buffer;
        if (ours)
            ring_lock(g->buffer, 0, g->size, (void **)&r->base, 0);
        else
            r->base = ((struct buffer *)g->buffer)->bytes;
        r->end = r->base + room, r->last = 0, r->next = r->base;
        r->cursor = r->commands, r->limit = r->commands + limit;
    }
    if (wet)
        water();
    for (int layer = 0; layer < 3 && dry; layer++) {
        struct frame f = {.arg = {layer, 7}};
        if (!ours || !ground_layers(&f))
            ((u32 (*)(u32, u32))0x5225D0)(layer, 7);
    }
    for (int i = 0; i < 6; i++) {
        struct ground_ring *r = ground_ring(GROUND_SET, i);
        if (!r->base)
            continue;
        if (ours)
            sent++, ring_unlock(((struct ground_buffer *)r->buffer)->buffer);
        r->base = r->end = r->last = r->next = 0;
        ((void (*)(void *, void *, u32))0x5BF240)(r->commands, r->cursor, r->cursor - r->commands);
    }
    memcpy(w->box, box, sizeof w->box);
    memcpy(w->rings, SCENE_RINGS, sizeof w->rings);
}

/* Whether a draw of the set shows the same in both worlds. */
static int same(void)
{
    if (memcmp(worlds[0].box, worlds[1].box, sizeof worlds[0].box))
        return 0;
    for (int i = 0; i < 6; i++) {
        const struct ground_ring *a = worlds[0].rings + GROUND_SET + 3 * i, *b = worlds[1].rings + GROUND_SET + 3 * i;
        u32 n = a->cursor - a->commands;
        const struct ground_buffer *left = a->buffer, *right = b->buffer;
        if (n != b->cursor - b->commands || memcmp(a->commands, b->commands, n * sizeof *a->commands)
            || memcmp(((struct buffer *)left->buffer)->bytes, ((struct buffer *)right->buffer)->bytes, n * GROUND_QUAD_BYTES))
            return 0;
    }
    return 1;
}

static void make_stage(void)
{
    for (int i = 0; i < STRIDE * STRIDE; i++) {
        struct terrain_cell c = {below(9), below(6000) - 3000, {below(TILES), 0xffff, 0xffff}, below(10) | (below(2) << 7), below(256)};
        if (below(4) == 0)
            c.tile[1] = below(TILES);
        if (below(30) == 0)
            c.tile[2] = below(TILES);
        cells[i] = c;
    }
}

/* A wedge of cells in view, a hole in it where the mask has a bit. */
static void look(u32 view, int spread)
{
    u8 *rect = (u8 *)0xC0FAF0 + 4 * view;
    u32 (*grid)[4] = (void *)(VISIBILITY_GRID + 0x600 * view);
    rect[0] = below(WIDTH - 97), rect[1] = below(WIDTH - 97), rect[2] = rect[0] + 60 + below(37), rect[3] = rect[1] + 96;
    memset(grid, 0, 0x600);
    for (int z = 0; z < 96; z++)
        for (int x = 0; x < 96; x++)
            if (abs(x - 48) <= z * spread / 100 + 2)
                grid[z][x / 32] |= 1u << (x & 31);
}

enum { GATHERS = 2000 };
int main(void)
{
    DWORD was;
    static const u16 word = 0x007f;
    static u8 records[0x26 * 4];
    FILE *image = fopen("game.bin", "rb");
    if (!image || (u32)game > 0x400000 || !VirtualProtect((void *)0x400000, 0x101a000, PAGE_EXECUTE_READWRITE, &was)
        || !fread((void *)0x400000, 1, 0x101a000, image))
        return 1;
    EDITS
    for (int i = 0; i < 36; i++) {
        struct world *w = worlds + i / 18;
        w->buffer[i % 18] = (struct buffer){methods, calloc(1, GROUND_RING_ROOM)};
        w->record[i % 18] = (struct ground_buffer){.buffer = w->buffer + i % 18, .size = GROUND_RING_ROOM};
        w->rings[i % 18] = (struct ground_ring){.buffer = w->record + i % 18, .commands = calloc(GROUND_CELLS, 16)};
    }
    u8(*uvs)[8] = malloc(256 * 8);
    float(*colours)[4] = malloc(COLOURS * 16);
    cells = malloc(STRIDE * STRIDE * sizeof *cells), tiles = malloc(TILES * sizeof *tiles);
    for (int i = 0; i < TILES; i++)
        tiles[i] = (struct terrain_tile){below(28), below(256), {below(COLOURS), below(COLOURS), below(COLOURS), below(COLOURS)}};
    for (int i = 0; i < 256 * 8; i++)
        uvs[0][i] = below(256);
    for (int i = 0; i < COLOURS * 4; i++)
        colours[0][i] = i % 4 == 3 ? below(13500) / 100.f : below(40000) / 100.f - 40;
    make_stage();
    AT(u8, 0xC25960) = AT(u8, 0xC25961) = WIDTH;
    AT(void *, 0xC25910) = cells, AT(void *, 0xC25928) = tiles, AT(void *, 0xC2592C) = uvs, AT(void *, 0xC25930) = colours;
    AT(u8 *, 0x9C8FC4) = records, AT(u32, 0x801AA0) = 1;
    /* The scene is built, so its getter 0x5B5880 only returns it. */
    AT(u32, 0xC8F03C) |= 1;
    AT(u32, 0x1413110) = 1;
    float *tints = (float *)0xC0F970;
    for (int i = 0; i < 80; i++)
        tints[i] = below(1300) / 1000.f;
    look(0, 40), look(1, 25);
    ground_stage(1);
    __asm__ volatile("fldcw %0" : : "m"(word));
    static int differ[KINDS], seen[KINDS];
    /* lost: the set's last tiles never reached our card, or a Reset dropped them. */
    int resent = 0, still = 0, looks = 1, held[GROUND_SETS] = {0}, lost[GROUND_SETS] = {1, 1, 1};
    for (int i = 0; i < GATHERS; i++) {
        static const u8 kinds[] = {0, 0x25, 0x24, 0x8a}, stages[] = {0, 3, 5, 0x4e, 0x39, 0x4c, 1};
        int kind = i % 5 ? STILL : below(NO_GATHER), wet = 0, dry = 1;
        u32 view = AT(u32, 0xC0F7EC), x = below(96), y = 40 + below(56);
        switch (kind) {
        case CELL: AT(u32, VISIBILITY_GRID + 0x600 * view + 16 * y + 4 * (x / 32)) ^= 1u << (x & 31); break;
        case CUT: look(view, 10 + below(50)); break;
        case TINT: tints[40 * view + below(40)] = below(1300) / 1000.f; break;
        case HOLE: for (int j = 0; j < 300; j++) AT(u8, 0xC0FB10 + 5 * 0x1e90 * view + below(0x1e90)) ^= 1 << below(8); break;
        case VIEW: AT(u32, 0xC0F7EC) ^= 1; break;
        case WATER: wet = 1; break;
        case WATER_ALONE: wet = 1, dry = 0; break;
        case NO_GROUND: dry = 0; break;
        case FULL: room = (1 + below(300)) * GROUND_QUAD_BYTES; look(view, 60); break;
        case COMMANDS: limit = 1 + below(300); look(view, 60); break;
        case STAGE: make_stage(), records[0x28] = kinds[below(4)], ground_stage(1); break;
        case LEFT_OUT: AT(u32, 0x801AA4) = stages[below(7)], AT(u32, 0xC25878) = below(3) ? 0 : 1 + below(27); break;
        case RESET: for (int j = 0; j < 18; j++) memset(worlds[1].buffer[j].bytes, 0x55, 4096); ground_release(), lost[0] = lost[1] = lost[2] = 1; break;
        case REFUSED: look(view, 30); refuse = 1; break;
        }
        looks += i % 5 < 2;
        if (kind == STAGE || kind == RESET)
            held[0] = held[1] = held[2] = 0;
        sent = 0;
        gather(0, wet, dry), gather(1, wet, dry);
        lost[GROUND_SET] = refuse;
        if (!refuse)
            seen[kind]++, differ[kind] += !same();
        still += held[GROUND_SET] == looks, resent += held[GROUND_SET] == looks && sent;
        held[GROUND_SET] = looks;
        if (kind == FULL || kind == COMMANDS)
            look(AT(u32, 0xC0F7EC), 30);
        refuse = 0, room = BLOCK, limit = GROUND_CELLS;
        /* A gather that no draw follows leaves the game at the same set. */
        if (below(4))
            GROUND_SET = (GROUND_SET + 1) % GROUND_SETS;
        /* The fade that ends the battle scene draws without a gather (state 8 of 0x4B0600). */
        for (int draws = below(8) ? 0 : 1 + below(5); draws; draws--) {
            if (!lost[GROUND_SET])
                seen[NO_GATHER]++, differ[NO_GATHER] += !same();
            GROUND_SET = (GROUND_SET + 1) % GROUND_SETS;
        }
    }
    static const char *const names[] = {NAMES};
    for (int i = 0; i < KINDS; i++)
        if (differ[i] || (!seen[i] && i != REFUSED))
            printf("%s: %d of %d gathers differ\n", names[i], differ[i], seen[i]);
    printf("still views sent again: %d of %d\n", resent, still);
    u32 view = AT(u32, 0xC0F7EC);
    memcpy((u8 *)0xC0FAF0 + 4 * view, (u8[]){0, 0, 60, 200}, 4);
    memset((u8 *)VISIBILITY_GRID + 0x600 * view, 0, 0x600), memset((u8 *)0xC0FB10 + 5 * 0x1e90 * view, 0x33, 0x1e90);
    gather(1, 0, 1);
    int past = 0;
    for (int i = 0; i < 6; i++)
        past += ground_ring(GROUND_SET, i)->cursor - ground_ring(GROUND_SET, i)->commands;
    printf("tiles past the edge: %d\n", past);
    return 0;
}
'''
KINDS = ("STILL", "CELL", "CUT", "TINT", "HOLE", "VIEW", "WATER", "WATER_ALONE", "NO_GROUND", "FULL", "COMMANDS", "STAGE",
         "LEFT_OUT", "RESET", "REFUSED", "NO_GATHER")


@pytest.mark.linux_only("runs the stock code and the runtime's through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_the_ground_has_the_tiles_the_game_gives_it_and_a_still_view_is_not_sent_again(tmp_path, wine_prefix):
    """Bugs: a swapped corner, a turned tile, a colour or height of another cell, a cell under the mask or a texture the
    stage leaves out is drawn; a full ring stops another layer; the box misses a tile; tiles of an older view, light,
    stage or device are kept, or ones that water wrote over or that never reached the card; a set that holds the view is
    sorted and sent again; a draw without a gather finds a set emptied or refilled for another; a window too high for
    the grid, from a camera past the map's edge, shows tiles by the bits that follow it."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    stock = exe.read_bytes()
    image = bytearray(0x101A000)
    for section in pe.layout(stock)["sections"]:
        raw = stock[section["raw"]:section["raw"] + section["raw_size"]]
        image[section["rva"]:section["rva"] + len(raw)] = raw
    (tmp_path / "game.bin").write_bytes(image)
    edits = "\n".join(f'memcpy((void *){va:#x}, (const u8[]){{{",".join(map(str, after))}}}, {len(after)});'
                      for va, _, after in DRAW_DISTANCE)
    source = PROGRAM.replace("EDITS", edits)
    for word, name in (("GRID_AT", "VISIBILITY_GRID"), ("LIMITS_AT", "VISIBILITY_LIMITS"), ("ROOM_BYTES", "GROUND_RING_ROOM")):
        source = source.replace(word, hex(layout.DEFINES[name]))
    source = source.replace("enum { GATHERS", f"enum {{ {', '.join(KINDS)}, KINDS }};\nenum {{ GATHERS")
    (tmp_path / "ground.c").write_text(source.replace("NAMES", ", ".join(f'"{kind}"' for kind in KINDS)), encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=gnu11", "-O2", "-w", "-Wl,--image-base,0x300000",
                    "-Wl,--disable-dynamicbase", "-I", str(layout.C_SOURCE.parent), "ground.c", "-o", "ground.exe"],
                   cwd=tmp_path, check=True)
    env = wine_prefix("winedbg.exe=d;mscoree,mshtml=")
    done = subprocess.run(["wine", "ground.exe"], cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=120)
    assert re.fullmatch(r"still views sent again: 0 of [1-9]\d\d\s+tiles past the edge: 0\s*", done.stdout), done.stdout
