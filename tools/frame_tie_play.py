#!/usr/bin/env python3
"""Play the frame-tie scenarios: each battle at 60 and at a high rate with the same scripted play, the gameplay
outcomes compared a game second at a time, and the census candidates the play ran counted (coverage). Linux only:
it reads and writes the game's memory through /proc, as tools/frame_tie_oracle.py does.

    uv run python tools/frame_tie_play.py run [NAME...] [--parallel 2] [--out DIR] [--cycles 4] [--seconds 12]
    uv run python tools/frame_tie_play.py run --attach RUN NAME        # in a game already up in that battle
    uv run python tools/frame_tie_play.py compare RECORD...            # outcome differences, cycle by cycle
    uv run python tools/frame_tie_play.py diverge A.json B.json        # two launches sample by sample (determinism)
    uv run python tools/frame_tie_play.py coverage RECORD... [--ledger OLD.tsv] [--tsv OUT]  # unexercised, by function
    uv run python tools/frame_tie_play.py watch RUN 0xADDRESS [--len 2]  # who writes a flagged field, at both rates

The scenarios are data/frame_tie/scenarios.toml. A scenario's run stages a --test game (tools/run_check.py --to its
route, at display.fps = the high rate), sets the battle up (harness actions), arms the rate oracle on every open
census candidate (frame_tie_oracle arm), then plays a warm-up phase at 60 (the oracle's first-run traps) and
`cycles` cycles of a 60 phase and a high-rate phase, in turn first (60 then high, high then 60, ...). Each phase
plays the same seeded list of moves (aim at the nearest enemy, attack strings, Musou, jumps, the horse, items,
scenes ...: MOVES) and samples the game's state every SAMPLE steps of the battle timer 0x801ECC (60 a second of
battle time at any rate; it stands still in an event and in VS): the unit table, the player's character, the KO
counts and the weather. A record (DIR/NAME.json) holds the oracle's per-site counts, in the form frame_tie_oracle
verdicts reads, and each phase's outcome rates: for every 16-bit word and float of the unit records and of the
player's character, the sum of its changes a game second, named ones (life, Musou, distance moved, KOs), and the
battle timer's steps a real second.

compare flags an outcome (at least MIN_CYCLES whole cycles) in two ways, each confirmed by a rank test of the sample
intervals' changes (p under ALPHA): it is more than FACTOR times higher at the high rate than in the 60 phase beside
it in every cycle, or lower (what is stepped every tick throughout); or, over the intervals in which it changed, its
change a 60 Hz period differs by more than FACTOR, with every phase in which it changed beyond every such phase of
the other rate (a counter stepped each tick only while something happens that some cycles never meet: a wall
slide). How often an intermittent outcome changes is not judged: which phases meet the wall is the battle's chance,
and the null test showed it. Two launches never play the same battle (diverge: the battle RNG
0x140A38C is seeded from the boot's clock, 0x5DFB72, and the harness's keys land on whatever tick is current), so
each rate is judged against its neighbour in the same run; a run played at 60 alone (--rates 60,60) shows what the
rule flags with no rate difference (the null test). coverage counts, by function, the open candidates the ledger
calls unexercised that ran in the records, and those still unexercised.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import threading
import time
import tomllib
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

import frame_tie
import frame_tie_oracle as oracle

REPO = frame_tie.REPO
SCENARIOS = REPO / "data" / "frame_tie" / "scenarios.toml"
OUT = frame_tie.checkout.work() / "frame-tie" / "play"
SAMPLE = 15  # 60 Hz periods between samples: four a game second
FACTOR = 2.0  # compare: the gap, as a ratio, between the nearest high-rate and 60 phases that flags an outcome
LAUNCHES = 3  # tries at a scenario's battle
MIN_RATE = 1.0  # compare: an outcome that changes less than this a game second in every phase is not judged
FLOAT_MOVED = 1e-3  # compare: a float slot changing less than this a second is a count read as a float (a denormal)
MIN_CYCLES = 3  # compare: the whole cycles a record needs to be judged
ALPHA = 1e-4  # compare: the rank tests' p under which a gap counts (some 600 outcomes a record)
MIN_CHANGES = 8  # compare: the intervals a side needs in which an intermittent outcome changed

# Game state (unit table: tools/game_harness.py; KO counts: update_hud_ko_flash 0x574AA0; timer: timers.toml)
UNITS, UNIT_SIZE, UNIT_COUNT = 0x7DDC30, 0xD0, 255
U_SQUAD, U_ACTOR, U_FLAGS, U_LIFE_MAX, U_LIFE, U_MUSOU_MAX, U_MUSOU = 0x10, 0x14, 0xBC, 0x80, 0x82, 0x86, 0x88
SQUAD_ARMY = 0x77  # 0 the player's side, 1 the enemy, 2 an ally (runtime SQUAD_ARMY)
ACTOR_AT = 0x40
CHARACTER, CHARACTER_SIZE = 0x9DE420, 0x2200  # player 1's character
KO_COUNTS = (0x801AD8, 0x801B00, 0x801B28)  # the three team members'
TIMER, WEATHER = 0x801ECC, 0xC24480
TIMER_CAP = 0x34BC0  # 60 minutes; each tick stores it (0x4AFB41) before the stepped value (0x4AFB4D) under it
STORM = 3  # the weather update_player_area_lights 0x51A740 rolls lightning in


# ---- the state and its outcome rates (pure: tests/test_frame_tie_play.py)

@dataclass
class Snapshot:
    periods: int  # the battle timer's steps since the phase began: 60 Hz periods of battle time
    timer: int
    ko: int
    weather: int
    units: bytes  # the unit table
    army: dict[int, int]  # used unit -> its squad's army
    at: dict[int, tuple[float, float, float]]  # used unit -> its actor's x, y, z
    character: bytes  # player 1's character

    def used(self) -> list[int]:
        return [i for i in range(len(self.units) // UNIT_SIZE)
                if struct.unpack_from("<I", self.units, i * UNIT_SIZE + U_FLAGS)[0] & 1]

    def u16(self, unit: int, offset: int) -> int:
        return struct.unpack_from("<H", self.units, unit * UNIT_SIZE + offset)[0]

    def fingerprint(self) -> dict:
        """What diverge compares: the used units with their side, life, Musou and place (to a world unit)."""
        rows = [(i, self.army.get(i, 9), self.u16(i, U_LIFE), self.u16(i, U_MUSOU),
                 *(round(v) for v in self.at.get(i, (0, 0, 0)))) for i in self.used()]
        return {"periods": self.periods, "timer": self.timer, "ko": self.ko,
                "units": len(rows), "crc": zlib.crc32(repr(rows).encode()),
                "player": rows[0][2:] if rows and rows[0][0] == 0 else None}


def _u16_changes(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    d = np.abs(a.astype(np.int64) - b.astype(np.int64))
    return np.minimum(d, 0x10000 - d)


def _f32_changes(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    with np.errstate(invalid="ignore", over="ignore"):
        d = np.abs(a.astype(np.float64) - b.astype(np.float64))
        sane = np.isfinite(d) & (np.abs(a) < 1e6) & (np.abs(b) < 1e6)
        sane &= ((a == 0) | (np.abs(a) >= 1e-6)) & ((b == 0) | (np.abs(b) >= 1e-6))  # a small count reads as a denormal
    return np.where(sane, d, 0.0)


def changes(prev: Snapshot, cur: Snapshot) -> dict[str, float]:
    """How much each outcome changed from one sample to the next. Unit fields sum over the units used in both under
    the same squad (a unit freed and taken again is another unit); the generic fields are each 16-bit word (wrapping)
    and each 4-byte float of the record."""
    out: dict[str, float] = collections.defaultdict(float)
    same = [i for i in cur.used() if i in set(prev.used())
            and prev.units[i * UNIT_SIZE + U_SQUAD:i * UNIT_SIZE + U_SQUAD + 4]
            == cur.units[i * UNIT_SIZE + U_SQUAD:i * UNIT_SIZE + U_SQUAD + 4]]
    if same:
        rows = np.array(same)
        a = np.frombuffer(prev.units, dtype="<u2").reshape(-1, UNIT_SIZE // 2)[rows]
        b = np.frombuffer(cur.units, dtype="<u2").reshape(-1, UNIT_SIZE // 2)[rows]
        for k, v in enumerate(_u16_changes(a, b).sum(axis=0)):
            out[f"unit+{2 * k:#04x}/u16"] = float(v)
        fa = np.frombuffer(prev.units, dtype="<f4").reshape(-1, UNIT_SIZE // 4)[rows]
        fb = np.frombuffer(cur.units, dtype="<f4").reshape(-1, UNIT_SIZE // 4)[rows]
        for k, v in enumerate(_f32_changes(fa, fb).sum(axis=0)):
            out[f"unit+{4 * k:#04x}/f32"] = float(v)
    ca, cb = np.frombuffer(prev.character, dtype="<u2"), np.frombuffer(cur.character, dtype="<u2")
    for k in np.nonzero(ca != cb)[0]:
        out[f"character+{2 * int(k):#06x}/u16"] = float(_u16_changes(ca[k:k + 1], cb[k:k + 1])[0])
    fa, fb = np.frombuffer(prev.character, dtype="<f4"), np.frombuffer(cur.character, dtype="<f4")
    moved = _f32_changes(fa, fb)
    for k in np.nonzero(moved)[0]:
        out[f"character+{4 * int(k):#06x}/f32"] = float(moved[k])
    for i in same:
        if i in prev.at and i in cur.at:
            step = math.dist((prev.at[i][0], prev.at[i][2]), (cur.at[i][0], cur.at[i][2]))
            side = "player" if i == 0 else {1: "enemies", 0: "allies", 2: "allies"}.get(cur.army.get(i), "others")
            out[f"{side}/moved"] += step
        side = "player" if i == 0 else {1: "enemies"}.get(cur.army.get(i), "allies")
        out[f"{side}/life lost"] += max(prev.u16(i, U_LIFE) - cur.u16(i, U_LIFE), 0)
        out[f"{side}/life gained"] += max(cur.u16(i, U_LIFE) - prev.u16(i, U_LIFE), 0)
        out[f"{side}/musou gained"] += max(cur.u16(i, U_MUSOU) - prev.u16(i, U_MUSOU), 0)
        out[f"{side}/musou spent"] += max(prev.u16(i, U_MUSOU) - cur.u16(i, U_MUSOU), 0)
    out["battle/KOs"] = float(max(cur.ko - prev.ko, 0))
    out["battle/weather changes"] = float(cur.weather != prev.weather)
    gone = set(prev.used()) - set(cur.used())
    out["battle/units freed"] = float(len(gone))
    out["battle/units taken"] = float(len(set(cur.used()) - set(prev.used())))
    return dict(out)


def rates(samples: list[Snapshot]) -> dict[str, float]:
    """Each outcome's changes a game second over a phase's samples (game time from the 60 Hz periods)."""
    total: dict[str, float] = collections.defaultdict(float)
    for a, b in zip(samples, samples[1:], strict=False):
        for k, v in changes(a, b).items():
            total[k] += v
    seconds = (samples[-1].periods - samples[0].periods) / 60 if len(samples) > 1 else 0
    return {k: v / seconds for k, v in total.items()} if seconds else {}


def steps(samples: list[Snapshot]) -> list[list]:
    """Each sample interval's [60 Hz periods, {outcome: change}] (nonzero changes only): the events compare pools."""
    return [[b.periods - a.periods, {k: round(v, 4) for k, v in changes(a, b).items() if v}]
            for a, b in zip(samples, samples[1:], strict=False)]


