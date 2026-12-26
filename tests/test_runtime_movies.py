"""Story Mode credits dispatch: the C helpers in runtime/english_runtime.c compiled and run under Wine."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
RUNTIME = REPO / "runtime"
MINGW_WINE = pytest.mark.linux_only("C credits dispatch helpers compiled with MinGW and run under Wine on Linux")


def _extract_credits_c(source: str) -> str:
    start = source.index("static const WCHAR *story_credits_file;")
    end = source.index("\n}\n", source.index("static void movie_path(WCHAR *movie)", start)) + 3
    body = source[start:end]
    body = body.replace("((void (*)(void))0x514150)()", "stub_stop_bgm()")
    body = body.replace("((void (*)(u32))0x514520)(0x1b)", "stub_play_movie(0x1b)")
    body = body.replace("((void (*)(void))0x5D9920)()", "stub_pump()")
    return body


@MINGW_WINE
def test_story_mode_credits_dispatch_positive_and_negative_controls(tmp_path: Path) -> None:
    """Bug: WO1 stage 8 skips credits (stock 0x47C3F0 returns 0), WO2 stage 8 swaps the wrong stage or fails to
    swap, Orochi stage 8 or Gallery/Dream Mode gets WO2 credits, Japanese text mode swaps or adds WO1 credits,
    missing donor files stop BGM or swap to a nonexistent path, or a credits override leaks to another movie."""
    source = (RUNTIME / "english_runtime.c").read_text(encoding="utf-8")
    credits_c = _extract_credits_c(source)
    assert re.search(r"story_credits_select\s*\(", credits_c)
    assert re.search(r"story_wo1_credits\s*\(", credits_c)

    harness = f"""
#include <stdio.h>
#include <stdint.h>
#include <windows.h>

typedef uint32_t u32;
static WCHAR root[MAX_PATH];
static int english = 1, voice_saved = 0;
static int bgm_stops, movie_plays, pumps;
static u32 last_movie_id, report_movie, report_route;
#define EVENT(kind, id, route) (report_movie = (id), report_route = (route))
static WCHAR last_movie_path[MAX_PATH];

static WCHAR *path(WCHAR *out, const WCHAR *rel)
{{
    lstrcpyW(out, root);
    lstrcatW(out, rel);
    return out;
}}

static void note_text(const char *s) {{ (void)s; }}
static void movie_path(WCHAR *movie);

static void stub_stop_bgm(void) {{ bgm_stops++; }}
static void stub_pump(void) {{ pumps++; }}
static void stub_play_movie(u32 id)
{{
    movie_plays++;
    last_movie_id = id;
    lstrcpyW(last_movie_path, L"./movie/movie027.wmv");
    movie_path(last_movie_path);
}}

{credits_c}

static void reset(void)
{{
    bgm_stops = movie_plays = pumps = 0;
    last_movie_id = 0;
    last_movie_path[0] = 0;
    story_credits_file = 0;
}}

static void write_file(const WCHAR *rel)
{{
    WCHAR full[MAX_PATH];
    HANDLE h = CreateFileW(path(full, rel), GENERIC_WRITE, 0, 0, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, 0);
    if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
}}

static void del_file(const WCHAR *rel)
{{
    WCHAR full[MAX_PATH];
    DeleteFileW(path(full, rel));
}}

static int fail = 0;
static void check_w(const char *name, const WCHAR *got, const WCHAR *want)
{{
    if (lstrcmpW(got, want) != 0) {{
        printf("FAIL %s: got %ls want %ls\\n", name, got, want);
        fail = 1;
    }}
}}
static void check_i(const char *name, int got, int want)
{{
    if (got != want) {{
        printf("FAIL %s: got %d want %d\\n", name, got, want);
        fail = 1;
    }}
}}

