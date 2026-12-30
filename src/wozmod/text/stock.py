"""Find canonical stock strings for the hash-keyed text data."""

from __future__ import annotations

import struct
from collections import ChainMap
from pathlib import Path

from wozmod import game_files
from wozmod.formats.voice_ids import event_voice
from wozmod.formats.pe import pointer_strings
from wozmod.formats.scripts import (
    EVENT_TEXT, ScriptError, event_lines, mesc_blocks, parse_script, quote_tables, quote_text,
)

from .keys import english_voice_form, event_voice_form, stock_key
from .build import NAME_PARTS, NAME_TABLE, TableBuildError
from .inventory import CAPTIONS, EVENTS, JAPANESE, MESC_SITES, MESSAGE_COUNT, MESSAGES, SCANNED
from .narration_voices import VOICE_KEYED, line_voices
from .script_alignment import QUOTES


def stage_line_form(text: bytes, stage: int, line: int) -> bytes:
    """A spoken stage line (its text with its @NNNN suffix) with its stage and dialog line, as the runtime looks it up
    before the line alone (runtime spoken_text, voice_slots.h): two lines can carry one string yet play different
    takes (wozmod.voices.maps.voice_slots), and each needs its own row."""
    return text + b"@L%d.%d" % (stage, line)


def stock_strings(stock: Path) -> ChainMap:
    """SHA-256 of canonical CP932 bytes mapped to those bytes, without donors, to look keys up in.

    A spoken line or officer quote is also listed with its @NNNN voice suffix: the runtime looks the whole line up
    first (runtime voiced_line), so a row keyed that way gives one voiced line its own English where another line
    with the same text is voiced from another donor. An event line, a WO1 narration page line and a still event's
    line (camp talk) are listed with their voice id the same way, and a spoken stage line with its stage and line.
    Last come the exe's other strings (game_files.StockBytes.strings), which only a lookup reads."""
    found: dict[str, bytes] = {}
    seen: set[bytes] = set()

    def add(value: bytes) -> None:
        if value in seen:
            return
        seen.add(value)
        if keyed := stock_key(value):
            found[keyed[0]] = keyed[1]

    def add_japanese(value: bytes) -> None:
        if value not in seen and JAPANESE.search(value) and value.strip(b" \n\x81\x40"):
            add(value)

    linkdata2 = game_files.archive(stock / "LINKDATA2")
    for ordinal, data in linkdata2.read(
            o for o in sorted(SCANNED) if o in linkdata2 and (linkdata2.parts(o) == 1 or o in EVENTS)).items():
        if ordinal in CAPTIONS and len(data) >= 4:
            count = struct.unpack_from("<I", data)[0]
            for text in data[4 + 8 * count:].split(b"\0")[:count]:
                add_japanese(text)
            continue
        if ordinal in EVENTS:
            for index, value in event_lines(data).items():
                add(value)
                if (voice := event_voice(ordinal, index)) is not None:
                    add(event_voice_form(value, voice))
                    add(english_voice_form(value, voice))
            for match in EVENT_TEXT.finditer(data):
                add(match.group(1) or match.group(2))
            continue
        if data[:4] == b"\x04\0\0\0":
            try:
                script = parse_script(data)
            except ScriptError:
                continue
            for record in script.notices.records:
                add(record.text_bytes)
            for line, record in enumerate(script.dialog.records):
                add(record.text_bytes)
                if record.dialog_suffix:
                    add(record.value[2:])
                    add(stage_line_form(record.value[2:], ordinal, line))
    linkdata1 = game_files.archive(stock / "LINKDATA1")
    exe = game_files.exe(stock)
    ld1_data = linkdata1.read([*MESC_SITES, QUOTES[0]])
    for entry in MESC_SITES:
        data = ld1_data[entry]
        blocks = mesc_blocks(data)
        for block in blocks:
            for text in block:
                add_japanese(text)
        if entry in VOICE_KEYED:
            if lines := [line for block in blocks for line in block]:
                for value, voice in zip(lines, line_voices(exe, entry, data), strict=True):
                    add(event_voice_form(value, voice))
                    add(english_voice_form(value, voice))
    for value in pointer_strings(exe, MESSAGES, MESSAGE_COUNT, 4):
        add_japanese(value)
    for value in pointer_strings(exe, NAME_TABLE, NAME_PARTS, 8):
        add(value)
    for table in quote_tables(ld1_data[QUOTES[0]]):
        for line in table:
            add(line[2:])
            add(quote_text(line))
    return ChainMap(found, exe.strings(stock_key))


def resolve_stock_ref(stock: Path, reference: list, key: str) -> bytes:
    """Resolve [exe, file offset, byte length] and verify its canonical hash."""
    if not isinstance(reference, list) or len(reference) != 3 or reference[0] != "exe":
        raise TableBuildError(f"row {key}: invalid stock reference")
    _, offset, length = reference
    if type(offset) is not int or type(length) is not int or offset < 0 or length <= 0:
        raise TableBuildError(f"row {key}: invalid stock reference span")
    raw = game_files.exe(stock)[offset:offset + length]
    if len(raw) != length:
        raise TableBuildError(f"row {key}: stock reference exceeds executable")
    keyed = stock_key(raw)
    if keyed is None:
        raise TableBuildError(f"row {key}: stock reference is not CP932")
    if keyed[0] != key:
        raise TableBuildError(f"row {key}: stock reference hash differs")
    return keyed[1]