@dataclass
class Finding:
    scenario: str
    outcome: str
    at60: list[float]  # each cycle's 60 phase, a game second
    high: list[float]  # each cycle's high-rate phase, in the same order
    rate: int
    pooled60: float = 0.0  # over every 60 phase's intervals, a game second
    pooled_high: float = 0.0
    p: float = 1.0  # the rank test's chance of a gap this size with no rate difference
    events: tuple[int, int] = (0, 0)  # intervals in which it changed: at 60, at the high rate

    @property
    def ratio(self) -> float:
        """The pooled high-rate rate over the pooled 60 one."""
        return self.pooled_high / self.pooled60 if self.pooled60 else math.inf


def cycles_of(record: dict) -> tuple[int, list[tuple[dict, dict]]]:
    """(the high rate, each whole cycle's (60 phase, high-rate phase)). A record played at 60 alone (run --rates
    60,60) pairs its two phases of each cycle in the order a real run plays them: the null test, where no rate
    differs."""
    phases = [p for p in record["phases"] if p.get("outcomes") or p.get("steps")]  # not one ended unsampled
    rate = max((p["rate"] for p in phases), default=60)
    cycles: dict[int, list[dict]] = collections.defaultdict(list)
    for p in phases:
        cycles[p["cycle"]].append(p)
    out = []
    for cycle in sorted(cycles):
        ps = cycles[cycle]
        if len(ps) != 2:
            continue
        if rate == 60:  # the order the real runs take: the "60" phase first in even cycles, last in odd ones
            out.append((ps[0], ps[1]) if cycle % 2 == 0 else (ps[1], ps[0]))
        elif {p["rate"] for p in ps} == {60, rate}:
            low, high = sorted(ps, key=lambda p: p["rate"])
            out.append((low, high))
    return rate, out


