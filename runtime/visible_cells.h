#include <emmintrin.h>
#include <string.h>

#define CELL_WORDS 4
#define CELL_SIZE 500.0f
#define VISIBLE_ROWS 96
#define MAP_WIDTH (*(const u8 *)0xC25960)
#define SEEN_OBJECTS ((u8 *)0x9B4280)
#define COVER_BYTES 0x1E90
#define COVER_WIDTH 250

/** A view's window of the grid map, in cells; right and bottom lie past it. */
struct cell_rect {
    u8 left, top, right, bottom;
};
/** Bit n of row y is the ground cell (left + n, top + y) of the view's cell_rect. */
typedef u32 cell_row[CELL_WORDS];

/** The grid map's cells, 20 bytes each: +0 the first link of its stage objects (0x5232F0), +4 the height of its near
    corner as an s16 (0x52412D). */
static const u8 *map_cell(int x, int y)
{
    return *(const u8 **)0xC25910 + ((MAP_WIDTH + 1) * y + x) * 20;
}

/** Whether the grid can hold a view's window. When the camera is past an edge of the map, 0x524780 stores one that
    ends before it starts, or that spans the map, as its corners are bytes. 0x5235C0 then marks cells far outside the
    grid. */
static int window_in_grid(const struct cell_rect *rect)
{
    int columns = rect->right - rect->left, rows = rect->bottom - rect->top;
    return columns >= 2 && columns <= VISIBLE_ROWS && rows >= 1 && rows <= VISIBLE_ROWS;
}

static void mark_view_corners(u32 *grid, const struct cell_rect *rect, const float *camera)
{
    u32 corners = 0x5235C0;
    __asm__ volatile("pushl %2; pushl %3; call *%0; addl $8, %%esp" : "+a"(corners), "+S"(grid)
                     : "D"(rect), "b"(camera) : "ecx", "st", GAME_CALL_CLOBBERS);
}

/** Marks each cell whose far corner lies in the view, and its three neighbours, then the cells around the camera, as
    0x524080 does, or as 0x524220 does when flat is not NULL and gives the height. Each operation is the stock one in
    the stock order, at the single precision of the game thread, so every comparison comes out the same. */
__attribute__((target("sse2"))) static void mark_cells(cell_row *grid, const struct cell_rect *rect,
                                                       const float *camera, const float *flat, int wide)
{
    enum { ACROSS, DEPTH, REACH, AXES };
    static const u8 column[AXES] = {0, 2, 3};
    const float *view = camera + 0x140 / 4;
    int columns = rect->right - 1 - rect->left, rows = rect->bottom - 1 - rect->top;
    const __m128 size = _mm_castsi128_ps(_mm_set1_epi32(0x7fffffff));
    const __m128 cell_size_v = _mm_castsi128_ps(_mm_set1_epi32(0x43fa0000));
    const __m128 wide_scale = _mm_castsi128_ps(_mm_set1_epi32(0x3fc00000));
    __m128 vx[AXES], vh[AXES], vz[AXES], vw[AXES];
    __m128 by_x[VISIBLE_ROWS / 4][AXES];
    if (!window_in_grid(rect))
        return;
    for (int k = 0; k < AXES; k++) {
        __m128 t;
        t = _mm_load_ss(view + column[k]);
        vx[k] = _mm_shuffle_ps(t, t, 0);
        t = _mm_load_ss(view + column[k] + 4);
        vh[k] = _mm_shuffle_ps(t, t, 0);
        t = _mm_load_ss(view + column[k] + 8);
        vz[k] = _mm_shuffle_ps(t, t, 0);
        t = _mm_load_ss(view + column[k] + 12);
        vw[k] = _mm_shuffle_ps(t, t, 0);
    }
    __m128 flat_h = flat ? _mm_shuffle_ps(_mm_load_ss(flat), _mm_load_ss(flat), 0) : _mm_setzero_ps();
    for (int c = 0; c < columns; c += 4) {
        __m128i n = _mm_add_epi32(_mm_set1_epi32(rect->left + c), _mm_setr_epi32(1, 2, 3, 4));
        __m128 x = _mm_mul_ps(_mm_cvtepi32_ps(n), cell_size_v);
        for (int k = 0; k < AXES; k++)
            by_x[c / 4][k] = _mm_mul_ps(x, vx[k]);
    }
    const u8 *row_height = map_cell(rect->left + 1, rect->top + 1) + 4;
    int row_stride = (MAP_WIDTH + 1) * 20;
    for (int y = 0; y < rows; y++, row_height += row_stride) {
        const u8 *height = row_height;
        __m128 zs = _mm_mul_ss(_mm_cvtsi32_ss(_mm_setzero_ps(), rect->top + y + 1), cell_size_v);
        const __m128 z = _mm_shuffle_ps(zs, zs, 0);
        __m128 by_z[AXES];
        cell_row hit = {0};
        for (int k = 0; k < AXES; k++)
            by_z[k] = _mm_mul_ps(z, vz[k]);
        for (int c = 0; c < columns; c += 4, height += 80) {
            __m128 h, at[AXES];
            if (flat)
                h = flat_h;
            else
                h = _mm_cvtepi32_ps(_mm_setr_epi32(*(const short *)height, *(const short *)(height + 20),
                                                   *(const short *)(height + 40), *(const short *)(height + 60)));
            for (int k = 0; k < AXES; k++) {
                __m128 by_h = _mm_mul_ps(h, vh[k]);
                at[k] = _mm_add_ps(_mm_add_ps(_mm_add_ps(by_x[c / 4][k], by_h), by_z[k]), vw[k]);
            }
            if (wide)
                at[REACH] = _mm_mul_ps(at[REACH], wide_scale);
            __m128 in = _mm_and_ps(_mm_cmplt_ps(_mm_and_ps(at[ACROSS], size), at[REACH]),
                                   _mm_cmplt_ps(_mm_and_ps(at[DEPTH], size), at[REACH]));
            hit[c / 32] |= (u32)_mm_movemask_ps(in) << c % 32;
        }
        hit[columns / 32] &= (1u << columns % 32) - 1;
        for (int w = 0; w < CELL_WORDS; w++) {
            u32 pair = hit[w] | hit[w] << 1 | (w ? hit[w - 1] >> 31 : 0);
            grid[y][w] |= pair;
            grid[y + 1][w] |= pair;
        }
    }
    mark_view_corners(*grid, rect, camera);
}

