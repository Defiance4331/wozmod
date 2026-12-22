#!/usr/bin/env python3
"""The rate oracle's host: how often each open census candidate (tools/frame_tie.py) runs a 60 Hz period at 60 and
at a high rate in the same scene, from a running --test game (runtime/true_rate_probe.h, the rates block). Linux
only: it reads and writes the game's memory through /proc.

    uv run python tools/frame_tie_oracle.py arm RUN [--per-window K] [--classes C,...] [--only VA,...]
    uv run python tools/frame_tie_oracle.py sample RUN --out OUT.json [--rate 240] [--seconds S] [--cycles C]
                                                 [--skip VA|LO-HI] [--label TEXT] [--drive MODE] [--scene N]
    uv run python tools/frame_tie_oracle.py stop RUN
    uv run python tools/frame_tie_oracle.py verdicts OUT.json... [--current OUT.json...] [--write]

arm writes the sites (the candidates of --classes, default open, and REFERENCES, or --only) to the run's
game/wozmod/rates.bin and starts the oracle. sample alternates the rate (60, then --rate) for --cycles cycles of --seconds each, checks that the
battle kept its clock (ticks a second, 60 Hz periods a second, presents a second at each rate), and writes every
site's counts so far, with the clock record, to OUT (cumulative since arm). --skip leaves the catalogue site at VA,
or every site from LO to HI with both ends included, stock (true_rate.skip_lo/skip_hi), to measure a site before
its fix. verdicts sorts each open candidate by every
OUT given (VERDICTS in frame_tie.py) and with --write rewrites data/frame_tie/verdicts.tsv. --current names the
records played on the runtime as it stands, the rest on an older one: a candidate those alone settle takes their
verdict, since a catalogue fix since then can run it less often (a gated caller), which the older counts pooled in
would hide.
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import os
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

import frame_tie
from wozmod.runtime import layout

RUNS = frame_tie.checkout.work() / "runtime-tests"
REFERENCES = {
    0x4433C6: "burning-area count unit+0xCC (issue 20): every character step unfixed (--skip 0x4433C6)",
    0x464879: "Musou gauge spend 0x464830 (the drain), a catalogue gate since f2bef63: every character update in a "
              "Musou unfixed (--skip 0x464879), once a 60 Hz period fixed",
    0x41773C: "Musou charge call, a catalogue gate (when once): once a 60 Hz period",
    0x412280: "character step entry, a catalogue patch: every tick",
}
REG = {"eax": 0, "ecx": 1, "edx": 2, "ebx": 3, "esp": 4, "ebp": 5, "esi": 6, "edi": 7}
PROBE_H = layout.C_SOURCE.with_name("true_rate_probe.h").read_text(encoding="utf-8")
PROBE = layout.defines(PROBE_H)
RATE_SITE = layout.c_struct("rate_site", PROBE_H)
RATES_COUNTS = ("windows", "periods", "rotating", "armings", "skipped")


def run_root(run: str) -> Path:
    return Path(run) if run.startswith("/") else RUNS / run


def game_pid(root: Path) -> int:
    """The pid of the game the harness runs in root."""
    want = f"MUSOU_HARNESS_ROOT={root}".encode()
    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            if comm.read_text(encoding="ascii").strip() == "OROCHI_Z.exe" and want in (comm.parent / "environ").read_bytes().split(b"\0"):
                return int(comm.parent.name)
        except OSError:
            continue
    raise SystemExit(f"no game for {root}")


class Block:
    """A block of the runtime in the running game. block["state"] reads or sets a u32 field by its name in the C
    struct; an array field reads as a list and cannot be set."""

    def __init__(self, fd: int, at: int, block: layout.CStruct):
        self.fd, self.at, self.members = fd, at, block.members

    def __getitem__(self, name: str) -> int | list[int]:
        offset, code = self.members[name]
        return layout.CMember(0, code).read(os.pread(self.fd, struct.calcsize(code), self.at + offset))

    def __setitem__(self, name: str, value: int) -> None:
        offset, code = self.members[name]
        os.pwrite(self.fd, struct.pack(code, value), self.at + offset)


class Game:
    def __init__(self, run: str | None, pid: int | None = None):
        self.root = run_root(run) if run else None
        self.pid = pid or game_pid(self.root)
        self.fd = os.open(f"/proc/{self.pid}/mem", os.O_RDWR)
        self.rates = self.block(b"ENRT-RATES-BLK\0\0", "rates", PROBE_H)
        self.true_rate = self.block(b"ENRT-TRUE-RATE\0\0", "true_rate", layout.SOURCE)
        self.stats = self.block(b"ENRT-HFR-STATS\0\0", "hfr_stats", layout.SOURCE)

    def block(self, magic: bytes, name: str, source: str) -> Block:
        """The block with this magic, laid out as the variable name in the C source."""
        return Block(self.fd, self.find(magic), layout.c_struct(name, source))

    def find(self, magic: bytes) -> int:
        with open(f"/proc/{self.pid}/maps", encoding="ascii") as maps:
            for line in maps:
                lo, hi = (int(x, 16) for x in line.split()[0].split("-"))
                if 0x68000000 <= lo < 0x69000000 and "r" in line.split()[1]:
                    at = os.pread(self.fd, hi - lo, lo).find(magic)
                    if at >= 0:
                        return lo + at
        raise SystemExit(f"no {magic!r} block: not a --test build with the rate oracle")

    def u32(self, at: int) -> int:
        return struct.unpack("<I", os.pread(self.fd, 4, at))[0]

    def clock(self) -> dict:
        return {"t": time.monotonic(), "ticks": self.true_rate["ticks"], "periods": self.true_rate["periods"],
                "presents": self.stats["presents"], "applied": self.true_rate["applied"]}

    def set_rate(self, rate: int) -> None:
        self.true_rate["rate"] = rate
        end = time.monotonic() + 5
        while self.true_rate["applied"] != rate:
            if time.monotonic() > end:
                raise SystemExit(f"the game did not take rate {rate} (applied {self.true_rate['applied']}): "
                                 "not in a battle or an event?")
            time.sleep(0.05)


def site_records(candidates: list[frame_tie.Candidate], extra: dict[int, str], image: frame_tie.Image) -> bytes:
    md = frame_tie._decoder()
    rows = {}
    for c in candidates:
        base, index, scale, disp, segment = c.write
        b = REG.get(md.reg_name(base), 8) if base else 8
        i = REG.get(md.reg_name(index), 8) if index else 8
        unreadable = (base and b == 8) or (index and i == 8)
        if unreadable or (segment and md.reg_name(segment) in ("fs", "gs")):
            b = 9
        rows[c.va] = (b, i, scale or 1, disp)
    for va in extra:
        rows.setdefault(va, (9, 8, 1, 0))
    out = bytearray(struct.pack("<I", len(rows)))
    for va in sorted(rows):
        stock = image.read(va, 16)
        ins = frame_tie.decode_one(md, stock, va)
        b, i, scale, disp = rows[va]
        out += struct.pack("<IBBBBI16s", va, ins.size, b, i, scale, disp, stock)
    return bytes(out)


def starts_like_a_function(c: frame_tie.Candidate, image: frame_tie.Image) -> bool:
    """Whether c's function starts on 16 bytes after int3 padding. Bytes that no call reaches may be data otherwise, and
    an int3 there would change what the game reads."""
    return c.fn % 16 == 0 and image.read(c.fn - 1, 1) == b"\xcc"


def arm(args) -> int:
    g = Game(args.run)
    if g.rates["state"] == PROBE["PROBE_RUNNING"]:
        raise SystemExit("the oracle is already armed in this run: stop it first")
    g.rates["command"] = 0
    g.rates["state"] = PROBE["PROBE_IDLE"]
    result = frame_tie.load_census(frame_tie.CACHE)
    image = frame_tie.Image.load(frame_tie.inputs()[0])
    if args.only:
        wanted = {int(v, 16) for v in args.only.split(",")}
        cands = [c for c in result.candidates if c.va in wanted]
        extra = {v: "" for v in wanted}
    else:
        classes = set(args.classes.split(","))
        cands = [c for c in result.candidates if c.klass in classes
                 and (c.klass != "no-way-in" or starts_like_a_function(c, image))]
        extra = REFERENCES
    (g.root / "game" / "wozmod" / "rates.bin").write_bytes(site_records(cands, extra, image))
    g.rates["per_window"] = args.per_window
    g.rates["command"] = PROBE["PROBE_START"]
    end = time.monotonic() + 10
    while g.rates["state"] not in (PROBE["PROBE_RUNNING"], PROBE["PROBE_FAILED"]):
        if time.monotonic() > end:
            raise SystemExit("the game never read rates.bin (the command runs at the message pump)")
        time.sleep(0.1)
    state = g.rates["state"]
    print(f"state {state} sites {g.rates['count']} per window {g.rates['per_window']}")
    return 0 if state == PROBE["PROBE_RUNNING"] else 1


def site_row(raw: bytes, at: int) -> dict:
    """The counts of the struct rate_site at at in raw, as a record holds them: windows (w), periods (p) and hits (h)
    at 60 and above it."""
    s = {name: member.read(raw, at) for name, member in RATE_SITE.members.items()}
    (w60, w_hi), (p60, p_hi), (h60, h_hi) = s["windows"], s["periods"], s["hits"]
    return {"va": s["va"], "at": s["at"], "w60": w60, "w_hi": w_hi, "p60": p60, "p_hi": p_hi, "h60": h60, "h_hi": h_hi,
            "stack": s["stack"], "heap": s["heap"], "last": s["last"], "disp": s["disp"], "state": s["state"],
            "ran": s["ran"]}


def snapshot(g: Game) -> list[dict]:
    count, size = g.rates["count"], g.rates["size"]
    if size != RATE_SITE.size:
        raise SystemExit(f"struct rate_site is {size} bytes in the game, {RATE_SITE.size} here")
    raw = os.pread(g.fd, count * size, g.rates["site"])
    return [site_row(raw, k * size) for k in range(count)]


def skip_range(text: str) -> tuple[int, int]:
    """--skip VA or LO-HI (hex, both ends included) as the runtime's half-open [skip_lo, skip_hi): a site whose VA
    is HI is left stock too."""
    lo, _, hi = text.partition("-")
    lo, hi = int(lo, 16), int(hi or lo, 16)
    if hi < lo:
        raise SystemExit(f"--skip {text}: HI below LO")
    return lo, hi + 1


def sample(args) -> int:
    g = Game(args.run)
    if g.rates["state"] != PROBE["PROBE_RUNNING"]:
        raise SystemExit("the oracle is not armed: run arm first")
    if args.skip:
        lo, hi = skip_range(args.skip)
        g.set_rate(60)
        g.true_rate["skip_lo"], g.true_rate["skip_hi"] = lo, hi
    phases = []
    if args.drive != "idle":
        total = args.cycles * 2 * (args.seconds + 1.5) + 5
        threading.Thread(target=drive, args=(g, args.drive, time.monotonic() + total, args.scene),
                         daemon=True).start()
    for _ in range(args.cycles):
        for rate in (60, args.rate):
            g.set_rate(rate)
            time.sleep(0.5)
            a = g.clock()
            w0 = g.rates["windows"]
            time.sleep(args.seconds)
            b = g.clock()
            w1 = g.rates["windows"]
            dt = b["t"] - a["t"]
            phases.append({"rate": rate, "seconds": round(dt, 3),
                           "ticks_per_s": round((b["ticks"] - a["ticks"]) / dt, 2) if rate != 60 else None,
                           "periods_per_s": round((b["periods"] - a["periods"]) / dt, 2) if rate != 60 else None,
                           "presents_per_s": round((b["presents"] - a["presents"]) / dt, 2),
                           "windows_per_s": round(sum(w1[k] - w0[k] for k in range(2)) / dt, 2)})
            print(json.dumps(phases[-1]))
    g.set_rate(60)
    if args.skip:
        g.true_rate["skip_lo"], g.true_rate["skip_hi"] = 0, 0
    record = {"label": args.label or args.drive, "run": str(g.root.name), "drive": args.drive, "phases": phases,
              **{name: g.rates[name] for name in RATES_COUNTS}, "sites": snapshot(g)}
    Path(args.out).write_text(json.dumps(record), encoding="utf-8")
    ran = sum(s["ran"] for s in record["sites"])
    print(f"sites {len(record['sites'])} ran {ran} rotating {record['rotating']} skipped {record['skipped']}")
    for s in record["sites"]:
        if s["va"] in REFERENCES:
            print(f"  {s['va']:#x} {rate_line(s)}")
    return 0


LIFE, MUSOU_MAX, MUSOU = 0x7DDCB2, 0x7DDCB6, 0x7DDCB8
TRUE_MUSOU_LIFE = 49  # the stock game starts a True Musou at life under 50 (0x42FEE2)
DRIVES = {
    "idle": "nothing",
    "fight": "attacks in turn: normal, normal, charge, special (j j i o)",
    "musou": "the Musou gauge held full, Musou pressed (l)",
    "true-musou": "the Musou gauge held full and life under 50, Musou pressed (send keep without life first)",
    "horse": "mount, then ride forward and attack (w held, j)",
    "items": "attacks and walking in a square (j, w a s d)",
    "event": "the stage's event sub-scene --scene played again whenever none plays (an event ticks as scene 6)",
}
SCENE_STATE, SCENE_BUSY = 0x801AA8, 0x8038000


def drive(g: Game, mode: str, until: float, scene: int = 0) -> None:
    """Act in the battle until the monotonic time until: the harness's keys, and the gauges poked every 0.1 s."""
    harness = [sys.executable, str(frame_tie.REPO / "tools" / "game_harness.py")]
    key = lambda *k, hold=None: subprocess.run(
        harness + ["key", *k, "--root", str(g.root)] + (["--hold", str(hold)] if hold else []), capture_output=True)
    word = lambda at: struct.unpack("<H", os.pread(g.fd, 2, at))[0]
    put = lambda at, v: os.pwrite(g.fd, struct.pack("<H", v), at)

    def gauges():
        while time.monotonic() < until:
            if mode in ("musou", "true-musou"):
                put(MUSOU, word(MUSOU_MAX))
            if mode == "true-musou":
                put(LIFE, TRUE_MUSOU_LIFE)
            time.sleep(0.1)

    threading.Thread(target=gauges, daemon=True).start()
    while mode == "event" and time.monotonic() < until:
        if not g.u32(SCENE_STATE) & SCENE_BUSY:
            subprocess.run(harness + ["scene", str(scene), "--root", str(g.root)], capture_output=True)
        time.sleep(0.5)
    if mode == "horse":
        subprocess.run(harness + ["mount", "--root", str(g.root)], capture_output=True)
    plan = {"fight": [("j",), ("j",), ("i",), ("o",)], "musou": [("l",)], "true-musou": [("l",)],
            "horse": [("w", 3), ("j",)], "items": [("j",), ("w", 1), ("a", 1), ("s", 1), ("d", 1)]}.get(mode, [])
    k = 0
    while plan and time.monotonic() < until:
        step = plan[k % len(plan)]
        key(step[0], hold=step[1] if len(step) > 1 else None)
        k += 1
    while time.monotonic() < until:
        time.sleep(0.2)


