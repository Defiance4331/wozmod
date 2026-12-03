"""Every voiced line under the English voice, what plays and why, for checking a player's report (developer tool).

    uv run --extra native python tools/voice_reference.py build
    uv run python tools/voice_reference.py why stage107.31 | 5562 | "words from the subtitle or the Japanese"
    uv run python tools/voice_reference.py why stage139 SPEAKER "OTHER OFFICER"   # every term must match

build writes reference/voice-lines.tsv in the main checkout: one row per voiced line of src/wozmod/text/contexts.py
(stage lines, battle quotes, cutscene lines, narration) with what plays under the English voice and the stock and
donor text, and the speaker and stage a player's report names. It holds game text, so it is git-ignored and never
published (decisions ledger, text row 45). why prints the rows every term matches: a term that is a context id or voice
id picks that line, any other term matches as case-folded text in the context id, speaker, with, stage or text. It first
rebuilds the file when what the build reads (BUILD_INPUTS) changed since the commit it was built from.

Verdicts (decisions ledger, text rows 22 and 46):
- english: a donor take plays. Its number column says whether the take is filed under the stock line's own number
  (same) or another (other: MOZ moved or replaced the line, so its words may differ from the Japanese; dream: a
  Dream stage line, which MOZ numbers anew).
- japanese, moz-original: no donor records the line; the stock take plays under our or the PSP's English.
- japanese, REPLACED: the subtitle is a line a donor records, so the line exists there and should play its English:
  a bug, which tests/test_subtitle_contexts.py (C6) reports.

The after column names the line the stage script speaks just before (stage lines): a line MOZ added sits in an
event of its own, after a line both games speak, so a donor recording of that moment has the earlier line only.

The speaker is the officer the stage script's speak command names (stage lines), or the officers whose quote table it
is (battle quotes); with names who speaks the stage lines just before and after it, so a report that two officers
meet finds their exchange; the stage is the stage's battle name, with a Dream stage's team. Other lines have none (-).
"""

from __future__ import annotations

import argparse
import csv
import re
import struct
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

import checkout

REFERENCE = checkout.main_checkout() / "reference/voice-lines.tsv"
COLUMNS = ("context", "speaker", "with", "stage", "kind", "voice_id", "verdict", "take", "number", "after", "row",
           "japanese", "english", "take_says")
SEARCHED = ("context", "speaker", "with", "stage", "japanese", "english", "take_says")  # the columns a why term's words match
# What build reads, as git paths: a change to any of them since the file's commit makes why rebuild it first.
BUILD_INPUTS = ("src/wozmod/text", "src/wozmod/voices", "src/wozmod/formats", "src/wozmod/runtime/text_table.py",
                "data/text", "tools/voice_reference.py")
# MOZ's Dream teams: one 6-byte row per Dream record k, bytes 0-2 its three officers (script_alignment.DREAM_TEAMS),
# 28 rows for stages 40-67 then 12 for the Z Dream stages 132-143 (0x5471F7: stage k + 40 below 28, else k + 104).
DREAM_TEAMS, DREAM_ROW = 0x6D62F2, 6


def recorded_lines(world) -> dict[str, set[str]]:
    """The words of every line each donor records (World.by_clip), by donor."""
    found = defaultdict(set)
    for lines in world.by_clip.values():
        for line in lines:
            found[line.donor].add(line.text)
    return found


def verdict(context, recorded: dict[str, set[str]]) -> str:
    """english, japanese moz-original or japanese REPLACED for an English-voice context with a voice id."""
    if context.voice is not None:
        return "english"
    row = context.row or {}
    donor = row["ref"][0] if row.get("source") == "edited" else row.get("source")  # an authored row may cite a line
    return f"japanese REPLACED: {donor} records this line" if context.text in recorded.get(donor, ()) \
        else "japanese moz-original"


