#!/usr/bin/env python3
"""Count how often instructions run in the running game, without pausing it: hardware execute breakpoints through
Linux perf_event_open on every thread of the game. The kernel counts each run; nothing stops or signals the game.
Linux x86-64 only, at most 4 VAs (the debug registers a thread has).

    uv run python tools/hwcount.py (--root RUN | --pid PID) VA[=EXPR]... [--seconds S] [--rates 60,240]
                                   [--top N] [--json OUT]

Each window prints every VA's runs a second and, when the game is a --test build (the rate oracle's clock blocks),
its runs a 60 Hz period, with the presents, ticks and periods a second that window kept. --rates runs one window a
rate, set through the oracle's true_rate block (in a battle or event), and restores the rate after: a per-tick
instruction runs about 1 a period at 60 and N/60 at N, one held to 60 Hz about 1 at every rate.

VA=EXPR also samples a value every time VA runs, before it runs: a register (eax ebx ecx edx esi edi ebp esp eip)
or a u32 at [REG+OFF] / [REG-OFF] (hex or decimal). [esp+OFF] reads the stack copied at the hit, exact; other
memory is read from /proc/PID/mem when the sample is drained (within about 10 ms), so it may have moved on. Prints
the most common values with their share of the samples.

Do not attach gdb to the game: under Wine it froze the game for good. Threads the game starts after the window
opens are not counted. perf_event_paranoid 2 and ptrace_scope 0 (or the same user) allow it.
"""

from __future__ import annotations

import argparse
import collections
import ctypes
import json
import mmap
import os
import re
import struct
import sys
import time
from dataclasses import dataclass, field

import frame_tie_oracle as oracle

NR_PERF_EVENT_OPEN = 298  # x86-64
PERF_TYPE_BREAKPOINT, HW_BREAKPOINT_X = 5, 4
SAMPLE_REGS_USER, SAMPLE_STACK_USER = 1 << 12, 1 << 13
FLAG_DISABLED, FLAG_EXCLUDE_KERNEL, FLAG_EXCLUDE_HV = 1 << 0, 1 << 5, 1 << 6
IOC_ENABLE, IOC_DISABLE, IOC_RESET = 0x2400, 0x2401, 0x2403
RECORD_LOST, RECORD_SAMPLE = 2, 9
REGS = {"eax": 0, "ebx": 1, "ecx": 2, "edx": 3, "esi": 4, "edi": 5, "ebp": 6, "esp": 7, "eip": 8}  # perf's x86 order
MAX_VAS = 4
RING_PAGES = 32  # a sampling ring a thread: 128 KB, drained every 10 ms


@dataclass(frozen=True)
class Expr:
    """A register, or the u32 at a register plus an offset."""
    reg: str
    off: int | None = None  # None: the register itself

    def __str__(self) -> str:
        if self.off is None:
            return self.reg
        return f"[{self.reg}{self.off:+#x}]" if self.off else f"[{self.reg}]"

    def stack_bytes(self) -> int:
        """Bytes of stack a sample must copy for this value: the kernel takes a multiple of 8."""
        return (self.off + 4 + 7) // 8 * 8 if self.reg == "esp" and self.off is not None and self.off >= 0 else 0

    def value(self, regs: dict[str, int], stack: bytes, read_u32) -> int | None:
        if self.off is None:
            return regs[self.reg]
        if self.stack_bytes():
            return struct.unpack_from("<I", stack, self.off)[0] if len(stack) >= self.off + 4 else None
        try:
            return read_u32((regs[self.reg] + self.off) & 0xFFFFFFFF)
        except OSError:
            return None


@dataclass(frozen=True)
class Target:
    va: int
    expr: Expr | None = None

    def __str__(self) -> str:
        return f"{self.va:#x}" + (f"={self.expr}" if self.expr else "")