def per_period(hits: int, periods: int) -> float | None:
    return hits / periods if periods else None


def rate_line(s: dict) -> str:
    r60, rhi = per_period(s["h60"], s["p60"]), per_period(s["h_hi"], s["p_hi"])
    f = lambda r: "-" if r is None else f"{r:.2f}"
    ratio = f"{rhi / r60:.2f}" if r60 and rhi is not None else "-"
    return (f"runs a period: 60 {f(r60)} ({s['h60']}/{s['p60']}), high {f(rhi)} ({s['h_hi']}/{s['p_hi']}), "
            f"ratio {ratio}; stack {s['stack']} other {s['heap']}")


def stop(args) -> int:
    g = Game(args.run)
    g.rates["command"] = PROBE["PROBE_STOP"]
    time.sleep(0.5)
    g.rates["command"] = 0
    print("state", g.rates["state"])
    return 0


def combine(records: list[dict]) -> dict[int, dict]:
    """Each site's counts summed over the records (each record is one arm's cumulative counts)."""
    total: dict[int, dict] = {}
    for rec in records:
        for s in rec["sites"]:
            t = total.setdefault(s["va"], collections.Counter())
            for k in ("h60", "p60", "h_hi", "p_hi", "stack", "heap", "ran"):
                t[k] += s[k]
            t.setdefault("labels", set())
            if s["ran"]:
                t["labels"].add(rec["label"])
                t["last"] = s.get("last", 0)
    return total


