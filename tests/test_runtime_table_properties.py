"""The runtime lookup table, checked against many random row sets (hypothesis): hand-picked rows rarely
collide at the table's last slot."""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from wozmod.runtime import text_table as runtime


KEYS = st.binary(min_size=1, max_size=6).filter(lambda b: b"\0" not in b)


@given(st.dictionaries(KEYS, st.binary(max_size=6).filter(lambda b: b"\0" not in b), max_size=40), KEYS)
@settings(max_examples=300)
def test_runtime_table_finds_every_row_and_nothing_else(rows: dict[bytes, bytes], other: bytes) -> None:
    """Bug: a probe that stops at the last slot instead of wrapping, or a table sized too small to hold an
    empty slot, loses a row or never ends; the game would show that line in Japanese."""
    blob = runtime.table_blob(rows)
    assert {key: runtime.table_lookup(blob, key) for key in rows} == rows
    assert other in rows or runtime.table_lookup(blob, other) is None


@given(st.dictionaries(KEYS, KEYS, max_size=8), st.lists(st.none() | KEYS, max_size=8))
@settings(max_examples=100)
def test_part_slots_read_back_as_written(rows: dict[bytes, bytes], names: list[bytes | None]) -> None:
    """Bug: a reader that skips the slot count word gives each officer in tools/voice_reference.py its neighbour's
    name part; one that reads past the last slot takes the override slot list after it for a name."""
    blob = runtime.table_blob(rows, names, [1])
    assert [runtime.table_part(blob, i) for i in range(len(names) + 1)] == [*names, None]
