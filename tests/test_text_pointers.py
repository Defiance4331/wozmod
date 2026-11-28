from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

TABLE = Path(__file__).resolve().parents[1] / "data/text/table.json"

# Stock strings that are themselves placeholders or developer markers, so a placeholder translation fits them.
PLACEHOLDER_STOCK = {
    "0ebb59da0ccaa5fe11a50907daca4b979e86cdabdb8c5278661bb35d4b43ef0a",
    "6dbcd5842497303708b440bc858873e49e09fc3081965e5704721f243099de0b",
    "b327104257783da4ad4b3133bf928bd235e1789bbb58ea0fa4a34122248a9835",
    "bd99a376ca4b899232a0492066e1f0fb7852df016bf4d0657b84fd3d423a9eab",
}


@pytest.mark.skipif(not os.environ.get("WOZMOD_DONORS"), reason="set WOZMOD_DONORS to extracted donor folders")
def test_no_pointer_lands_on_a_donor_placeholder_record():
    # Catches a row pointed at a donor's unused placeholder record, which the game then shows as the English.
    from wozmod.text.resolver import DonorResolver

    resolver = DonorResolver(Path(os.environ["WOZMOD_DONORS"]))
    placeholders = {row["key"] for row in json.loads(TABLE.read_text(encoding="utf-8"))["rows"] if "ref" in row
                    and re.fullmatch(r"\s*\d*\s*dummy\s*", resolver.resolve_row(row), re.IGNORECASE)}
    assert placeholders - PLACEHOLDER_STOCK == set()


@pytest.mark.skipif(not os.environ.get("WOZMOD_DONORS"), reason="set WOZMOD_DONORS to extracted donor folders")
def test_every_string_pointer_starts_at_a_donor_string():
    # Catches a pointer shifted into the middle of a donor string, or into another language's copy of it, which
    # still resolves to plausible text. A string starts after the NUL that ends the one before it, or in an
    # archive entry after the ffffffff marker that opens its record (an event line's after its id and length).
    from wozmod.text.resolver import DonorResolver

    resolver, mid = DonorResolver(Path(os.environ["WOZMOD_DONORS"])), []
    for row in json.loads(TABLE.read_text(encoding="utf-8"))["rows"]:
        for ref in [row.get("ref"), *(edit[2] for edit in row.get("edits", []) if isinstance(edit[2], list))]:
            match ref:
                case [donor, "pe", int(at)]:
                    before = resolver.program(donor)[:at][-1:]
                case [donor, "ens" | "fns", int(entry), "cstr", int(at)]:
                    before = resolver.entry(donor, entry)[:at][-8:]
                case _:
                    continue
            if at and not (before.endswith(b"\0") or b"\xff" * 4 in (before[-4:], before[-8:-4])):
                mid.append(f"{row['key'][:12]} {ref}")
    assert mid == []


# The SHA-256 of the text each row showed before an edit pointer replaced its typed-in words.
EDIT_POINTER_TEXT = {
    "5c409fd1bcfef11d44442680292fe620a0597231c48aea6e10cacccadf4d69f0":
        "b61c47aa06fbfeeb47444ee519ea51e7acffcc685752f948eb5610305b6a8ad1",
    "77943f149ea50d6e32d320d99f7da1c3911ef9724bcaa14977d5e2e278325eb6":
        "ab9b6b07822f1e2cbb462c05cc3e509792f4f861d26cd77d23ffce2d7bd9e223",
    "3907b5735daead7e7f78049527b974ebb39d14c7a28f0915d3c714dd49881cce":
        "423ba3d3adf494deccbb9b08ad231e689edbcb431862e4028ea04df2f27d3b65",
    "f88bdb137d94d39a870ccaa38bf414e685f624c56501ad1d5f79d7c4dca52bff":
        "d05b5b2237b8dbee3dc1a390e5d25e2ed71cb04d5016366b3ad2bf255f3e3392",
    "1100e03aaae920c00612d47720c22444c8dcc3ce3098d12dc41e74cf97345636":
        "16d4f831b8b33592bc9c065f93753da4887f5617be9479264c7f7d7fe7baff06",
    "5355308390a2bfd15e9b1c42265f9364075e24674f4b39dfb24df457069570ce":
        "0cb44b9d16e02f789c0d923bd04ab1b89f9ef3a201daa1c31a5051503778b728",
    "077a1163c0f0dcf84fd99cd446dddef8f2eb7cb18dd109abdad95c4a9f163e9b":
        "db6420d7e908491dd039af9271c889dfe186e4228c5840959a397f0afd5d733a",
    "edb96333e942b2a3d144d064c1924b6fa0d837a324a0a67bc7101bad42498e96":
        "0dd9fde1bdeacfa0285f010abd9b22336e68eb045502241d1a353aa38a2490e4",
    "3ec6bfd60126bf5abcfc7390eed9718eb952502a4e090e42eeecd6945d53022f":
        "f7b507bdd628de21b117d1c51eda37efcd2b9af859f00deca190d8eb9708e756",
    "ac5342ad05b17f49a483044d71fea1b1cbce3cf34652f55f3b1a82f43b041446":
        "4f94e7990591d9132ac0a1e9d83ca67cbe34bfa0975c92d83d623f352f47dd1f",
    "32cac15cf6fdc653ea40498a0e2206413a0f8b5d7affba9caefae10ab9561066":
        "f716ed82b89629c7defc7ac0e0c7bd2b7b5461e0c292d866267177076d632326",
    "0b9de5798f7985ae72a84d496fcdd6d27fd5944265e09567b81dd871aecb006f":
        "2999116af7214c6926f296e2e502c78f23e1a63d30a42296fb0cfa4d11ca7385",
}


