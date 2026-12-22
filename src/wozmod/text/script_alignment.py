"""Pair stock text with donor records using the migration baseline rules."""

from __future__ import annotations

import re
import struct
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from functools import cached_property, partial
from pathlib import Path
from typing import Callable

from wozmod import game_files, native
from wozmod.donors import WO1_X360, WO2_PSP, WO2_X360
from wozmod.formats.linkdata import archive
from wozmod.formats.scripts import (
    LEAD, NOTICE, SPEAK, Script, ScriptError, caption_cues, donor_text, event_captions,
    event_lines, mesc_blocks, parse_script, quote_tables, quote_text, speak_flags,
)

from .narration_voices import container
from .stage_moments import StageMoments

# Stage s loads ENS 88 + s (0x8219D978).
WO1_SCRIPTS = range(88, 148)


WO2_SCRIPT_MEMBERS = range(2796, 2864)


# Stage s loads LINKDATA2 entry s (0x4F06E7).
MOZ_SCRIPTS = range(144)
DREAM_SCRIPTS = tuple(zip(range(40, 68), range(2836, 2864), strict=True))
DREAM_TEAMS = 0x8EC8


def dream_teams(program: bytes) -> dict[int, frozenset[int]]:
    """Each Dream stage's fixed WO2 X360 team, as WO2 officers, from its decrypted default.pe (DREAM_TEAMS)."""
    return {o: frozenset(program[DREAM_TEAMS + 6 * k:DREAM_TEAMS + 6 * k + 3])
            for k, (o, _) in enumerate(DREAM_SCRIPTS)}


# PSP stage s loads member s + 198 (0x1524E4); stock stage s is PSP stage s - 60.
PSP_STAGE_MEMBERS = {ordinal: ordinal + 138 for ordinal in range(132, 144)}


MIN_SHARED_VOICES = 0.9


# (stock LINKDATA1 entry, donor, the ENS entry it loads, by PS2 member id for WO2): 0x822B05A8, 0x8226F09C,
# 0x822DDE28, 0x822912DC.
NARRATION = ((4071, WO2_X360.name, 60), (4073, WO1_X360.name, 6), (4103, WO2_X360.name, 59), (4105, WO1_X360.name, 18))


# The stock entry, then its blocks' PS2 and PSP members in order. Stage s shows block s - 0x28, or s - 0x68 from 0x84
# (0x548C4A); WO2 X360 shows ENS s + 35 (0x822B05D0), and the PSP its own stage's member s - 11 (0x2111DC).
BRIEFINGS = (4190, range(101, 129), range(61, 73))


# WO1 event slot s loads the entry 0x82293F60 gives it; stock slot s + 68 loads the one 0x49A9B0 gives it.
EVENTS = ((range(177, 239), WO2_X360.name, 2692), (range(245, 283), WO1_X360.name, -96),
          (range(283, 384), WO1_X360.name, -18), (range(401, 402), WO1_X360.name, -35))


# 0x82293F60 loads ENS 149 to 366, where slot 0x25 has a file per officer of the player's (ENS 187 to 265).
WO1_EVENT_ENTRIES = range(149, 367)


def donor_event_entries(source: str) -> list[int]:
    """Every event file of a donor (WO1 X360 ENS ordinals, WO2 X360 PS2 member ids), the ones EVENTS pairs first."""
    paired = sorted({o + shift for ordinals, name, shift in EVENTS if name == source for o in ordinals})
    return paired + [e for e in WO1_EVENT_ENTRIES if e not in paired] if source == WO1_X360.name else paired


QUOTES = (4084, 21, 45)


