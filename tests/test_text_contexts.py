"""The subtitle context model (src/wozmod/text/contexts.py) on synthetic bytes, and its runtime model against the C."""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
from itertools import product
from pathlib import Path

import pytest

from wozmod.formats.voice_ids import EVENT_VOICES, event_voice
from wozmod.formats.events import event_scenes
from wozmod.runtime import layout
from wozmod.runtime.text_table import table_blob
from wozmod.text import contexts
from wozmod.text.movie_captions import movie_schedule, movie_slot_entry
from synthetic import container, mesc, spans, strings, write_stock_archive
from synthetic import timed_event as event_file

RUNTIME = Path(__file__).resolve().parents[1] / "runtime"


def test_an_event_window_runs_from_its_speak_to_the_next_text_record() -> None:
    # Bugs: the clock read one tick off (it starts at -1 and clamps to 0), a window ended at the next gate instead of
    # the next text record, a line read through a shifted offset, a big-endian donor file read little-endian. Oracle:
    # the record chain built here, with ticks chosen by hand.
    for order in "<>":
        data = event_file([(30.0, 90.0, 7, b"a"), (120.0, 200.0, 9, b"b")], 300.0, order, captions=((100.0, b"c"),))
        scene = event_scenes(data, order)
        assert [(w.index, w.start, w.end, w.end_by) for w in scene.windows] == [(7, 30, 90, "clear"), (9, 120, 200, "clear")]
        assert [(c.sub, c.ordinal, c.text) for c in scene.captions] == [(0, 0, b"c")]
        assert scene.lengths == (300.0,)
    last = event_scenes(event_file([(30.0, 400.0, 7, b"a")], 300.0), "<")
    assert [(w.end, w.end_by) for w in last.windows] == [(301, "end")]  # the scene ends before the clear runs


def test_a_clear_on_the_last_frame_is_the_scene_end() -> None:
    # Bug: a line cleared on its sub-scene's last frame (the retimer's clamp when the English clip outlasts the
    # event, 254.1 line 438) read as cleared early, so C2 reports a cut the scene end makes. Oracle: the record
    # chain built here; a clear one tick before the end is still a clear.
    windows = event_scenes(event_file([(30.0, 300.0, 7, b"a"), (100.0, 299.0, 9, b"b")], 300.0), "<").windows
    assert [(w.end, w.end_by) for w in windows] == [(100, "speak"), (299, "clear")]
    last = event_scenes(event_file([(30.0, 300.0, 7, b"a")], 300.0), "<").windows
    assert [(w.end, w.end_by) for w in last] == [(300, "end")]


def test_two_cues_with_one_stock_string_are_two_contexts_with_their_own_donor_lines() -> None:
    # Bug: contexts deduplicated by the stock string (or a cue paired with the wrong donor cue), so movie021 c1,
    # which repeats c0's Japanese but has its own X360 line, would never be compared with its own line.
    table = table_blob({b"\x82\xa0": b"First line"})  # what a string-keyed row gives both cues
    shown = lambda kind, raw: (*contexts.shown_text(table, kind, raw), None)  # noqa: E731
    english = contexts.shown_text(table, "movie", b"\x82\xa0")[0]  # the cue as the schedule serves it either way
    cues = [(10, 50, english), (60, 90, english)]
    donor = (("wo2-x360", "ens", 266), [(12, 48, "First line"), (61, 91, "Second line")])
    found = contexts.cue_contexts("movie021", "japanese", cues, donor, shown, "stock")
    assert [(c.id, [line.text for line in c.candidates]) for c in found] == [
        ("movie021.c0", ["First line"]), ("movie021.c1", ["Second line"])]
    assert found[0].text == found[1].text


def test_a_wo1_event_line_finds_its_donor_line_by_voice_record_in_any_ens_entry() -> None:
    # Bug: the donor line of an event voice looked up in one donor file chosen by a fixed entry shift (EVENTS paired
    # stock event 283 with ENS 265 only, while its lines are in ENS 249 and 257), so the line its voice speaks is not
    # found and our text passes. The voice plays record 957 + index whatever file holds the line.
    files = {265: event_file([(10.0, 20.0, 5, b"Other line")], 50.0, ">"),
             249: event_file([(10.0, 20.0, 150, b"Own line")], 50.0, ">"),
             12: b"\x00\x00\x00\x02not an event file at all"}
    lines = dict(contexts.event_records("wo1-x360", files, ">"))
    voice = event_voice(283, 150)
    base, first, _ = EVENT_VOICES["wo1-x360"]
    assert voice == base + 150
    record = first + voice - base  # the WO1 event block maps id to record one to one
    assert (lines[("wo1-x360", record)].pointer, lines[("wo1-x360", record)].text) == (
        ("wo1-x360", "ens", 249, "event", 150), "Own line")