@pytest.mark.skipif(not os.environ.get("WOZMOD_DONORS"), reason="set WOZMOD_DONORS to extracted donor folders")
def test_rows_that_insert_a_donor_string_read_as_they_did():
    # Catches an edit pointer at the wrong string, or an insert on the wrong side of a space: the screen would show
    # different text from the words the pointer replaced.
    import hashlib

    from wozmod.text.resolver import DonorResolver

    resolver = DonorResolver(Path(os.environ["WOZMOD_DONORS"]))
    rows = {row["key"]: row for row in json.loads(TABLE.read_text(encoding="utf-8"))["rows"]
            if any(isinstance(edit[2], list) for edit in row.get("edits", []))}
    assert set(rows) == set(EDIT_POINTER_TEXT)
    built = {key: hashlib.sha256(resolver.resolve_row(row).encode()).hexdigest() for key, row in rows.items()}
    assert built == EDIT_POINTER_TEXT


@pytest.mark.skipif(not (os.environ.get("WOZMOD_DONORS") and os.environ.get("WOZMOD_GAME")),
                    reason="set WOZMOD_DONORS and WOZMOD_GAME")
@pytest.mark.slow_first
def test_the_real_table_builds_from_the_shipped_rows(tmp_path):
    # Catches a row whose donor text the renderer cannot draw or whose stock string is gone, which only the
    # build from real files sees.
    from wozmod.text.build import resolved_text, write_table
    from wozmod.text.resolver import DonorResolver

    rows, pairs, parts = resolved_text(Path(os.environ["WOZMOD_GAME"]), DonorResolver(Path(os.environ["WOZMOD_DONORS"])),
                                       TABLE)
    write_table(pairs, parts, tmp_path / "table.bin")
    assert len(rows) == len(json.loads(TABLE.read_text(encoding="utf-8"))["rows"])


# Western number minus Japanese number. The first Dynasty Warriors was a fighting game, so the Japanese
# musou series counts one behind it; Samurai Warriors kept Japan's numbers.
SERIES_OFFSET = {"Dynasty Warriors": 1, "Samurai Warriors": 0}


@pytest.mark.skipif(not (os.environ.get("WOZMOD_DONORS") and os.environ.get("WOZMOD_GAME")),
                    reason="set WOZMOD_DONORS and WOZMOD_GAME")
def test_series_titles_use_the_western_number():
    # Catches a title that carries the Japanese series number into English, such as an edit that renumbers
    # the official title down by one or a pointer paired to the title with the same digit.
    import unicodedata

    from wozmod.game_files import STRING as EXE_STRING
    from wozmod.text.resolver import DonorResolver
    from wozmod.text.keys import stock_key

    resolver = DonorResolver(Path(os.environ["WOZMOD_DONORS"]))
    # The gallery titles are program strings; scanning only the program keeps this test fast.
    stock = {}
    for match in EXE_STRING.finditer((Path(os.environ["WOZMOD_GAME"]) / "OROCHI_Z.exe").read_bytes()):
        if keyed := stock_key(match.group()):
            stock[keyed[0]] = keyed[1].decode("cp932")
    wrong, checked = [], 0
    for row in json.loads(TABLE.read_text(encoding="utf-8"))["rows"]:
        title = re.match(rf"({'|'.join(SERIES_OFFSET)})(?: (\d))?\b", resolver.resolve_row(row))
        if title is None:
            continue
        # The stock title's number ends its first word; a title with none is the first game.
        japanese = unicodedata.digit(stock[row["key"]].split()[0][-1], 1)
        checked += 1
        if int(title[2] or 1) != japanese + SERIES_OFFSET[title[1]]:
            wrong.append((row["key"], title[0]))
    assert checked and wrong == []


