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
    p = battle_count(battle_put(battle_count(p, out_w, 1), "x"), out_h, 1);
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

/** Marks the end of work and the start of Present. 0x5CA347 calls Present before the wait at 0x5CA3D0. */
static void battle_ready(struct battle_present *p)
{
    p->ready = 0;
    if (!battle.open)
        return;
    p->waited = LIMITER_WAITED;
    p->ready = p->entered = battle_counter();
    long long due = tr_submit_at(tr.rate, smooth_pacing, vsync, battle.hz, p->waited, p->ready);
    while (p->entered < due) {
        Sleep(0);
        p->entered = battle_counter();
    }
}

/** Call after the Present that follows battle_ready. */
static void battle_presented(struct battle_present *p)
{
    char line[200];
    u32 length;
    if (!battle.open || !p->ready)
        return;
    p->returned = battle_counter();
    p->rate = tr.rate, p->ticks = tr.ticks, p->men = distant_enabled ? distant_men : 0;
    p->playing = SCENE == 2 && !(BATTLE_FLAGS & EVENT_SCENE_ON);
    length = battle_frame(&battle, p);
    if (!length)
        return;
#ifdef WOZMOD_INCIDENT_H
    EVENT(STALL, battle.stage, length);
#endif
    battle_stall(&battle, p, length, line);
    note_text(line);
}

#ifdef WOZMOD_INCIDENT_H
struct pose_sample {
    u32 action, actor, ready, seen;
};
static struct pose_sample pending_pose[2];

static void incident_pass(void)
{
    static u32 before = ~0u, last_stage = ~0u, active[2], last_tick;
    u32 scene = SCENE, mode = *(volatile u32 *)0x801A98;
    u32 stage = battle.open ? battle.stage : ~0u;
    u32 now = GetTickCount();
    int changed = scene != before || stage != last_stage;
    if (changed) {
        EVENT(SCENE_CHANGE, before, scene, mode, stage);
        before = scene;
        last_stage = stage;
    }
    if (battle.open) {
        const volatile u32 *team = (const volatile u32 *)0x801ABC;
        if (changed || active[0] != team[30] || active[1] != team[78]) {
            active[0] = team[30];
            active[1] = team[78];
            SNAP(TEAM, stage, team[0], team[10], team[20], active[0], team[48], team[58], team[68], active[1]);
            EVENT(SWITCH_ACTOR, stage, active[0], active[1], tr.ticks);
            changed = 1;
        }
    }
    for (u32 i = 0; i < 2; i++) {
        static struct pose_sample previous[2];
        struct pose_sample pose = pending_pose[i];
        pending_pose[i].seen = 0;
        if (changed)
            previous[i].seen = 0;
        if (battle.open && pose.seen && memcmp(&pose, previous + i, sizeof pose)) {
            EVENT(ACTION, i + 1, pose.action, pose.actor, pose.ready, tr.ticks);
            previous[i] = pose;
        }
    }
    if (!changed && now - last_tick < 1000)
        return;
    last_tick = now;
    SNAP(STATE, scene, mode, stage, tr.ticks, pad_last ? pad_last_family : 0, BGM_OPTION, SE_OPTION,
         history_count, free_space_least, free_space_block);
    SNAP(DISPLAY, out_w, out_h, display_mode, fps_rates[fps_choice], tr.rate, vsync, GRAPHICS_QUALITY,
         distant_enabled, FOG_LEVEL, CHARACTER_LEVEL);
    if (battle.open) {
        u32 squads = 0;
        for (unsigned i = 0; i < SQUADS; i++)
            squads += !!(SQUAD_FLAGS(SQUAD(i)) & SQUAD_ON_FIELD);
        SNAP(PERFORMANCE, stage, battle.frame.count, battle.frame.worst_us, battle.work.worst_us,
             battle.present.worst_us, battle.late, battle.stalls, battle.most_men,
             (DWORD)((battle_counter() - battle.began) / battle.hz), squads, free_units(), POOL_END - POOL_FIRST);
    }
}
#endif
