"""The log's lines on a battle's frame rate (runtime/battle_log.h), and when they are written (runtime/battle_watch.h)."""

from __future__ import annotations

import ctypes
import math
import os
import random
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
HZ = 10_000_000


@pytest.fixture(scope="module")
def log(c_library):
    library = c_library("battle_log", r'''
#include "battle_log.h"
unsigned within(const unsigned *us, unsigned count, unsigned percent)
{
    static struct battle_times t;
    memset(&t, 0, sizeof t);
    for (unsigned i = 0; i < count; i++)
        battle_time(&t, us[i]);
    return battle_within(&t, percent);
}
static struct battle_log b;
static char out[1000], stalled[200], *at;
static void line(const char *text) { at = battle_put(battle_put(at, text), "\n"); }
void open_at(long long now) { battle_open(&b, 135, 60, now, 10000000); }
unsigned frame(long long waited, long long ready, long long entered, long long returned, unsigned ticks,
               unsigned men, int playing)
{
    struct battle_present p = {waited, ready, entered, returned, playing ? 240 : 60, ticks, men, playing};
    unsigned length = battle_frame(&b, &p);
    if (length)
        battle_stall(&b, &p, length, stalled);
    return length;
}
const char *stall_line(void) { return stalled; }
void fill(unsigned count, unsigned us)
{
    b.late = b.ticks = b.stalls = b.most_men = count, b.counted = 1LL << 50;
    b.work.count = b.present.count = b.frame.count = count;
    b.work.worst_us = b.present.worst_us = b.frame.worst_us = us;
}
const char *summary(long long now)
{
    at = out;
    battle_summary(&b, "crashed", now, 451, 41, line);
    return out;
}
''')
    library.summary.restype = library.stall_line.restype = ctypes.c_char_p
    library.summary.argtypes = library.open_at.argtypes = [ctypes.c_longlong]
    library.frame.argtypes = [ctypes.c_longlong] * 4 + [ctypes.c_uint] * 2 + [ctypes.c_int]
    return library


def test_a_percentile_is_the_nearest_rank_rounded_up_to_the_tables_step(log) -> None:
    """Bugs: a time on a step's edge counts in the next step (100 us reads 0.2 ms), the rank is off by one, 100 ms or
    more is written past the table or reads as 100 ms, or an empty battle reads the table's end."""
    rng = random.Random(1)
    cases = [[], [0], [1], [100], [101], [99_999], [100_000], [100_001], [3_999_999_999], [100] * 99 + [200],
             [100] * 98 + [200] * 2, [100] * 5 + [100_001] * 95, [rng.randrange(120_000) for _ in range(997)]]
    wrong = []
    for times in cases:
        for percent in (50, 95, 99):
            rank = math.ceil(len(times) * percent / 100)
            want = sorted(times)[rank - 1] if times else 0
            want = math.ceil((max(times) if want > 100_000 else want) / 100)
            got = log.within((ctypes.c_uint * len(times))(*times), len(times), percent)
            if got != want:
                wrong.append((times[:3], len(times), percent, got, want))
    assert not wrong


class Play:
    """Frames of a battle on a made clock, in milliseconds: wait in the frame limiter, work, then Present."""

    def __init__(self, log) -> None:
        self.log, self.now, self.ticks, self.stalls = log, 5 * HZ, 0, []
        log.open_at(self.now)

    def frames(self, count: int, wait: float, work: float, present: float, *, ticks: int = 1, men: int = 0,
               playing: bool = True, before_present: float = 0) -> None:
        for _ in range(count):
            waited = self.now + round(wait * HZ / 1000)
            ready = waited + round(work * HZ / 1000)
            entered = ready + round(before_present * HZ / 1000)
            self.now = entered + round(present * HZ / 1000)
            self.ticks += ticks
            if length := self.log.frame(waited, ready, entered, self.now, self.ticks, men, playing):
                self.stalls.append(length)

    def lines(self) -> list[str]:
        return self.log.summary(self.now).decode().splitlines()