@pytest.mark.skipif(not (os.environ.get("WOZMOD_DONORS") and os.environ.get("WOZMOD_GAME")),
                    reason="set WOZMOD_DONORS and WOZMOD_GAME")
@pytest.mark.slow_first
def test_each_shown_notice_and_spoken_line_takes_the_donor_record_its_command_shows():
    # Bugs: a notice or Dream line row paired by its place in its table, so a record MOZ inserts or drops (Dream stage
    # 46's notices) puts every later row one donor record off; a pointer typed one record off; a shared string's row
    # (one that points into another donor file than the stages that show it) whose words none of those stages gives.
    # Oracle: stage_joins and notice_join, which pair records through the commands that show them, never through the
    # tables. Each site (stage, record) a command shows is checked whose row points into a donor stage table. The row's
    # words must be what the join gives that site or another site of the same stock string. Where the join gives a
    # site of the string nothing, the row must not take a donor record the join gives another stock string. Story
    # lines pair as Dream lines do, by the speak command's counterpart (WO1 82.11 shows the line its trigger speaks,
    # decisions ledger text row 22), not by voice suffix.
    from wozmod import game_files
    from wozmod.donors import DonorsFolder
    from wozmod.formats.linkdata import decoded_member, ps2_members
    from wozmod.formats.scripts import NOTICE, SPEAK, donor_text, parse_script, quote_tables, quote_text
    from wozmod.text.resolver import DonorResolver
    from wozmod.text.script_alignment import (
        PSP_STAGE_MEMBERS, dream_teams, moz_scripts, stage_joins, wo1_scripts, wo2_x360,
    )
    from wozmod.text.keys import stock_key
    from wozmod.voices.build import PSP_TEXT

    stock = Path(os.environ["WOZMOD_GAME"])
    folders = DonorsFolder(Path(os.environ["WOZMOD_DONORS"]))
    moz = moz_scripts(stock / "LINKDATA2")
    quote_keys = {k[0] for tbl in quote_tables(game_files.archive(stock / "LINKDATA1")[4084])
                  for line in tbl if (k := stock_key(quote_text(line)))}
    members = ps2_members(folders.folder("wo2-psp") / PSP_TEXT, list(PSP_STAGE_MEMBERS.values()))
    psp = {o: parse_script(decoded_member(members[m])) for o, m in PSP_STAGE_MEMBERS.items()}
    joins = stage_joins(moz, wo1_scripts(folders.folder("wo1-x360") / "linkdata_ens"),
                        wo2_x360(folders.folder("wo2-x360") / "linkdata_ens").scripts(), psp,
                        teams=dream_teams(folders.program("wo2-x360")))
    rows = {row["key"]: row for row in json.loads(TABLE.read_text(encoding="utf-8"))["rows"]}
    resolver = DonorResolver(Path(os.environ["WOZMOD_DONORS"]))

    sites, backs, claims = [], {}, {}
    for o, join in joins.items():
        pairs = join.pairs | join.notices
        shown = {("notices", c[1]) if c[0] == NOTICE else ("dialog", c[2])
                 for event in moz[o].events for c in event if c[0] in (NOTICE, SPEAK)}
        for table in ("notices", "dialog"):
            theirs = getattr(join.donor, table).records
            site = [join.source, "fns" if join.source == "wo2-psp" else "ens", join.entry, table]
            for r, line in enumerate(getattr(moz[o], table).records):
                key = next((k[0] for raw in (line.value[2:], line.text_bytes) if (k := stock_key(raw)) and k[0] in rows),
                           None)
                ref = rows[key].get("ref") if key else None
                if (table, r) not in shown or not ref:
                    continue
                if len(ref) != 5 or ref[3] not in ("notices", "dialog"):
                    # A shown notice pointing at a quote table is only backed when that stock string is itself in
                    # LINKDATA1 4084 (shared with battle quotes, where WO1 X360 outranks WO2 PSP); otherwise a
                    # mispaired notice pointing at quotes (like stage 46.91 before its fix) must fail.
                    if table != "notices" or (ref[3] == "quotes" and key in quote_keys):
                        continue
                joined = pairs.get((table, r))
                sites.append((f"{table} {o}.{r} {key[:12]}", key, ref, ref[:4] == site, joined,
                              f"stage{o}.{table[:-1]}{r}"))
                if joined is not None:
                    backs.setdefault(key, set()).add(donor_text(theirs[joined].text_bytes))
                    claims.setdefault((*site, joined), set()).add(key)
    # A reviewed site keeps its row although the join disputes it (data/text/context_exceptions.json, check "notice");
    # an entry whose site no longer fails is stale.
    reviewed = {e["context"] for e in json.loads((TABLE.parent / "context_exceptions.json").read_text(encoding="utf-8"))["exceptions"]
                if e["check"] == "notice"}
    wrong, excepted = [], set()
    for name, key, ref, own, joined, context in sites:
        if resolver.resolve(ref) in backs.get(key, ()):
            continue
        failure = None
        if key in backs and (joined is not None or not own):
            failure = f"{name}: row {ref[2]}.{ref[4]}, " + (f"join {joined}" if own else "in another file")
        elif claims.get(tuple(ref), {key}) - {key}:
            failure = f"{name}: row {ref[2]}.{ref[4]}, which the join gives another string"
        elif len(ref) != 5 or ref[3] not in ("notices", "dialog"):
            # A shown notice whose row points to a quote/other string that no joined notice backs.
            if key not in backs:
                failure = f"{name}: row points outside stage tables ({ref}) with no backing notice join"
        if failure and context in reviewed:
            excepted.add(context)
        elif failure:
            wrong.append(failure)
    assert not wrong, f"{len(wrong)} sites: " + "; ".join(wrong)
    assert reviewed <= excepted, f"stale reviewed notices: {sorted(reviewed - excepted)}"