# (first stock officer the donor lacks, how many). A quote table's index is its officer's id in every game (0x4F6317,
# WO2 X360 0x821BE828, WO1 X360 0x821A2208, PSP 0x15AAE0).
QUOTE_INSERT = (94, 2)
WO1_QUOTE_INSERT = (79, 17)
# the FNS member the PSP loads (0x15ADB4)
PSP_QUOTES = 27
PSP_QUOTE_INSERT = (0, 0)
# The slots each game's quote switch picks (0x4F85D0, WO2 X360 0x821C0B18, WO1 X360 0x821A4230, PSP 0x15A5A8).
QUOTE_SLOTS = (*range(16), *range(22, 71))


def quote_slot_read(table: int, slot: int) -> bool:
    """Whether the quote code of any of the games reads slot of quote table: every entry of the two
    format tables, and an officer table's QUOTE_SLOTS. A line in another slot is never shown, so never voiced."""
    return table < 2 or slot in QUOTE_SLOTS


# By PS2 member id. ENS k is archive id 0xEEA + k, and stage s loads id 0xF51 + s (0x821B9C24).
X360_ENS = {45: 17, 59: 32, 60: 8, **{m: m - 26 for m in range(101, 129)},
            **{m: m - 2693 for m in range(2796, 2969)}}


def _parse(data: bytes) -> Script | None:
    try:
        return replace(parse_script(data), speaks=speak_flags(data))
    except ScriptError:
        return None


def moz_scripts(stem: Path) -> dict[int, Script]:
    """Read every single-member four-section stock stage script. Only the stage scripts are read: the build reads
    nothing else of LINKDATA2 that it does not need, so another mod's change there does not stop the install."""
    entries = game_files.archive(stem)
    single = entries.read(o for o in MOZ_SCRIPTS if o in entries and entries.parts(o) == 1)
    return {o: parsed for o, data in single.items() if data[:4] == b"\x04\0\0\0" and (parsed := _parse(data))}


def wo1_scripts(stem: Path) -> dict[int, Script]:
    """Read the WO1 X360 USA stage scripts."""
    return {o: parse_script(d, ">") for o, d in archive(stem).read(WO1_SCRIPTS).items()}


@dataclass(frozen=True)
class Wo2Donor:
    """A member reader keyed by PS2 ids, with word order and row source."""

    members: Callable[[list[int]], dict[int, bytes]]
    order: str
    source: str

    def scripts(self) -> dict[int, Script]:
        return {m: parse_script(d, self.order) for m, d in self.members(list(WO2_SCRIPT_MEMBERS)).items()}


def x360_members(ens: Path, members) -> dict[int, bytes]:
    """Read X360 archive entries using the matching PS2 member ids."""
    found = archive(ens).read(sorted({X360_ENS[m] for m in members}))
    return {m: found[X360_ENS[m]] for m in members}


def wo2_x360(ens: Path) -> Wo2Donor:
    return Wo2Donor(partial(x360_members, ens), ">", "wo2-x360")


def pair_scripts(moz: dict[int, Script], donors: list[Script]) -> dict[int, Script]:
    """Pair stock scripts with donors sharing at least 90% of the voice union."""
    pairs = {}
    donor_voices = [(d.dialog_suffixes, d) for d in donors]
    for ordinal, entry in moz.items():
        voices = entry.dialog_suffixes
        if not voices or not donor_voices:
            continue
        best = max(donor_voices, key=lambda v: len(voices & v[0]) / len(voices | v[0]))
        if len(voices & best[0]) / len(voices | best[0]) >= MIN_SHARED_VOICES:
            pairs[ordinal] = best[1]
    return pairs


def _commands(script: Script, speaker: Callable[[int], object] | None = None) -> list[tuple[tuple, tuple | None]]:
    """The command stream as (token, command), each event closed by an end token. A command's token is its opcode,
    and a speak's also its speaker as speaker gives it (speaker None leaves speakers out)."""
    stream = []
    for event in script.events:
        stream += [((c[0], speaker(c[1])) if speaker and c[0] == SPEAK else (c[0],), c) for c in event]
        stream.append((("end",), None))
    return stream