def test_a_movie_cue_takes_the_caption_schedule_of_the_donor_file_it_plays() -> None:
    # Bug: the schedule taken from the slot instead of the file data/movies.json plays there, so a slot pointed at
    # another donor movie keeps the old movie's captions. Expected: WO2 X360 MEVnn's captions are ENS 245 + nn
    # (ENS 246 to 270 hold MEV01 to MEV25); WO1 X360 mev02 to mev05 have French timing in FNS 369 to 372 and no
    # English captions; the other donor movies have none.
    row = lambda slot, donor, name: {"slot": slot, "donor": donor, "source": f"data/movie/{name}.wmv"}  # noqa: E731
    assert movie_schedule(row("movie003", "wo2-x360", "MEV07")) == ("wo2-x360", "ens", 252)
    assert movie_schedule(row("movie001", "wo2-x360", "MEV01")) == ("wo2-x360", "ens", 246)
    assert movie_schedule(row("movie103", "wo1-x360", "mev03")) == ("wo1-x360", "fns", 370)
    assert [movie_schedule(row("movie100", "wo1-x360", n)) for n in ("mev06", "mev01")] == [None, None]
    assert movie_schedule(row("movie031", "wo2-x360", "story_title0")) is None


def test_each_movie_slot_reads_the_schedule_entry_the_loader_reads() -> None:
    # Bug: a slot mapped to its neighbour's schedule entry, or a slot that loads none given one. Expected from the
    # loader 0x56A2C0 and its gate 0x56A3B0: slot = movie number (movie1NN at 36 + NN, movie2NN at 46 + NN); slots
    # 0, 26-37, 42-45 and 48 load nothing; entry = 145 + slot, with slots 38-41 at 26-29 and 46 on at slot - 16.
    expected = {"movie000": None, "movie001": 146, "movie025": 170, "movie026": None, "movie027": None,
                "movie027_wo1": None, "movie027_wo2": None, "movie035": None,
                "movie100": None, "movie101": None, "movie102": 171, "movie105": 174, "movie106": None,
                "movie200": 175, "movie201": 176, "movie202": None}
    assert {slot: movie_slot_entry(slot) for slot in expected} == expected


def _c_function(source: str, name: str) -> str:
    """The text of a top-level C function or declaration whose line starts with name's pattern, to its closing }."""
    start = re.search(rf"^{name}", source, re.M).start()
    end = source.index("\n}\n", start) + 3
    return source[start:end]


def _c_define(source: str, name: str, value: str = r"\b.*") -> str:
    """A #define line to compile as the runtime has it: its values are C (a macro, a pointer, a variable), not numbers."""
    return re.search(rf"^#define {name}{value}$", source, re.M).group(0)


def _case(source: str, hook: int) -> str:
    """A hook's case in english_hook, up to the next case."""
    start = source.index(f"    case {hook}:", source.index("static u32 english_hook("))
    body = re.compile(r"(    case \d+:[^\n]*\n)+").match(source, start).end()  # past the labels it shares
    return source[start:re.compile(r"\n    case \d+:|\n    default:").search(source, body).start()]


def test_the_text_hooks_look_up_the_kinds_the_context_model_says() -> None:
    # Bug: a hook gains or loses its table lookup in C (hook 44 stops looking movie cues up once the installer writes
    # each cue's English into its schedule) while contexts.LOOKUP_HOOKS still says it looks them up, so the model
    # shows the player another text than the game does.
    source = layout.SOURCE  # runtime/shared.h, then english_runtime.c
    calls = {hook: bool(re.search(r"\b(text|voiced_line)\(", _case(source, hook)))
             for hooks in contexts.LOOKUP_HOOKS.values() for hook in hooks}
    assert calls == {hook: True for hook in calls}
    assert bool(re.search(r"\btext\(f->ecx", _case(source, 44))) == bool(contexts.LOOKUP_HOOKS["movie"])
    assert "voiced_line(f->arg[2]" in _case(source, 9)