def float_slot(key: str) -> str | None:
    """The float outcome a 16-bit outcome is half of (unit+0x1a/u16 -> unit+0x18/f32), or None."""
    if not (m := re.fullmatch(r"(\w+)\+0x([0-9a-f]+)/u16", key)):
        return None
    offset = int(m.group(2), 16)
    return f"{m.group(1)}+{offset & ~3:#0{len(m.group(2)) + 2}x}/f32"


def rank_test(x: np.ndarray, y: np.ndarray) -> float:
    """Two-sided p of the Mann-Whitney rank test (normal approximation, ties averaged and corrected)."""
    n1, n2 = len(x), len(y)
    if not n1 or not n2:
        return 1.0
    both = np.concatenate([x, y])
    _, inverse, counts = np.unique(both, return_inverse=True, return_counts=True)
    ranks = (np.cumsum(counts) - (counts - 1) / 2)[inverse]
    u = ranks[:n1].sum() - n1 * (n1 + 1) / 2
    n = n1 + n2
    variance = n1 * n2 / 12 * ((n + 1) - float((counts ** 3 - counts).sum()) / (n * (n - 1)))
    if variance <= 0:
        return 1.0
    z = (abs(u - n1 * n2 / 2) - 0.5) / math.sqrt(variance)
    return math.erfc(max(z, 0.0) / math.sqrt(2))


def change_test(x: np.ndarray, y: np.ndarray) -> float:
    """p that two sets of intervals' changes come from one rate: the rank test over every interval (how often and how
    much it changes) or over those in which it changed (how much, where both change as often: a counter stepped each
    tick while something happens), whichever is lower, doubled for the two tries."""
    return min(1.0, 2 * min(rank_test(x, y), rank_test(x[x != 0], y[y != 0])))


def intervals(phases: list[dict]) -> tuple[np.ndarray, np.ndarray, list[dict]]:
    """The sample intervals of phases, pooled: their 60 Hz periods, the phase each is from, and each one's changes."""
    steps = [(j, s) for j, p in enumerate(phases) for s in p.get("steps", []) if s[0] > 0]
    return (np.array([s[0] for _, s in steps], dtype=float), np.array([j for j, _ in steps], dtype=int),
            [s[1] for _, s in steps])


def while_changing(x: np.ndarray, periods: np.ndarray, phase: np.ndarray, y: np.ndarray, periods_y: np.ndarray,
                   phase_y: np.ndarray, factor: float, least: int = MIN_CHANGES) -> bool:
    """Whether the change a period, over the intervals in which the outcome changed, differs by more than factor
    between x's and y's intervals, from at least `least` intervals in two phases or more on each side, with every
    phase's mean beyond every phase of the other side: a step taken per tick while an intermittent state lasts.
    A phase-to-phase swing (a crowd drifting about) leaves phases on both sides of each other."""
    def phase_means(v, p, ph):
        moved = v != 0
        rates, where = np.abs(v[moved] / p[moved]), ph[moved]
        return rates, [rates[where == j].mean() for j in np.unique(where)]
    (rx, mx), (ry, my) = phase_means(x, periods, phase), phase_means(y, periods_y, phase_y)
    if min(len(rx), len(ry)) < least or min(len(mx), len(my)) < 2:
        return False
    if ry.mean() > factor * rx.mean():
        return min(my) > max(mx)
    if ry.mean() * factor < rx.mean():
        return max(my) < min(mx)
    return False


def judge(record: dict, factor: float = FACTOR, floor: float = MIN_RATE, cycles: int = MIN_CYCLES,
          alpha: float = ALPHA) -> tuple[list[Finding], list[dict]]:
    """(findings, noise) of one record. A finding: in every cycle (at least `cycles`) the high-rate phase more than
    factor times the 60 phase next to it, all the same way; or, over the intervals in which it changed, its change a
    period more than factor apart (while_changing); either one with the rank test of the intervals' changes a period
    under alpha (change_test), so a few large changes do not pass for a rate. A cycle's two phases are played back to
    back, the 60 one first in even cycles and last in odd ones, so the battle's own drift favours neither rate.
    Noise: an outcome whose 60 phases differ by factor or more from cycle to cycle."""
    rate, both = cycles_of(record)
    findings, noise = [], []
    if len(both) < cycles:
        return findings, noise
    p60, j60, c60 = intervals([a for a, _ in both])
    phi, jhi, chi = intervals([h for _, h in both])
    if not len(p60) or not len(phi):
        return findings, noise
    seconds60, seconds_hi = p60.sum() / 60, phi.sum() / 60
    column = lambda changes, k: np.array([c.get(k, 0.0) for c in changes])  # noqa: E731
    for k in sorted(set().union(*(set(a["outcomes"]) | set(h["outcomes"]) for a, h in both))):
        x, y = column(c60, k), column(chi, k)
        if (slot := float_slot(k)) and all(2 * np.count_nonzero(column(c, slot)) >= np.count_nonzero(v)
                                           for c, v in ((c60, x), (chi, y))):
            continue  # half of a float that changed with it: its float is judged instead
        a60, ahi = [p["outcomes"].get(k, 0.0) for p, _ in both], [h["outcomes"].get(k, 0.0) for _, h in both]
        r60, rhi = x.sum() / seconds60, y.sum() / seconds_hi
        if max(r60, rhi) < floor:
            continue
        if min(a60) * factor <= max(a60) and max(a60) >= floor:
            noise.append({"outcome": k, "at60": a60, "high": ahi})
        every = all(h > factor * a for a, h in zip(a60, ahi, strict=True)) or \
            all(h * factor < a for a, h in zip(a60, ahi, strict=True))
        if (every or while_changing(x, p60, j60, y, phi, jhi, factor)) and \
                (p := change_test(x / p60, y / phi)) < alpha:
            findings.append(Finding(record["label"], k, a60, ahi, rate, r60, rhi, p,
                                    (int(np.count_nonzero(x)), int(np.count_nonzero(y)))))
    return findings, noise


