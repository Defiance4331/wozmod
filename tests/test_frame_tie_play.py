"""tools/frame_tie_play.py: the outcome rates of sampled game state, the rule that compares the rates, the launch
to launch comparison and the coverage count, on synthetic state."""

from __future__ import annotations

import json
import os
import struct

import numpy as np
import pytest

import frame_tie
import frame_tie_oracle
import frame_tie_play as play
import frame_tie_read


def state(periods: int, units: dict[int, dict], ko: int = 0, character: bytes = bytes(play.CHARACTER_SIZE)
          ) -> play.Snapshot:
    """A sample: units by index, each with life, musou, a squad, an army, a place, and any word {offset: value}."""
    table = bytearray(play.UNIT_SIZE * 8)
    army, at = {}, {}
    for i, u in units.items():
        base = i * play.UNIT_SIZE
        struct.pack_into("<I", table, base + play.U_FLAGS, 1)
        struct.pack_into("<I", table, base + play.U_SQUAD, u.get("squad", 0x7CDED0 + i))
        struct.pack_into("<HH", table, base + play.U_LIFE, u.get("life", 100), 0)
        struct.pack_into("<H", table, base + play.U_MUSOU, u.get("musou", 0))
        for offset, value in u.get("words", {}).items():
            struct.pack_into("<H", table, base + offset, value)
        army[i], at[i] = u.get("army", 1), u.get("at", (0.0, 0.0, 0.0))
    return play.Snapshot(periods, periods, ko, 0, bytes(table), army, at, character)


def test_a_counter_life_and_steps_add_up_a_game_second():
    """Bugs: the rate is taken a sample or a real second instead of a game second, so a phase whose machine lost
    ticks reads slow; life lost is counted on the gain side; a word that wraps reads as a jump of 65535."""
    samples = [state(15 * k, {0: {"army": 0, "at": (3.0 * k, 0.0, 4.0 * k), "words": {0x60: (0xFFFE + k) & 0xFFFF}},
                              1: {"life": 100 - 5 * k}}, ko=k) for k in range(5)]
    got = play.rates(samples)  # four steps of 15 periods: one game second
    assert got["player/moved"] == pytest.approx(20.0)
    assert got["enemies/life lost"] == 20 and got["enemies/life gained"] == 0
    assert got["battle/KOs"] == 4
    assert got["unit+0x60/u16"] == 4  # 0xFFFE, 0xFFFF, 0, 1, 2


def test_a_unit_freed_and_taken_again_is_not_one_unit_changing():
    """Bug: a unit slot reused by a new squad between two samples reads as a unit whose life and place jumped."""
    a = state(0, {1: {"life": 10, "squad": 0x7CDED0}})
    b = state(15, {1: {"life": 900, "squad": 0x7CDF58, "at": (5000.0, 0.0, 0.0)}})
    got = play.changes(a, b)
    assert "enemies/life gained" not in got and "enemies/moved" not in got
    assert got["battle/units freed"] == 0 and got["battle/units taken"] == 0


def phase(rate: int, cycle: int, changes: list[dict[str, float]]) -> dict:
    """A phase of sample intervals of 15 periods with these changes, and its outcome rates a game second."""
    total: dict[str, float] = {}
    for c in changes:
        for k, v in c.items():
            total[k] = total.get(k, 0.0) + v
    seconds = 15 * len(changes) / 60
    return {"rate": rate, "cycle": cycle, "steps": [[15, c] for c in changes],
            "outcomes": {k: v / seconds for k, v in total.items()}}


def record(at60: list[list[float]], high: list[list[float]], rate: int = 240) -> dict:
    """Each cycle's 60 and high-rate phases from outcome x's change in each interval."""
    to = lambda values: [{"x": v} if v else {} for v in values]  # noqa: E731
    phases = [phase(60, k, to(v)) for k, v in enumerate(at60)] + [phase(rate, k, to(v)) for k, v in enumerate(high)]
    return {"label": "s", "phases": phases}


def flagged(r: dict) -> list[str]:
    return [f.outcome for f in play.judge(r)[0]]


