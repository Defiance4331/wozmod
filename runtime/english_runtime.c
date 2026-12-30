#include <windows.h>
#include "shared.h"
#include "text_fit.h"
#include "format_order.h"
#include "glyph_raster.h"
#include "display_fit.h"
#include "voice_play.h"
#include "se_cutoff.h"
#include "se_resident.h"
#include "sound_headroom.h"
#include "sound_master.h"
#include "stage_duck.h"
#include "volume_curve.h"
#include "pad_buttons.h"
#include "pad_input.h"
#include "pad_map.h"
#include "pad_owner.h"
#include "prompt_hires.h"
#include "device_hooks.h"

#include "free_space.h"
#include "event_line.h"
#include "voice_slots.h"
#include "battle_log.h"
#include "weapon_slots.h"
#include "crowd.h"
#include "ring_upload.h"
#include "lip_clock.h"
#include "inflate.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

/** A method's slot in its COM interface's vtable, counted in d3d9.h. The D3D_ slots are IDirect3D9's and the BUFFER_
    slots a vertex or index buffer's; every interface starts with IUnknown's. */
enum {
    UNKNOWN_ADD_REF = 1,
    UNKNOWN_RELEASE = 2,
    D3D_GET_ADAPTER_MODE_COUNT = 6,
    D3D_ENUM_ADAPTER_MODES = 7,
    D3D_GET_ADAPTER_DISPLAY_MODE = 8,
    D3D_CREATE_DEVICE = 16,
    DEVICE_TEST_COOPERATIVE_LEVEL = 3,
    DEVICE_RESET = 16,
    DEVICE_PRESENT = 17,
    DEVICE_GET_BACK_BUFFER = 18,
    DEVICE_CREATE_TEXTURE = 23,
    DEVICE_CREATE_VERTEX_BUFFER = 26,
    DEVICE_CREATE_RENDER_TARGET = 28,
    DEVICE_CREATE_DEPTH_STENCIL_SURFACE = 29,
    DEVICE_UPDATE_TEXTURE = 31,
    DEVICE_GET_RENDER_TARGET_DATA = 32,
    DEVICE_COLOR_FILL = 35,
    DEVICE_CREATE_OFFSCREEN_PLAIN_SURFACE = 36,
    DEVICE_GET_TRANSFORM = 45,
    DEVICE_GET_RENDER_STATE = 58,
    DEVICE_GET_TEXTURE = 64,
    DEVICE_SET_TEXTURE = 65,
    DEVICE_GET_TEXTURE_STAGE_STATE = 66,
    DEVICE_GET_SAMPLER_STATE = 68,
    DEVICE_DRAW_INDEXED_PRIMITIVE = 82,
    DEVICE_GET_VERTEX_DECLARATION = 88,
    DEVICE_GET_FVF = 90,
    DEVICE_SET_VERTEX_SHADER = 92,
    DEVICE_GET_VERTEX_SHADER = 93,
    DEVICE_SET_VERTEX_SHADER_CONSTANT_F = 94,
    DEVICE_GET_VERTEX_SHADER_CONSTANT_F = 95,
    DEVICE_SET_STREAM_SOURCE = 100,
    DEVICE_GET_STREAM_SOURCE = 101,
    DEVICE_SET_PIXEL_SHADER = 107,
    DEVICE_GET_PIXEL_SHADER = 108,
    DEVICE_SET_PIXEL_SHADER_CONSTANT_F = 109,
    DEVICE_GET_PIXEL_SHADER_CONSTANT_F = 110,
    TEXTURE_LOCK_RECT = 19,
    TEXTURE_UNLOCK_RECT = 20,
    SURFACE_GET_DESC = 12,
    SURFACE_LOCK_RECT = 13,
    SURFACE_UNLOCK_RECT = 14,
    BUFFER_GET_DEVICE = 3,
    BUFFER_LOCK = 11,
    BUFFER_UNLOCK = 12
};

struct site {
    u32 va;
    u16 pops;
    u8 id, flags, len, prologue[15];
};

#define TR_U8
#include "true_rate.h"
enum { TR_OPERAND, TR_PATCH, TR_GATE };
/** A row of data/true_rate/. A gate runs code or alt by the symbol when; both lie in tr_pool, stock in tr_stock. A row
    is in place above 60 ticks a second, and with every_rate at 60 too. */
struct tr_site {
    u32 va;
    u16 len;
    u8 kind, operand, when, every_rate;
    u16 slot;
    u32 code, alt, stock;
};
struct tr_slot {
    u32 va;
    u8 f64, transform;
};

#include "enrt_data.h"
#include "report_schema.h"
#include "feature_guards.h"
#include "startup_files.h"

/** Set once every startup check passed and everything is patched. Until then the DLL only passes Direct3D through and
    the game runs as stock. */
static int wozmod_on;


static const u32 *enrt_table;


#define GAME_DRAW ((void (*)(const char *, u32, u32, u32, u32))0x54B7D0)
#define GAME_MEASURE ((u32 (*)(const char *, u32 *, u32 *))0x54BF80)
#define NAME_PART(i) (*(const char *const *)(0x6F6368 + 8 * (i)))
#define MESSAGE(i) (*(const u32 *)(0x6DE4F0 + 4 * (i)))
#define FONT_CELL ((volatile u8 *)0xC2AE0C)

#define PROMPT_DRAW 0x55DFD8
#define PROMPT_TEXT ((const char *)0xC2F1B8)
#define MESSAGE_CELL ((volatile short *)0xC2AF36)
#define MESSAGE_X (*(volatile short *)0xC2AF3A)
#define MESSAGE_WIDTH (*(volatile short *)0xC2AF40)
#define MESSAGE_HEIGHT (*(volatile short *)0xC2AF42)
#define NOTICE_BOX_WIDTH (*(volatile short *)0xC2B088)
#define NAME_FORMAT_TITLED 0x7042C8
#define NAME_FORMAT_PLAIN 0x7042E0
#define HISTORY_DRAW 0x539F9F
#define HISTORY_WIDTH LANE_HISTORY
#define WINDOWS 0xC2CF68
#define WINDOW_SIZE 0x128
#define WINDOW_MEASURE 0x54E807
/* A notice's bar is as tall as its measured text plus 34 (0x54E780) and its rows take the pitch the last draw left
   (0x550DF0), so notices must be measured and drawn at one pitch. */
#define NOTICE_DRAW 0x550F0B

#define STILL_PLATE 0x59C4B3
#define STILL_Z_PLATE 0x59A3E2
#define STILL_Z_LANE 180
#define NAME_GLYPHS ((u32 (*)(u32))0x54A0A0)
#define NARRATION_Z_COUNT 0x55E724
#define STILL_Z_COUNTS 0x5990EE, 0x5995D9

#define NARRATION_CODE 0x560870
#define NARRATION_CODE_END 0x561900
#define STILL_CODE 0x59B000
#define STILL_CODE_END 0x59D000
#define BRIEFING_COUNT 0x548C7B
#define SCENARIO_TEXT_DRAW 0x588C17
#define SCENARIO_TEXT_WIDTH LANE_SCENARIO
#define SCENARIO_TEXT_CELL 20
#define SCENARIO_TEXT_PITCH 23
#define SCENARIO_TEXT_LINES LANE_SCENARIO_LINES
#define DREAM_SUMMARY_PITCH 28
#define DREAM_SUMMARY_LINES LANE_DREAM_SUMMARY_LINES
#define DREAM_SUMMARY_DRAW 0x547673
#define DREAM_SUMMARY_WIDTH LANE_DREAM_SUMMARY
#define DREAM_SUMMARY_Y 408
#define ARMY_NAME_DRAW 0x588AC8
#define ARMY_NAME_ADVANCE 0x588AD9
#define ARMY_NAMES 0x6FB7C0
#define ARMY_GAP 34
#define ARMY_ROOM (0x380 - 2 * 0x24)

#define WEAPON_READING_DRAW 0x55BCFC
#define WEAPON_INFO_READING_DRAW 0x59536D
#define GAME_QUAD ((u32 *(*)(u32, u32, u32, u32, u32, u32, u32, u32, u32, u32, u32, u32, u32))0x5DDAB0)
#define GAME_FONT ((void (*)(u32, u32, u32))0x54C350)
#define FONT_MODE (*(volatile u32 *)0xC2AE00)
#define FONT_COLOUR (*(volatile u32 *)0xC2ADEC)
#define FONT_ALPHA (*(volatile u8 *)0xC2AE08)
#define SCREEN_W (*(volatile u32 *)0x7A4574)
#define TEXT_DEPTH (*(volatile u32 *)0xC2AE04)
#define SCREEN_H (*(volatile u32 *)0x7A4578)
#define RESOLUTION (*(volatile u8 *)0x80152D)
#define MODE_1080P 9

#define RESOLUTION_RAISED (*(volatile u8 *)0x801532)


#define BANNER_TEXT_DRAW 0x55083E
#define ARMY_TITLE_OUTLINE 0x536742
#define ARMY_TITLE 0x536785
#define BANNER_NAME_DRAW 0x550874
#define BANNER_TEXT_CELL 22
#define CAPTION_WIDTH LANE_CAPTION


#define PAD_PROMPTS (*(volatile u8 *)0x1413FEC)


static u32 inner;
static const u32 windows[2][2] = LANE_WINDOWS;
/* The strategy cut-in draws its phrase in window 1 too: 0x4F4CB0 sets this flag first, and 0x54F2F0 then draws a
   full-width strip with the phrase from x 300 instead of the box. */
#define CUTIN (*(volatile u8 *)0xC2B8BD)

/** Window slot's (1 or 2) wrap in 24-cell px (column 0) or drawn width (column 1). */
static u32 window_width(u32 slot, u32 column)
{
    return slot == 1 && CUTIN ? LANE_CUTIN : windows[slot - 1][column];
}

static const int squish = 1;
static struct text_fit active_fit = {1.0, 0.0};
static double fit_anchor;
static u32 caption_run_width;
static u32 banner_width;

static u32 fnv(const u8 *s)
{
    u32 h = 2166136261u;
    while (*s)
        h = (h ^ *s++) * 16777619u;
    return h;
}

static int same(const u8 *a, const u8 *b)
{
    while (*a && *a == *b)
        a++, b++;
    return *a == *b;
}

static u32 len(const char *s)
{
    u32 n = 0;
    while (s[n])
        n++;
    return n;
}

static char *copy(char *d, const char *s)
{
    while ((*d = *s++))
        d++;
    return d;
}

const char *enrt_translate(const char *s)
{
    const u8 *base = (const u8 *)enrt_table;
    u32 mask = enrt_table[0], h = fnv((const u8 *)s), i = h;
    for (;; i++) {
        const u32 *slot = &enrt_table[2 + 3 * (i & mask)];
        if (!slot[1])
            return s;
        if (slot[0] == h && same(base + slot[1], (const u8 *)s)) {
            static char safe[4][512];
            static u32 next;
            const char *en = (const char *)(base + slot[2]);
            const char *kept = text_drop_bad_icons(en, safe[next & 3], sizeof safe[0]);
            next += kept != en;
            return kept;
        }
    }
}


struct frame {
    u32 edi, esi, ebp, esp, ebx, edx, ecx, eax, ret, arg[];
};

static char *put_hex(char *p, u32 v, int digits)
{
    static const char hex[] = "0123456789abcdef";
    while (digits--)
        *p++ = hex[v >> 4 * digits & 15];
    return p;
}

#ifdef ENRT_LOG
static void *log_file = (void *)-1;
static volatile long log_lock;
static u32 seen[1 << 16];


static int log_begin(u32 h)
{
    u32 i;
    if (!h)
        h = 1;
    while (InterlockedExchange(&log_lock, 1))
        ;
    for (i = h;; i++) {
        u32 *slot = &seen[i & 0xffff];
        if (*slot == h || i - h == 64)
            return 0;
        if (!*slot) {
            *slot = h;
            break;
        }
    }
    if (log_file == (void *)-1)
        log_file = CreateFileA("enrt_log.txt", 0x40000000, 1, 0, 2, 0x80, 0);
    return 1;
}

static void log_end(const char *line, const char *end)
{
    DWORD written;
    if (line != end)
        WriteFile(log_file, line, end - line, &written, 0);
    InterlockedExchange(&log_lock, 0);
}


static void log_line(u32 id, const struct frame *f, const u8 *s, u32 key)
{
    char line[64 + 2 * 512 + 2], *p = line;
    u32 i;
    if (log_begin((key + id * 0x9e3779b1u) ^ f->ret)) {
        p = put_hex(p, id, 2);
        for (i = 0; i < 5; i++) {
            *p++ = ' ';
            p = put_hex(p, i ? f->arg[i - 1] : f->ret, 8);
        }
        *p++ = ' ';
        p = put_hex(p, *(const unsigned short *)0xc2ae0c, 4);
        *p++ = ' ';
        for (i = 0; s[i] && i < 512; i++)
            p = put_hex(p, s[i], 2);
        *p++ = '\n';
    }
    log_end(line, p);
}


static u32 texture(u32 handle);

static void log_quad(u32 id, const struct frame *f)
{
    char line[16 * 14], *p = line;
    u32 handle = f->arg[0], name, h = f->ret ^ handle, i;
    for (i = 5; i < 11; i++)
        h = (h ^ f->arg[i]) * 0x01000193u;
    if (log_begin(h ^ id)) {
        name = texture(handle);
        p = put_hex(p, id, 2);
        *p++ = ' ';
        p = put_hex(p, f->ret, 8);
        *p++ = ' ';
        p = put_hex(p, name, 8);
        for (i = 2; i < 13; i++) {
            *p++ = ' ';
            p = put_hex(p, f->arg[i], 8);
        }
        *p++ = '\n';
    }
    log_end(line, p);
}
#endif


static const u32 roots[][3] = {
    {0xc268e0, 85, 4060}, {0xc275d0, 23, 4061}, {0x89ad54, 1, 4068}, {0xc2fc94, 31, 4069},
    {0xc2e778, 60, 4064}, {0xc54afc, 277, 4077}, {0xc54c38, 255, 4079}, {0xc5d488, 59, 4080},
    {0xc5d4c0, 45, 4081}, {0xc5d554, 32, 4082}, {0xc5d608, 168, 4085}, {0xc275e8, 59, 4094},
    {0xc275ec, 96, 4095}, {0xc5d654, 17, 4098}, {0xc54ad8, 150, 4074}, {0xc5d620, 114, 4099},
};

#if defined(ENRT_LOG) || defined(ENRT_TEST)

static u32 texture(u32 handle)
{
    u32 i, j;
    for (i = 0; i < sizeof roots / sizeof *roots; i++) {
        const u32 *table = *(const u32 *const *)roots[i][0];
        for (j = 0; table && j < roots[i][1]; j++)
            if (table[2 * j] == handle)
                return roots[i][2] << 16 | j;
    }
    return handle;
}
#endif

#define BATTLE_FLAGS (*(volatile u32 *)0x801AA8)
/** In BATTLE_FLAGS, until 0x4B3050 ends the scene. */
#define EVENT_SCENE_ON 0x8000000
#define SQUADS 388
#define SQUAD(i) ((u8 *)0x7CDED0 + 0x88 * (i))
#define SQUAD_FLAGS(s) (*(volatile u32 *)((s) + 0x80))
#define CELL_FLAG ((u32 (*)(const void *, u32))0x4AD250)
#define SQUAD_ON_FIELD 0x20000
#define SQUAD_NOT_READY (0xC40002 | SQUAD_ON_FIELD | 0x4000 | 0x100000)
#define UNIT(i) ((u8 *)0x7DDC30 + 0xD0 * (i))
#define UNIT_USED(u) (*(const volatile u32 *)((u) + 0xBC) & 1)
#define POOL_FIRST 2
#define POOL_END 222

static u32 free_units(void)
{
    u32 i, n = 0;
    for (i = POOL_FIRST; i < POOL_END; i++)
        n += !UNIT_USED(UNIT(i));
    return n;
}

#ifdef ENRT_TEST


#define TEST_VERSION 2
#define TEST_TEXTS 256
#define TEST_QUADS 2048
#define TEST_SETS 16
#define TEST_CHARS 512
#define WINDOW_SET_TEXT ((void (*)(u32, const char *, u32))0x54E780)
#define WINDOW_OPEN ((void (*)(u32))0x551970)
#define WINDOW_STYLE ((void (*)(u32))0x54D8F0)


#define SCRIPTS (*(u8 *const volatile *)0x9C919C)
#define SCRIPT_COUNT (*(volatile u32 *)0x9C91A0)
#define SCRIPT_STATE(i) ((*(u8 *const *const volatile *)0x9C91AC)[i])
#define QUEUE_SCRIPT ((u32 (*)(u32, u32, u32, u32, u32))0x4EEE60)


#define RUNNING ((volatile u8 *)0x9C9640)
#define STAGE_DATA (*(volatile u32 *)0x9C8FD4)
#define OFFICERS 0x60
#define GAIN_EXP ((u32 (*)(u32, u32))0x47A410)
#define GIVE_WEAPON ((void (*)(u32, u32, const u32 *))0x475980)
#define MAX_EXP 220000

#define PLAY_SCENE ((void (*)(const void *, const void *, u32))0x4F4230)
#define STAGE (*(volatile u32 *)0x801AA0)
#define BATTLE_STEP (*(volatile u8 *)0x89ACF4)
#define SCENE_ENTRY(slot) (((const u32 *const volatile *)0x89A06C)[slot])
#define PLAYER ((const u8 *)0x7CDED0)
#define SCENE_BUSY (EVENT_SCENE_ON | 0x38000)
/* A scene script command, as 0x4A5F00-0x4A5F5B walks them: u32 next (from the script's start), u8 category, u8 sub,
   u8 n, n type bytes, a u8 data offset (from +7), n size bytes. Category 0xFF ends the script. */
#define SCENE_ARG ((const u8 *(*)(void *, const u8 *, u32, u32))0x4A70C0)
#define OFFICER_MODEL(id) (*(const volatile u32 *)(0x8B6B8C + (id) * 0xBC))
#define CAST_TABLE (*(const u8 *const volatile *)0x9C8FD0)

#include "troop_ring.h"
#define SQUAD_ARMY(s) ((s)[0x77])
#define SQUAD_GENERIC(s) ((*(const u8 *const *)((s) + 8))[6] >= 0x67)
#define UNIT_AT(u) ((const float *)(*(const u8 *const *)((u) + 0x14) + 0x40))
/* 0x440850 spawns a whole squad, a leader and up to 12 soldiers, or none when the unit pool has too few free. */
#define SPAWN_SQUAD ((void (*)(u8 *))0x440850)
#define DESPAWN_SQUAD ((void (*)(u8 *))0x43EA70)
#define PLACE_UNIT ((void (*)(u8 *, float *, float))0x43F660)
#define MAP_POSITION ((void (*)(float *, const float *))0x4AC400)
#define NAV_CELL ((u32 (*)(const u8 *))0x4ABB60)
#define NAV_CELL_SIZE 5000

static float far2(const u8 *squad, const float *me)
{
    const u8 *u = UNIT(*(const u32 *)(squad + 0x14) & 0xFF);
    float dx = UNIT_AT(u)[0] - me[0], dz = UNIT_AT(u)[2] - me[2];
    return dx * dx + dz * dz;
}

/** Whether a world position lies in a path grid cell with data. A unit placed anywhere else crashes the game's path
    search (0x4A96B9). */
static int on_path_grid(const float *at)
{
    float map[2];
    u8 cell[2];
    MAP_POSITION(map, at);
    cell[0] = (u8)((int)map[0] / NAV_CELL_SIZE), cell[1] = (u8)((int)map[1] / NAV_CELL_SIZE);
    return NAV_CELL(cell) != 0;
}

/** Puts a squad's home (+0x28) and last position (+0x30) at x, z: the squad manager 0x4371B0 despawns a squad with both
    far from the player. */
#define SET_SQUAD_HOME(squad, x, z)                                                                                    \
    do {                                                                                                               \
        ((float *)((squad) + 0x28))[0] = ((float *)((squad) + 0x30))[0] = (x);                                         \
        ((float *)((squad) + 0x28))[1] = ((float *)((squad) + 0x30))[1] = (z);                                         \
    } while (0)

/** Spawns enemy squads until `want` troops stand on square rings from `inner` units out around the player, and returns
    how many. *despawned counts the far squads removed for room, *refused the spots off the path grid. A soldier left
    without a spot stays where the game spawned it. */
static u32 spawn_troops(u32 want, float inner, u32 *despawned, u32 *refused)
{
    const float *me = UNIT_AT(UNIT(0));
    float keep = (inner + TROOP_KEEP) * (inner + TROOP_KEEP);
    u32 i, placed = 0, spot = 0;
    u8 *spawned[SQUADS / 8];
    u32 count = 0;
    *despawned = *refused = 0;
    for (i = POOL_FIRST; i < SQUADS && placed < want && count < sizeof spawned / sizeof *spawned; i++) {
        u8 *s = SQUAD(i), *u;
        u32 need, k;
        if (!*(const u32 *)(s + 8) || SQUAD_ARMY(s) != 1 || !(SQUAD_FLAGS(s) & 1) || SQUAD_FLAGS(s) & (SQUAD_NOT_READY | 0x80000)
            || !SQUAD_GENERIC(s))
            continue;
        need = s[0x74] + 1u;
        while (free_units() < need) {
            u8 *gone = 0;
            float most = keep;
            u32 j;
            for (j = POOL_FIRST; j < SQUADS; j++) {
                u8 *t = SQUAD(j);
                float d;
                for (k = 0; k < count && spawned[k] != t; k++)
                    ;
                if (k == count && SQUAD_FLAGS(t) & SQUAD_ON_FIELD && *(const u32 *)(t + 8) && SQUAD_GENERIC(t)
                    && (d = far2(t, me)) > most)
                    gone = t, most = d;
            }
            if (!gone)
                return placed;
            DESPAWN_SQUAD(gone);
            ++*despawned;
        }
        SET_SQUAD_HOME(s, me[0], me[2]);
        SPAWN_SQUAD(s);
        if (!(SQUAD_FLAGS(s) & SQUAD_ON_FIELD))
            return placed;
        spawned[count++] = s;
        for (u = UNIT(*(const u32 *)(s + 0x14) & 0xFF); u; u = *(u8 **)(u + 4)) {
            float at[3], xz[2];
            placed++;
            if (!troop_next_spot(&spot, inner, me, on_path_grid, at, refused))
                continue;
            xz[0] = at[0], xz[1] = at[2];
            PLACE_UNIT(u, xz, 0);
        }
        *(u32 *)(s + 0x1C) = (u32)SQUAD(0);
        *(u32 *)(s + 0x84) |= 0x10;
    }
    return placed;
}

#define CHR(slot) ((u8 *)0x9DE420 + 0x2200 * (slot))
#define CHR_U32(c, o) (*(volatile u32 *)((c) + (o)))
#define GAME_MODE (*(volatile u32 *)0x801A98)
#define CALL_HORSE ((void (*)(u8 *, u32))0x417AC0)
#define MOUNT ((void (*)(u8 *, u8 *, u32))0x46A730)
#define PLAYER_HORSE(slot) (((u8 *const volatile *)0x7EAB8C)[slot])
#define HORSE_REFUSED 0x40000000u
#define SUB_CHR(slot, i) ((u8 *)0xBE6E20 + 0x2200 * (4 * (slot) + (i)))

enum test_op {
    TEST_OP_REPORT = 1, TEST_OP_WINDOW = 2, TEST_OP_SCRIPT_KIND = 3, TEST_OP_SCRIPT_INDEX = 4, TEST_OP_UNLOCK = 5,
    TEST_OP_SCENE = 8, TEST_OP_TROOPS = 9, TEST_OP_MOUNT = 10, TEST_OP_SWITCH = 11, TEST_OP_TELEPORT = 12,
    TEST_OP_KEEP = 13, TEST_OP_CRASH = 14, TEST_OP_SLOW_VOICE = 15, TEST_OP_LIP_STALL = 16, TEST_OP_STOCK_VOICES = 17,
    TEST_OP_DISPLAY = 18, TEST_OP_AV_PROBE = 30
};

/** Only TEST_RESULT_BUSY is worth a retry. From 5 on, the number's meaning depends on the op. */
enum test_result {
    TEST_RESULT_OK = 0, TEST_RESULT_NO_SUCH_WINDOW = 1, TEST_RESULT_UNKNOWN_OP = 2, TEST_RESULT_NO_BATTLE = 3,
    TEST_RESULT_BUSY = 4,
    TEST_RESULT_NOT_FOUND = 5, TEST_RESULT_SCENE_REFUSED = 5, TEST_RESULT_IN_BATTLE = 5, TEST_RESULT_STILL_RUNNING = 5,
    TEST_RESULT_RIDING_OR_HELD = 6, TEST_RESULT_OFFICER_DOWN = 6, TEST_RESULT_BAD_VALUE = 6,
    TEST_RESULT_NO_HORSE_HERE = 7, TEST_RESULT_CAST_NOT_LOADED = 7,
    TEST_RESULT_NO_HORSE_CAME = 8,
    TEST_RESULT_MOUNT_FAILED = 9
};

/** Mounts player slot on its horse. TEST_RESULT_BUSY: a sub-character is on the field. */
static enum test_result mount_player(u32 slot)
{
    u8 *chr = CHR(slot), *unit, *horse;
    u32 i;
    if (slot > 1 || !(CHR_U32(chr, 0x17E8) & 2) || chr[0xEEE] != slot)
        return TEST_RESULT_NOT_FOUND;
    if (CHR_U32(chr, 0x1944) || CHR_U32(chr, 0x1948) || CHR_U32(chr, 0x193C) || CHR_U32(chr, 0x1940))
        return TEST_RESULT_RIDING_OR_HELD;
    /* A live sub-character replays the riding motion without a horse of its own, and 0x468DEA reads through it. */
    for (i = 0; i < 4; i++)
        if (CHR_U32(SUB_CHR(slot, i), 0x17E8) & 2)
            return TEST_RESULT_BUSY;
    if (STAGE == 0x47 || BATTLE_FLAGS & 0xA000000 || CELL_FLAG(chr + 0x40, 8))
        return TEST_RESULT_NO_HORSE_HERE;
    CHR_U32(chr, 0x17EC) &= ~HORSE_REFUSED;
    CALL_HORSE(chr, slot);
    unit = PLAYER_HORSE(slot);
    if (!unit || CHR_U32(chr, 0x17EC) & HORSE_REFUSED)
        return TEST_RESULT_NO_HORSE_CAME;
    horse = *(u8 *const *)(unit + 0x14);
    if (!horse || CHR_U32(horse, 0x1948))
        return TEST_RESULT_NO_HORSE_CAME;
    MOUNT(chr, horse, 5);
    return CHR_U32(chr, 0x1944) == (u32)horse ? TEST_RESULT_OK : TEST_RESULT_MOUNT_FAILED;
}

#define TEAM_ACTIVE (*(volatile u32 *)0x801B34)
#define TEAM_LIFE(m) (*(volatile u16 *)(0x801ADE + 0x28 * (m)))

#define KEEP_LIFE 1
#define KEEP_CLOCK 2
#define KEEP_NO_DEFEAT 4
#define KEEP_NO_VICTORY 8
#define KEEP_RIVAL 16
/* y grows downward: 0x4EE3E7 takes a character whose y is above this value as fallen. */
#define RING_OUT_Y (*(const float *)0x7098EC)
#define CHR_Y(c) (*(const volatile float *)((c) + 0xC4))
/* The game ends the battle when its clock reaches this limit (0x4AFB58). Squads march and come to life by the clock. */
#define CLOCK (*(volatile u32 *)0x801ECC)
#define CLOCK_LIMIT (*(volatile u32 *)0x801ED0)
#define LIFE(u) (*(volatile short *)((u) + 0x82))
#define LIFE_MAX(u) (*(volatile short *)((u) + 0x80))
static u32 test_keep, test_time_left;
static volatile u32 test_voice_delay;
static volatile u32 test_lip_stall, test_lip_event_clock;
static volatile u32 test_stock_voices;

static void keep_battle(void)
{
    if (!STAGE_DATA || BATTLE_FLAGS & 0x2000000) {
        test_keep = 0;
        return;
    }
    if (test_keep & KEEP_LIFE && LIFE(UNIT(0)) > 0)
        LIFE(UNIT(0)) = LIFE_MAX(UNIT(0));
    if (test_keep & KEEP_RIVAL && LIFE(UNIT(1)) > 0)
        LIFE(UNIT(1)) = LIFE_MAX(UNIT(1));
    if (test_keep & KEEP_CLOCK)
        CLOCK_LIMIT = CLOCK + test_time_left;
}


struct test_text {
    u32 hook, caller, x, y, width;
    char s[TEST_CHARS];
};


struct test_quad {
    u32 hook, caller, handle, name, x, y, width, height;
};


struct test_report {
    u32 frame, texts, quads;
    struct test_text text[TEST_TEXTS];
    struct test_quad quad[TEST_QUADS];
};

static struct test_block {
    char magic[16];
    u32 version, size, frame;
    volatile u32 command, done, op, arg, result;
    char input[1024];
    u32 sets;
    struct test_text set[TEST_SETS];
    struct test_report snapshot;
    volatile u32 reloads;
} enrt_test = {"ENRT-TEST-BLOCK", TEST_VERSION, sizeof(struct test_block)};

static struct test_report reports[2], *current = reports, *last = reports + 1;

/** TEST_OP_AV_PROBE's arg. AV_LOG logs P (Present) and T (event tick) rows to lipav.log, AV_PAINT paints the Present
    number in AV_CELLS cells (white, 12 bits low first, black), AV_SWING swings every mouth each AV_SWING_TICKS ticks, and
    AV_SAMPLE_NEEDS samples frames for tools/tick_capture.c. The probe ends after AV_SECONDS, which sampling needs. */
enum av_bits { AV_LOG = 1, AV_PAINT = 2, AV_SWING = 4, AV_SAMPLE = 8 };
#define AV_SAMPLE_NEEDS (AV_LOG | AV_PAINT | AV_SAMPLE)
#define AV_SWING_TICKS_SHIFT 8
#define AV_SWING_TICKS(mode) ((mode) >> AV_SWING_TICKS_SHIFT & 0xFF)
#define AV_SECONDS_SHIFT 16
#define AV_SECONDS(arg) ((arg) >> AV_SECONDS_SHIFT)
#define AV_CELL 8
#define AV_CELLS 14
typedef unsigned long long av_u64;
static u32 av_mode, av_presents, av_ticks, av_square_from;
static av_u64 av_until, av_flushed, av_hz;
static HANDLE av_file = INVALID_HANDLE_VALUE;
static char av_buf[8192];
static u32 av_len;

static void av_flush(void)
{
    DWORD w;
    if (av_file == INVALID_HANDLE_VALUE)
        av_file = CreateFileA("lipav.log", GENERIC_WRITE, FILE_SHARE_READ, 0, CREATE_ALWAYS, 0, 0);
    if (av_file != INVALID_HANDLE_VALUE && av_len)
        WriteFile(av_file, av_buf, av_len, &w, 0);
    av_len = 0;
}

static void av_row(const char *row)
{
    u32 n = lstrlenA(row);
    if (av_len + n > sizeof av_buf)
        av_flush();
    CopyMemory(av_buf + av_len, row, n), av_len += n;
    if (av_len > 4096)
        av_flush();
}

static av_u64 av_qpc(void)
{
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    return (av_u64)now.QuadPart;
}

#define AV_EVENT(va) (*(u8 *volatile *)((va) + 0x40 * *(volatile u32 *)0x89A370))
#define AV_ACTORS (*(volatile u32 *)(0x89AA24 + 0x40 * *(volatile u32 *)0x89A370))

/** The lip frame of block's widest open mouth key. */
static float av_open_frame(const u8 *block)
{
    const u16 *counts = (const u16 *)(block + 16);
    const u8 *key = block + 0x20 + 3 * counts[0];
    u32 i, at = 0, best = 0, weight = 0;
    for (i = 0; i < counts[1]; i++, key += 3) {
        if (i)
            at += key[2];
        if (key[0] >= 55 && key[0] < 100 && (key[0] - 55) % 15 && (key[0] - 55) % 15 < 10 && key[1] > weight)
            weight = key[1], best = at;
    }
    return (float)best;
}

/** Runs after the lip clock and before the poses read the lip times (HOOK_EVENT_TICK). */
static void av_tick(void)
{
    u8 *tracks = AV_EVENT(0x89A9F8), *times = AV_EVENT(0x89AA04);
    u32 slot, n = AV_ACTORS, on;
    char row[512], *p;
    av_u64 q = av_qpc();
    av_ticks++;
    if (!tracks || !times || n > 32)
        return;
    on = av_mode & AV_SWING
        && (av_ticks - av_square_from) / (AV_SWING_TICKS(av_mode) ? AV_SWING_TICKS(av_mode) : 1) % 2;
    p = row + wsprintfA(row, "T %u %08X%08X %u", av_ticks, (u32)(q >> 32), (u32)q, av_presents);
    for (slot = 0; slot < n; slot++) {
        const u8 *block = *(u8 *const *)(tracks + slot * 0x10 + 4);
        float *time = (float *)(times + slot * 4);
        if (!*(u32 *)(tracks + slot * 0x10) || !block)
            continue;
        p += wsprintfA(p, " %u:%d/%u", slot, (int)(*time * 1000.0f), *(const u32 *)(block + 12));
        if (av_mode & AV_SWING)
            *time = on ? av_open_frame(block) : 0.0f;
        if (p > row + sizeof row - 40)
            break;
    }
    if (av_mode & AV_SWING)
        p += wsprintfA(p, " sq %u", on);
    *p++ = '\r', *p++ = '\n', *p = 0;
    if (av_mode & AV_LOG)
        av_row(row);
}

typedef long (__stdcall *av_back_fn)(void *, u32, u32, u32, void **);
typedef long (__stdcall *av_fill_fn)(void *, void *, const RECT *, u32);
typedef long (__stdcall *av_desc_fn)(void *, u32 *);
typedef u32 (__stdcall *av_release_fn)(void *);

/** Copies the back buffer to the next slot of frames.bin on a tick's first Present, and skips the tick rather than
    wait. A slot marked 1 belongs to tools/tick_capture.c until it writes 0 back. */
enum { AV_READBACKS = 4, AV_SLOTS = 8, AV_HEADER = 4096, AV_READY = 16 };
typedef long (__stdcall *av_surface_fn)(void *, u32, u32, u32, u32, void **, void *);
typedef long (__stdcall *av_copy_fn)(void *, void *, void *);
typedef long (__stdcall *av_lock_fn)(void *, void *, void *, u32);
typedef long (__stdcall *av_unlock_fn)(void *);
static void *av_stage[AV_READBACKS];
static u32 av_written;
static volatile LONG *av_map;
static u32 av_next, av_last, av_w, av_h;

static void release_video(void)
{
    u32 i;
    for (i = 0; i < AV_READBACKS; i++)
        if (av_stage[i])
            ((av_release_fn)(*(void ***)av_stage[i])[UNKNOWN_RELEASE])(av_stage[i]), av_stage[i] = 0;
    if (av_map)
        UnmapViewOfFile((const void *)av_map);
    av_written = av_last = 0;
    av_map = 0;
    av_next = 0;
}

static void stage_video(void *device, void *back, const u32 *desc, u32 tick)
{
    void **vt = *(void ***)device;
    struct { int pitch; u8 *bits; } locked;
    u32 w = desc[6], h = desc[7], y;
    void *surface;
    if (av_written && tick == av_last)
        return;
    if (!av_map) {
        HANDLE file, mapping;
        if ((desc[0] != 21 && desc[0] != 22) || w > 1920 || h > 1080 || desc[4])
            return;
        file = CreateFileA("frames.bin", GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, 0, OPEN_EXISTING, 0, 0);
        if (file == INVALID_HANDLE_VALUE)
            return;
        mapping = CreateFileMappingA(file, 0, PAGE_READWRITE, 0, 0, 0);
        CloseHandle(file);
        if (!mapping)
            return;
        av_map = MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, AV_HEADER + AV_SLOTS * w * h * 4);
        CloseHandle(mapping);
        if (!av_map)
            return;
        for (y = 0; y < AV_READBACKS; y++)
            if (((av_surface_fn)vt[DEVICE_CREATE_OFFSCREEN_PLAIN_SURFACE])(device, w, h, desc[0], 2, &av_stage[y], 0)
                < 0) {
                release_video();
                return;
            }
        av_w = w;
        av_h = h;
    }
    if (av_w != w || av_h != h || !av_map[AV_READY] || av_map[av_next])
        return;
    if (((av_copy_fn)vt[DEVICE_GET_RENDER_TARGET_DATA])(device, back, av_stage[av_written % AV_READBACKS]) < 0)
        return;
    av_last = tick;
    if (++av_written < AV_READBACKS)
        return;
    surface = av_stage[av_written % AV_READBACKS];
    if (((av_lock_fn)(*(void ***)surface)[SURFACE_LOCK_RECT])(surface, &locked, 0, 16) < 0)
        return;
    for (y = 0; y < h; y++)
        __builtin_memcpy((void *)(av_map + AV_HEADER / 4 + (av_next * h + y) * w),
                         locked.bits + y * locked.pitch, w * 4);
    ((av_unlock_fn)(*(void ***)surface)[SURFACE_UNLOCK_RECT])(surface);
    InterlockedExchange(&av_map[av_next], 1);
    av_next = (av_next + 1) % AV_SLOTS;
}

static av_u64 av_before(void *device, u32 tick)
{
    void *back = 0, **vt = *(void ***)device;
    u32 i, desc[8];
    av_presents++;
    if (av_mode & AV_PAINT && ((av_back_fn)vt[DEVICE_GET_BACK_BUFFER])(device, 0, 0, 0, &back) >= 0 && back) {
        void **sv = *(void ***)back;
        if (((av_desc_fn)sv[SURFACE_GET_DESC])(back, desc) >= 0 && desc[6] >= AV_CELLS * AV_CELL) {
            for (i = 0; i < AV_CELLS; i++) {
                RECT cell = {(long)(i * AV_CELL), 0, (long)((i + 1) * AV_CELL), AV_CELL};
                u32 white = i == 0 || (i < AV_CELLS - 1 && av_presents >> (i - 1) & 1);
                ((av_fill_fn)vt[DEVICE_COLOR_FILL])(device, back, &cell, white ? 0xFFFFFFFF : 0xFF000000);
            }
            if (av_mode & AV_SAMPLE)
                stage_video(device, back, desc, tick);
        }
        ((av_release_fn)sv[UNKNOWN_RELEASE])(back);
    }
    return av_qpc();
}

static void av_after(av_u64 before, long result, u32 tick)
{
    char row[96];
    av_u64 q = av_qpc();
    if (!(av_mode & AV_LOG)) {
        if (av_until && q >= av_until)
            av_mode = 0, av_until = 0;
        return;
    }
    wsprintfA(row, "P %u %08X%08X %08X%08X %08X %u\r\n", av_presents, (u32)(before >> 32), (u32)before,
              (u32)(q >> 32), (u32)q, (u32)result, tick);
    av_row(row);
    if (q - av_flushed > av_hz / 2)
        av_flush(), av_flushed = q;
    if (av_until && q >= av_until)
        av_row("E probe ended\r\n"), av_flush(), release_video(), av_mode = 0, av_until = 0;
}

static void words(void *dst, const void *src, u32 bytes)
{
    u32 *d = dst;
    const u32 *s = src;
    for (bytes /= 4; bytes--;)
        *d++ = *s++;
}

static void test_put(struct test_text *t, u32 hook, u32 caller, u32 x, u32 y, u32 width, const char *s)
{
    u32 i;
    t->hook = hook, t->caller = caller, t->x = x, t->y = y, t->width = width;
    for (i = 0; s && s[i] && i < TEST_CHARS - 1; i++)
        t->s[i] = s[i];
    t->s[i] = 0;
}

static void test_row(u32 hook, u32 caller, const char *s, u32 x, u32 y, u32 width)
{
    if (current->texts < TEST_TEXTS)
        test_put(&current->text[current->texts], hook, caller, x, y, width, s);
    current->texts++;
}

static void test_text(u32 hook, const struct frame *f, const char *s, u32 x, u32 y, u32 width)
{
    if (inner && active_fit.factor != 1.0)
        x += (u32)(int)(active_fit.shift + 0.5), width = (u32)(width * active_fit.factor + 0.5);
    test_row(hook, f->ret, s, x, y, width);
}

static void test_set(u32 hook, const struct frame *f, u32 which, const char *s)
{
    test_put(&enrt_test.set[enrt_test.sets++ % TEST_SETS], hook, f->ret, which, enrt_test.frame, 0, s);
}

/** x, y, z, width, height start at f->arg[at]: 2 past a texture handle, 1 past the output record of the sprite builder
    0x5DDDE0, 0 for a consumer that takes no handle. */
static void test_quad(u32 hook, const struct frame *f, u32 at)
{
    if (current->quads < TEST_QUADS) {
        struct test_quad *q = &current->quad[current->quads];
        q->hook = hook, q->caller = f->ret, q->handle = at == 2 ? f->arg[0] : 0;
        q->x = f->arg[at], q->y = f->arg[at + 1], q->width = f->arg[at + 3], q->height = f->arg[at + 4];
    }
    current->quads++;
}

/** Whether every officer a sub-scene casts has its model loaded. The game's cast setup 0x4A5BB0 builds no actor for one
    that has not, and then reads that actor at 0x4A5E25. */
static u32 scene_cast_ready(const u8 *script)
{
    const u8 *c;
    for (c = script; c[4] != 0xFF; c = script + *(const u32 *)c) {
        const u8 *data = c + 7 + c[7 + c[6]];
        u32 slot = 0, id = 0;
        if (c[4] != 3 || c[5] != 0 || c[6] < 2)
            continue;
        data = SCENE_ARG(&slot, data, c[7], c[8 + c[6]]);
        SCENE_ARG(&id, data, c[8], c[9 + c[6]]);
        id &= 0xFFFF;
        /* 0x4A5FE7-0x4A601D maps these ids to an army's officer. */
        if (id == 0x3E8)
            id = CAST_TABLE[*(const u32 *)0x801B34 * 36 + 0x7B12];
        else if (id >= 0x3EB && id <= 0x3ED)
            id = CAST_TABLE[id * 36 - 0x11FA];
        /* 0x4A5BB0 skips 0x9E, and 0x49EF50 lets 0x93-0x9D go without a model. */
        if (id < 0x93 || id > 0x9E)
            if (!OFFICER_MODEL(id))
                return 0;
    }
    return 1;
}


static enum test_result test_display(u32 arg, u32 *out);

static void test_frame(void)
{
    struct test_block *b = &enrt_test;
    struct test_report *r = &b->snapshot;
    u32 i;
    b->frame++;
    if (current->texts || current->quads) {
        struct test_report *done = current;
        current = last, last = done;
        last->frame = b->frame;
    }
    current->texts = current->quads = 0;
    keep_battle();
    if (b->command == b->done)
        return;
    b->result = TEST_RESULT_OK;
    switch (b->op) {
    case TEST_OP_REPORT:
        words(r, last, 12);
        words(r->text, last->text, sizeof *r->text * (last->texts < TEST_TEXTS ? last->texts : TEST_TEXTS));
        for (i = 0; i < last->quads && i < TEST_QUADS; i++) {
            words(&r->quad[i], &last->quad[i], sizeof *r->quad);
            r->quad[i].name = texture(r->quad[i].handle);
            if (r->quad[i].name == r->quad[i].handle)
                r->quad[i].name = 0;
        }
        break;
    case TEST_OP_WINDOW:
        b->input[sizeof b->input - 1] = 0;
        if (b->arg != 1 && b->arg != 2) {
            b->result = TEST_RESULT_NO_SUCH_WINDOW;
            break;
        }
        WINDOW_SET_TEXT(b->arg, b->input, 0);
        WINDOW_OPEN(b->arg);
        WINDOW_STYLE(b->arg);
        break;
    case TEST_OP_SCRIPT_KIND:
    case TEST_OP_SCRIPT_INDEX:
        b->result = TEST_RESULT_NO_BATTLE;
        if (!STAGE_DATA || BATTLE_FLAGS & 0x2000000)
            break;
        b->result = TEST_RESULT_NOT_FOUND;
        for (i = 0; i < SCRIPT_COUNT && i < 0x100; i++) {
            u8 *script = SCRIPTS + ((const u32 *)(SCRIPTS + 0xC))[i];

            if ((b->op == TEST_OP_SCRIPT_INDEX ? i == b->arg && script[5] : script[1] == b->arg)
                && !script[2] && !script[3]) {
                b->result = TEST_RESULT_BUSY;
                if (b->op == TEST_OP_SCRIPT_KIND) {
                    if (b->arg == 8)
                        test_keep &= ~KEEP_NO_DEFEAT;
                    if (b->arg == 7)
                        test_keep &= ~KEEP_NO_VICTORY;
                    script[0] |= 1;
                    SCRIPT_STATE(i)[1] = 3;
                    if (QUEUE_SCRIPT(0, i, 3, script[1], 0))
                        b->result = TEST_RESULT_OK;
                } else if (!(RUNNING[0] & 0x39)) {


                    script[0] |= 3;
                    RUNNING[1] = 3;
                    RUNNING[2] = i;
                    RUNNING[3] = 0;
                    RUNNING[0] = 5;
                    b->result = TEST_RESULT_OK;
                }
                break;
            }
        }
        break;
    case TEST_OP_UNLOCK:
        /* A battle keeps the weapon models it loaded with, so a member switched in with a weapon given later faults at
           0x6228BB. */
        b->result = TEST_RESULT_IN_BATTLE;
        if (STAGE_DATA)
            break;
        b->result = TEST_RESULT_OK;
        for (i = 0; i < OFFICERS; i++) {
            u32 tier, weapon[6] = {0, 0x10000};
            GAIN_EXP(i, MAX_EXP);
            for (tier = 0; tier < 4; tier++) {
                weapon[0] = i * 4 + tier;
                GIVE_WEAPON(i, tier, weapon);
            }
        }
        break;
    case TEST_OP_SCENE: {
        u32 slot = STAGE >= 0x44 ? STAGE - 4 : STAGE;
        const u32 *entry;
        b->result = TEST_RESULT_NO_BATTLE;
        if (!STAGE_DATA || BATTLE_FLAGS & 0x2000000)
            break;
        b->result = TEST_RESULT_BUSY;
        if (BATTLE_FLAGS & SCENE_BUSY || RUNNING[0] & 0x10 || BATTLE_STEP != 1)
            break;
        b->result = TEST_RESULT_NOT_FOUND;
        entry = slot < 0x8D ? SCENE_ENTRY(slot) : 0;
        if (!entry || b->arg >= entry[0])
            break;
        b->result = TEST_RESULT_CAST_NOT_LOADED;
        if (!scene_cast_ready((const u8 *)entry + entry[1 + b->arg]))
            break;
        b->result = TEST_RESULT_SCENE_REFUSED;
        PLAY_SCENE(*(void *const *)(PLAYER + 8), PLAYER + (*(const u32 *)(PLAYER + 0x80) & 0x20000 ? 0x30 : 0x28),
                   b->arg);
        if (BATTLE_FLAGS & EVENT_SCENE_ON) {
            RUNNING[0] |= 0x10;
            b->result = TEST_RESULT_OK;
        }
        break;
    }
    case TEST_OP_TROOPS: {
        u32 *out = (u32 *)b->input;
        b->result = TEST_RESULT_NO_BATTLE;
        if (!STAGE_DATA || BATTLE_FLAGS & 0x2000000)
            break;
        b->result = TEST_RESULT_BUSY;
        if (BATTLE_FLAGS & SCENE_BUSY || BATTLE_STEP != 1)
            break;
        out[0] = spawn_troops(b->arg & 0xFFFF, (float)(b->arg >> 16), &out[1], &out[2]);
        b->result = TEST_RESULT_OK;
        break;
    }
    case TEST_OP_MOUNT:
        b->result = TEST_RESULT_NO_BATTLE;
        if (!STAGE_DATA || BATTLE_FLAGS & 0x2000000)
            break;
        b->result = TEST_RESULT_BUSY;
        if (BATTLE_FLAGS & SCENE_BUSY || BATTLE_STEP != 1 || GAME_MODE == 3 || GAME_MODE == 4)
            break;
        b->result = mount_player(b->arg);
        break;
    case TEST_OP_SWITCH:
        b->result = TEST_RESULT_NO_BATTLE;
        if (!STAGE_DATA || BATTLE_FLAGS & 0x2000000)
            break;
        b->result = TEST_RESULT_NOT_FOUND;
        if (b->arg > 2 || b->arg == TEAM_ACTIVE || TEAM_ACTIVE > 2)
            break;
        b->result = TEST_RESULT_OFFICER_DOWN;
        if (!TEAM_LIFE(b->arg))
            break;
        b->result = TEST_RESULT_BUSY;
        if (BATTLE_FLAGS & SCENE_BUSY || BATTLE_STEP != 1)
            break;
        CHR(0)[b->arg == (TEAM_ACTIVE + 1) % 3 ? 0xF91 : 0xF92] = 1;
        b->result = TEST_RESULT_OK;
        break;
    case TEST_OP_TELEPORT: {
        float *io = (float *)b->input, xz[2] = {io[0], io[1]};
        u8 *u = UNIT(0), *squad = *(u8 **)(u + 0x10);
        b->result = TEST_RESULT_NO_BATTLE;
        if (!STAGE_DATA || BATTLE_FLAGS & 0x2000000)
            break;
        b->result = TEST_RESULT_BUSY;
        if (BATTLE_FLAGS & SCENE_BUSY || BATTLE_STEP != 1)
            break;
        PLACE_UNIT(u, xz, io[2]);
        if (squad)
            SET_SQUAD_HOME(squad, xz[0], xz[1]);
        io[0] = UNIT_AT(u)[0], io[1] = UNIT_AT(u)[1], io[2] = UNIT_AT(u)[2];
        b->result = TEST_RESULT_OK;
        break;
    }
    case TEST_OP_KEEP:
        b->result = TEST_RESULT_NO_BATTLE;
        if (!STAGE_DATA || BATTLE_FLAGS & 0x2000000)
            break;
        test_keep = b->arg & (KEEP_LIFE | KEEP_CLOCK | KEEP_NO_DEFEAT | KEEP_NO_VICTORY | KEEP_RIVAL);
        test_time_left = CLOCK_LIMIT - CLOCK;
        b->result = TEST_RESULT_OK;
        break;
    case TEST_OP_CRASH:
        if (b->arg == 1)
            ((u8 *(__attribute__((thiscall)) *)(u32, u32, u32))0x5D3500)(0, 16, 16);
        if (b->arg == 2) {
            ULONG_PTR cxx[3] = {0x19930520, 0, 0};
            RaiseException(0xE06D7363, EXCEPTION_NONCONTINUABLE, 3, cxx);
        }
        if (b->arg == 3)
            ((void (*)(void))0x6A46B6)();
        b->result = TEST_RESULT_STILL_RUNNING;
        break;
    case TEST_OP_SLOW_VOICE:
        test_voice_delay = b->arg;
        b->result = TEST_RESULT_OK;
        break;
    case TEST_OP_LIP_STALL:
        test_lip_stall = b->arg & 0xFFFF, test_lip_event_clock = b->arg >> 16 & 1;
        b->result = TEST_RESULT_OK;
        break;
    case TEST_OP_STOCK_VOICES:
        test_stock_voices = b->arg & 1;
        b->result = TEST_RESULT_OK;
        break;
    case TEST_OP_DISPLAY:
        b->result = test_display(b->arg, (u32 *)b->input);
        break;
    case TEST_OP_AV_PROBE: {
        LARGE_INTEGER hz;
        char row[64];
        QueryPerformanceFrequency(&hz);
        if (b->arg & AV_SWING && !(av_mode & AV_SWING))
            av_square_from = av_ticks + 1;
        release_video();
        av_mode = b->arg & (AV_LOG | AV_PAINT | AV_SWING), av_hz = (av_u64)hz.QuadPart;
        if ((b->arg & AV_SAMPLE_NEEDS) == AV_SAMPLE_NEEDS && AV_SECONDS(b->arg))
            av_mode |= AV_SAMPLE;
        av_until = AV_SECONDS(b->arg) && av_mode ? av_qpc() + (av_u64)AV_SECONDS(b->arg) * av_hz : 0;
        if (av_mode & AV_SWING)
            av_mode |= AV_SWING_TICKS(b->arg) << AV_SWING_TICKS_SHIFT;
        wsprintfA(row, "H %u mode %X ticks %u presents %u\r\n", (u32)hz.QuadPart, b->arg, av_ticks, av_presents);
        av_row(row);
        av_flush();
        b->result = TEST_RESULT_OK;
        break;
    }
    default:
        b->result = TEST_RESULT_UNKNOWN_OP;
    }
    b->done = b->command;
}
#endif

static const char *event_line(const char *s, u32 ret, u32 id);
static const char *overridden_part(const char *s);

static u32 text(u32 s, u32 id, const struct frame *f)
{
    u32 en;
    const char *own;
    if (inner || !s || !*(const u8 *)s)
        return s;
    own = event_line((const char *)s, f->ret, id);
    if (!own)
        own = overridden_part((const char *)s);
    en = own ? (u32)own : (u32)enrt_translate((const char *)s);
#ifdef ENRT_LOG

    log_line(id | (en != s) << 7, f, (const u8 *)s, fnv((const u8 *)s));
#endif
    return en;
}


#define SPEAK_PARSE 0x4F4C73
#define SCRIPT_STAGE (*(volatile u32 *)0x801AA0)
#define NO_LINE 0xFFFFFFFFu
static u32 spoken_stage = NO_LINE, spoken_line = NO_LINE;

/** The English of the stage line being spoken, or 0 when it has no row of its own. */
static const char *spoken_text(const char *s, const struct frame *f)
{
    static char key[512];
    const char *en;
    if (f->ret != SPEAK_PARSE || !stage_line_key(s, spoken_stage, spoken_line, key, sizeof key))
        return 0;
    en = enrt_translate(key);
    return en == key ? 0 : en;
}

static u32 voiced_line(u32 line, u32 id, const struct frame *f)
{
    static char out[256];
    const char *s = (const char *)line, *at = 0, *p, *en;
    if (!s || !s[0] || !s[1])
        return line;
    for (p = s + 2; *p; p++)
        if (*p == '@')
            at = p;
    if (!at)
        return line;
    if (!(en = spoken_text(s + 2, f)))
        en = (const char *)text(line + 2, id, f);
    if (en == s + 2 || 2 + len(en) + len(at) >= sizeof out)
        return line;
    out[0] = s[0], out[1] = s[1];
    copy(copy(out + 2, en), at);
    return (u32)out;
}


static void translate_args(const u8 *p, u32 *args, u32 id, const struct frame *f)
{
    while (*p) {
        if (*p++ != '%')
            continue;
        if (*p == '%') {
            p++;
            continue;
        }
        while (*p == '-' || *p == '+' || *p == ' ' || *p == '#' || *p == '0')
            p++;
        for (; *p == '*' || *p == '.' || (*p >= '0' && *p <= '9'); p++)
            if (*p == '*')
                args++;
        int wide = 0;
        if (p[0] == 'I' && p[1] == '6' && p[2] == '4')
            wide = 1, p += 3;
        else if (p[0] == 'l' && p[1] == 'l')
            wide = 1, p += 2;
        else if (*p == 'l' || *p == 'h')
            p++;
        switch (*p ? *p++ : 0) {
        case 's':
            *args = text(*args, id, f);
            break;
        case 'e': case 'E': case 'f': case 'g': case 'G':
            wide = 1;
            break;
        }
        args += 1 + wide;
    }
}

static u32 measure(const char *s)
{
    u32 w;
    inner++;
    w = GAME_MEASURE(s, 0, 0);
    inner--;
    return w;
}


static u32 width24(const char *s)
{
    u8 w = FONT_CELL[0], h = FONT_CELL[1];
    u32 width;
    FONT_CELL[0] = FONT_CELL[1] = 24;
    width = measure(s);
    FONT_CELL[0] = w, FONT_CELL[1] = h;
    return width;
}

typedef void (*text_draw)(const char *, u32, u32, u32, u32);

static float glyph_line_fit(const char *s, u32 width, float factor);
static u32 display_scale(void);

static void draw_fit_at(text_draw renderer, const char *s, u32 x, u32 y, u32 layer, u32 count, u32 width, u32 align, u32 run_width)
{
    struct text_fit saved = active_fit;
    double anchor = fit_anchor;
    u32 own = measure(s);
    int latin = squish && text_fit_latin(s);
    active_fit = text_fit(run_width ? run_width : own, own, width, align, latin);
    if (latin && width) {
        float factor = glyph_line_fit(s, width, (float)active_fit.factor);
        if (factor < active_fit.factor)
            active_fit.factor = factor, active_fit.shift = own * (1.0 - factor) * (align == 1 ? 0.5 : align == 2 ? 1.0 : 0.0);
    }
    fit_anchor = (double)(int)x * SCREEN_W * 16 / 1280 + 32768;
    inner++;
    renderer(s, x, y, layer, count);
    inner--;
    active_fit = saved, fit_anchor = anchor;
}

static void draw_fit(const char *s, u32 x, u32 y, u32 layer, u32 count, u32 width, u32 align)
{
    draw_fit_at(GAME_DRAW, s, x, y, layer, count, width, align, 0);
}

/** The return address of every glyph finalizer call, and the register that holds the glyph there: 0 esi, 1 edi.
    Text drawn by a call missing here is not squished. */
static const u32 glyph_sites[][2] = {
    {0x54A704, 0}, {0x54A8FF, 0}, {0x54AB57, 1}, {0x54ADC8, 0}, {0x54AF9D, 0}, {0x54B1A2, 0},
    {0x54B34F, 0}, {0x54B5B8, 0}, {0x54B77E, 0}, {0x561054, 0}, {0x59C6E2, 0}, {0x548ECF, 0},
    {0x54F2E6, 0}, {0x549F3E, 0}, {0x550DD9, 1}, {0x55F0BE, 1}, {0x55F293, 1}, {0x59A105, 1},
    {0x59A6C8, 0},
};

static void glyph_fit(u32 id, const struct frame *f)
{
    u32 i, *quad = (u32 *)f->arg[0];
    if (active_fit.factor == 1.0)
        return;
    for (i = 0; i < sizeof glyph_sites / sizeof *glyph_sites; i++)
        if (f->ret == glyph_sites[i][0]) {
            text_fit_quad(quad, id == HOOK_GLYPH_FOUR_CORNERS, fit_anchor, active_fit, (double)SCREEN_W * 16 / 1280);
            break;
        }
}

#define GLYPH_KEY 0x5F00
#define GLYPH_SLOTS 2048
#define GLYPH_MAX 160
/* The outlined draws 0x54B360 and 0x55EDC0 draw eight copies of a glyph record, then its face. */
#define GLYPH_PASSES 9
/** 0 sharp, 1 balanced, 2 soft (near the stock look). */
#ifndef GLYPH_SOFTNESS
#define GLYPH_SOFTNESS 1
#endif
static const int glyph_soften[3] = {0, 38, 64};
#define TEXTURE_RECORDS ((const u8 *)0xCB9310)

struct glyph_slot { u32 number, kx, ky; int b, h; u16 u, v, w, rows; short left, top; };
struct glyph_pen { u32 x, y, w, h, adv, draw; int pen, step, valid; };
static struct gr_font glyph_font;
static struct gr_outline glyph_outline[128 + 3 * 16];
static u8 glyph_has[128 + 3 * 16];
static unsigned long long glyph_handle;
static u8 *glyph_pixels;
static struct glyph_slot glyph_slot[GLYPH_SLOTS];
static u32 glyph_used, shelf_x, shelf_y, shelf_h, dirty_top = GLYPH_SHEET, dirty_bottom;
static float glyph_acc[(GLYPH_MAX + 2) * GLYPH_MAX];
static u8 glyph_cover[GLYPH_MAX * GLYPH_MAX];
static struct glyph_pen glyph_chain[GLYPH_PASSES];
static u32 glyph_pass, glyph_last_x = ~0u, glyph_last_y = ~0u;
static u32 text_draws;

/** The IDirect3DTexture9 behind our sheet, or 0 before the game has made it. */
static void *glyph_texture(void)
{
    u32 i;
    for (i = 0; i < 0x800; i++) {
        const u8 *r = TEXTURE_RECORDS + i * 0x28, *object;
        void *const *const *wrappers;
        if (*(const u32 *)(r + 0x14) != 0x1F00 || *(const u32 *)(r + 0x18) != GLYPH_KEY)
            continue;
        if (!(object = *(const u8 *const *)(r + 4)) || !(wrappers = *(void *const *const *const *)(object + 0x10))
            || !*wrappers)
            return 0;
        return **wrappers;
    }
    return 0;
}

static void glyph_flush(void)
{
    struct { int pitch; u8 *bits; } locked;
    struct { long left, top, right, bottom; } area = {0, (long)dirty_top, GLYPH_SHEET, (long)dirty_bottom};
    void **texture;
    u32 y, x;
    if (dirty_top >= dirty_bottom || !(texture = glyph_texture()))
        return;
    if (((long (__stdcall *)(void *, u32, void *, const void *, u32))(*(void ***)texture)[TEXTURE_LOCK_RECT])(
            texture, 0, &locked, &area, 0) < 0)
        return;
    for (y = dirty_top; y < dirty_bottom; y++) {
        const u32 *from = (const u32 *)(glyph_pixels + y * GLYPH_SHEET * 4);
        u32 *to = (u32 *)(locked.bits + (y - dirty_top) * locked.pitch);
        for (x = 0; x < GLYPH_SHEET; x++)
            to[x] = from[x];
    }
    ((long (__stdcall *)(void *, u32))(*(void ***)texture)[TEXTURE_UNLOCK_RECT])(texture, 0);
    dirty_top = GLYPH_SHEET, dirty_bottom = 0;
}

static void glyph_clear(void)
{
    u32 i;
    for (i = 0; i < GLYPH_SHEET * GLYPH_SHEET; i++)
        ((u32 *)glyph_pixels)[i] = 0;
    for (i = 0; i < GLYPH_SLOTS; i++)
        glyph_slot[i].w = 0, glyph_slot[i].h = 0;
    glyph_used = shelf_x = shelf_y = shelf_h = 0;
    dirty_top = 0, dirty_bottom = GLYPH_SHEET;
}

/** The glyph at kx, ky output px per font unit, its baseline on row b of an h-row cell; 0 when it does not fit. */
static const struct glyph_slot *glyph_get(u32 number, float kx, float ky, int b, int h)
{
    u32 qx = (u32)(kx * 65536.0f + 0.5f), qy = (u32)(ky * 65536.0f + 0.5f), i, at, start, j;
    const struct gr_outline *o = &glyph_outline[number];
    struct glyph_slot *slot;
    struct gr_warp across, up;
    float lo = 1e9f, hi = -1e9f, ylo = 1e9f, yhi = -1e9f;
    int left, w, top, rows, x, y;
    at = (number * 2654435761u ^ qx * 40503u ^ qy * 9973u ^ (u32)b * 131u ^ (u32)h) & (GLYPH_SLOTS - 1);
    for (i = 0; i < GLYPH_SLOTS; i++) {
        slot = &glyph_slot[(at + i) & (GLYPH_SLOTS - 1)];
        if (!slot->h)
            break;
        if (slot->number == number && slot->kx == qx && slot->ky == qy && slot->b == b && slot->h == h)
            return slot;
    }
    if (!glyph_has[number] || !o->points || h <= 0 || h > GLYPH_MAX)
        return 0;
    if (glyph_used >= GLYPH_SLOTS * 3 / 4) {
        glyph_clear();
        return glyph_get(number, kx, ky, b, h);
    }
    across = gr_across(o->stem, (int)o->stems, o->offset, kx);
    up = gr_up(&glyph_font.zones, o->bar, (int)o->bars, ky);
    for (i = 0; i < o->points; i++) {
        float v = gr_map(&across, o->point[2 * i] + o->offset), r = b - gr_map(&up, o->point[2 * i + 1]);
        lo = v < lo ? v : lo, hi = v > hi ? v : hi;
        ylo = r < ylo ? r : ylo, yhi = r > yhi ? r : yhi;
    }
    left = gr_floor(lo) - 1, w = -gr_floor(-hi) + 1 - left;
    top = gr_floor(ylo) - 1, rows = -gr_floor(-yhi) + 1 - top;
    if (w > GLYPH_MAX || rows > GLYPH_MAX)
        return 0;
    if (shelf_x + w + 1 >= GLYPH_SHEET)
        shelf_y += shelf_h + 1, shelf_x = shelf_h = 0;
    if (shelf_y + rows + 1 >= GLYPH_SHEET) {
        glyph_clear();
        return glyph_get(number, kx, ky, b, h);
    }
    for (i = 0; i < (u32)((w + 2) * rows); i++)
        glyph_acc[i] = 0;
    for (start = 0, j = 0; j < o->contours; start = o->end[j++])
        for (i = start; i < o->end[j]; i++) {
            u32 k = i + 1 < o->end[j] ? i + 1 : start;
            gr_line(glyph_acc, w + 2, rows,
                    gr_map(&across, o->point[2 * i] + o->offset) - left, b - top - gr_map(&up, o->point[2 * i + 1]),
                    gr_map(&across, o->point[2 * k] + o->offset) - left, b - top - gr_map(&up, o->point[2 * k + 1]));
        }
    gr_fill(glyph_acc, w + 2, w, rows, glyph_cover, w);
    gr_soften(glyph_cover, w, rows, w, glyph_soften[GLYPH_SOFTNESS]);
    for (y = 0; y < rows; y++)
        for (x = 0; x < w; x++)
            ((u32 *)glyph_pixels)[(shelf_y + y) * GLYPH_SHEET + shelf_x + x] = (u32)glyph_cover[y * w + x] << 24 | 0x808080;
    slot->number = number, slot->kx = qx, slot->ky = qy, slot->b = b, slot->h = h;
    slot->u = (u16)shelf_x, slot->v = (u16)shelf_y, slot->w = (u16)w, slot->left = (short)left;
    slot->rows = (u16)rows, slot->top = (short)top;
    dirty_top = shelf_y < dirty_top ? shelf_y : dirty_top;
    dirty_bottom = shelf_y + rows > dirty_bottom ? shelf_y + rows : dirty_bottom;
    shelf_x += w + 1, shelf_h = (u32)rows > shelf_h ? (u32)rows : shelf_h;
    glyph_used++;
    return slot;
}

/** The squish factor, at most `factor`, at which every line of s fits `width` layout px in whole-pixel steps;
    `factor` itself for text with icons or Japanese. */
static float glyph_line_fit(const char *s, u32 width, float factor)
{
    int advance[256], n = 0;
    float best = factor;
    const u8 *p = (const u8 *)s;
    if (!glyph_handle)
        return factor;
    for (;; p++) {
        if (!*p || *p == '\n') {
            float f = gr_fit(advance, n, (float)width, SCREEN_W * display_scale() / 1280.0f, factor);
            best = f < best ? f : best, n = 0;
            if (!*p)
                return best;
        } else if (*p == '[' && p[1] && p[2]) {
            p += 2;
        } else if (*p >= 0x20 && *p < 0x7F && n < 256) {
            advance[n++] = enrt_widths[GLYPH_LATIN + *p - 0x20] * FONT_CELL[0] / 24;
        } else {
            return factor;
        }
    }
}

static int round_even(double v)
{
    int i = (int)v;
    double f = v - i;
    return f > 0.5 ? i + 1 : f < 0.5 ? i : i + (i & 1);
}

static u32 colour_at(u32 a, u32 b, float t)
{
    u32 out = 0, k;
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    for (k = 0; k < 32; k += 8)
        out |= (u32)((int)(a >> k & 0xff) + (float)((int)(b >> k & 0xff) - (int)(a >> k & 0xff)) * t + 0.5f) << k;
    return out;
}

static void glyph_draw(u32 id, const struct frame *f)
{
    u32 i, *quad = (u32 *)f->arg[0], n = id == HOOK_GLYPH_FOUR_CORNERS ? 4 : 2,
        stride = id == HOOK_GLYPH_FOUR_CORNERS ? 6 : 4, number;
    u32 xlo = ~0u, xhi = 0, ylo = ~0u, yhi = 0, ulo = ~0u, uhi = 0, vlo = ~0u, vhi = 0, u0, u1, v0, v1;
    u32 c_top = 0, c_bottom = 0;
    const u32 *glyph = 0;
    const struct glyph_slot *slot;
    struct glyph_pen *chain;
    u32 ps = display_scale();
    float sx = SCREEN_W * ps / 1280.0f, sy = SCREEN_H * ps / 720.0f, factor = (float)active_fit.factor, kx, ky;
    int top, h, b, pen, x0, x1;
    if (!glyph_handle)
        return;
    for (i = 0; i < sizeof glyph_sites / sizeof *glyph_sites; i++)
        if (f->ret == glyph_sites[i][0])
            glyph = (const u32 *)(glyph_sites[i][1] ? f->edi : f->esi);
    if (!glyph)
        return;
    if (glyph[3] != glyph_last_x || glyph[4] != glyph_last_y)
        glyph_pass = 0, glyph_last_x = glyph[3], glyph_last_y = glyph[4];
    chain = &glyph_chain[glyph_pass < GLYPH_PASSES ? glyph_pass : GLYPH_PASSES - 1];
    glyph_pass++;
    number = glyph[2] - GLYPH_LATIN;
    if (glyph[2] < GLYPH_LATIN || number >= 128 || !glyph[5] || !glyph[6]) {
        chain->valid = 0;
        return;
    }
    for (i = 0; i < n; i++) {
        u32 xy = quad[12 + i * stride], yy = quad[13 + i * stride] & 0xffff, uv = quad[10 + i * stride];
        xlo = xy < xlo ? xy : xlo, xhi = xy > xhi ? xy : xhi;
        ylo = yy < ylo ? yy : ylo, yhi = yy > yhi ? yy : yhi;
        ulo = (uv & 0xffff) < ulo ? uv & 0xffff : ulo, uhi = (uv & 0xffff) > uhi ? uv & 0xffff : uhi;
        vlo = (uv >> 16) < vlo ? uv >> 16 : vlo, vhi = (uv >> 16) > vhi ? uv >> 16 : vhi;
    }
    if (xlo < 0x8000 || ylo < 0x8000) {
        chain->valid = 0;
        return;
    }
    kx = glyph[5] * sx * factor / 1200.0f, ky = glyph[6] * sy / 1200.0f;
    top = (int)((ylo - 0x8000) * ps) >> 4, h = (int)(((yhi - 0x8000) * ps + 15) >> 4) - top;
    /* The outlined draw 0x54B360 moves each pass's quad but not the glyph record, so only the quad has the baseline. */
    b = gr_round((float)((int)ylo - 0x8000) * ps / 16.0f + glyph_font.base * ky) - top;
    if (chain->valid && text_fit_carries(text_draws, chain->draw, glyph[4], chain->y, glyph[5], chain->w, glyph[6],
                                         chain->h, glyph[3], chain->x + chain->adv))
        pen = chain->pen + chain->step + round_even((glyph[3] - chain->x - chain->adv) * sx * factor);
    else
        pen = gr_round((float)((int)xlo - 0x8000) * ps / 16.0f);
    slot = glyph_has[number] ? glyph_get(number, kx, ky, b, h) : 0;
    chain->x = glyph[3], chain->y = glyph[4], chain->w = glyph[5], chain->h = glyph[6];
    chain->adv = enrt_widths[glyph[2]] * glyph[5] / 24;
    chain->pen = pen, chain->step = gr_step((int)chain->adv, sx * factor);
    chain->valid = 1, chain->draw = text_draws;
    if (!slot)
        return;
    glyph_flush();
    x0 = pen + slot->left, x1 = x0 + slot->w;
    /* The stock UVs start half a texel in and span a texel short (0x54B360), which would blur a glyph drawn 1:1. */
    u0 = slot->u * 16, u1 = u0 + slot->w * 16;
    v0 = slot->v * 16, v1 = v0 + (u32)slot->rows * 16;
    for (i = 0; i < n && n == 4; i++)
        if ((quad[13 + i * stride] & 0xffff) == ylo)
            c_top = quad[8 + i * stride];
        else
            c_bottom = quad[8 + i * stride];
    for (i = 0; i < n; i++) {
        u32 yy = quad[13 + i * stride], uv = quad[10 + i * stride];
        u32 xy = quad[12 + i * stride];
        u32 x = (u32)((xy == xlo ? x0 : x1) * 16 / (int)ps + 0x8000);
        u32 y = (u32)(((yy & 0xffff) == ylo ? top + slot->top : top + slot->top + slot->rows) * 16 / (int)ps + 0x8000);
        quad[12 + i * stride] = x;
        quad[13 + i * stride] = (yy & 0xffff0000u) | (y & 0xffff);
        if (n == 4 && c_top != c_bottom)
            quad[8 + i * stride] = colour_at(c_top, c_bottom, (float)((int)(y & 0xffff) - (int)ylo) / (yhi - ylo));
        quad[10 + i * stride] = ((uv >> 16) == vlo ? v0 : v1) << 16 | (((uv & 0xffff) == ulo ? u0 : u1) & 0xffff);
    }
    quad[6] = (u32)glyph_handle, quad[7] = (u32)(glyph_handle >> 32);
}

static void draw(const char *s, u32 x, u32 y, u32 layer)
{
    inner++;
    GAME_DRAW(s, x, y, layer, 0);
    inner--;
}


static u32 rows_of(const char *s)
{
    u32 rows = 1;
    for (; *s; s++)
        rows += *s == '\n';
    return rows;
}

static const char *wrap(const char *s, u32 width, char *out, u32 size);

/** s wrapped at the narrowest width, in 8 px steps, that takes no more rows than `lane` does. */
static const char *balanced_wrap(const char *s, u32 lane, char *out, u32 size)
{
    const char *full = wrap(s, lane, out, size);
    u32 rows = rows_of(full), width;
    if (full == out && rows > 1)
        for (width = measure(s) / rows; width < lane; width += 8)
            if (rows_of(wrap(s, width, out, size)) <= rows)
                return out;
    return wrap(s, lane, out, size);
}

static const char *wrap(const char *s, u32 width, char *out, u32 size)
{
    char *o = out, *line = out, *space = 0;
    if (!s || !*s || len(s) >= size)
        return s;
    while (*s) {
        u8 c = *s;
        char *at = o;
        *o++ = *s++;
        if ((c >= 0x81 && c <= 0x9f) || c >= 0xe0)
            if (*s)
                *o++ = *s++;

        if (c == '[' && s[0] && s[1])
            *o++ = *s++, *o++ = *s++;
        *o = 0;
        if (c == '\n')
            line = o, space = 0;
        else if (c == ' ')
            space = at > line ? at : 0;
        else if (space && measure(line) >= width)
            *space = '\n', line = space + 1, space = 0;
    }
    return out;
}

#define NAMES ((const u32 *)((const u8 *)enrt_table + enrt_table[1]))
#define OVERRIDES (NAMES + 1 + NAMES[0])
#define NAME_PARTS 890
#define WEAPON_PART(i) (*(const char *const *)(0x6FA5F8 + 8 * (i)))

static const char *part(u32 i)
{
    return i < NAMES[0] && NAMES[1 + i] ? (const char *)enrt_table + NAMES[1 + i] : NAME_PART(i);
}


static u32 part_index(u32 p)
{
    u32 i;
    for (i = 0; i < NAME_PARTS && i < NAMES[0]; i++)
        if ((u32)NAME_PART(i) == p)
            return i;
    return -1;
}


/** The English of the name or weapon slot that holds the pointer s, or 0 without an override. Slots can hold equal
    text, so s must be the game's own pointer, never a copy. */
static const char *overridden_part(const char *s)
{
    u32 i, slot;
    for (i = 0; i < OVERRIDES[0]; i++) {
        slot = OVERRIDES[1 + i];
        if ((slot < NAME_PARTS ? NAME_PART(slot) : WEAPON_PART(slot - NAME_PARTS)) == s)
            return (const char *)enrt_table + NAMES[1 + slot];
    }
    return 0;
}


static int prefix(const char *s)
{
    u32 n = len(s);
    return n && s[n - 1] == ' ';
}


static char *compose(char *dst, u32 surname, u32 given)
{
    const char *a = part(surname), *b = part(given);
    if (surname == given)
        copy(dst, a);
    else if (prefix(a))
        copy(copy(dst, a), b);
    else {
        char *d = copy(dst, b);
        *d++ = ' ';
        copy(d, a);
    }
    return dst;
}


static u32 name_cells(u32 surname, u32 given)
{
    char name[96];
    return (width24(compose(name, surname, given)) + 23) / 24;
}

static char wrapped[512], window_text[256], message_text[256], printed_name[96], line_text[512], flat_text[512];
static char wide_text[WIDE_TEXT];

static int listed(u32 ret, const u32 *sites, u32 count)
{
    while (count--)
        if (sites[count] == ret)
            return 1;
    return 0;
}

#define WIDE_WRITE(ret) listed(ret, enrt_wide_writes, sizeof enrt_wide_writes / sizeof *enrt_wide_writes)
#define WIDE_READ(ret) listed(ret, enrt_wide_reads, sizeof enrt_wide_reads / sizeof *enrt_wide_reads)
#define CAST_SLOT ((u32 (*)(u32))0x4F8CB0)
#define CAST_RECORDS (*(const u8 *const *)0x9C8FD0)


static const u32 boxed[][3] = {LANE_BOXED};

static void fit_message(const char *s, u32 extra)
{
    static short stock_w, stock_x, grown_w, grown_x;
    u8 w = FONT_CELL[0], h = FONT_CELL[1];
    u32 tw, th, step;
    if (MESSAGE_WIDTH != grown_w || MESSAGE_X != grown_x)
        stock_w = MESSAGE_WIDTH, stock_x = MESSAGE_X;
    MESSAGE_WIDTH = stock_w, MESSAGE_X = stock_x;
    FONT_CELL[0] = (u8)MESSAGE_CELL[0], FONT_CELL[1] = (u8)MESSAGE_CELL[1];
    for (;;) {
        inner++;
        GAME_MEASURE(wrap(s, MESSAGE_WIDTH, wrapped, sizeof wrapped), &tw, &th);
        inner--;
        if (th + extra <= (u32)MESSAGE_HEIGHT || MESSAGE_WIDTH >= LANE_MESSAGE_MOST)
            break;
        step = LANE_MESSAGE_MOST - MESSAGE_WIDTH < 24 ? LANE_MESSAGE_MOST - MESSAGE_WIDTH : 24;
        MESSAGE_WIDTH += step, MESSAGE_X -= step / 2;
    }
    grown_w = MESSAGE_WIDTH, grown_x = MESSAGE_X;
    FONT_CELL[0] = w, FONT_CELL[1] = h;
}

static const char *flat(const char *s)
{
    char *p;
    if (!s || len(s) >= sizeof flat_text)
        return s;
    copy(flat_text, s);
    for (p = flat_text; *p; p++)
        if (*p == '\n')
            *p = ' ';
    return flat_text;
}


/** A page's draw site, cell (width 0 keeps the stock cell and pitch), pitch, origin, the width its lines wrap at in that
    cell, the width of its box, and whether its lines centre on y. */
enum page_column {
    PAGE_SITE, PAGE_CELL_W, PAGE_CELL_H, PAGE_PITCH, PAGE_X, PAGE_Y, PAGE_WRAP, PAGE_BOX, PAGE_CENTRED, PAGE_COLUMNS
};
static const u32 pages[][PAGE_COLUMNS] = {TEXT_BOX_PAGES};

/** Wraps wider than `width`, up to twice it, to keep to `lines` lines: the draw must condense the text back into
    width. */
static const char *wrap_lines(const char *s, u32 width, u32 lines)
{
    const char *w = s, *p;
    u32 at, n;
    for (at = width; at < 2 * width; at += 4) {
        w = wrap(s, at, line_text, sizeof line_text);
        for (n = 1, p = w; p && *p; p++)
            n += *p == '\n';
        if (n <= lines)
            break;
    }
    return w;
}

static u32 page(struct frame *f, const u32 *row)
{
    u8 w = FONT_CELL[0], h = FONT_CELL[1], pitch = FONT_CELL[2];
    const char *s, *p;
    u32 lines, y = row[PAGE_Y];
    if (!f->arg[0])
        return 0;
    if (row[PAGE_CELL_W])
        FONT_CELL[0] = (u8)row[PAGE_CELL_W], FONT_CELL[1] = (u8)row[PAGE_CELL_H], FONT_CELL[2] = (u8)row[PAGE_PITCH];
    s = wrap(flat((const char *)f->arg[0]), row[PAGE_WRAP], line_text, sizeof line_text);
    if (row[PAGE_CENTRED]) {
        for (lines = 1, p = s; *p; p++)
            lines += *p == '\n';
        y -= (FONT_CELL[1] + (lines - 1) * FONT_CELL[2]) / 2;
    }
#ifdef ENRT_TEST
    test_text(HOOK_DRAW_TEXT, f, s, row[PAGE_X], y, measure(s));
#endif
    draw_fit(s, row[PAGE_X], y, f->arg[3], f->arg[4], row[PAGE_BOX], 0);
    FONT_CELL[0] = w, FONT_CELL[1] = h, FONT_CELL[2] = pitch;
    return 1;
}


static const char *history(const char *s)
{
    static char out[512];
    const char *en;
    char *p;
    if (len(s) >= sizeof out)
        return s;
    copy(out, s);
    for (p = out; *p; p++)
        if (p[0] == '[' && p[1] == '1' && p[2] >= '2' && p[2] <= '5')
            p[1] = '0', p[2] = "3142"[p[2] - '2'];
    en = enrt_translate(out);
    if (en == out || len(en) >= sizeof out)
        return s;
    copy(out, en);
    for (p = out; *p; p++)
        if (p[0] == '[' && p[1] == '0' && p[2] >= '1' && p[2] <= '4')
            p[1] = '1', p[2] = "3524"[p[2] - '1'];
    return out;
}


static u32 description(struct frame *f, u32 width, u8 pitch)
{
    u8 stock = FONT_CELL[2];
    FONT_CELL[2] = pitch;
    draw_fit(wrap(flat((const char *)f->arg[0]), width, line_text, sizeof line_text),
             f->arg[1], f->arg[2], f->arg[3], f->arg[4], width, 0);
    FONT_CELL[2] = stock;
    return 1;
}


/** Draws a column at cell (0 keeps the stock one) and pitch, condensed into width past `lines` lines. */
static u32 fit_lines(struct frame *f, u32 width, u32 lines, u8 cell, u8 pitch)
{
    u8 cell_w = FONT_CELL[0], cell_h = FONT_CELL[1], stock = FONT_CELL[2];
    if (cell)
        FONT_CELL[0] = FONT_CELL[1] = cell;
    FONT_CELL[2] = pitch;
    draw_fit(wrap_lines(flat((const char *)f->arg[0]), width, lines), f->arg[1], f->arg[2], f->arg[3], f->arg[4], width, 0);
    FONT_CELL[0] = cell_w, FONT_CELL[1] = cell_h, FONT_CELL[2] = stock;
    return 1;
}

#define DESCRIBED_PITCH 24
static const u32 described[][2] = {LANE_DESCRIBED};

static const u32 single_line[][2] = {
    {0x595BF9, 284}, {0x556ED0, 289}, {0x55B699, 293},
    {0x53693D, 269}, {0x535EE7, 305}, {0x594F77, 229},
    {0x543382, 175}, {0x5950EC, 256}, {0x52B6FD, 181},
    {0x5983CB, 276}, {0x52E78F, 196}, {0x533469, 170},
    {0x538C65, 835}, {0x536742, 252}, {0x536785, 252},
    {0x5A6805, 705}, {0x580811, 705},
};

static u32 single_width(u32 caller)
{
    u32 i;
    for (i = 0; i < sizeof single_line / sizeof *single_line; i++)
        if (caller == single_line[i][0])
            return single_line[i][1];
    return 0;
}

static double army_fit = 1.0;

/** Sets army_fit from the stock army loop's frame (0x5889D0), so f must be the frame of its name draw
    (ARMY_NAME_DRAW). Side 2 counts only when 0x5889E4-0x588A33 draws it. */
static void army_line(const struct frame *f)
{
    const u32 *loop = f->arg + 5;
    u32 count = loop[7], stage = loop[58], i, names = 0, fixed = 0, shown = 0;
    u32 flag = *(const u32 *)(*(const u32 *)0xC54AF0 + 0xF4);
    unsigned long long mask = flag ? 0x15971a0cull : 0x04c3b52f2b964eb4ull;
    u8 shift = (u8)(flag ? stage : stage - 0x48);
    for (i = 0; i < 3; i++) {
        u32 side = i == 2 ? 1 : i ? 2 : 0;
        const char *s;
        if (side == 2 && (count == 2 || !loop[10] || shift >= 64 || !(mask >> shift & 1)))
            continue;
        s = enrt_translate(*(const char *const *)(ARMY_NAMES + 4 * loop[8 + side]));
        *(text_fit_latin(s) ? &names : &fixed) += measure(s);
        shown++;
    }
    army_fit = text_fit_names(names, fixed + (shown ? shown - 1 : 0) * ARMY_GAP, ARMY_ROOM);
}

static u32 army_width(const char *s)
{
    u32 w = measure(s);
    return text_fit_latin(s) ? (u32)(w * army_fit) : w;
}

static int name_end;

static void row_columns(struct frame *f)
{
    const char *s = (const char *)f->arg[0];
    u32 w, lane;
    if (!s)
        return;
    switch (f->ret) {
    case 0x52E78F: case 0x52E8BF:
        w = measure(s), lane = single_width(f->ret);
        name_end = (int)f->arg[1] + (int)(lane && w > lane ? lane : w);
        break;
    case 0x52E7C3: case 0x52E8E9:
        f->arg[1] = (u32)(name_end + 0x43 - 0x39);
        break;
    case 0x52E7EE: case 0x52E910:
        f->arg[1] += 0x154 - 0xE0 - measure(s);
        break;
    case 0x533497:
        f->arg[1] += 0xF8 - 0x65 - measure(s);
        break;
    case 0x5973F5: case 0x5974CC:
        f->arg[1] -= 8 * (u32)lstrlenA(s);
        break;
    }
}


#define PLAIN_BOX_CALL 0x594A0D
#define BOXES 64
static struct box { u32 site, turn; int x, y, w, h, grow; } boxes[2][BOXES];
static u32 box_count[2], box_now;
static char box_text[512];

static void box_drawn(u32 id, struct frame *f)
{
    struct box *b, *last = boxes[box_now ^ 1];
    u32 i, turn = 0;
    if ((id == HOOK_PLAIN_BOX && f->ret == PLAIN_BOX_CALL) || box_count[box_now] == BOXES)
        return;
    for (i = 0; i < box_count[box_now]; i++)
        turn += boxes[box_now][i].site == f->ret;
    b = &boxes[box_now][box_count[box_now]++];
    b->site = f->ret, b->turn = turn, b->grow = 0;
    b->x = (int)f->arg[0], b->y = (int)f->arg[1], b->w = (int)f->arg[3], b->h = (int)f->arg[4];
    for (i = 0; i < box_count[box_now ^ 1]; i++)
        if (last[i].site == b->site && last[i].turn == turn)
            f->arg[4] += last[i].grow;
}


static u32 fit_box(struct frame *f)
{
    const char *s = (const char *)f->arg[0];
    int x = (int)f->arg[1], y = (int)f->arg[2], inset, width, lines = 1, foot;
    struct box *b = 0, *c = boxes[box_now];
    u32 i;
    for (i = 0; i < box_count[box_now]; i++, c++)
        if (c->x <= x && x < c->x + c->w && c->y <= y && y < c->y + c->h && (!b || c->w * c->h < b->w * b->h))
            b = c;
    if (!b)
        return 0;
    inset = x - b->x < 8 ? 8 : x - b->x > 16 ? 16 : x - b->x;
    width = b->x + b->w - inset - x;
    if (width < 96)
        return 0;
    if ((int)measure(s) > width)
        f->arg[0] = (u32)(s = wrap(s, (u32)width, box_text, sizeof box_text));
    for (; *s; s++)
        lines += *s == '\n';
    foot = y + FONT_CELL[1] + (lines - 1) * FONT_CELL[2] - (b->y + b->h);
    if (foot > 0 && foot + inset > b->grow)
        b->grow = foot + inset;
    return (u32)width;
}


#define KEY_GAP 14
#define KEY_TEXT 56
static const u32 key_first[][2] = {
    {0x593525, 0x593537},
    {0x59360F, 0x59361F},
    {0x59365A, 0x593666},
};


#define DIALOG_PLATE_1 0x54F5B7
#define DIALOG_PLATE_2 0x54F691
static struct plate { char name[96]; u32 x, y, layer, mode, colour; u8 alpha; } plates[2];
static u32 plate_count;

static WCHAR root[MAX_PATH];
static HANDLE runtime_log = INVALID_HANDLE_VALUE;
#define RAW_ENABLED (runtime_log != INVALID_HANDLE_VALUE)
static int english;
static u32 text_saved, voice_saved;
#ifdef ENRT_TEST
#define VOICES_JAPANESE (voice_saved || test_stock_voices)
#else
#define VOICES_JAPANESE voice_saved
#endif
static u32 rows;
static u32 reloads;
static FILETIME table_stamp;
#define VOICE_BANK L"voice\\Voice.bin"
#define FONT_ENTRY 4059

static void note_value(const char *s, u32 value);
/** Writes a line of text to runtime.log. */
#define note_text(s) note_value(s, 0)
static void note_line(const char *s, const u32 *value);
#include "patch_group.h"

static struct patch_group startup_edits = {.executable = 1};

static int write_at(u32 va, const u8 *bytes, u32 n)
{
    return patch_stage(&startup_edits, (void *)va, bytes, n);
}
static void put32(u8 *p, u32 v);

static WCHAR *path(WCHAR *out, const WCHAR *name)
{
    lstrcpyW(out, root);
    lstrcatW(out, name);
    return out;
}


#include "incident.h"
#include "private_dump.h"
#include "crash_log.h"

static void patch_emergency(void)
{
    incident_warning(WARNING_RESTORE);
    RECORD(15, RUNTIME_END, 2);
    TerminateProcess(GetCurrentProcess(), ERROR_WRITE_FAULT);
}

static int live_commit(struct patch_group *group, DWORD warning)
{
    enum patch_result result = patch_finish(group, 1);
    if (result == PATCH_UNSAFE)
        patch_emergency();
    if (result != PATCH_OK)
        incident_warning(warning);
    return result == PATCH_OK;
}

static u8 *load(const WCHAR *name, u32 *size)
{
    HANDLE file = CreateFileW(name, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, 0,
                              OPEN_EXISTING, 0, 0);
    u8 *data = 0;
    DWORD got;
    if (file == INVALID_HANDLE_VALUE)
        return 0;
    *size = GetFileSize(file, 0);
    if (*size != INVALID_FILE_SIZE && (data = HeapAlloc(GetProcessHeap(), 0, *size + 1))) {
        if (ReadFile(file, data, *size, &got, 0) && got == *size)
            data[*size] = 0;
        else
            HeapFree(GetProcessHeap(), 0, data), data = 0;
    }
    CloseHandle(file);
    return data;
}


static const u32 *load_table(void)
{
    WCHAR name[MAX_PATH];
    u32 size;
    u32 *t = (u32 *)load(path(name, L"table.bin"), &size);
    if (t && !table_ok(t, size)) {
        HeapFree(GetProcessHeap(), 0, t);
        t = 0;
    }
    return t;
}

static int table_time(FILETIME *stamp)
{
    WCHAR name[MAX_PATH];
    WIN32_FILE_ATTRIBUTE_DATA a;
    if (!GetFileAttributesExW(path(name, L"table.bin"), GetFileExInfoStandard, &a))
        return 0;
    *stamp = a.ftLastWriteTime;
    return 1;
}


static void reload(void)
{
    static DWORD checked;
    FILETIME stamp;
    const u32 *t;
    if (!english || GetTickCount() - checked < 1000)
        return;
    checked = GetTickCount();
    if (!table_time(&stamp) || !CompareFileTime(&stamp, &table_stamp))
        return;
    table_stamp = stamp;
    if ((t = load_table())) {


        enrt_table = t;
        reloads++;
        note_value("reloaded table.bin", reloads);
    } else
        note_text("reload refused: table.bin is damaged");
}


#include "musou.h"
static struct loose { u32 key, size, dir; } *loose;
static u32 loose_count;
static const WCHAR *const loose_dirs[3] = {L"entries\\", L"captions\\", L"captions\\voice\\"};
#define VOICE_DIR 2
#define ARCHIVE_WHOLE ((u32 (__attribute__((thiscall)) *)(u32, u32))0x5D0540)
#define GAME_HEAP ((u32 (*)(void))0x5D3670)
#define HEAP_ALLOC ((u8 *(__attribute__((thiscall)) *)(u32, u32, u32))0x5D3500)
#define GAME_FREE ((void (*)(void *))0x41BE80)

/** Lists the entries the installer wrote. Runs at start, before anything is patched; 0 after logging a refusal. */
static int index_entries(void)
{
    WCHAR name[MAX_PATH];
    WIN32_FIND_DATAW found;
    HANDLE find;
    u32 dir, room = 0;
    for (dir = 0; dir < 3; dir++) {
        if ((find = FindFirstFileW(lstrcatW(path(name, loose_dirs[dir]), L"*.bin"), &found)) == INVALID_HANDLE_VALUE)
            continue;
        do {
            const WCHAR *c = found.cFileName;
            u32 key = 0;
            for (; *c >= '0' && *c <= '9'; c++)
                key = key * 10 + *c - '0';
            if (c != found.cFileName && !lstrcmpiW(c, L".bin")
                && (english || (!dir && (key == FONT_ENTRY || grip_entry(key))))) {
                if (loose_count == room) {
                    void *grown = loose ? HeapReAlloc(GetProcessHeap(), 0, loose, 2 * room * sizeof *loose)
                                        : HeapAlloc(GetProcessHeap(), 0, 256 * sizeof *loose);
                    if (!grown) {
                        FindClose(find);
                        return startup_problem(REASON_MEMORY), note_value("refused: no memory for the list of wozmod's entries, at", loose_count), 0;
                    }
                    room = loose ? 2 * room : 256;
                    loose = grown;
                }
                loose[loose_count].key = key, loose[loose_count].dir = dir;
                loose[loose_count++].size = found.nFileSizeLow;
            }
        } while (FindNextFileW(find, &found));
        FindClose(find);
    }
    return 1;
}

/** The installer's entry to serve for key, or 0 for the stock one. Ask at each read: the voice setting can change
    between two. */
static struct loose *served(u32 key)
{
    struct loose *found = 0;
    u32 i;
    for (i = 0; i < loose_count; i++)
        if (loose[i].key == key && !(loose[i].dir == VOICE_DIR && VOICES_JAPANESE)
            && (!found || loose[i].dir == VOICE_DIR))
            found = &loose[i];
    return found;
}


#define VOICE_KEY 0x161C
#define VOICE_SLOT 0x4EF84
#define VOICE_TAG 0x80000000u
#define VOICE_MODE (*(volatile u32 *)0x801F24)

#define NARRATION_STATE (*(const u8 *volatile *)0xC2F250)
#define NARRATION_PAGES 60u
#define NARRATION_VOICE_START ((u32 (*)(u32))0x560600)
#define STILL_STATE (*(const u8 *volatile *)0xC5D528)
#define STILL_Z_STATE (*(const u8 *volatile *)0xC5D504)
#define STILL_SCENES 56u
#define STILL_VOICE_START ((u32 (__attribute__((regparm(1))) *)(u32))0x59B420)
#define STORY_KIND (*(volatile u32 *)0x801A9C)

enum page_kind { PAGE_NONE, PAGE_NARRATION, PAGE_STILL, PAGE_STILL_Z };

/** The voice-keyed screen that owns a text draw or glyph count at ret. A screen's draw and count must give the same
    kind, or its text reveal stops at another row's length. */
static enum page_kind page_kind(u32 ret, u32 id)
{
    if (ret == NARRATION_DRAW || (id == HOOK_GLYPH_COUNT && ret >= NARRATION_CODE && ret < NARRATION_CODE_END))
        return PAGE_NARRATION;
    if (ret == STILL_DRAW || (id == HOOK_GLYPH_COUNT && ret >= STILL_CODE && ret < STILL_CODE_END))
        return PAGE_STILL;
    if (ret == STILL_Z_DRAW)
        return PAGE_STILL_Z;
    if (id == HOOK_GLYPH_COUNT) {
        static const u32 z_counts[] = {STILL_Z_COUNTS};
        u32 i;
        for (i = 0; i < sizeof z_counts / sizeof *z_counts; i++)
            if (ret == z_counts[i])
                return PAGE_STILL_Z;
    }
    return PAGE_NONE;
}

/** The voice id that plays with the line being drawn or counted, or 10000, which voice_key refuses, for none. */
static u32 page_voice(enum page_kind kind)
{
    const u8 *state = kind == PAGE_NARRATION ? NARRATION_STATE : kind == PAGE_STILL ? STILL_STATE : STILL_Z_STATE;
    u32 at;
    if (!state)
        return 10000;
    at = *(const u32 *)(state + (kind == PAGE_NARRATION ? 0xB4 : 0x30));
    if (kind == PAGE_NARRATION)
        return at < NARRATION_PAGES ? NARRATION_VOICE_START(at) + state[0xB9] : 10000;
    if (kind == PAGE_STILL_Z)
        return (STORY_KIND == 4 || !VOICE_MODE ? 0x4C4u : 0x250u) + at;
    return at < STILL_SCENES ? STILL_VOICE_START(at) + still_voice_line(at, state[0x35]) : 10000;
}

/** The English that s has for its own voice, or 0 when it has none. */
static const char *event_line(const char *s, u32 ret, u32 id)
{
    static char key[512];
    const char *en;
    enum page_kind kind = page_kind(ret, id);
    if (kind != PAGE_NONE) {
        if (!voice_key(s, page_voice(kind), key, sizeof key))
            return 0;
    } else if ((ret != 0x49DACE && ret != 0x49DB4C) || !event_line_key(s, VOICE_MODE, key, sizeof key))
        return 0;
    if (!VOICES_JAPANESE) {
        char *tag = key;
        while (*tag)
            tag++;
        tag[-5] = 'E';
        if ((en = enrt_translate(key)) != key)
            return en;
        tag[-5] = 'V';
    }
    en = enrt_translate(key);
    return en == key ? 0 : en;
}
#define VOICE_STAGE (*(volatile u8 *)0x801AA0)
#define VOICE_PLAY ((void (__attribute__((thiscall)) *)(const u8 *, u32, u32, u32, u32))0x5D7BF0)
static HANDLE voice_bank = INVALID_HANDLE_VALUE;
static u32 *voice_table, voice_ids;
static u32 japanese_noted[0x10000 / 32];
#define READER_IDLE ((u32 (*)(void))0x5D0D20)
#define READER_FREE ((u32 (*)(u32))0x5D9AE0)
#define VOICE_START_BODY 0x513731
#define VOICE_END (VOICE_MODE ? 0x1FFu : 0x150u)
#define VOICE_BASE (VOICE_MODE ? 0x8F4u : 0xAF3u)
static struct voice_play kept_play = {VOICE_NONE, 0, {0}, VOICE_NONE, 0, {{0}}, 0, 0};


#define SE_KEY 0xFD9
#define SE_BANK L"voice\\SE.bin"
static HANDLE se_bank = INVALID_HANDLE_VALUE;
static u32 *se_table, se_banks, se_growth;
static struct se_held se_held;
#define SE_LOAD ((int (*)(u32, u32, u32))0x5D65A0)
static int se_load(u32 channel, u32 slot, u32 bank)
{
    return SE_LOAD(channel, slot, bank);
}

static int se_english(u32 bank)
{
    return bank < se_banks && se_table[4 * bank + 1];
}

#define STAGE_MAP (*(volatile u32 *)SE_MAP_AT)
static struct se_cutoff se_cut;
static int se_playing(unsigned char *m, unsigned int handle)
{
    u32 state;
    ((int (__thiscall *)(void *, u32, u32 *))0x670730)(*(void **)(*(u8 **)(m + 4) + 0xC), handle, &state);
    return state & 1;
}
static void se_stop(unsigned char *m, const unsigned int *slot)
{
    ((u32 (__thiscall *)(void *, u32, u32, u32, u32))0x5D5D80)(m, slot[1], slot[2], slot[3], slot[4]);
}
static unsigned int se_release(unsigned char *m, unsigned int i)
{
    return ((u32 (__thiscall *)(void *, u32))0x5D5DC0)(m, i);
}
static const struct se_stock se_routines = {se_playing, se_stop, se_release};


static HANDLE open_bank(const WCHAR *file, u32 max, u32 words, u32 **table, u32 *count)
{
    WCHAR name[MAX_PATH];
    DWORD got;
    u32 n;
    HANDLE f = CreateFileW(path(name, file), GENERIC_READ, FILE_SHARE_READ, 0, OPEN_EXISTING, 0, 0);
    if (f == INVALID_HANDLE_VALUE)
        return f;
    if (ReadFile(f, &n, 4, &got, 0) && got == 4 && n && n <= max
        && (*table = HeapAlloc(GetProcessHeap(), 0, 4 * words * n))
        && ReadFile(f, *table, 4 * words * n, &got, 0) && got == 4 * words * n)
        return *count = n, f;
    CloseHandle(f);
    return INVALID_HANDLE_VALUE;
}

#define LIPS_BANK L"voice\\Lips.bin"
#define SLOTS_BANK L"voice\\Slots.bin"
static u8 *slots;
static u32 slots_size;
#define GAINS_BANK L"voice\\Gains.bin"
static u8 *gains;
static u32 gains_size;
static struct dialogue_level dialogue;
static u8 *lips;
static u32 lips_size;

/** The pushes of the sound pool's size: the first allocates it, once, at boot. */
#define SOUND_POOL_ALLOCATE 0x5C9E43
#define SOUND_POOL_CREATE 0x5CA4D8
#define STOCK_SOUND_POOL 0x6300000
/** Adds to the pool what the English banks add to the most a battle loads. Call before the game boots. */
static int grow_sound_pool(void)
{
    u32 size = STOCK_SOUND_POOL + se_growth;
    note_value("sound pool:", size);
    return write_at(SOUND_POOL_ALLOCATE + 1, (const u8 *)&size, 4)
           && write_at(SOUND_POOL_CREATE + 1, (const u8 *)&size, 4);
}

#include "game_heap.h"
/** Where the game's allocator (0x5D3500) gives up: xor eax, eax, pop esi and ret 8, with the alignment and the size on
    the stack. */
#define GAME_HEAP_REFUSES 0x5D352B
#define GAME_HEAP_FREE 0x5D3550
/** Lets the game's heap take blocks of the process heap once its own block is full. Call before the game boots. */
static int extend_game_heap(void)
{
    u8 refused[6] = {0x5E, 0xE9}, freed[5] = {0xE9};
    put32(refused + 2, (u32)heap_overflow - (GAME_HEAP_REFUSES + 6));
    put32(freed + 1, (u32)game_heap_free - (GAME_HEAP_FREE + 5));
    return write_at(GAME_HEAP_REFUSES, refused, 6) && write_at(GAME_HEAP_FREE, freed, 5);
}

/** Opens the voice files. Runs at start, before anything is patched; 0 after logging a refusal for each bad one. */
static int open_voices(void)
{
    WCHAR name[MAX_PATH];
    DWORD got;
    int ok = 1;
    voice_bank = open_bank(VOICE_BANK, 0x10000, 2, &voice_table, &voice_ids);
    if (voice_bank == INVALID_HANDLE_VALUE)
        ok = 0, startup_problem(REASON_VOICE), note_text("refused: wozmod\\voice\\Voice.bin is missing or damaged");
    else
        note_value("English voice ids:", voice_ids);
    slots = load(path(name, SLOTS_BANK), &slots_size);
    if (!slots_ok(slots, slots_size))
        ok = 0, startup_problem(REASON_SLOTS), note_value("refused: wozmod\\voice\\Slots.bin is missing or damaged", slots_size);
    else
        note_value("Slots.bin bytes:", slots_size);
    gains = load(path(name, GAINS_BANK), &gains_size);
    if (!gains_ok(gains, gains_size))
        ok = 0, startup_problem(REASON_GAINS), note_value("refused: wozmod\\voice\\Gains.bin is missing or damaged", gains_size);
    lips = load(path(name, LIPS_BANK), &lips_size);
    if (!lips_ok(lips, lips_size))
        ok = 0, startup_problem(REASON_LIPS), note_value("refused: wozmod\\voice\\Lips.bin is missing or damaged", lips_size);
    else
        note_value("Lips.bin bytes:", lips_size);
    se_bank = open_bank(SE_BANK, 0x7E, 4, &se_table, &se_banks);
    if (se_bank == INVALID_HANDLE_VALUE || !ReadFile(se_bank, &se_growth, 4, &got, 0) || got != 4 || !se_growth
        || se_growth > 0x8000000)
        ok = 0, startup_problem(REASON_EFFECTS), note_text("refused: wozmod\\voice\\SE.bin is missing or damaged");
    else
        note_value("English SE banks:", se_banks);
    return ok;
}


static const u32 *english_voice(u32 id)
{
    const u32 *e = voice_table + 2 * id;
    return !VOICES_JAPANESE && id < voice_ids && e[1] && e[1] <= VOICE_SLOT ? e : 0;
}

/** The lip block timed to the English clip of a line's voice index, or 0 to keep the stock block. */
static const u8 *english_lips(u32 index)
{
    const u32 *e;
    u32 id = VOICE_BASE + index;
    if (!lips || index >= (VOICE_MODE ? 0x1FFu : 0x150u) || !english_voice(id) || lips_size < 4
        || id >= *(const u32 *)lips || 4 + 8 * id + 8 > lips_size)
        return 0;
    e = (const u32 *)(lips + 4) + 2 * id;
    return e[1] >= 0x20 && e[0] <= lips_size && e[1] <= lips_size - e[0] ? lips + e[0] : 0;
}

static int reader_idle(void)
{
    return READER_IDLE() != 0;
}

/* VOICE_START_BODY is 0x513720 past its free check, where the game has already pushed ecx. */
#define STR_(x) #x
#define STR(x) STR_(x)
__asm__(".text\nvoice_start_body:\n\tpushl %ecx\n\tpushl $" STR(VOICE_START_BODY) "\n\tret\n");
extern u32 voice_start_body(u32 play, u32 next) __asm__("voice_start_body");
static int stock_voice_start(u32 play, u32 next)
{
    return READER_FREE(0) && voice_start_body(play, next);
}

static void voice_start_note(const char *what, const struct voice_start *s, u32 frames)
{
    char line[160], ids[2][8];
    u32 base = VOICE_BASE, i, lines[2] = {s->play, s->next};
    for (i = 0; i < 2; i++)
        wsprintfA(ids[i], lines[i] < VOICE_END ? "0x%04X" : "-", base + lines[i]);
    wsprintfA(line, "%s %u frames, play %s, load %s", what, frames, ids[0], ids[1]);
    note_text(line);
}
static const struct voice_stock voice_stock = {reader_idle, stock_voice_start, voice_start_note};

#define EVENT_ARRAY(va) (*(u8 *volatile *)((va) + 0x40 * *(volatile u32 *)0x89A370))
#define EVENT_ACTORS (*(volatile u32 *)(0x89AA24 + 0x40 * *(volatile u32 *)0x89A370))
#define VOICE_MANAGER (*(const u8 *const volatile *)0xE00404)
#define SOUND_STATUS ((u32 (__attribute__((thiscall)) *)(u8 *, u32, u32 *, u32))0x670900)
#define STREAM_POSITION ((u32 (__attribute__((thiscall)) *)(u8 *, u32 *, u32 *, u32 *, u32 *))0x678780)
static struct lip_clock lip_clock;
#define VOICE_CURRENT (*(volatile u32 *)0xC0E594)

/** Fills waits with the voice id whose play waits on each voice buffer, and returns it. */
static const u32 *voice_waiting(u32 waits[2])
{
    voice_waits(&kept_play, VOICE_CURRENT, VOICE_BASE, VOICE_END, waits);
    return waits;
}

/** The player state of voice buffer b's stream (lip_clock.h), or 0 for none, with the samples heard so far in *played.
    *rate is filled only while it is 0. Buffer b plays on sound channel b (0x5D8590). */
static u32 lip_stream(u32 b, u32 *played, u32 *rate)
{
    const u8 *vm = VOICE_MANAGER;
    u8 *engine, *rec, *stream;
    u32 i, status[16];
    if (!vm || !*(u8 **)(vm + 4) || !(engine = *(u8 **)(*(u8 **)(vm + 4) + 0xC)) || b >= *(u32 *)(engine + 0x50))
        return 0;
    rec = *(u8 **)(engine + 0x4C) + b * 0x7C, i = *(u32 *)(rec + 8);
    if (i >= *(u32 *)(engine + 0x24))
        return 0;
    stream = *(u8 **)(engine + 0x20) + i * 0x588;
    if (!*(volatile u32 *)(stream + 8 + 0x418))
        return 0;
    if (!*rate && SOUND_STATUS(engine, b, status, 0) == 0 && status[0] & 1)
        *rate = status[4];
    return STREAM_POSITION(stream + 0x398, 0, 0, played, 0);
}

static float *lip_slot(u32 slot, u32 *length)
{
    u8 *actors = EVENT_ARRAY(0x89A9F0), *tracks = EVENT_ARRAY(0x89A9F8), *times = EVENT_ARRAY(0x89AA04);
    u8 *flags = EVENT_ARRAY(0x89AA14), *track = tracks + slot * 0x10;
    *length = 0;
    if (slot >= EVENT_ACTORS || !actors || !*(u32 *)(actors + slot * 4) || !tracks || !times)
        return 0;
    if (*(u32 *)track && *(u8 **)(track + 4) && !(flags && *(u32 *)(flags + slot * 4) & 0x20))
        *length = *(u32 *)(*(u8 **)(track + 4) + 0xC);
#ifdef ENRT_TEST
    if (test_lip_event_clock)
        *length = 0;
#endif
    return (float *)(times + slot * 4);
}

#ifdef ENRT_TEST
static void lip_stall(void)
{
    static u32 stalled = LIP_NO_VOICE;
    u32 b, played, rate;
    for (b = 0; b < 2 && test_lip_stall; b++) {
        const struct lip_line *l = &lip_clock.line[b];
        if (l->phase != LIP_HEARD || l->id == stalled || !l->rate)
            continue;
        played = 0, rate = l->rate;
        lip_stream(b, &played, &rate);
        if (played >= rate) {
            stalled = l->id;
            note_value("lip test: stalled the game 1 s into voice id", l->id);
            Sleep(test_lip_stall);
        }
    }
}
#endif

static void lip_report(const struct lip_line *l)
{
    char line[96];
    note_text(lip_text(l, line));
}

static double lip_now(void)
{
    static LARGE_INTEGER hz;
    LARGE_INTEGER now;
    if (!hz.QuadPart)
        QueryPerformanceFrequency(&hz);
    QueryPerformanceCounter(&now);
    return (double)now.QuadPart / (double)hz.QuadPart;
}

static const struct lip_game lip_game = {lip_stream, lip_slot, lip_report, lip_now};

static u32 read_voice(struct frame *f, HANDLE bank)
{
    OVERLAPPED at = {0};
    u8 *dst = (u8 *)f->arg[1];
    u32 n = f->arg[4];
    DWORD got = 0;
    at.Offset = f->arg[2] & ~VOICE_TAG;
#ifdef ENRT_TEST
    if (test_voice_delay)
        Sleep(test_voice_delay);
#endif
    if (!dst)
        dst = HEAP_ALLOC(GAME_HEAP(), 16, n);
    f->eax = dst && ReadFile(bank, dst, n, &got, &at) && got == n ? (u32)dst : 0;
    if (!f->eax) {
        note_value("read failed: English voice at", at.Offset);
        if (dst && !f->arg[1])
            GAME_FREE(dst);
    }
    return 1;
}


static u32 read_loose(struct frame *f)
{
    struct loose *e = served(f->arg[0]);
    WCHAR name[MAX_PATH], *p;
    u32 key = f->arg[0], off = f->arg[2], maxlen = f->arg[4], n, digits;
    u8 *dst = (u8 *)f->arg[1];
    DWORD got = 0;
    HANDLE file;
    if (key == VOICE_KEY && off & VOICE_TAG && voice_bank != INVALID_HANDLE_VALUE)
        return read_voice(f, voice_bank);
    if (key == SE_KEY && off & VOICE_TAG && se_bank != INVALID_HANDLE_VALUE)
        return read_voice(f, se_bank);
    if (!e)
        return 0;
    if (ARCHIVE_WHOLE(f->ecx, key))
        off = maxlen = 0;
    if (f->arg[3] || off >= e->size)
        off = 0;
    n = e->size - off;
    if (maxlen && n >= maxlen)
        n = maxlen;
    p = path(name, loose_dirs[e->dir]);
    p += lstrlenW(p);
    for (digits = 1; key / digits >= 10; digits *= 10)
        ;
    for (; digits; digits /= 10)
        *p++ = '0' + key / digits % 10;
    lstrcpyW(p, L".bin");
    f->eax = 0;
    file = CreateFileW(name, GENERIC_READ, FILE_SHARE_READ, 0, OPEN_EXISTING, 0, 0);
    if (file == INVALID_HANDLE_VALUE)
        return note_value("read failed: entry", key), 1;
    if (!f->arg[1])
        dst = HEAP_ALLOC(GAME_HEAP(), 16, n);
    if (dst && SetFilePointer(file, off, 0, FILE_BEGIN) == off && ReadFile(file, dst, n, &got, 0) && got == n)
        f->eax = (u32)dst;
    else {
        note_value("read failed: entry", key);
        if (dst && !f->arg[1])
            GAME_FREE(dst);
    }
    CloseHandle(file);
    return 1;
}


#define GAME_SOUND ((void (*)(u32, u32, u32, u32, u32))0x512EB0)
#define SETTINGS_CURSOR (*(const volatile u32 *)(*(const u32 *)0xC2FC90 + 0x4C))
#define INPUT_BLOCKED (*(const volatile u32 *)0x120A1E0)
#define GAME_SWITCHES (*(volatile u8 *)0x80151A)
#define LABEL_CELL 24
#define LABEL_CENTRE 101
#define VALUE_CENTRE 417
#define VALUE_STEP 180
#define SHADOW 2
#define STOCK_ROWS 2
#ifdef ENRT_MOVING_FIX
#define MOVING_ROWS 1
#else
#define MOVING_ROWS 0
#endif
#define LAST_ROW (2 + MOVING_ROWS)


#define PALETTE_INDEX(c) (((u32)&(c) - 0x712F38) / 4)
static const u32 label_colour = 0x80a8a8a8, chosen_colour = 0x80ffffff, lit_colour = 0x809df1ff,
                 dim_colour = 0x809d9f9d, shadow_colour = 0x80181818;
#define NOTE_CELL 18
static const char *const language_label[2][2] = {
    {"TEXT LANGUAGE", "VOICE LANGUAGE"},
    {"\x95\x5c\x8e\xa6\x8c\xbe\x8c\xea", "\x89\xb9\x90\xba\x8c\xbe\x8c\xea"},
};
static const char *const language_value[2][2] = {
    {"ENGLISH", "JAPANESE"},
    {"\x89\x70\x8c\xea", "\x93\xfa\x96\x7b\x8c\xea"},
};
static const char *const restart_note[2] = {
    "The text language changes the next time you start the game.",

    "\x95\x5c\x8e\xa6\x8c\xbe\x8c\xea\x82\xcd\x8e\x9f\x89\xf1\x82\xcc\x8b\x4e\x93\xae\x8e\x9e\x82\xc9"
    "\x90\xd8\x82\xe8\x91\xd6\x82\xed\x82\xe8\x82\xdc\x82\xb7\x81\x42",
};


static void shadowed(const char *s, u32 x, u32 y, u32 cell, const u32 *colour)
{
    GAME_FONT(cell, cell, PALETTE_INDEX(shadow_colour));
    draw(s, x + SHADOW, y + SHADOW, 0);
    GAME_FONT(cell, cell, PALETTE_INDEX(*colour));
    draw(s, x, y, 0);
}


#define TAG_WIDTH 145
#define TAG_PAD 8
#define TAG_NAMES ((const char *const *)0x6FD310)
#define TAG_TEXTURE ((unsigned long long (*)(u32))0x58E180)
#define TAG_QUAD ((void (*)(unsigned long long, u32, u32, u32, u32, u32, u32, u32, u32, u32, u32, u32))0x5DDAB0)
/* Palette indices: the top two corners, then the bottom two (0x54C380). */
#define FONT_COLOURS ((volatile u32 *)0xC2ADEC)
static const u32 tag_top[2] = {0x80fffbb5, 0x80000000}, tag_bottom[2] = {0x80ed6a75, 0x80003300};

/** The left and right edges of the ink of Latin text s at the current font cell, in layout px from its pen; 0 and 0
    when it has none. */
static void ink_span(const char *s, double *left, double *right)
{
    double pen = 0, unit = FONT_CELL[0] / 1200.0;
    const u8 *p;
    u32 i;
    *left = 1e9, *right = -1e9;
    for (p = (const u8 *)s; *p >= 0x20 && *p < 0x7E; p++) {
        const struct gr_outline *o = &glyph_outline[*p - 0x20];
        for (i = 0; glyph_has[*p - 0x20] && i < o->points; i++) {
            double x = pen + (o->offset + o->point[2 * i]) * unit;
            *left = x < *left ? x : *left, *right = x > *right ? x : *right;
        }
        pen += enrt_widths[GLYPH_LATIN + *p - 0x20] * FONT_CELL[0] / 24.0;
    }
    if (*left > *right)
        *left = *right = 0;
}

/** Draws a tag in place of 0x593CE0, whose arguments these are. Tag 0xF is an empty slot: the plate alone. */
static void skill_tag(u32 tag, u32 x, u32 y, u32 layer, u32 selected)
{
    u32 mode = FONT_MODE, colours[4] = {FONT_COLOURS[0], FONT_COLOURS[1], FONT_COLOURS[2], FONT_COLOURS[3]}, i;
    u8 w = FONT_CELL[0], h = FONT_CELL[1], alpha = FONT_ALPHA;
    double left, right, factor, none, pen, top, unit = 24 / 1200.0;
    u32 room;
    const char *name;
    selected = selected && tag < 0xF;
    TAG_QUAD(TAG_TEXTURE(selected ? 0x84 : 0x93), x, y, layer, TAG_WIDTH, 0x1C, 0, 0, TAG_WIDTH, 0x1C, 0x80, 3);
    if (tag >= 0xF || !glyph_handle)
        return;
    name = enrt_translate(TAG_NAMES[tag]);
    FONT_CELL[0] = FONT_CELL[1] = 24, FONT_MODE = 0, FONT_ALPHA = 0x80;
    FONT_COLOURS[0] = FONT_COLOURS[1] = PALETTE_INDEX(tag_top[selected]);
    FONT_COLOURS[2] = FONT_COLOURS[3] = PALETTE_INDEX(tag_bottom[selected]);
    ink_span(name, &left, &right);
    text_fit_centre(x, TAG_WIDTH, TAG_WIDTH - 2 * TAG_PAD, left, right, &factor);
    room = (u32)(measure(name) * factor + 0.5);
    if (factor < 1)
        factor = glyph_line_fit(name, room, (float)factor);
    pen = x + (TAG_WIDTH - (right - left) * factor) / 2 - left * factor;
    top = text_fit_centre(y, 0x1C, 0x1C, (glyph_font.base - glyph_font.zones.cap) * unit, glyph_font.base * unit, &none);
    draw_fit(name, (u32)(pen + 0.5), (u32)(top + 0.5), layer, 0, room, 0);
    FONT_CELL[0] = w, FONT_CELL[1] = h, FONT_MODE = mode, FONT_ALPHA = alpha;
    for (i = 0; i < 4; i++)
        FONT_COLOURS[i] = colours[i];
}


static void choice_row(const char *label, const char *const *values, u32 value, u32 x, u32 y, int chosen)
{
    u32 mode = FONT_MODE, colour = FONT_COLOUR, v;
    u8 w = FONT_CELL[0], h = FONT_CELL[1], alpha = FONT_ALPHA;
    if ((int)x < 0)
        return;
    y += (42 - LABEL_CELL) / 2;
    shadowed(label, x + LABEL_CENTRE - measure(label) / 2, y, LABEL_CELL, chosen ? &chosen_colour : &label_colour);
    for (v = 0; v < 2; v++)
        shadowed(values[v], x + VALUE_CENTRE + v * VALUE_STEP - measure(values[v]) / 2, y, LABEL_CELL,
                 v == value ? &lit_colour : &dim_colour);
    FONT_CELL[0] = w, FONT_CELL[1] = h, FONT_MODE = mode, FONT_COLOUR = colour, FONT_ALPHA = alpha;
}

static void language_row(u32 row, u32 x, u32 y)
{
    choice_row(language_label[!english][row], language_value[!english], row ? voice_saved : text_saved, x, y,
               SETTINGS_CURSOR == STOCK_ROWS + row);
}


static void language_input(u32 row, u32 repeat)
{
    WCHAR name[MAX_PATH];
    u32 *value = row ? &voice_saved : &text_saved;
    if (INPUT_BLOCKED || row >= rows || !(repeat & 0x0C))
        return;
    *value ^= 1;
    EVENT(SETTING_CHANGE, row ? SET_VOICE : SET_TEXT, *value);
    WritePrivateProfileStringW(L"language", row ? L"voice" : L"text", *value ? L"japanese" : L"english",
                               path(name, L"settings.ini"));
    GAME_SOUND(1, 0, 0x2CDC, 0x2CDC, 0x1000);
}


#define FOV_MIN 100
#define FOV_MAX 150
#define FOV_STEP 5
#define CAMERA_FOV(camera) (*(float *)((camera) + 0x224))
static u32 fov = FOV_MIN;
static const char *const fov_label[2] = {"FIELD OF VIEW", "\x8e\x8b\x96\xec\x8a\x70"};


static void arrows(const char *value, u32 x, u32 y, int lower, int higher)
{
    if (lower)
        draw("<", x - measure("< "), y, 0);
    if (higher)
        draw(">", x + measure(value) + measure(" "), y, 0);
}

static void fov_value(u32 centre, u32 y)
{
    u32 mode = FONT_MODE, colour = FONT_COLOUR;
    u8 w = FONT_CELL[0], h = FONT_CELL[1], alpha = FONT_ALPHA;
    char value[] = "100%";
    value[0] = '0' + fov / 100, value[1] = '0' + fov / 10 % 10, value[2] = '0' + fov % 10;
    centre -= measure(value) / 2, y += (42 - LABEL_CELL) / 2;
    GAME_FONT(LABEL_CELL, LABEL_CELL, 5);
    draw(value, centre, y, 0);
    arrows(value, centre, y, fov > FOV_MIN, fov < FOV_MAX);
    FONT_CELL[0] = w, FONT_CELL[1] = h, FONT_MODE = mode, FONT_COLOUR = colour, FONT_ALPHA = alpha;
}

static void fov_row(u32 x, u32 y, int chosen)
{
    u32 mode = FONT_MODE, colour = FONT_COLOUR;
    u8 w = FONT_CELL[0], h = FONT_CELL[1], alpha = FONT_ALPHA;
    if ((int)x < 0)
        return;
    shadowed(fov_label[!english], x + LABEL_CENTRE - measure(fov_label[!english]) / 2, y + (42 - LABEL_CELL) / 2,
             LABEL_CELL, chosen ? &chosen_colour : &label_colour);
    FONT_CELL[0] = w, FONT_CELL[1] = h, FONT_MODE = mode, FONT_COLOUR = colour, FONT_ALPHA = alpha;
    fov_value(x + VALUE_CENTRE + VALUE_STEP / 2, y);
}


static void fov_input(u32 repeat)
{
    WCHAR name[MAX_PATH], value[] = L"100";
    u32 was = fov;
    if (repeat & 0x04 && fov > FOV_MIN)
        fov -= FOV_STEP;
    else if (repeat & 0x08 && fov < FOV_MAX)
        fov += FOV_STEP;
    if (fov == was)
        return;
    value[0] = '0' + fov / 100, value[1] = '0' + fov / 10 % 10, value[2] = '0' + fov % 10;
    WritePrivateProfileStringW(L"camera", L"fov", value, path(name, L"settings.ini"));
    EVENT(SETTING_CHANGE, SET_FOV, fov);
    GAME_SOUND(1, 0, 0x2CDC, 0x2CDC, 0x1000);
}


#define JOY_STATE ((volatile int *)0x140D120)
#define PLAYER_JOY ((volatile u32 *)0x7AA8B4)
#define PLAYER_MAP(p) (*(u8 *const *)(0x140C48C + 16 * (p)))
#define PAD_AUTO ((u32(*)(u32))0x5E2D30)
#define PADS ((void **const volatile *)0x140D440)
#define CONTROLLER_PAGE (*(const u8 *const volatile *)0xC2FC90)


static u32 maps_loaded;
static struct pad_park pads_parked[2];
static struct pad_undo pads_undo;

/** Runs edit, a call on both players' maps and joy, and stores what it leaves in joy. */
#define EDIT_PAD_OWNERS(edit)                                                                                          \
    do {                                                                                                               \
        u8 *maps[2] = {PLAYER_MAP(0), PLAYER_MAP(1)};                                                                  \
        u32 joy[2] = {PLAYER_JOY[0], PLAYER_JOY[1]};                                                                   \
        edit;                                                                                                          \
        PLAYER_JOY[0] = joy[0], PLAYER_JOY[1] = joy[1];                                                                \
    } while (0)
/** Puts parked players on the pad they had, for the save job to write. Use it before the job's first write (0x5E2290),
    and PARK_RETURNS_TO_MEMORY after its last (0x5AC845): one without the other leaves the wrong pad in the file or in
    memory. */
#define PARK_LEAVES_FILE() EDIT_PAD_OWNERS(pad_file_begin(maps, joy, pads_parked, &pads_undo))
/** Undoes PARK_LEAVES_FILE. */
#define PARK_RETURNS_TO_MEMORY() EDIT_PAD_OWNERS(pad_file_end(maps, joy, &pads_undo))

/** Binds the camera on a saved pad map that is the Xbox defaults from before those bound it. Any other map is the
    player's, and comes back byte for byte. */
static void camera_default(u32 player)
{
    static u8 saved[PAD_MAP_ACTIONS * PAD_ACTION_SIZE];
    u8 *map = PLAYER_MAP(player);
    u32 joy = PLAYER_JOY[player], i;
    for (i = PAD_CAMERA_FIRST; i < PAD_MAP_ACTIONS; i++)
        if (PAD_MAP_DEVICE(map, i) != 10)
            return;
    CopyMemory(saved, map, sizeof saved);
    PAD_AUTO(player);
    for (i = 0; i < sizeof saved; i++)
        if (map[i] != saved[i] && (i < PAD_CAMERA_FIRST * PAD_ACTION_SIZE || i % PAD_ACTION_SIZE < PAD_BINDING_OFFSET))
            break;
    if (i == sizeof saved && PLAYER_JOY[player] == joy) {
        note_value("pad: camera bound for player", player + 1);
        return;
    }
    CopyMemory(map, saved, sizeof saved);
    PLAYER_JOY[player] = joy;
}


#define PROMPT_TABLE (*(unsigned long long *const *)0xC54C38)
#define PACKAGE_ITEM ((const void *(*)(const void *, u32))0x5AD170)
#define TEXTURE_HANDLE ((unsigned long long (*)(const void *, u32, u32))0x5E02C0)
/* The icon codes the stock text draw and measure make two cells wide, and sample 60 texels wide, for the keyboard
   art: code 3, by a je's +0x14 (0x54BAD8, 0x54C038), and 0x11 up to a cmp's 0x14 (0x54BADF, 0x54C03F). Each define
   is the address of that one byte. */
#define CODE3_WIDE_DRAW 0x54BAD9
#define CODE3_WIDE_MEASURE 0x54C039
#define WIDE_LAST_DRAW 0x54BAE1
#define WIDE_LAST_MEASURE 0x54C041
#define CODE3_TEXELS 0x549BCC
#define WIDE_TEXELS 0x549E3F
#define KEYS_HELD ((const volatile u8 *)0x140C4E0)
static const u8 prompt_slot[PROMPT_ITEMS] = {PROMPT_SLOT_LIST};
_Static_assert(PROMPT_ITEMS == PROMPT_SLOTS + 8, "the Move List's stick icons: each stick's up, down, left, right");
#define PAD_SETS 3
static unsigned long long prompt_handle[1 + PAD_SETS][PROMPT_ITEMS];
static u32 prompt_key[PAD_SETS][PROMPT_ITEMS];
static int prompts_ready, prompt_set;
static int pad_last, pad_last_family;
static void prompts_sharpen(int fresh);

static const WCHAR *const prompt_files[][PAD_SETS] = {
    {L"prompts-xbox.bin", L"prompts-playstation.bin", L"prompts-nintendo.bin"},
    {L"prompts-xbox-hires.bin", L"prompts-playstation-hires.bin", L"prompts-nintendo-hires.bin"}
};

static void prompts_load(void)
{
    WCHAR name[MAX_PATH];
    u32 size, i, set;
    u8 *data[PAD_SETS];
    for (set = 0; set < PAD_SETS; set++)
        if (!(data[set] = load(path(name, prompt_files[0][set]), &size))) {
            while (set)
                HeapFree(GetProcessHeap(), 0, data[--set]);
            return;
        }
    for (i = 0; i < PROMPT_ITEMS; i++) {
        if (i < PROMPT_SLOTS)
            prompt_handle[0][i] = PROMPT_TABLE[prompt_slot[i]];
        for (set = 0; set < PAD_SETS; set++) {
            const u8 *g1t = PACKAGE_ITEM(data[set], prompt_slot[i]);
            prompt_key[set][i] = *(const u32 *)(g1t + 4);
            prompt_handle[set + 1][i] = TEXTURE_HANDLE(g1t, 0x1F00, 0x3EE3);
        }
    }
    for (set = 0; set < PAD_SETS; set++)
        HeapFree(GetProcessHeap(), 0, data[set]);
    prompts_ready = 1;
    prompts_sharpen(1);
}


typedef long(__stdcall *com1)(void *);
typedef long(__stdcall *com2)(void *, u32);
typedef long(__stdcall *com3)(void *, u32, u32);
typedef long(__stdcall *com4)(void *, u32, u32, u32);
typedef long(__stdcall *com5)(void *, u32, u32, u32, u32);
#define COM(object, slot, n) ((com##n)(*(void ***)(object))[slot])

/** A stock texture's lettering. w, h, band (a band's height, a minimum width << 16), crop_xy and crop_wh (x | y <<
    16) are in stock texels; crop_wh 0 is uncropped. scale (with the HIRES_ flags), sheet and origin are the active
    packing's; origin is x | y << 16, in level-0 texels. stock_slot and stock_key are the registry record of the stock
    texture it was last drawn for; key 0 is none. */
struct hires {
    u32 entry, item, scale, w, h, band, per_col;
    u32 crop_xy, crop_wh;
    u32 sheet, origin;
    u32 stock_slot, stock_key;
};
/** shape is log2 w | log2 h << 8 | levels << 16. A level_sz below the level's w * h is raw deflate. While texture is
    set it is in *cell and the engine's to release, and stand_in is ours; otherwise *cell holds stand_in. object and
    cell are good only while hires_slot_kept. drawn is hires_frame at the last draw. */
struct hires_sheet_rec {
    u32 shape;
    u32 level_off[HIRES_LEVELS];
    u32 level_sz[HIRES_LEVELS];
    u32 bank;
    unsigned long long handle;
    const void *object;
    void **cell;
    void *stand_in, *texture;
    u32 drawn;
};
/* The registry finds a texture by its key alone (0x5CC800) and an empty slot's key is 0 (0x5CCBE0), so each stand-in
   needs a key of its own, never 0. */
#define HIRES_KEY 0x48570000u
#define D3DFMT_A8R8G8B8 21
#define D3DFMT_DXT5 0x35545844u
static struct hires *hires_row;
static const u32 **hires_root;
static u32 hires_rows, hires_row_cap;
static int hires_native;
/** The plate under an overlay, which 0x5DDAB0 builds but does not queue in mode 1: HOOK_GLYPH_TWO_CORNERS
    tints it and queues it with the quad that has hires_overlay_handle. */
static u32 *hires_plate;
static u32 hires_overlay_handle;
/** The plate, which then waits no longer. Take it before 0x5DCA30 queues it: that call enters HOOK_GLYPH_TWO_CORNERS
    again. */
static inline u32 *take_hires_plate(void)
{
    u32 *plate = hires_plate;
    hires_plate = 0;
    return plate;
}
/** hires_bank_shape: each packing's scale | levels << 8. */
static u32 hires_banks, hires_bank_shape[HIRES_BANKS];
static u32 *hires_place;
static struct hires_sheet_rec *hires_sheet;
static u32 hires_sheets;
static u32 hires_active_bank, hires_active_level;
static void *hires_device;
static u32 hires_frame;

#define HIRES_PLACE(b, i) (hires_place + (((b) * hires_row_cap + (i)) * 2))

/** The device the game draws with, or 0 before it has one. The boot makes a device to probe (0x5CA860) before the one
    it keeps (0x5CA420). */
static void *game_device(void)
{
    const u8 *renderer = *(const u8 *const volatile *)0x140D644;
    return renderer ? *(void *const volatile *)(renderer + 0xC8) : 0;
}
static u32 area_h;
#define OPTION_BAND 42
#define BAND_FULL_PLUS 11
/** option_row_plus_1, full_plus_row_plus_1 and value_row_plus_1 (4069.14, dim, then 4069.15, lit) each hold a row's index in
    hires_row plus 1; 0 is none. */
static u32 option_row_plus_1, full_plus_row_plus_1;
static u32 value_row_plus_1[2];

/** The size of r's image on its sheet, in level-0 texels of a packing at scale. */
static void hires_size(const struct hires *r, u32 scale, u32 *wide, u32 *high)
{
    u32 band = r->band & 0xFFFF;
    if (r->crop_wh) {
        *wide = (r->crop_wh & 0xFFFF) * scale;
        *high = (r->crop_wh >> 16) * scale;
        return;
    }
    *wide = r->w * scale * (r->per_col && band ? (r->h / band + r->per_col - 1) / r->per_col : 1);
    *high = (r->per_col ? r->per_col * band : r->h) * scale;
}

#ifdef ENRT_LOG
/** The row whose image holds texel (x, y) of the sheet with this handle, as 0x80000000 | entry << 8 | item, or 0. */
static u32 hires_name(u32 handle, u32 x, u32 y)
{
    u32 i, wide, high;
    for (i = 0; i < hires_rows; i++) {
        const struct hires *r = hires_row + i;
        hires_size(r, r->scale & HIRES_SCALE_MASK, &wide, &high);
        if ((u32)hires_sheet[r->sheet].handle == handle && x - (r->origin & 0xFFFF) < wide && y - (r->origin >> 16) < high)
            return 0x80000000u | r->entry << 8 | r->item;
    }
    return 0;
}
#endif

static u32 hires_width(u32 entry, u32 item)
{
    u32 i;
    for (i = 0; i < hires_rows; i++)
        if (hires_row[i].entry == entry && hires_row[i].item == item)
            return hires_row[i].scale & HIRES_RIGHT_GROW ? 0 : hires_row[i].band >> 16;
    return 0;
}

/** {the 16:9 area's height in px, the half texels per stock texel to draw from}: what stays sharpest there under
    bilinear sampling, which does not simply rise with the height. */
static const unsigned short hires_pick[][2] = {
    {720, 4}, {768, 3}, {810, 3}, {900, 4}, {945, 4}, {1080, 3}, {1440, 4}, {1600, 6}, {1800, 6}, {2160, 6},
};

static void hires_choose(u32 *bank, u32 *level)
{
    u32 want = area_h < 1600 ? 4 : 6, i, b, k;
    for (i = 0; i < sizeof hires_pick / sizeof *hires_pick; i++)
        if (hires_pick[i][0] == area_h)
            want = hires_pick[i][1];
    *bank = *level = 0;
    for (b = 0; b < hires_banks; b++)
        for (k = 0; k < hires_bank_shape[b] >> 8; k++)
            if ((hires_bank_shape[b] & 0xFF) * 2 >> k == want && !((hires_bank_shape[b] & 0xFF) * 2 & ((1u << k) - 1))) {
                *bank = b, *level = k;
                return;
            }
}

static int hires_read(HANDLE file, void *to, u32 n)
{
    u32 got;
    return ReadFile(file, to, n, (DWORD *)&got, 0) && got == n;
}

/** Level k of sheet s as a new DEFAULT-pool texture, the caller's to release, or 0. */
static void *hires_texture(HANDLE file, u32 s, u32 k)
{
    typedef long(__stdcall *create_fn)(void *, u32, u32, u32, u32, u32, u32, void **, void *);
    struct { int pitch; u8 *bits; } locked;
    u32 shape = hires_sheet[s].shape, at = hires_sheet[s].level_off[k], stored = hires_sheet[s].level_sz[k];
    u32 w = (1u << (shape & 0xFF)) >> k, h = (1u << (shape >> 8 & 0xFF)) >> k, raw_size = w * h;
    u32 row, ok;
    void *staging = 0, *texture = 0;
    if (!stored || stored > raw_size)
        return 0;
    if (((create_fn)(*(void ***)hires_device)[DEVICE_CREATE_TEXTURE])(hires_device, w, h, 1, 0, D3DFMT_DXT5, 2,
                                                                      &staging, 0) < 0)
        return 0;
    ok = COM(staging, TEXTURE_LOCK_RECT, 5)(staging, 0, (u32)&locked, 0, 0) >= 0;
    if (ok) {
        ok = SetFilePointer(file, (LONG)at, 0, FILE_BEGIN) == at;
        if (ok && stored == raw_size) {
            ok = hires_read(file, locked.bits, raw_size);
        } else if (ok) {
            u8 *src = HeapAlloc(GetProcessHeap(), 0, stored);
            ok = src && hires_read(file, src, stored) && inflate_raw(src, stored, locked.bits, raw_size);
            if (src)
                HeapFree(GetProcessHeap(), 0, src);
        }
        if (ok && (u32)locked.pitch != w * 4)
            for (row = h / 4; row--;)
                MoveMemory(locked.bits + row * locked.pitch, locked.bits + row * w * 4, w * 4);
        COM(staging, TEXTURE_UNLOCK_RECT, 2)(staging, 0);
    }
    if (ok && ((create_fn)(*(void ***)hires_device)[DEVICE_CREATE_TEXTURE])(hires_device, w, h, 1, 0, D3DFMT_DXT5, 0,
                                                                            &texture, 0) >= 0
        && COM(hires_device, DEVICE_UPDATE_TEXTURE, 3)(hires_device, (u32)staging, (u32)texture) < 0) {
        COM(texture, UNKNOWN_RELEASE, 1)(texture);
        texture = 0;
    }
    COM(staging, UNKNOWN_RELEASE, 1)(staging);
    return texture;
}

static HANDLE hires_open(void)
{
    WCHAR name[MAX_PATH];
    return CreateFileW(path(name, L"hires.bin"), GENERIC_READ, FILE_SHARE_READ, 0, OPEN_EXISTING, 0, 0);
}

/** Whether sheet s's registry slot still holds its stand-in: a bulk free (0x5CCBE0) clears a slot whatever its keep
    flag, and releases the texture in the cell. */
static int hires_slot_kept(u32 s)
{
    const u8 *r = TEXTURE_RECORDS + ((u32)hires_sheet[s].handle & 0xFFFF) * 0x28;
    return *(const u32 *)r == HIRES_KEY + s && *(const void *const *)(r + 4) == hires_sheet[s].object;
}

/** Nonzero when row r can be drawn. stock is the handle of the game's texture it is drawn for, or 0 for our own rows.
    The first use of its sheet uploads that, and hires_sweep frees it. */
static int hires_ensure_sheet(struct hires *r, u32 stock)
{
    HANDLE file;
    u32 s = r->sheet, slot = stock & 0xFFFF;
    if (s >= hires_sheets)
        return 0;
    if (stock && slot < 0x800)
        r->stock_slot = slot, r->stock_key = *(const u32 *)(TEXTURE_RECORDS + slot * 0x28);
    hires_sheet[s].drawn = hires_frame;
    if (hires_sheet[s].texture)
        return 1;
    if (!hires_device || hires_sheet[s].bank != hires_active_bank || !hires_slot_kept(s)
        || *hires_sheet[s].cell != hires_sheet[s].stand_in)
        return 0;
    if ((file = hires_open()) == INVALID_HANDLE_VALUE)
        return 0;
    hires_sheet[s].texture = hires_texture(file, s, hires_active_level);
    CloseHandle(file);
    if (!hires_sheet[s].texture)
        return 0;
    *hires_sheet[s].cell = hires_sheet[s].texture;
    return 1;
}

/** Frees sheet s's texture and puts its stand-in back. */
static void hires_release(u32 s)
{
    if (hires_slot_kept(s) && *hires_sheet[s].cell == hires_sheet[s].texture) {
        *hires_sheet[s].cell = hires_sheet[s].stand_in;
        COM(hires_sheet[s].texture, UNKNOWN_RELEASE, 1)(hires_sheet[s].texture);
    } else {
        COM(hires_sheet[s].stand_in, UNKNOWN_RELEASE, 1)(hires_sheet[s].stand_in);
        hires_sheet[s].stand_in = 0;
    }
    hires_sheet[s].texture = 0;
}

/** Frees each sheet once the game has freed every stock texture it was drawn for: a screen's close (0x5CCBE0) or the
    sweep of idle textures (0x5CCB80) clears the texture's registry slot. A sheet drawn for none, such as the Options
    rows', goes after two frames without a draw, as in that sweep. Call once a frame, after its draws. */
static void hires_sweep(void *device)
{
    u8 held[HIRES_SHEETS] = {0};
    u32 i;
    if (!hires_device || device != hires_device)
        return;
    hires_frame++;
    for (i = 0; i < hires_rows; i++) {
        struct hires *r = hires_row + i;
        if (r->stock_key && *(const u32 *)(TEXTURE_RECORDS + r->stock_slot * 0x28) == r->stock_key)
            held[r->sheet] = 1;
        else
            r->stock_key = 0;
    }
    for (i = 0; i < hires_sheets; i++)
        if (hires_sheet[i].texture && !held[i] && hires_frame - hires_sheet[i].drawn > 2)
            hires_release(i);
}

/** Takes the packing and level for the display's size. Call at load and after each Reset. */
static void hires_attach(void)
{
    u32 i, bank, level;
    if (!hires_sheets)
        return;
    hires_choose(&bank, &level);
    hires_active_bank = bank, hires_active_level = level;
    for (i = 0; i < hires_rows; i++) {
        struct hires *r = hires_row + i;
        const u32 *p = HIRES_PLACE(bank, i);
        r->scale = (r->scale & ~HIRES_SCALE_MASK) | (hires_bank_shape[bank] & 0xFF);
        r->sheet = p[0], r->origin = p[1];
    }
    hires_device = game_device();
#ifdef ENRT_BOOTLOG
    note_value("boot: hi-res sheets armed on device", (u32)hires_device);
#endif
    note_value("hi-res packing, level:", (hires_bank_shape[bank] & 0xFF) << 16 | level);
}

/** Unbinds and frees our textures and puts the stand-ins back. Call before a Reset, which needs every DEFAULT-pool
    texture released: https://learn.microsoft.com/en-us/windows/win32/api/d3d9/nf-d3d9-idirect3ddevice9-reset */
static void hires_detach(void)
{
    u32 s, stage;
    if (!hires_device)
        return;
    for (stage = 0; stage < 8; stage++)
        COM(hires_device, DEVICE_SET_TEXTURE, 3)(hires_device, stage, 0);
    for (s = 0; s < hires_sheets; s++)
        if (hires_sheet[s].texture)
            hires_release(s);
}

/** The cell the engine's 2D draw (0x5CD241 to 0x5CD2D8) takes sheet s's texture from, or 0 when the slot is not its
    stand-in's. Sets the sheet's object. */
static void **hires_find_cell(u32 s)
{
    const u8 *r = TEXTURE_RECORDS + ((u32)hires_sheet[s].handle & 0xFFFF) * 0x28, *object;
    void **const *wrappers;
    if (*(const u32 *)r != HIRES_KEY + s || !(object = *(const u8 *const *)(r + 4)) ||
        !(wrappers = *(void **const *const *)(object + 0x10)))
        return 0;
    hires_sheet[s].object = object;
    return *wrappers;
}

#define HIRES_MAGIC 0x34535248u

/** Reads the rows, packings and sheets of hires.bin. Call before anything is patched: 0, once it has noted why,
    refuses the start. */
static int hires_bank_read(void)
{
    HANDLE file;
    u32 head[4] = {0}, size, i, j = 0, b, ok, count;
    u32 *file_place = 0;
    if ((file = hires_open()) == INVALID_HANDLE_VALUE)
        return startup_problem(REASON_ART), note_text("refused: wozmod\\hires.bin is missing"), 0;
    size = GetFileSize(file, 0);
    ok = hires_read(file, head, sizeof head) && head[0] == HIRES_MAGIC && head[1] <= HIRES_MAX
         && head[2] && head[2] <= HIRES_BANKS && head[3] <= HIRES_SHEETS;
    count = ok ? head[1] : 0;
    hires_row_cap = count;
    if (ok && count) {
        hires_row = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, count * sizeof *hires_row);
        hires_root = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, count * sizeof *hires_root);
        hires_place = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, head[2] * count * 2 * sizeof *hires_place);
        file_place = HeapAlloc(GetProcessHeap(), 0, head[2] * count * 2 * sizeof *file_place);
        ok = hires_row && hires_root && hires_place && file_place;
    }
    if (ok && head[3]) {
        hires_sheet = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, head[3] * sizeof *hires_sheet);
        ok = hires_sheet != 0;
    }
    for (i = 0; ok && i < count; i++)
        ok = hires_read(file, hires_row + i, 9 * 4);
    ok = ok && hires_read(file, hires_bank_shape, head[2] * 4);
    if (ok && count)
        ok = hires_read(file, file_place, head[2] * count * 8);
    for (i = 0; ok && i < head[3]; i++) {
        u32 sheet[1 + 2 * HIRES_LEVELS], shape, w, h, levels, k;
        if (!(ok = hires_read(file, sheet, sizeof sheet)))
            break;
        shape = sheet[0], w = 1u << (shape & 0xFF), h = 1u << (shape >> 8 & 0xFF), levels = shape >> 16;
        ok = (shape & 0xFF) >= HIRES_SIDE_MIN_LOG2 && (shape & 0xFF) <= HIRES_SIDE_MAX_LOG2
             && (shape >> 8 & 0xFF) >= HIRES_SIDE_MIN_LOG2 && (shape >> 8 & 0xFF) <= HIRES_SIDE_MAX_LOG2
             && levels && levels <= HIRES_LEVELS;
        hires_sheet[i].shape = shape, hires_sheet[i].bank = HIRES_BANKS;
        for (k = 0; ok && k < levels; k++) {
            u32 off = sheet[1 + 2 * k], sz = sheet[2 + 2 * k], raw = (w >> k) * (h >> k);
            ok = sz && sz <= raw && off <= size && sz <= size - off;
            hires_sheet[i].level_off[k] = off, hires_sheet[i].level_sz[k] = sz;
        }
    }
    for (b = 0; ok && b < head[2]; b++)
        ok = (hires_bank_shape[b] & 0xFF) >= HIRES_SCALE_MIN && (hires_bank_shape[b] & 0xFF) <= HIRES_SCALE_MAX
             && hires_bank_shape[b] >> 8 && hires_bank_shape[b] >> 8 <= HIRES_LEVELS;
    CloseHandle(file);
    if (!ok) {
        if (file_place)
            HeapFree(GetProcessHeap(), 0, file_place);
        return startup_problem(REASON_ART), note_value("refused: wozmod\\hires.bin is damaged, header", head[0]), 0;
    }
    hires_banks = head[2], hires_sheets = head[3];
    for (i = 0; i < count; i++) {
        struct hires *r = hires_row + hires_rows;
        u32 band, wide, high, fits = 1;
        *r = hires_row[i];
        band = r->band & 0xFFFF;
        if (r->entry == HIRES_KEY_ENTRY) {
            if (!r->item)
                fits = 0;
        } else {
            for (j = 0; r->entry && j < sizeof roots / sizeof *roots; j++)
                if (roots[j][2] == r->entry && r->item < roots[j][1])
                    break;
            if (r->entry && j == sizeof roots / sizeof *roots)
                fits = 0;
        }
        if (r->w > 4096 || r->h > 4096 || (r->per_col && !band))
            fits = 0;
        if (r->crop_wh) {
            u32 cx = r->crop_xy & 0xFFFF, cy = r->crop_xy >> 16, cw = r->crop_wh & 0xFFFF, ch = r->crop_wh >> 16;
            if (r->per_col || !cw || !ch || cx > r->w || cw > r->w - cx || cy > r->h || ch > r->h - cy)
                fits = 0;
        } else if (r->crop_xy) {
            fits = 0;
        }
        for (b = 0; fits && b < hires_banks; b++) {
            const u32 *fp = file_place + (b * count + i) * 2;
            u32 s = fp[0], x = fp[1] & 0xFFFF, y = fp[1] >> 16, shape;
            if (s >= hires_sheets || (hires_sheet[s].bank != HIRES_BANKS && hires_sheet[s].bank != b)) {
                fits = 0;
                break;
            }
            hires_sheet[s].bank = b, shape = hires_sheet[s].shape;
            hires_size(r, hires_bank_shape[b] & 0xFF, &wide, &high);
            fits = x + wide <= (1u << (shape & 0xFF)) && y + high <= (1u << (shape >> 8 & 0xFF)) && x + wide <= 4095
                   && y + high <= 4095 && hires_sheet[s].shape >> 16 >= hires_bank_shape[b] >> 8;
            HIRES_PLACE(b, hires_rows)[0] = s, HIRES_PLACE(b, hires_rows)[1] = fp[1];
        }
        if (!fits) {
            if (file_place)
                HeapFree(GetProcessHeap(), 0, file_place);
            return startup_problem(REASON_ART), note_value("refused: wozmod\\hires.bin is damaged, row", i), 0;
        }
        if (!english && r->entry)
            continue;
        hires_root[hires_rows] = (r->entry && r->entry != HIRES_KEY_ENTRY) ? (const u32 *)roots[j][0] : 0;
        if (!r->entry) {
            if (english)
                option_row_plus_1 = hires_rows + 1;
            if (r->h >= (BAND_FULL_PLUS + 1) * OPTION_BAND)
                full_plus_row_plus_1 = hires_rows + 1;
        }
        if (r->entry == 4069 && (r->item == 14 || r->item == 15))
            value_row_plus_1[r->item - 14] = hires_rows + 1;
        hires_rows++;
    }
    if (file_place)
        HeapFree(GetProcessHeap(), 0, file_place);
    if (!hires_rows)
        hires_sheets = 0;
    return 1;
}

/** Registers the sheets and attaches them. Call once the 4079 handles exist. */
static void hires_load(void)
{
    static u8 stand_in[60] = {'G', 'T', '1', 'G', 0, 0, 'W', 'H', 60, 0, 0, 0, 32, 0, 0, 0, 1, 0, 0, 0,
                              [32] = 4, [36] = 0x10, 8, 0x22, 0, 0x11, 0x11, 0x01, 0};
    u32 i;
    for (i = 0; i < hires_sheets; i++) {
        u32 shape = hires_sheet[i].shape;
        if (!english) {
            u32 bank = hires_sheet[i].bank;
            if (!full_plus_row_plus_1 || bank >= hires_banks || HIRES_PLACE(bank, full_plus_row_plus_1 - 1)[0] != i)
                continue;
        }
        stand_in[4] = (u8)i, stand_in[5] = (u8)(i >> 8);
        hires_sheet[i].handle = TEXTURE_HANDLE(stand_in, 0x1F00, 0);
        hires_sheet[i].handle = (hires_sheet[i].handle & 0xFFFFFFFFull) |
                                (unsigned long long)(0xFFFF0000u | (shape >> 8 & 0xFF) << 8 | (shape & 0xFF)) << 32;
        if (!(hires_sheet[i].cell = hires_find_cell(i)) || !(hires_sheet[i].stand_in = *hires_sheet[i].cell)) {
            note_value("refused: hires.bin stand-in", i);
            hires_rows = hires_sheets = 0;
            return;
        }
    }
    hires_attach();
    note_value("hi-res sheets:", hires_sheets << 16 | hires_rows);
}

/** Each pad prompt's cell, the engine's texture for it, and our larger copy, while that is in the cell. cell is 0
    once the engine has freed or reused the record, which must then be left alone. */
static struct {
    void **cell;
    void *stock, *ours;
} prompt_sharp[PAD_SETS][PROMPT_ITEMS];
static u32 prompt_scale = 1;
static void *prompt_device;

/** The cell the engine draws a pad prompt from (see hires_find_cell), or 0 once its record is not that prompt's. */
static void **prompt_cell(u32 set, u32 i)
{
    const u8 *r = TEXTURE_RECORDS + ((u32)prompt_handle[set + 1][i] & 0xFFFF) * 0x28, *object;
    void **const *wrappers;
    if (*(const u32 *)r != prompt_key[set][i] || !(object = *(const u8 *const *)(r + 4)) ||
        !(wrappers = *(void **const *const *)(object + 0x10)))
        return 0;
    return *wrappers;
}

/** h rows of w BGRA pixels as a new MANAGED texture, which outlives a Reset, or 0. The caller releases it. */
static void *prompt_texture(void *device, u32 w, u32 h, const u8 *pixels)
{
    typedef long(__stdcall *create_fn)(void *, u32, u32, u32, u32, u32, u32, void **, void *);
    struct { int pitch; u8 *bits; } locked;
    void *texture = 0;
    u32 y;
    if (((create_fn)(*(void ***)device)[DEVICE_CREATE_TEXTURE])(device, w, h, 1, 0, D3DFMT_A8R8G8B8, 1, &texture, 0) < 0)
        return 0;
    if (COM(texture, TEXTURE_LOCK_RECT, 5)(texture, 0, (u32)&locked, 0, 0) < 0) {
        COM(texture, UNKNOWN_RELEASE, 1)(texture);
        return 0;
    }
    for (y = 0; y < h; y++)
        CopyMemory(locked.bits + y * locked.pitch, pixels + y * w * 4, w * 4);
    COM(texture, TEXTURE_UNLOCK_RECT, 2)(texture, 0);
    return texture;
}


#define PROMPT_2P_STRIP 44
/** The slot whose copy shows that a hires prompt file has a scale. Not every slot can: PROMPT_2P_STRIP has no copy. */
#define PROMPT_SCALE_PROBE (prompt_slot[0])

/** Puts in the prompt copies for the display's size. fresh: the handles were just made, so each cell holds its own
    texture. */
static void prompts_sharpen(int fresh)
{
    WCHAR name[MAX_PATH];
    u32 want = area_h <= 720 ? 1 : area_h <= 1440 ? 2 : 4, set, i, size = 0, at, w, made = 0;
    void *device = game_device();
    u8 *data;
    if (!prompts_ready || !device)
        return;
    for (set = 0; set < PAD_SETS; set++)
        for (i = 0; i < PROMPT_ITEMS; i++)
            if (fresh || device != prompt_device)
                prompt_sharp[set][i].cell = prompt_cell(set, i), prompt_sharp[set][i].ours = 0,
                prompt_sharp[set][i].stock = prompt_sharp[set][i].cell ? *prompt_sharp[set][i].cell : 0;
            else if (prompt_cell(set, i) != prompt_sharp[set][i].cell
                     || *prompt_sharp[set][i].cell != (prompt_sharp[set][i].ours ? prompt_sharp[set][i].ours
                                                                                  : prompt_sharp[set][i].stock))
                prompt_sharp[set][i].cell = 0;
    if (fresh || device != prompt_device)
        prompt_scale = 1, prompt_device = device;
    if (want == prompt_scale)
        return;
    for (set = 0; set < PAD_SETS; set++) {
        data = want > 1 ? load(path(name, prompt_files[1][set]), &size) : 0;
        if (want > 1 && !prompt_hires_find(data, size, PROMPT_SCALE_PROBE, want, &w)) {
            note_value("refused: prompt copies, scale", want);
            if (data)
                HeapFree(GetProcessHeap(), 0, data);
            return;
        }
        for (i = 0; i < PROMPT_ITEMS; i++) {
            void *texture = 0;
            if (!prompt_sharp[set][i].cell)
                continue;
            if (want > 1 && (at = prompt_hires_find(data, size, prompt_slot[i], want, &w)))
                texture = prompt_texture(device, w, 32 * want, data + at);
            if (!texture && want > 1)
                continue;
            *prompt_sharp[set][i].cell = texture ? texture : prompt_sharp[set][i].stock;
            if (prompt_sharp[set][i].ours)
                COM(prompt_sharp[set][i].ours, UNKNOWN_RELEASE, 1)(prompt_sharp[set][i].ours);
            prompt_sharp[set][i].ours = texture;
            made += texture != 0;
        }
        if (data)
            HeapFree(GetProcessHeap(), 0, data);
    }
    prompt_scale = want;
    note_value("prompt copies: scale << 16 | made", want << 16 | made);
}

/** Whether the prompt files hold all that prompts_load and prompts_sharpen need. Call before anything is patched: 0,
    once it has noted each bad file, refuses the start. */
static int prompts_check(void)
{
    static const u32 scales[2] = {2, 4};
    WCHAR name[MAX_PATH];
    u32 size = 0, f, w;
    int ok = 1, whole;
    u8 *data;
    for (f = 0; f < 2 * PAD_SETS; f++) {
        data = load(path(name, prompt_files[f / PAD_SETS][f % PAD_SETS]), &size);
        whole = f < PAD_SETS ? package_items_ok(data, size, prompt_slot, PROMPT_ITEMS) : data != 0;
        if (f >= PAD_SETS)
            whole = prompt_hires_whole(data, size) && prompt_hires_find(data, size, PROMPT_SCALE_PROBE, scales[0], &w)
                    && prompt_hires_find(data, size, PROMPT_SCALE_PROBE, scales[1], &w);
        if (!whole)
            ok = 0, startup_problem(REASON_PROMPTS), note_value("refused: missing or damaged prompt file (hires << 8 | family)",
                               (f / PAD_SETS << 8) | (1 + f % PAD_SETS));
        if (data)
            HeapFree(GetProcessHeap(), 0, data);
    }
    return ok;
}

/** glyph_font and glyph_outline point into glyph_data, so with English text it stays loaded. */
static u8 *glyph_data, *glyph_sheet;

/** Reads glyphs.bin. Call before anything is patched: 0, once it has noted why, refuses the start. */
static int glyphs_read(void)
{
    WCHAR name[MAX_PATH];
    u32 size, head, i;
    if (!(glyph_data = load(path(name, L"glyphs.bin"), &size)))
        return startup_problem(REASON_GLYPHS), note_text("refused: wozmod\\glyphs.bin is missing"), 0;
    head = size < 4 ? 0 : *(const u32 *)glyph_data;
    if (size < 4 || size - 4 < head || !gr_open(&glyph_font, glyph_data + 4 + head, size - 4 - head))
        return startup_problem(REASON_GLYPHS), note_text("refused: wozmod\\glyphs.bin is damaged"), 0;
    if (!english) {
        HeapFree(GetProcessHeap(), 0, glyph_data), glyph_data = 0;
        ZeroMemory(&glyph_font, sizeof glyph_font);
        return 1;
    }
    for (i = 0; i < sizeof glyph_has; i++)
        glyph_has[i] = (u8)gr_outline(&glyph_font, i, &glyph_outline[i]);
    glyph_sheet = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, head + GLYPH_SHEET * GLYPH_SHEET * 4);
    glyph_pixels = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, GLYPH_SHEET * GLYPH_SHEET * 4);
    if (!glyph_sheet || !glyph_pixels)
        return startup_problem(REASON_MEMORY), note_text("refused: no memory for the glyph sheet"), 0;
    for (i = 0; i < head; i++)
        glyph_sheet[i] = glyph_data[4 + i];
    return 1;
}

static void glyphs_load(void)
{
    if (!glyph_sheet)
        return;
    glyph_handle = TEXTURE_HANDLE(glyph_sheet, 0x1F00, GLYPH_KEY);
    HeapFree(GetProcessHeap(), 0, glyph_sheet), glyph_sheet = 0;
    note_value("glyph outlines:", glyph_font.count);
}


#define HINT_END 1176
/* 0x533200 draws a camp hint, and the strip behind it, this far left of the x it is given. */
#define HINT_STRIP_LEFT 34

static void camp_hint(struct frame *f)
{
    u32 w = hires_width(4060, f->arg[0]);
    if (w)
        f->arg[3] = w, f->arg[1] = HINT_END + HINT_STRIP_LEFT - w;
}


static void hires_source(const struct hires *r, u32 *texture, u32 *rect, u32 x, u32 y, u32 w, u32 h)
{
    u32 scale = r->scale & HIRES_SCALE_MASK;
    unsigned long long handle = hires_sheet[r->sheet].handle;
    texture[0] = (u32)handle;
    texture[1] = (u32)(handle >> 32);
    rect[0] = (r->origin & 0xFFFF) + x * scale;
    rect[1] = (r->origin >> 16) + y * scale;
    rect[2] = w * scale;
    rect[3] = h * scale;
}

/** Points a HUD quad's texture and source rect at hi-res art, and returns 1. Returns 0, with both unchanged, unless
    one row covers the whole rect: the callers set the corners, so clipped art would stretch. */
static int hires_hud_cell(u32 *texture, u32 *rect, int pickup)
{
    u32 i, x = (u16)rect[0], y = (u16)rect[1], w = (u16)rect[2], h = (u16)rect[3];
    if (!PROMPT_TABLE)
        return 0;
    for (i = 0; i < hires_rows; i++) {
        struct hires *r = hires_row + i;
        u32 cx, cy, cw, ch;
        if (pickup ? (r->item < 143 || r->item > 148) : (r->item != 30 && r->item != 32))
            continue;
        if (r->entry != 4079 || r->per_col || (r->scale & HIRES_OVERLAY) ||
            PROMPT_TABLE[r->item] != ((unsigned long long)texture[1] << 32 | texture[0]))
            continue;
        cx = r->crop_xy & 0xFFFF, cy = r->crop_xy >> 16;
        cw = r->crop_wh ? r->crop_wh & 0xFFFF : r->w;
        ch = r->crop_wh ? r->crop_wh >> 16 : r->h;
        if (x >= cx && y >= cy && x + w <= cx + cw && y + h <= cy + ch && hires_ensure_sheet(r, texture[0])) {
            hires_source(r, texture, rect, x - cx, y - cy, w, h);
            return 1;
        }
    }
    return 0;
}

/** Whether a rect in stock texels has any of r's crop in it. When not, another row of the same entry and item may hold
    the crop that does. */
static inline int hires_crop_intersects(const struct hires *r, u32 x, u32 y, u32 w, u32 h)
{
    u32 cx = r->crop_xy & 0xFFFF, cy = r->crop_xy >> 16;
    u32 cw = r->crop_wh & 0xFFFF, ch = r->crop_wh >> 16;
    u32 ix0 = x > cx ? x : cx, iy0 = y > cy ? y : cy;
    u32 ix1 = x + w < cx + cw ? x + w : cx + cw;
    u32 iy1 = y + h < cy + ch ? y + h : cy + ch;
    return ix0 < ix1 && iy0 < iy1;
}

static void hires_quad(u32 id, struct frame *f)
{
    u32 i, x = f->arg[7], y = f->arg[8], w = f->arg[9], h = f->arg[10];
    u32 slot = f->arg[0] & 0xFFFFu;
    u32 tex_key = slot < 0x800u ? *(const u32 *)(TEXTURE_RECORDS + slot * 0x28) : 0;
    if (hires_native)
        return;
    for (i = 0; i < hires_rows; i++) {
        struct hires *r = hires_row + i;
        u32 scale = r->scale & HIRES_SCALE_MASK, minimum = r->band >> 16;
        u32 original_w = w, expanded;
        if (r->entry == HIRES_KEY_ENTRY) {
            if (!tex_key || r->item != tex_key)
                continue;
        } else {
            const u32 *table = hires_root[i] ? *(const u32 *const *)hires_root[i] : 0;
            if (!table || table[2 * r->item] != f->arg[0])
                continue;
        }
        if (!scale || !w || !h || x > r->w || w > r->w - x ||
            y > r->h || h > r->h - y)
            return;
        if (!x) {
            if (r->scale & HIRES_RIGHT_GROW) {


                if (minimum > r->w - w)
                    return;
                w += minimum;
            } else if (w < minimum) {
                w = minimum;
                if (w > r->w)
                    return;
            }
        }
        if (r->per_col) {
            u32 col_h = r->per_col * (r->band & 0xFFFF), col = y / col_h;
            if ((y + h - 1) / col_h != col)
                return;
            y -= col * col_h, x += col * r->w;
        }


        if ((r->entry == 4069 && r->item <= 1) && f->arg[3] == 88)
            f->arg[3] = 24;
        if (w != original_w) {
            expanded = (f->arg[5] * w + original_w / 2) / original_w;
            if ((r->scale & HIRES_RIGHT_GROW) ||
                (r->entry == 4069 && r->item <= 1) ||
                (r->entry == 4074 && r->item == 10))
                f->arg[2] -= expanded - f->arg[5];
            f->arg[5] = expanded;
        }
        if (r->crop_wh && !hires_crop_intersects(r, x, y, w, h))
            continue;
        if (!hires_ensure_sheet(r, f->arg[0]))
            return;
        if (r->scale & HIRES_OVERLAY) {
            u32 *a = f->arg, *plate;
            u32 *(*quad)(u32,u32,u32,u32,u32,u32,u32,u32,u32,u32,u32,u32,u32) =
                id == HOOK_DRAW_QUAD ? GAME_QUAD : (void *)0x5DE620;
            hires_native = 1;
            plate = quad(a[0],a[1],a[2],a[3],a[4],a[5],a[6],a[7],a[8],w,a[10],a[11],a[12]);
            hires_native = 0;
            if (id == HOOK_DRAW_QUAD && a[12] == 1) {
                hires_plate = plate;
                hires_overlay_handle = (u32)hires_sheet[r->sheet].handle;
            }
        }
        if (r->crop_wh) {
            u32 cx = r->crop_xy & 0xFFFF, cy = r->crop_xy >> 16;
            u32 cw = r->crop_wh & 0xFFFF, ch = r->crop_wh >> 16;
            u32 ix0 = x > cx ? x : cx, iy0 = y > cy ? y : cy;
            u32 ix1 = x + w < cx + cw ? x + w : cx + cw;
            u32 iy1 = y + h < cy + ch ? y + h : cy + ch;
            if (ix0 != x || ix1 != x + w) {
                u32 dw = f->arg[5];
                f->arg[2] += (dw * (ix0 - x) + w / 2) / w;
                f->arg[5] = (dw * (ix1 - ix0) + w / 2) / w;
            }
            if (iy0 != y || iy1 != y + h) {
                u32 dh = f->arg[6];
                f->arg[3] += (dh * (iy0 - y) + h / 2) / h;
                f->arg[6] = (dh * (iy1 - iy0) + h / 2) / h;
            }
            x = ix0 - cx, y = iy0 - cy, w = ix1 - ix0, h = iy1 - iy0;
        }
        hires_source(r, f->arg, f->arg + 7, x, y, w, h);
        return;
    }
}


static int rebinding;

/** Shows the icons of set: 0 the keyboard, else a pad family. */
static void prompts_show(int set)
{
    /* 0 makes the je land on the next instruction, and 0x10 ends the range below 0x11, so no pad icon is wide
       (0x54BAD8, 0x54BADF). */
    const u8 code3_wide = set ? 0 : 0x14, wide_last = set ? 0x10 : 0x14, texels = set ? 30 : 60;
    u32 i;
    if (!prompts_ready || set == prompt_set)
        return;
    struct patch_group icons = {.executable = 1};
    patch_stage(&icons, (void *)CODE3_WIDE_DRAW, &code3_wide, 1);
    patch_stage(&icons, (void *)CODE3_WIDE_MEASURE, &code3_wide, 1);
    patch_stage(&icons, (void *)WIDE_LAST_DRAW, &wide_last, 1);
    patch_stage(&icons, (void *)WIDE_LAST_MEASURE, &wide_last, 1);
    patch_stage(&icons, (void *)CODE3_TEXELS, &texels, 1);
    patch_stage(&icons, (void *)WIDE_TEXELS, &texels, 1);
    if (!live_commit(&icons, WARNING_ICONS))
        return;
    prompt_set = set;
    PAD_PROMPTS = (u8)(set != 0);
    for (i = 0; i < PROMPT_SLOTS; i++)
        PROMPT_TABLE[prompt_slot[i]] = prompt_handle[set][i];
}


#define MENU_WORD(p, repeat) (*(const volatile u32 *)(0xC87F70 + 0xF0 * (p) + 4 * (repeat)))
static u32 menu_word(u32 player, int repeat, u32 caller)
{
    u32 w = MENU_WORD(player, repeat);
    static u32 last_site;
    if (w && caller - 0x400000 < 0x300000 && caller != last_site) {
        last_site = caller;
        EVENT(MENU_SITE, caller - 0x400000);
    }
    return pad_last && caller - 0x520000 < 0x90000 ? (w & ~0xC0u) | (w & 0x40) << 1 | (w & 0x80) >> 1 : w;
}


#define INPUT_NOTES 400
static u32 input_notes;

static void input_note(const char *s, u32 value)
{
    if (input_notes < INPUT_NOTES)
        note_value(s, value);
    else if (input_notes == INPUT_NOTES)
        note_value("input: log full, nothing more is logged", INPUT_NOTES);
    input_notes++;
}

static void keys_read(void)
{
    static u8 held[256];
    u32 i, pressed = 0;
    for (i = 0; i < 256; i++) {
        u8 now = KEYS_HELD[i] & 0x80;
        pressed |= now & ~held[i];
        held[i] = now;
    }
    if (pressed && pad_last) {
        input_note("input: keyboard now", 0);
        EVENT(PROMPT, 0);
    }
    if (pressed)
        pad_last = 0;
}


#define GAME_NEW ((char *(*)(u32))0x69BC72)
struct controller {
    void **methods;
    void *handle;
    u32 id, family, buttons, active, dualsense;
    u8 edges[128];
    int state[44];
};
#define PAD_DEVICE(i) ((struct controller *)PADS[0][2 * (i)])

static int pad_present(u32 index)
{
    return PADS[0] && index < (u32)(PADS[1] - PADS[0]) / 2;
}

/** Puts a pad binding's name for the Key Config in *out, a GAME_NEW string the caller owns. Returns 0, with *out
    unchanged, for a binding on no pad. */
static int pad_label(const struct pad_binding *binding, char **out)
{
    static const char *const button[PAD_SETS][16] = {
        {"A", "B", "X", "Y", "LB", "RB", "Back", "Start", "LS Click", "RS Click"},
        {"Square", "Cross", "Circle", "Triangle", "L1", "R1", "L2", "R2", "Share", "Options", "L3", "R3", "PS",
         "Touchpad", "Mute"},
        {"B", "A", "Y", "X", "L", "R", "-", "+", "LS Click", "RS Click"}};
    static const char *const axis[2][6][2] = {
        {{"LS Right", "LS Left"}, {"LS Down", "LS Up"}, {"LT", "RT"}, {"RS Right", "RS Left"}, {"RS Down", "RS Up"}},
        {{"LS Right", "LS Left"}, {"LS Down", "LS Up"}, {"RS Right", "RS Left"}, {"RS Down", "RS Up"}, {"R2", "R2"},
         {"L2", "L2"}}};
    u32 device = binding->device, code = binding->code, negative = binding->negative != 0;
    u32 family = device < 8 && pad_present(device) ? PAD_DEVICE(device)->family : PAD_OTHER;
    const char *name = 0;
    char *text;
    if (device >= 8)
        return 0;
    if (family == PAD_NINTENDO && binding->is_axis && code == 2)
        name = negative ? "ZR" : "ZL";
    else if (family != PAD_OTHER && binding->is_axis)
        name = code < 6 ? axis[family == PAD_PLAYSTATION][code][negative] : 0;
    else if (family != PAD_OTHER)
        name = code < 16 ? button[family - 1][code] : 0;
    if (family == PAD_PLAYSTATION && !binding->is_axis && code == 8 && PAD_DEVICE(device)->dualsense)
        name = "Create";
    text = GAME_NEW(30);
    if (name)
        lstrcpyA(text, name);
    else if (binding->is_axis)
        wsprintfA(text, "Axis %u%c", code + 1, negative ? '-' : '+');
    else
        wsprintfA(text, "Button %u", code + 1);
    *out = text;
    return 1;
}


#define MOVE_ACTION ((const u32 *)0x79EC68)
#define GAME_DELETE ((void (*)(void *))0x69BD3A)
static int move_key(const struct frame *f)
{
    static const u8 button_art[2][12] = {{1, 0, 12, 11, 7, 9, 14, 13, 179, 178}, {12, 1, 0, 11, 7, 9, 8, 10, 14, 13, 179, 178}};
    static const u8 stick_axis[2][6] = {{0, 1, 0xFF, 2, 3, 0xFF}, {0, 1, 2, 3, 0xFF, 0xFF}};
    const struct pad_binding *b = PAD_BINDING(PLAYER_MAP(f->edx), MOVE_ACTION[f->eax]);
    u32 device = b->device, code = b->code, negative = b->negative != 0;
    u32 slot = 0xFF, w = 0, family, axis;
    unsigned long long h = 0;
    char *name;
    if (!prompt_set)
        return 0;
    family = device < 8 && pad_present(device) ? PAD_DEVICE(device)->family : PAD_OTHER;
    if (family == prompt_set && !b->is_axis)
        slot = code < (family == PAD_PLAYSTATION ? 12u : 10u) ? button_art[family == PAD_PLAYSTATION][code] : 0xFF;
    else if (family == prompt_set && family != PAD_PLAYSTATION && code == 2)
        slot = negative ? 10 : 8;
    else if (family == prompt_set && family == PAD_PLAYSTATION && (code == 4 || code == 5))
        slot = code == 4 ? 10 : 8;
    else if (family == prompt_set && code < 6 && (axis = stick_axis[family == PAD_PLAYSTATION][code]) != 0xFF)
        h = prompt_handle[family][PROMPT_SLOTS + axis / 2 * 4 + (axis % 2 ? !negative : 2 + !negative)];
    if (slot != 0xFF)
        h = PROMPT_TABLE[slot];
    if (h) {
        w = 30;
        GAME_QUAD((u32)h, (u32)(h >> 32), f->arg[0], f->arg[1], 0, w, 30, 0, 0, w, 30, 0x80, 4);
    } else if (pad_label(b, &name)) {
        w = GAME_MEASURE(name, 0, 0);
        GAME_DRAW(name, f->arg[0], f->arg[1], 0, 0);
        GAME_DELETE(name);
    }
    if (f->ebx)
        *(u32 *)f->ebx = w;
    return 1;
}


#define PAD_CONSTRUCT ((void(__attribute__((thiscall)) *)(void *))0x5E78C0)
#define PAD_PUSH ((void(__attribute__((thiscall)) *)(void *, void **))0x5E77C0)
#define PAD_INIT ((void(__attribute__((thiscall)) *)(void *, const char *, u32, u32, u32, float))0x5E7940)
#define PAD_NUMBER ((void(__attribute__((thiscall)) *)(void *, u32))0x5E8420)

struct pad_event {
    u32 type, reserved;
    unsigned long long timestamp;
    u32 id;
    u8 button, down, rest[106];
};
_Static_assert(sizeof(struct pad_event) == 128, "SDL_Event");
/** SDL_EventType: https://wiki.libsdl.org/SDL3/SDL_EventType */
enum {
    SDL_EVENT_JOYSTICK_BUTTON_DOWN = 0x603,
    SDL_EVENT_JOYSTICK_BUTTON_UP,
    SDL_EVENT_JOYSTICK_ADDED,
    SDL_EVENT_JOYSTICK_REMOVED,
    SDL_EVENT_GAMEPAD_AXIS_MOTION = 0x650,
    SDL_EVENT_GAMEPAD_BUTTON_DOWN,
    SDL_EVENT_GAMEPAD_BUTTON_UP
};
#define SDL_GETEVENT 2
#define PAD_API(X) \
    X(_Bool, SetHint, const char *, const char *) \
    X(_Bool, InitSubSystem, u32) X(void, PumpEvents, void) \
    X(int, PeepEvents, struct pad_event *, int, int, u32, u32) \
    X(void, LockJoysticks, void) X(void, UnlockJoysticks, void) \
    X(u32 *, GetJoysticks, int *) X(void, free, void *) X(_Bool, IsGamepad, u32) \
    X(void *, OpenGamepad, u32) X(void, CloseGamepad, void *) X(int, GetGamepadType, void *) \
    X(int, GetGamepadButtonLabel, void *, int) \
    X(short, GetGamepadAxis, void *, int) X(_Bool, GetGamepadButton, void *, int) \
    X(void *, OpenJoystick, u32) X(void, CloseJoystick, void *) X(int, GetNumJoystickButtons, void *) \
    X(short, GetJoystickAxis, void *, int) X(_Bool, GetJoystickButton, void *, int) \
    X(u8, GetJoystickHat, void *, int)
#define PAD_FN(result, name, ...) result (*name)(__VA_ARGS__);
static struct { PAD_API(PAD_FN) } sdl;

static struct controller controllers[8];
static int pads_ready;

/** Loads SDL3.dll, so never call it from DllMain:
    https://learn.microsoft.com/en-us/windows/win32/dlls/dynamic-link-library-best-practices */
static int pads_start(void)
{
    WCHAR name[MAX_PATH];
    HMODULE lib = LoadLibraryW(path(name, L"SDL3.dll"));
    if (!lib)
        return 0;
#define PAD_BIND(result, name, ...) if (!(sdl.name = (void *)GetProcAddress(lib, "SDL_" #name))) return 0;
    PAD_API(PAD_BIND)
    /* SDL's XInput driver polls the pad, so a tap between two polls is lost:
       https://github.com/libsdl-org/SDL/blob/main/src/joystick/windows/SDL_xinputjoystick.c */
    sdl.SetHint("SDL_JOYSTICK_RAWINPUT", "1");
    return sdl.InitSubSystem(0x2000);
}

static long __stdcall pad_ok(void *device) { (void)device; return 0; }

static long __stdcall pad_events(void *device, u32 size, void *events, u32 *count, u32 flags)
{
    (void)device; (void)size; (void)events; (void)flags;
    *count = 0;
    return 0;
}

/** Fills c->state from SDL. A poll holds SDL's joystick lock from pads_drain through this, so that the state and the
    edges come from the same instant. */
static void pad_capture(struct controller *c)
{
    int axes[6], button;
    u32 i, hat = 0;
    void *h = c->handle;
    u8 *buttons = (u8 *)(c->state + 12);
    ZeroMemory(c->state, sizeof c->state);
    c->state[8] = c->state[9] = c->state[10] = c->state[11] = -1;
    for (i = 0; i < 6; i++)
        axes[i] = c->family ? sdl.GetGamepadAxis(h, i) : sdl.GetJoystickAxis(h, i);
    if (c->family) {
        static const u8 direction[] = {1, 4, 8, 2};
        for (i = 0; i < 21; i++) {
            if (!sdl.GetGamepadButton(h, i))
                continue;
            button = pad_button(c->family, i);
            if (button >= 0)
                buttons[button] = 0x80;
            else if (i >= 11 && i <= 14)
                hat |= direction[i - 11];
        }
        if (c->family == PAD_PLAYSTATION)
            buttons[6] = axes[4] > 16383 ? 128 : 0, buttons[7] = axes[5] > 16383 ? 128 : 0;
    } else {
        for (i = 0; i < c->buttons; i++)
            buttons[i] = sdl.GetJoystickButton(h, i) ? 128 : 0;
        hat = sdl.GetJoystickHat(h, 0);
    }
    pad_axes(c->state, c->family, axes, hat);
    if (hat) {
        static const int pov[16] = {-1,0,9000,4500,18000,-1,13500,-1,27000,31500,-1,-1,22500,-1,-1,-1};
        c->state[8] = pov[hat & 15];
    }
}

static long __stdcall pad_state(struct controller *c, u32 size, int *state)
{
    ZeroMemory(state, size);
    CopyMemory(state, c->state, size < sizeof c->state ? size : sizeof c->state);
    return 0;
}

/** The controller with SDL instance id; id 0 finds a free slot. Its place in controllers is not the game's pad
    index. */
static struct controller *pad_find(u32 id)
{
    for (u32 i = 0; i < 8; i++)
        if (controllers[i].id == id)
            return controllers + i;
    return NULL;
}

static void pad_connect(u32 id, u32 index)
{
    /* The game calls these IDirectInputDevice8 methods on a pad: 25, 10 and 9 to poll (0x5E4C90), 8 and 2 to shut
       down (0x5E5F60). */
    static void *methods[26] = {[2] = pad_ok, [7] = pad_ok, [8] = pad_ok, [9] = pad_state,
                                [10] = pad_events, [25] = pad_ok};
    struct controller *c = pad_find(0);
    int mapped = sdl.IsGamepad(id), type, buttons, south, xbox;
    void *pair[2];
    if (!c)
        return;
    c->handle = mapped ? sdl.OpenGamepad(id) : sdl.OpenJoystick(id);
    if (!c->handle) {
        incident_warning(WARNING_PAD_OPEN), note_value("pad: SDL open failed", id);
        return;
    }
    type = mapped ? sdl.GetGamepadType(c->handle) : 0;
    south = mapped ? sdl.GetGamepadButtonLabel(c->handle, 0) : 0;
    c->family = pad_family(mapped, type, south);
    xbox = c->family == PAD_XBOX || c->family == PAD_NINTENDO;
    buttons = mapped ? 19 : sdl.GetNumJoystickButtons(c->handle);
    c->buttons = buttons < 0 ? 0 : buttons > 128 ? 128 : buttons;
    c->methods = methods;
    c->id = id;
    c->dualsense = type == 6;
    pad_capture(c);
    EVENT(PAD, index, c->family, mapped, 1);
    note_value("pad family", index << 8 | c->family);
    pair[0] = c;
    pair[1] = GAME_NEW(0x1B8);
    PAD_CONSTRUCT(pair[1]);
    PAD_INIT(pair[1], xbox ?
             "Controller (XBOX 360 For Windows)" : "SDL Joystick",
             xbox ? 5 : 6, c->buttons, 1, 0.4f);
    PAD_NUMBER(pair[1], index);
    PAD_PUSH((void *)0x140D43C, pair);
}

/** Gives the pad a poll read (acting) to a player with no live pad, when this poll saw it used (active) and it is
    not the other player's. */
static void pad_adopt(u32 player, u32 acting, int active)
{
    u32 joy;
    u8 *map;
    struct pad_claim c;
    if (!active)
        return;
    map = PLAYER_MAP(player);
    if (!map)
        return;
    joy = PLAYER_JOY[player];
    c = pad_claim(map, joy, PLAYER_JOY[player ^ 1], acting, joy < 8 && pad_present(joy), &pads_parked[player]);
    if (c.defaults) {
        if (!PAD_AUTO(player))
            return;
        if (PLAYER_JOY[player] != acting && PLAYER_JOY[player] < 8)
            pad_bindings_move(map, PLAYER_JOY[player], acting);
        PLAYER_JOY[player] = acting;
        note_value("pad: player auto-set", player + 1);
        return;
    }
    if (c.joy == joy)
        return;
    PLAYER_JOY[player] = c.joy;
    if (c.restored)
        note_value("pad: saved bindings put back on the pad for player", player + 1);
    else if (c.moved)
        note_value("pad: bindings moved for player", player + 1);
    else
        note_value("pad: player bound", player + 1);
}

static void pad_read(u32 index, struct controller *c, const u8 *pad)
{
    float *press = *(float **)(pad + 0x14C), *release = *(float **)(pad + 0x150);
    u32 i;
    u32 active = pad_buttons_sync(*(float **)(pad + 0x148), press, release, *(const float **)(pad + 0x154),
                                  (const volatile u8 *)JOY_STATE + 0x30, c->edges, c->buttons);
    if (!active && JOY_STATE[8] != -1)
        active = 0x300;
    if (c->family) {
        for (i = 0; i < 2; i++)
            if ((maps_loaded >> i & 1) && PLAYER_JOY[i] < 8 && PLAYER_MAP(i))
                camera_default(i);
        maps_loaded = 0;
        if (c->family != PAD_PLAYSTATION)
            JOY_STATE[5] = JOY_STATE[3];
        for (i = 0; i < 6 && !active; i++) {
            if (c->family == PAD_PLAYSTATION && (i == 3 || i == 4))
                continue;
            if (JOY_STATE[i] > 128 || JOY_STATE[i] < -128)
                active = 0x200 | i;
        }
        if (active && !c->active && (!pad_last || pad_last_family != c->family)) {
            input_note("input: pad family now", c->family);
            EVENT(PROMPT, c->family);
            pad_last = 1;
            pad_last_family = c->family;
        }
        c->active = active;
    }
    pad_adopt(0, index, active);
    pad_adopt(1, index, active);
}

/** Sets the buttons of a PlayStation pad's map, which the stock auto-setting (0x5E2D30) filled for an unnamed pad.
    action is in the order of that function's table of button indices (0x7AA8C0). */
static void playstation_defaults(u8 *map)
{
    static const u8 action[13] = {8, 9, 6, 7, 10, 11, 12, 13, 16, 14, 15, 5, 4};
    static const u8 button[13] = {0, 3, 1, 2, 4, 5, 6, 7, 10, 10, 11, 8, 9};
    u32 k;
    for (k = 0; k < 13; k++)
        PAD_BINDING(map, action[k])->code = button[k];
}


/** Closes the pad at index and takes it out of the game's vector. Later pads move down one. */
static void pad_drop(u32 index)
{
    void **begin = PADS[0];
    u32 count = (u32)(PADS[1] - begin) / 2;
    struct controller *c = begin[2 * index];
    u32 i, p;
    if (c->family)
        sdl.CloseGamepad(c->handle);
    else
        sdl.CloseJoystick(c->handle);
    ZeroMemory(c, sizeof *c);
    for (p = 0; p < 2; p++) {
        u32 joy = PLAYER_JOY[p];
        u8 *map = PLAYER_MAP(p);
        if (map)
            pad_index_removed(map, &joy, index, &pads_parked[p]);
        else if (joy == index)
            joy = 10;
        else if (joy > index && joy < 8)
            joy--;
        if (joy != PLAYER_JOY[p])
            note_value(joy == 10 ? "pad: player unbound" : "pad: player index moved", (p + 1) << 16 | joy);
        PLAYER_JOY[p] = joy;
    }
    /* No hole may stay: 0x5E5740 takes every slot in range for a live pad, and 0x5E4C90 calls its device unchecked.
       The game's pad object is left allocated, because the Key Config capture holds one (0x571745 to 0x571766)
       across a call that can pump messages (0x5707E0), and so reach this. */
    for (i = index; i + 1 < count; i++) {
        begin[2 * i] = begin[2 * i + 2];
        begin[2 * i + 1] = begin[2 * i + 3];
    }
    *(void **volatile *)0x140D444 = begin + 2 * (count - 1);
    for (i = index; i + 1 < count && i < 7; i++)
        if (begin[2 * i + 1])
            PAD_NUMBER(begin[2 * i + 1], i);
    EVENT(PAD, index, 0, 0, 0);
    note_value("pad: removed device", index);
}

static void pads_scan(void)
{
    int n, j;
    u32 *ids = sdl.GetJoysticks(&n), i, count = PADS[0] ? (PADS[1] - PADS[0]) / 2 : 0;
    if (!ids) {
        incident_warning(WARNING_PAD_LIST), note_text("pad: SDL enumeration failed");
        return;
    }
    for (i = count; i-- > 0;) {
        struct controller *c = PADS[0][2 * i];
        for (j = 0; j < n && ids[j] != c->id; j++)
            ;
        if (j == n)
            pad_drop(i);
    }
    for (j = 0; j < n; j++)
        if (!pad_find(ids[j]))
            pad_connect(ids[j], PADS[0] ? (PADS[1] - PADS[0]) / 2 : 0);
    sdl.free(ids);
}

/** Adds the button edges since the last call to each controller's, and sets *rescan when a pad came or went. */
static void pads_drain(int *rescan)
{
    static struct pad_event batch[32];
    int i, n;
    while ((n = sdl.PeepEvents(batch, 32, SDL_GETEVENT, 0, 0xFFFFFFFFu)) > 0) {
        for (i = 0; i < n; i++) {
            struct pad_event *e = batch + i;
            struct controller *c;
            int button;
            switch (e->type) {
            case SDL_EVENT_JOYSTICK_ADDED: case SDL_EVENT_JOYSTICK_REMOVED:
                *rescan = 1;
                continue;
            case SDL_EVENT_JOYSTICK_BUTTON_DOWN: case SDL_EVENT_JOYSTICK_BUTTON_UP:
            case SDL_EVENT_GAMEPAD_BUTTON_DOWN: case SDL_EVENT_GAMEPAD_BUTTON_UP:
                break;
            default:
                continue;
            }
            c = pad_find(e->id);
            /* SDL sends a gamepad's buttons twice, as joystick and as gamepad events:
               https://github.com/libsdl-org/SDL/blob/main/src/joystick/SDL_gamepad.c */
            if (!c || !!c->family != (e->type >= SDL_EVENT_GAMEPAD_AXIS_MOTION))
                continue;
            button = pad_button(c->family, e->button);
            if (button >= 0)
                c->edges[button] |= e->down ? PAD_PRESS : PAD_RELEASE;
        }
    }
}

static void pads_pump(void)
{
    int rescan = 0;
    u32 i;
    if (!pads_ready)
        return;
    sdl.PumpEvents();
    /* SDL delivers no pad events while this lock is held, so the edges and the states agree:
       https://wiki.libsdl.org/SDL3/SDL_LockJoysticks */
    sdl.LockJoysticks();
    pads_drain(&rescan);
    if (rescan) {
        sdl.UnlockJoysticks();
        pads_scan();
        sdl.LockJoysticks();
        pads_drain(&rescan);
    }
    for (i = 0; i < 8; i++)
        if (controllers[i].id)
            pad_capture(controllers + i);
    sdl.UnlockJoysticks();
}

#define FPS_LIMITER 0x5CA36D
#define SCENE (*(volatile u32 *)0x7C8518)
#define CAMERA_POSE(camera) ((float *)((camera) + 0x1C0))
#define CAMERA_CONTROL0 0x9D1090
#define CAMERA_PAD(k) (*(const u8 *)(0x801B6C + 0xC0 * (k)))
#define CAMERA_STICK_X(pad) (*(const volatile u8 *)(0xC87F78 + 0xF0 * (pad)))
#define CAMERA_EPSILON (*(const float *)0x6CE45C)
static void switch_input(u32 row, u32 *repeat)
{
    /* Bit 0 of 0x80151A set is LIFE on, but bit 1 set is EVENTS off (0x56B410). */
    u32 on = row ? !(GAME_SWITCHES & 2) : GAME_SWITCHES & 1;
    if (!(*repeat & 0x0C))
        return;
    if (on != !!(*repeat & 0x08)) {
        GAME_SWITCHES ^= 1 << row;
        GAME_SOUND(1, 0, 0x2CDC, 0x2CDC, 0x1000);
    }
    *repeat &= ~0x0Cu;
}


#ifdef ENRT_MOVING_FIX
static u32 moving_fix = 1;
static const char *const moving_fix_label[2] = {"MOVING CAMERA FIX",
    "\x88\xda\x93\xae\x92\x86\x83\x4a\x83\x81\x83\x89\x95\xe2\x90\xb3"};

static void moving_fix_input(u32 repeat)
{
    WCHAR name[MAX_PATH];
    if (!(repeat & 0x0C) || moving_fix == !!(repeat & 0x08))
        return;
    moving_fix = !!(repeat & 0x08);
    WritePrivateProfileStringW(L"camera", L"moving_fix", moving_fix ? L"on" : L"off", path(name, L"settings.ini"));
    EVENT(SETTING_CHANGE, SET_CAMERA, moving_fix);
    GAME_SOUND(1, 0, 0x2CDC, 0x2CDC, 0x1000);
}
#endif


#ifdef ENRT_MOVING_FIX
static void camera_follow(const struct frame *f)
{
    u32 k = (f->edi - CAMERA_CONTROL0) / 0xF0;
    const float *pose;
    float *facing = (float *)(f->esp + 0x30), x, y, z, len;
    int push;
    if (!moving_fix || k > 1)
        return;
    push = (int)CAMERA_STICK_X(CAMERA_PAD(k)) - 0x7F;
    /* The stick camera's own dead zone (0x4AF6C9). */
    if (push >= -0x40 && push <= 0x40)
        return;
    pose = CAMERA_POSE(f->esi);
    x = pose[4] - pose[0], y = pose[5] - pose[1], z = pose[6] - pose[2];
    len = x * x + y * y + z * z;
    __asm__("fsqrt" : "+t"(len));
    if (len > CAMERA_EPSILON)
        facing[0] = x / len, facing[2] = z / len;
}
#endif


/** The FRAME RATE choices in ticks a second; 0 is the monitor's refresh. */
static const u32 fps_rates[] = {60, 120, 144, 165, 240, 0};
#define FPS_CHOICES (sizeof fps_rates / sizeof *fps_rates)
#define FPS_MAX 360
static u32 fps_choice, vsync = 1, monitor_hz = 60;
/** tools/frame_tie_oracle.py finds this by its magic, and its members by their names here. */
static struct { char magic[16]; u32 unused[3], presents; } hfr_stats = {"ENRT-HFR-STATS"};
static const char *const fps_label[2] = {"FRAME RATE", "\x83\x74\x83\x8c\x81\x5b\x83\x80\x83\x8c\x81\x5b\x83\x67"};
static const char *const fps_monitor[2] = {"MONITOR", "\x83\x82\x83\x6a\x83\x5e\x81\x5b"};
static const char *const vsync_label[2] = {"VSYNC", "\x90\x82\x92\xbc\x93\xaf\x8a\xfa"};
static const char *const switch_value[2] = {"OFF", "ON"};
/** The refresh asked for the full-screen mode; 0 in a window. */
static u32 fullscreen_hz;

/** The refresh in Hz of the monitor the game shows on. A mode Windows rounds down, such as 119 for 119.88, counts as
    the rate it stands for. */
static u32 monitor_refresh(void)
{
    static const u32 nominal[] = {60, 72, 75, 90, 100, 120, 144, 165, 170, 180, 200, 240, 280, 360};
    DEVMODEW mode;
    MONITORINFOEXW info;
    u32 hz = 60, i;
    if (fullscreen_hz)
        hz = fullscreen_hz;
    else {
        info.cbSize = sizeof info, mode.dmSize = sizeof mode, mode.dmDriverExtra = 0;
        if (GetMonitorInfoW(MonitorFromWindow(*(HWND *)(0x7A4568 + 0x160), MONITOR_DEFAULTTOPRIMARY),
                            (MONITORINFO *)&info)
            && EnumDisplaySettingsW(info.szDevice, ENUM_CURRENT_SETTINGS, &mode) && mode.dmDisplayFrequency > 1)
            hz = mode.dmDisplayFrequency;
    }
    for (i = 0; i < sizeof nominal / sizeof *nominal; i++)
        if (hz + 1 == nominal[i])
            hz = nominal[i];
    return hz;
}

static u32 fps_rate(void)
{
    u32 r = fps_rates[fps_choice];
    if (!r || (vsync && r > monitor_hz))
        r = monitor_hz;
    return r < 60 ? 60 : r > FPS_MAX ? FPS_MAX : r;
}

#define TICK_RATE (*(volatile double *)0x7AB088)
#define FRAME_STEP (*(volatile float *)0x7C8500)
static struct tr_clock tr = {60, 0, 1, 0, 1.0f, 1.0, 0, {0}, 1, 1, 1.0f, 1.0f, 0, 1, 0, 60};
/** lod: the character step's far-update factor, 6 when the step runs every 6th tick (0x506EB2), else 1. */
static void __cdecl tr_character(float lod)
{
    tr_window(&tr, lod > 1.5f ? 6 : 1);
}
static void (__cdecl *const tr_character_at)(float) = tr_character;
/** Goes around the catch-up's steps for a skipped frame (0x4B0534, 0x49CF20): begin 1 before them, begin 0 after,
    which puts back the frame60 of the frame being drawn. */
static void __cdecl tr_frame_step(u32 begin)
{
    static u32 drawn;
    if (begin)
        drawn = tr.frame60, tr_skipped(&tr);
    else
        tr.frame60 = drawn;
}
static void (__cdecl *const tr_frame_at)(u32) = tr_frame_step;
static struct tr_touch tr_touched;
static u32 __cdecl tr_touch_contact(u32 slot, u32 index)
{
    return tr_touch(&tr_touched, tr.rate, slot, index);
}
static void __cdecl tr_touch_reset(void)
{
    tr_touch_clear(&tr_touched);
}
static u32 (__cdecl *const tr_touch_at)(u32, u32) = tr_touch_contact;
static void (__cdecl *const tr_touch_reset_at)(void) = tr_touch_reset;
static struct tr_press tr_pressed;
/** Keeps a pass's button presses for the next tick, and draws its frame as a repeat. Call it in a pass of a running
    battle that has no tick. */
static void __cdecl tr_press_skip(void)
{
    tr_repeat(&tr);
    tr_press_keep(&tr_pressed, *(volatile u32 *)0xC87F70, *(volatile u32 *)(0xC87F70 + 0xF0));
}
static void (__cdecl *const tr_press_keep_at)(void) = tr_press_skip;
/** The slots at the rate that is on, and at 60. */
static union { double d; float f; } tr_slot[TR_SLOTS + 1], tr_stock_slot[TR_SLOTS + 1];
/** Has the catalogue's sites take a call as one of the stock game's ticks, with 1 before it and 0 after it: for
    code that runs once a 60 Hz period, on whichever tick. */
static void tr_stock_tick(int begins)
{
    static struct {
        struct tr_clock clock;
        double slots[TR_SLOTS + 1];
    } kept;
    if (tr.rate == 60)
        return;
    if (!begins) {
        tr = kept.clock;
        memcpy(tr_slot, kept.slots, sizeof tr_slot);
        return;
    }
    kept.clock = tr;
    memcpy(kept.slots, tr_slot, sizeof tr_slot);
    tr_whole_tick(&tr);
    memcpy(tr_slot, tr_stock_slot, sizeof tr_slot);
}
static u32 tr_sym[TR_SYM_SLOT + TR_SLOTS], tr_thunk[TR_SITES + 1], tr_wanted = 60, tr_sites_on = 1;
#ifdef ENRT_TEST
static int test_fast_menu;
static int test_input_held(void)
{
    u32 i;
    if (MENU_WORD(0, 0) || MENU_WORD(1, 0))
        return 1;
    for (i = 0; i < 256; i++)
        if (KEYS_HELD[i] & 0x80)
            return 1;
    for (i = 0; i < 8 && pad_present(i); i++)
        if (PAD_DEVICE(i)->buttons)
            return 1;
    return 0;
}
#endif
#ifdef ENRT_TEST
/** tools/frame_tie_oracle.py finds this by its magic, and its members by their names here. rate 0 follows the FRAME
    RATE setting; sites 0 leaves the catalogue out; scenes has a bit for each scene id rate applies in besides the
    battle's; the sites from skip_lo up to skip_hi stay stock. */
static struct { char magic[16]; volatile u32 rate, sites, applied, ticks, periods, skip_lo, skip_hi, scenes, monitor; }
    true_rate = {"ENRT-TRUE-RATE", 0, 1};
#include "true_rate_probe.h"
#include "sound_trace.h"
#endif

static int tr_out_of_memory;

/** Builds the catalogue's thunks. Call once, before anything is patched: 0, once it has noted why, refuses the
    start. */
static int tr_build(void)
{
    u8 *p;
    u32 i, n;
    tr_sym[TR_SYM_STEP] = (u32)&tr.step, tr_sym[TR_SYM_TICK60] = (u32)&tr.tick60, tr_sym[TR_SYM_STEP_D] = (u32)&tr.step_d;
    tr_sym[TR_SYM_N] = (u32)&tr.n, tr_sym[TR_SYM_ONCE] = (u32)&tr.once, tr_sym[TR_SYM_NF] = (u32)&tr.nf;
    tr_sym[TR_SYM_CHARACTER] = (u32)&tr_character_at, tr_sym[TR_SYM_RATE] = (u32)&tr.rate;
    tr_sym[TR_SYM_FRAME60] = (u32)&tr.frame60, tr_sym[TR_SYM_LOD] = (u32)&tr.lod, tr_sym[TR_SYM_FRAME] = (u32)&tr_frame_at;
    tr_sym[TR_SYM_LIMIT] = (u32)&tr.limit, tr_sym[TR_SYM_FRAME_DT] = (u32)&tr.frame_dt;
    tr_sym[TR_SYM_TOUCH] = (u32)&tr_touch_at, tr_sym[TR_SYM_TOUCH_RESET] = (u32)&tr_touch_reset_at;
    tr_sym[TR_SYM_TOUCH_CLOCK] = (u32)&tr_touched.clock;
    tr_sym[TR_SYM_PRESS_KEEP] = (u32)&tr_press_keep_at, tr_sym[TR_SYM_PRESS_DUE] = (u32)tr_pressed.due;
    for (i = 0; i < TR_SLOTS; i++)
        tr_sym[TR_SYM_SLOT + i] = (u32)&tr_slot[i];
    if (!(p = VirtualAlloc(0, 0x10000, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE)))
        return tr_out_of_memory = 1, note_text("refused: true frame rate, no memory for its thunks"), 0;
    for (i = 0; i < TR_SITES; i++) {
        const struct tr_site *s = &tr_sites[i];
        if (s->kind == TR_OPERAND)
            continue;
        n = s->kind == TR_PATCH ? tr_patch(p, (u32)p, tr_pool + s->code, s->va + s->len, tr_sym, TR_SYM_SLOT + TR_SLOTS)
                         : tr_gate(p, (u32)p, s->when, tr_pool + s->code, tr_pool + s->alt, s->va + s->len, tr_sym,
                                   TR_SYM_SLOT + TR_SLOTS);
        if (!n)
            return note_value("refused: true frame rate, a bad thunk at", s->va), 0;
        tr_thunk[i] = (u32)p;
        p += (n + 15) & ~15u;
    }
    return 1;
}

/** Whether VSYNC paces the presents at rate: it is on, and the monitor's refresh reaches rate or is 1 Hz short. */
#define VSYNC_PACES(rate) (vsync && monitor_refresh() + 1 >= (rate))

/** A tr.limit in presents a second that no game reaches, which switches the stock limiter off. */
#define TR_LIMIT_OFF 1000

static void tr_prepare(struct patch_group *group, u32 rate)
{
    u32 i, k;
    static u8 code[1024];
    for (i = 0; i < TR_SITES; i++) {
        const struct tr_site *s = &tr_sites[i];
#ifdef ENRT_TEST
        u32 on = tr_sites_on && (rate != 60 || s->every_rate || s->va == 0x5CA36D);
#else
        u32 on = tr_sites_on && (rate != 60 || s->every_rate);
#endif
        for (k = 0; k < s->len && k < sizeof code; k++)
            code[k] = tr_stock[s->stock + k];
#ifdef ENRT_TEST
        if (s->va >= true_rate.skip_lo && s->va < true_rate.skip_hi)
            ;
        else
#endif
        if (on && s->kind == TR_OPERAND)
            tr_put32(code + s->operand, (u32)&tr_slot[s->slot]);
        else if (on) {
            code[0] = 0xE9, tr_put32(code + 1, tr_thunk[i] - (s->va + 5));
            for (k = 5; k < s->len; k++)
                code[k] = 0x90;
        }
        if (!patch_stage(group, (void *)s->va, code, s->len))
            return;
    }
}

static void tr_publish(u32 rate)
{
    u32 i;
    tr_set_rate(&tr, rate);
    tr_touch_clear(&tr_touched);
    tr_press_clear(&tr_pressed);
    /* The stock limiter (0x5CA330) waits after each present: at the refresh's own rate, on top of VSYNC's wait, it
       would now and then miss a refresh. */
    if (rate != 60 && VSYNC_PACES(rate))
        tr.limit = TR_LIMIT_OFF;
#ifdef ENRT_TEST
    rates_disarm_all();
#endif
    for (i = 0; i < TR_SLOTS; i++) {
        double x = tr_slots[i].f64 ? *(const double *)tr_slots[i].va : *(const float *)tr_slots[i].va;
        double y = tr_transform(tr_slots[i].transform, x, tr.step_d);
        if (tr_slots[i].f64)
            tr_slot[i].d = y, tr_stock_slot[i].d = x;
        else
            tr_slot[i].f = (float)y, tr_stock_slot[i].f = (float)x;
    }
    FRAME_STEP = rate == 60 ? 1.0f : tr.step;
    TICK_RATE = rate;
    note_value("true frame rate: ticks a second", rate);
}

/** Apply timing edits between ticks. Advance the clock only after the complete set is installed. */
static void tr_apply(u32 rate)
{
    struct patch_group group = {.executable = 1};
    tr_prepare(&group, rate);
    if (live_commit(&group, WARNING_RATE))
        tr_publish(rate);
}

/** Moves the battle's clock on by one pass. Call from the message pump, outside any tick. */
static void tr_pump(void)
{
    static LARGE_INTEGER hz, was;
    LARGE_INTEGER now;
    u32 n;
    if (!hz.QuadPart)
        QueryPerformanceFrequency(&hz), QueryPerformanceCounter(&was);
    QueryPerformanceCounter(&now);
#ifdef ENRT_TEST
    cover.phase = 0;
    cover_pump();
    watch_pump();
    calls_pump();
    rates_pump();
    if (tr_sites_on != !!true_rate.sites && tr.rate != 60)
        tr_apply(60);
    tr_sites_on = !!true_rate.sites;
#endif
#ifdef ENRT_TEST
    if (true_rate.rate == 0 && tr_wanted != fps_rate() && tr.rate != 60)
        tr_apply(60);
#endif
    if (tr.rate == 60) {
        static u32 scene_was = (u32)-1;
        if (SCENE != scene_was)
            monitor_hz = monitor_refresh();
        scene_was = SCENE;
        tr_wanted = fps_rate();
    }
#ifdef ENRT_TEST
    if (true_rate.rate >= 60 && true_rate.rate <= FPS_MAX)
        tr_wanted = true_rate.rate;
    n = (SCENE == 2 || SCENE == 6 || (SCENE < 32 && true_rate.scenes >> SCENE & 1)) ? tr_wanted : 60;
#else
    n = SCENE == 2 || SCENE == 6 ? tr_wanted : 60;
#endif
    static u32 failed;
    if (failed != n)
        failed = 0;
    int change = n != tr.rate && !failed;
    if (change) {
        tr_apply(n);
        if (n != tr.rate)
            failed = n;
    }
    if (!change || failed) {
        if (tr.rate != 60)
            tr_frame(&tr, (double)(now.QuadPart - was.QuadPart) / (double)hz.QuadPart);
        else
            tr_present(&tr);
    }
    was = now;
#ifdef ENRT_TEST
    tr.limit = SCENE != 2 && SCENE != 6 && test_fast_menu && !test_input_held() ? TR_LIMIT_OFF : tr.rate;
    true_rate.applied = tr.rate, true_rate.ticks = tr.ticks, true_rate.periods = tr.periods;
    if (true_rate.monitor == 1)
        true_rate.monitor = monitor_refresh();
#endif
}


/** DISPLAY_APPLY(DISPLAY_SETUP) Resets the device, as the game does after a change on its Graphics screen
    (0x56CF5F). */
#define DISPLAY_SETUP 0x7A4568
#define DISPLAY_APPLY_AT 0x5CB8C0
#define DISPLAY_APPLY ((u32 (__attribute__((thiscall)) *)(void *))DISPLAY_APPLY_AT)
static u32 present_windowed = 1;

static void fps_input(u32 repeat)
{
    WCHAR name[MAX_PATH], value[8];
    u32 was = fps_choice, r;
    if (repeat & 0x04 && fps_choice > 0)
        fps_choice--;
    else if (repeat & 0x08 && fps_choice < FPS_CHOICES - 1)
        fps_choice++;
    if (fps_choice == was)
        return;
    r = fps_rates[fps_choice];
    if (r)
        value[0] = r >= 100 ? '0' + r / 100 : '0' + r / 10 % 10, value[1] = r >= 100 ? '0' + r / 10 % 10 : '0' + r % 10,
            value[2] = r >= 100 ? '0' + r % 10 : 0, value[3] = 0;
    else
        lstrcpyW(value, L"monitor");
    WritePrivateProfileStringW(L"display", L"fps", value, path(name, L"settings.ini"));
    EVENT(SETTING_CHANGE, SET_FPS, r);
    GAME_SOUND(1, 0, 0x2CDC, 0x2CDC, 0x1000);
    if (!present_windowed)
        DISPLAY_APPLY((void *)DISPLAY_SETUP);
    monitor_hz = monitor_refresh();
}

static void vsync_input(u32 repeat)
{
    WCHAR name[MAX_PATH];
    if (!(repeat & 0x0C) || vsync == !!(repeat & 0x08))
        return;
    vsync = !!(repeat & 0x08);
    WritePrivateProfileStringW(L"display", L"vsync", vsync ? L"on" : L"off", path(name, L"settings.ini"));
    EVENT(SETTING_CHANGE, SET_VSYNC, vsync);
    GAME_SOUND(1, 0, 0x2CDC, 0x2CDC, 0x1000);
    DISPLAY_APPLY((void *)DISPLAY_SETUP);
    monitor_hz = monitor_refresh();
}

static void fps_value(u32 centre, u32 y)
{
    u32 mode = FONT_MODE, colour = FONT_COLOUR, r = fps_rates[fps_choice];
    u8 w = FONT_CELL[0], h = FONT_CELL[1], alpha = FONT_ALPHA;
    char number[12], *p = number;
    const char *value = number;
    if (!r)
        value = fps_monitor[!english];
    else {
        if (r >= 100)
            *p++ = '0' + r / 100;
        *p++ = '0' + r / 10 % 10, *p++ = '0' + r % 10;
        if (english)
            *p++ = ' ';
        *p++ = 'F', *p++ = 'P', *p++ = 'S', *p = 0;
    }
    centre -= measure(value) / 2, y += (42 - LABEL_CELL) / 2;
    GAME_FONT(LABEL_CELL, LABEL_CELL, 5);
    draw(value, centre, y, 0);
    arrows(value, centre, y, fps_choice > 0, fps_choice < FPS_CHOICES - 1);
    FONT_CELL[0] = w, FONT_CELL[1] = h, FONT_MODE = mode, FONT_COLOUR = colour, FONT_ALPHA = alpha;
}

static void fps_row(u32 x, u32 y, int chosen)
{
    u32 mode = FONT_MODE, colour = FONT_COLOUR;
    u8 w = FONT_CELL[0], h = FONT_CELL[1], alpha = FONT_ALPHA;
    if ((int)x < 0)
        return;
    shadowed(fps_label[!english], x + LABEL_CENTRE - measure(fps_label[!english]) / 2, y + (42 - LABEL_CELL) / 2,
             LABEL_CELL, chosen ? &chosen_colour : &label_colour);
    FONT_CELL[0] = w, FONT_CELL[1] = h, FONT_MODE = mode, FONT_COLOUR = colour, FONT_ALPHA = alpha;
    fps_value(x + VALUE_CENTRE + VALUE_STEP / 2, y);
}

/** D3DPRESENT_PARAMETERS as u32s: https://learn.microsoft.com/en-us/windows/win32/direct3d9/d3dpresent-parameters */
enum {
    PRESENT_BUFFER_W,
    PRESENT_BUFFER_H,
    PRESENT_FORMAT,
    PRESENT_BUFFER_COUNT,
    PRESENT_MULTISAMPLE_TYPE,
    PRESENT_MULTISAMPLE_QUALITY,
    PRESENT_SWAP_EFFECT,
    PRESENT_DEVICE_WINDOW,
    PRESENT_WINDOWED,
    PRESENT_AUTO_DEPTH,
    PRESENT_AUTO_DEPTH_FORMAT,
    PRESENT_FLAGS,
    PRESENT_REFRESH,
    PRESENT_INTERVAL
};
#define D3DPRESENT_INTERVAL_IMMEDIATE 0x80000000u
#define D3DFMT_X8R8G8B8 22
static u32 game_interval = 1, game_refresh, set_refresh, present_adapter;
static void *present_d3d;

/** Puts VSYNC and the full-screen refresh into p, the D3DPRESENT_PARAMETERS of a CreateDevice or Reset. */
static void present_params(u32 *p)
{
    u32 i, count, mode[4], want = fps_rates[fps_choice] ? fps_rates[fps_choice] : FPS_MAX, best = 0;
    void *d3d = present_d3d;
    if (p[PRESENT_INTERVAL] != D3DPRESENT_INTERVAL_IMMEDIATE)
        game_interval = p[PRESENT_INTERVAL];
    p[PRESENT_INTERVAL] = vsync ? game_interval : D3DPRESENT_INTERVAL_IMMEDIATE;
    if (!set_refresh || p[PRESENT_REFRESH] != set_refresh)
        game_refresh = p[PRESENT_REFRESH];
    p[PRESENT_REFRESH] = game_refresh, set_refresh = fullscreen_hz = 0;
    present_windowed = p[PRESENT_WINDOWED];
    if (p[PRESENT_WINDOWED] || fps_choice == 0 || !d3d)
        return;
    count = COM(d3d, D3D_GET_ADAPTER_MODE_COUNT, 3)(d3d, present_adapter, D3DFMT_X8R8G8B8);
    for (i = 0; i < count; i++)
        if (COM(d3d, D3D_ENUM_ADAPTER_MODES, 5)(d3d, present_adapter, D3DFMT_X8R8G8B8, i, (u32)mode) >= 0
            && mode[0] == p[PRESENT_BUFFER_W] && mode[1] == p[PRESENT_BUFFER_H] && mode[2] <= FPS_MAX
            && (best < want ? mode[2] > best : mode[2] >= want && mode[2] < best))
            best = mode[2];
    if (best > 60)
        p[PRESENT_REFRESH] = set_refresh = fullscreen_hz = best;
}

typedef long (__stdcall *create_device_fn)(void *, u32, u32, void *, u32, void *, void **);
typedef long (__stdcall *present_fn)(void *, const void *, const void *, void *, const void *);
typedef long (__stdcall *reset_fn)(void *, void *);
typedef long (__stdcall *test_fn)(void *);
static struct hooks hooks;
#define REAL(type, object, slot) ((type)hook_real(&hooks, (object), (slot)))

#define GRIP_PLAYER(n) ((const u8 *)(0x9DE420 + 0x2200 * (n)))
static u32 grip_actions[2];
/** The private clip for an actor's pose, or 0 to keep the stock one. Only an extended bank has them, once the stock
    reader has loaded it (0x4BFB0A). */
static u32 musou_pose(const u8 *actor, u32 action)
{
    u32 who = *(const u32 *)(actor + 0xea0);
    if (who >= 96)
        return 0;
    const struct grip_officer *officer = grip_roster + who;
    /* 0x50D020 reads the close-up actor at view + 0x28. Mode zero at 0x50FEB0 owns the True Musou view. */
    int closeup = action == officer->follow && !*(const u32 *)0xbfd430 && *(const u8 **)0xbfd458 == actor;
    u32 clip = grip_clip(officer, action, actor + 0x1990, closeup);
    if (!clip || !served(officer->key))
        return 0;
    const u8 *motion = *(const u8 **)(actor + 0xe98);
    if (!motion)
        return 0;
    u32 offset = motion[28] * 0x14d8;
    const u32 *table = (const u32 *)(0x8f30d8 + offset);
    if (*(const u32 *)(0x8f301c + offset) != officer->count || !table[clip])
        return 0;
    if (who == 93 && (actor == GRIP_PLAYER(0) || actor == GRIP_PLAYER(1)))
        grip_actions[actor == GRIP_PLAYER(1)] = *(const u32 *)(motion + 8) + 36 * action;
#ifdef ENRT_TEST
    note_value("True Musou officer and clip", (who << 16) | clip);
#endif
    return table[clip];
}
#include "method_group.h"
#include "const_cache.h"
#include "early_z.h"
#include "musou_draw.h"

#ifdef ENRT_LOG
static void state_note(const char *kind, u32 index, u32 value)
{
    char label[16], *p = label;
    while (*kind)
        *p++ = *kind++;
    *put_hex(p, index, 3) = 0;
    note_value(label, value);
}

static u32 dump_after;

static void state_dump(void *device, const char *when)
{
    static const u32 transforms[] = {2, 3, 16, 17, 18, 19, 20, 21, 22, 23, 256};
    u32 i, j, value, info[4];
    u32 f[256 * 4];
    void *object;
    note_value(when, 1);
    for (i = 0; i < 256; i++)
        if (value = 0, COM(device, DEVICE_GET_RENDER_STATE, 3)(device, i, (u32)&value) >= 0)
            state_note("rs ", i, value);
    for (i = 0; i < 16; i++)
        for (j = 1; j < 14; j++)
            if (value = 0, COM(device, DEVICE_GET_SAMPLER_STATE, 4)(device, i, j, (u32)&value) >= 0)
                state_note("ss ", i << 8 | j, value);
    for (i = 0; i < 8; i++)
        for (j = 1; j < 33; j++)
            if (value = 0, COM(device, DEVICE_GET_TEXTURE_STAGE_STATE, 4)(device, i, j, (u32)&value) >= 0)
                state_note("ts ", i << 8 | j, value);
    if (object = 0, COM(device, DEVICE_GET_VERTEX_SHADER, 2)(device, (u32)&object) >= 0 && object)
        note_value("vs", (u32)object), COM(object, UNKNOWN_RELEASE, 1)(object);
    if (object = 0, COM(device, DEVICE_GET_PIXEL_SHADER, 2)(device, (u32)&object) >= 0 && object)
        note_value("ps", (u32)object), COM(object, UNKNOWN_RELEASE, 1)(object);
    if (object = 0, COM(device, DEVICE_GET_VERTEX_DECLARATION, 2)(device, (u32)&object) >= 0 && object)
        note_value("decl", (u32)object), COM(object, UNKNOWN_RELEASE, 1)(object);
    if (value = 0, COM(device, DEVICE_GET_FVF, 2)(device, (u32)&value) >= 0)
        note_value("fvf", value);
    if (object = 0, info[0] = info[1] = 0,
        COM(device, DEVICE_GET_STREAM_SOURCE, 5)(device, 0, (u32)&object, (u32)&info[0], (u32)&info[1]) >= 0 && object)
        note_value("stream0", (u32)object), note_value("stream0 stride", info[1]),
            COM(object, UNKNOWN_RELEASE, 1)(object);
    for (i = 0; i < 8; i++)
        if (object = 0, COM(device, DEVICE_GET_TEXTURE, 3)(device, i, (u32)&object) >= 0 && object)
            state_note("tex ", i, (u32)object), COM(object, UNKNOWN_RELEASE, 1)(object);
    for (i = 0; i < sizeof transforms / sizeof *transforms; i++)
        if (COM(device, DEVICE_GET_TRANSFORM, 3)(device, transforms[i], (u32)f) >= 0)
            for (j = 0; j < 16; j++)
                state_note("tm ", transforms[i] << 4 | j, f[j]);
    if (COM(device, DEVICE_GET_VERTEX_SHADER_CONSTANT_F, 4)(device, 0, (u32)f, 256) >= 0)
        for (i = 0; i < 256 * 4; i++)
            state_note("vc ", i, f[i]);
    if (COM(device, DEVICE_GET_PIXEL_SHADER_CONSTANT_F, 4)(device, 0, (u32)f, 32) >= 0)
        for (i = 0; i < 32 * 4; i++)
            state_note("pc ", i, f[i]);
    note_value("dump end", 1);
}
#endif

/** The edge of the HUD element being drawn: -1 left, 1 right, 0 none. */
static volatile int hud_side;
static void hud_flush(u32 *node);
static void field_report(u32 *node);
#ifdef ENRT_LOG
static void survey_packet(const u32 *node);
static void survey_builder(const struct frame *f);
#endif

#define FTOL 0x69CAB0
#define MAIN_DISPLAY 0x7A4568
#define DEFAULT_SIZE 6
static u32 size_at = DEFAULT_SIZE, out_w = 1920, out_h = 1080, scene_w = 1920, scene_h = 1080, display_ok;
/** The 16:9 area that 2D, menus and video fill, in output px. */
static u32 area_w = 1920, area_h = 1080;
/** The save's display mode: 0 full screen, 1 windowed or borderless. */
#define WINDOWED_BYTE (*(volatile u8 *)0x80152E)
#define DISPLAY_WINDOW (*(HWND *)(MAIN_DISPLAY + 0x160))
/** In the order of the BAND_DISPLAY bands. The game itself knows the first two (0x475D70). MODE_FROM_SAVE: settings.ini
    names none, so WINDOWED_BYTE decides, once the save is loaded. */
enum display_mode { FULLSCREEN, WINDOWED, BORDERLESS, MODE_FROM_SAVE };
/** Each mode's place in the Graphics row, left to right, and back. */
static const u8 mode_slot[] = {[WINDOWED] = 0, [BORDERLESS] = 1, [FULLSCREEN] = 2},
    slot_mode[] = {WINDOWED, BORDERLESS, FULLSCREEN};
static u32 display_mode = MODE_FROM_SAVE, desk_w = 1920, desk_h = 1080;
/** The window's client size: the desktop's when borderless, else the output's. */
static u32 win_w = 1920, win_h = 1080;
static RECT present_to;
/** The monitor that monitor_w and monitor_h describe; 0 makes monitor_mode read them again. */
static HMONITOR monitor_at;
static u32 monitor_w, monitor_h;

/** The desktop mode of the monitor the game window is on, which a full-screen mode switch leaves alone. */
static void monitor_mode(u32 *w, u32 *h)
{
    HMONITOR monitor = MonitorFromWindow(DISPLAY_WINDOW, MONITOR_DEFAULTTOPRIMARY);
    if (monitor != monitor_at) {
        MONITORINFOEXW info;
        DEVMODEW mode;
        info.cbSize = sizeof info, mode.dmSize = sizeof mode, mode.dmDriverExtra = 0;
        monitor_w = (u32)GetSystemMetrics(SM_CXSCREEN), monitor_h = (u32)GetSystemMetrics(SM_CYSCREEN);
        if (GetMonitorInfoW(monitor, (MONITORINFO *)&info)
            && (EnumDisplaySettingsW(info.szDevice, ENUM_REGISTRY_SETTINGS, &mode)
                || EnumDisplaySettingsW(info.szDevice, ENUM_CURRENT_SETTINGS, &mode)))
            monitor_w = mode.dmPelsWidth, monitor_h = mode.dmPelsHeight;
        monitor_at = monitor;
        note_value("display: monitor mode", monitor_w << 16 | monitor_h);
    }
    *w = monitor_w, *h = monitor_h;
}

/* Present takes a destination rectangle only on a COPY swap chain,
   https://learn.microsoft.com/en-us/windows/win32/api/d3d9/nf-d3d9-idirect3ddevice9-present, and the game's cannot
   be one: it reads back each of its back buffers (0x5C980C). DXVK takes the rectangle on any swap chain in a window:
   https://github.com/doitsujin/dxvk/blob/master/src/d3d9/d3d9_swapchain.cpp */
#define D3DERR_INVALIDCALL ((long)0x8876086C)
static long long battle_time_now(void);
static void battle_presented(long long entered, long long returned);

static HWND bars_window, picture_window;
static int rect_refused;

static LRESULT CALLBACK view_proc(HWND window, UINT message, WPARAM w, LPARAM l)
{
    return message == WM_NCHITTEST ? HTTRANSPARENT : DefWindowProcW(window, message, w, l);
}

/** The child window for Present to draw a borderless picture into, made or moved to present_to; 0 when not
    borderless. It halves the frame rate under Proton, so use it only where Present refuses a rectangle. */
static HWND present_window(HWND game)
{
    static RECT bars_at, picture_at;
    RECT bars;
    if (display_mode != BORDERLESS || !game) {
        if (bars_window)
            DestroyWindow(bars_window), bars_window = picture_window = 0;
        return 0;
    }
    if (!bars_window) {
        WNDCLASSW c = {0, view_proc, 0, 0, GetModuleHandleW(0), 0, 0, 0, 0, L"wozmod-bars"};
        c.hbrBackground = (HBRUSH)GetStockObject(BLACK_BRUSH);
        RegisterClassW(&c);
        c.hbrBackground = 0, c.lpszClassName = L"wozmod-picture";
        RegisterClassW(&c);
        bars_window = CreateWindowExW(0, L"wozmod-bars", 0, WS_CHILD | WS_VISIBLE | WS_CLIPCHILDREN, 0, 0, 0, 0, game, 0,
                                      GetModuleHandleW(0), 0);
        picture_window = bars_window ? CreateWindowExW(0, L"wozmod-picture", 0, WS_CHILD | WS_VISIBLE, 0, 0, 0, 0,
                                                       bars_window, 0, GetModuleHandleW(0), 0) : 0;
        SetRectEmpty(&bars_at), SetRectEmpty(&picture_at);
        if (!picture_window) {
            incident_warning(WARNING_WINDOW), note_value("refused: borderless picture window", GetLastError());
            if (bars_window)
                DestroyWindow(bars_window), bars_window = 0;
            return 0;
        }
    }
    GetClientRect(game, &bars);
    if (!EqualRect(&bars, &bars_at))
        bars_at = bars, SetWindowPos(bars_window, HWND_TOP, 0, 0, bars.right, bars.bottom, SWP_NOACTIVATE);
    if (!EqualRect(&present_to, &picture_at))
        picture_at = present_to, SetWindowPos(picture_window, 0, present_to.left, present_to.top,
                                              present_to.right - present_to.left, present_to.bottom - present_to.top,
                                              SWP_NOACTIVATE | SWP_NOZORDER);
    return picture_window;
}

/** The frame counter of the battle loading screen, which only 0x562090 raises. */
#define LOADING_FRAME (*(const volatile u32 *)0xC2F2B4)

static int distant_drawn;
static long __stdcall present(void *device, const void *from, const void *to, void *window, const void *dirty)
{
    HWND view;
#ifdef ENRT_LOG
    if (dump_after && !--dump_after)
        state_dump(device, "after reset: states");
#endif
    long result;
    long long entered;
    grip_frame(device, 0);
    distant_drawn = 0;
    hires_sweep(device);
    hfr_stats.presents++;
    free_space_frame(GetTickCount(), LOADING_FRAME);
    view = rect_refused ? present_window(DISPLAY_WINDOW) : 0;
    if (display_mode == BORDERLESS && !to && !window)
        to = view ? 0 : &present_to, window = view;
#ifdef ENRT_TEST
    av_u64 av_at = av_mode ? av_before(device, tr.ticks) : 0;
    if (test_fast_menu && SCENE != 2 && SCENE != 6 && !av_mode && !test_input_held()) {
        static u32 fast_skip;
        static DWORD fast_shown;
        if (++fast_skip < 8)
            return 0;
        fast_skip = 0;
        {
            DWORD elapsed = GetTickCount() - fast_shown;
            if (fast_shown && elapsed < 16)
                Sleep(16 - elapsed);
            fast_shown = GetTickCount();
        }
    }
#endif
    entered = battle_time_now();
    SNAP(FRAMES, hfr_stats.presents, 0);
    result = REAL(present_fn, device, DEVICE_PRESENT)(device, from, to, window, dirty);
#ifdef ENRT_TEST
    if (av_at)
        av_after(av_at, result, tr.ticks);
#endif
    if (result == D3DERR_INVALIDCALL && to == &present_to && (view = (rect_refused = 1, present_window(DISPLAY_WINDOW)))) {
        note_text("display: Present refuses a destination rectangle; borderless presents into a child window");
        result = REAL(present_fn, device, DEVICE_PRESENT)(device, from, 0, view, dirty);
    }
    static long previous_result;
    if (previous_result != result) {
        EVENT(GRAPHICS, 1, result);
        if (result < 0)
            RECORD(13, LAST_ERROR_ROW, 1, result, hfr_stats.presents);
        previous_result = result;
    }
    SNAP(FRAMES, hfr_stats.presents, 1, result);
    battle_presented(entered, battle_time_now());
#ifdef ENRT_BOOTLOG
    {
        static long failed = 1;
        if (result < 0 && result != failed)
            failed = result, note_value("boot: Present failed", (u32)result);
    }
#endif
    return result;
}

#ifdef ENRT_BOOTLOG
static u32 boot_resets, boot_tests;
static long boot_test_last = 1;

static void boot_params(const char *what, long result, const u32 *p)
{
    HWND window = p[PRESENT_DEVICE_WINDOW] ? (HWND)p[PRESENT_DEVICE_WINDOW] : DISPLAY_WINDOW;
    RECT client = {0};
    GetClientRect(window, &client);
    note_value(what, (u32)result);
    note_value("  window style", (u32)GetWindowLongA(window, GWL_STYLE));
    note_value("  window ex style", (u32)GetWindowLongA(window, GWL_EXSTYLE));
    note_value("  window client w << 16 | h", (u32)client.right << 16 | (u32)client.bottom);
    note_value("  back buffer w << 16 | h", p[PRESENT_BUFFER_W] << 16 | p[PRESENT_BUFFER_H]);
    note_value("  format, count", p[PRESENT_FORMAT] << 8 | p[PRESENT_BUFFER_COUNT]);
    note_value("  multisample type << 16 | quality", p[PRESENT_MULTISAMPLE_TYPE] << 16 | p[PRESENT_MULTISAMPLE_QUALITY]);
    note_value("  swap effect", p[PRESENT_SWAP_EFFECT]), note_value("  windowed", p[PRESENT_WINDOWED]);
    note_value("  auto depth << 16 | its format", p[PRESENT_AUTO_DEPTH] << 16 | p[PRESENT_AUTO_DEPTH_FORMAT]);
    note_value("  flags", p[PRESENT_FLAGS]), note_value("  refresh", p[PRESENT_REFRESH]);
    note_value("  interval", p[PRESENT_INTERVAL]);
}

static long __stdcall boot_test(void *device)
{
    long r = REAL(test_fn, device, DEVICE_TEST_COOPERATIVE_LEVEL)(device);
    boot_tests++;
    if (r != boot_test_last)
        boot_test_last = r, note_value("boot: TestCooperativeLevel now", (u32)r),
        note_value("boot: at test", boot_tests);
    return r;
}

static void boot_beat(void)
{
    static DWORD last;
    HWND window = DISPLAY_WINDOW;
    const u8 *save = *(const u8 *const volatile *)0xC5DE48;
    if (GetTickCount() - last < 5000)
        return;
    last = GetTickCount();
    note_value("boot: beat, Resets tried", boot_resets), note_value("boot: beat, lost-device tests", boot_tests);
    note_value("boot: beat, presents", hfr_stats.presents);
    note_value("boot: beat, save state", save ? *(const u32 *)(save + 4) : 0xFFFFFFFF);
    note_value("boot: beat, foreground << 1 | minimized", (GetForegroundWindow() == window) << 1 | !!IsIconic(window));
}
#endif

/* No stock instruction names an address in .data past 0x1413144, and .data ends at 0x1414000. */
#define VISIBILITY_GRID 0x1413200
#define VISIBILITY_LIMITS 0x1413E00
/** The most a ring can hold: the 96 x 96 ground blocks of the long distance, two tiles of four 36-byte vertices
    each. */
#define GROUND_RING_ROOM 0x288000
#include "ground.h"
#include "distant_soldiers.h"
#include "motion_sampler.h"
#include "visible_cells.h"
#include "old_skeleton.h"
#include "motion_cache.h"
#include "motion_change.h"
#include "pose_parallel.h"
#include "render_fast.h"
#include "prop_draw.h"
#include "squad_budget.h"
#include "squad_target.h"

static long __stdcall reset(void *device, void *params)
{
    const_cache_invalidate();
    ez_invalidate_device_state();
    render_fast_reset();
    clear_outfits();
    ground_release();
    long result;
#ifdef ENRT_LOG
    state_dump(device, "reset: states before");
#endif
    grip_frame(device, 1);
    if (device == hires_device)
        hires_detach();
    present_params(params);
    EVENT(GRAPHICS, 2, 0);
    result = REAL(reset_fn, device, DEVICE_RESET)(device, params);
#ifdef ENRT_BOOTLOG
    if (++boot_resets <= 5 || boot_resets % 500 == 0 || result >= 0)
        boot_params("boot: Reset result", result, params), note_value("boot: Reset try", boot_resets);
#endif
    EVENT(GRAPHICS, 3, result);
    if (result < 0)
        RECORD(13, LAST_ERROR_ROW, 3, result, hfr_stats.presents);
    monitor_at = 0;
#ifdef ENRT_LOG
    note_value("reset: result", (u32)result);
    note_value("display: reset back buffer", ((u32 *)params)[PRESENT_BUFFER_W] << 16 | ((u32 *)params)[PRESENT_BUFFER_H]);
    note_value("display: reset windowed", ((u32 *)params)[PRESENT_WINDOWED]);
    dump_after = 120;
#endif
    /* The engine forgets its shaders before a Reset (0x605BE0, from 0x5C9120) and trusts the Reset to unbind them.
       DXVK leaves them bound, and the menus would draw through the battle's:
       https://github.com/doitsujin/dxvk/blob/master/src/d3d9/d3d9_device.cpp (ResetState) */
    if (result >= 0)
        COM(device, DEVICE_SET_VERTEX_SHADER, 2)(device, 0), COM(device, DEVICE_SET_PIXEL_SHADER, 2)(device, 0);
    if (result >= 0)
        hires_attach(), prompts_sharpen(0), notes_again();
    return result;
}

#ifdef ENRT_LOG
typedef long (__stdcall *create_fn)(void *, u32, u32, u32, u32, u32, u32, void **, void *);

static long __stdcall create_target(void *d, u32 w, u32 h, u32 format, u32 ms, u32 q, u32 lock, void **out, void *share)
{
    note_value("display: render target", w << 16 | h);
    return REAL(create_fn, d, DEVICE_CREATE_RENDER_TARGET)(d, w, h, format, ms, q, lock, out, share);
}

static long __stdcall create_depth(void *d, u32 w, u32 h, u32 format, u32 ms, u32 q, u32 discard, void **out, void *share)
{
    note_value("display: depth surface", w << 16 | h);
    return REAL(create_fn, d, DEVICE_CREATE_DEPTH_STENCIL_SURFACE)(d, w, h, format, ms, q, discard, out, share);
}
#endif

static long __stdcall create_device(void *d3d, u32 adapter, u32 type, void *window, u32 flags, void *params, void **device)
{
    long result;
    present_d3d = d3d, present_adapter = adapter, present_params(params);
    result = REAL(create_device_fn, d3d, D3D_CREATE_DEVICE)(d3d, adapter, type, window, flags, params, device);
    EVENT(GRAPHICS, 0, result);
    if (result < 0) {
        incident_warning(WARNING_DEVICE);
        RECORD(13, LAST_ERROR_ROW, 0, result, hfr_stats.presents);
    }
    note_card(d3d, adapter, monitor_refresh());
#ifdef ENRT_BOOTLOG
    {
        u32 mode[4] = {0};
        boot_params("boot: CreateDevice result", result, params);
        note_value("boot: device type << 16 | adapter", type << 16 | adapter), note_value("boot: behaviour flags", flags);
        note_value("boot: focus window is foreground", GetForegroundWindow() == (HWND)window);
        if (COM(d3d, D3D_GET_ADAPTER_DISPLAY_MODE, 3)(d3d, adapter, (u32)mode) >= 0)
            note_value("boot: adapter mode w << 16 | h", mode[0] << 16 | mode[1]),
                note_value("boot: adapter refresh", mode[2]), note_value("boot: adapter format", mode[3]);
    }
#endif
#ifdef ENRT_LOG
    note_value("display: device back buffer", ((u32 *)params)[PRESENT_BUFFER_W] << 16 | ((u32 *)params)[PRESENT_BUFFER_H]);
    note_value("display: device windowed", ((u32 *)params)[PRESENT_WINDOWED]);
#endif
    if (result >= 0) {
        methods_begin(&hooks, *device);
#ifdef ENRT_BOOTLOG
        stage_method(*device, DEVICE_TEST_COOPERATIVE_LEVEL, (void *)boot_test);
#endif
#ifdef ENRT_LOG
        stage_method(*device, DEVICE_CREATE_RENDER_TARGET, (void *)create_target);
        stage_method(*device, DEVICE_CREATE_DEPTH_STENCIL_SURFACE, (void *)create_depth);
#endif
        stage_method(*device, DEVICE_DRAW_INDEXED_PRIMITIVE, (void *)watch_draw);
        stage_method(*device, DEVICE_RESET, (void *)reset);
        stage_method(*device, DEVICE_PRESENT, (void *)present);
        const_cache_hook_device(*device);
        ez_hook_device(*device);
        if (graphics_end()) {
            const_cache_bind_device(*device);
            ez_bind_device(*device);
        }
    }
#ifdef ENRT_BOOTLOG
    if (result >= 0) {
        void **vtable = *(void ***)*device;
        note_value("boot: device", (u32)*device), note_value("boot: its vtable", (u32)vtable);
        note_value("boot: its Reset << 2 | Present << 1 | TestCooperativeLevel are ours",
             (vtable[DEVICE_RESET] == (void *)reset) << 2 | (vtable[DEVICE_PRESENT] == (void *)present) << 1
                 | (vtable[DEVICE_TEST_COOPERATIVE_LEVEL] == (void *)boot_test));
    }
#endif
    return result;
}

/* The y (0x54F3B1) and the height (0x54F38D) at which the game draws the cut-in strip. */
#define CUTIN_STRIP_Y 0x19A
#define CUTIN_STRIP_ROWS 112

/** The y to draw s at, in rows of cell 24 pitch apart, for its ink, from the first row's cap line to the last row's
    baseline, to centre on top to top + height. Without our glyphs, y. */
static u32 block_y(u32 top, u32 height, const char *s, u32 pitch, u32 y)
{
    double unit = 24 / 1200.0, none;
    if (!glyph_handle)
        return y;
    return (u32)(text_fit_centre(top, height, height, (glyph_font.base - glyph_font.zones.cap) * unit,
                                 glyph_font.base * unit + (rows_of(s) - 1) * pitch, &none) + 0.5);
}

static void draw_notice(const char *s, u32 alpha, u32 window)
{
    volatile u32 *w = (volatile u32 *)window;
    char row[0x128];
    char tag[2] = {0, 0};
    u32 n, x, y = block_y(w[1] - w[4] / 2, w[4], s, LANE_LINE_PITCH, w[1] - w[6] / 2);
    u8 pitch = FONT_CELL[2];
    FONT_CELL[2] = LANE_LINE_PITCH;
    while (*s) {
        n = 0;
        if (tag[0])
            row[n++] = '[', row[n++] = tag[0], row[n++] = tag[1];
        for (; *s && *s != '\n' && n + 4 < sizeof row; s++) {
            u8 c = *s;
            if (((c >= 0x81 && c <= 0x9f) || c >= 0xe0) && s[1])
                row[n++] = *s++;
            else if (c == '[' && s[1] && s[2])
                tag[0] = s[1], tag[1] = s[2], row[n++] = *s++, row[n++] = *s++;
            else if (c == ']')
                tag[0] = 0;
            row[n++] = *s;
        }
        row[n] = 0;
        x = (0x500 - measure(row)) >> 1;
#ifdef ENRT_TEST
        test_row(HOOK_DRAW_TEXT, NOTICE_DRAW, row, x, y, measure(row));
#endif
        inner++;
        GAME_DRAW(row, x, y, alpha, window);
        inner--;
        y += LANE_LINE_PITCH;
        if (*s == '\n')
            s++;
    }
    FONT_CELL[2] = pitch;
}

static u32 english_hook(u32 id, struct frame *f)
{
    switch (id) {
    case HOOK_DRAW_TEXT:
    case HOOK_MEASURE_TEXT: {
        u32 i, before, width = single_width(f->ret), align = f->ret == ARMY_TITLE_OUTLINE || f->ret == ARMY_TITLE;
        if (f->ret == 0x54E76F)
            width = MESSAGE_WIDTH > *(volatile short *)0xC2AF44 ?
                MESSAGE_WIDTH - *(volatile short *)0xC2AF44 : 0;
        else if (f->ret == 0x55194F)
            width = NOTICE_BOX_WIDTH > *(volatile short *)0xC2B08C ?
                NOTICE_BOX_WIDTH - *(volatile short *)0xC2B08C : 0;
        else if (f->ret == 0x54F8CF)
            width = f->arg[4] == 0xC2D090 ? window_width(1, 1) : 0;
        else if (f->ret == BANNER_TEXT_DRAW)
            width = banner_width;
        else if (f->ret == PROMPT_DRAW) {
            u32 total = *(volatile u32 *)0xC2F214;
            width = total > 0x83 ? total - 0x83 : 0;
            align = 2;
        }
        if (f->ret == WEAPON_READING_DRAW || f->ret == WEAPON_INFO_READING_DRAW)
            return 1;
        text_draws += id == HOOK_DRAW_TEXT;
        if (id == HOOK_DRAW_TEXT && WIDE_READ(f->ret))
            f->arg[0] = (u32)wide_text;
        f->arg[0] = before = text(f->arg[0], id, f);
        if (id == HOOK_DRAW_TEXT)
            row_columns(f);
        if (id == HOOK_DRAW_TEXT && f->ret == ARMY_NAME_DRAW && f->arg[0]) {
            army_line(f);
            width = army_width((const char *)f->arg[0]);
        } else if (id == HOOK_MEASURE_TEXT && f->ret == ARMY_NAME_ADVANCE && f->arg[0]) {
            f->eax = army_width((const char *)f->arg[0]);
            return 1;
        }
        for (i = 0; i < sizeof key_first / sizeof *key_first; i++)
            if (f->ret == key_first[i][0]) {
                inner++;
                GAME_MEASURE((const char *)f->arg[0], (u32 *)f->arg[1], (u32 *)f->arg[2]);
                inner--;
                f->eax = *(u32 *)f->arg[1] = (u32)-KEY_GAP;
                return 1;
            } else if (f->ret == key_first[i][1])
                f->arg[1] += KEY_TEXT;
        if (id == HOOK_MEASURE_TEXT && f->ret == WINDOW_MEASURE && f->arg[1]) {
            u32 slot = (f->esi - WINDOWS) / WINDOW_SIZE;
            u8 pitch = FONT_CELL[2];
            if (slot == 1 || slot == 2)
                FONT_CELL[2] = LANE_LINE_PITCH;
            inner++;
            GAME_MEASURE((const char *)f->arg[0], (u32 *)f->arg[1], (u32 *)f->arg[2]);
            inner--;
            FONT_CELL[2] = pitch;
            if ((slot == 1 || slot == 2) && *(u32 *)f->arg[1] > window_width(slot, 1))
                *(u32 *)f->arg[1] = window_width(slot, 1);
            f->eax = *(u32 *)f->arg[1];
            return 1;
        }
        if (f->ret == SCENARIO_TEXT_DRAW)
            return fit_lines(f, SCENARIO_TEXT_WIDTH, SCENARIO_TEXT_LINES, SCENARIO_TEXT_CELL, SCENARIO_TEXT_PITCH);
        if (f->ret == DREAM_SUMMARY_DRAW) {
            f->arg[2] = DREAM_SUMMARY_Y;
            return fit_lines(f, DREAM_SUMMARY_WIDTH, DREAM_SUMMARY_LINES, 0, DREAM_SUMMARY_PITCH);
        }
        for (i = 0; i < sizeof described / sizeof *described; i++)
            if (f->ret == described[i][0])
                return description(f, described[i][1], DESCRIBED_PITCH);
        for (i = 0; i < sizeof boxed / sizeof *boxed; i++)
            if (f->ret == boxed[i][0]) {
                width = boxed[i][1];
                f->arg[0] = (u32)(boxed[i][2] ? balanced_wrap : wrap)((const char *)f->arg[0], boxed[i][1], line_text,
                                                                      sizeof line_text);
            }
        for (i = 0; i < sizeof pages / sizeof *pages; i++)
            if (f->ret == pages[i][PAGE_SITE])
                return page(f, pages[i]);
        if (f->ret == HISTORY_DRAW) {
            width = HISTORY_WIDTH;
            f->arg[0] = (u32)wrap(history((const char *)f->arg[0]), HISTORY_WIDTH, line_text, sizeof line_text);
        }
        if (id == HOOK_DRAW_TEXT && !inner && !width && f->arg[0] == before && f->arg[0] && f->ret != PROMPT_DRAW)
            width = fit_box(f);
        if (id == HOOK_DRAW_TEXT && !inner && f->ret == NOTICE_DRAW && f->arg[0]) {
            draw_notice((const char *)f->arg[0], f->arg[3], f->arg[4]);
            return 1;
        }
#ifdef ENRT_TEST
        if (id == HOOK_DRAW_TEXT && f->arg[0])
            test_text(id, f, (const char *)f->arg[0], f->arg[1], f->arg[2], measure((const char *)f->arg[0]));
#endif
        if (id == HOOK_DRAW_TEXT && !inner && f->ret == 0x54F8CF && width && f->arg[0]) {
            u8 pitch = FONT_CELL[2];
            if (CUTIN && f->arg[4] == 0xC2D090)
                f->arg[2] = block_y(CUTIN_STRIP_Y, CUTIN_STRIP_ROWS, (const char *)f->arg[4] + 0x25, LANE_LINE_PITCH,
                                    f->arg[2]);
            FONT_CELL[2] = LANE_LINE_PITCH;
            draw_fit((const char *)f->arg[0], f->arg[1], f->arg[2], f->arg[3], f->arg[4], width, 0);
            FONT_CELL[2] = pitch;
            return 1;
        }
        if (id == HOOK_DRAW_TEXT && !inner && width && f->arg[0] && squish && text_fit_latin((const char *)f->arg[0])
            && measure((const char *)f->arg[0]) > width) {
            draw_fit((const char *)f->arg[0], f->arg[1], f->arg[2], f->arg[3], f->arg[4], width, align);
            return 1;
        }
        break;
    }
    case HOOK_CAPTION_CUE_READ: {
        static char cue[512];
        u32 s = f->ecx;
        u8 w = FONT_CELL[0], h = FONT_CELL[1];
        if (text_fit_latin((const char *)s)) {
            FONT_CELL[0] = FONT_CELL[1] = 28;
            f->ecx = (u32)balanced_wrap((const char *)s, CAPTION_WIDTH, cue, sizeof cue);
            caption_run_width = measure((const char *)f->ecx);
            FONT_CELL[0] = w, FONT_CELL[1] = h;
        } else
            caption_run_width = 0;
        break;
    }
    case HOOK_CAPTION_LINE:
        f->arg[0] = text(f->arg[0], id, f);
#ifdef ENRT_TEST
        if (f->arg[0])
            test_text(id, f, (const char *)f->arg[0], f->arg[1], f->arg[2], 0);
#endif
        if (!inner && f->arg[0] && squish && text_fit_latin((const char *)f->arg[0])
            && (caption_run_width ? caption_run_width : measure((const char *)f->arg[0])) > CAPTION_WIDTH) {
            draw_fit_at((text_draw)0x54BBB0, (const char *)f->arg[0], f->arg[1], f->arg[2],
                        f->arg[3], f->arg[4], CAPTION_WIDTH, 1, caption_run_width);
            return 1;
        }
        break;
    case HOOK_MESSAGE_BOX_TEXT:
        f->arg[0] = text(f->arg[0], id, f);
        if (f->arg[0])
            fit_message((const char *)f->arg[0], f->arg[1] ? 70 : 0);
#ifdef ENRT_TEST
        test_set(id, f, f->arg[1], (const char *)f->arg[0]);
#endif
        break;
    case HOOK_SCRIPT_LINE:
        f->arg[2] = voiced_line(f->arg[2], id, f);
        break;
    case HOOK_WRAP_TEXT:
        if (!inner && f->arg[0] != f->arg[1])
            f->arg[0] = (u32)wrap((const char *)text(f->arg[0], id, f), f->arg[2], wrapped, sizeof wrapped);
        break;
    case HOOK_SPRINTF:
        if (WIDE_WRITE(f->ret))
            f->arg[0] = (u32)wide_text;
        f->arg[1] = text(f->arg[1], id, f);
        if (f->arg[1] == NAME_FORMAT_TITLED || f->arg[1] == NAME_FORMAT_PLAIN) {

            u32 *name = f->arg + (f->arg[1] == NAME_FORMAT_TITLED ? 4 : 3);
            u32 a = part_index(name[0]), b = part_index(name[1]);
            if (a != (u32)-1 && b != (u32)-1) {
                name[0] = (u32)compose(printed_name, a, b);
                f->arg[1] = (u32)(f->arg[1] == NAME_FORMAT_TITLED ? "%s %s %s" : "%s %s");
            }
        }
        {
            static char ordered[4][512];
            static u32 next;
            if (f->arg[1] && format_order((const char *)f->arg[1], ordered[next & 3], sizeof ordered[0], f->arg + 2, 9))
                f->arg[1] = (u32)ordered[next++ & 3];
        }
        translate_args((const u8 *)f->arg[1], f->arg + 2, 9, f);
        break;
    case HOOK_WINDOW_TEXT:
        f->arg[1] = text(f->arg[1], id, f);
        if (f->arg[1] && !f->arg[2] && (f->arg[0] == 1 || f->arg[0] == 2)) {
            FONT_CELL[0] = FONT_CELL[1] = 24;
            f->arg[1] = (u32)(f->arg[0] == 2 || CUTIN ? balanced_wrap : wrap)((const char *)f->arg[1],
                                  window_width(f->arg[0], 0), window_text, sizeof window_text);
        }
#ifdef ENRT_TEST
        test_set(id, f, f->arg[0], (const char *)f->arg[1]);
#endif
        break;
    case HOOK_PROMPT_BAR_TEXT:
        f->eax = text(f->eax, id, f);
        break;
    case HOOK_PROMPT_BAR_WIDTH:
        f->edx = width24(PROMPT_TEXT) + 0x83;
        break;
    case HOOK_COMPOSE_OFFICER_NAME:
        f->eax = (u32)compose(WIDE_WRITE(f->ret) ? wide_text : (char *)f->arg[0], f->arg[1], f->arg[2]);
        return 1;
    case HOOK_OFFICER_NAME_BY_CAST: {
        const u16 *record;
        if (!WIDE_WRITE(f->ret))
            break;
        record = (const u16 *)(CAST_RECORDS + 36 * CAST_SLOT(f->arg[1]));
        f->eax = (u32)compose(wide_text, record[0], record[1]);
        return 1;
    }
    case HOOK_NAME_PLATE_GLYPHS: {
        char name[96];
        u32 *quad = (u32 *)f->arg[5], i;
        for (i = 0; i < 8; i++, quad += 20)
            quad[12] = quad[13] = quad[16] = quad[17] = 0;
        compose(name, f->arg[0], f->arg[1]);
        f->eax = (width24(name) + 23) / 24;
        if ((f->ret == DIALOG_PLATE_1 || f->ret == DIALOG_PLATE_2) && plate_count < 2) {
            struct plate *p = &plates[plate_count++];
            for (i = 0; (p->name[i] = name[i]); i++)
                ;
            p->x = f->arg[2], p->y = f->arg[3], p->layer = f->arg[4];
            p->mode = FONT_MODE, p->colour = FONT_COLOUR, p->alpha = FONT_ALPHA;
        } else
            draw(name, f->arg[2], f->arg[3], f->arg[4]);
        return 1;
    }
    case HOOK_DIALOG_PLATES_QUEUED: {
        u32 mode = FONT_MODE, colour = FONT_COLOUR, i;
        u8 w = FONT_CELL[0], h = FONT_CELL[1], alpha = FONT_ALPHA;
        for (i = 0; i < plate_count; i++) {
            FONT_CELL[0] = FONT_CELL[1] = 24;
            FONT_MODE = plates[i].mode, FONT_COLOUR = plates[i].colour, FONT_ALPHA = plates[i].alpha;
            draw(plates[i].name, plates[i].x, plates[i].y, plates[i].layer);
        }
        plate_count = 0;
        FONT_CELL[0] = w, FONT_CELL[1] = h, FONT_MODE = mode, FONT_COLOUR = colour, FONT_ALPHA = alpha;
        break;
    }
    case HOOK_COMPOSE_READING:
        *(char *)f->arg[0] = 0;
        f->eax = f->arg[0];
        return 1;
    case HOOK_MESSAGE_BOX_WRAP:
    case HOOK_NOTICE_BOX_WRAP:
        f->arg[0] = (u32)wrap((const char *)text(f->arg[0], id, f),
                              id == HOOK_NOTICE_BOX_WRAP ? NOTICE_BOX_WIDTH : MESSAGE_WIDTH,
                              message_text, sizeof message_text);
        break;
    case HOOK_DRAW_OFFICER_NAME: {
        char name[96];
        int x = (int)f->arg[2], cells = (int)name_cells(f->arg[0], f->arg[1]);
        compose(name, f->arg[0], f->arg[1]);
        u32 y = f->arg[3];
        if (f->ret == BANNER_NAME_DRAW) {
            /* 0x54FB10 passes its strip's top + 14 to the name draw. */
            y = block_y(y - 14, 56, name, 0, y);
            if (*(volatile u8 *)0xC2AF70 == 5)
                x += 0x93 - 0x85;
        }
        u8 cell_w = FONT_CELL[0], cell_h = FONT_CELL[1];
        if (f->ret == STILL_Z_PLATE) {
            int glyphs = (int)(NAME_GLYPHS(f->arg[0]) + NAME_GLYPHS(f->arg[1])) * 28;
            x += (f->arg[0] == f->arg[1] ? glyphs / 2 : glyphs) / 2 - (int)measure(name) / 2;
        }
        if (f->ret == STILL_PLATE)
            x += (cells * 24 - (int)measure(name)) / 2;
        draw_fit(name, x, y, f->arg[4], 0,
                 f->ret == STILL_PLATE ? 0 : f->ret == STILL_Z_PLATE ? STILL_Z_LANE
                 : f->ret == BANNER_NAME_DRAW ? banner_width : single_width(f->ret),
                 f->ret == STILL_PLATE || f->ret == STILL_Z_PLATE);
        FONT_CELL[0] = cell_w, FONT_CELL[1] = cell_h;
        f->eax = (width24(name) + 23) / 24;
#ifdef ENRT_LOG
        log_line(id, f, (const u8 *)name, fnv((const u8 *)name));
#endif
        return 1;
    }
    case HOOK_OVERHEAD_NAME: {


        char name[96];
        const union { u32 u; float f; } *at = (const void *)f->eax, *cell = (const void *)&f->arg[4];
        u32 *quad = (u32 *)f->ecx, i, colour = FONT_COLOUR, depth = TEXT_DEPTH;
        u8 w = FONT_CELL[0], h = FONT_CELL[1], alpha = FONT_ALPHA, size;
        int centre;
        for (i = 0; i < 16; i++, quad += 20)
            quad[12] = quad[13] = quad[16] = quad[17] = 0;
        centre = (int)((at[0].f + name_cells(f->arg[0], f->arg[1]) * (SCREEN_W * 24 / 1280) / 2.0f) * 1280 / SCREEN_W);
        size = (u8)(int)(cell[1].f * 720 / SCREEN_H);
        FONT_CELL[0] = FONT_CELL[1] = size, FONT_COLOUR = f->arg[2], FONT_ALPHA = (u8)f->arg[3];
        TEXT_DEPTH = 0xFFFE - (int)at[2].f;
        compose(name, f->arg[0], f->arg[1]);
        draw(name, centre - (int)measure(name) / 2, (int)(at[1].f * 720 / SCREEN_H), 0);
        FONT_CELL[0] = w, FONT_CELL[1] = h, FONT_COLOUR = colour, FONT_ALPHA = alpha, TEXT_DEPTH = depth;
        return 1;
    }
    case HOOK_BANNER_X_REST_913:
    case HOOK_BANNER_X_REST_986:
    case HOOK_BANNER_X_REST_1077: {
        static const int stock[] = {367, 294, 203}, inset[] = {224, 147, 157};
        u32 type = *(volatile u8 *)0xC2AF70, s = id - HOOK_BANNER_X_REST_913, room = 126;
        const char *label = *(const char *const *)(0x6FB7C0 + 4 * *(volatile u8 *)0xC2AF73);
        if (type == 1 || type == 2 || type == 5) {
            char name[96];
            room = width24(compose(name, *(volatile u16 *)0xC2AF6C, *(volatile u16 *)0xC2AF6E));
            if (room > 300)
                room = 300;
        } else if (s == 1 && label) {
            u8 w = FONT_CELL[0], h = FONT_CELL[1];
            FONT_CELL[0] = BANNER_TEXT_CELL, FONT_CELL[1] = 24;
            room = measure(enrt_translate(label));
            FONT_CELL[0] = w, FONT_CELL[1] = h;
        }
        banner_width = room;
        f->esi = (u32)(1280 - (int)(room + inset[s])
                       + ((int)f->esi - (1280 - stock[s])) * (int)(room + inset[s]) / stock[s]);
        break;
    }
    case HOOK_SKILL_TAG:
        skill_tag(f->arg[0], f->arg[1], f->arg[2], f->arg[3], f->arg[4]);
        return 1;
    case HOOK_PLAIN_BOX:
    case HOOK_FRAMED_BOX:
        box_drawn(id, f);
#ifdef ENRT_TEST
        test_quad(id, f, 0);
#endif
        break;
    case HOOK_NAME_GLYPH_COUNT:
        f->eax = name_cells(f->arg[0], f->arg[1]);
        return 1;
    case HOOK_MESSAGE_TABLE_ENTRY:
        f->eax = text(MESSAGE(f->arg[0]), id, f);
        return 1;
    case HOOK_GLYPH_COUNT:
        if (page_kind(f->ret, id) != PAGE_NONE || f->ret == BRIEFING_COUNT || f->ret == NARRATION_Z_COUNT)
            f->arg[0] = (u32)flat((const char *)text(f->arg[0], id, f));
        break;
    case HOOK_BATTLE_LABEL:
    case HOOK_BATTLE_LABEL_ALTERNATE: {
        u32 width = hires_width(4080, f->arg[0] + 6);
        if (f->arg[6] < width) {


            if (f->arg[0] == 1 && f->arg[1] < 300)
                f->arg[1] -= width - f->arg[6];
            f->arg[6] = width;
        }
        break;
    }
#ifdef ENRT_LOG
    case HOOK_ARCHIVE_READ:
        log_line(id, f, (const u8 *)f->ecx + 0x18, f->arg[1]);
        break;
#endif
    }
    return 0;
}


#define OPTION_W 310
#define LABEL_LEFT (-54)
#define BAND_VSYNC 5
#define BAND_ENGLISH 6
#define BAND_DISPLAY 8
#define DISPLAY_MODE_FIRST (STOCK_VALUE_W / 2)
#define DISPLAY_MODE_PITCH 195
#define VALUE_NEXT_LANGUAGE 563
#define FOV_CENTRE (VALUE_CENTRE + 70)
#define STOCK_VALUE_X 347
#define STOCK_VALUE_W 140
static const u32 cursor_tint = 0x80808080, idle_tint = 0x80404040;
static const u32 untinted = 0x80808080;

static void sheet_text(u32 row_plus_1, u32 band, u32 w, int x, u32 y, u32 tint)
{
    struct hires *r = hires_row + row_plus_1 - 1;
    unsigned long long handle;
    u32 *quad, scale = r->scale & HIRES_SCALE_MASK;
    if (!hires_ensure_sheet(r, 0))
        return;
    handle = hires_sheet[r->sheet].handle;
    hires_native = 1;
    quad = GAME_QUAD(
        (u32)handle, (u32)(handle >> 32), x, y, 0, w, OPTION_BAND, r->origin & 0xFFFF,
        (r->origin >> 16) + band * OPTION_BAND * scale, w * scale, OPTION_BAND * scale, 0x80, 1);
    hires_native = 0;
    quad[8] = tint, quad[9] = 0x3f800000;
    ((void (*)(u32 *, u32))0x5DCA30)(quad, 0);
    ((void (*)(u32))0x5DD700)(0);
}

static void option_text(u32 band, int x, u32 y, u32 tint)
{
    sheet_text(option_row_plus_1, band, OPTION_W, x, y, tint);
}

static void option_row(u32 row, u32 x, u32 y)
{
    u32 label, chosen = 0;
    if ((int)x < 0)
        return;
    if (row < rows)
        label = row, chosen = row ? voice_saved : text_saved;
    else if (row == rows)
        label = 2;
    else if (row == rows + 1)
        label = 3;
    else if (row == rows + 2)
        label = BAND_VSYNC, chosen = !vsync;
#ifdef ENRT_MOVING_FIX
    else
        label = 4, chosen = !moving_fix;
#else
    else
        return;
#endif
    option_text(label, x + LABEL_LEFT, y, SETTINGS_CURSOR == STOCK_ROWS + row ? cursor_tint : idle_tint);
    if (row == rows)
        return fov_value(x + FOV_CENTRE, y);
    if (row == rows + 1)
        return fps_value(x + FOV_CENTRE, y);
    if (row >= rows + 2) {
        if (value_row_plus_1[0] && value_row_plus_1[1]) {
            sheet_text(value_row_plus_1[chosen == 1], 1, STOCK_VALUE_W, x + STOCK_VALUE_X, y, untinted);
            sheet_text(value_row_plus_1[chosen == 0], 0, STOCK_VALUE_W, x + STOCK_VALUE_X + STOCK_VALUE_W, y, untinted);
        }
        return;
    }
    option_text(BAND_ENGLISH, x + VALUE_CENTRE - OPTION_W / 2, y, chosen == 0 ? OPTION_VALUE_LIT : OPTION_VALUE_DIM);
    option_text(BAND_ENGLISH + 1, x + VALUE_NEXT_LANGUAGE - OPTION_W / 2, y, chosen == 1 ? OPTION_VALUE_LIT : OPTION_VALUE_DIM);
}

static int display_hook(u32 id, struct frame *f, u32 *replace);

/** What the next movie027 plays instead, 0 for the stock movie; movie_path clears it. */
static const WCHAR *story_credits_file;

static int is_wo1_final_stage(u32 stage)
{
    return stage >= 0x80 && stage <= 0x83;
}

/** Whether the story that ends at stage plays WO2's credits: the four other armies' do. Orochi's, which ends at stage
    39, keeps stock's. */
static int ends_with_wo2_credits(u32 stage)
{
    return stage == 7 || stage == 15 || stage == 23 || stage == 31;
}

static void story_credits_select(u32 stage, u32 play)
{
    story_credits_file = english && play && ends_with_wo2_credits(stage) ? L"movie027_wo2.wmv" : 0;
}

/* Stock plays no credits here: this path (0x55CE60) leaves clear the flag that 0x55CE9C tests. */
static void story_wo1_credits(u32 stage)
{
    WCHAR name[MAX_PATH];
    if (!english || !is_wo1_final_stage(stage))
        return;
    if (lstrlenW(root) + sizeof "movie\\text\\movie027_wo1.wmv" >= MAX_PATH)
        return;
    lstrcatW(path(name, L"movie\\text\\"), L"movie027_wo1.wmv");
    if (GetFileAttributesW(name) == INVALID_FILE_ATTRIBUTES)
        return;
    ((void (*)(void))0x514150)();
    story_credits_file = L"movie027_wo1.wmv";
    ((void (*)(u32))0x514520)(0x1b);
    story_credits_file = 0;
    ((void (*)(void))0x5D9920)();
    ((void (*)(void))0x5D9920)();
}

/** Points movie, the path the game just made ("./movie/NAME.wmv"), at the English file when one is installed and its
    language is on. */
static void movie_path(WCHAR *movie)
{
    static const WCHAR stock[] = L"./movie/", *const dirs[2] = {L"voice", L"text"};
    const WCHAR *override = story_credits_file;
    WCHAR name[MAX_PATH], file[40];
    char line[MAX_PATH];
    u32 i, n, d;
    story_credits_file = 0;
    for (i = 0; i < sizeof stock / sizeof *stock - 1; i++)
        if (movie[i] != stock[i])
            return;
    for (n = 0; (file[n] = movie[i + n]); n++)
        if (n + 1 >= sizeof file / sizeof *file || file[n] == '/' || file[n] == '\\')
            return;
    if (n > 6 && !lstrcmpiW(file + n - 6, L"_s.wmv"))
        lstrcpyW(file + n - 6, L".wmv"), n -= 2;
    if (override && !lstrcmpiW(file, L"movie027.wmv")) {
        lstrcpyW(file, override);
        n = lstrlenW(file);
    } else {
        override = 0;
    }
    if (lstrlenW(root) + sizeof "movie\\voice\\" + n >= MAX_PATH)
        return;
    for (d = 0; d < 2; d++) {
        if (d ? !english : (override || voice_saved))
            continue;
        lstrcatW(lstrcatW(lstrcatW(path(name, L"movie\\"), dirs[d]), L"\\"), file);
        if (GetFileAttributesW(name) == INVALID_FILE_ATTRIBUTES)
            continue;
        lstrcpyW(movie + 2, L"wozmod/movie/");
        lstrcatW(lstrcatW(lstrcatW(movie, dirs[d]), L"/"), file);
        break;
    }
    if (n >= 12 && file[5] >= '0' && file[5] <= '9' && file[6] >= '0' && file[6] <= '9' &&
        file[7] >= '0' && file[7] <= '9')
        EVENT(MOVIE, 100 * (file[5] - '0') + 10 * (file[6] - '0') + file[7] - '0', d);
    for (i = 0; i + 1 < sizeof line && movie[i]; i++)
        line[i] = movie[i] < 0x80 ? (char)movie[i] : '?';
    line[i] = 0;
    note_text(line);
}

#define STAGE_LINE_MUSIC 0x4F4FF4
#define STAGE_LINE_EFFECTS 0x4F5015
#define FADE_BGM_LEVEL ((void (*)(u32))0x514200)
#define SET_SE_LEVEL ((void (*)(u32))0x513070)
#define BGM_OPTION (*(volatile u8 *)0x80151B)
#define SE_OPTION (*(volatile u8 *)0x80151C)
#define STAGE_WINDOW (*(volatile u32 *)0x9C9308)
#define BATTLE_RESULT (*(volatile u32 *)0x801AB8)
/** Set by the battle pass 0x4B0480 when more than one tick is due, and on the last of its ticks, the one drawn. */
#define FRAME_RUNS_EXTRA_TICKS (*(volatile u8 *)0x7AB0C8)
#define FRAME_ON_DRAWN_TICK (*(volatile u8 *)0x7AB0C9)
static struct stage_duck stage_duck;

#define CHARACTER_LEVEL (*(u8 *)0x801526)
#define GRAPHICS_QUALITY (*(u8 *)0x801528)
#define FOG_LEVEL (*(u8 *)0x801527)
static int all_characters, long_distance;
#ifdef ENRT_TEST
/** Live test-session display query and update. Bits 0-15 carry fps (0 unchanged, 1 monitor, or a rate from fps_rates);
    bits 17/16 carry all_characters (present/value); bits 19/18 carry long_distance (present/value); bits 21/20 carry
    fast_menu (present/value). Stage-load flags cannot change while a battle is loaded because terrain windows are sized
    at stage load (0x517E60). */
static enum test_result test_display(u32 arg, u32 *out)
{
    u32 rate = arg & 0xFFFF, next_fps = fps_choice, i;
    int next_all = arg & 0x20000 ? (int)(arg >> 16 & 1) : all_characters;
    int next_far = arg & 0x80000 ? (int)(arg >> 18 & 1) : long_distance;
    int next_fast = arg & 0x200000 ? (int)(arg >> 20 & 1) : test_fast_menu;
    if (STAGE_DATA && (next_all != all_characters || next_far != long_distance))
        return TEST_RESULT_IN_BATTLE;
    if (rate) {
        u32 want = rate == 1 ? 0 : rate;
        for (i = 0; i < FPS_CHOICES && fps_rates[i] != want; i++)
            ;
        if (i == FPS_CHOICES)
            return TEST_RESULT_BAD_VALUE;
        next_fps = i;
    }
    fps_choice = next_fps;
    all_characters = next_all;
    long_distance = next_far;
    test_fast_menu = next_fast;
    monitor_hz = monitor_refresh();
    *out = (fps_rates[fps_choice] & 0xFFFF) | ((u32)all_characters << 16) | ((u32)long_distance << 17)
           | ((u32)test_fast_menu << 18);
    return TEST_RESULT_OK;
}
#endif

/** Writes the stage's limits block (VISIBILITY_LIMITS) in the layout draw_distance.py's code edits read. Call it at
    each stage load, before the terrain windows are allocated. */
static void distance_limits(int extended)
{
    struct limits {
        float troop, step_squared, far_squared;
        u32 blocks;
        double shift;
        float view;
        u32 battle, wide;
    };
    static const struct limits levels[] = {
        {9000, 1000000, 400000000, 5, 2.5, 15000, 28, 31},
        {27000, 9000000, 3600000000.0f, 15, 7.5, 45000, 84, 93},
    };
    _Static_assert(__builtin_offsetof(struct limits, wide) == 32, "terrain window offset");
    clear_outfits();
    forget_kept();
    push_ai_eee = 0xff;
    distant_enabled = extended && full_plus_row_plus_1 &&
                      crowd_selected(GRAPHICS_QUALITY, CHARACTER_LEVEL, all_characters, *(u32 *)0x801AA8);
    ground_stage(extended);
    *(struct limits *)VISIBILITY_LIMITS = levels[extended];
}

#include "battle_watch.h"

static int full_plus_step(int increase, u8 level, int *enabled, const WCHAR *key)
{
    enum crowd_step step = crowd_step(GRAPHICS_QUALITY, level, *enabled, increase, !english);
    int all = step == CROWD_ALL || step == CROWD_WRAP_IN;
    int same_byte = step == CROWD_FULL || step == CROWD_ALL;
    if (!full_plus_row_plus_1 || step == CROWD_STOCK)
        return 0;
    if (*enabled != all) {
        WCHAR name[MAX_PATH];
        *enabled = all;
        EVENT(SETTING_CHANGE, enabled == &all_characters ? SET_CHARACTERS : SET_DISTANCE, all);
        WritePrivateProfileStringW(L"display", key, all ? L"1" : NULL, path(name, L"settings.ini"));
        if (same_byte)
            ((void (*)(int, int, int, int, int))0x512EB0)(1, 0, 0x2CDC, 0x2CDC, 0x1000);
    }
    return same_byte;
}

static void full_plus_plate(u32 *a, u8 level, int enabled)
{
    int selected = crowd_selected(GRAPHICS_QUALITY, level, enabled, 0);
    int centre = (int)a[2] + (int)a[5] / 2 + 140 * (english ? 1 : 3);
    if (selected) {
        const u32 *dim = *(const u32 **)0xC2FC94 + 2 * 14;
        a[0] = dim[0], a[1] = dim[1];
    }
    u32 tint = selected ? OPTION_VALUE_LIT : OPTION_VALUE_DIM;
    sheet_text(full_plus_row_plus_1, BAND_FULL_PLUS, OPTION_W, centre - OPTION_W / 2, a[3], (tint & 0xFFFFFF) | (a[11] << 24));
}

/** One stock-size model slot: 130 and 103 are the counts 0x4B6A90 makes a general-purpose slot with. */
struct soldier_model {
    u8 slot[0x1B0], bones[130 * 16], pose[130 * 112], matrices[2][130 * 64 + 64], extra[104 * 36];
    u8 parts[4 * 6][0xB0];
};
/** One model per actor. The game uses an actor's until it clears the actor's +0xEA4, so free them only with the stage's
    model pools (0x4B6A90). */
static struct soldier_model *soldiers, *binding;
static u32 next_part;

static void bind_soldier(u8 *c, struct soldier_model *model)
{
    u8 *b = model->slot;
    memset(model, 0, sizeof *model);
    *(u8 **)(b + 0x160) = model->bones;
    *(u8 **)(b + 0x158) = model->pose;
    b[0x16C] = 130, b[0x16D] = 99, b[0x188] = 103;
    for (int k = 0; k < 2; k++) {
        *(u8 **)(b + 0x148 + 4 * k) = model->matrices[k];
        *(u8 **)(b + 0x140 + 4 * k) = model->matrices[k] + 16;
    }
    *(u8 **)(b + 0x184) = model->extra;
    for (int j = 0; j < 103; j++)
        *(float *)(model->extra + j * 36 + 28) = 1;
    ((void (*)(void *))0x4BD150)(b);
    ((void (*)(void *, u32, u32, u32))0x4BC100)(b, 0x706270, 0x7062A0, 0x7062D0);

    next_part = 0;
    binding = model;
    ((u32 (*)(u8 *, u32))0x46A9D0)(c, 1);
    binding = NULL;
    if (*(u8 **)(c + 0xEA4) == b && !(c[0x17EC] & 4))
        c[0xEED] = 128;
}

static void crowd_rank(const struct crowd_row *rows, u32 count, u32 *last_rank)
{
    if (!full_plus_row_plus_1 || !crowd_selected(GRAPHICS_QUALITY, CHARACTER_LEVEL, all_characters, *(u32 *)0x801AA8) ||
        !count || count > CROWD_ACTORS)
        return;
    if (!soldiers) {
        soldiers = VirtualAlloc(NULL, CROWD_ACTORS * sizeof *soldiers, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
        if (!soldiers)
            return;
    }
    *last_rank = count - 1;
    for (u32 j = 0; j < count; j++) {
        u32 i = rows[j].actor;
        if (i < 2 || i >= CROWD_ACTORS)
            continue;
        u8 *c = (u8 *)0x9DE420 + i * 0x2200;
        if (!*(u32 *)(c + 0xEA4) && crowd_infantry(c) && *(u32 *)(c + 0x18CC) && *(u32 *)(c + 0xE9C))
            bind_soldier(c, soldiers + i);
    }
}

static int always(u32 id, struct frame *f, u32 *replace)
{
    struct loose *e;
    const u32 *voice, *se;
    const u8 *lip = 0;
    u32 slot;
    *replace = 0;
    if (id >= HOOK_SIZE_INDEX && id <= HOOK_FRAME_FLUSH)
        return display_hook(id, f, replace);
    switch (id) {
    case HOOK_POSE_CLIP:
        if (f->ecx == (u32)GRIP_PLAYER(0) || f->ecx == (u32)GRIP_PLAYER(1)) {
            u32 player = f->ecx == (u32)GRIP_PLAYER(1);
            pending_pose[player] = (struct pose_sample){f->eax, *(const u32 *)(f->ecx + 0xea0),
                                                       !!*(const u32 *)(f->ecx + 0xe98), 1};
        }
        if ((f->eax == 173 || f->eax == 199 || f->eax == 216) && (slot = musou_pose((const u8 *)f->ecx, f->eax)))
            f->eax = slot, *replace = 1;
        return 1;
    case HOOK_BAR_OPACITY:
    case HOOK_CHARACTER_OPACITY:
    case HOOK_ATTACHMENT_OPACITY:
    case HOOK_BAR_SHELL:
    case HOOK_MODEL_SUBMIT:
    case HOOK_FORMATION_APPLIED:
    case HOOK_SPAWN_ANCHOR:
    case HOOK_IDLE_INITIALIZED:
    case HOOK_SQUAD_PUBLISHED:
    case HOOK_BATTLE_RESTORE:
    case HOOK_SQUAD_RELEASE:
    case HOOK_SQUAD_RESERVED:
    case HOOK_ARMY_MOVED:
    case HOOK_BATTLE_TICKED:
    case HOOK_ACTOR_WITHOUT_MODEL:
    case HOOK_MODELS_GIVEN:
    case HOOK_UNIT_LOCOMOTION:
    case HOOK_UNIT_RECYCLED:
        if (distant_enabled)
            *replace = distant_hook(id, f);
        return 1;
    case HOOK_SQUAD_RAISED:
        *replace = distant_enabled && !squad_would_stay((const struct squad_ranking *)(f->esp + 4), f->edi);
        return 1;
    case HOOK_MELEE_HIT_BIT:
        f->ecx = (f->ecx & ~255u) | hit_slot(f->ebp), *replace = 1;
        return 1;
    case HOOK_HIT_BLOCKED_BIT:
        f->esi = hit_slot(f->edi), *replace = 1;
        return 1;
    case HOOK_PROJECTILE_TEST_BIT:
        f->edi = hit_slot(f->ebx), *replace = 1;
        return 1;
    case HOOK_PROJECTILE_SET_BIT:
        f->ecx = (f->ecx & ~255u) | hit_slot(f->ebx), *replace = 1;
        return 1;
    case HOOK_GROUND_COMMANDS:
        *replace = ground_extended && ground_draw(f);
        if (*replace && distant_enabled && !(BATTLE_FLAGS & EVENT_SCENE_ON))
            formations(ground_device);
        return 1;
    case HOOK_FADED_CHARACTERS:
        if (distant_enabled && !(BATTLE_FLAGS & EVENT_SCENE_ON))
            draw_fallen(ground_device);
        return 1;
    case HOOK_GROUND_LAYER_BUILD:
        if (ground_extended && ground_layers(f))
            f->eax = f->arg[1], *replace = 1;
        return 1;
    case HOOK_GROUND_PASS:
        *replace = ground_extended && FRAME_RUNS_EXTRA_TICKS && !FRAME_ON_DRAWN_TICK;
        return 1;
    case HOOK_TERRAIN_WINDOWS:
        distance_limits(crowd_selected(GRAPHICS_QUALITY, FOG_LEVEL, long_distance, *(u32 *)0x801AA8));
        return 1;
    case HOOK_ACTORS_RANKED:
        crowd_rank((const struct crowd_row *)(f->esp + 0x30), f->esi, (u32 *)(f->esp + 0x14));
        return 1;
    case HOOK_STAGE_MODEL_POOLS:
        EVENT(STAGE_LOAD, SCRIPT_STAGE, *(const u32 *)0x801AA4);
        if (soldiers) {
            VirtualFree(soldiers, 0, MEM_RELEASE);
            soldiers = NULL;
        }
        return 1;
    case HOOK_MODEL_ALLOC:
        if (binding && f->ret == 0x46AA8C)
            f->eax = (u32)binding->slot, *replace = 1;
        return 1;
    case HOOK_WEAPON_MODEL_ALLOC:
        if (binding && next_part < sizeof binding->parts / sizeof *binding->parts &&
            (f->ret == 0x472515 || f->ret == 0x4725D5 || f->ret == 0x4726E9))
            f->eax = (u32)binding->parts[next_part++], *replace = 1;
        return 1;
    case HOOK_CHARACTERS_INPUT:
        if (f->ret == 0x56E15E || f->ret == 0x56E173)
            *replace = full_plus_step(f->arg[0], CHARACTER_LEVEL, &all_characters, L"all_characters");
        return 1;
    case HOOK_FOG_DISTANCE_INPUT:
        if (f->ret == 0x56E189 || f->ret == 0x56E197)
            *replace = full_plus_step(f->arg[0], FOG_LEVEL, &long_distance, L"long_distance");
        return 1;
    case HOOK_GROUND_RING_LOCK_1:
    case HOOK_GROUND_RING_LOCK_2:
    case HOOK_GROUND_RING_LOCK_3:
    case HOOK_GROUND_RING_LOCK_4:
    case HOOK_GROUND_RING_LOCK_5:
    case HOOK_GROUND_RING_LOCK_6:
        f->edx = (u32)ring_lock;
        return 1;
    case HOOK_GROUND_RING_UNLOCK_1:
    case HOOK_GROUND_RING_UNLOCK_2:
    case HOOK_GROUND_RING_UNLOCK_3:
    case HOOK_GROUND_RING_UNLOCK_4:
    case HOOK_GROUND_RING_UNLOCK_5:
    case HOOK_GROUND_RING_UNLOCK_6:
        f->edx = (u32)ring_unlock;
        return 1;
    case HOOK_EFFECT_VOLUME:
    case HOOK_STREAM_VOLUME:
    case HOOK_STREAM_FIRST_VOLUME:
    case HOOK_MOVIE_OPEN_VOLUME:
    case HOOK_MOVIE_LEVEL_VOLUME: {
        u32 *volume = (u32 *)f + headroom_word[id - HEADROOM_FIRST];
        long raise = id == HOOK_STREAM_VOLUME || id == HOOK_STREAM_FIRST_VOLUME ? dialogue_raise(&dialogue, f->esi) : 0;
#ifdef ENRT_TEST
        if (id == HOOK_STREAM_VOLUME || id == HOOK_STREAM_FIRST_VOLUME)
            snd_volume(f, id, *volume, raise);
#endif
        *volume = (u32)headroom_trim((long)*volume, raise);
        return 1;
    }
    case HOOK_VOICE_BUFFER_TO_STREAM: {
        const u8 *channels = *(const u8 *const *)(*(const u8 *const *)(f->edi + 4) + 0xC);
        dialogue_start(&dialogue, *(const u32 *)(channels + KSL_CHANNELS_ARRAY), *(const u32 *)(channels + KSL_CHANNELS_COUNT),
                       f->ebx);
#ifdef ENRT_TEST
        snd_volume(f, id, f->ebx, dialogue.playing[f->ebx & 1]);
#endif
        return 1;
    }
    case HOOK_SET_BGM_VOLUME:
    case HOOK_FADE_BGM_LEVEL:
    case HOOK_SET_SE_LEVEL:
    case HOOK_SET_VOICE_LEVEL:
    case HOOK_INIT_SE_CHANNELS:
    case HOOK_UNMUTE_SE_CHANNELS:
        f->edx = volume_scaled(f->edx, *(const u8 *)volume_option[id - VOLUME_FIRST]);
        if (id == HOOK_FADE_BGM_LEVEL && f->ret == STAGE_LINE_MUSIC)
            f->edx = stage_duck_gain(&stage_duck, f->edx, STAGE_DUCK_MUSIC);
        else if (id == HOOK_SET_SE_LEVEL && f->ret == STAGE_LINE_EFFECTS)
            f->edx = stage_duck_gain(&stage_duck, f->edx, STAGE_DUCK_EFFECTS);
        return 1;
    case HOOK_STAGE_LINE_LOADED:
        EVENT(SCRIPT_EVENT, SCRIPT_STAGE, spoken_line, tr.ticks);
        stage_duck_line(&stage_duck, f->edi && VOICE_SIZE(VOICE_MANAGER, 0));
        return 1;
    case HOOK_STAGE_WINDOW_RELEASED:
        stage_duck_release(&stage_duck, STAGE_WINDOW != 2);
        return 1;
    case HOOK_STAGE_WINDOW_COMMANDS_DONE:
        if (stage_duck_tick_end(&stage_duck))
            FADE_BGM_LEVEL(BGM_OPTION), SET_SE_LEVEL(SE_OPTION);
        return 1;
    case HOOK_STAGE_WINDOW_CLOSES:
        stage_duck_close(&stage_duck);
        return 1;
    case HOOK_STAGE_SCRIPT_TICK_DECIDED:
        if ((BATTLE_RESULT == 1 || BATTLE_RESULT == 2) && stage_duck_decided(&stage_duck))
            FADE_BGM_LEVEL(BGM_OPTION), SET_SE_LEVEL(SE_OPTION);
        return 1;
    case HOOK_EFFECT_BATCH_LOCK:
        /* 0x639321 resets the batch's write position to 0 before this Lock, so no earlier contents are needed. */
        f->arg[3] = RU_DISCARD;
        return 1;
    case HOOK_SAVE_LOADED:
        if (display_mode != MODE_FROM_SAVE)
            WINDOWED_BYTE = display_mode != FULLSCREEN;
        if (RESOLUTION_RAISED != 'E') {
            RESOLUTION_RAISED = 'E';
            if (RESOLUTION < MODE_1080P)
                RESOLUTION = MODE_1080P;
        }
        return 1;
    case HOOK_GLYPH_TWO_CORNERS:
        if (hires_plate && ((u32 *)f->arg[0])[6] == hires_overlay_handle) {
            u32 *plate = take_hires_plate(), *overlay = (u32 *)f->arg[0];
            plate[8] = overlay[8], plate[9] = overlay[9];
            ((void (*)(u32 *, u32))0x5DCA30)(plate, f->arg[1]);
        }
        __attribute__((fallthrough));
    case HOOK_GLYPH_FOUR_CORNERS:
        glyph_fit(id, f);
        glyph_draw(id, f);
        return 1;
    case HOOK_MESSAGE_PUMP:
        if (!pump_thread)
            pump_thread = GetCurrentThreadId();
#ifdef ENRT_BOOTLOG
        boot_beat();
#endif
        reload();
        keys_read();
        prompts_show(pad_last && !rebinding ? pad_last_family : 0);
        rebinding = 0;
        box_now ^= 1, box_count[box_now] = 0;
        tr_pump();
        battle_pass();
        incident_pass();
#ifdef ENRT_TEST
        enrt_test.reloads = reloads;
        test_frame();
#endif
        return 1;
    case HOOK_SETTINGS_ROW_DRAWN: {
        static u32 last_row = ~0u;
        if (last_row != SETTINGS_CURSOR) {
            last_row = SETTINGS_CURSOR;
            EVENT(CURSOR, SCENE, last_row);
        }
    }
        if (option_row_plus_1 && f->ebp - STOCK_ROWS <= rows + 2 + MOVING_ROWS)
            option_row(f->ebp - STOCK_ROWS, f->edi, f->ebx);
        else if (f->ebp - STOCK_ROWS < rows)
            language_row(f->ebp - STOCK_ROWS, f->edi, f->ebx);
        else if (f->ebp - STOCK_ROWS == rows)
            fov_row(f->edi, f->ebx, SETTINGS_CURSOR == STOCK_ROWS + rows);
        else if (f->ebp - STOCK_ROWS - 1 == rows)
            fps_row(f->edi, f->ebx, SETTINGS_CURSOR == STOCK_ROWS + 1 + rows);
        else if (f->ebp - STOCK_ROWS - 2 == rows)
            choice_row(vsync_label[!english], switch_value, vsync, f->edi, f->ebx,
                       SETTINGS_CURSOR == STOCK_ROWS + 2 + rows);
#ifdef ENRT_MOVING_FIX
        else if (f->ebp - STOCK_ROWS - 3 == rows)
            choice_row(moving_fix_label[!english], switch_value, moving_fix, f->edi, f->ebx,
                       SETTINGS_CURSOR == STOCK_ROWS + 3 + rows);
#endif
        else
            return 1;
        if (f->ebp - STOCK_ROWS - LAST_ROW == rows && (int)f->edi >= 0 && text_saved != (u32)!english)
            shadowed(restart_note[!english], f->edi + VALUE_CENTRE - VALUE_STEP / 2, f->ebx + 42, NOTE_CELL,
                     &dim_colour);
        f->edi = (u32)-1000;
        return 1;
    case HOOK_SETTINGS_INPUT_READ:
        if (*(const u32 *)(f->ebp + 0x1C) - STOCK_ROWS == rows && !INPUT_BLOCKED)
            fov_input(f->eax);
        else if (*(const u32 *)(f->ebp + 0x1C) - STOCK_ROWS - 1 == rows && !INPUT_BLOCKED)
            fps_input(f->eax);
        else if (*(const u32 *)(f->ebp + 0x1C) - STOCK_ROWS - 2 == rows && !INPUT_BLOCKED)
            vsync_input(f->eax);
#ifdef ENRT_MOVING_FIX
        else if (*(const u32 *)(f->ebp + 0x1C) - STOCK_ROWS - 3 == rows && !INPUT_BLOCKED)
            moving_fix_input(f->eax);
#endif
        else if (*(const u32 *)(f->ebp + 0x1C) < STOCK_ROWS && !INPUT_BLOCKED)
            switch_input(*(const u32 *)(f->ebp + 0x1C), &f->eax);
        else
            language_input(*(const u32 *)(f->ebp + 0x1C) - STOCK_ROWS, f->eax);
        return 1;
    case HOOK_BATTLE_FOV_STORED:
    case HOOK_BATTLE_FOV_40_STORED:
        if (fov != FOV_MIN)
            CAMERA_FOV(f->ebp) *= fov / 100.0f;
        return 1;
#ifdef ENRT_MOVING_FIX
    case HOOK_FOLLOW_CAMERA_FACING:
        camera_follow(f);
        return 1;
#endif
    case HOOK_BEFORE_PADS_READ:
        if (!f->esi)
            pads_pump();
        return 1;
    case HOOK_PAD_DEVICE:
        pad_read(*(u32 *)(f->ebp + 8), (struct controller *)f->edi, (const u8 *)f->esi);
        return 1;
    case HOOK_PAD_AUTO_SET:
        if (f->ebx < 8 && pad_present(f->ebx) && PAD_DEVICE(f->ebx)->family == PAD_PLAYSTATION
            && (f->esi == 0x140C48C || f->esi == 0x140C49C))
            playstation_defaults(*(u8 **)f->esi);
        return 1;
    case HOOK_PAD_ENUMERATED:
        f->eax = 0;
        *replace = 1;
        return 1;
    case HOOK_INPUT_MAP_LOAD:
        if (!pads_ready) {
            pads_ready = pads_start();
            if (pads_ready)
                pads_scan();
            else
                incident_warning(WARNING_PAD_LIBRARY), note_value("pad: SDL3 unavailable", GetLastError());
        }
        maps_loaded |= 1u << f->arg[0];
        return 1;
    case HOOK_INPUT_MAPS_REBUILT: {
        u32 player = f->ecx - 0x140C48C;
        if (player <= 16 && !(player & 15))
            pads_parked[player >> 4].mask = 0, pads_parked[player >> 4].pad = 0;
        return 1;
    }
    case HOOK_INPUT_MAP_WRITE:
        if (f->arg[0] == 0)
            PARK_LEAVES_FILE();
        return 1;
    case HOOK_INPUT_MAPS_SAVED:
        PARK_RETURNS_TO_MEMORY();
        return 1;
    case HOOK_INPUT_MAP_LOADED: {
        u32 player = f->ebx - 0x140C48C;
        u8 *map;
        if (player > 16 || player & 15)
            return 1;
        player >>= 4;
        map = PLAYER_MAP(player);
        /* The Controller page stores pad 10 for a player whose map has no binding on their pad (0x570A34), so a cleared
           map is put back before it opens. */
        if (map && PLAYER_JOY[player] < 8 && pad_map_relink(map, PLAYER_JOY[player]))
            note_value("pad: saved bindings put back on the pad for player", player + 1);
        return 1;
    }
    case HOOK_WINDOW_PROCEDURE: {
        u32 message = f->arg[1];
        HWND window = (HWND)f->arg[0];
        if (message == WM_CLOSE || message == WM_DESTROY || message == WM_QUERYENDSESSION || message == WM_ENDSESSION
            || (message == WM_SYSCOMMAND && (f->arg[2] & 0xFFF0) == SC_CLOSE)) {
            note_value("window: message << 16 | 0x80 | flags", message << 16 | 0x80 | (GetAsyncKeyState(VK_MENU) < 0)
                 | (GetAsyncKeyState(VK_F4) < 0) << 1 | (GetForegroundWindow() == window) << 2 | !!IsIconic(window) << 3);
            note_value("window: wParam", f->arg[2]), note_value("window: lParam", f->arg[3]);
        }
        return 1;
    }
    case HOOK_KEY_CONFIG_CHOSEN: {
        u32 player = *(const u32 *)(CONTROLLER_PAGE + 0x138);
        if (PLAYER_JOY[player] >= 8 && PAD_AUTO(player))
            note_value("pad: auto-set for player", player + 1);
        f->eax = 0, *replace = 1;
        return 1;
    }
    case HOOK_PROMPTS_MADE:
        prompts_load();
        hires_load();
        glyphs_load();
        return 1;
    case HOOK_MENU_WORD_PRESSED:
    case HOOK_MENU_WORD_REPEATING:
        f->eax = menu_word(f->arg[0], id == HOOK_MENU_WORD_REPEATING, f->ret), *replace = 1;
        return 1;
    case HOOK_KEY_CONFIG_WAITING:
        rebinding = 1;
        prompts_show(0);
        return 1;
    case HOOK_BINDING_NAME:
        *replace = pad_label((const struct pad_binding *)f->arg[0], (char **)f->arg[1]);
        return 1;
    case HOOK_MOVE_LIST_KEY:
        *replace = move_key(f);
        return 1;
    case HOOK_BATTLE_TICK:
    case HOOK_BATTLE_END_TICK:
    case HOOK_EVENT_TICK:
    case HOOK_MUSOU_VIEW_STEP:
    case HOOK_CUT_IN_STEP:
    case HOOK_EVENT_RETURN_STEP:
        tr_tick(&tr);
        if (tr.rate != 60)
            tr_press_tick(&tr_pressed);
#ifdef ENRT_TEST
        rates_window();
#endif
        if (id == HOOK_EVENT_TICK && VOICE_MANAGER) {
            u32 waits[2];
#ifdef ENRT_TEST
            lip_stall();
#endif
            lip_pass(&lip_clock, &lip_game, VOICE_MANAGER, (u32)EVENT_ARRAY(0x89AA04), voice_waiting(waits));
        }
#ifdef ENRT_TEST
        if (id == HOOK_EVENT_TICK && av_mode)
            av_tick();
#endif
        return 1;
    case HOOK_BATTLE_PASS_WITHOUT_TICK:
        if (!f->arg[1])
            tr_tick(&tr);
        if (!f->arg[1] && tr.rate != 60) {
            tr_press_tick(&tr_pressed);
            /* 0x4B2730 never pays its tick from the frame clock's debt. Above 60 Hz the true-rate edit
               at 0x5D999E carries that debt into the event scene, which would run the lead-in's time a second time. */
            ((void (__fastcall *)(void *))0x5E8710)((void *)0x7AB080);
        }
#ifdef ENRT_TEST
        if (!f->arg[1])
            rates_window();
#endif
        return 1;
    case HOOK_LOOSE_ENTRY_READ:
        *replace = read_loose(f);
        return 1;
    case HOOK_MOVIE_PATH_MADE:
        movie_path(*(WCHAR **)f->esp);
        return 1;
    case HOOK_STORY_CREDITS:
        story_credits_select(SCRIPT_STAGE, *(const u32 *)(f->esp + 0x24));
        return 1;
    case HOOK_STORY_WO1_CLEARED:
        story_wo1_credits(SCRIPT_STAGE);
        return 1;
    case HOOK_LOOSE_ENTRY_SIZE:
        if ((e = served(f->arg[0])))
            f->eax = e->size, *replace = 1;
        else if (f->arg[0] == SE_KEY && f->ret == 0x5D2AEA && se_bank != INVALID_HANDLE_VALUE)
            f->eax = ~0u, *replace = 1;

        return 1;
    case HOOK_STAGE_SPEAK:
        spoken_stage = SCRIPT_STAGE, spoken_line = *(const u16 *)(f->esi + 2);
        return 1;
    case HOOK_VOICE_OFFSET:
    case HOOK_VOICE_SIZE:
        /* 0x5D8160 asks for the offset (36), then the size (37), with the record of the buffer it loads in edi. */
        slot = voice_slot(slots, slots_size, spoken_stage, spoken_line, f->arg[1]);
        voice = english_voice(slot);
        if (id == HOOK_VOICE_OFFSET)
            EVENT(VOICE, spoken_stage, spoken_line, f->arg[1], !!voice, VOICES_JAPANESE);
        if (id == HOOK_VOICE_OFFSET)
            dialogue_load(&dialogue, VOICE_MANAGER, f->edi, voice ? clip_gain(gains, slot) : 0);
        if (voice)
            f->eax = id == HOOK_VOICE_OFFSET ? VOICE_TAG | voice[0] : voice[1], *replace = 1;
        else if (id == HOOK_VOICE_OFFSET && !VOICES_JAPANESE && voice_bank != INVALID_HANDLE_VALUE
                 && f->arg[1] < 0x10000
                 && !(japanese_noted[f->arg[1] >> 5] & 1u << (f->arg[1] & 31))) {
            char line[] = "voice stays Japanese: id 0000 stage 00 line";
            japanese_noted[f->arg[1] >> 5] |= 1u << (f->arg[1] & 31);
            put_hex(line + 25, f->arg[1], 4), put_hex(line + 36, VOICE_STAGE, 2);
            if (spoken_line == NO_LINE)
                line[38] = 0;
            note_line(line, spoken_line == NO_LINE ? 0 : &spoken_line);
        }
#ifdef ENRT_LOG
        if (id == HOOK_VOICE_OFFSET) {
            char line[] = "voice ja 0000 mode 0 stage 00 slot 0000";
            if (voice)
                line[6] = 'e', line[7] = 'n';
            put_hex(line + 9, f->arg[1], 4), line[19] = '0' + (VOICE_MODE & 1), put_hex(line + 27, VOICE_STAGE, 2);
            put_hex(line + 35, slot, 4);
            note_value(line, spoken_line);
        }
#endif
        if (id == HOOK_VOICE_SIZE)
            spoken_stage = spoken_line = NO_LINE;
        return 1;
    case HOOK_LIP_BLOCK_HANDED:
        /* Once the voice has started, the state's +0x5C names the next line (0x4A6BC0): take the line from edi. */
        if (f->ret == 0x49E65F && f->edi + 4 + *(const u16 *)(f->edi + 6) == f->arg[2]
            && (lip = english_lips(*(const u16 *)(f->edi + 4))))
            f->arg[2] = (u32)lip;
#ifdef ENRT_LOG
        if (f->ret == 0x49E65F) {
            char line[] = "lips ja 0000 index 000 frames";
            if (lip)
                line[5] = 'e', line[6] = 'n';
            put_hex(line + 8, VOICE_BASE + *(const u16 *)(f->edi + 4), 4);
            put_hex(line + 19, *(const u16 *)(f->edi + 4), 3);
            note_value(line, *(const u32 *)(f->arg[2] + 12));
        }
#endif
        {
            const u8 *vm = VOICE_MANAGER;
            u32 waits[2], voiced = vm && f->ret == 0x49E65F && *(const u8 *)f->arg[0] & 0x10;
            lip_hand(&lip_clock, &lip_game, vm, f->arg[1] & 0xFFFF, (u32)EVENT_ARRAY(0x89AA04),
                     voiced ? VOICE_BASE + *(const u16 *)(f->edi + 4) : LIP_NO_VOICE, voice_waiting(waits));
        }
        return 1;
    case HOOK_VOICE_PLAY:
        voice_fresh((u8 *)f->ecx, f->arg[0]);
        voice_keep(&kept_play, (u8 *)f->ecx, f->arg[0], f->arg + 1);
        return 1;
    case HOOK_VOICE_FRAME:
        if (voice_frame(&kept_play, (u8 *)f->ecx, &voice_stock)) {
#ifdef ENRT_LOG
            note_value("voice play made after its load, id:", kept_play.id);
#endif
            VOICE_PLAY((const u8 *)f->ecx, kept_play.slot, kept_play.arg[0], kept_play.arg[1], kept_play.arg[2]);
            kept_play.slot = VOICE_NONE;
        }
        return 1;
    case HOOK_VOICE_START:
        voice_start(&kept_play, f->arg[0], f->arg[1], VOICE_END, &voice_stock);
        f->eax = 1, *replace = 1;
        return 1;
    case HOOK_VOICE_STOP:
        voice_stop(&kept_play, VOICE_END, &voice_stock);
        return 1;
    case HOOK_SE_POLL: {
        u32 cut;
        f->eax = se_poll(&se_cut, (u8 *)f->ecx, STAGE_MAP, &se_routines, &cut), *replace = 1;
        if (cut < SE_SLOTS) {
            char line[] = "v101: sound stopped after 180 polls, slot 00";
            put_hex(line + sizeof line - 3, cut, 2);
            note_text(line);
        }
        return 1;
    }
    case HOOK_SE_HEADER_OFFSET:
    case HOOK_SE_HEADER_SIZE:
    case HOOK_SE_DATA_OFFSET:
    case HOOK_SE_DATA_SIZE: {
        int english_se = !VOICES_JAPANESE && se_english(f->arg[0]);
        if (id == HOOK_SE_DATA_OFFSET)
            se_held_note(&se_held, f->arg[0], english_se);
        if (english_se) {
            u32 column = id - HOOK_SE_HEADER_OFFSET, is_size = column & 1;
            se = se_table + 4 * f->arg[0], f->eax = se[column] | (is_size ? 0 : VOICE_TAG), *replace = 1;
        }
        return 1;
    }
    case HOOK_OFFICER_SE_BANKS_LOAD:
        if (se_bank != INVALID_HANDLE_VALUE && SE_MANAGER) {
            u32 n = se_reload_other_language(&se_held, SE_BANK_RECORDS, SE_HELD(SE_MANAGER), se_english,
                                             !VOICES_JAPANESE, se_load);
            if (n)
                note_value("SE banks loaded again in the voice language:", n);
        }
        return 1;
    case HOOK_PICKUP_PACKET:
        hires_hud_cell((u32 *)(f->arg[0] + 0x38), f->arg + 1, 1);
        return 1;
    case HOOK_DRAW_QUAD:
    case HOOK_DRAW_QUAD_SECOND_BUILDER:
#ifdef ENRT_LOG
        log_quad(id, f);
#endif
#ifdef ENRT_TEST
        test_quad(id, f, 2);
#endif
        if (id == HOOK_DRAW_QUAD && f->ret == 0x56C240 && full_plus_row_plus_1
            && (u16)f->arg[8] == *(u16 *)0x7173F4 * OPTION_BAND)
            full_plus_plate(f->arg, CHARACTER_LEVEL, all_characters);
        if (id == HOOK_DRAW_QUAD && f->ret == 0x56C2DE && full_plus_row_plus_1
            && (u16)f->arg[8] == *(u16 *)0x717400 * OPTION_BAND)
            full_plus_plate(f->arg, FOG_LEVEL, long_distance);
        if (id == HOOK_DRAW_QUAD && (f->ret == 0x56CC09 || f->ret == 0x56CC65) && option_row_plus_1) {
            int x = (int)f->arg[2] + DISPLAY_MODE_FIRST - OPTION_W / 2, i;
            u32 y = f->arg[3], mode = display_mode == MODE_FROM_SAVE ? WINDOWED_BYTE != 0 : display_mode;
            f->arg[2] = f->arg[3] = 5000;
            for (i = 0; f->ret == 0x56CC09 && i < MODE_FROM_SAVE; i++)
                option_text(BAND_DISPLAY + (u32)i, x + mode_slot[i] * DISPLAY_MODE_PITCH, y,
                            (u32)i == mode ? OPTION_VALUE_LIT : OPTION_VALUE_DIM);
        }
        hires_quad(id, f);
#ifdef ENRT_LOG
        survey_builder(f);
#endif
        return 1;
    case HOOK_CAMP_HINT:
        camp_hint(f);
        return 1;
#ifdef ENRT_TEST
    case HOOK_SPRITE_RECORD:
    case HOOK_NINE_SLICE_OUTLINE:
        test_quad(id, f, id == HOOK_SPRITE_RECORD);
        return 1;
    case HOOK_BATTLE_NOTICE_BAR:
        if (current->quads < TEST_QUADS) {
            struct test_quad *q = &current->quad[current->quads];
            q->hook = id, q->caller = f->ret, q->handle = 0;
            q->x = f->arg[1], q->y = f->arg[0] - (u32)((int)f->arg[3] >> 1), q->width = f->arg[2], q->height = f->arg[3];
        }
        current->quads++;
        return 1;
    case HOOK_STRIP:
        if (current->quads < TEST_QUADS) {
            struct test_quad *q = &current->quad[current->quads];
            q->hook = id, q->caller = f->ret, q->handle = 0;
            q->x = f->arg[0], q->y = f->arg[1], q->width = f->arg[3], q->height = f->arg[4];
        }
        current->quads++;
        return 1;
    case HOOK_STAGE_SCRIPT_QUEUE:
        *replace = (test_keep & KEEP_NO_DEFEAT && f->arg[3] == 8) || (test_keep & KEEP_NO_VICTORY && f->arg[3] == 7);
        if (*replace)
            f->eax = 0;
        return 1;
    case HOOK_RING_OUT_FLAG_STORE: {
        u32 p;
        for (p = f->edx - 3; p < 2; p++)
            if (CHR_Y(CHR(p)) > RING_OUT_Y && !(test_keep & (p ? KEEP_NO_VICTORY : KEEP_NO_DEFEAT))) {
                f->edx = p + 3;
                return 1;
            }
        f->edi = BATTLE_FLAGS, f->edx = BATTLE_RESULT;
        return 1;
    }
    case HOOK_BATTLE_TICKS_BEGIN:
        cover.phase = 1;
        return 1;
    case HOOK_SOUND_REQUEST:
    case HOOK_SOUND_DIRECT_PLAY:
    case HOOK_EFFECT_START_2D:
    case HOOK_EFFECT_START_3D:
    case HOOK_SOUND_BUFFER_CREATE:
    case HOOK_VOICE_POOL_STEP:
        snd_hook(id, f);
        return 1;
#endif
    }
    return 0;
}

u32 enrt_hook(u32 id, struct frame *f)
{
    u32 replace;
    if (always(id, f, &replace))
        return replace;
    if (english)
        return english_hook(id, f);
#ifdef ENRT_TEST

    if (id == HOOK_DRAW_TEXT && f->arg[0])
        test_text(id, f, (const char *)f->arg[0], f->arg[1], f->arg[2], measure((const char *)f->arg[0]));
    else if (id == HOOK_CAPTION_LINE && f->arg[0])
        test_text(id, f, (const char *)f->arg[0], f->arg[1], f->arg[2], 0);
    else if (id == HOOK_WINDOW_TEXT)
        test_set(id, f, f->arg[0], (const char *)f->arg[1]);
    else if (id == HOOK_MESSAGE_BOX_TEXT)
        test_set(id, f, f->arg[1], (const char *)f->arg[0]);
    else if (id == HOOK_FRAMED_BOX)
        test_quad(id, f, 0);
#endif
    return 0;
}

/** Writes a line to runtime.log: the text, cut at 140 characters, then " 0x" and *value in 8 hex digits unless value
    is null. */
static void note_line(const char *s, const u32 *value)
{
    if (!RAW_ENABLED)
        return;
    char line[160], *p = line;
    DWORD written;
    while (*s && p < line + 140)
        *p++ = *s++;
    if (value) {
        *p++ = ' ', *p++ = '0', *p++ = 'x';
        p = put_hex(p, *value, 8);
    }
    *p++ = '\r', *p++ = '\n';
    if (!WriteFile(runtime_log, line, p - line, &written, 0) || written != (DWORD)(p - line))
        incident_warning(WARNING_LOG_FAILED);
}

/** Writes a line that ends in value to runtime.log. A value of 0 means none: the line then ends with the text. */
static void note_value(const char *s, u32 value)
{
    note_line(s, value ? &value : 0);
}

static int wanted(u8 g)
{
    return g == 0 ? english : g == rows;
}

static int hooked(const struct site *s)
{
#ifdef ENRT_TEST
    (void)s;
    return 1;
#else
    return english || !(s->flags & 1);
#endif
}

static void put32(u8 *p, u32 v)
{
    p[0] = (u8)v, p[1] = (u8)(v >> 8), p[2] = (u8)(v >> 16), p[3] = (u8)(v >> 24);
}

static struct display_fit fit = {1920, 1080, 1, 0, 0, 0};
static float fit_scale = 1.0f, fit_x, fit_y;
static char size_text[DISPLAY_SIZES][12];
static const char *size_label[DISPLAY_SIZES];

/** Output px per layout px. */
static u32 display_scale(void)
{
    return fit.scale;
}

static void display_size(u32 i)
{
    size_at = i, out_w = display_sizes[i][0], out_h = display_sizes[i][1];
    scene_w = out_w, scene_h = out_h;
    win_w = display_mode == BORDERLESS ? desk_w : out_w, win_h = display_mode == BORDERLESS ? desk_h : out_h;
    if ((unsigned long long)desk_w * out_h <= (unsigned long long)desk_h * out_w)
        present_to.left = 0, present_to.right = (LONG)desk_w, present_to.top = (LONG)(desk_h - desk_w * out_h / out_w) / 2,
            present_to.bottom = present_to.top + (LONG)(desk_w * out_h / out_w);
    else
        present_to.top = 0, present_to.bottom = (LONG)desk_h, present_to.left = (LONG)(desk_w - desk_h * out_w / out_h) / 2,
            present_to.right = present_to.left + (LONG)(desk_h * out_w / out_h);
    fit = display_fit(out_w, out_h);
    area_w = fit.layout_w * fit.scale, area_h = fit.layout_h * fit.scale;
    fit_scale = (float)fit.scale, fit_x = (float)fit.x, fit_y = (float)fit.y;
}

static void size_name(WCHAR *out, u32 i)
{
    u32 n = 0, v, d;
    for (v = 0; v < 2; v++) {
        for (d = 1000; d > display_sizes[i][v]; d /= 10)
            ;
        for (; d; d /= 10)
            out[n++] = (WCHAR)('0' + display_sizes[i][v] / d % 10);
        out[n++] = v ? 0 : 'x';
    }
}

/** Sets the display mode and size from settings.ini. A missing or unknown size becomes the desktop's if listed, else
    the default; one past the monitor becomes the largest that fits. Writes no settings. */
static void display_load(void)
{
    WCHAR name[MAX_PATH], value[16], want[16];
    u32 i, n, mw, mh;
    int at;
    desk_w = (u32)GetSystemMetrics(SM_CXSCREEN), desk_h = (u32)GetSystemMetrics(SM_CYSCREEN);
    at = display_size_index(desk_w, desk_h);
    GetPrivateProfileStringW(L"display", L"mode", L"", value, 16, path(name, L"settings.ini"));
    display_mode = !lstrcmpiW(value, L"windowed") ? WINDOWED : !lstrcmpiW(value, L"borderless") ? BORDERLESS
        : !lstrcmpiW(value, L"fullscreen") ? FULLSCREEN : MODE_FROM_SAVE;
    if (display_mode != MODE_FROM_SAVE)
        WINDOWED_BYTE = display_mode != FULLSCREEN;
    GetPrivateProfileStringW(L"display", L"size", L"", value, 16, name);
    for (i = 0; i < DISPLAY_SIZES; i++) {
        size_name(want, i);
        if (!lstrcmpW(value, want))
            at = (int)i;
        for (n = 0; (size_text[i][n] = (char)want[n]); n++)
            ;
        size_label[i] = size_text[i];
    }
    monitor_mode(&mw, &mh);
    display_size(display_size_clamp(at < 0 ? DEFAULT_SIZE : (u32)at, mw, mh));
}

static void display_save(void)
{
    static const WCHAR *const mode_name[] = {[FULLSCREEN] = L"fullscreen", [WINDOWED] = L"windowed",
                                             [BORDERLESS] = L"borderless"};
    WCHAR name[MAX_PATH], value[16];
    size_name(value, size_at);
    EVENT(SETTING_CHANGE, SET_DISPLAY, display_sizes[size_at][0], display_sizes[size_at][1], display_mode);
    WritePrivateProfileStringW(L"display", L"size", value, path(name, L"settings.ini"));
    if (display_mode != MODE_FROM_SAVE)
        WritePrivateProfileStringW(L"display", L"mode", mode_name[display_mode], name);
}

#define POPUP_STYLE 0x90080000u
#define EDGE_STYLES 0x00020301u
static DWORD window_ex = 0x200;
static LONG (WINAPI *real_set_long)(HWND, int, LONG);
static BOOL (WINAPI *real_set_pos)(HWND, HWND, int, int, int, int, UINT);
static HWND (WINAPI *real_create_window)(DWORD, LPCSTR, LPCSTR, DWORD, int, int, int, int, HWND, HMENU, HINSTANCE, LPVOID);

static LONG WINAPI set_long(HWND window, int index, LONG value)
{
    if (display_mode == BORDERLESS && index == GWL_STYLE)
        value = (LONG)POPUP_STYLE;
    if (display_mode == BORDERLESS && index == GWL_EXSTYLE)
        value &= ~(LONG)EDGE_STYLES;
    return real_set_long(window, index, value);
}

static BOOL WINAPI set_pos(HWND window, HWND after, int x, int y, int w, int h, UINT flags)
{
    if (display_mode == BORDERLESS)
        x = y = 0, w = (int)desk_w, h = (int)desk_h, flags &= ~(UINT)(SWP_NOMOVE | SWP_NOSIZE);
    return real_set_pos(window, after, x, y, w, h, flags);
}

static BOOL (WINAPI *real_set_placement)(HWND, const WINDOWPLACEMENT *);

static BOOL WINAPI set_placement(HWND window, const WINDOWPLACEMENT *at)
{
    WINDOWPLACEMENT full;
    if (display_mode != BORDERLESS)
        return real_set_placement(window, at);
    full = *at;
    full.rcNormalPosition.left = full.rcNormalPosition.top = 0;
    full.rcNormalPosition.right = (LONG)desk_w, full.rcNormalPosition.bottom = (LONG)desk_h;
    return real_set_placement(window, &full);
}

static HWND WINAPI create_window(DWORD ex, LPCSTR cls, LPCSTR title, DWORD style, int x, int y, int w, int h,
                                 HWND parent, HMENU menu, HINSTANCE instance, LPVOID param)
{
    if (!parent)
        window_ex = ex;
    if (display_mode == BORDERLESS)
        style = POPUP_STYLE, ex &= ~EDGE_STYLES, x = y = 0, w = (int)desk_w, h = (int)desk_h;
    return real_create_window(ex, cls, title, style, x, y, w, h, parent, menu, instance, param);
}

static void display_restyle(u32 was)
{
    HWND window = DISPLAY_WINDOW;
    if (!window || was == FULLSCREEN || display_mode == FULLSCREEN || was == display_mode)
        return;
    real_set_long(window, GWL_STYLE, display_mode == BORDERLESS ? (LONG)POPUP_STYLE
                  : *(LONG *)(MAIN_DISPLAY + 0x190));
    real_set_long(window, GWL_EXSTYLE, (LONG)(display_mode == BORDERLESS ? window_ex & ~EDGE_STYLES : window_ex));
    if (display_mode == BORDERLESS)
        real_set_pos(window, 0, 0, 0, (int)desk_w, (int)desk_h, SWP_NOZORDER | SWP_FRAMECHANGED);
    else
        ((void (__thiscall *)(void *))0x5CA090)((void *)MAIN_DISPLAY);
}

/** Whether the size getter that returns to ret feeds SCREEN_W or SCREEN_H, which hold the layout's size. */
static int layout_store(u32 ret)
{
    return ret == 0x5CB464 || ret == 0x5CB46C || ret == 0x5CB64C || ret == 0x5CB8D2 || ret == 0x5CB8DA;
}

/** Whether the caller of 0x60A5C0 that ret returns to passes layout px: the movies', an overlay's and an image blit's
    quads do. The stock letterbox's (0x5CEC80) and the effect passes' are output px already. */
#define QUAD_IS_IN_LAYOUT_PX(ret) ((ret) == 0x5CF3A4 || (ret) == 0x5CF4F3 || (ret) == 0x5D3F87 || (ret) == 0x5E9399)

static int size_available(u32 i)
{
    return ((int (__thiscall *)(void *, u32, u32))0x5CAAD0)((void *)MAIN_DISPLAY, display_sizes[i][0],
                                                            display_sizes[i][1]);
}

static int display_hook(u32 id, struct frame *f, u32 *replace)
{
    float *v;
    switch (id) {
    case HOOK_SIZE_VALUE_DRAWN:
        {
            u32 at = *(const u32 *)(*(const u32 *)(f->esp + 0x1C) + 0x40), lower = 0, higher = 0, i;
            for (i = 0; i < DISPLAY_SIZES; i++)
                if (i != at && size_available(i))
                    lower |= i < at, higher |= i > at;
            arrows((const char *)f->ebp, f->edi + 0x126, f->esi + 10, lower, higher);
        }
        return 1;
    case HOOK_SIZE_INDEX:
        f->eax = size_at, *replace = 1;
        return 1;
    case HOOK_SET_SIZE_INDEX:
        if (f->ret != 0x47C97A && f->arg[0] < DISPLAY_SIZES && f->arg[0] != size_at)
            display_size(f->arg[0]), display_save();
        /* 0x80152D keeps its stock index, which the game without the mod looks up in its own sizes (0x474470). */
        *replace = 1;
        return 1;
    case HOOK_SIZE_WIDTH:
    case HOOK_SIZE_HEIGHT:
        f->eax = display_sizes[f->arg[0] < DISPLAY_SIZES ? f->arg[0] : DISPLAY_SIZES - 1][id - HOOK_SIZE_WIDTH];
        *replace = 1;
        return 1;
    case HOOK_SCREEN_WIDTH:
        f->eax = layout_store(f->ret) ? fit.layout_w : out_w, *replace = 1;
        return 1;
    case HOOK_SCREEN_HEIGHT:
        f->eax = layout_store(f->ret) ? fit.layout_h : out_h, *replace = 1;
        return 1;
    case HOOK_PROJECTION_MATRIX: {
        float *aspect = (float *)&f->arg[2], *scale = (float *)&f->arg[6], screen = (float)out_w / (float)out_h;
        if (screen < 16.0f / 9 && *aspect > screen * 0.999f && *aspect < screen * 1.001f)
            *scale *= 16.0f / 9 / screen;
        return 1;
    }
    case HOOK_PACKET_QUEUED:
        ((u32 *)f->eax)[3] = (u32)hud_side;
#ifdef ENRT_LOG
        survey_packet((const u32 *)f->eax);
#endif
        return 1;
    case HOOK_FRAME_FLUSH:
        if (((u32 *)f->ecx)[2] == 800 / 16)
            field_report((u32 *)f->ecx);
        hud_flush((u32 *)f->ecx);
        return 1;
    case HOOK_BACK_BUFFER_HEIGHT:
        f->eax = out_h, *replace = 1;
        return 1;
    case HOOK_DISPLAY_MODE:
        /* The display setup makes an exclusive full-screen device for any mode but 1 (0x5CB8E2, 0x5CBB32). */
        f->eax = display_mode == MODE_FROM_SAVE ? WINDOWED_BYTE != 0
               : f->ret == 0x5CB8E2 || f->ret == 0x5CBB32 ? display_mode != FULLSCREEN : display_mode, *replace = 1;
#ifdef ENRT_BOOTLOG
        {
            static u32 asked;
            if (asked++ < 12)
                note_value("boot: display mode asked from", f->ret), note_value("boot: display mode answer", f->eax);
        }
#endif
        return 1;
    case HOOK_SET_DISPLAY_MODE:
#ifdef ENRT_BOOTLOG
        if (f->ret == 0x47C981)
            note_value("boot: first-run display mode default skipped", f->arg[0]);
#endif
        if (f->ret != 0x47C981 && f->arg[0] < MODE_FROM_SAVE && f->arg[0] != display_mode) {
            u32 was = display_mode == MODE_FROM_SAVE ? WINDOWED_BYTE != 0 : display_mode;
            display_mode = f->arg[0], WINDOWED_BYTE = display_mode != FULLSCREEN;
            display_size(size_at), display_save(), display_restyle(was);
        }
        *replace = 1;
        return 1;
    case HOOK_DISPLAY_MODE_STEP: {
        u32 slot = mode_slot[display_mode == MODE_FROM_SAVE ? WINDOWED_BYTE != 0 : display_mode];
        *replace = 1;
        if (f->arg[0] ? slot == 2 : slot == 0)
            return 1;
        GAME_SOUND(1, 0, 0x2CDC, 0x2CDC, 0x1000);
        ((void (*)(u32))0x56D270)(slot_mode[f->arg[0] ? slot + 1 : slot - 1]);
        return 1;
    }
    case HOOK_DEVICE_MADE_BUFFER_SIZE:
    case HOOK_MODE_SET_BUFFER_SIZE:
        if (f->esi == MAIN_DISPLAY)
            f->eax = scene_h, f->ecx = scene_w;
        return 1;
    case HOOK_DEVICE_MADE_BUFFER_HEIGHT:
    case HOOK_MODE_SET_BUFFER_HEIGHT:
        if (f->esi == MAIN_DISPLAY)
            *(id == HOOK_DEVICE_MADE_BUFFER_HEIGHT ? &f->eax : &f->edx) = scene_h;
        return 1;
    case HOOK_CLIP_2D:
        display_clip(&fit, out_w, out_h, f->arg);
        return 1;
    case HOOK_RAW_PX_QUAD:
        if (QUAD_IS_IN_LAYOUT_PX(f->ret)) {
            int *r = (int *)f->arg[0];
            r[0] = r[0] * (int)fit.scale + fit.x, r[2] = r[2] * (int)fit.scale + fit.x;
            r[1] = r[1] * (int)fit.scale + fit.y, r[3] = r[3] * (int)fit.scale + fit.y;
        }
        return 1;
    case HOOK_SIZE_SUPPORTED: {
        u32 mw, mh;
        monitor_mode(&mw, &mh);
        if (!display_size_fits(f->arg[0], f->arg[1], mw, mh))
            f->eax = 0, *replace = 1;
        else if (*(const u32 *)(f->ecx + 0x194))
            f->eax = 1, *replace = 1;
        return 1;
    }
    case HOOK_WINDOW_MADE:
        SCREEN_W = fit.layout_w, SCREEN_H = fit.layout_h;
        return 1;
    case HOOK_PRESENT_WIDTH_READ:
        SCREEN_W = fit.layout_w, SCREEN_H = fit.layout_h;
        return 1;
    case HOOK_SCREEN_VIEWPORT:
    case HOOK_SCREEN_SCISSOR:
        if (f->edi == MAIN_DISPLAY)
            f->eax = out_w, f->ecx = out_h;
        return 1;
    case HOOK_CAMERA_ASPECT_ESP_54:
    case HOOK_CAMERA_ASPECT_ESP_20:
        v = (float *)(f->esi + 0x1F8);
        if (v[0] == 1280.0f && (v[1] == 720.0f || v[1] == 360.0f))
            *(float *)(f->esp + (id == HOOK_CAMERA_ASPECT_ESP_54 ? 0x54 : 0x20)) *=
                (float)out_w * 9 / ((float)out_h * 16);
        return 1;
    case HOOK_MARKER_POINT:
        v = (float *)f->esi;
        v[0] = 2048.0f + (v[0] - 2048.0f) * out_w / area_w, v[1] = 2048.0f + (v[1] - 2048.0f) * out_h / area_h;
        return 1;
    }
    return 0;
}

/** A call or tail jump that draws battle HUD, its target and its hud_side. No target may run inside another: hud_return
    holds one return address. */
static const u32 hud_calls[][3] = {
    {0x573DEE, 0x57BD00, -1}, {0x573E12, 0x57BD00, -1}, {0x573E49, 0x57BD00, -1},
    {0x573E4E, 0x5760D0, -1}, {0x573E44, 0x574510, -1},
    {0x573DDF, 0x573F20, 1}, {0x573E38, 0x573F20, 1}, {0x573E5A, 0x595FA0, 1},
    {0x573DF3, 0x5734C0, 1}, {0x573E62, 0x5734C0, 1}, {0x573E17, 0x573580, 1},
    {0x4B0DB1, 0x5677A0, 1}, {0x4B0DCA, 0x5677A0, 1}, {0x4B0E1B, 0x5677A0, 1},
};
#define HUD_CALLS (sizeof hud_calls / sizeof *hud_calls)
#define HUD_STUB 48
static u32 hud_return;

/* A callee may take arguments on the stack (0x573E5A passes two), so the stub takes its own return address off them. */
static void hud_stub(u8 *t, u32 target, int side)
{
    t[0] = 0x8f, t[1] = 0x05, put32(t + 2, (u32)&hud_return);
    t[6] = 0xc7, t[7] = 0x05, put32(t + 8, (u32)&hud_side), put32(t + 12, (u32)side);
    t[16] = 0xe8, put32(t + 17, target - (u32)(t + 21));
    t[21] = 0xc7, t[22] = 0x05, put32(t + 23, (u32)&hud_side), put32(t + 27, 0);
    t[31] = 0xff, t[32] = 0x35, put32(t + 33, (u32)&hud_return);
    t[37] = 0xc3;
}

static u8 *hud_stubs;

static void hud_install(void)
{
    u8 *code;
    u32 i;
    for (i = 0, code = hud_stubs; i < HUD_CALLS; i++, code += HUD_STUB) {
        u8 rel[4];
        hud_stub(code, hud_calls[i][1], (int)hud_calls[i][2]);
        put32(rel, (u32)code - (hud_calls[i][0] + 5));
        write_at(hud_calls[i][0] + 1, rel, 4);
    }
}

static void report_sprite(u32 *record)
{
    u32 *q = record + 8, rect[4];
    if (q[12] == q[16])
        return;
    rect[0] = (q[10] & 0xFFFF) >> 4;
    rect[1] = q[10] >> 20;
    rect[2] = ((q[14] & 0xFFFF) >> 4) - rect[0];
    rect[3] = (q[14] >> 20) - rect[1];
    if (!hires_hud_cell(q + 6, rect, 0))
        return;
    record[4] = record[5] = 0;
    q[10] = rect[1] << 20 | rect[0] << 4;
    q[14] = (rect[1] + rect[3]) << 20 | (rect[0] + rect[2]) << 4;
}

static void field_report(u32 *node)
{
    u32 ptr = node[1], *packet = (u32 *)(ptr & ~0xFu), *sprite, *q, item, n, i, first, *copy;
    const struct glyph_slot *slots[16];
    u32 ps = display_scale();
    int x, y, w, h;
    if (!PROMPT_TABLE ||
        (u32)packet != 0xC2B8C0 + 800 * *(volatile u32 *)0x140A290)
        return;
    for (i = 0; i < 4; i++) {
        q = packet + (0x160 + i * 0x70) / 4 + 8;
        /* 0x54FB10 zeroes the corners of a record it does not use, but leaves its old texture. */
        if (q[12] == q[16])
            continue;
        unsigned long long texture = (unsigned long long)q[7] << 32 | q[6];
        if (texture == PROMPT_TABLE[30] || texture == PROMPT_TABLE[32]) {
            if (!(copy = ((u32 *(*)(u32))0x5DC070)(800)))
                return;
            memcpy(copy, packet, 800);
            node[1] = (u32)copy | (ptr & 1);
            for (; i < 4; i++)
                report_sprite(copy + (0x160 + i * 0x70) / 4);
            return;
        }
    }
    if (!glyph_handle)
        return;
    sprite = packet + 0x1D0 / 4;
    q = sprite + 8;
    for (item = 172; item <= 174; item++)
        if (PROMPT_TABLE[item] == ((unsigned long long)q[7] << 32 | q[6]))
            break;
    if (item > 174)
        return;
    first = 128 + (item - 172) * 16;
    x = gr_round(((int)q[12] - 0x8000) * (int)ps / 16.0f);
    y = gr_round(((int)(q[13] & 0xFFFF) - 0x8000) * (int)ps / 16.0f);
    w = gr_round((int)(q[16] - q[12]) * (int)ps / 16.0f);
    h = gr_round((int)((q[17] & 0xFFFF) - (q[13] & 0xFFFF)) * (int)ps / 16.0f);
    if (w <= 0 || h <= 0)
        return;
    for (n = 0; n < 16 && glyph_has[first + n]; n++) {
        slots[n] = glyph_get(first + n, w / (124 * 37.5f), h / (28 * 37.5f), gr_round(h * 24.65f / 28), h);
        if (!slots[n])
            return;
    }
    if (!n || !(copy = ((u32 *(*)(u32))0x5DC070)(800 + (n - 1) * 0x70)))
        return;
    glyph_flush();
    memcpy(copy, packet, 0x1D0);
    for (i = 0; i < n; i++) {
        const struct glyph_slot *s = slots[i];
        u32 *record = copy + 0x1D0 / 4 + i * (0x70 / 4);
        memcpy(record, sprite, 0x70);
        record[4] = record[5] = 0;
        q = record + 8;
        q[6] = (u32)glyph_handle, q[7] = (u32)(glyph_handle >> 32);
        q[8] = (q[8] & 0xFF000000) | (item == 172 ? 0xFFFFFF : 0x9496FF);
        q[10] = (u32)s->v << 20 | (u32)s->u << 4;
        q[14] = (u32)(s->v + s->rows) << 20 | (u32)(s->u + s->w) << 4;
        q[12] = 0x8000 + (x + s->left) * 16 / (int)ps;
        q[16] = q[12] + s->w * 16 / ps;
        q[13] = (q[13] & 0xFFFF0000) | ((0x8000 + (y + s->top) * 16 / (int)ps) & 0xFFFF);
        q[17] = q[13] + s->rows * 16 / ps;
    }
    memcpy(copy + (0x1D0 + n * 0x70) / 4, sprite + 0x70 / 4, 800 - 0x240);
    node[1] = (u32)copy | (ptr & 1);
    node[2] += (n - 1) * 7;
}

/** Points a tagged node at a shifted copy of its packet; the packet itself stays as it was. */
static void hud_flush(u32 *node)
{
    u32 side = node[3], ptr = node[1], *from, *copy;
    node[3] = 0;
    if (!side || !fit.hud)
        return;
    from = (u32 *)(ptr & 1 ? ptr & ~0xFu : ptr);
    if (!(copy = ((u32 *(*)(u32))0x5DC070)(node[2] * 16)))
        return;
    memcpy(copy, from, node[2] * 16);
    display_packet_shift(copy, node[2], (int)side * fit.hud * 16);
    node[1] = (u32)copy | (ptr & 1);
}

#ifdef ENRT_LOG
static void survey_packet(const u32 *node)
{
    static u32 seen[8192], epoch;
    if (GetTickCount() / 2000 != epoch)
        epoch = GetTickCount() / 2000, memset(seen, 0, sizeof seen);
    const u32 *p = (const u32 *)(node[1] & 1 ? node[1] & ~0xFu : node[1]), *end = p + node[2] * 4, *q;
    u32 tex = 0, tex_hi = 0, u[2] = {0, 0}, v[2] = {0, 0}, x[2] = {0, 0}, y[2] = {0, 0}, n = 0, j, l;
    float st[2][2] = {{0, 0}, {0, 0}};
    while (p + 4 <= end) {
        u32 lo = p[0], hi = p[1], nloop = lo & 0x7FFF, flg = hi >> 26 & 3, nreg = hi >> 28 ? hi >> 28 : 16;
        unsigned long long regs = (unsigned long long)p[3] << 32 | p[2];
        q = p + 4;
        if (flg != 1) {
            p = q + (flg == 0 ? 4 * nloop * nreg : flg == 2 ? 4 * nloop : 0);
            if (flg == 3)
                break;
            continue;
        }
        for (l = 0; l < nloop; l++)
            for (j = 0; j < nreg && q + 2 <= end; j++, q += 2) {
                u32 r = (u32)(regs >> 4 * j) & 0xF;
                if (r == 6 || r == 7)
                    tex = q[0], tex_hi = q[1];
                else if (r == 2)
                    st[n & 1][0] = *(const float *)&q[0], st[n & 1][1] = *(const float *)&q[1],
                    u[n & 1] = (u32)(st[n & 1][0] * (float)(16u << (tex >> 26 & 15))),
                    v[n & 1] = (u32)(st[n & 1][1] * (float)(16u << ((tex >> 30 | tex_hi << 2) & 15)));
                else if (r == 3)
                    u[n & 1] = q[0] & 0x3FFF, v[n & 1] = q[0] >> 16 & 0x3FFF;
                else if (r == 5 || r == 0xD) {
                    x[n & 1] = q[0], y[n & 1] = q[1] & 0xFFFF;
                    if (++n % 2 == 0 && tex) {
                        u32 w = (x[1] > x[0] ? x[1] - x[0] : x[0] - x[1]) >> 4, h = (y[1] > y[0] ? y[1] - y[0] : y[0] - y[1]) >> 4;
                        u32 tw = (u[1] > u[0] ? u[1] - u[0] : u[0] - u[1]) >> 4, th = (v[1] > v[0] ? v[1] - v[0] : v[0] - v[1]) >> 4;
                        u32 name = texture(tex), k, key = name * 2654435761u ^ w * 40503u ^ h * 9973u ^ tw * 131u ^ th, at;
                        char line[96], *o = line;
                        FILETIME ft;
                        if ((k = hires_name(tex, (u[0] < u[1] ? u[0] : u[1]) >> 4, (v[0] < v[1] ? v[0] : v[1]) >> 4)))
                            name = k;
                        for (at = key & 8191, k = 0; seen[at] && seen[at] != key && k < 64; k++)
                            at = (at + 1) & 8191;
                        if (seen[at] || !w || !tw)
                            continue;
                        seen[at] = key ? key : 1;
                        GetSystemTimeAsFileTime(&ft);
                        o = put_hex(o, (u32)((((unsigned long long)ft.dwHighDateTime << 32 | ft.dwLowDateTime) / 10000
                                              - 11644473600000ull) & 0xFFFFFFFFu), 8);
                        for (k = 0; k < 7; k++) {
                            u32 val = k == 0 ? (name == tex ? tex : name) : k == 1 ? (x[0] < x[1] ? x[0] : x[1]) >> 4
                                      : k == 2 ? (y[0] < y[1] ? y[0] : y[1]) >> 4 : k == 3 ? w : k == 4 ? h : k == 5 ? tw : th;
                            *o++ = ' ', o = put_hex(o, val, 8);
                        }
                        *o = 0;
                        note_value(line, name == tex);
                    }
                }
            }
        p = q;
    }
}
#endif

#ifdef ENRT_LOG
static void survey_builder(const struct frame *f)
{
    static u32 seen[4096], epoch;
    if (GetTickCount() / 2000 != epoch)
        epoch = GetTickCount() / 2000, memset(seen, 0, sizeof seen);
    u32 handle = f->arg[0], name = texture(handle), k, at, key;
    char line[96], *o = line;
    FILETIME ft;
    if ((k = hires_name(handle, f->arg[7], f->arg[8])))
        name = k;
    key = name * 2654435761u ^ f->arg[5] * 40503u ^ f->arg[6] * 9973u ^ f->arg[9] * 131u ^ f->arg[10];
    for (at = key & 4095, k = 0; seen[at] && seen[at] != key && k < 64; k++)
        at = (at + 1) & 4095;
    if (seen[at] || !f->arg[9] || !f->arg[10] || (int)f->arg[2] >= 5000)
        return;
    seen[at] = key ? key : 1;
    GetSystemTimeAsFileTime(&ft);
    o = put_hex(o, (u32)((((unsigned long long)ft.dwHighDateTime << 32 | ft.dwLowDateTime) / 10000 - 11644473600000ull)
                         & 0xFFFFFFFFu), 8);
    for (k = 0; k < 7; k++)
        *o++ = ' ', o = put_hex(o, k == 0 ? name : f->arg[k == 1 ? 2 : k == 2 ? 3 : k == 3 ? 5 : k == 4 ? 6 : k == 5 ? 9 : 10], 8);
    *o = 0;
    note_value(line, 2);
}
#endif

static const u32 to_window[][2] = {
    {0x5CBE03, 0x7A4574}, {0x5CBE13, 0x7A4578}, {0x5CB40B, 0x7A4574}, {0x5CB419, 0x7A4578},
};
static const u32 to_scene[][2] = {
    {0x508CB6, 0x7A4574}, {0x508CD8, 0x7A4578}, {0x50F996, 0x7A4578}, {0x50F9A8, 0x7A4574},
    {0x50FA40, 0x7A4578}, {0x50FA64, 0x7A4574}, {0x50FA82, 0x7A4578},
    {0x56D474, 0x7A4578}, {0x56D47A, 0x7A4574}, {0x5B5D98, 0x7A4578}, {0x5B5D9E, 0x7A4574},
    {0x5CF671, 0x7A4578}, {0x5CF678, 0x7A4574},
    {0x5C57A3, 0x7A4574}, {0x5C57BD, 0x7A4578},
};
static const u32 ftol_x[] = {0x5CD69D, 0x5CD802, 0x5CDA5E, 0x5CDC95, 0x5CDFC7, 0x5CE1F3, 0x5CE37C, 0x5CE57E};
static const u32 ftol_y[] = {0x5CD6B0, 0x5CD6F3, 0x5CD815, 0x5CD857, 0x5CDA6D, 0x5CDCA8, 0x5CDD16, 0x5CDD84,
                             0x5CDDEA, 0x5CDFD6, 0x5CE202, 0x5CE38B, 0x5CE597, 0x5CE61E};

static const u32 weapon_slot_sites[][2] = {
    {0x4B6911, 0x8C07B0}, {0x4B6938, 0x8C0A80},
    {0x4B6943, 0x8C07A0}, {0x4B6952, 0x8C0A70}, {0x4B695B, 0x8C07A0}, {0x4B696F, 0x8C0A70}, {0x4B697E, 0x8C07A0},
    {0x4B706D, 0x8C07A0}, {0x4B707C, 0x8C0A70}, {0x4B7085, 0x8C07A0}, {0x4B709F, 0x8C0A70}, {0x4B70EE, 0x8C07A0},
    {0x4B7203, 0x8C07A0}, {0x4B7212, 0x8C0A70}, {0x4B721B, 0x8C07A0}, {0x4B722F, 0x8C0A70}, {0x4B727C, 0x8C07A0},
    {0x4B91B5, 0x8C07B0}, {0x4B91DA, 0x8C0A80},
    {0x4B9EF4, 0x8C07B0}, {0x4B9F1F, 0x8C0A80},
};
static u32 weapon_slots[WEAPON_SLOT_COUNT * WEAPON_SLOT_BYTES / 4];

static int weapon_slots_install(void)
{
    u32 i, moved;
    for (i = 0; i < sizeof weapon_slot_sites / sizeof *weapon_slot_sites; i++) {
        moved = weapon_slot_moved(weapon_slot_sites[i][1], (u32)weapon_slots);
        if (!write_at(weapon_slot_sites[i][0], (const u8 *)&moved, 4))
            return note_value("failed: could not write", weapon_slot_sites[i][0]), 0;
    }
    return 1;
}

/** Sends every call of the game's function at stock to ours. */
static int replace_function(u32 stock, const void *ours)
{
    u8 jump[5] = {0xe9};
    put32(jump + 1, (u32)ours - (stock + sizeof jump));
    if (!write_at(stock, jump, sizeof jump))
        return note_value("failed: could not write", stock), 0;
    return 1;
}

/** Sends a single 5-byte relative call instruction at site to ours. */
static int replace_call(u32 site, const void *ours)
{
    u8 call[5] = {0xe8};
    put32(call + 1, (u32)ours - (site + sizeof call));
    if (!write_at(site, call, sizeof call))
        return note_value("failed: could not write", site), 0;
    return 1;
}

static int render_fast_install(void)
{
    return replace_call(0x515D74, sky_draw_no_z) && replace_call(0x6639A9, bloom_begin_ds)
           && replace_call(0x663A31, bloom_end_ds) && replace_function(0x6679E0, bloom_push_rt)
           && replace_call(0x66382C, bloom_quad_additive) && replace_call(0x66645E, star_push_first)
           && replace_call(0x6664E6, star_push_first) && replace_call(0x666491, star_push_accum)
           && replace_call(0x6662DF, star_cipow_stub);
}

static int motion_install(void)
{
    static const u8 no_rest[5] = {0x0f, 0x1f, 0x44, 0x00, 0x00};
    if (!replace_function(0x621580, pose_in_motion) || !replace_function(0x6202D0, pose_at_rest)
        || !replace_function(0x5B7FB0, skin_constants))
        return 0;
    if (!write_at(0x41CBD6, no_rest, 5))
        return note_value("failed: could not write", 0x41CBD6), 0;
    const u32 calls[][2] = {{0x41CBF0, (u32)pose_character}, {0x4BF811, (u32)load_motion}, {0x41CB91, (u32)change_character}};
    for (u32 i = 0; i < sizeof calls / sizeof *calls; i++) {
        u8 distance[4];
        put32(distance, calls[i][1] - (calls[i][0] + 5));
        if (!write_at(calls[i][0] + 1, distance, 4))
            return note_value("failed: could not write", calls[i][0]), 0;
    }
    return 1;
}

static int pose_parallel_install(void)
{
    return replace_function(0x41D050, pose_all_characters) && replace_function(0x41E2C0, pose_world_trees)
           && replace_function(0x4BE400, fast_motion_length) && replace_function(0x5F3829, fast_matrix_mul)
           && replace_function(0x620770, fast_scale_bones) && replace_function(0x5DABD0, fast_zero_blocks)
           && replace_function(0x412CB0, fast_sin_cos) && replace_function(0x5B7C90, fast_vec4_ne)
           && replace_function(0x413160, fast_mat4_vec4) && replace_function(0x60EF80, mat3_inv_entry)
           && replace_function(0x42F6B0, quad_query_entry) && replace_function(0x5B7FB0, fast_bone_transpose)
           && replace_function(0x5BFBC4, bone_loop_5bfb20) && replace_function(0x5BFD57, bone_loop_5bfcb0)
           && replace_function(0x622960, fast_bone_tree) && replace_function(0x5CA3C5, pacer_wait_entry)
           && replace_function(0x5B8040, fast_bind_material);
}

static int visible_cells_install(void)
{
    return replace_function(0x524080, ground_cells_entry) && replace_function(0x524220, flat_cells_entry)
           && replace_function(0x4CA0E0, draw_visible_objects);
}

static int squad_target_install(void)
{
    return replace_function(0x43CCB0, squad_to_fight);
}

static int display_install(u8 *thunks)
{
    u8 last = DISPLAY_SIZES - 1, count = DISPLAY_SIZES;
    u32 i, window[2] = {(u32)&win_w, (u32)&win_h}, scene[2] = {(u32)&scene_w, (u32)&scene_h}, labels = (u32)size_label;
    u8 call[5] = {0xe8};
    for (i = 0; i < 2; i++) {
        u8 *t = thunks + 32 * i;
        t[0] = 0xd8, t[1] = 0x0d, put32(t + 2, (u32)&fit_scale);
        t[6] = 0xd8, t[7] = 0x05, put32(t + 8, i ? (u32)&fit_y : (u32)&fit_x);
        t[12] = 0xe9, put32(t + 13, FTOL - (u32)(t + 17));
    }
    for (i = 0; i < 22; i++) {
        u32 at = i < 8 ? ftol_x[i] : ftol_y[i - 8];
        put32(call + 1, (u32)(thunks + (i < 8 ? 0 : 32)) - (at + 5));
        write_at(at, call, 5);
    }
    for (i = 0; i < sizeof to_window / sizeof *to_window; i++)
        write_at(to_window[i][0], (const u8 *)&window[to_window[i][1] == 0x7A4578], 4);
    real_set_long = *(void **)0x6CC25C, real_set_pos = *(void **)0x6CC278, real_create_window = *(void **)0x6CC248;
    real_set_placement = *(void **)0x6CC28C;
    {
        u32 imports[4] = {(u32)set_long, (u32)set_pos, (u32)create_window, (u32)set_placement};
        write_at(0x6CC25C, (const u8 *)&imports[0], 4), write_at(0x6CC278, (const u8 *)&imports[1], 4),
            write_at(0x6CC248, (const u8 *)&imports[2], 4), write_at(0x6CC28C, (const u8 *)&imports[3], 4);
    }
    for (i = 0; i < sizeof to_scene / sizeof *to_scene; i++)
        write_at(to_scene[i][0], (const u8 *)&scene[to_scene[i][1] == 0x7A4578], 4);
    write_at(0x5CB433, &last, 1);
    write_at(0x56D19F, &count, 1), write_at(0x56D1CC, &count, 1);
    write_at(0x56C803, (const u8 *)&labels, 4), write_at(0x56CB70, (const u8 *)&labels, 4);
    hud_install();
    return !startup_edits.result;
}


static u8 *hook_stub(u8 *p, const struct site *s)
{
    u32 i;
    /* push imm32: the imm8 form would sign-extend ids from 128 (https://www.felixcloutier.com/x86/push) */
    *p++ = 0x60, *p++ = 0x54, *p++ = 0x68, put32(p, s->id), p += 4;
    *p++ = 0xe8, put32(p, (u32)enrt_hook - (u32)(p + 4)), p += 4;
    *p++ = 0x83, *p++ = 0xc4, *p++ = 0x08;
    if (s->flags & 2)
        *p++ = 0x85, *p++ = 0xc0, *p++ = 0x61, *p++ = 0x75, *p++ = s->len + 5;
    else
        *p++ = 0x61;
    if (HOOK_RELATIVE_BRANCH(s->id)) {
        u32 target = s->va + 5 + *(const u32 *)(s->prologue + 1);
        *p++ = s->prologue[0], put32(p, target - (u32)(p + 4)), p += 4;
    } else {
        for (i = 0; i < s->len; i++)
            *p++ = s->prologue[i];
    }
    *p++ = 0xe9, put32(p, s->va + s->len - (u32)(p + 4)), p += 4;
    if (HOOK_RESUMES(s->id)) {
        u32 resume = HOOK_RESUME(s->id, s->va + s->len);
        *p++ = 0xe9, put32(p, resume - (u32)(p + 4)), p += 4;
    } else if (HOOK_REPLACES_LOOP(s->id)) {
        u32 resume = HOOK_LOOP_END(s->id);
        *p++ = 0xe9, put32(p, resume - (u32)(p + 4)), p += 4;
    } else if (s->flags & 2 && s->pops)
        *p++ = 0xc2, *p++ = (u8)s->pops, *p++ = (u8)(s->pops >> 8);
    else if (s->flags & 2)
        *p++ = 0xc3;
    return p;
}

#define HOOK_COUNT (sizeof enrt_hooks / sizeof *enrt_hooks)
#define EDIT_LEN(e) ((u32)(e)[5] | (u32)(e)[6] << 8)
#define EDIT_VA(e) ((u32)(e)[1] | (u32)(e)[2] << 8 | (u32)(e)[3] << 16 | (u32)(e)[4] << 24)
#define EDIT_NEXT(e) ((e) + 7 + 2 * EDIT_LEN(e))

static const u8 *live_at(u32 va)
{
    return (const u8 *)va;
}

static void guard_refused(unsigned feature, unsigned va)
{
    char line[96], name[48];
    guard_name(wozmod_guards, feature, name, sizeof name);
    for (unsigned i = 0; i < sizeof feature_names / sizeof *feature_names; i++)
        if (!lstrcmpA(name, feature_names[i]))
            startup_status.features[i / 32] |= 1u << (i % 32);
    startup_problem(REASON_CONFLICT);
    if (!RAW_ENABLED)
        return;
    wsprintfA(line, "refused: %s, the code differs from stock at", name);
    note_value(line, va);
}

/** Logs the version of wozmod that install.json names, where it names one. */
static void note_version(void)
{
    WCHAR name[MAX_PATH];
    char line[48], version[32];
    u32 size;
    char *json = (char *)load(path(name, L"install.json"), &size);
    if (json && record_version(json, version, sizeof version)) {
        unsigned part[3] = {0}, n = 0;
        const char *v = version;
        while (*v && n < 3) {
            if (*v < '0' || *v > '9')
                break;
            while (*v >= '0' && *v <= '9' && part[n] < 10000)
                part[n] = 10 * part[n] + *v++ - '0';
            n++;
            if (*v != '.' || n == 3)
                break;
            v++;
        }
        if (n == 3 && !*v) {
            SNAP(CONTENT, part[0], part[1], part[2]);
            if (RAW_ENABLED)
                wsprintfA(line, "wozmod %s", version), note_text(line);
        }
    }
    if (json)
        HeapFree(GetProcessHeap(), 0, json);
}

/** 1 when every file install.json lists is in place; 0 after a log line for each one missing. */
static int record_check(void)
{
    WCHAR name[MAX_PATH];
    char file[MAX_PATH], line[MAX_PATH + 32];
    u32 size, base, n, missing = 0;
    const char *at = 0;
    int next = -1;
    char *json = (char *)load(path(name, L"install.json"), &size);
    if (json && (at = record_files(json))) {
        base = lstrlenW(root) - 7;
        lstrcpyW(name, root);
        while ((next = record_next(&at, file, sizeof file)) > 0) {
            if (base + lstrlenA(file) >= MAX_PATH) {
                next = -1;
                break;
            }
            for (n = 0; file[n]; n++)
                name[base + n] = file[n] == '/' ? '\\' : (WCHAR)(u8)file[n];
            name[base + n] = 0;
            if (GetFileAttributesW(name) == INVALID_FILE_ATTRIBUTES) {
                missing++;
                if (RAW_ENABLED)
                    wsprintfA(line, "refused: %s is missing", file), note_text(line);
            }
        }
    }
    if (json)
        HeapFree(GetProcessHeap(), 0, json);
    if (missing) {
        startup_status.missing = missing;
        startup_problem(REASON_MISSING);
    }
    if (next < 0)
        return startup_problem(REASON_MANIFEST), note_text("refused: wozmod\\install.json is missing or damaged"), 0;
    return !missing;
}

static u8 *hook_stubs;

/** 1 only when every check passed. Logs a line for each failure and changes none of the game's code. */
static int startup_checks(void)
{
    u32 stamp = 0;
    int ok;
    if (!guard_blob_ok(wozmod_guards))
        return startup_problem(REASON_GUARDS), 0;
    if (!guard_build(wozmod_guards, (const u8 *)GetModuleHandleW(0), &stamp))
        return startup_problem(REASON_VERSION), note_value("refused: OROCHI_Z.exe is not version 1.00, build stamp", stamp), 0;
    ok = !guards_differ(wozmod_guards, live_at, guard_refused);
    ok &= record_check();
    if (!(enrt_table = load_table()))
        ok = 0, startup_problem(REASON_TABLE), note_text("refused: wozmod\\table.bin is missing or damaged");
    ok &= glyphs_read();
    ok &= hires_bank_read();
    ok &= prompts_check();
    ok &= open_voices();
    ok &= index_entries();
    if (!tr_build())
        ok = 0, startup_problem(REASON_TIMING | (tr_out_of_memory ? REASON_MEMORY : 0));
    if (!(hook_stubs = VirtualAlloc(0, 48 * HOOK_COUNT + 64, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE))
        || !(hud_stubs = VirtualAlloc(0, HUD_STUB * HUD_CALLS, MEM_COMMIT | MEM_RESERVE, PAGE_EXECUTE_READWRITE)))
        ok = 0, startup_problem(REASON_MEMORY), note_text("refused: no memory for the hook stubs");
    return ok;
}


static int plan_patches(u32 *applied_hooks)
{
    const u8 *e;
    u8 *p, jump[16];
    u32 i, j, widths = (u32)enrt_widths, count = 0;
    startup_edits.category = 1;
    for (e = enrt_edits; *e != 0xFF; e = EDIT_NEXT(e))
        if (wanted(*e) && !write_at(EDIT_VA(e), e + 7 + EDIT_LEN(e), EDIT_LEN(e)))
            return note_value("failed: could not write", EDIT_VA(e)), 0;
    startup_edits.category = 2;
    if (!grow_sound_pool())
        return note_value("failed: could not write", SOUND_POOL_ALLOCATE), 0;
    if (!extend_game_heap())
        return note_value("failed: could not write", GAME_HEAP_FREE), 0;
    startup_edits.category = 3;
    for (i = 0, p = hook_stubs; i < HOOK_COUNT; i++) {
        const struct site *s = &enrt_hooks[i];
        if (!hooked(s))
            continue;
        jump[0] = 0xe9, put32(jump + 1, (u32)p - (s->va + 5));
        for (j = 5; j < s->len; j++)
            jump[j] = 0x90;
        p = hook_stub(p, s);
        if (!write_at(s->va, jump, s->len))
            return note_value("failed: could not write", s->va), 0;
        count++;
    }
    startup_edits.category = 4;
    if (!display_install(hook_stubs + 48 * HOOK_COUNT))
        return 0;
    startup_edits.category = 5;
    if (!weapon_slots_install() || !motion_install() || !pose_parallel_install() || !render_fast_install()
        || !visible_cells_install()
        || !squad_target_install() || !old_skeleton_install() || !props_install())
        return 0;
    crash_set_real = *(LPTOP_LEVEL_EXCEPTION_FILTER (WINAPI **)(LPTOP_LEVEL_EXCEPTION_FILTER))0x6CC1B8;
    {
        u32 filter = (u32)crash_set_filter;
        if (!write_at(0x6CC1B8, (const u8 *)&filter, 4))
            return note_value("failed: could not write", 0x6CC1B8), 0;
    }
    if (english && !write_at(WIDTH_POINTER, (const u8 *)&widths, 4))
        return note_value("failed: could not write", WIDTH_POINTER), 0;
    startup_edits.category = 6;
    tr_prepare(&startup_edits, 60);
    *applied_hooks = count;
    return !startup_edits.result;
}

static int patch(void)
{
    u32 count = 0;
    startup_phase(PHASE_APPLYING);
    int planned = plan_patches(&count);
    enum patch_result result = patch_finish(&startup_edits, planned);
    if (!planned || result) {
        startup_status.reasons |= REASON_PATCH;
        startup_status.group = startup_edits.category;
        startup_status.operation = result;
        startup_status.error = startup_edits.error;
        startup_phase(result == PATCH_UNSAFE ? PHASE_UNSAFE : PHASE_RESTORED);
        if (result == PATCH_UNSAFE)
            patch_emergency();
        note_value("patch failed, operation", result);
        return 0;
    }
    distance_limits(0);
    display_ok = 1;
    display_size(size_at);
    pin_process_l3_ccd();
    tr_publish(60);
    startup_phase(PHASE_ACTIVE);
    note_value(english ? "installed: English text, hooks" : "installed: Japanese text, hooks", count);
    note_value("entries served:", loose_count);
    return 1;
}

/** Logs what the run counted. Nothing where wozmod is off, since the game's heap is then stock and uncounted. */
static void note_counts(void)
{
    char line[96];
#ifdef ENRT_TEST
    log_queue_write(runtime_log);
#endif
    if (wozmod_on)
        note_text(heap_line(line));
}

static void install(HINSTANCE self)
{
    WCHAR name[MAX_PATH], crash[MAX_PATH], value[16];
    char started[48];
    SYSTEMTIME now;
    u32 n = GetModuleFileNameW(self, root, MAX_PATH - 40);
    if (!n || n >= MAX_PATH - 40)
        return;
    while (n && root[n - 1] != '\\' && root[n - 1] != '/')
        n--;
    lstrcpyW(root + n, L"wozmod\\");
    int owner = incident_open(self);
    path(name, L"settings.ini");
#if defined(ENRT_TEST) || defined(ENRT_LOG) || defined(ENRT_BOOTLOG)
    int raw = 1;
#else
    int raw = GetPrivateProfileStringW(L"diagnostics", L"raw_log", L"", value, 16, name) == 1 && value[0] == '1';
#endif
    if (owner && raw) {
        keep_unfinished_log(path(name, L"runtime.log"), path(crash, L"runtime.unfinished.log"));
        path(crash, L"runtime.crash.log");
        runtime_log = CreateFileW(name, GENERIC_WRITE, FILE_SHARE_READ, 0, CREATE_ALWAYS, FILE_FLAG_OPEN_REPARSE_POINT, 0);
        incident_warning(RAW_ENABLED ? WARNING_LOG_ON : WARNING_LOG_FAILED);
    }
    crash_watch(RAW_ENABLED ? note_line : NULL, name, crash);
    free_space_watch();
    if (RAW_ENABLED) {
        GetSystemTime(&now);
        wsprintfA(started, "started %04u-%02u-%02u %02u:%02u:%02u UTC", now.wYear, now.wMonth, now.wDay, now.wHour,
                  now.wMinute, now.wSecond);
        note_text(started);
        crash_counts = note_counts;
    }
    note_version(), note_system();
    GetPrivateProfileStringW(L"language", L"text", L"english", value, 16, path(name, L"settings.ini"));
    text_saved = !lstrcmpiW(value, L"japanese");
    GetPrivateProfileStringW(L"language", L"voice", L"english", value, 16, name);
    voice_saved = !lstrcmpiW(value, L"japanese");
    all_characters = GetPrivateProfileIntW(L"display", L"all_characters", 0, name) == 1;
    long_distance = GetPrivateProfileIntW(L"display", L"long_distance", 0, name) == 1;
    fov = GetPrivateProfileIntW(L"camera", L"fov", FOV_MIN, name);
    fov = fov < FOV_MIN ? FOV_MIN : fov > FOV_MAX ? FOV_MAX : fov / FOV_STEP * FOV_STEP;
    english = !text_saved;
    SNAP(OPTIONS, text_saved, voice_saved, all_characters, long_distance, fov, 0);
    if (!startup_checks()) {
        startup_phase(PHASE_REFUSED);
        note_text("wozmod is off: it patched nothing, and the game runs as stock");
        return;
    }
    GetPrivateProfileStringW(L"display", L"fps", L"60", value, 16, name);
    for (fps_choice = FPS_CHOICES - 1; fps_choice > 0; fps_choice--)
        if (fps_rates[fps_choice] ? (u32)GetPrivateProfileIntW(L"display", L"fps", 60, name) == fps_rates[fps_choice]
                                  : !lstrcmpiW(value, L"monitor"))
            break;
    GetPrivateProfileStringW(L"display", L"vsync", L"on", value, 16, name);
    vsync = !!lstrcmpiW(value, L"off");
#ifdef ENRT_MOVING_FIX
    GetPrivateProfileStringW(L"camera", L"moving_fix", L"on", value, 16, name);
    moving_fix = !!lstrcmpiW(value, L"off");
#endif
    display_load();
    rows = 2;
    table_time(&table_stamp);
    wozmod_on = patch();
    SNAP(OPTIONS, text_saved, voice_saved, all_characters, long_distance, fov, wozmod_on);
}


#define SOUND_STREAMS 16
#define SOUND_INITIALIZE 3
#define SOUND_GET_SERVICE 14
#define SOUND_GET_BUFFER 3
#define SOUND_RELEASE_BUFFER 4

struct sound_stream {
    void *client, *render;
    BYTE *data;
    UINT32 lent;
    u32 used;
    int on;
    struct master_format format;
    struct master stage;
};

static struct sound_stream sound_streams[SOUND_STREAMS];
static struct hooks sound_hooks;

static int audio_methods(void *object, u32 slot, void *fn, u32 other, void *second)
{
    methods_begin(&sound_hooks, object);
    stage_method(object, slot, fn);
    stage_method(object, other, second);
    return methods_end();
}

/** Guards sound_streams, which the game's threads and each DirectSound device's mixer thread use. */
static CRITICAL_SECTION sound_lock;
static u32 sound_tick;
static int sound_hooked, sound_seen;

typedef HRESULT(WINAPI *sound_initialize_fn)(void *, int, DWORD, LONGLONG, LONGLONG, const WAVEFORMATEX *, const GUID *);
typedef HRESULT(WINAPI *sound_service_fn)(void *, REFIID, void **);
typedef HRESULT(WINAPI *sound_get_buffer_fn)(void *, UINT32, BYTE **);
typedef HRESULT(WINAPI *sound_release_buffer_fn)(void *, UINT32, DWORD);

static const GUID sound_iid_render = {0xF294ACFC, 0x3146, 0x4483, {0xA7, 0xBF, 0xAD, 0xDC, 0xA7, 0xC2, 0x60, 0xE2}};

static struct sound_stream *sound_of_render(const void *render)
{
    u32 i;
    for (i = 0; i < SOUND_STREAMS; i++)
        if (sound_streams[i].render == render)
            return &sound_streams[i];
    return 0;
}

/** Writes tenths as "-1.0" and returns the end of the text. */
static char *sound_tenths(char *p, int tenths)
{
    return p + wsprintfA(p, "%s%d.%d", tenths < 0 ? "-" : "", (tenths < 0 ? -tenths : tenths) / 10,
                         (tenths < 0 ? -tenths : tenths) % 10);
}

static void sound_note(const struct sound_stream *s)
{
    static const char *const kinds[] = {"", "float32", "int16", "int24", "int32"};
    if (!s->on)
        incident_warning(WARNING_STREAM);
    if (!RAW_ENABLED)
        return;
    char line[160], *p = line;
    p += wsprintfA(p, "sound: stream ");
    p += s->format.kind ? wsprintfA(p, "%s", kinds[s->format.kind]) : wsprintfA(p, "tag 0x%x %u-bit", s->format.tag,
                                                                              s->format.bits);
    p += wsprintfA(p, ", %u Hz, %u ch: ", s->format.rate, s->format.channels);
    if (!s->on) {
        wsprintfA(p, "passes through at the mix level, %s", s->format.kind ? "too many channels or too high a rate"
                                                                            : "a format the master stage does not take");
    } else {
        p += wsprintfA(p, "master on, +");
        p = sound_tenths(p, (int)(MASTER_GAIN_DB * 10 + 0.5));
        p += wsprintfA(p, " dB, limiter ");
        p = sound_tenths(p, (int)(MASTER_CEILING_DBTP * 10 - 0.5));
        p += wsprintfA(p, " dBTP, delay ");
        sound_tenths(p, (int)((s->stage.line_frames - 1) * 10000ull / s->format.rate));
        lstrcatA(line, " ms");
    }
    note_text(line);
}

static HRESULT WINAPI sound_initialize(void *client, int mode, DWORD flags, LONGLONG duration, LONGLONG period,
                                       const WAVEFORMATEX *format, const GUID *session)
{
    HRESULT hr = ((sound_initialize_fn)hook_real(&sound_hooks, client, SOUND_INITIALIZE))(client, mode, flags, duration,
                                                                                         period, format, session);
    if (SUCCEEDED(hr) && format) {
        struct sound_stream *s = sound_streams;
        u32 i;
        EnterCriticalSection(&sound_lock);
        for (i = 0; i < SOUND_STREAMS; i++) {
            struct sound_stream *t = &sound_streams[i];
            if (t->client == client) {
                s = t;
                break;
            }
            if (s->client && (!t->client || sound_tick - t->used > sound_tick - s->used))
                s = t;
        }
        s->client = client, s->render = 0, s->data = 0, s->used = sound_tick;
        s->format = master_format_of((const u8 *)format);
        s->on = s->format.kind != MASTER_NONE && master_init(&s->stage, s->format.rate, s->format.channels);
        LeaveCriticalSection(&sound_lock);
    }
    return hr;
}

static HRESULT WINAPI sound_get_buffer(void *render, UINT32 frames, BYTE **data)
{
    HRESULT hr = ((sound_get_buffer_fn)hook_real(&sound_hooks, render, SOUND_GET_BUFFER))(render, frames, data);
    struct sound_stream *s;
    EnterCriticalSection(&sound_lock);
    if ((s = sound_of_render(render)))
        s->data = SUCCEEDED(hr) && data ? *data : 0, s->lent = frames;
    LeaveCriticalSection(&sound_lock);
    return hr;
}

static HRESULT WINAPI sound_release_buffer(void *render, UINT32 frames, DWORD flags)
{
    struct sound_stream *s;
    EnterCriticalSection(&sound_lock);
    if ((s = sound_of_render(render))) {
        if (s->on && s->data && frames && frames <= s->lent)
            flags = master_release(&s->stage, &s->format, s->data, frames, flags), s->used = ++sound_tick;
        s->data = 0;
    }
    LeaveCriticalSection(&sound_lock);
    return ((sound_release_buffer_fn)hook_real(&sound_hooks, render, SOUND_RELEASE_BUFFER))(render, frames, flags);
}

static HRESULT WINAPI sound_service(void *client, REFIID riid, void **out)
{
    HRESULT hr = ((sound_service_fn)hook_real(&sound_hooks, client, SOUND_GET_SERVICE))(client, riid, out);
    if (SUCCEEDED(hr) && out && *out && IsEqualGUID(riid, &sound_iid_render)) {
        u32 i;
        EnterCriticalSection(&sound_lock);
        if (!audio_methods(*out, SOUND_GET_BUFFER, (void *)sound_get_buffer,
                           SOUND_RELEASE_BUFFER, (void *)sound_release_buffer)) {
            incident_warning(WARNING_STREAM), note_text("refused: could not hook a render client; its stream plays at the mix level");
            LeaveCriticalSection(&sound_lock);
            return hr;
        }
        for (i = 0; i < SOUND_STREAMS && sound_streams[i].client != client; i++)
            ;
        if (i < SOUND_STREAMS)
            sound_streams[i].render = *out, sound_seen = 1, sound_note(&sound_streams[i]);
        else
            incident_warning(WARNING_STREAM), note_text("sound: a stream made without the hooked Initialize plays at the mix level");
        LeaveCriticalSection(&sound_lock);
    }
    return hr;
}

#define SOUND_CALL(object, slot, type) ((type)(*(void ***)(object))[slot])

/** Hooks the audio client's shared vtables. Call it on the game's thread before the game makes its DirectSound
    (0x671D40): a stream made earlier stays unhooked. Only the first call acts. */
static void sound_attach(void)
{
    static const GUID clsid_enumerator = {0xBCDE0395, 0xE52F, 0x467C, {0x8E, 0x3D, 0xC4, 0x57, 0x92, 0x91, 0x69, 0x2E}};
    static const GUID iid_enumerator = {0xA95664D2, 0x9614, 0x4F35, {0xA7, 0x46, 0xDE, 0x8D, 0xB6, 0x36, 0x17, 0xE6}};
    static const GUID iid_client = {0x1CB9AD4C, 0xDBFA, 0x4C32, {0xB1, 0x78, 0xC2, 0xF5, 0x68, 0xA7, 0x03, 0xB2}};
    static int tried;
    void *enumerator = 0, *device = 0, *client = 0;
    HMODULE module;
    HRESULT init, hr;
    if (tried)
        return;
    tried = 1;
    InitializeCriticalSection(&sound_lock);
    init = CoInitialize(0);
    hr = CoCreateInstance(&clsid_enumerator, 0, CLSCTX_INPROC_SERVER, &iid_enumerator, &enumerator);
    if (SUCCEEDED(hr))
        hr = SOUND_CALL(enumerator, 4, HRESULT(WINAPI *)(void *, int, int, void **))(enumerator, 0, 0, &device);
    if (SUCCEEDED(hr))
        hr = SOUND_CALL(device, 3, HRESULT(WINAPI *)(void *, REFIID, DWORD, void *, void **))(device, &iid_client,
                                                                                            CLSCTX_INPROC_SERVER, 0,
                                                                                            &client);
    /* CoUninitialize unloads the DLLs COM loaded, so the one with the hooked vtable is pinned:
       https://learn.microsoft.com/en-us/windows/win32/api/combaseapi/nf-combaseapi-couninitialize */
    if (SUCCEEDED(hr)
        && GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
                              (LPCWSTR)*(void **)client, &module)
        && audio_methods(client, SOUND_INITIALIZE, (void *)sound_initialize, SOUND_GET_SERVICE, (void *)sound_service))
        sound_hooked = 1, note_text("sound: master stage hooked on the audio client");
    else
        incident_warning(WARNING_AUDIO), note_value("refused: sound: no audio client to hook; the game plays at the mix level", (u32)hr);
    if (client)
        SOUND_CALL(client, UNKNOWN_RELEASE, ULONG(WINAPI *)(void *))(client);
    if (device)
        SOUND_CALL(device, UNKNOWN_RELEASE, ULONG(WINAPI *)(void *))(device);
    if (enumerator)
        SOUND_CALL(enumerator, UNKNOWN_RELEASE, ULONG(WINAPI *)(void *))(enumerator);
    if (SUCCEEDED(init))
        CoUninitialize();
}


static void *(WINAPI *system_create)(UINT);

/** Loads Windows' own d3d9.dll. Call it from DllMain after startup checks: stock has that DLL loaded from its start,
    and capture tools look for it when the window shows (0x5CBFA0), before the first Direct3DCreate9 (0x5CA860). */
static void system_load(void)
{
    WCHAR name[MAX_PATH];
    UINT n = GetSystemDirectoryW(name, MAX_PATH - 10);
    HMODULE system = NULL;
    if (n && n < MAX_PATH - 10) {
        lstrcpyW(name + n, L"\\d3d9.dll");
        if ((system = LoadLibraryW(name)))
            incident_module(3, system),
            system_create = (void *(WINAPI *)(UINT))GetProcAddress(system, "Direct3DCreate9");
    }
    if (!system_create) {
        DWORD error = n >= MAX_PATH - 10 ? ERROR_INSUFFICIENT_BUFFER : GetLastError();
        graphics_failure(error, system ? WARNING_GRAPHICS_API : WARNING_GRAPHICS);
        note_value("refused: Windows' own d3d9.dll did not load", error);
    }
}

__declspec(dllexport) void *WINAPI Direct3DCreate9(UINT version)
{
    void *d3d;
    private_offer();
    if (wozmod_on)
        sound_attach();
    d3d = system_create ? system_create(version) : 0;
    if (d3d && wozmod_on)
        hook_slot(d3d, D3D_CREATE_DEVICE, (void *)create_device);
    return d3d;
}

__declspec(dllexport) int WINAPI D3DPERF_BeginEvent(DWORD colour, LPCWSTR name)
{
    (void)colour, (void)name;
    return 0;
}

__declspec(dllexport) int WINAPI D3DPERF_EndEvent(void)
{
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE self, DWORD reason, LPVOID reserved)
{
    if (reason == DLL_PROCESS_DETACH && RAW_ENABLED)
        note_counts();
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(self);
        install(self);
        system_load();
    }
    if (reason == DLL_PROCESS_DETACH)
        battle_end("left", 0);
    if (reason == DLL_PROCESS_DETACH && sound_hooked && !sound_seen)
        incident_warning(WARNING_STREAM), note_text("sound: no stream came through the hooked audio client; the game played at the mix level");
    if (reason == DLL_PROCESS_DETACH) {
        char line[96];
        if (RAW_ENABLED && free_space_line(line))
            note_text(line);
        incident_close(reserved ? 2 : 1);
        note_value(EXIT_LINE, reserved ? 2 : 1);
    }
    return TRUE;
}
