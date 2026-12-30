from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
from pathlib import Path

import pytest

from wozmod.formats.shouts import (
    ShoutBankError, moz_se_banks, pool_growth, psp_se_entries, se_entries, se_plan, wo2_se_entries,
)

RATE, SPAN, BATCH = 4000, 1 << 14, 16


def _spectra(jobs: list[tuple[str, bytes]]):
    """Each clip's normalised spectrum, for cross-correlation by product."""
    import numpy as np

    unique = list(dict.fromkeys(jobs))
    after = ["-f", "s16le", "-ac", "1", "-ar", str(RATE)]

    def decode_batch(part: tuple[tuple[str, bytes], ...]) -> list[bytes]:
        with tempfile.TemporaryDirectory(prefix="wozmod-shout-test-") as folder:
            command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-filter_threads", "1"]
            for k, (form, data) in enumerate(part):
                Path(folder, f"{k}.in").write_bytes(data)
                command += ["-f", form, "-i", str(Path(folder, f"{k}.in"))]
            for k in range(len(part)):
                command += ["-map", f"{k}:a", *after, str(Path(folder, f"{k}.out"))]
            subprocess.run(command, capture_output=True, check=True, stdin=subprocess.DEVNULL)
            return [Path(folder, f"{k}.out").read_bytes() for k in range(len(part))]

    cached = {}
    with ThreadPoolExecutor(os.process_cpu_count()) as pool:
        pcms = [pcm for out in pool.map(decode_batch, batched(unique, BATCH, strict=False)) for pcm in out]
    for job, pcm in zip(unique, pcms, strict=True):
        x = np.frombuffer(pcm, dtype=np.int16)[:SPAN // 2].astype(np.float64)
        x -= x.mean() if len(x) else 0
        norm = np.linalg.norm(x)
        cached[job] = np.fft.rfft(x / norm, SPAN) if len(x) >= 400 and norm else None
    return [cached[job] for job in jobs]


@pytest.mark.skipif(os.environ.get("WOZMOD_SHOUT_BANKS") != "1" or not shutil.which("ffmpeg")
                    or not os.environ.get("WOZMOD_DONORS") or not os.environ.get("WOZMOD_GAME"),
                    reason="set WOZMOD_SHOUT_BANKS=1, WOZMOD_DONORS and WOZMOD_GAME, with ffmpeg")
def test_every_english_shout_bank_plays_its_own_officers_recordings() -> None:
    """Bug: a MOZ bank is paired with another officer's donor bank: by position onto WO2 X360's repeated banks
    (San Zang played Zhao Yun's shouts), a donor gap in the wrong place (every later officer shifted), or the
    PSP numbered otherwise than MOZ. The oracle is the recordings: the PSP's Japanese pack holds the stock
    takes, and its English pack many of the Xbox 360 takes, each in the bank of PSP officer id + 8.

    A WO1 X360 and a WO2 X360 bank of one MOZ bank hold one officer's clips (WO1 reuses WO2's bytes). Among the
    officer banks (MOZ 9-104, PSP 8-103), the PSP Japanese bank with the most stock takes is the MOZ bank's less
    one, and a PSP English bank sharing three or more takes with a planned Xbox 360 bank is the same one (one or two
    can be a chance match of short grunts)."""
    from wozmod.formats.shouts import shout_file
    from wozmod.formats.linkdata import moz_entries, ps2_members
    from wozmod.voices.build import PSP_SHOUTS

    game, donors = Path(os.environ["WOZMOD_GAME"]), Path(os.environ["WOZMOD_DONORS"])
    seidx, se = moz_entries(game / "LINKDATA1.BIN", game / "LINKDATA1.IDX", [4056, 4057]).values()
    stock = moz_se_banks(seidx, se)
    packs = ps2_members(donors / "wo2-psp" / PSP_SHOUTS, [0, 1])
    banks = {disc: wo2_se_entries((donors / disc / "link_sebank.hdx").read_bytes()) for disc in ("wo1-x360", "wo2-x360")}
    banks["wo2-psp"] = psp_se_entries(packs[1])
    japanese = psp_se_entries(packs[0])
    plan = se_plan(stock, banks)
    files = {disc: (donors / disc / "link_sebank.bdx").read_bytes() for disc in ("wo1-x360", "wo2-x360")}

    def clip(disc: str, bank: int, j: int) -> bytes:
        offset, size, *_ = banks[disc][bank][j]
        return packs[1][offset:offset + size] if disc == "wo2-psp" else files[disc][offset:offset + size]

    users, plays = {}, {}
    for moz, sources in plan.items():
        for disc, bank in {(disc, bank) for disc, bank, _ in sources}:
            users.setdefault((disc, bank), []).append(moz)
        plays.setdefault(tuple(hashlib.sha256(clip(*s)).digest() for s in sources), []).append(moz)
    shared = {f"{disc} {bank}": mozs for (disc, bank), mozs in users.items() if len(mozs) > 1}
    same = [mozs for mozs in plays.values() if len(mozs) > 1]

    disagree = []
    for moz, sources in plan.items():
        pair = {disc: bank for disc, bank, _ in sources if disc != "wo2-psp"}
        if len(pair) == 2:
            one = {hashlib.sha256(clip("wo1-x360", pair["wo1-x360"], j)).digest() for j in range(len(banks["wo1-x360"][pair["wo1-x360"]]))}
            two = {hashlib.sha256(clip("wo2-x360", pair["wo2-x360"], j)).digest() for j in range(len(banks["wo2-x360"][pair["wo2-x360"]]))}
            if len(one & two) * 2 < len(one):
                disagree.append(moz)

    officers = range(9, 105)
    entries = {moz: len(se_entries(stock[moz][0])) for moz in officers}
    jobs, at = [], {}

    def add(key, form: str, data: bytes) -> None:
        at[key] = len(jobs)
        jobs.append((form, data))

    for moz in officers:
        header, data = stock[moz]
        for k, entry in enumerate(se_entries(header)):
            rate = struct.unpack_from("<H", header, entry + 4)[0]
            _, offset, size = struct.unpack_from("<III", header, entry + 16)
            body = data[12 + offset:12 + offset + size]
            fmt = struct.pack("<HHIIHHHH", 0x11, 1, rate, rate * 512 // 1017, 512, 4, 2, 1017)
            chunk = b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(body)) + body
            add(("moz", moz, k), "wav", b"RIFF" + struct.pack("<I", 4 + len(chunk)) + b"WAVE" + chunk)
    for language, pack, table in (("ja", packs[0], japanese), ("en", packs[1], banks["wo2-psp"])):
        for bank in range(8, 104):
            for k, record in enumerate(table[bank]):
                if record:
                    add((language, bank, k), *shout_file("wo2-psp", pack[record[0]:record[0] + record[1]], record[2]))
    for moz in officers:
        for k, (disc, bank, j) in enumerate(plan.get(moz, ())):
            if disc != "wo2-psp":
                add(("x360", moz, k), *shout_file(disc, clip(disc, bank, j), banks[disc][bank][j][2]))
    spectra = _spectra(jobs)
    get = lambda key: spectra[at[key]] if key in at else None
    import numpy as np

    bank_ids = list(range(8, 104))
    max_entries = max(entries.values())
    conj_by_slot = {}
    for language in ("ja", "en"):
        slots = []
        for k in range(max_entries):
            present = [(idx, spec) for idx, bank in enumerate(bank_ids) if (spec := get((language, bank, k))) is not None]
            if present:
                idxs, specs = zip(*present, strict=True)
                slots.append((np.array(idxs, dtype=np.intp), np.conj(np.stack(specs))))
            else:
                slots.append(None)
        conj_by_slot[language] = slots

    def best(key, language: str) -> tuple[int | None, int]:
        counts = np.zeros(len(bank_ids), dtype=np.int32)
        slots = conj_by_slot[language]
        for k in range(entries[key[1]]):
            a = get((*key, k))
            slot = slots[k]
            if a is None or slot is None:
                continue
            idxs, conj = slot
            hits = np.max(np.abs(np.fft.irfft(a * conj, SPAN, axis=-1)), axis=-1) > 0.5
            counts[idxs] += hits
        top = int(np.argmax(counts))
        count = int(counts[top])
        return (bank_ids[top] if count else None), count

    def check_officer(moz: int):
        ja_bad = en_bad = None
        bank, count = best(("moz", moz), "ja")
        if bank != moz - 1 or count * 2 < entries[moz]:
            ja_bad = (bank, count)
        if any(disc != "wo2-psp" for disc, _, _ in plan.get(moz, ())):
            bank, count = best(("x360", moz), "en")
            if count >= 3 and bank != moz - 1:
                en_bad = (bank, count)
        return moz, ja_bad, en_bad

    numbered, english = {}, {}
    with ThreadPoolExecutor(os.process_cpu_count()) as pool:
        for moz, ja_bad, en_bad in pool.map(check_officer, officers):
            if ja_bad is not None:
                numbered[moz] = ja_bad
            if en_bad is not None:
                english[moz] = en_bad

    assert (shared, same, disagree, numbered, english) == ({}, [], [], {}, {})


def _se_header(entries: list[bytes]) -> bytes:
    offsets = [8 + 4 * len(entries) + 40 * k for k in range(len(entries))]
    body = struct.pack(f"<HHI{len(entries)}I", 0x3200, len(entries), 0, *offsets) + b"".join(entries)
    return b"_HBW0000" + struct.pack("<I", 12 + len(body)) + body


def _x360_bank(records: list[tuple[int, int, tuple[int, int, int]]]) -> bytes:
    """An Xbox 360 HDX bank of (BDX offset in the bank, size, volume factors) records, as one 2048-byte chunk."""
    sample = b"SDsdSmpl" + struct.pack("<II", 0, len(records)) + b"".join(
        struct.pack("<18I", offset, *([0] * 6), *factors, *([0] * 3), 48_000, 0, 0, 0, size) for offset, size, factors in records)
    chunk = b"SDsdVers" + bytes(8) + b"SDsdHead" + bytes(40) + sample
    return chunk + bytes(2048 - len(chunk))


def test_english_shouts_are_pcm_at_their_donor_volume_and_keep_the_other_stock_fields(tmp_path, monkeypatch) -> None:
    """Bugs: PCM under the stock entry's IMA ADPCM format fields, which the game decodes as noise; sizes counted in
    ADPCM blocks, so every later clip starts in the wrong place; an English shout keeping the stock entry's volume
    (byte +34), set for the Japanese recording, which made Dodomeki's shouts 3 dB louder than on the Xbox 360; or a
    clip its donor never plays losing the stock volume. MOZ bank 9 (unit 0) takes WO1 X360's two entries, then WO2
    X360's entry 2; bank 103 (San Zang, whom neither Xbox 360 disc has) the WO2 PSP's one, which no tone plays."""
    from wozmod import ffmpeg
    from wozmod.formats.shouts import english_se_bank

    def stock_entry(k: int) -> bytes:
        return struct.pack("<IHHHH4xIII6shh2s", 0x01000000, 22_050, 0x8800, 512, 1017, 9, 0, 512, bytes((k,)) * 6, -100, 7, b"zz")

    headers = {9: _se_header([stock_entry(k) for k in range(3)]), 103: _se_header([stock_entry(3)])}
    se, spans = b"", []
    for b in range(122):
        spans += [(len(se), len(headers.get(b, b""))), (len(se) + len(headers.get(b, b"")), 0)]
        se += headers.get(b, b"")
    seidx = struct.pack(">II", 244, 0) + b"".join(struct.pack(">II", *span) for span in spans)

    clip = lambda name: name.ljust(8, b".")
    filler = _x360_bank([(0, 2, (100, 100, 100))])
    (tmp_path / "wo1.bdx").write_bytes(bytes(2 * 0x57) + clip(b"one-a") + clip(b"one-b"))
    wo1 = filler * 0x57 + _x360_bank([(0, 8, (100, 100, 63)), (8, 8, (100, 90, 63))])
    (tmp_path / "wo2.bdx").write_bytes(bytes(2 * 0x66) + clip(b"two-a") + clip(b"two-b") + clip(b"two-c"))
    wo2 = filler * 0x66 + _x360_bank([(0, 8, (100, 100, 63)), (8, 8, (100, 100, 63)), (16, 8, (100, 100, 100))])
    ppva = b"PPVA" + struct.pack("<I8xI12x", 0x20 + 16, 0) + struct.pack("<IIIi", 0, 16_000, 8, -1)
    chunks = b"PPHD" + bytes(28) + ppva
    psp_bank = struct.pack("<4I", 2, 16, 16 + len(chunks), 8) + chunks + clip(b"psp-a")
    table = [(0, 0)] * 102 + [(16 + 8 * 103, len(psp_bank))]
    psp = struct.pack("<4I", 0, 16 + 8 * 103 + len(psp_bank), 103, 0x800) + b"".join(struct.pack("<II", *t) for t in table) + psp_bank

    def decoded(jobs, count, workers=None, label="", span=(0.0, 1.0)):
        return [data[48:] if before == ["-f", "vag"] else data[data.rindex(b"data") + 8:] for before, data, _ in jobs]

    monkeypatch.setattr(ffmpeg, "each", decoded)
    bank = english_se_bank(seidx, se, wo1, tmp_path / "wo1.bdx", wo2, tmp_path / "wo2.bdx", psp)

    for moz, played in ((9, [(b"one-a", -401), (b"one-b", -493), (b"two-c", 0)]), (103, [(b"psp-a", -100)])):
        at, size, data_at, data_size = struct.unpack_from("<4I", bank, 4 + 16 * moz)
        header, data = bank[at:at + size], bank[data_at:data_at + data_size]
        assert data == b"_DBW0000" + struct.pack("<I", 12 + 8 * len(played)) + b"".join(clip(name) for name, _ in played)
        assert struct.unpack_from("<I", header, 16)[0] == 8 * len(played)
        for k, (entry_at, (_, volume)) in enumerate(zip(se_entries(header), played, strict=True)):
            entry, old = header[entry_at:entry_at + 40], stock_entry(k if moz == 9 else 3)
            assert (struct.unpack_from("<III", entry, 16), struct.unpack_from("<h", entry, 34)[0]) == ((4, 8 * k, 8), volume)
            assert entry[:16] + entry[28:34] + entry[36:] == old[:6] + struct.pack("<HHH", 0x4800, 2, 1) + old[12:16] + old[28:34] + old[36:]


def test_pool_growth_counts_the_banks_one_battle_can_hold_and_no_more() -> None:
    """Bugs: a bank outside the officers' is left out, or an officer's falls in the other channel, so the pool is too
    small and shouts go silent; every officer is counted at once, which takes 45 MB no battle uses; or a block's
    16-byte header and rounding are left out."""
    stock = [(bytes(16), bytes(16))] * 122
    first, second = range(9, 9 + 0x30), range(9 + 0x30, 9 + 0x60)
    grown = lambda banks: {bank: (bytes(16), bytes(32)) for bank in banks}
    cases = {
        "every officer": (grown([*first, *second]), (17 + 17 + 6) * 16),
        "the last 20 of the first channel": (grown(first[-20:]), (17 + 6) * 16),
        "the first 20 of the second channel": (grown(second[:20]), (17 + 6) * 16),
        "the banks around the officers'": (grown([8, 105]), 2 * 16),
        "one byte more": ({8: (bytes(16), bytes(17))}, 16),
        "a smaller bank": ({8: (bytes(16), bytes(1))}, 0),
    }
    wrong = {name: got for name, (english, want) in cases.items() if (got := pool_growth(stock, english)) != want}
    assert not wrong, wrong
    assert pool_growth([(b"", b"")] * 122, {8: (bytes(1), b"")}) == 32


def test_se_index_reads_header_and_data_as_pairs_without_swapping_offsets() -> None:
    body = b"head!clip"
    spans = [(0, 5), (5, 4)] + [(0, 0)] * 242
    index = struct.pack(">II", 244, 0) + b"".join(struct.pack(">II", *span) for span in spans)

    assert moz_se_banks(index, body) == [(b"head!", b"clip")] + [(b"", b"")] * 121


def _shout_fixture(wo2_entries: int = 16):
    """MOZ banks like the stock ones (9-104 officers, 105-121 generic units), and donor banks each laid out as its
    disc's: a bank's clips are (officer, entry) offsets, and the other-unit banks repeat the officers' (WO2 X360
    102-195 = 8-101, WO1 X360 87-165 = 8-86)."""
    stock = [(b"", b"")] * 9 + [(_se_header([bytes(40)] * (16 if b < 105 else 11)), b"") for b in range(9, 122)]
    clips = lambda officer, n: [(1000 * officer + k, 1, 48_000) for k in range(n)]
    wo2 = [[]] * 8 + [clips(u, wo2_entries if u == 5 else 16) for u in range(94)] * 2
    wo2 += [clips(u, 11) for u in range(94, 111)] + [[]] * 4
    wo1 = [[]] * 8 + [clips(50_000 + u, 13) for u in range(79)] * 2 + [clips(50_000 + u, 24) for u in range(79, 94)]
    psp = [[]] * 8 + [clips(90_000 + u, 16) for u in range(96)] + [[]] * 113
    return stock, {"wo1-x360": wo1, "wo2-x360": wo2, "wo2-psp": psp}


def test_se_banks_pair_by_officer_where_a_donor_repeats_its_officers_banks() -> None:
    """Bug: pairing MOZ bank n with WO2 X360 bank n - 1 puts San Zang's bank 103 on WO2 102, a repeat of Zhao Yun's
    bank 8, so switching to San Zang plays Zhao Yun's shouts. No two MOZ officers may play the same clips."""
    stock, donors = _shout_fixture()
    plan = se_plan(stock, donors)
    played = {}
    for moz, sources in plan.items():
        played.setdefault(tuple(donors[disc][bank][j] for disc, bank, j in sources), []).append(moz)

    assert [banks for banks in played.values() if len(banks) > 1] == []


def test_se_bank_whose_officer_bank_has_another_entry_count_stops_the_build() -> None:
    """Bug: a bank whose officer's donor bank has another entry count is skipped and silently stays Japanese (how
    Benkei escaped the wrong pairing), or is filled entry by entry from a bank laid out for other shouts."""
    stock, donors = _shout_fixture(wo2_entries=17)

    with pytest.raises(ShoutBankError, match="SE bank 14 has 16 entries"):
        se_plan(stock, donors)


def test_wo2_se_entries_use_record_words_and_accumulate_unaligned_bank_sizes() -> None:
    """Bugs: a shifted record word, a dropped volume factor (words 7 to 9 multiply, each in hundredths), or a bank
    offset that restarts at each bank."""
    banks = wo2_se_entries(_x360_bank([(0, 80, (100, 100, 63)), (80, 100, (100, 90, 63))]) + _x360_bank([(0, 70, (100, 100, 100))]))
    assert banks == [[(0, 80, 48_000, -401), (80, 100, 48_000, -493)], [(180, 70, 48_000, 0)]]


def test_psp_se_entries_give_each_clip_the_volume_of_the_tone_that_plays_it() -> None:
    """Bugs: the padding at the end of the tone chunk read as one more tone (which gave San Zang's unplayed clip 15 a
    volume), or a tone's clip counted from 0 instead of the PPVA chunk's first index."""
    first = 2
    tones = [(first, 0x1000), (first + 1, 3200)]
    pptn = b"".join(struct.pack("<i28xI60x", clip, volume) for clip, volume in tones) + struct.pack("<I", first + 2) + bytes(0x2C)
    pptn = b"PPTN" + struct.pack("<I24x", 0x20 + len(pptn)) + pptn
    records = [(0, 16_000, 32), (32, 16_000, 32), (64, 11_025, 32), (0xFFFFFFFF,) * 3]
    ppva = b"".join(struct.pack("<IIIi", *r, -1) for r in records)
    ppva = b"PPVA" + struct.pack("<I8xI12x", 0x20 + len(ppva), first) + ppva
    chunks = b"PPHD" + bytes(28) + pptn + ppva
    bank = struct.pack("<4I", 2, 16, 16 + len(chunks), 96) + chunks + bytes(96)
    pack = struct.pack("<4I", 0, 24 + len(bank), 1, 0x800) + struct.pack("<II", 24, len(bank)) + bank
    body = 24 + 16 + len(chunks)

    assert psp_se_entries(pack) == [[(body, 32, 16_000, 0), (body + 32, 32, 16_000, -214), (body + 64, 32, 11_025, None), None]]