def _aligned(ours: list, theirs: list) -> list[tuple[int, int, int]]:
    """(our index, their index, length of the matching run) for each pair of equal tokens SequenceMatcher aligns."""
    blocks = SequenceMatcher(None, ours, theirs, autojunk=False).get_matching_blocks()
    return [(block.a + k, block.b + k, block.size) for block in blocks for k in range(block.size)]


def _speak_votes(pairs: list[tuple[Script, Script]],
                 tokens: Callable[[Script, Script], tuple[Callable | None, Callable | None]],
                 wild: object = None) -> Counter:
    """(stock speaker, donor speaker) votes over paired stage scripts: each pair's commands are aligned with the speak
    tokens tokens gives for it (stock, donor; None leaves speakers out), and each aligned speak (whose stock token is
    wild, if given) votes for its counterpart's speaker with the length of the run it sits in."""
    votes: Counter = Counter()
    for moz, donor in pairs:
        ours, theirs = tokens(moz, donor)
        a, b = _commands(moz, ours), _commands(donor, theirs)
        for i, j, run in _aligned([t for t, _ in a], [t for t, _ in b]):
            if a[i][0][0] == SPEAK and (wild is None or a[i][0][1] == wild):
                votes[a[i][1][1], b[j][1][1]] += run
    return votes


def person_map(pairs: list[tuple[Script, Script]]) -> dict[int, int]:
    """Stock speaker to donor speaker over paired stage scripts, in two passes.

    First, the commands are aligned by opcode alone, and persons pair one to one, the largest vote first, so a person
    only stray matches reach maps to nothing. Then the commands are aligned again by speaker, where a stock person
    the first pass left unpaired, and a donor person none of whose stock persons speak in that stage, are both the
    same unknown token; each unpaired stock person takes the donor person of its largest vote there. That second
    pass finds the person whose only first-pass vote a copied event shifted onto a neighbour (WO2 X360 person 542,
    MOZ 558: MOZ copies Dream stage 47's events 32 and 33), and a donor person MOZ names by two ids (PSP persons 92
    and 93 are MOZ 605 and 618 in Z Dream stages 135 and 142, and MOZ 92 and 93 in stage 141), so several stock
    persons may share a donor person."""
    first = _speak_votes(pairs, lambda moz, donor: (None, None))
    persons, taken = {}, set()
    for (ours, theirs), _ in sorted(first.items(), key=lambda item: (-item[1], item[0][::-1])):
        if ours not in persons and theirs not in taken:
            persons[ours] = theirs
            taken.add(theirs)
    stock_of = {theirs: ours for ours, theirs in persons.items()}
    unknown = ("unknown",)

    def tokens(moz: Script, donor: Script) -> tuple[Callable, Callable]:
        here = {c[1] for event in moz.events for c in event if c[0] == SPEAK}
        return lambda p: persons.get(p, unknown), lambda p: p if stock_of.get(p) in here else unknown

    second = _speak_votes(pairs, tokens, unknown)
    for (ours, theirs), _ in sorted(second.items(), key=lambda item: (-item[1], item[0])):
        persons.setdefault(ours, theirs)
    return persons


def _record_pairs(ours: list, theirs: list) -> list[tuple[int, int]]:
    """(our record, their record) for each pair the table alignment makes: records with equal keys SequenceMatcher
    aligns, and the records between two aligned neighbours (or a table end), in order, where each side holds as many.
    That gap fill is order within an equal-count gap, not code: no donor command links these records. Its guard is
    speech recognition of the takes it gives (tests/test_subtitle_contexts.py,
    test_no_reviewed_voice_shows_a_neighbours_line), and stage_join lets it pair only the lines no moment reaches.
    Those are records whose keys MOZ changed but not their place: a line the donor holds but no donor command speaks,
    which MOZ speaks (story lines WO2 X360 5.13 and 28.5, whose voice suffixes agree), or a line MOZ gave another
    speaker. A record MOZ inserts or drops leaves the counts unequal, so nothing there pairs."""
    pairs = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, ours, theirs, autojunk=False).get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            pairs += zip(range(i1, i2), range(j1, j2), strict=True)
    return pairs