def classify(t: dict) -> tuple[str, str]:
    """(verdict, evidence) for one site's combined counts. stock-paced only when the high-rate runs a period are,
    within two standard deviations of both counts, under twice the 60 ones; anything else that ran is per-tick (to
    judge)."""
    if not t["ran"]:
        return "unexercised", "never ran"
    ev = (f"60: {t['h60']}/{t['p60']} periods, high: {t['h_hi']}/{t['p_hi']}; writes stack {t['stack']} "
          f"other {t['heap']}; {','.join(sorted(t['labels']))}")
    if t["heap"] == 0 and t["stack"] > 0:
        return "stack-only", ev
    if t["p60"] and t["p_hi"] and t["h60"]:
        lo60 = max(t["h60"] - 2 * math.sqrt(t["h60"]), 0.5) / t["p60"]
        hi_hi = (t["h_hi"] + 2 * math.sqrt(t["h_hi"]) + 1) / t["p_hi"]
        if hi_hi < 2 * lo60:
            return "stock-paced", ev
    return "per-tick", ev


def prefer_current(total: dict[int, dict], current: dict[int, dict]) -> dict[int, dict]:
    """Each site's counts: the current runtime's alone where they settle it (stock-paced or stack-only), else every
    record's pooled. The older runtime may have run it more often through a caller fixed since (area lights run
    from storm rolls now gated), and its counts would keep it per-tick; counts that do not settle it are pooled, so
    a site the current records ran a few times keeps what the older ones showed."""
    out = dict(total)
    for va, t in current.items():
        if t["ran"] and classify(t)[0] in ("stock-paced", "stack-only"):
            out[va] = t
    return out