def test_a_rate_that_differs_over_the_pooled_cycles_is_flagged_and_a_steady_one_is_not():
    """Bugs: a step that runs 4 times as often at 240 is missed, or its ratio is inverted; an outcome that stood
    still (zero against zero) or changes under the floor is flagged; a record with too few cycles is judged."""
    steady = [[1.0] * 48] * 4
    assert flagged(record(steady, [[4.0] * 48] * 4)) == ["x"]
    assert play.judge(record(steady, [[4.0] * 48] * 4))[0][0].ratio == pytest.approx(4)
    assert flagged(record(steady, [[0.25] * 48] * 4)) == ["x"]
    assert flagged(record(steady, [[1.0 + 0.1 * (k % 3) for k in range(48)]] * 4)) == []
    assert flagged(record(steady[:2], [[4.0] * 48] * 2)) == []  # too few cycles to judge
    assert flagged(record([[0.0] * 48] * 4, [[0.0] * 48] * 4)) == []
    assert flagged(record([[0.01] * 48] * 4, [[0.04] * 48] * 4)) == []  # under the floor everywhere


def test_an_effect_in_some_cycles_only_is_judged_by_its_change_while_it_lasts():
    """Bugs: the rule asks for a gap in every cycle, so a counter stepped each tick only while something happens
    that some cycles never meet (F4's wall counter chr+0xF46, 4 times as fast at 240 while the character slides) is
    missed; or one judged by how often it changes is flagged when the battle's chance puts every slide in the phases
    of one rate (the null test, 60 against 60: chr+0xF46 changed in 29 intervals of two "high" phases, none of the
    "60" ones)."""
    slide = lambda per: [per] * 8 + [0.0] * 40  # noqa: E731 - two seconds of sliding in a 12 s phase
    still = [0.0] * 48
    at60, high = [still, slide(20.0), still, slide(20.0)], [still, still, slide(80.0), slide(80.0)]
    got = play.judge(record(at60, high))[0]
    assert [f.outcome for f in got] == ["x"] and got[0].ratio == pytest.approx(4) and got[0].events == (16, 16)
    assert not all(sum(h) > 2 * sum(a) for a, h in zip(at60, high, strict=True))  # no gap in every cycle
    assert play.judge(record([still] * 4, [slide(20.0), still, still, slide(20.0)]))[0] == []


def test_a_burst_in_one_phase_or_a_few_large_changes_are_not_a_rate():
    """Bugs: a crowd arriving or a stage event in one phase (as big as the play's free-melee spawns, 60,000 a second
    of unit floats in one 60 phase) is flagged as a rate difference; three large changes spread over three phases
    pass for a rate."""
    quiet = [[1.0] * 48] * 4
    burst = [[1.0] * 48, [1.0] * 48, [1.0] * 20 + [500.0] * 28, [1.0] * 48]
    assert flagged(record(quiet, burst)) == []
    rare = [[0.0] * 47 + [100.0]] * 3 + [[0.0] * 48]
    assert flagged(record([[0.0] * 48] * 4, rare)) == []


def test_a_swing_from_phase_to_phase_is_not_a_rate():
    """Bug: an outcome that changes in every interval but swings from phase to phase (the null test's player height,
    free-melee at 60 and 60: these phases' rates) passes the interval rank test, its intervals not being
    independent, and is flagged though one "high" phase changed more than a "60" one."""
    at60 = [[v / 4] * 48 for v in (98.07, 90.65, 144.45, 267.71)]
    high = [[v / 4] * 48 for v in (27.73, 91.75, 64.34, 27.68)]
    assert flagged(record(at60, high)) == []
    high[1] = [80.0 / 4] * 48  # below every 60 phase: now each phase agrees
    assert flagged(record(at60, high)) == ["x"]


def test_the_halves_of_a_float_that_changed_are_left_to_the_float():
    """Bug: a float field's high word, read as a 16-bit count, jumps with its exponent and is flagged, while the
    float itself changed as much at both rates."""
    def changes(rate):
        word = 4.0 if rate == 60 else 1.0
        return [{"unit+0x18/f32": 5.0, "unit+0x1a/u16": word, "unit+0x40/u16": word}] * 48
    phases = [phase(r, c, changes(r)) for c in range(3) for r in (60, 240)]
    assert [f.outcome for f in play.judge({"label": "s", "phases": phases})[0]] == ["unit+0x40/u16"]
    assert play.float_slot("character+0x18fa/u16") == "character+0x18f8/f32"
    assert play.float_slot("enemies/moved") is None