def _number(context) -> str:
    """same or other: whether a stage line's or quote's take is the donor record of the stock line's own suffix;
    dream for a Dream stage line, which MOZ numbers anew whatever donor line it reuses."""
    from wozmod.formats.voice_ids import PSP_CLIP_BASE, WO1_RECORD_BASE, WO2_CLIP_BASE
    from wozmod.text.script_alignment import DREAM_SCRIPTS

    base = {"wo1-x360": WO1_RECORD_BASE, "wo2-x360": WO2_CLIP_BASE, "wo2-psp": PSP_CLIP_BASE}
    suffix = re.search(rb"@([0-9]+)$", context.stock)
    if context.kind not in ("stage", "quote") or not context.banked or not suffix:
        return "-"
    if context.kind == "stage" and int(context.id[5:].split(".")[0]) in {o for o, _ in DREAM_SCRIPTS}:
        return "dream"
    donor, record = context.banked
    return "same" if record == int(suffix[1]) - 1 + base[donor] else "other"


class Speech(NamedTuple):
    after: str  # the line the stage script speaks just before this one's first speak, or -
    speakers: tuple[int, ...]  # the cast ids that speak it
    beside: tuple[int, ...]  # the cast ids that speak the lines just before and after its first speak


def stage_speech(moz: dict) -> dict[str, Speech]:
    """Each stock stage line's context id to its Speech. The line before is what the player heard last, to set beside
    a donor recording of the same moment: MOZ adds lines in events of their own, after a line both games speak (Dream
    stage 66 speaks its new line 41 right after line 12). The speakers beside it are whom the line answers and who
    answers it, which a player's report names. A speak names its speaker in word 1 (scripts.SPEAK), a cast id: MOZ's
    handler 0x4F17E0 reads that cast record (0x9C8FD0 + 36 * word 1)."""
    from wozmod.text.script_alignment import SPEAK, _commands

    first, speakers = {}, defaultdict(dict)
    for o, script in moz.items():
        speaks = [(f"stage{o}.{args[2]}", args[1]) for (op, *_), args in _commands(script) if op == SPEAK]
        for i, (line, speaker) in enumerate(speaks):
            first.setdefault(line, (speaks[i - 1] if i else ("-", None), speaks[i + 1:i + 2]))
            speakers[line][speaker] = None
    return {line: Speech(before[0], tuple(speakers[line]),
                         tuple(c for c in (before[1], *(c for _, c in next_)) if c is not None))
            for line, (before, next_) in first.items()}


def officer_names(exe: bytes, cast: bytes, table: bytes) -> list[str]:
    """Every cast record's English name (text_room.CAST: a record starts with its surname and given-name parts, u16
    each), composed as english_runtime.c compose() does: one part where both are the same, a part ending in a space
    before the other, else the given name first. A part with no English keeps its stock text, as part() does."""
    from wozmod.formats.pe import pointer_strings
    from wozmod.runtime.text_room import CAST_HEADER, CAST_RECORD, NAME_PARTS, NAME_TABLE
    from wozmod.runtime.text_table import decode_english, table_part

    stock = pointer_strings(exe, NAME_TABLE, NAME_PARTS, 8)

    def part(i: int) -> str:
        english = table_part(table, i)
        return decode_english(english, "replace") if english is not None else stock[i].decode("cp932", "replace")

    names = []
    for c in range(struct.unpack_from("<I", cast)[0]):
        surname, given = struct.unpack_from("<2H", cast, CAST_HEADER + CAST_RECORD * c)
        a, b = part(surname), part(given)
        names.append(a if surname == given else a + b if a.endswith(" ") else f"{b} {a}")
    return names


def quote_speakers(cast: bytes, officers: list[str]) -> dict[int, str]:
    """Each officer quote table's speakers, by quote table: the quote pickers take the table of the speaking cast
    record's byte 5 after the two format tables (script_alignment, PSP_QUOTES; MOZ 0x4F6317). A table up to three
    names share is theirs; a generic officer's table, which hundreds of units share, names none (-)."""
    from wozmod.runtime.text_room import CAST_HEADER, CAST_RECORD

    sharing = defaultdict(dict)
    for c, name in enumerate(officers):
        sharing[cast[CAST_HEADER + CAST_RECORD * c + 5]][name] = None
    return {2 + table: " / ".join(names) if len(names) <= 3 else "-" for table, names in sharing.items()}