@pytest.mark.skipif(not (os.environ.get("WOZMOD_DONORS") and os.environ.get("WOZMOD_GAME")),
                    reason="set WOZMOD_DONORS and WOZMOD_GAME")
def test_each_shown_notice_names_the_same_officer_as_stock():
    # Bugs: MOZ replaces a stage's officer (Battle of Honnoji, stage 124 notices 2/7/8/32/33: Toshiie Maeda ->
    # Kazumasu Takigawa, issue #29; stage 61 notice 33: NPC Gyuki -> Coltan) and notice_join still pairs the rewritten
    # Japanese notice with the old donor notice; a mispaired notice (stage 46.91) names a different force or drops the
    # officer; or an English notice names an extra wrong officer/faction absent from stock Japanese (stage 5.47: second
    # Himiko mistranslated as Da Ji; stage 42.54: WO2 fixed-team names on a free-team MOZ Dream stage; stage 126.2:
    # Coalition Army mistranslated as Orochi Army).
    # Oracle: NAME_TABLE in stock OROCHI_Z.exe resolved to English via table_parts plus LINKDATA1[65] cast records,
    # checked both ways (stock JP [0N...] -> EN, and EN [0N...] -> stock JP) across every shown stage notice.
    import re
    import struct

    from wozmod import game_files
    from wozmod.formats.linkdata import archive
    from wozmod.formats.pe import pointer_strings
    from wozmod.formats.scripts import NOTICE
    from wozmod.text.build import NAME_PARTS, NAME_TABLE, resolved_text
    from wozmod.text.resolver import DonorResolver
    from wozmod.text.script_alignment import moz_scripts

    stock = Path(os.environ["WOZMOD_GAME"])
    donors = Path(os.environ["WOZMOD_DONORS"])
    rows, _, parts = resolved_text(stock, DonorResolver(donors), TABLE)
    by_ja = {row["ja"]: row["en"] for row in rows}
    exe = game_files.exe(stock)
    part_en: dict[str, set[str]] = {}
    name_ja: dict[int, str] = {}
    name_en: dict[int, str] = {}
    for idx, raw in enumerate(pointer_strings(exe, NAME_TABLE, NAME_PARTS, 8)):
        if raw and parts[0][idx]:
            j, e = raw.decode("cp932"), parts[0][idx].decode("cp932")
            name_ja[idx], name_en[idx] = j, e
            part_en.setdefault(j, set()).add(e)

    # Ignore generic troop/role descriptors in NAME_TABLE whose English wording varies by notice context.
    generic = {"\u9060\u5442\u667a\u5175", "\u5996\u8853\u5175"}
    # Strip trailing army/unit suffixes when matching a tagged officer name; skip generic words as 2-part splits.
    skip_prefix = {"\u6575", "\u5473\u65b9", "\u5168", "\u5404", "\u7dcf", "\u672c", "\u897f", "\u6771", "\u5357",
                   "\u5317", "\u5927", "\u5c0f", "\u65b0", "\u65e7"}
    skip_suffix = {"\u8ecd", "\u5c06", "\u5175", "\u968a", "\u9663", "\u57ce", "\u9580", "\u7826", "\u5c06\u8ecd"}
    army_suffixes = ("\u8ecd\u56e3", "\u8ecd", "\u968a")
    fold = str.maketrans({"\u014c": "O", "\u014d": "o", "\u016a": "U", "\u016b": "u", "\u00ef": "i",
                          "\u0410": "O", "\u0411": "o", "\u0412": "U", "\u0413": "u", "\u0414": "i"})

    # Map every named officer in LINKDATA1[65] (casts < 640 exclude generic soldier/unit classes) from folded English
    # to the Japanese substring required in stock (the full 1-part name, or the given name of a 2-part Japanese name).
    c65 = archive(stock / "LINKDATA1").read([65])[65]
    cast_count = min(struct.unpack_from("<I", c65, 0)[0], 640)
    en_officer_to_ja: dict[str, set[str]] = {}
    for cid in range(cast_count):
        n1, n2 = struct.unpack_from("<HH", c65, 4 + cid * 36)
        j1, j2, e1, e2 = name_ja.get(n1, ""), name_ja.get(n2, ""), name_en.get(n1, ""), name_en.get(n2, "")
        if not j1 or not e1:
            continue
        if n1 == n2:
            ef = e1.translate(fold).lower()
            if len(ef) >= 4 and (" " in ef or cid < 100 or cid >= 600):
                en_officer_to_ja.setdefault(ef, set()).add(j1)
        elif j2 and e2:
            e1f, e2f = e1.translate(fold).lower(), e2.translate(fold).lower()
            for full in (f"{e2f} {e1f}", f"{e1f} {e2f}"):
                en_officer_to_ja.setdefault(full, set()).add(j2)
    en_suffix_re = re.compile(
        r"\s+(army|unit|forces|force|troops|troop|corps|squad|reinforcements|vanguard|main camp|base|garrison)$"
    )

    def expected_parts(tag: str) -> list[set[str]] | None:
        base = tag
        for suf in army_suffixes:
            if base.endswith(suf) and len(base) > len(suf) and base[:-len(suf)] in part_en:
                base = base[:-len(suf)]
                break
        if base in generic:
            return None
        if base in part_en:
            return [part_en[base]]
        for k in range(1, len(base)):
            a, b = base[:k], base[k:]
            if a in part_en and b in part_en and a not in skip_prefix and b not in skip_suffix:
                return [part_en[a], part_en[b]]
        return None

    reviewed = {e["context"] for e in json.loads((TABLE.parent / "context_exceptions.json").read_text(encoding="utf-8"))["exceptions"]
                if e["check"] == "notice_names"}
    tag_re = re.compile(r"\[(\d\d)([^\[\]]+)\]")
    wrong, excepted = [], set()
    for stage, script in sorted(moz_scripts(stock / "LINKDATA2").items()):
        shown = {c[1] for event in script.events for c in event if c[0] == NOTICE}
        for r, line in enumerate(script.notices.records):
            if r not in shown:
                continue
            ja = line.text_bytes.decode("cp932")
            en = by_ja.get(ja)
            if en is None:
                continue
            en_folded = en.translate(fold).lower()
            context = f"stage{stage}.notice{r}"
            missing = []
            for _, tag in tag_re.findall(ja):
                groups = expected_parts(tag)
                if not groups:
                    continue
                if any(not any(name.translate(fold).lower() in en_folded for name in group) for group in groups):
                    missing.append(tag)
            extra = []
            for _, etag in tag_re.findall(en):
                ef = en_suffix_re.sub("", etag.translate(fold).lower())
                if ef in en_officer_to_ja and not any(req in ja for req in en_officer_to_ja[ef]):
                    extra.append(etag)
            if missing or extra:
                if context in reviewed:
                    excepted.add(context)
                else:
                    wrong.append(
                        f"{context}: {len(missing)} JP tag(s) absent in EN, {len(extra)} EN tag(s) absent in JP"
                    )
    assert not wrong, f"{len(wrong)} notices: " + "; ".join(wrong)
    assert reviewed <= excepted, f"stale reviewed notice_names: {sorted(reviewed - excepted)}"