def test_only_play_is_counted_and_the_limiters_wait_is_not_work(log) -> None:
    """Bugs: the limiter's wait counts as work or as Present, a frame on time counts as late, the second after the
    start or a pause is counted, a pause, a scene or a movie (no ticks) is, or FPS divides by the time with them in."""
    play = Play(log)
    second_at_100_fps = 100, 0, 9, 1
    play.frames(*second_at_100_fps)
    play.frames(1000, 0.25, 2.5, 0.5, men=296, before_present=0.75)
    play.frames(20, 1, 5, 0)
    play.frames(3, 0, 700, 1, men=999, playing=False)
    play.frames(*second_at_100_fps, men=999)
    play.frames(980, 1, 2.5, 0.5, ticks=2)
    assert play.lines() == [
        "battle: stage 135 crashed at 00:07:31, counted 0m08s of 0m12s, 2000 frames, 248.7 FPS of 240, work late 1.0%",
        "battle: work ms p50 2.5 p95 2.5 p99 2.5 worst 5.0, Present ms p50 0.5 p95 0.5 p99 0.5 worst 0.5",
        "battle: frame ms p50 4.0 p95 4.0 p99 4.0 worst 6.0, stalls 0, ticks a frame 1.49, most distant men 296, threads 41"]
    movie = Play(log)
    movie.frames(100, 0, 9, 1)
    movie.frames(500, 0, 9, 1, ticks=0)
    assert " 0m00s of 0m06s, 25 frames" in movie.lines()[0]


def test_a_battle_left_from_the_pause_menu_names_the_rate_it_was_played_at(log) -> None:
    """Bug: the pause's own 60 replaces the battle's rate, so a battle at 240 reads as one that beat its 60."""
    play = Play(log)
    play.frames(300, 0, 9, 1)
    play.frames(10, 0, 16, 1, playing=False)
    assert " FPS of 240, " in play.lines()[0]


def test_the_second_after_a_long_load_is_not_counted(log) -> None:
    """Bug: the first second runs out inside one long load, so the frames right after it count."""
    play = Play(log)
    play.frames(1, 0, 3_000, 0)
    play.frames(99, 0, 9, 1)
    assert play.lines()[0].endswith(", 0 frames")


def test_a_battle_with_no_counted_frame_is_one_line(log) -> None:
    """Bug: a battle left in its first second divides by no frames or no time, which ends the game."""
    play = Play(log)
    play.frames(3, 1, 2, 0)
    assert play.lines() == ["battle: stage 135 crashed at 00:07:31, counted 0m00s of 0m00s, 0 frames"]


def test_a_stall_is_a_frame_above_50_ms_logged_twenty_times_and_a_freeze_is_not_counted(log) -> None:
    """Bugs: a 50 ms frame is a stall, the 21st is written too or drops out of the count, a frame spent with the game
    out of focus ends up in the frame rate, or a stall reads the previous frame's length."""
    play = Play(log)
    play.frames(100, 0, 9, 1)
    play.frames(1, 1, 48, 1)
    assert not play.stalls
    play.frames(1, 1, 60, 2)
    assert (play.stalls, log.stall_line()) == ([63_000], b"stall: 63 ms, work 60 Present 2, stage 135, 0m01s")
    play.frames(1, 0, 2_500, 0)
    play.frames(100, 0, 9, 1)
    play.frames(30, 0, 60, 0)
    first, _, last = play.lines()
    assert (len(play.stalls), " 32 frames, " in first, ", stalls 32, " in last, "worst 63.0" in last) == (20, True, True, True)


def test_no_line_is_longer_than_the_log_takes(log) -> None:
    """Bug: a long session's line passes the 140 characters note_line keeps, and loses its last figures."""
    log.open_at(0)
    log.fill(43_000_000, 1_999_999)
    lines = log.summary(HZ * 60 * 6000).decode().splitlines()
    assert len(lines) == 3 and max(map(len, lines)) <= 140, lines