@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_each_text_hook_looks_up_the_key_the_context_model_uses(private_display, tmp_path: Path) -> None:
    # Bugs: the runtime looks a voiced line up by another key than contexts.lookup_keys (its text without the
    # suffix first, or the suffix row never tried), or served() picks another loose folder than contexts.served_entry
    # (the Japanese voice served the English-voice schedule, or the voice folder losing to the other), or a still
    # event's or WO1 page's draw stops trying its line with the voice key (camp talk then shows the shared row's
    # English) while VOICE_KEYED_MESC says it does; a spoken stage line's own row (its stage and line) is not tried
    # first, or is tried for a line parsed outside a speak (a quote), or for the other line of its string; under the
    # English voice a line's "@E" row (the words its English take says) is not tried first, or is tried under the
    # Japanese voice too. The C under test is the runtime's own enrt_translate, text, event_line, overridden_part,
    # spoken_text, voiced_line and served, compiled from english_runtime.c; page_voice, which reads the game's memory,
    # is a stub.
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    source = layout.SOURCE  # runtime/shared.h, then english_runtime.c
    rows = {b"line@0012": b"Own wording", b"line": b"Shared wording", b"other": b"Other", b"quote": b"Quote",
            b"line@V0942": b"Voiced wording", b"line@E0942": b"English take's wording",
            b"line@0012@L1.12": b"Line wording"}
    stills = [(site, hook, voice, text)
              for site, hook, voice in (("STILL_DRAW", 1, 942), ("STILL_Z_DRAW", 1, 1480),
                                        ("NARRATION_DRAW", 1, 942), ("STILL_CODE", 20, 942),
                                        ("0x5995D9", 20, 1480), ("NARRATION_CODE", 20, 942))
              for text in (b"line", b"other")]
    blob = table_blob(rows)
    lines = [b"00line@0012", b"00line@0013", b"00other@0001", b"00none@0002", b"01quote@00042", b"00line"]
    speaks = [(b"00line@0012", (1, 12)), (b"00line@0012", (1, 11)), (b"00line@0012", (2, 12)), (b"00line", (1, 12))]
    folders = [name.replace("\\\\", "/").rstrip("/") for name in
               re.findall(r'L"([^"]*)"', re.search(r"loose_dirs\[\d+\] = \{([^}]*)\}", source).group(1))]
    assert folders == [f for f, _ in contexts.LOOSE_FOLDERS], "contexts.LOOSE_FOLDERS is not the runtime's loose_dirs"
    cases = [(held, mode) for held in product((0, 1), repeat=len(folders)) for mode in ("english", "japanese")]
    glue = "\n".join([
        "#include <windows.h>", "#include <stdio.h>", "#include <string.h>", '#include "text_fit.h"',
        '#include "voice_slots.h"',
        '#include "event_line.h"' if (RUNTIME / "event_line.h").exists() else "",
        "typedef unsigned int u32; typedef unsigned short u16; typedef unsigned char u8;",
        "static u32 inner; static const u32 *enrt_table; static u32 voice_saved;",
        _c_define(source, "VOICE_DIR"),
        # the release build's Japanese-voice test in served() (a test build adds a test op's override to it)
        _c_define(source, "VOICES_JAPANESE", " voice_saved"),
        re.search(r"^static struct loose \{.*$", source, re.M).group(0), "static u32 loose_count;",
        "static struct loose loose_store[64];",  # the runtime may grow its table at run time: loose is then a pointer
        _c_function(source, r"struct frame \{").replace("\n}\n", "\n}"), ";",
        *(_c_function(source, rf"static \w+ \**{name}\(") for name in ("fnv", "same", "len", "copy")),
        _c_function(source, r"const char \*enrt_translate\("),
        # A part override (served by its stock pointer, before the row): none in this table, so no game memory is read.
        *(_c_define(source, macro) for macro in ("NAME_PART", "NAMES", "OVERRIDES", "NAME_PARTS", "WEAPON_PART")),
        _c_function(source, r"static const char \*overridden_part\(const char \*s\)\n\{"),
        "static u32 voice_mode; static struct frame no_frame;", "#define VOICE_MODE voice_mode",
        *(_c_define(source, site) for site in ("STILL_DRAW", "STILL_Z_DRAW", "NARRATION_DRAW", "STILL_CODE",
                                               "STILL_CODE_END", "NARRATION_CODE", "NARRATION_CODE_END",
                                               "STILL_Z_COUNTS", "STILL_PLATE")),
        re.search(r"^enum page_kind \{[^}]*\};$", source, re.M).group(0),
        _c_function(source, r"static enum page_kind page_kind\(u32 ret, u32 id\)\n\{"),
        "static u32 page_voice(enum page_kind kind) { return kind == PAGE_STILL_Z ? 1480 : 942; }",
        _c_function(source, r"static const char \*event_line\(const char \*s, u32 ret, u32 id\)\n\{"),
        _c_function(source, r"static u32 text\("),
        *(_c_define(source, macro) for macro in ("SPEAK_PARSE", "NO_LINE")),
        re.search(r"^static u32 spoken_stage\b.*$", source, re.M).group(0),
        _c_function(source, r"static const char \*spoken_text\("), _c_function(source, r"static u32 voiced_line\("),
        _c_function(source, r"static struct loose \*served\("),
        "static const unsigned char blob[] = {" + ",".join(map(str, blob)) + "};",
        "static const char *shown_by(const char *line, const struct frame *f) {  /* hook 9, then hook 6 on the bare text */",
        "    static char bare[256]; const char *v = (const char *)voiced_line((u32)line, 9, f), *at = strrchr(v + 2, '@');",
        "    size_t n = at ? (size_t)(at - (v + 2)) : strlen(v + 2);",
        "    memcpy(bare, v + 2, n), bare[n] = 0;", "    return (const char *)text((u32)bare, 6, &no_frame);", "}",
        "static const char *shown(const char *line) { return shown_by(line, &no_frame); }",
        "static const char *spoken(const char *line, u32 stage, u32 at) {  /* the speak (hook 118) set the line */",
        "    static struct frame f = {.ret = SPEAK_PARSE};",
        "    spoken_stage = stage, spoken_line = at;", "    return shown_by(line, &f);", "}",
        "int main(void) {", "    enrt_table = (const u32 *)blob;",
        "    loose = loose_store;" if re.search(r"^static struct loose \{.*\} \*loose;", source, re.M) else "",
        *(f'    puts(shown("{line.decode()}"));' for line in lines),
        *(f'    puts(spoken("{line.decode()}", {stage}, {at}));' for line, (stage, at) in speaks),
        '    puts(shown("00line@0012"));  /* another parse (a quote) while the last speak said stage 1 line 12 */',
        *(f'    puts((const char *)text((u32)"{line[2:].decode()}", 1, &no_frame));' for line in lines),
        *(f'    voice_saved = {japanese}; {{ static struct frame f = {{.ret = {site}}}; '
          f'puts((const char *)text((u32)"{text.decode()}", {hook}, &f)); }}'
          for japanese in (0, 1) for site, hook, _, text in stills),
        '    voice_saved = 0; { static struct frame f = {.ret = STILL_PLATE}; puts((const char *)text((u32)"line", 13, &f)); }',
    ] + [line for held, mode in cases for line in (
        "    loose_count = 0;",
        *(f"    loose[loose_count++] = (struct loose){{4396, 1, {d}}};" for d, h in enumerate(held) if h),
        f"    voice_saved = {int(mode == 'japanese')};",
        '    { struct loose *e = served(4396); printf("%d\\n", e ? (int)e[0].' + ("dir" if "u32 key, size, dir" in source
                                                                              else "voice") + " : -1); }")]
      + ["    return 0;", "}"])
    (tmp_path / "keys.c").write_text(glue, encoding="utf-8")
    subprocess.run(["i686-w64-mingw32-gcc", "-std=gnu11", "-O1", "-w", "-I", str(RUNTIME), str(tmp_path / "keys.c"),
                    "-o", str(tmp_path / "keys.exe")], check=True)
    env = {**os.environ, "WINEPREFIX": str(tmp_path / "prefix"), "WINEDEBUG": "-all", "WINEDLLOVERRIDES": "mscoree,mshtml="}
    out = subprocess.run(["wine", str(tmp_path / "keys.exe")], env={**env, "WINEDLLOVERRIDES": "winedbg.exe=d;mscoree,mshtml="},
                         check=True, capture_output=True, timeout=120).stdout
    got = out.decode().replace("\r", "").split("\n")
    voiced, got = got[:len(lines)], got[len(lines):]
    said, got = got[:len(speaks) + 1], got[len(speaks) + 1:]
    drawn, still = got[:len(lines)], got[len(lines):len(lines) + 2 * len(stills)]
    plate = got[len(lines) + 2 * len(stills)]
    served = got[len(lines) + 2 * len(stills) + 1:-1]
    assert voiced == [contexts.shown_text(blob, "stage", line[2:])[0].decode() for line in lines]
    assert said == [*(contexts.shown_text(blob, "stage", line[2:], line=at)[0].decode() for line, at in speaks),
                    contexts.shown_text(blob, "quote", b"line@0012")[0].decode()]
    assert said[:2] == ["Line wording", "Own wording"]  # the model and the runtime could agree on no lookup at all
    assert drawn == [contexts.shown_text(blob, "event", line[2:])[0].decode() for line in lines]
    assert still == [contexts.shown_text(blob, "mesc", text, voice, english_voice=not japanese)[0].decode()
                     for japanese in (0, 1) for _, _, voice, text in stills]
    assert plate == "Shared wording"  # STILL_PLATE lies inside STILL_CODE but draws a name plate, never a voiced line
    assert "English take's wording" in still and "Voiced wording" in still  # each voice reached its own row
    expected = []
    for held, mode in cases:
        mod = tmp_path / f"mod-{''.join(map(str, held))}"
        for d, (folder, _) in enumerate(contexts.LOOSE_FOLDERS):
            if held[d]:
                (mod / "wozmod" / folder).mkdir(parents=True, exist_ok=True)
                (mod / "wozmod" / folder / "4396.bin").write_bytes(str(d).encode())
        found = contexts.served_entry(mod, 4396, mode)
        expected.append(found.decode() if found is not None else "-1")
    assert served == expected