def _record_keys(script: Script, table: str, key: Callable[[tuple], object]) -> list[tuple]:
    """Each record of a table by the commands that show it (the sorted keys of those commands), or unshown."""
    opcode, word = (SPEAK, 2) if table == "dialog" else (NOTICE, 1)
    found = defaultdict(set)
    for command in (c for event in script.events for c in event if c[0] == opcode):
        found[command[word]].add(key(command))
    return [tuple(sorted(found[r], key=repr)) if r in found else ("unshown",)
            for r in range(len(getattr(script, table).records))]


def stage_join(moz: Script, donor: Script, persons: dict[int, int], team: frozenset[int] | None = None,
               wo1: bool = False) -> tuple[dict[tuple[str, int], int], dict[int, int]]:
    """Pair a stock stage script's spoken lines with its donor script's: ("dialog", stock line) to donor line.
    persons are the stock persons' donor persons, team the donor's fixed team (Dream stages 40-67, dream_teams), wo1
    whether the donor is WO1 X360 (its condition types are numbered apart).

    A line pairs by its moments (stage_moments): the donor line each matched stock event, or chain, speaks where the
    line is spoken. A line no moment reaches, or whose moments speak different donor lines, pairs by its table
    (_record_pairs, by the speakers of the speak commands that speak each line), with a donor line no moment gives
    another line: the lines on the 20 donor events MOZ restructured past the matching (Dream stage 50 lines 28 to 31
    among them), the donor lines no donor command speaks (story WO2 X360 5.13 and 28.5), and Dream stage 50 line 5, which
    four moments put on WO2 X360 line 5 and one on its line 8. A line only variants or MOZ's own events speak, and
    the table leaves unpaired, keeps its Japanese (Dream stage 60 line 54, spoken where WO2 X360 speaks line 27 only
    for teams without Ling Tong, so WO2's line 27 goes to MOZ's line 27, spoken at the moment WO2's team plays). A
    line no command speaks pairs with nothing. Notices pair through notice_join. Also returns the stock events that
    stand in for a matched one and play beside it under the team (StageMoments.stand_ins)."""
    a, b = _record_keys(moz, "dialog", lambda c: persons.get(c[1], ("stock", c[1]))), \
        _record_keys(donor, "dialog", lambda c: c[1])
    table = {r: d for r, d in _record_pairs(a, b) if a[r] != ("unshown",)}
    notices = _notice_pairs(moz, donor, persons, table)
    matching = StageMoments(moz, donor, persons, notices, team, wo1)
    moments = matching.line_moments()
    pairs = {r: d for r, (d, *more) in moments.items() if not more}
    spoken = defaultdict(set)
    for r, lines in moments.items():
        for d in lines:
            spoken[d].add(r)
    pairs |= {r: d for r, d in table.items() if r not in pairs and spoken[d] <= {r}}
    return {("dialog", r): d for r, d in sorted(pairs.items())}, matching.stand_ins(set(pairs))


@dataclass(frozen=True)
class StageJoin:
    """A stock stage script (stock) and its donor script (source, ENS or FNS ordinal), stage_join's line pairs with
    it, the stock persons' donor persons as person_map gives them, and the stock events that stand in for another
    under the donor's team, to the event each stands in for (StageMoments.stand_ins)."""

    source: str
    entry: int
    donor: Script
    pairs: dict[tuple[str, int], int]
    persons: dict[int, int]
    stock: Script
    stand_ins: dict[int, int] = field(default_factory=dict)

    @cached_property
    def notices(self) -> dict[tuple[str, int], int]:
        """("notices", stock notice) to donor notice, as notice_join pairs them."""
        return {("notices", r): d for r, d in notice_join(self).items()}