PROGRAM = r"""
#include <windows.h>
#include <stdio.h>
typedef unsigned int u32; typedef unsigned short u16; typedef unsigned char u8;
static void note_line(const char *s, const u32 *value)
{
    if (value) printf("%s 0x%08x\n", s, *value); else puts(s);
    fflush(stdout);
}
#define note_text(s) note_line(s, 0)
#include "crash_log.h"
#include "battle_log.h"
#include "crowd.h"
#include "true_rate.h"
#define SCENE (*(volatile u32 *)0x7C8518)
#define SCRIPT_STAGE (*(volatile u32 *)0x801AA0)
#define BATTLE_FLAGS (*(volatile u32 *)0x801AA8)
#define EVENT_SCENE_ON 0x8000000
#define GRAPHICS_QUALITY (*(u8 *)0x801528)
#define FOG_LEVEL (*(u8 *)0x801527)
#define SCREEN_W 1920
#define SCREEN_H 1080
#define out_w 3840
#define out_h 2160
enum { FULLSCREEN, WINDOWED, BORDERLESS };
static u32 fps_rates[] = {60, 144, 0}, fps_choice = 1, vsync, present_windowed = 1, display_mode = BORDERLESS;
static int distant_enabled = 1, long_distance, distant_men, smooth_pacing;
static struct tr_clock tr;
#include "battle_watch.h"
static u8 game[0x480000];
static void pass(u32 scene, u32 wait, u32 ms)
{
    struct battle_present frame;
    LARGE_INTEGER now;
    SCENE = scene;
    battle_pass();
    Sleep(wait);
    QueryPerformanceCounter(&now);
    *(long long *)0x7A4710 = now.QuadPart;
    Sleep(ms);
    battle_ready(&frame);
    tr_tick(&tr), distant_men = 296;
    battle_presented(&frame);
}
static LONG WINAPI quit(EXCEPTION_POINTERS *e) { (void)e; ExitProcess(3); }
int main(int argc, char **argv)
{
    u32 i;
    if ((u32)game > 0x7A4710 || (u32)game + sizeof game < 0x801B00)
        return puts("no place for the game's memory"), 1;
    SetUnhandledExceptionFilter(quit);
    crash_watch(note_line, L"none.log", L"none.crash.log");
    tr_set_rate(&tr, 144);
    SCRIPT_STAGE = 135, GRAPHICS_QUALITY = 3;
    pass(1, 0, 1);
    for (i = 0; i < 1500; i++)
        pass(i == 5 ? 7 : i == 6 ? 6 : 2, 0, 1);
    pass(2, 40, 70);
    if (argc > 1)
        RaiseException(EXCEPTION_ACCESS_VIOLATION, 0, 0, NULL);
    pass(3, 0, 1), pass(1, 0, 1);
    SCRIPT_STAGE = 45, distant_enabled = 0;
    SCENE = 2, battle_pass();
    if (distant_men)
        puts("battle: keeps the last one's men");
    battle_end("left", 0);
    battle_crashed(), battle_pass();
    return 0;
}
"""


@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_a_battle_is_logged_when_it_starts_ends_crashes_and_is_left(tmp_path: Path, wine_prefix) -> None:
    """Bugs: a 4K battle logs the 1080p layout size, a pause or event scene ends the battle, figures carry into the
    next one, a crash loses the figures or starts a new battle, or a wrong limiter stamp counts the wait as work."""
    for tool in ("i686-w64-mingw32-gcc", "wine"):
        if not shutil.which(tool):
            pytest.skip(f"{tool} absent")
    (tmp_path / "battle.c").write_text(PROGRAM, encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=c11", "-O2", "-Wall", "-Werror", "-Wno-unused-function", "-I", str(RUNTIME),
                    str(tmp_path / "battle.c"), "-o", str(tmp_path / "battle.exe"), "-static-libgcc",
                    "-Wl,--disable-dynamicbase,--image-base,0x400000"], check=True)
    env = wine_prefix()

    stalls = []

    def run(*args: str) -> list[str]:
        done = subprocess.run(["wine", str(tmp_path / "battle.exe"), *args], cwd=tmp_path, env=env,
                              capture_output=True, timeout=60)
        lines = [l for l in done.stdout.decode().splitlines() if l.startswith(("battle:", "stall:", "no place", "crash: ex"))]
        print("\n".join(lines))
        assert any("3840x2160 borderless" in line for line in lines)
        stalls.append([int(n) for n in re.findall(r"\d+", next(l for l in reversed(lines) if l.startswith("stall:")))])
        return [re.sub(r"\d+(\.\d+)?", "#", l) for l in lines]

    start = ["battle: stage # starts at #:#:#, FRAME RATE # runs at #, VSYNC OFF, #x# borderless",
             "battle: quality CUSTOM, FULL+ soldiers ON, FULL+ distance OFF, shadows ON, bloom ON, shaders HIGH"]
    figures = ["battle: work ms p# # p# # p# # worst #, Present ms p# # p# # p# # worst #",
               "battle: frame ms p# # p# # p# # worst #, stalls #, ticks a frame #, most distant men #"]
    stall = "stall: # ms, work # Present #, stage #, #m#s"
    head = "battle: stage # {} at #:#:#, counted #m#s of #m#s, # frames"
    ended = head.format("ended") + ", # FPS of #, work late #%"
    played = run()
    assert [l for l in played if l != stall] == [
        *start, ended, figures[0], figures[1] + ", threads #",
        start[0], start[1].replace("soldiers ON", "soldiers OFF"), head.format("left")]
    crashed = run("crash")
    assert [l for l in crashed if l != stall] == [
        *start, "crash: exception #xc#", ended.replace("ended", "crashed"), *figures]
    assert all(length - work >= 39 and work >= 69 for length, work, *_ in stalls), stalls
