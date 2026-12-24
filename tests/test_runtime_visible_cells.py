"""The runtime's marking of the visible ground cells, and its walk of their stage objects, beside the stock code they
stand in for."""

import os
import re

import pytest

from stock_image import LOAD_IMAGE, c_edits, c_functions, run_in_stock_image
from wozmod.runtime import layout
from wozmod.runtime.draw_distance import DRAW_DISTANCE

PROGRAM = LOAD_IMAGE + r'''
#include <math.h>
DEFINES
#include "visible_cells.h"
INSTALL

static u32 seed = 1;
static u32 below(u32 n) { return seed ^= seed << 13, seed ^= seed >> 17, seed ^= seed << 5, seed % n; }
static float within(float low, float high) { return low + (high - low) * (below(1 << 24) / (float)(1 << 24)); }
static int least(int a, int b) { return a < b ? a : b; }

/* Calls a function that takes its first two arguments in eax and edi. Returns whether it keeps the registers that its
   callers count on, and the stack. */
u32 call_eax, call_edi, call_first, call_second, call_at, call_kept;
__attribute__((naked, noinline)) static void call_with_registers(void)
{
    __asm__("pushal; movl _call_eax, %eax; movl _call_edi, %edi; movl $0x1111, %ebx; movl $0x2222, %esi; movl %esp, %ebp;"
            "pushl _call_second; pushl _call_first; call *_call_at; addl $8, %esp; subl %esp, %ebp; subl $0x1111, %ebx;"
            "subl $0x2222, %esi; subl _call_edi, %edi; orl %ebx, %ebp; orl %esi, %ebp; orl %edi, %ebp;"
            "movl %ebp, _call_kept; popal; ret");
}
static int marked(u32 at, void *grid, const u8 *rect, const float *camera, float height)
{
    call_at = at, call_eax = (u32)grid, call_edi = (u32)rect, call_first = (u32)camera;
    memcpy(&call_second, &height, 4);
    call_with_registers();
    return !call_kept;
}

enum { SIDE = 250, STOCK_SIDE = 31, WIDEST = 93 };
static float camera[0x90];
/* A window of the map, in one of three as small as the stock game's. 0x5235C0 needs two cells each way. */
static void place_window(u8 *rect, int i)
{
    int widest = i % 3 ? WIDEST : STOCK_SIDE, columns = 2 + below(widest - 1), rows = 2 + below(widest - 1);
    if (i % 4 == 0)
        columns = rows = widest;
    rect[0] = below(SIDE + 1 - columns), rect[1] = below(SIDE + 1 - rows);
    rect[2] = rect[0] + columns, rect[3] = rect[1] + rows;
}
/* A camera over the window that looks along the ground or down on it, with the game's near and far planes. One in four
   has the view's side or far edge within a rounding of every cell. */
static void place_camera(const u8 *rect, int i)
{
    float yaw = within(0, 6.28f), pitch = within(.02f, 1), zoom = within(1, 2.5f), near_plane = 32, far_plane = 45000;
    float at[3] = {within(rect[0], rect[2]) * 500, within(300, 3500), within(rect[1], rect[3]) * 500};
    float axes[3][3] = {{sinf(yaw), 0, -cosf(yaw)},
                        {cosf(yaw) * sinf(pitch), cosf(pitch), sinf(yaw) * sinf(pitch)},
                        {cosf(yaw) * cosf(pitch), -sinf(pitch), sinf(yaw) * cosf(pitch)}};
    float *m = camera + 0x140 / 4, along = (far_plane + near_plane) / (far_plane - near_plane);
    for (int row = 0; row < 4; row++) {
        float to[3];
        for (int k = 0; k < 3; k++)
            to[k] = row < 3 ? axes[k][row] : -(axes[k][0] * at[0] + axes[k][1] * at[1] + axes[k][2] * at[2]);
        m[4 * row] = to[0] * zoom, m[4 * row + 1] = to[1] * zoom * 1.7f, m[4 * row + 3] = to[2];
        m[4 * row + 2] = to[2] * along - (row == 3) * 2 * near_plane * far_plane / (far_plane - near_plane);
    }
    if (i / 6 % 4 == 0) {
        int edge = i / 288 % 2 * 2;
        for (int row = 0; row < 4; row++)
            m[4 * row + edge] = m[4 * row + 3];
        ((u32 *)m)[4 * (i / 24 % 4) + edge] += i / 96 % 3 - 1;
    }
    memcpy(camera + 0x1c0 / 4, at, sizeof at), memcpy(camera + 0x1e0 / 4, axes[2], sizeof axes[2]);
}

struct marks {
    u32 grid[97][4], x87, kept;
};
/* Marks case number i. The stock code marks at most 32 columns, so it goes over the window in pieces, and its call for
   the camera's own corners comes last, on the whole window. */
static void mark_case(int i, int ours, struct marks *seen)
{
    static u8 stages[2 * 0x26];
    u8 rect[4], *corners = (u8 *)0x5235c0, first = *corners;
    u32 at = i & 1 ? 0x524220 : 0x524080;
    seed = i + 1, below(1), below(1);
    place_window(rect, i), place_camera(rect, i);
    float height = within(-3000, 3000);
    *(u8 **)0x9c8fc4 = stages, *(u32 *)0x801aa0 = 1, stages[0x26 + 2] = "\x01\x24\x79"[i / 2 % 3];
    memset(seen, 0, sizeof *seen);
    if (ours)
        seen->kept = marked(at, seen->grid, rect, camera, height);
    else {
        *corners = 0xc3, seen->kept = 1;
        for (int y = rect[1]; y < rect[3] - 1; y++)
            for (int x = rect[0]; x < rect[2] - 1; x += STOCK_SIDE - 1) {
                u8 piece[4] = {x, y, least(x + STOCK_SIDE, rect[2]), y + 2};
                u32 rows[2] = {0}, word = (x - rect[0]) / 32, bit = (x - rect[0]) % 32;
                seen->kept &= marked(at, rows, piece, camera, height);
                for (int r = 0; r < 2; r++) {
                    unsigned long long bits = (unsigned long long)rows[r] << bit;
                    seen->grid[y - rect[1] + r][word] |= (u32)bits;
                    if (bits >> 32)
                        seen->grid[y - rect[1] + r][word + 1] |= (u32)(bits >> 32);
                }
            }
        *corners = first;
        mark_view_corners(seen->grid[0], (const struct cell_rect *)rect, camera);
    }
    seen->x87 = x87();
}

/* How many windows of a camera past the edge of the map (no columns or rows, or more than the grid has) leave a mark. */
static int marks_past_the_edge(void)
{
    static const u8 windows[][4] = {{0, 9, 0, 40}, {0, 9, 1, 40}, {200, 9, 180, 40}, {9, 200, 40, 180}, {9, 40, 40, 40},
                                    {7, 9, 250, 40}, {9, 7, 40, 250}};
    static u32 around[300][4];
    int left = 0;
    for (int i = 0; i < 2 * (sizeof windows / 4); i++) {
        place_camera(windows[i / 2], 7);
        memset(around, 0, sizeof around);
        marked(i & 1 ? 0x524220 : 0x524080, around[20], windows[i / 2], camera, 0);
        for (int n = 0; n < 1200; n++)
            if (around[n / 4][n % 4]) {
                left++;
                break;
            }
    }
    return left;
}

enum { OBJECTS = 900 };
struct object_link {
    u32 object;
    struct object_link *next;
};
struct walk {
    u32 count, drawn[2 * OBJECTS + 2], x87;
    u8 seen[0x500];
};
static struct walk *walk;
/* Stands in for 0x4C9BD0, and like it changes eax, ecx and edx. */
__attribute__((cdecl, used)) static void note_object(u32 object, u32 keep_fade)
{
    if (walk->count < OBJECTS)
        walk->drawn[2 * walk->count] = object, walk->drawn[2 * walk->count + 1] = keep_fade;
    walk->count++;
}
__attribute__((naked)) static void drawn_object(void)
{
    __asm__("pushl 4(%esp); pushl %eax; call _note_object; addl $8, %esp; orl $-1, %eax; movl %eax, %ecx; movl %eax, %edx; ret");
}
static void make_map(void)
{
    u8 *map = calloc(SIDE + 2, (SIDE + 1) * 20);
    struct object_link *link = calloc(SIDE * SIDE * 2, sizeof *link);
    *(u8 **)0xc25910 = map, *(u8 *)0xc25960 = *(u8 *)0xc25961 = SIDE;
    for (int y = 0; y <= SIDE; y++)
        for (int x = 0; x <= SIDE; x++) {
            u8 *cell = map + (y * (SIDE + 1) + x) * 20;
            *(short *)(cell + 4) = (int)below(3400) - 400;
            for (int n = x < SIDE && y < SIDE ? below(3) : 0; n; n--) {
                link->object = (y / 9 * 28 + x / 9 + below(2)) % OBJECTS, link->next = *(void **)cell;
                *(struct object_link **)cell = link++;
            }
        }
}
/* Draws case number i. The stock grid is 32 cells square, so the stock code goes over a larger window in pieces of a
   row, in the order that it takes the cells of a small one. */
static void draw_case(int i, int ours, struct walk *seen)
{
    static const float facings[] = {1, -1, 0, -0.0f, .25f, -.25f};
    static u8 hidden[OBJECTS];
    static u32 grid[96][4];
    u32 view = i >> 1 & 1;
    u8 rect[4], *window = (u8 *)0xc0faf0 + 4 * view, *covered = (u8 *)0xc0fb10 + view * 5 * 0x1e90;
    seed = i + 1, below(1), below(1);
    place_window(rect, i);
    camera[0x1e0 / 4] = facings[below(6)], camera[0x1e8 / 4] = facings[below(6)];
    *(float **)0x9d1270 = camera, *(u32 *)0xc0f7ec = view, *(u8 **)0x9b4780 = hidden;
    for (int n = 0; n < sizeof hidden; n++)
        hidden[n] = i & 4 ? below(256) & below(256) : 0;
    for (int n = 0; n < 0x1e90; n++)
        covered[n] = i & 8 ? below(256) & below(256) : 0;
    for (int n = 0; n < 384; n++)
        grid[n / 4][n % 4] = i & 16 ? below(-1) & below(-1) & below(-1) : below(-1);
    memset(seen, 0, sizeof *seen), memset(SEEN_OBJECTS, 0, sizeof seen->seen);
    walk = seen;
    int columns = rect[2] - rect[0], rows = rect[3] - rect[1], keep_fade = i & 1;
    void (*draw)(u32) = (void (*)(u32))0x4ca0e0;
    if (ours) {
        memcpy((u8 *)VISIBILITY_GRID + view * sizeof grid, grid, sizeof grid), memcpy(window, rect, 4);
        draw(keep_fade);
    } else {
        int whole = columns <= STOCK_SIDE && rows <= STOCK_SIDE, tall = whole ? rows : 1;
        int left_first = camera[0x1e0 / 4] < 0, top_first = camera[0x1e8 / 4] < 0, pieces = (columns + STOCK_SIDE - 1) / STOCK_SIDE;
        for (int r = 0; r < rows; r += tall)
            for (int p = 0; p < pieces; p++) {
                int y = whole || top_first ? r : rows - 1 - r, x = (left_first ? p : pieces - 1 - p) * STOCK_SIDE;
                u8 piece[4] = {rect[0] + x, rect[1] + y, least(rect[0] + x + STOCK_SIDE, rect[2]), rect[1] + y + tall};
                memcpy(window, piece, 4);
                for (int k = 0; k < tall; k++) {
                    unsigned long long bits = grid[y + k][x / 32] | (unsigned long long)(x / 32 < 3 ? grid[y + k][x / 32 + 1] : 0) << 32;
                    ((u32 *)0x140a4c0)[32 * view + k] = bits >> x % 32 & 0x7fffffff;
                }
                draw(keep_fade);
            }
    }
    seen->x87 = x87();
    memcpy(seen->seen, SEEN_OBJECTS, sizeof seen->seen);
}

enum { MARKS = 6000, WALKS = 4000 };
int main(void)
{
    static const u16 word = 0x7f;
    struct marks(*marks)[MARKS] = calloc(2, sizeof *marks);
    struct walk(*walks)[WALKS] = calloc(2, sizeof *walks);
    if (!marks || !walks || !load_image())
        return 1;
    __asm__ volatile("fldcw %0" : : "m"(word));
    EDITS
    make_map();
    replace_function(0x4c9bd0, drawn_object);
    for (int ours = 0; ours < 2; ours++) {
        for (int i = 0; i < MARKS; i++)
            mark_case(i, ours, &marks[ours][i]);
        for (int i = 0; i < WALKS; i++)
            draw_case(i, ours, &walks[ours][i]);
        if (!ours) {
            memset((void *)0x524080, 0xcc, 0x52421c - 0x524080), memset((void *)0x524220, 0xcc, 0x524343 - 0x524220);
            memset((void *)0x4ca0e0, 0xcc, 0x4ca395 - 0x4ca0e0);
            visible_cells_install();
        }
    }
    int differ[3] = {0}, cells = 0, drawn = 0;
    for (int i = 0; i < MARKS; i++) {
        differ[i & 1] += !!memcmp(&marks[0][i], &marks[1][i], sizeof **marks);
        for (int n = 0; n < 388; n++)
            cells += __builtin_popcount(marks[0][i].grid[n / 4][n % 4]);
    }
    for (int i = 0; i < WALKS; i++)
        differ[2] += !!memcmp(&walks[0][i], &walks[1][i], sizeof **walks), drawn += walks[0][i].count;
    printf("ground %d\nflat %d\nobjects %d\ncells %d\ndrawn %d\npast %d\n", differ[0], differ[1], differ[2], cells, drawn,
           marks_past_the_edge());
    return 0;
}
'''