def test_a_record_played_at_60_alone_is_split_into_a_null_test():
    """Bugs: the null test (--rates 60,60) is skipped or compares a phase with itself, so the rule's false flags are
    never counted; a battle's drift (winding down phase by phase) is flagged, because one rate always plays first."""
    lo, hi = [1.0] * 48, [4.0] * 48
    phases: list[dict] = []
    for c, pair in enumerate([(lo, hi), (hi, lo), (lo, hi)]):  # the play's "high" phase second in even cycles
        phases += [phase(60, c, [{"x": v} for v in values]) for values in pair]
    findings, _ = play.judge({"label": "null", "phases": phases})
    assert [(f.pooled60, f.pooled_high) for f in findings] == [(4.0, 16.0)]  # a game second
    drift = [phase(240 if (k + c) % 2 else 60, c, [{"x": 100 * 0.4 ** (2 * c + k)}] * 48)
             for c in range(4) for k in range(2)]  # winding down 2.5x a phase, 60 first in even cycles
    assert play.judge({"label": "drift", "phases": drift})[0] == []


def test_the_rank_test_tells_a_shift_from_chance():
    """Bugs: ties (most intervals change by 0) make the test certain of anything, or a clear shift reads as chance."""
    zeros = np.zeros(100)
    assert play.rank_test(zeros, zeros) == 1.0
    assert play.rank_test(np.r_[zeros, np.ones(20)], np.r_[zeros, np.ones(20)]) > 0.5
    assert play.rank_test(np.ones(50), np.full(50, 4.0)) < 1e-12


def test_two_launches_differ_from_the_first_battle_time_they_disagree_at():
    """Bugs: samples are paired by their place in the list, not their battle time, so two launches that began
    sampling at different times read as different from the start; or a difference late in the run is missed."""
    a = [{"timer": t, "units": 3, "ko": 0, "player": [1], "crc": t} for t in (15, 30, 45, 60)]
    b = [{"timer": t, "units": 3, "ko": 0, "player": [1], "crc": t if t < 45 else 0} for t in (30, 45, 60, 75)]
    got = play.diverge(a, b)
    assert got["shared"] == 3 and got["first_difference"] == {"units": None, "ko": None, "player": None, "crc": 45}


def candidate(va: int, fn: int, klass: str = "open") -> frame_tie.Candidate:
    return frame_tie.Candidate(va, fn, True, klass, False, "", (0, 0, 0, 0, 0))


def test_coverage_counts_only_unexercised_rows_and_splits_them_by_whether_a_record_ran_them():
    """Bugs: a candidate the ledger already judged counts as newly run; a fn: row's candidates are left out; a site
    armed but never run counts as run."""
    cands = [candidate(0x401000, 0x401000), candidate(0x401005, 0x401000), candidate(0x402000, 0x402000),
             candidate(0x403000, 0x403000), candidate(0x404000, 0x404000, "constant")]
    rows = {"fn:0x401000": frame_tie.Row("fn:0x401000", "unexercised", "", ""),
            "0x402000": frame_tie.Row("0x402000", "unexercised", "", ""),
            "0x403000": frame_tie.Row("0x403000", "recomputed", "", "")}
    records = [{"sites": [{"va": 0x401005, "ran": 1}, {"va": 0x402000, "ran": 0}, {"va": 0x403000, "ran": 1},
                          {"va": 0x404000, "ran": 1}]}]
    new, left = play.coverage(records, cands, rows)
    assert new == {0x401000: [0x401005]}
    assert left == {0x401000: [0x401000], 0x402000: [0x402000]}