int main(void)
{{
    WCHAR dir[MAX_PATH], buf[MAX_PATH];
    u32 wo1[] = {{128, 129, 130, 131}};
    u32 wo2[] = {{7, 15, 23, 31}};
    int i;

    GetCurrentDirectoryW(MAX_PATH, dir);
    lstrcpyW(root, dir);
    lstrcatW(root, L"\\\\wozmod\\\\");
    CreateDirectoryW(L"wozmod", 0);
    CreateDirectoryW(L"wozmod\\\\movie", 0);
    CreateDirectoryW(L"wozmod\\\\movie\\\\text", 0);
    CreateDirectoryW(L"wozmod\\\\movie\\\\voice", 0);

    write_file(L"movie\\\\text\\\\movie027_wo1.wmv");
    write_file(L"movie\\\\text\\\\movie027_wo2.wmv");
    /* Poison voice/ to prove override never reads from voice/. */
    write_file(L"movie\\\\voice\\\\movie027_wo2.wmv");

    /* Positive: all four WO1 final stages play movie027_wo1.wmv with English text on. */
    for (i = 0; i < 4; i++) {{
        reset();
        english = 1;
        story_wo1_credits(wo1[i]);
        check_i("wo1 bgm", bgm_stops, 1);
        check_i("wo1 play", movie_plays, 1);
        check_i("wo1 id", (int)last_movie_id, 0x1b);
        check_i("wo1 pumps", pumps, 2);
        check_w("wo1 path", last_movie_path, L"./wozmod/movie/text/movie027_wo1.wmv");
    }}

    /* Negative: WO1 with English text off or non-final stage does nothing. */
    reset();
    english = 0;
    story_wo1_credits(130);
    check_i("wo1 ja play", movie_plays, 0);
    check_i("wo1 ja bgm", bgm_stops, 0);

    reset();
    english = 1;
    story_wo1_credits(107);
    check_i("wo1 nonfinal play", movie_plays, 0);

    /* Negative: WO1 with donor file missing does not stop BGM or play stock credits. */
    del_file(L"movie\\\\text\\\\movie027_wo1.wmv");
    reset();
    english = 1;
    story_wo1_credits(128);
    check_i("wo1 missing bgm", bgm_stops, 0);
    check_i("wo1 missing play", movie_plays, 0);
    write_file(L"movie\\\\text\\\\movie027_wo1.wmv");

    /* Positive: all four WO2 final stages redirect movie027 (and _s) to text/movie027_wo2.wmv. */
    for (i = 0; i < 4; i++) {{
        reset();
        english = 1;
        voice_saved = 0;
        story_credits_select(wo2[i], 1);
        lstrcpyW(buf, i == 0 ? L"./movie/movie027_s.wmv" : L"./movie/movie027.wmv");
        movie_path(buf);
        check_i("report movie", report_movie, 27);
        check_i("report text route", report_route, 1);
        check_w("wo2 path", buf, L"./wozmod/movie/text/movie027_wo2.wmv");
    }}

    /* Negative: Orochi final stage (39) stays stock movie027.wmv. */
    reset();
    english = 1;
    story_credits_select(39, 1);
    lstrcpyW(buf, L"./movie/movie027.wmv");
    movie_path(buf);
    check_w("orochi stock", buf, L"./movie/movie027.wmv");

    /* Negative: English text off stays stock movie027.wmv. */
    reset();
    english = 0;
    story_credits_select(7, 1);
    lstrcpyW(buf, L"./movie/movie027.wmv");
    movie_path(buf);
    check_w("wo2 ja stock", buf, L"./movie/movie027.wmv");

    /* Negative: play=0 does not set override. */
    reset();
    english = 1;
    story_credits_select(7, 0);
    lstrcpyW(buf, L"./movie/movie027.wmv");
    movie_path(buf);
    check_w("wo2 play0 stock", buf, L"./movie/movie027.wmv");

    /* Negative: Gallery / Dream Mode (no hook call) stays stock movie027.wmv. */
    reset();
    english = 1;
    lstrcpyW(buf, L"./movie/movie027.wmv");
    movie_path(buf);
    check_w("gallery stock", buf, L"./movie/movie027.wmv");

    /* Negative: missing WO2 donor file stays stock movie027.wmv (never falls back to voice/). */
    del_file(L"movie\\\\text\\\\movie027_wo2.wmv");
    reset();
    english = 1;
    voice_saved = 0;
    story_credits_select(15, 1);
    lstrcpyW(buf, L"./movie/movie027.wmv");
    movie_path(buf);
    check_w("wo2 missing stock", buf, L"./movie/movie027.wmv");
    write_file(L"movie\\\\text\\\\movie027_wo2.wmv");

    /* Negative: override does not affect another movie and is consumed immediately. */
    reset();
    english = 1;
    story_credits_select(23, 1);
    lstrcpyW(buf, L"./movie/movie004.wmv");
    movie_path(buf);
    check_w("other movie unchanged", buf, L"./movie/movie004.wmv");
    lstrcpyW(buf, L"./movie/movie027.wmv");
    movie_path(buf);
    check_w("override consumed", buf, L"./movie/movie027.wmv");

    return fail;
}}
"""
    c_file = tmp_path / "credits_probe.c"
    exe = tmp_path / "credits_probe.exe"
    c_file.write_text(harness, encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=gnu11", "-O1", "-w", str(c_file), "-o", str(exe)], check=True)
    result = subprocess.run(["wine", str(exe)], cwd=tmp_path, capture_output=True, encoding="utf-8",
                            errors="replace", check=False)
    assert result.returncode == 0, result.stdout + result.stderr
