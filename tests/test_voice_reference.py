"""tools/voice_reference.py's why: which rows a player's report finds."""

from __future__ import annotations

import voice_reference


def _row(context: str, voice_id: str, speaker: str, beside: str, stage: str, english: str) -> dict[str, str]:
    return {"context": context, "voice_id": voice_id, "speaker": speaker, "with": beside, "stage": stage,
            "japanese": "", "english": english, "take_says": ""}


def test_why_finds_the_rows_every_term_matches():
    """Bug: terms joined by any() rather than all() (a dropped term), a term matched case-sensitively or in one column
    only, or a context id matched as text (stage9.6 picking stage9.61) returns lines the report does not name."""
    rows = [
        _row("stage9.6", "100", "Alpha One", "Beta Two", "Field Run (Dream: Gamma Three)", "a line"),
        _row("stage9.61", "101", "Beta Two", "Alpha One", "Field Run (Dream: Gamma Three)", "a reply"),
        _row("stage9.61#1", "101", "Beta Two", "Alpha One", "Field Run (Dream: Gamma Three)", "a reply"),
        _row("stage9.62", "102", "Delta Four", "Beta Two", "Field Run (Dream: Gamma Three)", "Alpha is near"),
        _row("quote7.3", "6100", "Alpha One", "-", "-", "a quote"),
    ]
    exact = {r["context"].split("#")[0] for r in rows} | {r["voice_id"] for r in rows}
    cases = {
        ("gamma", "ALPHA", "beta"): ["stage9.6", "stage9.61", "stage9.61#1", "stage9.62"],
        ("Gamma", "Alpha", "Delta"): ["stage9.62"],
        ("Alpha", "quote"): ["quote7.3"],
        ("stage9.6",): ["stage9.6"],
        ("stage9.61",): ["stage9.61", "stage9.61#1"],
        ("102",): ["stage9.62"],
        ("Alpha", "nowhere"): [],
    }
    found = {terms: [r["context"] for r in rows if voice_reference.matches(r, list(terms), exact)] for terms in cases}
    assert found == cases