def test_the_ledger_keeps_readings_and_notes_and_leaves_a_new_per_tick_row_to_judge():
    """Bugs: rewriting the ledger from more records drops a reading's verdict (also when the counts now settle the
    row as stock-paced: 11 frame-tied rows of 0x484C30 did) or a left-unjudged row's note; a newly run candidate
    takes another row's note, or is not listed to judge."""
    site = lambda h60, h_hi: {"h60": h60, "p60": 600, "h_hi": h_hi, "p_hi": 600, "stack": 0, "heap": 1,  # noqa: E731
                              "ran": 1, "labels": {"x"}}
    opened = [candidate(0x401000, 0x401000), candidate(0x401005, 0x401000), candidate(0x401010, 0x401000),
              candidate(0x401020, 0x401000), candidate(0x402000, 0x402000)]
    rows = {"0x401000": frame_tie.Row("0x401000", "recomputed", "", "a copy [line 3]"),
            "0x401020": frame_tie.Row("0x401020", "frame-tied", "", "steps +1 a call [0x401020]"),
            "0x401005": frame_tie.Row("0x401005", "per-tick", "", "left unjudged: why"),
            "fn:0x402000": frame_tie.Row("fn:0x402000", "unexercised", "", "")}
    total = {0x401000: site(600, 2400), 0x401005: site(600, 2400), 0x401010: site(600, 2400),
             0x401020: site(300, 300)}  # read frame-tied, now settled as running as often at both rates
    lines, counts = frame_tie_oracle.ledger(opened, total, rows)
    got = {line.split("\t")[0]: line.split("\t") for line in lines[3:]}
    assert got["0x401000"][1:4:2] == ["recomputed", "a copy [line 3]"]
    assert got["0x401005"][1:4:2] == ["per-tick", "left unjudged: why"]
    assert got["0x401010"][1:4:2] == ["per-tick", ""]
    assert got["0x401020"][1:4:2] == ["frame-tied", "steps +1 a call [0x401020]"]
    assert got["fn:0x402000"][1] == "unexercised"
    written = {k: frame_tie.Row(*v) for k, v in got.items()}
    assert frame_tie.to_judge(written) == ["0x401010"]
    assert counts == {"recomputed": 1, "per-tick": 2, "frame-tied": 1, "unexercised": 1}


def test_counts_from_the_runtime_as_it_stands_settle_a_row_the_older_runtime_ran_per_tick():
    """Bugs: the older runtime's counts are pooled with the current one's, so a site whose caller a fix now gates
    (4 times a period before, once now) stays per-tick; or a site the current runtime ran a few times, too few to
    settle, is judged on those alone and turns per-tick though the older counts settled it."""
    site = lambda h60, h_hi: {"h60": h60, "p60": 600, "h_hi": h_hi, "p_hi": 600, "stack": 0, "heap": 1,  # noqa: E731
                              "ran": 1, "labels": {"x"}}
    pooled = lambda *ts: {k: sum(t[k] for t in ts) for k in ("h60", "p60", "h_hi", "p_hi", "stack", "heap", "ran")}  # noqa: E731
    older, now, few = site(600, 2400), site(600, 600), site(2, 3)
    total = {1: pooled(older, now) | {"labels": {"x"}}, 2: pooled(now, few) | {"labels": {"x"}}}
    got = frame_tie_oracle.prefer_current(total, {1: now, 2: few})
    assert frame_tie_oracle.classify(total[1])[0] == "per-tick"  # what pooling gives
    assert [frame_tie_oracle.classify(got[k])[0] for k in (1, 2)] == ["stock-paced", "stock-paced"]


def test_rows_to_judge_go_to_the_packets_strongest_first_with_their_counts():
    """Bugs: a row's band is taken from the wrong side (60 only read as 240 only, a ratio of 3.5 put under 2-3), so
    the packets read the strongest candidates last; or a row written for the packets does not read back."""
    site = lambda h60, h_hi: {"h60": h60, "p60": 600, "h_hi": h_hi, "p_hi": 600, "stack": 0, "heap": 5,  # noqa: E731
                              "ran": 1, "labels": {"b", "a"}, "last": 0x7DDC30}
    counts = {0x401000: (600, 2100), 0x401005: (600, 1500), 0x401010: (600, 900), 0x401020: (9, 0),
              0x402000: (0, 7)}
    cands = {va: frame_tie.Candidate(va, va & ~0xFFF, True, "open", False, "mov dword ptr [eax], ecx", (0,) * 5)
             for va in counts}
    table = frame_tie_read.row_table([f"{va:#x}" for va in counts], cands,
                                     {va: site(*hl) for va, hl in counts.items()}, {0x401000: ("named", "")})
    assert [r["band"] for r in table] == ["ratio >= 3", "ratio 2-3", "ratio < 2, too few runs to settle",
                                          "ran at 60 only", "ran at 240 only"]
    assert table[0] | {"band": ""} == {"va": "0x401000", "function": "0x401000", "name": "named",
                                       "instruction": "mov dword ptr [eax], ecx",
                                       "runs_60": "1.00", "runs_240": "3.50", "ratio": "3.50", "band": "",
                                       "writes_stack": "0", "writes_other": "5", "last_address": "0x7ddc30",
                                       "scenarios": "a,b"}
    assert [frame_tie_read.tier([r]) for r in table] == [1, 2, 3, 3, 3]


