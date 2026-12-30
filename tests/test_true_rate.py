"""The true frame rate: the 60 Hz phase, the constant transforms and thunks (runtime/true_rate.h), and the site
catalogue (data/true_rate/) against the stock executable."""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from synthetic import pe_image
from wozmod.runtime import layout, true_rate

GLUE = r'''
#include "true_rate.h"
static struct tr_clock c;
void set_rate(unsigned int n) { tr_set_rate(&c, n); }
unsigned int tick(void) { tr_tick(&c); return c.tick60; }
unsigned int frame(double seconds) { tr_frame(&c, seconds); return c.frame60; }
unsigned int skipped(void) { tr_skipped(&c); return c.frame60; }
float frame_dt(void) { return c.frame_dt; }
void repeat(void) { tr_repeat(&c); }
unsigned int whole_tick(void) { tr_whole_tick(&c); return c.tick60; }
float step(void) { return c.step; }
double transform(int kind, double x, double s) { return tr_transform(kind, x, s); }
unsigned int gate(unsigned char *out, unsigned int at, const unsigned char *code, const unsigned char *alt,
                  unsigned int back, const unsigned int *sym, unsigned int syms)
{ return tr_gate(out, at, TR_SYM_TICK60, code, alt, back, sym, syms); }
void window(unsigned int k, unsigned int *n, unsigned int *once) { tr_window(&c, k); *n = c.n; *once = c.once; }
unsigned int patch(unsigned char *out, unsigned int at, const unsigned char *code, unsigned int back,
                   const unsigned int *sym, unsigned int syms)
{ return tr_patch(out, at, code, back, sym, syms); }
static struct tr_touch t;
void touch_clear(void) { tr_touch_clear(&t); }
void touch_swap(void) { t.clock++; }
unsigned int touch(unsigned int rate, unsigned int slot, unsigned int i) { return tr_touch(&t, rate, slot, i); }
static struct tr_press pr;
void press_clear(void) { tr_press_clear(&pr); }
void press_keep(unsigned int p0, unsigned int p1) { tr_press_keep(&pr, p0, p1); }
void press_tick(void) { tr_press_tick(&pr); }
unsigned int press_due(unsigned int player) { return pr.due[player]; }
'''

RATES = (60, 100, 120, 144, 165, 180, 240)


@pytest.fixture(scope="module")
def clock(c_library):
    lib = c_library("true_rate", GLUE)
    lib.step.restype = ctypes.c_float
    lib.transform.restype = ctypes.c_double
    lib.transform.argtypes = [ctypes.c_int, ctypes.c_double, ctypes.c_double]
    lib.frame.argtypes = [ctypes.c_double]
    lib.frame_dt.restype = ctypes.c_float
    return lib


def test_only_early_unsynced_frames_at_240_or_more_can_wait_before_present(c_library):
    """Regression: even the early 240+ frames once eligible for pacing must reach Present on the first clock read."""
    watch = (layout.C_SOURCE.parent / "battle_watch.h").read_text(encoding="utf-8")
    counter = watch[watch.index("static long long battle_counter("):watch.index("static u32 battle_up_seconds(")]
    probe = c_library("submit", r"""
typedef struct { long long QuadPart; } LARGE_INTEGER;
static struct { int open; } battle;
static long long now;
static void QueryPerformanceCounter(LARGE_INTEGER *sample) { sample->QuadPart = now++; }
""" + counter + r"""
long long submit(int playing, long long ready)
{
    battle.open = playing;
    now = ready;
    long long entered = battle_time_now();
    return now == ready + playing ? entered : -1;
}
""")
    probe.submit.argtypes = [ctypes.c_int, ctypes.c_longlong]
    probe.submit.restype = ctypes.c_longlong
    for ready in (0, 1 << 40, (1 << 40) + 50000):
        assert probe.submit(1, ready) == ready
        assert probe.submit(0, ready) == 0