def diverge(a: list[dict], b: list[dict]) -> dict:
    """Where two runs' samples (fingerprints) taken at the same battle times first differ, field by field: the
    battle timer of the first difference, or None while they agree over every shared sample."""
    at_b = {s["timer"]: s for s in b}
    shared = [(s, at_b[s["timer"]]) for s in a if s["timer"] in at_b]
    first = {key: next((x["timer"] for x, y in shared if x[key] != y[key]), None)
             for key in ("units", "ko", "player", "crc")}
    return {"shared": len(shared), "from": shared[0][0]["timer"] if shared else None,
            "to": shared[-1][0]["timer"] if shared else None, "first_difference": first}


def coverage(records: list[dict], candidates: list[frame_tie.Candidate], rows: dict[str, frame_tie.Row]
             ) -> tuple[dict[int, list[int]], dict[int, list[int]]]:
    """(newly run, still unexercised) open candidates by function: those the ledger calls unexercised, split by
    whether any record saw them run."""
    ran = {s["va"] for r in records for s in r["sites"] if s["ran"]}
    new: dict[int, list[int]] = collections.defaultdict(list)
    left: dict[int, list[int]] = collections.defaultdict(list)
    for c in candidates:
        if c.klass != "open" or (v := frame_tie.verdict(c, rows)) is None or v.verdict != "unexercised":
            continue
        (new if c.va in ran else left)[c.fn].append(c.va)
    return dict(new), dict(left)


# ---- the scenarios

@dataclass
class Scenario:
    name: str
    route: str
    stage: int | None = None
    officers: list[str] = field(default_factory=list)
    setup: list[str] = field(default_factory=list)  # harness actions, "spawn 120", "keep life no-defeat", ...
    moves: dict[str, float] = field(default_factory=dict)  # MOVES name -> weight
    scenes: list[int] = field(default_factory=list)  # the stage sub-scenes the scene move plays
    storm: bool = False  # hold the weather at a storm
    note: str = ""

    @staticmethod
    def load(path: Path = SCENARIOS) -> list[Scenario]:
        out = []
        for row in tomllib.loads(path.read_text(encoding="utf-8"))["scenario"]:  # [explained]: explained()
            s = Scenario(**row)
            unknown = set(s.moves) - set(MOVES)
            if unknown:
                raise ValueError(f"{s.name}: no such move {', '.join(sorted(unknown))}; moves are {', '.join(MOVES)}")
            out.append(s)
        names = [s.name for s in out]
        if len(set(names)) != len(names):
            raise ValueError("two scenarios have one name")
        return out


def plan(scenario: Scenario, cycle: int, count: int = 400) -> list[str]:
    """The moves of one cycle's phases: the same list at both rates (seeded by the scenario and the cycle)."""
    rng = random.Random(f"{scenario.name}/{cycle}")
    names, weights = zip(*sorted(scenario.moves.items()), strict=True)
    return rng.choices(names, weights, k=count)


class Player:
    """One run's moves: the harness's keys and battle actions, and pokes through /proc."""

    def __init__(self, g: oracle.Game, scenario: Scenario):
        import game_harness

        self.g, self.s, self.h = g, scenario, game_harness
        self.scene = 0
        self.rng = random.Random(0)  # the moves' own choices (combo length, direction): reset with each phase
        self.refused: collections.Counter = collections.Counter()

    def ask(self, request: dict) -> dict | None:
        try:
            return self.h.ask(self.g.root, request, timeout=30)
        except Exception as error:  # noqa: BLE001 - a refused move is counted, the play goes on
            self.refused[f"{request['action']}: {str(error)[:80]}"] += 1
            return None

    def keys(self, *names: str, gap: float = 0.12) -> None:
        self.ask({"action": "keys", "keys": list(names), "hold": 0.08, "gap": gap, "settle": 0})

    def hold(self, name: str, seconds: float) -> None:
        self.ask({"action": "key", "key": name, "hold": seconds, "settle": 0})

    def u16(self, at: int) -> int:
        return struct.unpack("<H", os.pread(self.g.fd, 2, at))[0]

    def put16(self, at: int, value: int) -> None:
        os.pwrite(self.g.fd, struct.pack("<H", value), at)

    def nearest_enemy(self) -> tuple[float, float, float, float] | None:
        state = read_state(self.g)
        me = state.at.get(0)
        foes = [p for i, p in state.at.items() if state.army.get(i) == 1 and state.u16(i, U_LIFE)]
        if not me or not foes:
            return None
        t = min(foes, key=lambda p: math.dist((p[0], p[2]), (me[0], me[2])))
        dx, dz = t[0] - me[0], t[2] - me[2]
        d = math.hypot(dx, dz) or 1.0
        return t[0] - dx / d * 150, t[2] - dz / d * 150, math.atan2(dx, dz), d

    def move(self, name: str) -> None:
        MOVES[name](self)


def _aim(p: Player) -> None:
    if (at := p.nearest_enemy()) and at[3] > 200:
        p.ask({"action": "teleport", "x": at[0], "z": at[1], "facing": at[2], "relative": False})