def kept_clock(record: dict) -> bool:
    """Whether every high-rate phase kept the clock: ticks and presents at the rate (within 5 %), 60 periods a second.
    A machine too busy for the presents runs ticks back to back, and steps taken once a drawn frame then count low."""
    return all(p["rate"] == 60 or (p["ticks_per_s"] >= 0.95 * p["rate"] and p["presents_per_s"] >= 0.95 * p["rate"]
                                   and p["periods_per_s"] >= 57) for p in record["phases"])


def ledger(opened: list[frame_tie.Candidate], total: dict[int, dict], rows: dict[str, frame_tie.Row]
           ) -> tuple[list[str], collections.Counter]:
    """The ledger's lines for the open candidates from the records' combined counts, and the count per verdict. A
    reading verdict stands whatever the counts say; a row whose verdict stays keeps its note (a per-tick row left
    unjudged says why), and a per-tick row with no note is one no reading has judged yet."""
    lines = ["# The frame-tie ledger (tools/frame_tie.py): a verdict for every open census candidate, by VA or",
             "# fn:VA (every open candidate of that function without its own row). Verdicts: frame_tie.VERDICTS.",
             "key\tverdict\tevidence\tnote"]
    verdict, notes, whole = {}, {}, {}
    counts: collections.Counter = collections.Counter()
    for c in opened:
        t = total.get(c.va)
        v, ev = classify(t) if t else ("unexercised", "not armed")
        old = frame_tie.verdict(c, rows)
        if old and old.verdict in frame_tie.READ:
            v = old.verdict
        if old and old.verdict == v:
            notes[c.va] = old.note
            if old.key.startswith("fn:"):
                whole[c.va] = old
        verdict[c.va] = (v, ev)
        counts[v] += 1
    by_fn = collections.defaultdict(list)
    for c in opened:
        by_fn[c.fn].append(c)
    for fn in sorted(by_fn):
        cs = by_fn[fn]
        if all(c.va in whole for c in cs):
            old = whole[cs[0].va]
            lines.append(f"{old.key}\t{old.verdict}\t{old.evidence}\t{old.note}")
            continue
        if {verdict[c.va][0] for c in cs} == {"unexercised"} and not any(notes.get(c.va) for c in cs):
            lines.append(f"fn:{fn:#x}\tunexercised\t{len(cs)} candidates never ran\t")
            continue
        for c in cs:
            v, ev = verdict[c.va]
            lines.append(f"{c.va:#x}\t{v}\t{ev}\t{notes.get(c.va, '')}")
    return lines, counts