def test_every_scenario_names_known_moves_and_a_route():
    """Bug: a scenario names a move the player does not have, and its run fails after a minute of booting."""
    scenarios = play.Scenario.load()
    assert scenarios and all(s.route and s.moves for s in scenarios)
    assert all(set(s.moves) <= set(play.MOVES) for s in scenarios)


@pytest.mark.linux_only("plays the game in the Linux harness (Gamescope, /proc memory)")
@pytest.mark.skipif(os.environ.get("WOZMOD_FRAME_TIE") != "1",
                    reason="set WOZMOD_FRAME_TIE=1: boots the game and plays a battle, about 3 minutes")
def test_a_played_battle_lands_hits_and_keeps_its_clock_at_both_rates(tmp_path, request):
    """Bugs: the scripted moves hit nothing (an earlier unit's keys wrote only the held-key table and every arm ended
    on 0 KOs, d7-crash2), so the outcomes compare a player standing still; the battle time samples come from a clock
    that stands at 60 (the true rate's periods count only above 60) and a phase gets one sample, or a read catches
    the cap each tick stores in the timer first (0x4AFB41) and the phase stops sampling; the record lacks what
    frame_tie_oracle verdicts reads."""
    install = frame_tie.checkout.work() / "install"
    if not (install / "OROCHI_Z.exe").is_file():
        pytest.fail(f"no game install at {install} (wozmod install into it)")
    assert play.main(["run", "free-melee", "--cycles", "1", "--seconds", "15", "--out", str(tmp_path)]) == 0
    record = json.loads((tmp_path / "free-melee.json").read_text(encoding="utf-8"))
    kept = frame_tie_oracle.kept_clock(record)
    request.node.user_properties.append(("performance", json.dumps(["free-melee", [p["rate"] for p in record["phases"]], kept])))
    assert kept
    for phase in record["phases"]:
        assert 58 <= phase["timer_per_s"] <= 62, phase["rate"]
        assert len(phase["samples"]) >= 45  # four a battle second: none lost to the cap the tick stores first
        assert phase["outcomes"]["enemies/life lost"] > 0, f"no hit landed at {phase['rate']}"
    assert sum(s["ran"] for s in record["sites"]) > 1000


def test_capture_distinguishes_duration_from_missing_successful_calls():
    phase = {"rate": 120, "start_ns": 20_000_000, "end_ns": 60_000_000}
    timing = {"probe_first": 99, "present_times_ns": [i * 10_000_000 for i in range(1, 7)],
              "present_ticks": [1, 2, 2, 3, 4, 5],
              "frame_presents": [99, 100, 100, None, 103, 104], "failed_calls": [101], "unread_codes": 1}
    assert play.capture_coverage(phase, timing) == {
        "covered": True, "all_calls_seen": False, "calls": 4, "captured": 2, "successful_unseen": 1,
        "failed": 1, "unread_in_clip": 1, "markers_per_s": 50, "submitted_ticks": 3, "captured_ticks": 2,
        "first_submissions": 3, "first_captured": 2, "skipped_ticks": 0, "tick_complete": False}
    timing["frame_presents"] = [100, 101, 102, 103]
    assert not play.capture_coverage(phase, timing)["covered"]


def test_first_submission_of_each_tick_must_survive_even_if_the_frame_count_matches():
    phase = {"rate": 240, "start_ns": 20, "end_ns": 60}
    timing = {"probe_first": 1, "present_times_ns": [10, 20, 30, 40, 50, 60],
              "present_ticks": [7, 7, 8, 8, 9, 10], "failed_calls": [], "unread_codes": 0}
    # Tick 7 began during pre-roll. The second call for tick 8 cannot replace the first.
    assert play.capture_coverage(phase, dict(timing, frame_presents=[1, 3, 5, 6]))["tick_complete"]
    assert not play.capture_coverage(phase, dict(timing, frame_presents=[1, 4, 5, 6]))["tick_complete"]
    timing["present_ticks"] = [7, 7, 8, 8, 10, 11]
    gap = play.capture_coverage(phase, dict(timing, frame_presents=[1, 3, 5, 6]))
    assert gap["skipped_ticks"] == 1 and not gap["tick_complete"]