def _musou(p: Player, true: bool = False) -> None:
    p.put16(UNITS + U_MUSOU, p.u16(UNITS + U_MUSOU_MAX))
    if true:  # True Musou: life under a fifth (the keep on life would refill it)
        p.ask({"action": "keep", "keep": ["no-defeat", "no-victory"]})
        p.put16(UNITS + U_LIFE, max(p.u16(UNITS + U_LIFE_MAX) // 10, 1))
    p.hold("l", 2.0)
    if true:
        p.ask({"action": "keep", "keep": ["life", "no-defeat", "no-victory"]})


def _switch(p: Player) -> None:
    # the player's own key (Next Character, on release), not the harness's switch op (the op's 0x6228BB crashes came
    # from `unlock` sent in those battles, which the runtime now refuses there)
    p.keys("period")
    time.sleep(1.0)


def _horse(p: Player) -> None:
    if p.ask({"action": "mount", "slot": 0}) is None:
        return
    p.hold("w", 1.5)
    p.keys("j", "j", "j", "i")
    p.hold("w", 1.0)
    p.keys("m")  # dismount


def _scene(p: Player) -> None:
    if p.s.scenes and not p.g.u32(oracle.SCENE_STATE) & oracle.SCENE_BUSY:
        p.ask({"action": "scene", "number": p.s.scenes[p.scene % len(p.s.scenes)]})
        p.scene += 1
        time.sleep(3)


MOVES = {
    "aim": _aim,  # set down 150 units from the nearest enemy, facing it
    "combo": lambda p: p.keys(*["j"] * p.rng.randint(1, 6)),
    "string": lambda p: p.keys("j", "j", "j", "i", "i"),  # a charge attack after the third normal one
    "charge": lambda p: p.keys("i", "i", "i"),
    "special": lambda p: p.keys("o", "j", "o"),
    "musou": _musou,
    "true-musou": lambda p: _musou(p, true=True),
    "jump": lambda p: p.keys("m", "j", "m", "i"),
    "guard": lambda p: p.hold("Shift_L", 1.0),
    "run": lambda p: p.hold(p.rng.choice("wasd"), 1.0),
    "dash-attack": lambda p: (p.hold("w", 0.8), p.keys("j", "i")),
    "switch": _switch,
    "item": lambda p: p.keys("u"),
    "horse": _horse,
    "call-horse": lambda p: p.keys("slash"),
    "camera": lambda p: p.hold(p.rng.choice("fhtg"), 0.6),
    "scene": _scene,
    "idle": lambda p: time.sleep(1.0),
}


# ---- reading the game

def battle_time(g: oracle.Game) -> int:
    """The battle timer, past the cap the tick stores in it for two instructions before the stepped value (a read
    caught it once in a 240 phase, and sampling waited for a battle time 59 minutes on)."""
    for _ in range(100):
        if (value := g.u32(TIMER)) != TIMER_CAP:
            return value
        time.sleep(0.0005)
    return value  # at the cap for good: 60 minutes into the battle

def read_state(g: oracle.Game, periods: int = 0) -> Snapshot:
    units = os.pread(g.fd, UNIT_SIZE * UNIT_COUNT, UNITS)
    army, at = {}, {}
    for i in range(UNIT_COUNT):
        base = i * UNIT_SIZE
        if not struct.unpack_from("<I", units, base + U_FLAGS)[0] & 1:
            continue
        squad, actor = struct.unpack_from("<II", units, base + U_SQUAD)
        try:
            army[i] = os.pread(g.fd, 1, squad + SQUAD_ARMY)[0] if squad else 9
            if actor:
                at[i] = struct.unpack("<3f", os.pread(g.fd, 12, actor + ACTOR_AT))
        except OSError:
            continue
    ko = sum(struct.unpack("<I", os.pread(g.fd, 4, a))[0] for a in KO_COUNTS)
    return Snapshot(periods, battle_time(g), ko, g.u32(WEATHER), units, army, at,
                    os.pread(g.fd, CHARACTER_SIZE, CHARACTER))


def phase(g: oracle.Game, player: Player, rate: int, seconds: float, moves: list[str], storm: bool, seed: str) -> dict:
    """One phase: the rate set, the moves played from the start of the list, the state sampled every SAMPLE periods."""
    g.set_rate(rate)
    player.rng = random.Random(seed)
    time.sleep(0.5)  # let the first windows settle
    stop = threading.Event()
    done: list[str] = []

    def play():
        for name in moves:
            if stop.is_set():
                break
            player.move(name)
            done.append(name)

    a = g.clock()
    w0 = [g.u32(g.rates + 32), g.u32(g.rates + 36)]
    base = battle_time(g)
    worker = threading.Thread(target=play, daemon=True)
    worker.start()
    samples, prints, mark = [], [], base
    while time.monotonic() - a["t"] < seconds:
        now = battle_time(g)
        if now >= mark:  # on the timer's multiples of SAMPLE, so two launches sample at the same battle times
            if storm:
                os.pwrite(g.fd, struct.pack("<I", STORM), WEATHER)
            s = read_state(g, now - base)
            samples.append(s)
            prints.append(s.fingerprint())
            mark = now - now % SAMPLE + SAMPLE
        time.sleep(0.002)
    stop.set()
    b, timer = g.clock(), battle_time(g)
    w1 = [g.u32(g.rates + 32), g.u32(g.rates + 36)]
    worker.join(timeout=15)
    dt = b["t"] - a["t"]
    return {"rate": rate, "start_ns": round(a["t"] * 1e9), "end_ns": round(b["t"] * 1e9), "seconds": round(dt, 3),
            "ticks_per_s": round((b["ticks"] - a["ticks"]) / dt, 2) if rate != 60 else None,
            "periods_per_s": round((b["periods"] - a["periods"]) / dt, 2) if rate != 60 else None,
            "presents_per_s": round((b["presents"] - a["presents"]) / dt, 2),
            "windows_per_s": round(sum(w1[k] - w0[k] for k in range(2)) / dt, 2),
            "timer_per_s": round(((timer - base) & 0xFFFFFFFF) / dt, 2),
            "moves": collections.Counter(done), "outcomes": rates(samples), "steps": steps(samples), "samples": prints}


def play(g: oracle.Game, scenario: Scenario, rate: int, cycles: int, seconds: float, rates_: list[int] | None = None,
         record: dict | None = None, capture: str | None = None) -> dict:
    """Play the cycles into record (also when the game ends part way: the phases so far and the sites' counts at the
    end of the last one stay in it)."""
    player = Player(g, scenario)
    record = record if record is not None else {}
    record.update({"label": scenario.name, "run": g.root.name, "drive": "play", "phases": [], "refused": player.refused})
    # A warm-up at 60 first, with the first cycle's moves: the first run of each armed site traps, and a high-rate
    # phase that met most of them first lost a third of its ticks (kept_clock then leaves the whole record out).
    record["warmup"] = phase(g, player, 60, seconds, plan(scenario, 0), scenario.storm, f"{scenario.name}/0")
    for cycle in range(cycles):
        moves = plan(scenario, cycle)
        order = rates_ or ((60, rate) if cycle % 2 == 0 else (rate, 60))
        for r in order:
            if capture:
                g.set_rate(r)
                done = harness("video", "phase", "--root", g.root.name, "--seconds", str(seconds + 4),
                               *(["--tick-frames"] if capture == "ticks" else []))
                if done.returncode:
                    raise RuntimeError(done.stderr or done.stdout)
                record["capture"] = json.loads(done.stdout)
                if record["capture"]["clock"] != "game":
                    raise ValueError("capture needs the test runtime A/V probe")
                time.sleep(1)  # pre-roll, verified against the recorded boundaries below
            record["phases"].append(phase(g, player, r, seconds, moves, scenario.storm, f"{scenario.name}/{cycle}")
                                    | {"cycle": cycle})
            record.update({"windows": [g.u32(g.rates + 32), g.u32(g.rates + 36)],
                           "periods": [g.u32(g.rates + 40), g.u32(g.rates + 44)], "rotating": g.u32(g.rates + 48),
                           "armings": g.u32(g.rates + 56), "skipped": g.u32(g.rates + 60),
                           "sites": oracle.snapshot(g) if g.u32(g.rates + 20) == 1 else []})
            shown = {k: v for k, v in record["phases"][-1].items() if k in ("presents_per_s", "timer_per_s", "moves")}
            print(f"{scenario.name}: cycle {cycle} at {r}: {json.dumps(shown)}", flush=True)
    g.set_rate(60)
    return record


def harness(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(REPO / "tools" / "game_harness.py"), *args], capture_output=True,
                          encoding="utf-8", errors="replace")


def launch(scenario: Scenario, install: Path, rate: int, tag: str = "", capture_size: str | None = None) -> str:
    """Stage and boot a --test game at the scenario's battle; the run's name."""
    command = [sys.executable, str(REPO / "tools" / "run_check.py"), "--install", str(install), "--setting",
               f"display.fps={rate}", "--to", scenario.route, "--name", f"ftp-{scenario.name}{'-' + tag if tag else ''}"]
    if capture_size:
        command += ["--video", "--size", capture_size]
    if scenario.stage is not None:
        command += ["--stage", str(scenario.stage)]
    for officer in scenario.officers:
        command += ["--officer", officer]
    for _ in range(LAUNCHES):  # a route can lose a key while the game loads: a fresh run then
        done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", cwd=REPO)
        if found := re.search(r"^run: (\S+)", done.stdout, re.M):
            if done.returncode == 0:
                return found.group(1)
            harness("stop", "--root", found.group(1))
        print(f"{scenario.name}: the game did not reach {scenario.route}: {(done.stdout + done.stderr)[-300:]}", flush=True)
    raise RuntimeError(f"{scenario.name}: no launch reached {scenario.route} in {LAUNCHES}")


def setup(g: oracle.Game, scenario: Scenario) -> list[str]:
    said = []
    for line in scenario.setup:
        out = harness(*line.split(), "--root", str(g.root))
        said.append(f"{line}: {(out.stdout or out.stderr).strip()[:160]}")
    return said


def one(scenario: Scenario, args) -> Path:
    out = Path(args.out) / f"{scenario.name}.json"
    rate = int(args.rates) if args.capture else args.rate
    run = args.attach or launch(scenario, args.install, rate, args.tag, args.capture_size if args.capture else None)
    record: dict = {}
    try:
        g = oracle.Game(run)
        notes = setup(g, scenario)
        if g.u32(g.rates + 20) == 1:
            oracle.stop(argparse.Namespace(run=run))
        if not args.no_oracle:
            oracle.arm(argparse.Namespace(run=run, per_window=args.per_window, only=None, classes="open"))
        record["setup"] = notes
        play(g, scenario, args.rate, args.cycles, args.seconds,
             [int(r) for r in args.rates.split(",")] if args.rates else None, record, args.capture)
        if not args.no_oracle:
            oracle.stop(argparse.Namespace(run=run))
        if args.capture:
            evidence = g.root / "evidence"
            path = evidence / "phase.timing.json"
            deadline = time.monotonic() + 300
            while not path.exists():
                if time.monotonic() >= deadline:
                    raise TimeoutError("phase recording did not finish")
                time.sleep(.2)
            timing = json.loads(path.read_text(encoding="utf-8"))
            evidence_counts = capture_coverage(record["phases"][0], timing)
            evidence_counts["clock_kept"] = oracle.kept_clock(record)
            trace = (evidence / "phase.log").read_text(encoding="utf-8", errors="replace")
            for stage in ("received", "encoded"):
                count = trace.count(f"GstIdentity:{stage}: last-message = chain")
                if count:
                    record["capture"][stage] = count
            if args.capture == "ticks":
                record["capture"]["received"] = int(re.search(r"^received (\d+)$", trace, re.M).group(1))
                record["capture"]["encoded"] = timing["frames"]
                if record["capture"]["received"] != timing["frames"]:
                    raise ValueError("frame count changed during encoding")
            record["coverage"] = evidence_counts
            print(evidence_counts, flush=True)
    except (Exception, SystemExit) as error:  # noqa: BLE001 - the game or the battle ended part way (set_rate exits
        # when no battle takes the rate): keep what it played
        if not record.get("phases"):
            raise
        record["ended"] = f"{type(error).__name__}: {error}"
        print(f"{scenario.name}: ended part way ({record['ended']}); {len(record['phases'])} phases kept", flush=True)
    finally:
        if not args.attach and not args.keep:
            harness("stop", "--root", run)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(record), encoding="utf-8")
    ran = sum(s["ran"] for s in record.get("sites", []))
    print(f"{scenario.name}: wrote {out}: {ran} sites ran; refused {record['refused']}", flush=True)
    if args.capture and not record.get("coverage", {}).get("covered"):
        raise ValueError(f"phase not covered, see {out}")
    if args.capture == "ticks" and (record.get("ended") or not record["coverage"].get("tick_complete")
                                    or not record["coverage"]["clock_kept"]):
        raise ValueError(f"incomplete tick recording, see {out}")
    return out