@pytest.fixture(scope="module")
def beside_stock(tmp_path_factory, wine_prefix) -> dict[str, int]:
    """How many windows of a synthetic map come out unlike the stock code's, each run in the game's own image."""
    source = layout.C_SOURCE.with_name("distant_soldiers.h").read_text(encoding="utf-8")
    defines = "\n".join([re.search(r"^#define GAME_CALL_CLOBBERS .*$", source, re.M)[0],
                         f"#define VISIBILITY_GRID {layout.DEFINES['VISIBILITY_GRID']:#x}"])
    program = PROGRAM.replace("DEFINES", defines).replace("EDITS", c_edits(DRAW_DISTANCE)).replace(
        "INSTALL", c_functions("replace_function", "visible_cells_install"))
    seen = run_in_stock_image(tmp_path_factory.mktemp("cells"), program, wine_prefix)
    assert seen["cells"] > 1_000_000 and seen["drawn"] > 100_000
    return seen


pytestmark = [pytest.mark.linux_only("runs the stock code and the runtime's through MinGW and Wine"),
              pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")]


def test_a_camera_sees_the_ground_cells_the_game_gives_it(beside_stock):
    """Bugs: a mark at the edge of 32 cells is lost; the last cells of a window whose width is no multiple of four are
    marked or left out; the stages with a wider view lose it; a sum in another order; a cell right on the view's edge
    counts as seen; the camera's own corners are left out; a register the caller counts on changes."""
    assert beside_stock["ground"] == 0


def test_a_camera_over_ground_at_one_height_sees_the_cells_the_game_gives_it(beside_stock):
    """Bugs: the height of the map takes the place of the one given; the wider view of some stages reaches it."""
    assert beside_stock["flat"] == 0


def test_stage_objects_draw_once_each_and_in_the_order_of_the_game(beside_stock):
    """Bugs: a camera that faces along an axis takes the cells the wrong way round; a covered cell, a hidden object or
    the other player's hidden object is mixed up; an object draws twice; cells past the window's edge draw; the
    argument for fading objects is lost."""
    assert beside_stock["objects"] == 0


def test_a_camera_past_the_edge_of_the_map_marks_nothing(beside_stock):
    """Bug: the window has no cells, or more than the grid, and the marks land in other memory or overrun the stack. The
    stock code marks far outside its own grid here, so it is no guide."""
    assert beside_stock["past"] == 0
