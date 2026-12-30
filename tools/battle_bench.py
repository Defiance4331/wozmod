"""Compare Full+ diagnostics in a disposable stage 45 battle under Wine.

Run from the repo root with uv run python tools/battle_bench.py --save PATH --out work/scratch/NEW.
Optionally supply --previous pointing at the runtime directory exported from ecb8cb0.
Choose a fully unlocked save. Only the temporary test builds use the fixed dispatcher,
tick-indexed random stream and scripted spawn. This measures a paced workload, not
normal catch-up behavior. A single pass cannot establish a performance difference.
"""

import argparse
from pathlib import Path
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile

HEADER = struct.Struct("<8I")
FRAME = struct.Struct("<q12I")
WORK = (
    "battle tick",
    "random state",
    "active slots",
    "distant soldiers",
    "phase",
    "battle clock",
    "simulation ticks",
    "player x",
    "player z",
    "actor positions",
    "squad positions",
    "camera",
)
WARMUP = 360
INTERVALS = 4096
FRAMES = WARMUP + INTERVALS + 1


def trace(path, frames):
    data = path.read_bytes()
    if len(data) != HEADER.size + frames * FRAME.size:
        raise ValueError(f"{path}: incomplete or extra frames")
    hz, start, seed, free, added, removed, bad, n = HEADER.unpack_from(data)
    if not hz or (start, added, bad, n) != (120, 156, 0, frames):
        raise ValueError(f"{path}: wrong tick, count, placement or length")
    rows = list(FRAME.iter_unpack(data[HEADER.size :]))
    for i, row in enumerate(rows):
        if row[1] != start + i or not row[3] or not row[4] or (i and row[0] <= rows[i - 1][0]):
            raise ValueError(f"{path}: invalid clock or population at frame {i}: {row[:5]}")
    return (hz, seed, free, removed), rows


def compare(paths, frames):
    if len(paths) < 2 or len(set(p.resolve() for p in paths)) != len(paths):
        raise ValueError("need at least two distinct traces")
    initial, reference = trace(paths[0], frames)
    problems = []
    matched = [reference]
    for path in paths[1:]:
        start, rows = trace(path, frames)
        if start != initial:
            problems.append(f"{path}: starting conditions differ")
        for k, key in enumerate(WORK, 1):
            diff = [(a[1], a[k], b[k]) for a, b in zip(reference, rows, strict=True) if a[k] != b[k]]
            if diff:
                problems.append(f"{path}: {key} differs on {len(diff)} frames, first tick and values {diff[0]}")
        matched.append(rows)
    if problems:
        raise ValueError("\n".join(problems))
    return initial[0], matched


def instrument(s: str, name: str) -> str:
    """Apply the same workload to each test build. Fail if any injection point moved."""

    def edit(a, b):
        nonlocal s
        if s.count(a) != 1:
            raise ValueError(f"Missing or ambiguous benchmark site {a!r}")
        s = s.replace(a, b)

    marker = "    distance_limits(0);" if name == "base" else "    startup_edits.category = 1;"
    edit(
        marker,
        marker
        + """
    /* The battle dispatcher loads elapsed clock debt here (0x4B0481). Give each pass one tick. */
    const u8 fixed_dispatch[] = {0xd9,0xe8,0x90,0x90,0x90,0x90};
    if (memcmp((void *)0x4b0481, (const u8[]){0xdd,5,0xb0,0xb0,0x7a,0}, 6) || !write_at(0x4b0481, fixed_dispatch, sizeof fixed_dispatch)) return 0;""",
    )
    if name in ("normal", "off"):
        edit("#if defined(ENRT_TEST) || defined(ENRT_LOG) || defined(ENRT_BOOTLOG)", "#if 0")
    if name == "off":
        edit("int owner = incident_open(self);", "(void)incident_open; int owner = 0;")
    edit(
        "    case HOOK_BATTLE_TICK:",
        """    case HOOK_BATTLE_TICK: {
        static int first;
        if (!first) {
            first = 1;
            tr_set_rate(&tr, tr.rate);
        }
        GAME_RANDOM = 12345 + 2654435761u * battle_tick;
    }
    __attribute__((fallthrough));""",
    )
    edit(
        "        battle_pass();",
        """        battle_pass();
        if (SCENE == 2) *(volatile double *)0x7ab0b0 = 0.0;
        GAME_RANDOM = 12345 + 2654435761u * battle_tick;
        if (!bench.started && SCENE == 2 && STAGE_DATA && !(BATTLE_FLAGS & (SCENE_BUSY | 0x2000000)) && BATTLE_STEP == 1 && battle_tick >= 120) {
            bench_tick = &battle_tick; bench.started = battle_tick;
            bench.seed = GAME_RANDOM;
            bench.free = free_units();
            bench.placed = spawn_troops(156, 600, &bench.gone, &bench.bad);
        }""",
    )
    edit(
        "    SNAP(FRAMES, hfr_stats.presents, 1, result);",
        """    SNAP(FRAMES, hfr_stats.presents, 1, result);
    if (bench.started && bench.n < SAMPLE) {
        struct sample *m = &bench.rows[bench.n++];
        QueryPerformanceCounter(&m->time);
        m->tick = *bench_tick;
        m->rng = *(volatile u32 *)0x140a38c;
        m->used = POOL_END - POOL_FIRST - free_units();
        m->drawn = distant_men;
        m->phase = tr.phase;
        m->clock = *(u32 *)0x9d12d4;
        m->t = tr.ticks;
        for (unsigned i=0; i<POOL_END; ++i) if (UNIT_USED(UNIT(i)) && *(u32 *)(UNIT(i)+20)) {
          const u32 *pt=(const u32 *)UNIT_AT(UNIT(i));
          if (!i) m->x=pt[0], m->z=pt[2];
          m->pos=(m->pos*16777619u)^pt[0]^pt[2];
        }
        for (unsigned i=0; i<SQUADS; i++)
           if (SQUAD_FLAGS(SQUAD(i)) & 1) m->squad=(m->squad*16777619u)^*(u32 *)(SQUAD(i)+48)^*(u32 *)(SQUAD(i)+52);
        for (unsigned i=0; i<16; i++) m->cam=(m->cam*16777619u)^((u32 *)vs_const_shadow)[i];
        if (bench.n == SAMPLE) {
            LARGE_INTEGER hz;
            QueryPerformanceFrequency(&hz);
            bench.hz = hz.LowPart;
            WCHAR name[MAX_PATH];
            HANDLE h = CreateFileW(path(name,L"battle-sample.bin"),GENERIC_WRITE,0,NULL,CREATE_NEW,0,NULL);
            DWORD done;
            if (h == INVALID_HANDLE_VALUE) ExitProcess(81);
            if (!WriteFile(h,&bench,sizeof bench,&done,NULL) || done != sizeof bench) ExitProcess(82);
            CloseHandle(h);
        }
    }""",
    )
    edit(
        "tr_frame(&tr, (double)(now.QuadPart - was.QuadPart) / (double)hz.QuadPart);",
        "tr_frame(&tr, SCENE == 2 ? 1.0 / tr.rate : (double)(now.QuadPart - was.QuadPart) / (double)hz.QuadPart);",
    )
    marker = "static long __stdcall present("
    edit(
        marker,
        "#define SAMPLE "
        + str(FRAMES)
        + """
static u32 *bench_tick;
static unsigned distant_men;
struct sample {LARGE_INTEGER time;u32 tick,rng,used,drawn,phase,clock,t,x,z,pos,squad,cam;};
static struct {u32 hz,started,seed,free,placed,gone,bad,n;struct sample rows[SAMPLE];} bench;
"""
        + marker,
    )
    return s