def parse_expr(text: str) -> Expr:
    t = text.strip().lower().replace(" ", "")
    if t in REGS:
        return Expr(t)
    m = re.fullmatch(r"\[(e[a-z]{2})(?:([+-])(0x[0-9a-f]+|\d+))?\]", t)
    if not m or m[1] not in REGS:
        raise ValueError(f"{text!r}: use a register ({' '.join(REGS)}) or [REG+OFF]")
    off = int(m[3], 0) if m[3] else 0
    return Expr(m[1], -off if m[2] == "-" else off)


def parse_target(text: str) -> Target:
    va, _, expr = text.partition("=")
    try:
        at = int(va, 16)
    except ValueError:
        raise ValueError(f"{text!r}: a VA is hex, such as 0x412280") from None
    if not 0 < at < 1 << 32:
        raise ValueError(f"{text!r}: a VA is a 32-bit address")
    return Target(at, parse_expr(expr) if expr else None)


def parse_rates(text: str | None) -> list[int | None]:
    """--rates as the windows' rates; [None]: one window at whatever rate the game runs."""
    if not text:
        return [None]
    rates = [int(r) for r in text.split(",")]
    if any(r < 60 for r in rates):
        raise ValueError(f"--rates {text}: each rate is 60 or more")
    return rates


def perf_attr(target: Target) -> bytes:
    """struct perf_event_attr (128 bytes) for an execute breakpoint on target.va, sampling every run if it has an
    expression."""
    a = bytearray(128)
    sample_type = mask = stack = 0
    if target.expr:
        sample_type, mask = SAMPLE_REGS_USER, (1 << REGS[target.expr.reg]) | (1 << REGS["esp"])
        stack = target.expr.stack_bytes()
        if stack:
            sample_type |= SAMPLE_STACK_USER
    # type, size, config, sample_period, sample_type, read_format, flags, wakeup_events, bp_type
    struct.pack_into("<IIQQQQQII", a, 0, PERF_TYPE_BREAKPOINT, 128, 0, 1 if target.expr else 0, sample_type, 0,
                     FLAG_DISABLED | FLAG_EXCLUDE_KERNEL | FLAG_EXCLUDE_HV, 1 if target.expr else 0, HW_BREAKPOINT_X)
    # bp_addr, bp_len, branch_sample_type, sample_regs_user, sample_stack_user
    struct.pack_into("<QQQQI", a, 56, target.va, 8, 0, mask, stack)
    return bytes(a)


def parse_records(data: bytes, regs: list[str], stacked: bool):
    """(regs, stack) for each sample record in data, a run of whole records; ("lost", n) for a lost record."""
    p = 0
    while p + 8 <= len(data):
        kind, _misc, size = struct.unpack_from("<IHH", data, p)
        if size < 8:
            break
        rec = data[p:p + size]
        p += size
        if kind == RECORD_LOST:
            yield "lost", struct.unpack_from("<Q", rec, 16)[0]
        elif kind == RECORD_SAMPLE:
            q = 8
            abi = struct.unpack_from("<Q", rec, q)[0]
            q += 8
            values = {}
            if abi:
                for r in regs:
                    values[r] = struct.unpack_from("<Q", rec, q)[0] & 0xFFFFFFFF
                    q += 8
            stack = b""
            if stacked:
                n = struct.unpack_from("<Q", rec, q)[0]
                stack = rec[q + 8:q + 8 + n]
                if n:
                    dyn = struct.unpack_from("<Q", rec, q + 8 + n)[0]
                    stack = stack[:dyn]
            yield values, stack