def capture_coverage(phase, timing):
    """Count only calls in the measured interval. A reported success need not have been displayed."""
    if "error" in timing:
        raise ValueError(timing["error"])
    first = timing["probe_first"]
    stamps = timing["present_times_ns"]
    seen = {n for n in timing["frame_presents"] if n is not None}
    start, end = phase["start_ns"], phase["end_ns"]
    calls = {n for n, stamp in enumerate(stamps, first) if start <= stamp < end}
    failed = calls.intersection(timing["failed_calls"])
    covered = bool(calls and seen and stamps[min(seen) - first] <= start and stamps[max(seen) - first] >= end)
    captured = calls & seen
    counts = {"markers_per_s": round(len(captured) * 1e9 / (end - start), 2)}
    if phase.get("rate", 60) > 60 and timing.get("present_ticks"):
        ticks = dict(enumerate(timing["present_ticks"], first))
        counts["submitted_ticks"] = len({ticks[n] for n in calls - failed})
        counts["captured_ticks"] = len({ticks[n] for n in captured - failed})
        # A tick can straddle the phase boundary. Attribute its first call only to the phase where it began.
        starts = {n for n in calls if n > first and ticks[n] != ticks[n - 1]}
        counts["first_submissions"] = len(starts)
        counts["first_captured"] = len((starts & seen) - failed)
        counts["skipped_ticks"] = sum(max(0, ticks[n] - ticks[n - 1] - 1) for n in starts)
        counts["tick_complete"] = bool(covered and starts and starts <= seen - failed
                                       and all(ticks[n] == ticks[n - 1] + 1 for n in starts)
                                       and not timing["unread_codes"])
    return {**counts, "covered": covered, "all_calls_seen": covered and calls <= seen,
            "calls": len(calls), "failed": len(failed), "captured": len(captured),
            "successful_unseen": len(calls - failed - seen), "unread_in_clip": timing["unread_codes"]}


