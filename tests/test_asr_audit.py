"""tools/asr_audit.py's verdicts on synthetic contexts and transcripts (no model, no game files)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import asr_audit


def _context(where: str, text: str, voice, neighbours=()):
    return SimpleNamespace(id=where, text=text, voice=voice, banked=voice, key=where.encode(), neighbours=neighbours)


def test_a_wordless_neighbour_is_no_rival_but_a_worded_one_is() -> None:
    """Bug: an empty transcript scored 1.0 against a "..." neighbour (two empty strings), so every clip Whisper heard
    nothing in was reported as playing that neighbour's line. A neighbour with words must still be caught."""
    lines = [_context("s.1", "Hold the gate until the scouts return.", ("d", 1), ("s.0", "s.2")),
             _context("s.2", "...", None, ("s.1", "s.3")),
             _context("s.3", "The river crossing is ours, march on.", ("d", 3), ("s.2", "s.4")),
             _context("s.4", "Fall back to the eastern camp at once!", None, ("s.3", "s.5"))]
    heard = {"s.1": "", "s.3": "Fall back to the eastern camp at once!"}
    found = asr_audit.verdicts(lines, lambda context: heard[context.id])
    assert {where: kind for where, (kind, _, _) in found.items()} == {"s.1": "unclear", "s.3": "crossed"}
    assert found["s.3"][1] == "s.4"


def test_control_swaps_count_a_false_acceptance_and_keep_unclear_separate():
    def clip(kind, shown, rival):
        return dict(verdict=kind, best="other", clip_sha256="same", scores={"shown": shown, "other": rival})

    reference = {"one": clip("match", 1, .3), "two": clip("unclear", .4, .3)}
    changed = {"one": clip("match", .8, .75), "two": clip("match", .8, .3)}
    assert asr_audit.compare(reference, changed, reference) == {
        "cases": 2, "changes": {"two": ["unclear", "match"]}, "swaps": 1,
        "missed": ["one"], "false_accepts": ["one"]}


def test_an_early_substitution_does_not_hide_the_rest_of_a_long_spoken_line():
    shown = "a long line " * 20
    kind, _, scores = asr_audit.verdict("b" + shown[1:], shown, {})
    assert kind == "match" and scores["shown"] > .99


def test_audit_defaults_to_gpu_and_cpu_requires_an_explicit_choice(monkeypatch, capsys):
    monkeypatch.setattr(asr_audit, "speech_option", lambda name: None)
    assert asr_audit.parse_args(["--model", "model.bin"]).engine == "cpp"
    assert asr_audit.parse_args(["--model", "model.bin"]).batch_size == asr_audit.CPP_BATCH_SIZE
    assert asr_audit.parse_args(["--model", "model.bin", "--batch-size", "512"]).batch_size == 512
    assert asr_audit.parse_args(["--engine", "cpu"]).engine == "cpu"
    with pytest.raises(SystemExit) as error:
        asr_audit.parse_args(["--engine", "cpu", "--batch-size", "0"])
    assert error.value.code == 2
    with pytest.raises(SystemExit) as error:
        asr_audit.parse_args([])
    assert error.value.code == 2
    assert "--engine cpu" in capsys.readouterr().err