def stage_joins(moz: dict[int, Script], wo1: dict[int, Script], wo2: dict[int, Script],
                psp: dict[int, Script] | None = None, teams: dict[int, frozenset[int]] | None = None
                ) -> dict[int, StageJoin]:
    """Join each paired stock stage script (wo1 by ENS ordinal, wo2 by PS2 member id, psp by stock ordinal): story
    stages pair with the donor script that shares their voices (pair_scripts), Dream stages by DREAM_SCRIPTS, Z Dream
    stages by PSP_STAGE_MEMBERS; each donor's persons come from all of its pairs. A Dream stage's lines pair under
    WO2 X360's team for it (teams, dream_teams), which a Dream stage joined to WO2 needs."""
    ordinal = {id(s): (WO1_X360.name, m) for m, s in wo1.items()} | {id(s): (WO2_X360.name, X360_ENS[m])
                                                                     for m, s in wo2.items()}
    paired = {o: (*ordinal[id(d)], d) for o, d in pair_scripts(moz, [*wo1.values(), *wo2.values()]).items()}
    paired |= {o: (WO2_X360.name, X360_ENS[m], wo2[m]) for o, m in DREAM_SCRIPTS if o in moz and m in wo2}
    paired |= {o: (WO2_PSP.name, PSP_STAGE_MEMBERS[o], d) for o, d in (psp or {}).items() if o in moz}
    persons = {source: person_map([(moz[o], d) for o, (s, _, d) in paired.items() if s == source])
               for source in (WO1_X360.name, WO2_X360.name, WO2_PSP.name)}
    dream = {o for o, _ in DREAM_SCRIPTS}
    if (missing := sorted(o for o, (source, _, _) in paired.items() if o in dream and source == WO2_X360.name
                          and o not in (teams or {}))):
        raise ValueError(f"Dream stages {missing} pair with WO2 X360 but have no WO2 team (dream_teams)")
    joins = {}
    for o, (source, entry, d) in paired.items():
        pairs, stand_ins = stage_join(moz[o], d, persons[source], (teams or {}).get(o) if o in dream else None,
                                      source == WO1_X360.name)
        joins[o] = StageJoin(source, entry, d, pairs, persons[source], moz[o], stand_ins)
    return joins


# A notice command's text variable and format (0x4F1903, 0x4F190E). Its word 2, the unit, is numbered apart in each
# game's stage tables (0x4F18B6, WO2 X360 0x821BA288).
NOTICE_WORDS = (3, 4)


def _command_rows(script: Script, speaker: Callable[[int], object], line: Callable[[int], object]
                  ) -> tuple[list[tuple[tuple, tuple, tuple | None]], list[int]]:
    """(token, likeness token, command) for each command, each event closed by an end mark, and each row's event."""
    rows, events = [], []
    for e, commands in enumerate(script.events):
        for c in commands:
            if c[0] == SPEAK:
                token = (SPEAK, speaker(c[1]))
                rows.append((token, (*token, line(c[2])), c))
            else:
                token = (NOTICE, *(c[w] for w in NOTICE_WORDS)) if c[0] == NOTICE else (c[0],)
                rows.append((token, token, c))
            events.append(e)
        rows.append((("end",), ("end",), None))
        events.append(e)
    return rows, events


LIKENESS_SCALE = 1000