def battle(stage: int) -> int:
    """The battle that names stage (MOZ 0x5877C0): stages 129-131 share battle 124, the Z Dream stages 132-143 are
    battles 125-136, and the other stages from 68 on are 4 lower."""
    found = 128 if 129 <= stage <= 131 else stage
    return found - (3 if stage >= 132 else 0) - (4 if stage >= 68 else 0)


def stage_names(exe: bytes, table: bytes, officers: list[str]) -> dict[int, str]:
    """Each stage's English battle name (program_join SAME_ID_TABLES battles, MOZ 0x552E10), a Dream stage's with its
    team (DREAM_TEAMS), the three officers its menu shows."""
    from wozmod.formats import pe
    from wozmod.runtime.text_table import decode_english, table_lookup
    from wozmod.text.program_join import SAME_ID_TABLES
    from wozmod.text.script_alignment import DREAM_SCRIPTS, MOZ_SCRIPTS, PSP_STAGE_MEMBERS

    battles = SAME_ID_TABLES["battles"]["moz"]
    stock = pe.pointer_strings(exe, battles.va, battles.count, battles.stride)

    def english(raw: bytes) -> str:
        found = table_lookup(table, raw)
        return decode_english(found, "replace") if found is not None else raw.decode("cp932", "replace")

    names = {s: english(stock[battle(s)]) for s in MOZ_SCRIPTS}
    at = pe.file_offset(pe.layout(exe), DREAM_TEAMS)
    for k, s in enumerate([*(o for o, _ in DREAM_SCRIPTS), *PSP_STAGE_MEMBERS]):
        team = exe[at + DREAM_ROW * k:at + DREAM_ROW * k + 3]
        names[s] += f" (Dream: {', '.join(officers[c] for c in team)})"
    return names


def report_keys(context, speech: dict[str, Speech], quotes: dict[int, str], officers: list[str],
                stages: dict[int, str]) -> tuple[str, str, str]:
    """The speaker, with and stage columns of a context: stage lines have all three, battle quotes a speaker, other
    lines none (-)."""
    def names(cast: tuple[int, ...]) -> str:
        return " / ".join(dict.fromkeys(officers[c] for c in cast)) or "-"

    if context.kind == "stage":
        line = context.id.split("#")[0]
        spoken = speech.get(line, Speech("-", (), ()))
        return names(spoken.speakers), names(spoken.beside), stages[int(line[5:].split(".")[0])]
    if context.kind == "quote":
        return quotes.get(int(context.id[5:].split(".")[0]), "-"), "-", "-"
    return "-", "-", "-"


def _head() -> str:
    return subprocess.run(["git", "-C", str(checkout.REPO), "rev-parse", "--short", "HEAD"],
                          capture_output=True, text=True, encoding="utf-8").stdout.strip()