@dataclass
class Window:
    """A window's counts and the clock at its ends (oracle.Game.clock records, or None without a clock)."""
    seconds: float
    counts: dict[Target, int]
    before: dict | None = None
    after: dict | None = None
    samples: dict[Target, collections.Counter] = field(default_factory=dict)
    lost: dict[Target, int] = field(default_factory=dict)

    def clock(self) -> dict:
        """Presents, ticks and 60 Hz periods in the window. At 60 the rate clock stands still and a tick is a present
        and a period."""
        if not self.before:
            return {}
        d = {k: (self.after[k] - self.before[k]) & 0xFFFFFFFF for k in ("presents", "ticks", "periods")}
        if self.after["applied"] == 60:
            d["ticks"] = d["periods"] = d["presents"]
        return d

    def summary(self) -> dict:
        clock = self.clock()
        out = {"seconds": round(self.seconds, 3)}
        if clock:
            out["rate"] = self.after["applied"]
            out.update({f"{k}_per_s": round(v / self.seconds, 2) for k, v in clock.items()})
        out["vas"] = {}
        for t, n in self.counts.items():
            row = {"runs": n, "per_s": round(n / self.seconds, 2)}
            if clock.get("periods"):
                row["per_period"] = round(n / clock["periods"], 4)
            if t in self.samples:
                got = sum(self.samples[t].values())
                row["sampled"], row["lost"] = got, self.lost.get(t, 0)
            out["vas"][str(t)] = row
        return out


class Breakpoints:
    """One perf event a VA and thread of pid; a ring for each that samples."""

    def __init__(self, pid: int, targets: list[Target]):
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.targets = targets
        self.fds: dict[Target, list[int]] = {t: [] for t in targets}
        self.rings: list[tuple[Target, mmap.mmap]] = []
        tids = sorted(int(t) for t in os.listdir(f"/proc/{pid}/task"))
        for tid in tids:
            for t in targets:
                buf = ctypes.create_string_buffer(perf_attr(t), 128)
                fd = self.libc.syscall(NR_PERF_EVENT_OPEN, buf, tid, -1, -1, 0)
                if fd < 0:
                    err = ctypes.get_errno()
                    if err == 3:  # ESRCH: the thread ended
                        continue
                    self.close()
                    raise SystemExit(f"perf_event_open {t.va:#x} on thread {tid}: {os.strerror(err)} "
                                     "(see /proc/sys/kernel/perf_event_paranoid and yama/ptrace_scope)")
                self.fds[t].append(fd)
                if t.expr:
                    ring = mmap.mmap(fd, (1 + RING_PAGES) * mmap.PAGESIZE, mmap.MAP_SHARED,
                                     mmap.PROT_READ | mmap.PROT_WRITE)
                    self.rings.append((t, ring))

    def _ioctl(self, request: int) -> None:
        for fds in self.fds.values():
            for fd in fds:
                self.libc.ioctl(fd, request, 0)

    def start(self) -> None:
        self._ioctl(IOC_RESET)
        self._ioctl(IOC_ENABLE)

    def stop(self) -> None:
        self._ioctl(IOC_DISABLE)

    def counts(self) -> dict[Target, int]:
        return {t: sum(struct.unpack("<Q", os.read(fd, 8))[0] for fd in fds) for t, fds in self.fds.items()}

    def drain(self, read_u32, samples: dict[Target, collections.Counter], lost: dict[Target, int]) -> None:
        size = RING_PAGES * mmap.PAGESIZE
        for t, ring in self.rings:
            head, tail = struct.unpack_from("<QQ", ring, 1024)  # data_head, data_tail
            if head == tail:
                continue
            start, end, base = tail % size, head % size, mmap.PAGESIZE
            data = (ring[base + start:base + end] if start < end
                    else ring[base + start:base + size] + ring[base:base + end])
            regs = sorted({t.expr.reg, "esp"}, key=REGS.get)
            for values, stack in parse_records(data, regs, bool(t.expr.stack_bytes())):
                if values == "lost":
                    lost[t] = lost.get(t, 0) + stack
                    continue
                value = t.expr.value(values, stack, read_u32) if values else None
                samples.setdefault(t, collections.Counter())[value] += 1
            struct.pack_into("<Q", ring, 1032, head)

    def close(self) -> None:
        for _, ring in self.rings:
            ring.close()
        for fds in self.fds.values():
            for fd in fds:
                os.close(fd)
        self.rings, self.fds = [], {}