@pytest.mark.skipif(not (os.environ.get("WOZMOD_DONORS") and os.environ.get("WOZMOD_GAME")),
                    reason="set WOZMOD_DONORS and WOZMOD_GAME")
def test_each_briefing_takes_the_donor_string_its_stage_shows():
    # Bugs: a briefing paired by its place among the 40 blocks, so a count one off where the PSP blocks start (block
    # 28, PSP member 61) gives every PSP stage its neighbour's briefing; a briefing pointer typed into the wrong entry.
    # Oracle: the stage each program shows a briefing for, read from the programs: MOZ block s - 0x28, or s - 0x68
    # from 0x84 (0x548C4F to 0x548C5B); WO2 X360 ENS s + 0xF0D - 0xEEA (0x822B05D0); WO2 PSP member s - 11 for its
    # stages from 0x48 (0x2111CC, 0x2111DC), its stage s being the one whose script is member s + 198 (0x1524E4).
    import struct

    from wozmod.formats.linkdata import archive
    from wozmod.formats.scripts import mesc_blocks
    from wozmod.text.script_alignment import PSP_STAGE_MEMBERS
    from wozmod.text.resolver import DonorResolver
    from wozmod.text.keys import stock_key

    donors, game = Path(os.environ["WOZMOD_DONORS"]), Path(os.environ["WOZMOD_GAME"])
    exe = (game / "OROCHI_Z.exe").read_bytes()
    x360, psp = (donors / "wo2-x360/default.pe").read_bytes(), (donors / "wo2-psp/eboot.prx").read_bytes()

    def moz(va: int, size: int) -> int:  # the immediate ending a MOZ instruction of `size` bytes
        from wozmod.formats import pe
        at = pe.file_offset(pe.layout(exe), va)
        return int.from_bytes(exe[at + size - (4 if size == 5 else 1):at + size], "little")

    def ppc(va: int) -> int:  # addi's signed immediate in the flat X360 image
        word = struct.unpack_from(">I", x360, va - 0x82000000)[0]
        assert word >> 26 == 14, hex(va)
        return (word & 0xFFFF) - ((word & 0x8000) << 1)

    def mips(va: int, opcode: int) -> int:  # the signed immediate of a PSP instruction (code segment at file 0x54)
        word = struct.unpack_from("<I", psp, 0x54 + va)[0]
        assert word >> 26 == opcode, hex(va)
        return (word & 0xFFFF) - ((word & 0x8000) << 1)

    split, late, early = moz(0x548C4F, 5), moz(0x548C56, 3), moz(0x548C5B, 3)
    x360_shift = ppc(0x822B05D0) - ppc(0x822B05D4)
    psp_split, psp_late, psp_script = mips(0x2111CC, 10), mips(0x2111DC, 9), mips(0x1524E4, 9)
    rows = {row["key"]: row for row in json.loads(TABLE.read_text(encoding="utf-8"))["rows"]}
    resolver = DonorResolver(donors)
    blocks = mesc_blocks(archive(game / "LINKDATA1").read([4190])[4190])
    stages = [*range(early, early + 28), *range(split, split + 12)]
    assert [s - (late if s >= split else early) for s in stages] == list(range(len(blocks)))
    wrong = []
    for e, (block, stage) in enumerate(zip(blocks, stages, strict=True)):
        if stage < split:
            shown = ["wo2-x360", "ens", stage + x360_shift, "mesc", 0, 0]
        else:
            psp_stage = PSP_STAGE_MEMBERS[stage] - psp_script
            assert psp_stage >= psp_split
            shown = ["wo2-psp", "fns", psp_stage + psp_late, "mesc", 0, 0]
        row = rows.get(next((k[0] for k in [stock_key(block[0])] if k), None))
        if row is None or "ref" not in row or resolver.resolve(row["ref"]) != resolver.resolve(shown):
            wrong.append(f"block {e} (stage {stage}): row {row and row.get('ref')}, the donor shows {shown}")
    assert not wrong, "; ".join(wrong)