def build() -> int:
    from wozmod.formats.linkdata import archive
    from wozmod.runtime.text_room import CAST
    from wozmod.text.contexts import World, build_text_stage

    found = checkout.inputs()
    game, donors = Path(found["WOZMOD_GAME"]), Path(found["WOZMOD_DONORS"])
    with tempfile.TemporaryDirectory() as stage:
        world = World(game, donors, build_text_stage(game, donors, Path(stage)), checkout.REPO / "data/text")
        contexts = [c for c in world.contexts("english") if c.voice_id is not None]
        table = world.table
    exe, cast = (game / "OROCHI_Z.exe").read_bytes(), archive(game / "LINKDATA1")[CAST]
    officers = officer_names(exe, cast, table)
    quotes, stages = quote_speakers(cast, officers), stage_names(exe, table, officers)
    recorded, speech = recorded_lines(world), stage_speech(world._dialogue.moz)
    REFERENCE.parent.mkdir(exist_ok=True)
    partial = REFERENCE.with_suffix(".partial")
    with partial.open("w", encoding="utf-8", newline="") as out:
        out.write(f"# built from {_head()} by tools/voice_reference.py: game text, never commit or publish\n")
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(COLUMNS)
        for c in contexts:
            take = f"{c.voice[0]}:{c.voice[1]}" if c.voice else "stock"
            speaker, beside, stage_name = report_keys(c, speech, quotes, officers, stages)
            spoken = speech.get(c.id.split("#")[0])
            writer.writerow([c.id, speaker, beside, stage_name, c.kind, c.voice_id, verdict(c, recorded), take,
                             _number(c), spoken.after if spoken else "-", (c.row or {}).get("source", "none"),
                             c.stock.decode("cp932", "replace"), c.text,
                             " / ".join(line.text for line in c.candidates)])
    partial.replace(REFERENCE)
    counts = defaultdict(int)
    for c in contexts:
        counts[verdict(c, recorded).split(":")[0]] += 1
    print(f"{len(contexts)} voiced lines in {REFERENCE}: {dict(counts)}")
    return 0


def matches(row: dict[str, str], terms: list[str], exact: set[str]) -> bool:
    """Whether every term matches row: a term in exact (a context id or voice id of the file) picks that line and its
    repeats (#1, #2), any other term must be case-folded text in one of the SEARCHED columns."""
    def match(term: str) -> bool:
        if term in exact:
            return row["context"].split("#")[0] == term or row["voice_id"] == term
        return any(term.casefold() in row[k].casefold() for k in SEARCHED)
    return all(match(term) for term in terms)


def _stale(built: str) -> bool:
    """Whether what build reads changed between commit built and HEAD (or built is no commit git knows)."""
    return built != _head() and subprocess.run(
        ["git", "-C", str(checkout.REPO), "diff", "--quiet", f"{built}..HEAD", "--", *BUILD_INPUTS],
        capture_output=True).returncode != 0


def _built() -> str:
    with REFERENCE.open(encoding="utf-8") as stream:
        header = stream.readline()
    return header.split()[3] if header.startswith("# built from") else "?"


def why(terms: list[str]) -> int:
    if REFERENCE.is_file() and _stale(built := _built()):
        # The build needs the native extra, which a plain uv run of why leaves out.
        done = subprocess.run(["uv", "run", "--extra", "native", "python", str(Path(__file__).resolve()), "build"],
                              cwd=checkout.REPO, capture_output=True, text=True, encoding="utf-8")
        if done.returncode:
            print(done.stdout + done.stderr, file=sys.stderr)
            return done.returncode
        print(f"(rebuilt {REFERENCE.name}: what it is built from changed since {built})")
    if not REFERENCE.is_file():
        print(f"no {REFERENCE}: run tools/voice_reference.py build", file=sys.stderr)
        return 2
    with REFERENCE.open(encoding="utf-8") as stream:
        stream.readline()
        rows = list(csv.DictReader(stream, delimiter="\t"))
    exact = {r["context"].split("#")[0] for r in rows} | {r["voice_id"] for r in rows}
    hits = [r for r in rows if matches(r, terms, exact)]
    for r in hits[:40]:
        print("\n".join(f"{k:>9}: {r[k]}" for k in COLUMNS) + "\n")
    print(f"{len(hits)} lines match" + (" (first 40 shown)" if len(hits) > 40 else ""))
    return 0 if hits else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="write reference/voice-lines.tsv from the stock game and donors")
    lookup = commands.add_parser("why", help="the lines every term matches (context id, voice id, speaker, stage, text)")
    lookup.add_argument("terms", nargs="+")
    args = parser.parse_args()
    return build() if args.command == "build" else why(args.terms)


if __name__ == "__main__":
    sys.exit(main())