def cmd_run(args) -> int:
    if args.capture_size and (args.attach or not args.capture):
        raise SystemExit("--capture-size needs a new --capture run")
    if args.capture and not args.attach and not args.capture_size:
        args.capture_size = "1920x1080"
    if args.capture and (args.cycles != 1 or not args.rates or "," in args.rates):
        raise SystemExit("--capture requires --cycles 1 and one --rates value")
    if args.capture == "ticks" and int(args.rates) <= 60:
        raise SystemExit("--capture-ticks needs a rate above 60")
    every = Scenario.load()
    chosen = [s for s in every if not args.names or s.name in args.names]
    if unknown := set(args.names) - {s.name for s in every}:
        raise SystemExit(f"no such scenario: {', '.join(sorted(unknown))}")
    if args.attach and len(chosen) != 1:
        raise SystemExit("--attach plays one scenario")
    failed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=1 if args.attach else args.parallel) as pool:
        futures = {pool.submit(one, s, args): s for s in chosen}
        for f in concurrent.futures.as_completed(futures):
            try:
                f.result()
            except (Exception, SystemExit) as error:  # noqa: BLE001 - one scenario's failure leaves the others
                failed.append(futures[f].name)
                print(f"{futures[f].name}: failed: {error}", flush=True)
    print(f"{len(chosen) - len(failed)} of {len(chosen)} scenarios played" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


# ---- reports

def load(paths: list[str]) -> list[dict]:
    return [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]


def explained(path: Path = SCENARIOS) -> dict[str, str]:
    """Outcomes known to be no gameplay (scenarios.toml [explained]): outcome -> the writer and why."""
    return tomllib.loads(path.read_text(encoding="utf-8")).get("explained", {})


def cmd_compare(args) -> int:
    total, known = 0, explained()
    for record in load(args.records):
        kept = oracle.kept_clock(record)
        if not all(p.get("steps") is not None for p in record["phases"]):
            print(f"== {record['label']}: no sample intervals (recorded before compare pooled them): play it again")
            continue
        findings, noise = judge(record, args.factor, args.floor, alpha=args.alpha)
        moved = {k: sum(p["outcomes"].get(k, 0) for p in record["phases"]) for k in ("enemies/life lost", "battle/KOs")}
        print(f"== {record['label']}: {len(record['phases'])} phases, clock {'kept' if kept else 'LOST (busy machine)'}"
              f", enemies' life lost {moved['enemies/life lost']:.0f}/s and KOs {moved['battle/KOs']:.2f}/s summed "
              f"over phases; {len(noise)} outcomes vary 60 to 60 by {args.factor}x or more")
        for f in findings:
            total += f.outcome not in known
            why = f"; explained: {known[f.outcome]}" if f.outcome in known else ""
            print(f"  {f.outcome}: pooled 60 {f.pooled60:.2f}/s, {f.rate} {f.pooled_high:.2f}/s (x{f.ratio:.2f}, p "
                  f"{f.p:.0e}, changed in {f.events[0]} and {f.events[1]} intervals); by cycle 60 "
                  f"{[round(v, 2) for v in f.at60]}, {f.rate} {[round(v, 2) for v in f.high]}{why}")
        if args.noise:
            for n in noise:
                print(f"  noise {n['outcome']}: 60 {[round(v, 2) for v in n['at60']]}, high {[round(v, 2) for v in n['high']]}")
    print(f"{total} outcome differences by {args.factor}x (every cycle, or while it changes; p under {args.alpha:g}), beside the "
          "explained ones")
    return 0


def cmd_diverge(args) -> int:
    a, b = load([args.a, args.b])
    samples = lambda r: [s for p in r["phases"] for s in p["samples"]]  # noqa: E731
    print(json.dumps(diverge(samples(a), samples(b))))
    return 0


def cmd_coverage(args) -> int:
    import frame_tie_read

    result = frame_tie.load_census(frame_tie.CACHE)
    rows = frame_tie.read_ledger(args.ledger)
    records = load(args.records)
    new, left = coverage(records, result.candidates, rows)
    nm = frame_tie_read.names()
    before = sum(map(len, new.values())) + sum(map(len, left.values()))
    now = sum(map(len, left.values()))
    print(f"unexercised before {before} in {len(new.keys() | left.keys())} functions; ran now {before - now} in "
          f"{len(new)} functions; left {now} in {len(left)} functions")
    kept = [r for r in records if oracle.kept_clock(r)]
    if len(kept) < len(records):
        n_kept = len({s["va"] for r in kept for s in r["sites"] if s["ran"]} & {va for vas in new.values() for va in vas})
        print(f"  of them {n_kept} ran in the {len(kept)} records that kept the clock (frame_tie_oracle verdicts "
              f"leaves the other {len(records) - len(kept)} out: their counts are not a rate)")
    by_label = collections.Counter()
    unexercised = {va for vas in list(new.values()) + list(left.values()) for va in vas}
    for r in records:
        by_label[r["label"]] = sum(1 for s in r["sites"] if s["ran"] and s["va"] in unexercised)
    for label, n in by_label.most_common():
        print(f"  {label}: {n} of them ran")
    print("largest functions left:")
    for fn, vas in sorted(left.items(), key=lambda kv: -len(kv[1]))[:args.top]:
        print(f"  {frame_tie_read.label(fn, nm)}: {len(vas)}" + (f" (ran {len(new[fn])})" if fn in new else ""))
    if args.tsv:
        lines = ["function\tname\tran now\tleft"]
        for fn in sorted(new.keys() | left.keys()):
            lines.append(f"{fn:#x}\t{nm.get(fn, ('', ''))[0]}\t{len(new.get(fn, []))}\t{len(left.get(fn, []))}")
        Path(args.tsv).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {args.tsv}")
    return 0


WATCH_EIPS = 512  # runtime/true_rate_probe.h, the watch block


def cmd_watch(args) -> int:
    """Which instructions write an address, how often a second at 60 and at the high rate: the debug register watch
    of a --test game (the instruction after each write, as the processor reports it)."""
    g = oracle.Game(args.run)
    block = g.find(b"ENRT-WATCH-BLK\0\0")
    at = int(args.address, 0)
    for rate in (60, args.rate):
        g.set_rate(rate)
        g.put(block + 16, 2)
        time.sleep(0.3)
        g.put(block + 24, at), g.put(block + 28, args.len), g.put(block + 40 + 8 * WATCH_EIPS, 1)
        g.put(block + 16, 1)
        time.sleep(args.seconds)
        g.put(block + 16, 2)
        time.sleep(0.3)
        eips = struct.unpack(f"<{WATCH_EIPS}I", os.pread(g.fd, 4 * WATCH_EIPS, block + 40))
        counts = struct.unpack(f"<{WATCH_EIPS}I", os.pread(g.fd, 4 * WATCH_EIPS, block + 40 + 4 * WATCH_EIPS))
        print(f"at {rate}: " + ", ".join(f"after {e:#x}: {c / args.seconds:.1f}/s" for e, c in zip(eips, counts, strict=True)
                                         if e) or f"at {rate}: no write")
    g.put(block + 40 + 8 * WATCH_EIPS, 0)
    g.set_rate(60)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="play scenarios and write their records")
    r.add_argument("names", nargs="*", help="scenarios to play (default: all)")
    r.add_argument("--install", type=Path, default=frame_tie.checkout.work() / "install")
    r.add_argument("--out", default=str(OUT))
    r.add_argument("--rate", type=int, default=240)
    r.add_argument("--rates", help="comma-separated rates of each cycle's phases instead of 60 and --rate in turn "
                   "(60,60: two phases at 60, for the noise)")
    r.add_argument("--cycles", type=int, default=3)
    r.add_argument("--seconds", type=float, default=20)
    r.add_argument("--per-window", type=int, default=256, help="the oracle's rotating sites a tick (1024 cost "
                   "a fighting battle a tenth of its presents at 240)")
    r.add_argument("--parallel", type=int, default=2, help="games at once (two at most on the machine)")
    capture = r.add_mutually_exclusive_group()
    capture.add_argument("--capture", action="store_const", const="screen", help="record one phase after warm-up")
    capture.add_argument("--capture-ticks", dest="capture", action="store_const", const="ticks",
                         help="sample the game back buffer once per high-rate tick before composition")
    r.add_argument("--capture-size", help="render and record a new game at WxH (default 1920x1080)")
    r.add_argument("--attach", help="a run already up in the scenario's battle (it is left running)")
    r.add_argument("--no-oracle", action="store_true", help="play without the rate oracle's int3s (outcomes only)")
    r.add_argument("--tag", default="", help="added to the run's name: two launches of one scenario at once")
    r.add_argument("--keep", action="store_true", help="leave each game running after its record")
    c = sub.add_parser("compare")
    c.add_argument("records", nargs="+")
    c.add_argument("--factor", type=float, default=FACTOR)
    c.add_argument("--floor", type=float, default=MIN_RATE)
    c.add_argument("--alpha", type=float, default=ALPHA)
    c.add_argument("--noise", action="store_true", help="also list the outcomes that vary 60 to 60")
    d = sub.add_parser("diverge")
    d.add_argument("a")
    d.add_argument("b")
    v = sub.add_parser("coverage")
    v.add_argument("records", nargs="+")
    v.add_argument("--tsv")
    v.add_argument("--top", type=int, default=25)
    v.add_argument("--ledger", type=Path, default=frame_tie.LEDGER, help="the ledger whose unexercised rows count "
                   "(the one before the records were written in, as `git show main:data/frame_tie/verdicts.tsv`)")
    w = sub.add_parser("watch", help="which instructions write an address, at 60 and at the high rate")
    w.add_argument("run")
    w.add_argument("address", help="0xVA, such as the player's character + a field compare flagged")
    w.add_argument("--len", type=int, choices=(1, 2, 4), default=2)
    w.add_argument("--seconds", type=float, default=5)
    w.add_argument("--rate", type=int, default=240)
    args = ap.parse_args(argv)
    if args.command == "run" and args.parallel > 2:
        ap.error("two games at most on the machine")
    return {"run": cmd_run, "compare": cmd_compare, "diverge": cmd_diverge, "coverage": cmd_coverage,
            "watch": cmd_watch}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