def load_records(paths: list[str]) -> list[dict]:
    """The records that kept the clock; the others are named and left out."""
    kept = []
    for path in paths:
        record = json.loads(Path(path).read_text(encoding="utf-8"))
        if kept_clock(record):
            kept.append(record)
        else:
            print(f"left out {path}: a high-rate phase lost ticks or presents (the machine was busy)", file=sys.stderr)
    return kept


def totals(older: list[str], current: list[str]) -> dict[int, dict]:
    """Each site's counts over the records at these paths (verdicts' rule for --current, prefer_current)."""
    old, new = load_records(older), load_records(current)
    return prefer_current(combine(old + new), combine(new))


def verdicts(args) -> int:
    result = frame_tie.load_census(frame_tie.CACHE)
    opened = [c for c in result.candidates if c.klass == "open"]
    lines, counts = ledger(opened, totals(args.records, args.current), frame_tie.read_ledger())
    for v, n in sorted(counts.items()):
        print(f"{v:12} {n}")
    if args.write:
        frame_tie.LEDGER.parent.mkdir(parents=True, exist_ok=True)
        frame_tie.LEDGER.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {frame_tie.LEDGER}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    a = sub.add_parser("arm")
    a.add_argument("run")
    a.add_argument("--per-window", type=int, default=256)
    a.add_argument("--only", help="comma-separated VAs instead of the candidates and the references")
    a.add_argument("--classes", default="open", help="census classes to arm, comma-separated (default open)")
    s = sub.add_parser("sample")
    s.add_argument("run")
    s.add_argument("--out", required=True)
    s.add_argument("--rate", type=int, default=240)
    s.add_argument("--seconds", type=float, default=20)
    s.add_argument("--cycles", type=int, default=2)
    s.add_argument("--skip", help="VA or LO-HI hex, both ends included: catalogue sites left stock while sampling")
    s.add_argument("--label", default="")
    s.add_argument("--drive", choices=DRIVES, default="idle", help="what the player does while sampling")
    s.add_argument("--scene", type=int, default=0, help="the sub-scene the event drive plays")
    t = sub.add_parser("stop")
    t.add_argument("run")
    v = sub.add_parser("verdicts")
    v.add_argument("records", nargs="*")
    v.add_argument("--current", nargs="*", default=[], help="records played on the runtime as it stands")
    v.add_argument("--write", action="store_true")
    args = ap.parse_args(argv)
    return {"arm": arm, "sample": sample, "stop": stop, "verdicts": verdicts}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