def build(folder, name, previous):
    from wozmod.runtime import english_runtime, build as runtime

    src = english_runtime.C_SOURCE
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        copy = Path(tmp) / src.name
        original = previous if name == "base" else src.parent
        for header in original.glob("*.h"):
            shutil.copyfile(header, copy.parent / header.name)
        copy.write_text(instrument((original / src.name).read_text(encoding="utf-8"), name), encoding="utf-8")
        english_runtime.C_SOURCE = copy
        try:
            runtime.build_dll(Path("work/install/OROCHI_Z.exe").resolve(), folder / (name + ".dll"), test=True)
        finally:
            english_runtime.C_SOURCE = src


def sample(folder, name, save):
    import run_check

    with run_check.Session(
        Path("work/install"),
        dll=folder / (name + ".dll"),
        save=save,
        settings=["display.fps=120", "display.long_distance=1", "display.all_characters=1"],
        size="1280x720",
        name="fixed-" + name,
    ) as session:
        session.enter("battle", stage=45)
        game = session.root / "game/wozmod"
        result = game / "battle-sample.bin"
        for _ in range(48):
            if result.exists() and result.stat().st_size == HEADER.size + FRAMES * FRAME.size:
                break
            session.wait_frames(120)
        if (game / "session.bin").is_file() != (name != "off") or (game / "runtime.log").is_file() != (
            name in ("base", "raw")
        ):
            raise RuntimeError(f"{name}: unexpected recording or logging state")
        trace(result, FRAMES)
        with (folder / (name + ".bin")).open("xb") as output:
            output.write(result.read_bytes())


def report(paths):
    hz, runs = compare(paths, FRAMES)
    print(f"{len(paths)} launches matched across {FRAMES} frames")
    for path, rows in zip(paths, runs, strict=True):
        frames = rows[WARMUP:]
        ms = sorted((b[0] - a[0]) * 1000 / hz for a, b in zip(frames[:-1], frames[1:], strict=True))
        print(
            path.name,
            "median/p99/p99.9 (ms)",
            [round(ms[int(len(ms) * q)], 4) for q in (0.5, 0.99, 0.999)],
            "above 16.67 ms",
            sum(v > 16.67 for v in ms),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--save", required=True)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--sample", choices=("base", "normal", "raw", "off"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.out.resolve()
    if args.sample:
        sample(folder, args.sample, args.save)
        return
    folder.mkdir(parents=True, exist_ok=False)
    names = ["normal", *(["base"] if args.previous else []), "raw", "off"]
    commands = []
    for name in names:
        build(folder, name, args.previous)
        command = shlex.join([sys.executable, __file__, "--out", str(folder), "--save", args.save, "--sample", name])
        commands.append(f"{name}={command}")
    subprocess.run([sys.executable, "tools/bench.py", *commands], check=True)
    report([folder / (name + ".bin") for name in names])


if __name__ == "__main__":
    main()
