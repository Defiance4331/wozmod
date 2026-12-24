#include <tlhelp32.h>

static struct battle_log battle;
static int battle_none_follow;

/** When the frame limiter's last wait ended, on QueryPerformanceCounter's clock (0x5CA3FC). */
#define LIMITER_WAITED (*(const volatile long long *)0x7A4710)

static long long battle_counter(void)
{
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    return now.QuadPart;
}

static long long battle_time_now(void)
{
    return battle.open ? battle_counter() : 0;
}

static u32 battle_up_seconds(void)
{
    ULARGE_INTEGER now = {{0}}, made = {{0}};
    FILETIME n, m, ended, kernel, user;
    if (!GetProcessTimes(GetCurrentProcess(), &m, &ended, &kernel, &user))
        return 0;
    GetSystemTimeAsFileTime(&n);
    now.LowPart = n.dwLowDateTime, now.HighPart = n.dwHighDateTime;
    made.LowPart = m.dwLowDateTime, made.HighPart = m.dwHighDateTime;
    return now.QuadPart > made.QuadPart ? (u32)((now.QuadPart - made.QuadPart) / 10000000) : 0;
}

static u32 battle_threads(void)
{
    HANDLE all = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
    THREADENTRY32 t = {sizeof t};
    DWORD self = GetCurrentProcessId();
    u32 count = 0;
    if (all == INVALID_HANDLE_VALUE)
        return 0;
    for (BOOL more = Thread32First(all, &t); more; more = Thread32Next(all, &t))
        count += t.th32OwnerProcessID == self;
    CloseHandle(all);
    return count;
}

static void battle_note(const char *line)
{
    note_text(line);
}

/** Logs the battle's figures once, whichever threads call it and even when writing them faults. */
static void battle_end(const char *how, u32 threads)
{
    if (__atomic_exchange_n(&battle.open, 0, __ATOMIC_SEQ_CST))
        battle_summary(&battle, how, battle_counter(), battle_up_seconds(), threads, battle_note);
}

static void battle_crashed(void)
{
    battle_none_follow = 1;
    battle_end("crashed", 0);
}
static void (*crash_battle)(void) = battle_crashed;

static void battle_begin(void)
{
    static const char *const level[] = {"HIGH", "MEDIUM", "LOW", "CUSTOM"};
    static const char *const on[] = {"OFF", "ON"};
    char line[200], *p;
    LARGE_INTEGER hz;
    u32 asked = fps_rates[fps_choice], flags = *(const volatile u32 *)0x801AA8;
    QueryPerformanceFrequency(&hz);
    distant_men = 0;
    battle_open(&battle, SCRIPT_STAGE, tr.rate, battle_counter(), hz.QuadPart);
    p = battle_clock(battle_put(battle_count(battle_put(line, "battle: stage "), battle.stage, 1), " starts at "),
                     battle_up_seconds());
    p = battle_put(p, ", FRAME RATE ");
    p = asked ? battle_count(p, asked, 1) : battle_put(p, "MONITOR");
    p = battle_count(battle_put(p, " runs at "), tr.rate, 1);
    p = battle_put(battle_put(battle_put(p, ", VSYNC "), on[vsync]), ", ");
    p = battle_count(battle_put(battle_count(p, SCREEN_W, 1), "x"), SCREEN_H, 1);
    battle_put(p, !present_windowed ? " full screen" : display_mode == BORDERLESS ? " borderless" : " window");
    note_text(line);
    /* Rising levels lower the picture, so 0 is HIGH or ON: the presets at 0x79E410, and 0x56D660, whose level 2 of the
       shaders switches shadows and bloom off by a 1. */
    p = battle_put(battle_put(line, "battle: quality "), level[GRAPHICS_QUALITY & 3]);
    p = battle_put(battle_put(p, ", FULL+ soldiers "), on[!!distant_enabled]);
    p = battle_put(battle_put(p, ", FULL+ distance "),
                   on[crowd_selected(GRAPHICS_QUALITY, FOG_LEVEL, long_distance, flags)]);
    p = battle_put(battle_put(p, ", shadows "), on[!*(const volatile u8 *)0x80152C]);
    p = battle_put(battle_put(p, ", bloom "), on[!*(const volatile u8 *)0x801530]);
    battle_put(battle_put(p, ", shaders "), level[*(const volatile u8 *)0x801531 & 3]);
    note_text(line);
}

/** Opens and ends the log of a battle. Call once a pass, after tr_pump. */
/* Scene 2 is the battle, 6 its event scenes and 7 its pause; every other scene leaves it (0x401545). */
static void battle_pass(void)
{
    u32 scene = SCENE;
    if (battle.open && ((scene != 2 && scene != 6 && scene != 7) || SCRIPT_STAGE != battle.stage))
        battle_end("ended", battle_threads());
    if (!battle.open && scene == 2 && !battle_none_follow)
        battle_begin();
}

/** Call after each Present with battle_time_now from before and after it. */
static void battle_presented(long long entered, long long returned)
{
    struct battle_present p = {LIMITER_WAITED, entered, returned, tr.rate, tr.ticks, distant_enabled ? distant_men : 0,
                               SCENE == 2 && !(BATTLE_FLAGS & EVENT_SCENE_ON)};
    char line[200];
    u32 length;
    if (!battle.open || !entered)
        return;
    length = battle_frame(&battle, &p);
    if (!length)
        return;
    battle_stall(&battle, &p, length, line);
    note_text(line);
}