@pytest.mark.parametrize("rate", RATES)
def test_sixty_periods_a_second_spread_evenly(clock, rate):
    """Oracle: any run of k ticks holds k * 60 / N periods, to within one."""
    clock.set_rate(rate)
    marks = [clock.tick() for _ in range(rate * 3)]
    assert sum(marks) == 180
    assert clock.step() == pytest.approx(60 / rate)
    for start in range(0, rate * 2, 7):
        for k in (1, 2, 5, rate // 3):
            assert abs(sum(marks[start:start + k]) - k * 60 / rate) < 1.0 + 1e-9


def test_distant_fights_take_a_whole_stock_step_even_at_240_hz(clock):
    clock.set_rate(240)
    assert clock.step() == 0.25
    assert clock.whole_tick() == 1
    assert clock.step() == 1.0


@pytest.mark.parametrize("rate", RATES)
def test_the_frame_time_is_the_seconds_of_the_ticks_since_the_last_present(clock, rate):
    """Bug: a step the game takes once a drawn frame (particle effects) advances one tick's time whatever the pass
    ran, so after a catch-up of k ticks its effects are k - 1 ticks behind and pile up; or the time outlives the
    present, so a frame that repeats (its pass ran no tick) still moves them."""
    clock.set_rate(rate)
    for k in (1, 4, 0, 2, 0, 60, 1):
        for _ in range(k):
            clock.tick()
        if not k:
            clock.repeat()
        assert clock.frame_dt() == pytest.approx(k / rate)
        clock.frame(1.0 / rate)


@pytest.mark.parametrize("rate", RATES)
def test_a_screen_that_runs_no_tick_moves_on_by_the_length_of_its_frame(clock, rate):
    """Bug: the frame time counts ticks alone, so hair and effects stand still on a screen the game draws without a
    battle tick, where the stock game moves them on."""
    clock.set_rate(rate)
    assert clock.frame_dt() == pytest.approx(1 / rate)
    clock.tick()
    clock.tick()
    clock.frame(1.0 / rate)
    assert clock.frame_dt() == pytest.approx(1 / rate)


@pytest.mark.parametrize("rate", (120, 240))
@pytest.mark.parametrize("presents", (None, 240, 184, 100, 40))
def test_a_frame_count_steps_sixty_times_a_second_whatever_the_passes(clock, rate, presents):
    """Once-a-frame counts (play time, item buffs, fades, popups) stand for 1/60 s each. A clock stepped once per
    present ran them at 60 * presents / N a second: the play time at 46 a second at 240 with 184 presents.

    Three seconds of passes of jittered length, each running the ticks its time pays for (the dispatcher), one per
    stand-in after the first: the pass's steps (the draw, the frame end) step 60 times a second while no pass is
    longer than 1/60 s (a longer one steps once, as a stock frame does); the fader, which runs in the frame end and
    every stand-in, 60 times a second at any pass rate. presents None: a pause, passes at the rate and no tick."""
    clock.set_rate(rate)
    passes = presents or rate
    jitter = [0.6, 1.4, 0.9, 1.1, 1.3, 0.7]
    debt = seconds = 0.0
    pass_steps = fader_steps = count = 0
    while seconds < 3.0:
        dt = jitter[count % len(jitter)] / passes
        drawn = clock.frame(dt)
        pass_steps += drawn
        fader_steps += drawn
        debt += dt * rate if presents else 0
        ticks = 0 if debt < 0.5 else max(1, int(debt))
        debt -= ticks
        fader_steps += sum(clock.skipped() for _ in range(ticks - 1))
        seconds += dt
        count += 1
    periods = int(seconds * 60)
    if max(jitter) / passes <= 1 / 60:
        assert abs(pass_steps - periods) <= 1
    assert abs(fader_steps - periods) <= 1


@pytest.mark.parametrize("rate", RATES)
@pytest.mark.parametrize("k", [1, 6])
def test_a_character_updated_every_k_ticks_counts_as_at_sixty(clock, rate, k):
    """Over a second, the windows of a k-tick update schedule hold 60 periods (n) and 60 / k stock calls (once)."""
    clock.set_rate(rate)
    n, once = ctypes.c_uint(), ctypes.c_uint()
    total_n = total_once = 0
    for t in range(1, rate * 6 + 1):
        clock.tick()
        if t % k == 0:
            clock.window(k, ctypes.byref(n), ctypes.byref(once))
            total_n += n.value
            total_once += once.value
    assert total_n == 360
    assert total_once == 360 // k


@pytest.mark.parametrize("kind,x", [(1, 3.5), (2, 0.9), (2, 0.25), (2, 1.02), (3, 0.1), (3, 0.5), (4, 30.0)])
@pytest.mark.parametrize("rate", RATES)
def test_transforms_match_the_closed_forms(clock, kind, x, rate):
    s = 60 / rate
    want = {1: x * s, 2: x ** s, 3: 1 - (1 - x) ** s, 4: x / s}[kind]
    assert clock.transform(kind, x, s) == pytest.approx(want, rel=1e-12)


@pytest.mark.parametrize("rate", RATES)
@pytest.mark.parametrize("f", [0.5, 0.9])
def test_a_decaying_speed_covers_the_stock_distance_at_each_stock_tick(clock, rate, f):
    """pos += v * step; v *= f a stock tick: with v *= f^s and the step times decay_sum, the position at every 60 Hz
    period is the stock position."""
    s = 60 / rate
    fs, k = clock.transform(2, f, s), clock.transform(5, f, s)
    stock = [0.0]
    v = 100.0
    for _ in range(4):
        stock.append(stock[-1] + v)
        v *= f
    pos, v = 0.0, 100.0
    for tick in range(1, 4 * rate // 60 + 1):
        pos += v * s * k
        v *= fs
        if (tick * 60) % rate == 0:
            assert pos == pytest.approx(stock[tick * 60 // rate], rel=1e-9)


def _stock_touch(contacts: list[list[tuple[int, int]]]) -> list[list[bool]]:
    """Stock's contact record (0x4C2920, 0x4C2A30, 0x4C4349): two sets swapped and cleared each tick; a contact hits
    when neither set holds its bit, and sets it in the current one. contacts[t]: the (slot, object) contacts of tick
    t, in order. Returns, per contact, whether it hit."""
    sets, current, hits = [set(), set()], 0, []
    for tick in contacts:
        current ^= 1
        sets[current] = set()
        hits.append([])
        for c in tick:
            hits[-1].append(c not in sets[0] and c not in sets[1])
            sets[current].add(c)
    return hits


def _window_touch(clock, rate: int, contacts: list[list[tuple[int, int]]]) -> list[list[bool]]:
    clock.touch_clear()
    hits = []
    for tick in contacts:
        clock.touch_swap()
        hits.append([not clock.touch(rate, slot, i) for slot, i in tick])
    return hits


def test_the_contact_window_at_sixty_is_stocks_record(clock):
    """At 60 the window must hit exactly where stock's two sets do: a random play of 4 slots on 3 objects (one
    without a record index), with repeats inside a tick."""
    import random
    rng = random.Random(7)
    pool = [(slot, i) for slot in range(4) for i in (0, 511, 0xFFFF)]
    contacts = [[rng.choice(pool) for _ in range(rng.choice((0, 0, 1, 2, 3)))] for _ in range(3000)]
    assert _window_touch(clock, 60, contacts) == _stock_touch(contacts)


@pytest.mark.parametrize("rate", RATES)
def test_a_contact_hits_again_after_a_stock_ticks_absence(clock, rate):
    """After a contact, the next one hits only if g ticks without contact between them cover 1/60 s: g / N >= 1 / 60
    (stock: contact at t, none at t + 1, contact at t + 2 hits). Every g up to two stock ticks, so a window one tick
    long or short at 165 (g = 3 hits, 2 not) or 240 (4 hits, 3 not) fails here. Another slot or object is apart."""
    wrong = []
    for g in range(0, 2 * rate // 60 + 2):
        contacts = [[(0, 5)]] + [[(1, 5), (0, 6)]] * g + [[(0, 5)]]
        if _window_touch(clock, rate, contacts)[-1] != [60 * g >= rate]:
            wrong.append(g)
    assert not wrong, f"at {rate} a contact after g empty ticks hits wrongly for g = {wrong}"
    assert _window_touch(clock, rate, [[(0, 5), (0, 5)]]) == [[True, False]]


def _presses_seen(clock, passes: list[int], keep: bool = True) -> list[list[int]]:
    """The pads' press edges through a play of passes (runtime/true_rate.h, tr_press): passes[i] is the ticks pass i
    runs. Each pass begins with the frame sync's refresh, and the catch-up refreshes again before each extra tick
    (0x4B0534); every refresh k presses bit k % 32 for player 1 and bit (k + 7) % 32 for player 2. A pass that runs
    no tick keeps its refresh's presses (the dispatcher's short path); each tick starts (hooks 115 to 127), then its
    readers see the refresh's press edges | due. Returns, per refresh, the ticks that saw its press, per player."""
    clock.press_clear()
    seen, tick, k = [], 0, 0
    for ticks in passes:
        refresh = [1 << (k % 32), 1 << ((k + 7) % 32)]
        seen.append([[], []]); k += 1
        if not ticks and keep:
            clock.press_keep(*refresh)
        for j in range(ticks):
            if j:
                refresh = [1 << (k % 32), 1 << ((k + 7) % 32)]
                seen.append([[], []]); k += 1
            clock.press_tick()
            for player in (0, 1):
                read = refresh[player] | clock.press_due(player)
                for r in range(max(0, k - 32), k):
                    if read & 1 << ((r + 7 * player) % 32):
                        seen[r][player].append(tick)
            tick += 1
    return seen


def test_every_press_reaches_one_tick_whatever_the_ticks_a_pass_runs(clock):
    """Bug: at N a pass with under half a tick of debt runs no tick, and the next refresh replaced its press edges, so
    the presses of that frame reached no tick: the attack string stopped short (the chooser takes the next attack only
    on the press edge) whenever the passes outnumbered the ticks. Every refresh's press must reach exactly one tick,
    the first after it, for both players, through runs of passes without a tick (up to 12 in a row: one kept press
    overwritten by the next is lost) and passes that catch up several ticks; one seen twice is a press repeated."""
    import random
    rng = random.Random(11)
    passes = [rng.choice((0, 0, 0, 1, 1, 1, 1, 2, 3)) for _ in range(4000)] + [0] * 12 + [1]
    seen = _presses_seen(clock, passes)
    wrong = []
    for r, players in enumerate(seen):
        for player, ticks in enumerate(players):
            if len(ticks) != 1:
                wrong.append((r, player, ticks))
    assert not wrong, f"{len(wrong)} presses reached no tick or several, the first: {wrong[:4]}"
    assert any(not t for t in passes[:-13]), "the play has no pass without a tick"


def test_every_press_read_a_tick_reaches_sees_the_presses_kept(stock_code):
    """Bug: a read of the press edges (0x5ADC60) that a tick runs is left stock, so that reader misses the presses
    of passes that ran no tick (data/true_rate/clock.toml): the commands lose an attack press, the radar a toggle.
    Every call of 0x5ADC60 that a hooked clock step reaches, through direct calls and jumps, must be a catalogue site
    whose code reads {press_due}; the pause key's read (0x4B0140, once a pass) is not one."""
    reach, image, hooks = stock_code
    from wozmod.formats import pe
    where = pe.layout(image)
    ran = set()
    for i in CLOCK_STEPS + (STATE_6_PASS,):
        ran |= reach(hooks[i])
    start = pe.file_offset(where, 0x401000)
    text = image[start:pe.file_offset(where, 0x6CB000)]
    reads = sorted(0x401000 + k for k in range(len(text) - 5) if text[k] == 0xE8
                   and 0x401000 + k + 5 + struct.unpack_from("<i", text, k + 1)[0] == PRESS_READ
                   and 0x401000 + k in ran)
    sites = {s.va for s in true_rate.load() if "{press_due}" in s.code}
    assert len(reads) >= 4
    assert [hex(va) for va in reads if va not in sites] == []
    assert 0x4B014A not in sites


PRESS_READ = 0x5ADC60


def test_the_catalogues_symbols_are_the_runtimes():
    """Each {name} in catalogue code assembles as its index in SYMBOLS, which the runtime resolves by true_rate.h's
    TR_SYM_* enum: one appended to one list and not the other points thunks at the wrong variable."""
    header = (Path(__file__).parents[1] / "runtime" / "true_rate.h").read_text(encoding="utf-8")
    names = re.search(r"enum \{ (TR_SYM_STEP,.*?) \};", header, re.S).group(1)
    names = [n.strip()[len("TR_SYM_"):].lower() for n in names.split(",")]
    assert names[-1] == "slot"
    assert dict(true_rate.SYMBOLS) == {n: k for k, n in enumerate(names[:-1])}
    assert true_rate.FIRST_SLOT == len(names) - 1


def _disasm(code: bytes, at: int):
    capstone = pytest.importorskip("capstone")
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    return [(i.address, i.mnemonic, i.op_str) for i in md.disasm(code, at)]


def test_a_gate_runs_its_code_on_a_sixty_hertz_tick_and_its_alternative_otherwise(clock):
    code = bytes([true_rate.TR_BYTES, 7, 0x66, 0xFF, 0x88, 0x02, 0x0F, 0x00, 0x00, true_rate.TR_END])
    alt = bytes([true_rate.TR_BYTES, 8, 0x66, 0x83, 0x80, 0x02, 0x0F, 0x00, 0x00, 0x00, true_rate.TR_END])
    sym = (ctypes.c_uint * 3)(0x10000000, 0x10000010, 0x10000020)
    out = (ctypes.c_ubyte * 64)()
    n = clock.gate(out, 0x20000000, code, alt, 0x40DE33, sym, 3)
    listing = _disasm(bytes(out[:n]), 0x20000000)
    assert [m for _, m, _ in listing] == ["cmp", "je", "dec", "jmp", "add", "jmp"]
    assert listing[0][2] == "byte ptr [0x10000010], 0"
    assert int(listing[1][2], 16) == listing[4][0]
    assert int(listing[3][2], 16) == int(listing[5][2], 16) == 0x40DE33


def test_a_patch_resolves_its_symbols_and_branches(clock):
    code = bytes([true_rate.TR_BYTES, 2, 0xD8, 0x0D, true_rate.TR_ABS, 0,
                  true_rate.TR_BYTES, 1, 0xE8, true_rate.TR_REL]) + struct.pack("<I", 0x69CAB0) + bytes([true_rate.TR_END])
    sym = (ctypes.c_uint * 3)(0x10000000, 0x10000010, 0x10000020)
    out = (ctypes.c_ubyte * 64)()
    n = clock.patch(out, 0x20000000, code, 0x412449, sym, 3)
    listing = _disasm(bytes(out[:n]), 0x20000000)
    assert listing == [(0x20000000, "fmul", "dword ptr [0x10000000]"), (0x20000006, "call", "0x69cab0"),
                       (0x2000000B, "jmp", "0x412449")]


def _run_rows(tmp_path: Path, vas: tuple[int, ...], rate: int, program: str, wine_prefix) -> list[str]:
    """The lines ``program`` (C, given the rate) prints with the rows at ``vas`` in memory at their own addresses."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    source = layout.C_SOURCE.read_text(encoding="utf-8")
    rows = [site for site in true_rate.load() if site.va in vas]
    image = pe_image(0x240200, (b".text", 0x240000, 0x1000, 0x240000, 0x200))
    for site in rows:
        at = site.va - 0x401000 + 0x200
        image[at:at + len(site.stock)] = site.stock
    (tmp_path / "rows.c").write_text("\n".join([
        "#include <windows.h>", "#include <stdio.h>",
        "typedef unsigned int u32; typedef unsigned short u16; typedef unsigned char u8;",
        "static u8 game[0x1020000];", "#define TR_U8", '#include "true_rate.h"',
        re.search(r"^enum \{ TR_OPERAND.*?^struct tr_slot \{.*?^\};$", source, re.M | re.S)[0],
        true_rate.header(bytes(image), rows),
        *re.findall(r"^#define (?:TICK_RATE|FRAME_STEP)\b.*$", source, re.M),
        "static int vsync;",
        "static u32 monitor_refresh(void) { return 60; }",
        "static int note_value(const char *s, u32 value) { return 0; }",
        "static int note_text(const char *s) { return 0; }",
        '#include "patch_group.h"', "#define WARNING_RATE 0",
        "static int live_commit(struct patch_group *g, DWORD warning) {return patch_finish(g,1)==PATCH_OK;}",
        source[source.index("static struct tr_clock tr = {"):source.index("/** Moves the battle's clock on by one")],
        program]), encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=gnu11", "-w", "-Wl,--image-base,0x400000",
                    "-Wl,--disable-dynamicbase", "-I", str(layout.C_SOURCE.parent), "rows.c", "-o", "rows.exe"],
                   cwd=tmp_path, check=True)
    env = wine_prefix("winedbg.exe=d;mscoree,mshtml=")
    done = subprocess.run(["wine", "rows.exe", str(rate)], cwd=tmp_path, env=env, capture_output=True,
                          encoding="utf-8", check=True, timeout=120)
    return done.stdout.splitlines()


runs_rows = [pytest.mark.linux_only("runs the rows through MinGW and Wine"),
             pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")]


class TestTimingCommit:
    pytestmark = runs_rows

    def test_failed_change_keeps_the_previous_clock_and_game_step(self, tmp_path, wine_prefix):
        lines = _run_rows(tmp_path, (0x41E00F,), 120, r"""
int main(int argc, char **argv)
{
    DWORD old;
    if (game > (u8 *)0x41E00F || !VirtualProtect(game, sizeof game, PAGE_EXECUTE_READWRITE, &old) || !tr_build())
        return 1;
    tr_apply(atoi(argv[1]));
    float before = FRAME_STEP;
    if (!VirtualProtect((void *)0x41E000, 4096, PAGE_NOACCESS, &old))
        return 2;
    tr_apply(60);
    MEMORY_BASIC_INFORMATION page;
    VirtualQuery((void *)0x41E000, &page, sizeof page);
    printf("%u %.0f %d %d\n", tr.rate, TICK_RATE, FRAME_STEP == before, page.Protect == PAGE_NOACCESS);
    return 0;
}
""", wine_prefix)
        assert lines == ["120 120 1 1"]


class TestHair:
    pytestmark = runs_rows

    @pytest.mark.parametrize("rate", (60, 240))
    def test_it_steps_once_a_pass_over_the_time_of_all_its_ticks(self, tmp_path, wine_prefix, rate):
        """Bug: a catch-up of k ticks steps the hair in its first tick, by one tick's time, so the next step finds the
        man k ticks ahead and flings the hair at k times his speed; at 60, where most rows are off, as well."""
        lines = _run_rows(tmp_path, (0x41E00F, 0x46B1B0), rate, r"""
static float stepped_by;
static void land(u32 va, int stepped)
{
    u8 store[] = {0xD9, 0x1D, 0, 0, 0, 0, 0xB8, 1, 0, 0, 0, 0xC3}, skip[] = {0x31, 0xC0, 0xC3};
    tr_put32(store + 2, (u32)&stepped_by);
    memcpy((void *)va, stepped ? store : skip, stepped ? sizeof store : sizeof skip);
}
int main(int argc, char **argv)
{
    static const int passes[] = {1, 7, 1, 2};
    DWORD old;
    u32 rate = atoi(argv[1]);
    if (game > (u8 *)0x41E00F || !VirtualProtect(game, sizeof game, PAGE_EXECUTE_READWRITE, &old) || !tr_build())
        return 1;
    land(0x41E015, 1), land(0x41E047, 0), land(0x46B1B6, 1);
    tr_apply(rate);
    for (int i = 0; i < 4; i++) {
        int k = passes[i];
        for (int j = 1; j <= k; j++) {
            *(u8 *)0x7AB0C8 = k > 1, *(u8 *)0x7AB0C9 = k > 1 && j == k;
            tr_tick(&tr);
            if (((int (*)(void))0x41E00F)())
                printf("%d/%d %.2f ", j, k, stepped_by * rate);
        }
        ((int (*)(void))0x46B1B0)();
        printf("%.2f\n", stepped_by * rate);
        tr_present(&tr);
    }
    return 0;
}
""", wine_prefix)
        assert lines == ["1/1 1.00 1.00", "7/7 7.00 7.00", "1/1 1.00 1.00", "2/2 2.00 2.00"]

    @pytest.mark.parametrize("rate", (60, 240))
    def test_it_snaps_to_rest_at_the_same_distance_off_the_path_at_every_rate(self, tmp_path, wine_prefix, rate):
        """Bug: the snap's limit is an acceleration, so over a step of 1/240 s a sixteenth of the distance stock allows
        snaps the hair on every start and stop; or a long catch-up step changes the limit too."""
        lines = _run_rows(tmp_path, (0x628992,), rate, r"""
int main(int argc, char **argv)
{
    static const float limit = 72000, ticks[] = {1, 4, 8}, share[] = {0.95, 1.05};
    DWORD old;
    u32 rate = atoi(argv[1]);
    if (game > (u8 *)0x628992 || !VirtualProtect(game, sizeof game, PAGE_EXECUTE_READWRITE, &old) || !tr_build())
        return 1;
    tr_apply(rate);
    static const u8 back[] = {0xDD, 0xD8, 0xC3};
    memcpy((void *)0x628998, back, sizeof back);
    *(float *)0x6D3A70 = 1 / 60.0f;
    for (int i = 0; i < 3; i++) {
        float step = ticks[i] / rate, over = step < 1 / 60.0f ? 1 / 60.0f : step;
        for (int j = 0; j < 2; j++) {
            float stack[80] = {0}, *frame = stack + 1;
            float change = share[j] * limit * over * over / step / step, square = change * change;
            u16 status;
            u32 site = 0x628992, top;
            frame[1] = frame[7] = limit * limit, frame[74] = step;
            __asm__ volatile("movl %%esp, %1; movl %2, %%esp; flds %3; call *%4; fnstsw %0; movl %1, %%esp"
                             : "=a"(status), "=S"(top) : "D"(frame), "m"(square), "b"(site) : "ecx", "edx", "memory");
            printf("%d%d", status >> 8 & 1, frame[1] < square);
        }
        printf("\n");
    }
    return 0;
}
""", wine_prefix)
        assert lines == ["0011"] * 3


class TestPauseFade:
    pytestmark = runs_rows

    def test_the_battle_leaves_only_once_the_fade_to_black_has_ended(self, tmp_path, wine_prefix):
        """Bug: above 60 FPS a pass tests the fade before its first step, finds none running, and cuts to the pause."""
        lines = _run_rows(tmp_path, (0x4B0626,), 240, r"""
int main(int argc, char **argv)
{
    static const u8 still_fading[] = {0x0F, 0x95, 0xC0, 0x0F, 0xB6, 0xC0, 0xC3}, levels[] = {0, 128, 255};
    DWORD old;
    if (game > (u8 *)0x4B0626 || !VirtualProtect(game, sizeof game, PAGE_EXECUTE_READWRITE, &old) || !tr_build())
        return 1;
    tr_apply(atoi(argv[1]));
    memcpy((void *)0x4B062D, still_fading, sizeof still_fading);
    for (int i = 0; i < 3; i++)
        *(u8 *)0xC27622 = levels[i], printf("%d %d\n", levels[i], ((int (*)(void))0x4B0626)());
    return 0;
}
""", wine_prefix)
        assert lines == ["0 1", "128 1", "255 0"]


@pytest.mark.linux_only("assembles with 32-bit MinGW GNU as")
def test_assemble_many_scopes_local_labels_and_rejects_undefined_cross_snippet_labels():
    """Bugs: batching snippets into one assembly file makes identical local labels ('done:') collide across snippets,
    or lets an undefined label in snippet A silently resolve to a label defined in snippet B."""
    if not shutil.which(true_rate.ASSEMBLER):
        pytest.skip(f"{true_rate.ASSEMBLER} absent")
    snippets = ["jmp done; nop; done: ret", "jmp done; nop; nop; done: ret", "je 1f; nop; 1: ret"]
    batched = true_rate.assemble_many(snippets)
    assert batched == [true_rate.assemble(s) for s in snippets]
    with pytest.raises(true_rate.CatalogueError, match="does not define"):
        true_rate.assemble_many(["jmp shared; ret", "shared: ret"])
    with pytest.raises(true_rate.CatalogueError, match="does not define"):
        true_rate.assemble_many(["je 1f; ret", "1: ret"])


def test_the_catalogue_loads_with_known_kinds_and_classes():
    sites = true_rate.load()
    assert sites, "the catalogue is empty"
    vas = [s.va for s in sites]
    assert vas == sorted(set(vas))
    for s in sites:
        assert s.what, f"{s.va:#x} says nothing about what it steps"


@pytest.mark.linux_only("the DLL is assembled with the MinGW cross tools, on the Linux machine that builds a release")
def test_catalogue_code_assembles_without_stray_branches():
    """Literal bytes branch only within themselves: a relative branch out of a thunk must be {call:VA} or {jmp:VA}
    (a call through a register holding a VA lands there from anywhere)."""
    capstone = pytest.importorskip("capstone")
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    for s in true_rate.load():
        for text in (s.code, s.alt):
            stream = true_rate.records(text, {}) if text and "{slot:" not in text else b""
            i = 0
            while i < len(stream) and stream[i] != true_rate.TR_END:
                if stream[i] == true_rate.TR_BYTES:
                    chunk = stream[i + 2:i + 2 + stream[i + 1]]
                    for insn in md.disasm(chunk, 0):
                        if (insn.mnemonic == "call" or insn.mnemonic.startswith("j")) and insn.op_str[:1].isdigit():
                            assert int(insn.op_str, 0) <= len(chunk), (
                                f"{s.va:#x}: relative branch out of literal code")
                    i += 2 + stream[i + 1]
                else:
                    i += 2 if stream[i] == true_rate.TR_ABS else 5


def test_a_gate_that_runs_its_stock_bytes_holds_no_relative_branch():
    """Bug: a gate with no code copies its stock bytes into the thunk as they are, so a stock call or jump there
    lands at its offset from the thunk instead (a gated call at 0x4856B4 crashed the game the first time it ran).
    Such a gate says {call:VA} or {jmp:VA} in its code."""
    capstone = pytest.importorskip("capstone")
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    for s in true_rate.load():
        if s.kind == "gate" and not s.code:
            for insn in md.disasm(s.stock, s.va):
                assert not (insn.mnemonic == "call" or insn.mnemonic.startswith("j")) or "ptr" in insn.op_str, (
                    f"{s.va:#x}: the gate runs its stock {insn.mnemonic} {insn.op_str} from the thunk")


@pytest.mark.linux_only("the DLL is assembled with the MinGW cross tools, on the Linux machine that builds a release")
def test_a_label_past_a_branch_out_is_refused():
    """Bug: each piece between {jmp:VA} or {call:VA} is assembled alone, so a label defined in another piece was left
    to the linker and the branch to it went to the next instruction (a mode test that always fell through)."""
    with pytest.raises(true_rate.CatalogueError, match="does not define"):
        true_rate.records("test eax, eax; jnz later; {jmp:0x401000}; later: nop", {})
    assert true_rate.records("test eax, eax; jnz later; push 0x401000; ret; later: nop", {})


@pytest.mark.skipif(not os.environ.get("WOZMOD_GAME"), reason="set WOZMOD_GAME to the stock game folder")
def test_each_rewritten_span_is_whole_instructions_that_nothing_jumps_into():
    """A patch or gate replaces whole instructions, and no direct branch anywhere in the code lands inside its span
    (only at its start), or the jump into its thunk would cut an instruction in two. A branch from inside the span
    (a loop the thunk rewrites whole) never runs once the span is replaced."""
    import bisect

    capstone = pytest.importorskip("capstone")
    from wozmod.formats import pe
    exe = Path(os.environ["WOZMOD_GAME"], "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("no stock OROCHI_Z.exe")
    data = exe.read_bytes()
    layout = pe.layout(data)
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    md.skipdata = True
    start = pe.file_offset(layout, 0x401000)
    targets = {}
    for address, _, mnemonic, operand in md.disasm_lite(data[start:start + 0x2CB000], 0x401000):
        if (mnemonic.startswith(("j", "loop")) or mnemonic == "call") and operand.startswith("0x"):
            targets.setdefault(int(operand, 16), []).append(address)
    ordered = sorted(targets)
    spans = [s for s in true_rate.load() if s.kind != "operand"]
    assert spans and len(ordered) > 10_000
    for s in spans:
        at = pe.file_offset(layout, s.va)
        ends = [address + size for address, size, *_ in md.disasm_lite(data[at:at + len(s.stock) + 15], s.va)]
        assert s.va + len(s.stock) in ends, f"{s.va:#x}: the span ends inside an instruction"
        inside = [(target, source)
                  for target in ordered[bisect.bisect_right(ordered, s.va):bisect.bisect_left(ordered, s.va + len(s.stock))]
                  for source in targets[target] if not s.va <= source < s.va + len(s.stock)]
        assert inside == [], f"{s.va:#x}: {inside[0][1]:#x} branches into the span"


def test_catalogue_sites_stay_clear_of_the_runtimes_hooks_and_edits():
    """A site over a hook's jump or an edit's bytes would be refused as not stock, and take the mode down with it."""
    from wozmod.runtime import english_runtime as runtime
    from wozmod.runtime.runtime_edits import (CODE_EDITS, FONT_ROUTE, PAD_CAMERA, STANDARD_CAMERA,
                                              SYNC_INPUT_AFTER_PRESENT, settings_rows)
    taken = [(va, va + len(prologue)) for va, prologue, *_ in runtime.hook_sites(("ENRT_TEST", "ENRT_MOVING_FIX"))]
    for edits in (CODE_EDITS, FONT_ROUTE, PAD_CAMERA, STANDARD_CAMERA, SYNC_INPUT_AFTER_PRESENT,
                  settings_rows(1, True), settings_rows(2, True)):
        taken += [(va, va + len(before)) for va, before, _ in edits]
    for s in true_rate.load():
        for lo, hi in taken:
            assert s.va + len(s.stock) <= lo or hi <= s.va, f"site {s.va:#x} overlaps {lo:#x}"


CLOCK_STEPS = (115, 116, 117, 124, 125, 126)
STATE_6_PASS = 127
SCENE_PASS = (0x4B0600, 0x4B0855)


def _code_graph(image: bytes):
    """reach(entry): every instruction address the code at entry can run through direct calls, jumps and switch tables
    (the jump tables MSVC puts in .text after a function; calls through pointers are not followed). Blocks are decoded
    once and shared between calls."""
    import re
    import capstone
    from wozmod.formats import pe

    x86, where, text, blocks = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32), pe.layout(image), \
        range(0x401000, 0x6CB000), {}

    def block(va: int) -> tuple[list[int], list[int]]:
        """The instructions from va to the first ret or jmp, and every address they may go on to."""
        if va not in blocks:
            at, here, next_ = pe.file_offset(where, va), [], []
            for address, size, mnemonic, operand in x86.disasm_lite(image[at:at + 0x80], va):
                here.append(address)
                if (mnemonic == "call" or mnemonic.startswith("j")) and operand.startswith("0x"):
                    next_.append(int(operand, 16))
                elif (table := re.fullmatch(r"dword ptr \[\w+\*4 \+ (0x[0-9a-f]+)\]", operand)) \
                        and int(table[1], 16) in text:
                    entries = pe.file_offset(where, int(table[1], 16))
                    for k in range(256):
                        target = struct.unpack_from("<I", image, entries + 4 * k)[0]
                        if target not in text:
                            break
                        next_.append(target)
                if mnemonic in ("ret", "jmp"):
                    break
            else:
                if here:
                    next_.append(address + size)
            blocks[va] = here, next_
        return blocks[va]

    def reach(entry: int) -> set[int]:
        seen, todo, starts = set(), [entry], set()
        while todo:
            va = todo.pop()
            if va in starts or va not in text:
                continue
            starts.add(va)
            here, next_ = block(va)
            seen.update(here)
            todo += next_
        return seen

    return reach


@pytest.fixture(scope="module")
def stock_code():
    """(reach, the image, the clock hooks' VAs by id) for the stock executable."""
    pytest.importorskip("capstone")
    from wozmod.runtime.english_runtime import hook_sites
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    image = exe.read_bytes()
    hooks = {hook_id: va for va, _, hook_id, *_ in hook_sites(())}
    return _code_graph(image), image, hooks


def test_every_step_the_battle_scene_takes_by_the_frame_float_ticks_the_clock(stock_code):
    """Bug: a battle scene state steps the game by the frame float (the dispatcher's argument, 60/N) and runs no
    battle tick, and no hook ticks the clock for it, so everything that steps by the clock stands still there: at a
    rate above 60 the Musou view and the cut-ins (states 2 and 4) lost their burning backdrop band (issue 12). Each
    call the pass makes with the frame float must tick: the routine is a hooked step or reaches one, or the pass goes
    on through state 6's hook, which ticks when the battle does not."""
    import capstone
    from wozmod.formats import pe
    reach, image, hooks = stock_code
    steps = {hooks[i] for i in CLOCK_STEPS}
    at = pe.file_offset(pe.layout(image), SCENE_PASS[0])
    code = list(capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32).disasm_lite(
        image[at:at + SCENE_PASS[1] - SCENE_PASS[0]], SCENE_PASS[0]))
    calls = [(code[k + 1][0] + code[k + 1][1], int(code[k + 1][3], 16)) for k in range(len(code) - 1)
             if code[k][2:] == ("fstp", "dword ptr [esp]") and code[k + 1][2] == "call"]
    assert len(calls) == 7
    frozen = [hex(routine) for after, routine in calls
              if not (steps & reach(routine) or hooks[STATE_6_PASS] in reach(after))]
    assert frozen == []


def test_no_step_that_ticks_the_clock_runs_inside_another(stock_code):
    """Bug: a clock hook on a routine that a battle tick (or another hooked step) also runs, so a pass counts that
    step twice: its effects advance by two ticks' frame time and its gates see two ticks, twice stock speed. Each
    hooked step's code, followed through its calls, must not reach another hooked step."""
    reach, _, hooks = stock_code
    steps = [hooks[i] for i in CLOCK_STEPS]
    runs = {va: reach(va) for va in steps}
    assert [(hex(outer), hex(inner)) for outer in steps for inner in steps
            if inner != outer and inner in runs[outer]] == []


CHARACTER_STEP = 0x412280
SAFE_COUNTERS = {
    0x42F6E3: "0x42F6B0's result buffer length +0x500: an entry found is stored at it while it is under 0x13F slots",
    0x576427: "0x5763F0's ring index +0x1C926 wraps at its 10 slots: it counts the entries queued, not ticks",
}
_UNIT_FIELD = re.compile(r"(?:byte|word|dword) ptr \[(?!esp)(e[a-z]{2}(?: \+ e[a-z]{2}(?:\*[248])?)?)"
                         r"(?: \+ (0x[0-9a-f]+|\d+))?\]")
_FAMILY = {name: family for family, names in (("a", "eax ax al ah"), ("b", "ebx bx bl bh"), ("c", "ecx cx cl ch"),
                                                ("d", "edx dx dl dh"), ("si", "esi si"), ("di", "edi di"),
                                                ("bp", "ebp bp")) for name in names.split()}
_WINDOW = 8


def _unit_field(operand: str):
    found = _UNIT_FIELD.fullmatch(operand)
    return found and (found[1], int(found[2] or "0", 0))


def _counts(run: list[tuple[int, int, str, str]]):
    """((the VAs of its add, its store and its compare), the field) for each count in a straight run of instructions:
    a unit field +1 in memory (add [field], 1 or inc [field]: 0x4433C6, 0x468534) or through a register (load it, +1,
    store it back: 0x467D49, 0x46346D, 0x4BC66E) that the run compares, within _WINDOW instructions either side, with
    an immediate or a register just set to one (0x4433D8 compares with eax, set to 80 at 0x4433C1)."""
    adds, held = [], {}
    for k, (va, _, mnemonic, operands) in enumerate(run):
        parts = [part.strip() for part in operands.split(",")] if operands else []
        target, family = (_unit_field(parts[0]), _FAMILY.get(parts[0])) if parts else (None, None)
        one = mnemonic == "inc" or (mnemonic == "add" and parts[1:] == ["1"])
        if one and target:
            adds.append((va, va, target, k))
        elif one and family in held and held[family][1] is None:
            held[family] = (held[family][0], va)
        elif mnemonic == "mov" and target and _FAMILY.get(parts[1]) in held \
                and held[_FAMILY[parts[1]]][0] == target and held[_FAMILY[parts[1]]][1]:
            adds.append((held[_FAMILY[parts[1]]][1], va, target, k))
        elif mnemonic in ("mov", "movzx", "movsx") and family and (field := _unit_field(parts[1])):
            held[family] = (field, None)
        elif family and mnemonic not in ("cmp", "test", "push"):
            held.pop(family, None)
    for va, store, field, k in adds:
        value = {}

        def side(operand: str) -> str | None:
            if _unit_field(operand) == field:
                return "count"
            return "constant" if re.fullmatch(r"-?(0x[0-9a-f]+|\d+)", operand) else value.get(_FAMILY.get(operand))

        for at, _, mnemonic, operands in run[max(k - _WINDOW, 0):k + _WINDOW + 1]:
            parts = [part.strip() for part in operands.split(",")] if operands else []
            if mnemonic in ("ret", "jmp"):
                if at > va:
                    break
                value = {}
            elif mnemonic == "cmp" and {side(part) for part in parts} == {"constant", "count"}:
                yield (va, store, at), field
                break
            elif parts and (family := _FAMILY.get(parts[0])) and mnemonic not in ("cmp", "test", "push") and at != va:
                if mnemonic in ("mov", "movzx", "movsx") and side(parts[1]) in ("count", "constant"):
                    value[family] = side(parts[1])
                else:
                    value.pop(family, None)


def test_every_count_the_character_step_compares_with_a_constant_steps_once_a_period(stock_code):
    """Bug: a count the character step (0x412280, from its input 0x40FEE0 on) adds 1 to a unit field each call and
    compares with a fixed period has no true-rate site, so at N ticks a second it fires N/60 times as often: the
    burning area count unit+0xCC at 0x4433C6 took life four times as fast at 240 (issue 20). Each such count must be a
    catalogue site (its add, its store or its compare inside one), or be in SAFE_COUNTERS with why it needs none. The
    scan itself must find issue 20's count, site or not."""
    import capstone
    from wozmod.formats import pe
    reach, image, _ = stock_code
    x86, where = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32), pe.layout(image)
    code = [next(x86.disasm_lite(image[pe.file_offset(where, va):pe.file_offset(where, va) + 16], va))
            for va in sorted(reach(CHARACTER_STEP))]
    runs = [[]]
    for instruction in code:
        if runs[-1] and runs[-1][-1][0] + runs[-1][-1][1] != instruction[0]:
            runs.append([])
        runs[-1].append(instruction)
    sites = [range(site.va, site.va + len(site.stock)) for site in true_rate.load()]
    found = [count for run in runs for count in _counts(run)]
    assert 0x4433C6 in {add for (add, _, _), _ in found}
    ungated = [f"{add:#x} [{field[0]} + {field[1]:#x}] compared at {compare:#x}" for (add, store, compare), field in found
               if add not in SAFE_COUNTERS and not any(at in span for span in sites for at in (add, store, compare))]
    assert ungated == [], "\n".join(ungated)