def test_a_camp_talk_filler_line_the_game_skips_has_no_context() -> None:
    # Bug: mesc_contexts keeps a camp-talk line the game never draws (stock scene 0x25 line 19, a copy of line 18's
    # text over line 20's voice), so every context check judges a line no player sees, or the skip catches officer
    # 0x4E too. Expected by hand from the advance 0x59C8D0: a line whose record names officer 0x4F or above is
    # never drawn; the others are, in MESC order with their voice ids.
    def scene(*officers: int) -> bytes:
        return b"".join(bytes([len(officers), officer]) + bytes(14) for officer in officers)

    data = container(scene(0x06, 0x4F, 0x4E), *(scene(0x06) for _ in range(55)), mesc(*(b"x" for _ in range(58))))
    voices = [100 + i for i in range(58)]
    drawn = [(position, voice) for position, _, voice in contexts.drawn_mesc_lines(contexts.CAMP_TALK, data, voices)]
    assert drawn == [(0, 100)] + [(i, 100 + i) for i in range(2, 58)]


def test_an_officer_quote_slot_no_game_reads_neither_shows_nor_voices(tmp_path: Path) -> None:
    # Bug: quote contexts and the voice map keep officer slots 16-21, which no game's quote code reads
    # (script_alignment.QUOTE_SLOTS), so the checks judge lines no player sees and the bank carries clips nothing
    # plays (137 wordless WO1 X360 ones), or the cut is one slot off at either end. Expected by hand from QUOTE_SLOTS.
    from wozmod.formats.voice_ids import WO2_SUFFIX_BASE
    from wozmod.voices.maps import quote_slots

    suffixed = {15: 501, 16: 502, 21: 503, 22: 504}
    officer = [b"00q@%d" % suffixed[k] if k in suffixed else b"" for k in range(23)]
    quotes = spans([strings(b"33F1"), strings(b"32N1"),
                    spans([strings(*officer)])], struct.pack("<I", 3))
    write_stock_archive(tmp_path, "LINKDATA1", {contexts.QUOTES_ENTRY: quotes})
    world = contexts.World(tmp_path, tmp_path, tmp_path, tmp_path)
    world.clip_lines = lambda voice_id, mode: (None, ())
    world._shown = lambda kind, raw, voice_id=None: (raw, None, None)
    found = world.quote_contexts("japanese")
    assert [(c.id, c.voice_id) for c in found] == [("quote2.15", WO2_SUFFIX_BASE + 500),
                                                   ("quote2.22", WO2_SUFFIX_BASE + 503)]
    tables = [([b"33F1"], [b"x"]), ([b"32N1"], [b"y"]), (officer, [b"d@%d" % k for k in range(23)])]
    assert [voice for voice, _ in quote_slots(tables)] == [WO2_SUFFIX_BASE + 500, WO2_SUFFIX_BASE + 503]