__attribute__((regparm(3), force_align_arg_pointer, used)) static void
mark_ground_cells(cell_row *grid, const struct cell_rect *rect, const float *camera)
{
    u8 kind = *(const u8 *)(*(const u32 *)0x9C8FC4 + *(const u32 *)0x801AA0 * 0x26 + 2);
    mark_cells(grid, rect, camera, NULL, kind == 0x24 || kind == 0x79);
}

__attribute__((regparm(3), force_align_arg_pointer, used)) static void
mark_flat_cells(cell_row *grid, const struct cell_rect *rect, const float *camera, float height)
{
    mark_cells(grid, rect, camera, &height, 0);
}

/** Takes the place of 0x524080: grid in eax, rectangle in edi, (camera). */
__attribute__((naked)) static void ground_cells_entry(void)
{
    __asm__("movl 4(%%esp), %%ecx; movl %%edi, %%edx; jmp %P0" : : "i"(mark_ground_cells));
}

/** Takes the place of 0x524220: grid in eax, rectangle in edi, (camera, height). */
__attribute__((naked)) static void flat_cells_entry(void)
{
    __asm__("movl 4(%%esp), %%ecx; movl %%edi, %%edx; pushl 8(%%esp); call %P0; addl $4, %%esp; ret"
            : : "i"(mark_flat_cells));
}

/** 0x4C9BD0 draws a stage object, or leaves it out: its number in eax, (keep_fade). */
static void draw_stage_object(u32 object, u32 keep_fade)
{
    __asm__ volatile("pushl %1; call *%2; addl $4, %%esp" : "+a"(object) : "r"(keep_fade), "r"(0x4C9BD0)
                     : "ecx", "st", GAME_CALL_CLOBBERS);
}

/** Draws the stage objects of a map cell that no cell has drawn yet in this pass, as 0x4C9F30 does. */
static void draw_cell_objects(const u8 *cell, u32 view, u32 keep_fade)
{
    struct link {
        u32 object;
        const struct link *next;
    };
    const u8 *hidden = *(const u8 **)0x9B4780;
    for (const struct link *n = *(const struct link *const *)cell; n; n = n->next) {
        u8 bit = 1 << n->object % 8, *seen = SEEN_OBJECTS + n->object / 8;
        if (*seen & bit)
            continue;
        *seen |= bit;
        u32 at = n->object * 2 + view;
        if (!(hidden[at / 8] >> at % 8 & 1))
            draw_stage_object(n->object, keep_fade);
    }
}

/** Takes the place of 0x4CA0E0: draws the stage objects of the visible cells that nothing covers, each once, from the
    far end of the view to the near one. The order is the stock one: it decides which packets draw first. */
__attribute__((force_align_arg_pointer)) static void draw_visible_objects(u32 keep_fade)
{
    u32 view = *(const u32 *)0xC0F7EC;
    const struct cell_rect *rect = (const struct cell_rect *)0xC0FAF0 + view;
    const cell_row *grid = (const cell_row *)VISIBILITY_GRID + view * VISIBLE_ROWS;
    const u8 *covered = (const u8 *)0xC0FB10 + view * 5 * COVER_BYTES;
    const float *facing = (const float *)(*(const u32 *)0x9D1270 + 0x1E0);
    int columns = rect->right - rect->left, rows = rect->bottom - rect->top;
    int left_first = facing[0] < 0, top_first = facing[2] < 0;
    if (!window_in_grid(rect))
        return;
    cell_row col_mask;
    for (int w = 0; w < CELL_WORDS; w++) {
        int left = columns - 32 * w;
        col_mask[w] = left <= 0 ? 0 : (left < 32 ? (1u << left) - 1 : ~0u);
    }
    int row_step = (MAP_WIDTH + 1) * 20;
    const u8 *row = map_cell(rect->left, rect->top + (top_first ? 0 : rows - 1));
    int row_delta = top_first ? row_step : -row_step;
    for (int i = 0; i < rows; i++, row += row_delta) {
        int y = top_first ? i : rows - 1 - i;
        u32 any = 0;
        cell_row cells;
        for (int w = 0; w < CELL_WORDS; w++) {
            cells[w] = grid[y][w] & col_mask[w];
            any |= cells[w];
        }
        if (!any)
            continue;
        u32 row_first = (u32)(rect->top + y) * COVER_WIDTH + rect->left;
        for (int w = 0; w < CELL_WORDS; w++) {
            if (cells[w]) {
                u32 first = row_first + 32u * (u32)w;
                unsigned long long bits;
                memcpy(&bits, covered + first / 8, sizeof bits);
                cells[w] &= ~(u32)(bits >> first % 8);
            }
        }
        for (int k = 0; k < CELL_WORDS; k++) {
            int w = left_first ? k : CELL_WORDS - 1 - k;
            while (cells[w]) {
                int n = left_first ? __builtin_ctz(cells[w]) : 31 - __builtin_clz(cells[w]);
                cells[w] &= ~(1u << n);
                draw_cell_objects(row + (32 * w + n) * 20, view, keep_fade);
            }
        }
    }
}