def count_window(pid: int, targets: list[Target], seconds: float, game: oracle.Game | None) -> Window:
    mem = os.open(f"/proc/{pid}/mem", os.O_RDONLY)
    read_u32 = lambda at: struct.unpack("<I", os.pread(mem, 4, at))[0]  # noqa: E731
    bp = Breakpoints(pid, targets)
    samples: dict[Target, collections.Counter] = {t: collections.Counter() for t in targets if t.expr}
    lost: dict[Target, int] = {}
    try:
        before = game.clock() if game else None
        t0 = time.monotonic()
        bp.start()
        while (left := t0 + seconds - time.monotonic()) > 0:
            time.sleep(min(0.01, left))
            bp.drain(read_u32, samples, lost)
        bp.stop()
        t1 = time.monotonic()
        after = game.clock() if game else None
        bp.drain(read_u32, samples, lost)
        return Window(t1 - t0, bp.counts(), before, after, samples, lost)
    finally:
        bp.close()
        os.close(mem)


def show(window: Window, top: int) -> None:
    s = window.summary()
    head = f"window {s['seconds']} s"
    if "rate" in s:
        head += (f", rate {s['rate']}: presents {s['presents_per_s']}/s, ticks {s['ticks_per_s']}/s, "
                 f"periods {s['periods_per_s']}/s")
    print(head)
    for t, row in zip(window.counts, s["vas"].values(), strict=True):
        line = f"  {t.va:#x}: {row['runs']} runs, {row['per_s']}/s"
        if "per_period" in row:
            line += f", {row['per_period']} a 60 Hz period"
        print(line)
        if t.expr:
            got = window.samples.get(t, collections.Counter())
            total = sum(got.values()) or 1
            print(f"    {t.expr}: {row['sampled']} sampled, {row['lost']} lost")
            for value, n in got.most_common(top):
                v = "unreadable" if value is None else f"{value:#x}"
                print(f"      {v}: {n} ({100 * n / total:.1f} %)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    who = ap.add_mutually_exclusive_group(required=True)
    who.add_argument("--root", help="the harness run (its name or path) whose game to count")
    who.add_argument("--pid", type=int, help="the game's pid, for a game the harness did not start")
    ap.add_argument("targets", nargs="+", metavar="VA[=EXPR]")
    ap.add_argument("--seconds", type=float, default=5.0, help="each window's length (default 5)")
    ap.add_argument("--rates", help="comma-separated rates, a window each (needs a --test build in a battle)")
    ap.add_argument("--top", type=int, default=8, help="sampled values shown a VA (default 8)")
    ap.add_argument("--json", help="also write every window's summary and sampled values here")
    args = ap.parse_args(argv)
    try:
        targets = [parse_target(t) for t in args.targets]
        rates = parse_rates(args.rates)
    except ValueError as e:
        ap.error(str(e))
    if len(targets) > MAX_VAS:
        ap.error(f"at most {MAX_VAS} VAs: a thread has 4 debug registers")
    if len(set(t.va for t in targets)) != len(targets):
        ap.error("each VA once")
    if sys.platform != "linux":
        raise SystemExit("hwcount needs Linux perf_event_open")

    pid = args.pid or oracle.game_pid(oracle.run_root(args.root))
    try:
        game = oracle.Game(args.root, pid)
    except SystemExit as e:
        if rates != [None]:
            raise SystemExit(f"--rates needs the rate oracle's clock: {e}") from None
        print(f"no clock ({e}): runs a second only")
        game = None
    was = game.u32(game.true_rate + 16) if game else None
    windows = []
    try:
        for rate in rates:
            if rate is not None:
                game.set_rate(rate)
                time.sleep(0.5)  # let the rate settle
            windows.append(count_window(pid, targets, args.seconds, game))
            show(windows[-1], args.top)
    finally:
        if rates != [None]:
            game.put(game.true_rate + 16, was)
    if args.json:
        out = [w.summary() | {"values": {str(t): {("unreadable" if v is None else f"{v:#x}"): n
                                                  for v, n in c.most_common()} for t, c in w.samples.items()}}
               for w in windows]
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump({"pid": pid, "windows": out}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
