"""tools/frame_tie_play.py: the outcome rates of sampled game state, the rule that compares the rates, the launch
to launch comparison and the coverage count, on synthetic state."""

from __future__ import annotations

import json
import os
import struct

import pytest

import frame_tie
import frame_tie_oracle
import frame_tie_play as play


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


def record(at60: list[float], high: list[float], rate: int = 240) -> dict:
    phases = [{"rate": 60, "cycle": k, "outcomes": {"x": v}} for k, v in enumerate(at60)]
    phases += [{"rate": rate, "cycle": k, "outcomes": {"x": v}} for k, v in enumerate(high)]
    return {"label": "s", "phases": phases}


def test_an_outcome_is_flagged_only_when_every_cycle_differs_the_same_way():
    """Bugs: a rate that ran 4 times as fast at 240 is missed, or one whose cycles disagree is flagged; an outcome
    that stood still in every phase (zero against zero) is flagged; the ratio is inverted."""
    flagged = lambda r: [f.outcome for f in play.judge(r)[0]]  # noqa: E731
    assert flagged(record([10, 11, 9], [40, 42, 39])) == ["x"]
    assert play.judge(record([10, 11, 9], [40, 42, 39]))[0][0].ratio == pytest.approx(42 / 11)
    assert flagged(record([10, 11, 9], [2, 2.5, 2.4])) == ["x"]
    assert flagged(record([10, 30, 9], [40, 42, 39])) == []  # one cycle's pair within 2x
    assert flagged(record([10, 11], [40, 42])) == []  # too few cycles to judge
    assert flagged(record([0, 0, 0], [0, 0, 0])) == []
    assert flagged(record([0, 0, 0], [5, 0, 6])) == []  # one high phase like the 60 ones
    assert flagged(record([0.1, 0.2, 0.1], [0.5, 0.6, 0.5])) == []  # under the floor everywhere


def test_the_halves_of_a_float_that_changed_are_left_to_the_float():
    """Bug: a float field's high word, read as a 16-bit count, jumps with its exponent and is flagged, while the
    float itself changed as much at both rates."""
    phases = [{"rate": r, "cycle": c, "outcomes": {"unit+0x18/f32": 5.0, "unit+0x1a/u16": 100.0 if r == 60 else 10.0,
                                                    "unit+0x40/u16": 100.0 if r == 60 else 10.0}}
              for c in range(3) for r in (60, 240)]
    assert [f.outcome for f in play.judge({"label": "s", "phases": phases})[0]] == ["unit+0x40/u16"]
    assert play.float_slot("character+0x18fa/u16") == "character+0x18f8/f32"
    assert play.float_slot("enemies/moved") is None


def test_a_record_played_at_60_alone_is_split_into_a_null_test():
    """Bug: the null test (--rates 60,60) is skipped or compares a phase with itself, so the rule's false flags are
    never counted."""
    phases = [{"rate": 60, "cycle": c, "outcomes": {"x": v}} for c, pair in enumerate([(10, 40), (42, 11), (9, 41)])
              for v in pair]  # the play's "high" phase second in even cycles, first in odd ones
    findings, _ = play.judge({"label": "null", "phases": phases})
    assert [(f.at60, f.high) for f in findings] == [([10, 11, 9], [40, 42, 41])]
    drift = [{"rate": 240 if (k + c) % 2 else 60, "cycle": c, "outcomes": {"x": 100 * 0.4 ** (2 * c + k)}}
             for c in range(3) for k in range(2)]  # a battle winding down 2.5x a phase, 60 first in even cycles
    assert play.judge({"label": "drift", "phases": drift})[0] == []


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


def test_every_scenario_names_known_moves_and_a_route():
    """Bug: a scenario names a move the player does not have, and its run fails after a minute of booting."""
    scenarios = play.Scenario.load()
    assert scenarios and all(s.route and s.moves for s in scenarios)
    assert all(set(s.moves) <= set(play.MOVES) for s in scenarios)


@pytest.mark.linux_only("plays the game in the Linux harness (Gamescope, /proc memory)")
@pytest.mark.skipif(os.environ.get("WOZMOD_FRAME_TIE") != "1",
                    reason="WOZMOD_FRAME_TIE=1: boots the game and plays a battle, about 3 minutes")
def test_a_played_battle_lands_hits_and_keeps_its_clock_at_both_rates(tmp_path):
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
    assert frame_tie_oracle.kept_clock(record)
    for phase in record["phases"]:
        assert 58 <= phase["timer_per_s"] <= 62, phase["rate"]
        assert len(phase["samples"]) >= 45  # four a battle second: none lost to the cap the tick stores first
        assert phase["outcomes"]["enemies/life lost"] > 0, f"no hit landed at {phase['rate']}"
    assert sum(s["ran"] for s in record["sites"]) > 1000