def _alignment(stock: Script, donor: Script, persons: dict[int, int], lines: dict[int, int]
               ) -> tuple[dict[int, set[int]], dict[int, set[int]]]:
    """The earliest and the latest optimal alignment of two stage scripts' command streams (lines are the
    stock lines' donor lines so far, persons the stock persons' donor persons), each as the donor notices the
    counterparts of each stock notice's commands show."""
    ours, oe = _command_rows(stock, lambda p: persons.get(p, ("stock", p)), lambda r: lines.get(r, ("stock", r)))
    theirs, te = _command_rows(donor, lambda p: p, lambda r: r)

    holders: dict[tuple, Counter] = defaultdict(Counter)
    for (_, bag, _), f in zip(theirs, te, strict=True):
        holders[bag][f] += 1
    sizes, their_sizes = Counter(oe), [te.count(f) for f in range(len(donor.events))]
    likeness = [[0] * len(their_sizes) for _ in stock.events]
    for (e, bag), count in Counter(zip(oe, (bag for _, bag, _ in ours), strict=True)).items():
        for f, their_count in holders[bag].items():
            likeness[e][f] += min(count, their_count)
    for e, row in enumerate(likeness):
        row[:] = [k * LIKENESS_SCALE // max(sizes[e], their_size) for k, their_size in zip(row, their_sizes, strict=True)]
    shows_text_score = 2 * LIKENESS_SCALE * (len(ours) + len(theirs)) + 1
    numbers: dict[tuple, int] = {}
    our_rows = [(numbers.setdefault(token, len(numbers)),
                 shows_text_score if c and c[0] in (NOTICE, SPEAK) else LIKENESS_SCALE, e)
                for (token, _, c), e in zip(ours, oe, strict=True)]
    their_rows = [(numbers.setdefault(token, len(numbers)), f) for (token, _, _), f in zip(theirs, te, strict=True)]
    if not hasattr(native.module, "stream_alignments"):
        raise RuntimeError("the stage joins need the wozmod-native package (uv sync --extra native)")

    def found(traced: list[tuple[int, int]]) -> dict[int, set[int]]:
        found = defaultdict(set)
        for i, j in traced:
            if (c := ours[i][2]) is not None and c[0] == NOTICE:
                found[c[1]].add(theirs[j][2][1])
        return found

    earliest, latest = native.module.stream_alignments(our_rows, their_rows, likeness)
    return found(earliest), found(latest)


def notice_join(join: StageJoin) -> dict[int, int]:
    """Each shown stock notice of a stage join's stock script with its donor notice: the one its commands'
    counterparts show. A notice is left out when its commands show different donor notices, or when the earliest and the
    latest best alignment disagree."""
    return _notice_pairs(join.stock, join.donor, join.persons, {r: d for (_, r), d in join.pairs.items()})


def _notice_pairs(stock: Script, donor: Script, persons: dict[int, int], lines: dict[int, int]) -> dict[int, int]:
    earliest, latest = _alignment(stock, donor, persons, lines)
    return {r: d for r, (d, *more) in latest.items() if not more and earliest.get(r) == {d}}


def _decoded(pairs) -> list[tuple[bytes, str]]:
    """Keep pairs with nonblank stock text and valid nonblank donor English."""
    return [(jp, text) for jp, en in pairs
            if jp.strip(b" \n\x81\x40") and en and (text := donor_text(en)) and text.strip()]


# The first stage's or scene's container entry, stock and donor: 0x55FB07, 0x822B09C8; 0x599A75, 0x822DCB24.
NARRATION_ENTRIES = {4071: (1, 4), 4103: (2, 5)}


def narration_places(entry: int, moz: bytes, donor: bytes) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """Each shown stock narration line's (MESC block, line) with the donor's for the same page, scene, record or
    command."""
    if entry == 4073:
        return [((p, j), (p, j)) for p, (a, b) in enumerate(zip(mesc_blocks(moz), mesc_blocks(donor), strict=False))
                for j in range(min(len(a), len(b)))]
    ours, theirs = container(moz), container(donor)
    if entry == 4105:
        places, at = [], [0, 0]
        for a, b in zip(ours[:-1], theirs[:-1], strict=False):
            places += [((0, at[0] + j), (0, at[1] + j)) for j in range(min(a[0], b[0]))]
            at = [at[0] + a[0], at[1] + b[0]]
        return places
    first, donor_first = NARRATION_ENTRIES[entry]

    def shown(data: bytes, order: str) -> list[int]:
        if entry == 4071:
            return [struct.unpack_from(f"{order}4I", data, k)[1] for k in range(0, len(data), 16)]
        rows = (struct.unpack_from(f"{order}HHIII", data, k) for k in range(0, len(data) - 15, 16))
        return [text for kind, _, _, _, text in rows if kind == 2]

    return [((0, a), (0, b)) for k in range(min(len(ours) - first, len(theirs) - donor_first))
            for a, b in zip(shown(ours[first + k], "<"), shown(theirs[donor_first + k], ">"), strict=False)]


def narration_pairs(entry: int, moz: bytes, donor: bytes) -> list[tuple[bytes, str]]:
    """The stock and donor text of each narration line pair narration_places gives."""
    ours, theirs = mesc_blocks(moz), mesc_blocks(donor)
    return _decoded((ours[a][j], theirs[b][k]) for (a, j), (b, k) in narration_places(entry, moz, donor))


def donor_event_lines(events, order: str) -> dict[int, bytes]:
    """Donor event subtitles by line index over all of the donor's event files. An event line plays voice record
    base + index in whichever file shows it (WO1 X360 0x821888F0, WO2 X360 0x8219F8D8), so the index names one line
    game-wide; an index carrying two texts is dropped."""
    lines: dict[int, bytes | None] = {}
    for data in events:
        for index, text in event_lines(data, order).items():
            lines[index] = text if lines.get(index, text) == text else None
    return {i: t for i, t in lines.items() if t is not None}


def event_pairs(moz: bytes, english: dict[int, bytes]) -> list[tuple[bytes, str]]:
    """Pair event subtitles with the donor line of the same index (donor_event_lines), the line its voice plays.
    A stock line without Japanese is no text (MOZ leaves a 0x08 byte at index 81 of its WO1 events)."""
    return _decoded((t, english[i]) for i, t in event_lines(moz).items() if i in english and re.search(LEAD, t))


def event_caption_pairs(moz: bytes, donor: bytes, order: str = "<") -> list[tuple[bytes, str]]:
    """Pair the place captions of a stock event and its donor event by sub-scene and order inside it."""
    english = {(scene, ordinal): text for scene, ordinal, text in event_captions(donor, order)}
    return _decoded((text, english[scene, ordinal]) for scene, ordinal, text in event_captions(moz)
                    if (scene, ordinal) in english)


def caption_pairs(moz: bytes, donor: bytes) -> list[tuple[bytes, bytes]]:
    """Join each donor cue to the stock cue with the greatest positive overlap."""
    ours, joined = caption_cues(moz), {}
    for start, end, text in caption_cues(donor):
        overlap, at = max((min(end, e) - max(start, s), i) for i, (s, e, _) in enumerate(ours))
        if overlap > 0 and text.strip():
            joined.setdefault(at, []).extend(text.split())
    return [(ours[at][2], b" ".join(words)) for at, words in joined.items()]


def paired_quote_tables(moz: bytes, donor: bytes, order: str = "<", insert: tuple[int, int] = QUOTE_INSERT,
                        ) -> list[tuple[list[bytes], list[bytes]]]:
    """Pair format and officer tables by officer id, leaving the stock officers the donor lacks unpaired; slot k of a
    table pairs with slot k of its donor table (QUOTE_SLOTS)."""
    ours, theirs = quote_tables(moz), quote_tables(donor, order)
    at, count = insert
    theirs[2 + at:2 + at] = [[]] * count
    return list(zip(ours, theirs, strict=False))


def quote_pairs(moz: bytes, donor: bytes, officers: bool = True, order: str = "<",
                insert: tuple[int, int] = QUOTE_INSERT) -> list[tuple[bytes, str]]:
    """Pair notice formats by ordinal and optionally officer quotes by slot."""
    tables = paired_quote_tables(moz, donor, order, insert)
    tables = tables if officers else tables[:2]
    return _decoded((quote_text(m), quote_text(d)) for a, b in tables for m, d in zip(a, b, strict=False) if m and d)
