"""The attack-shout sound banks (SE.bin): MOZ's banks with each officer's shouts taken from the donors."""

from __future__ import annotations

import math
import struct
from pathlib import Path
from typing import NamedTuple

from wozmod import ffmpeg


class ShoutBankError(ValueError):
    """Invalid sound-bank structure."""


OFFICER_BANKS = range(9, 9 + 0x60)
CHANNEL_BANKS, TEAM_OFFICERS = 17, 6
POOL_BLOCK_HEADER = 16
SE_BANKS = 122


# Per game, (what it adds to a unit's type to get its shout bank, the last type): MOZ 0x5132D5, WO1 X360 0x821875C4,
# WO2 X360 0x8219E114, WO2 PSP EBOOT 0x1BFBF8.
SE_TYPE_BANKS = {"moz": (9, 0x70), "wo1-x360": (0x57, 0x5D), "wo2-x360": (0x66, 0x6E), "wo2-psp": (8, 95)}
SE_TYPE_GAPS = {"wo1-x360": ((79, 17), (105, 2)), "wo2-x360": ((94, 2),), "wo2-psp": ()}
SE_DONORS = ("wo1-x360", "wo2-x360", "wo2-psp")


def se_donor_bank(moz_bank: int, donor: str) -> int | None:
    """The donor's bank for the unit type of MOZ bank moz_bank, or None when the donor lacks that type.
    SE_TYPE_GAPS holds the MOZ types a donor lacks, as (first type, count): its own numbers close up over them."""
    unit = moz_bank - SE_TYPE_BANKS["moz"][0]
    if not 0 <= unit <= SE_TYPE_BANKS["moz"][1]:
        return None
    theirs = unit
    for first, count in SE_TYPE_GAPS[donor]:
        if first <= unit < first + count:
            return None
        theirs -= count if unit >= first + count else 0
    base, last = SE_TYPE_BANKS[donor]
    return base + theirs if theirs <= last else None


_SE_GENERIC = (0, 0, 2, 2, 4, 4, 2, 7, 7, 9, 10)
LATER_DONOR = None
WO1_ENTRIES_BY_MOZ_BANK = {
    105: (1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10),
    119: _SE_GENERIC, 120: _SE_GENERIC,
    **{moz: _SE_GENERIC + (LATER_DONOR,) * 9 + (20, 21, 22, 23) for moz in (116, 118, 121)},
    117: _SE_GENERIC + (LATER_DONOR,) * 9 + (20, 20, 22, 23),
}


def moz_se_banks(seidx: bytes, se: bytes) -> list[tuple[bytes, bytes]]:
    """Read sound-bank header and data pairs from a big-endian index."""
    count = struct.unpack_from(">I", seidx)[0]
    if count != 2 * SE_BANKS or len(seidx) < 8 + 8 * count:
        raise ShoutBankError("not the MOZ seidx.bin")
    spans = [se[offset:offset + size] for offset, size in struct.iter_unpack(">II", seidx[8:8 + 8 * count])]
    return list(zip(spans[::2], spans[1::2], strict=True))


def se_entries(header: bytes) -> list[int]:
    """Read sound-bank entry offsets relative to byte 12."""
    count = struct.unpack_from("<H", header, 14)[0]
    return [12 + o for o in struct.unpack_from(f"<{count}I", header, 20)]


class DonorShout(NamedTuple):
    """A donor's attack-shout clip: where it sits in its file, its sample rate, and the volume its own game plays it
    at, in MOZ's unit for a shout entry's volume (se_volume); None for a clip its own game never plays, which so has
    no volume to carry over."""
    offset: int
    size: int
    rate: int
    volume: int | None


def se_volume(gain: float) -> int:
    """MOZ's volume for a shout played at linear amplitude gain (at most 1): hundredths of a dB, the signed 16-bit
    value at entry byte +34 that the voice start adds to its channel and pool terms (0x67AC70 loads it, 0x679FD0
    sets it with DirectSound SetVolume, whose floor of -10000 is silence)."""
    return round(2000 * math.log10(gain)) if gain > 0 else -10000


def wo2_se_entries(hdx: bytes) -> list[list[DonorShout]]:
    """Read X360 sound-bank BDX offsets, sizes, rates and volumes. The donor's voice start plays a clip at its class
    volume times Smpl words 7, 8 and 9, each in hundredths (WO2 0x82307D98-0x82307DA4, WO1 0x822B9A18-0x822B9A3C,
    with 1e-6 at 0x820F68F8); it first copies its program's volume over word 9 (0x82307540), and the two are equal
    in every region of both discs."""
    banks, base = [], 0
    for start in range(0, len(hdx), 2048):
        if hdx[start:start + 8] != b"SDsdVers":
            continue
        smpl = hdx.index(b"SDsdSmpl", start)
        count = struct.unpack_from("<I", hdx, smpl + 12)[0]
        words = [struct.unpack_from("<18I", hdx, smpl + 16 + 0x48 * k) for k in range(count)]
        banks.append([DonorShout(base + w[0], w[17], w[13], se_volume(w[7] * w[8] * w[9] / 1e6)) for w in words])
        base += max(w[0] + w[17] for w in words)
    return banks


def _psp_tone_volumes(bank: bytes, ppva: int) -> dict[int, int]:
    """The volume of each PPVA record a tone plays, by its place in the PPVA chunk. A tone record (0x60 bytes from
    PPTN byte 0x20) names its record by u32 0, counted from the PPVA chunk's u32 at 0x10 (a noise tone's -1 names
    none), and its u32 at 0x20 is the volume the voice start hands sceSasSetVolume, 0x1000 at full (EBOOT 0x1C43D4,
    0x1B7CD0, 0x1BA34C). No two tones of the stock packs play one record."""
    pptn = bank.find(b"PPTN")
    if pptn < 0:
        return {}
    first = struct.unpack_from("<I", bank, ppva + 0x10)[0]
    count = (struct.unpack_from("<I", bank, pptn + 4)[0] - 0x20) // 0x60
    tones = (struct.unpack_from("<i28xI", bank, pptn + 0x20 + 0x60 * t) for t in range(count))
    return {clip - first: se_volume(volume / 0x1000) for clip, volume in tones}


def psp_se_entries(pack: bytes) -> list[list[DonorShout | None]]:
    """Read the WO2 PSP sound pack (LINKDATA.ENS member 0 or 1): u32 0, size, bank count, 0x800, then each bank's
    (offset, size). A bank is u32 2, its PPHD offset, its VAG body offset and size, then PPHD, PPPG, PPTN and
    PPVA chunks; each PPVA record from byte 0x20 is (VAG offset in the body, rate, size, -1), all ones for an empty
    slot. Returns each bank's VAGs with the volume of the tone that plays each (_psp_tone_volumes), None for an empty
    slot; the size leaves out a closing 16-byte block of flag 7, which ends the sound rather than holding samples."""
    zero, size, count, _ = struct.unpack_from("<4I", pack)
    if zero or size != len(pack) or len(pack) < 16 + 8 * count:
        raise ShoutBankError("not a WO2 PSP sound pack")
    banks = []
    for at, length in struct.iter_unpack("<II", pack[16:16 + 8 * count]):
        bank = pack[at:at + length]
        ppva = bank.find(b"PPVA")
        records = []
        if len(bank) >= 16 and ppva >= 0:
            body = struct.unpack_from("<I", bank, 8)[0]
            volumes = _psp_tone_volumes(bank, ppva)
            for r in range(ppva + 0x20, ppva + struct.unpack_from("<I", bank, ppva + 4)[0], 16):
                offset, rate, clip, _ = struct.unpack_from("<IIIi", bank, r)
                if not (offset or rate or clip):
                    break
                if offset == rate == clip == 0xFFFFFFFF:
                    records.append(None)
                    continue
                if body + offset + clip > len(bank):
                    raise ShoutBankError("a WO2 PSP sound bank's clip runs past the bank")
                if clip >= 16 and bank[body + offset + clip - 15] == 7:
                    clip -= 16
                records.append(DonorShout(at + body + offset, clip, rate, volumes.get(len(records))))
        banks.append(records)
    return banks


def shout_file(donor: str, clip: bytes, rate: int) -> tuple[str, bytes]:
    """A donor's shout clip (DonorShout's bytes, at its rate) as a file ffmpeg reads: (its ffmpeg format, its bytes).
    A WO2 PSP clip is PSP ADPCM, given a VAGp header (big-endian: version 0x20, data size, rate, a blank name); an
    Xbox 360 one is mono XMA2 packets, given a RIFF container."""
    if donor == "wo2-psp":
        return "vag", b"VAGp" + struct.pack(">III", 0x20, 0, len(clip)) + struct.pack(">I", rate) + bytes(28) + clip
    fmt = struct.pack("<HHIIHHH", 0x166, 1, rate, rate * 2, 2048, 16, 34)
    fmt += struct.pack("<HIIIIIIIBBH", 1, 0, 0, len(clip), 0, 0, 0, 0, 0, 4, 1)
    body = b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(clip)) + clip
    return "wav", b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WAVE" + body


def _pcm16(clips: list[tuple[str, bytes, int, int]], jobs: int | None) -> list[bytes]:
    """Decode (donor, clip, donor rate, rate) donor clips once, X360 XMA2 or PSP ADPCM, to 16-bit mono PCM at the
    entry's rate."""
    def jobs_of():
        for donor, clip, donor_rate, rate in clips:
            form, data = shout_file(donor, clip, donor_rate)
            yield ["-f", form], data, ["-ac", "1", "-ar", str(rate), "-f", "s16le"]

    return list(ffmpeg.each(jobs_of(), len(clips), jobs, "converting sound effects", (0.85, 1.0)))


# (format, block bytes, samples per block). The game copies a clip whose format lacks bit 15 as PCM (0x67A420) and
# takes 0x4000 as 16 bits a sample (0x67AE70).
SE_FORMAT_PCM = (0x4800, 2, 1)


def _se_bank(header: bytes, clips: list[tuple[bytes, int | None]]) -> tuple[bytes, bytes]:
    """Replace sound-bank formats, sample counts, offsets, volumes and data with (16-bit PCM, se_volume) clips, one
    per entry. The stock volume was set for the stock recording, so each clip takes the one its donor plays it at; a
    clip its donor never plays (volume None) keeps the stock entry's."""
    out, data = bytearray(header), bytearray()
    for at, (pcm, volume) in zip(se_entries(header), clips, strict=True):
        struct.pack_into("<HHH", out, at + 6, *SE_FORMAT_PCM)
        struct.pack_into("<III", out, at + 16, len(pcm) // 2, len(data), len(pcm))
        if volume is not None:
            struct.pack_into("<h", out, at + 34, volume)
        data += pcm
    struct.pack_into("<I", out, 16, len(data))
    return bytes(out), b"_DBW0000" + struct.pack("<I", 12 + len(data)) + bytes(data)


def se_plan(stock: list[tuple[bytes, bytes]], donors: dict[str, list[list[DonorShout | None]]]
            ) -> dict[int, list[tuple[str, int, int]]]:
    """The donor (disc, bank, entry) of each entry of every MOZ bank whose unit type a donor has (se_donor_bank),
    in SE_DONORS order: WO1 X360's entry as WO1_ENTRIES_BY_MOZ_BANK pairs it, else entry k of the first later donor with
    the type, whose bank must have as many entries as MOZ's. Banks of types no donor has stay out, and stock."""
    plan = {}
    for moz, (header, _) in enumerate(stock):
        entries = len(se_entries(header)) if len(header) >= 20 else 0
        banks = {disc: bank for disc in SE_DONORS if (bank := se_donor_bank(moz, disc)) is not None}
        if not entries or not banks:
            continue
        wo1_bank = banks.pop("wo1-x360", None)
        wo1_entries = () if wo1_bank is None else WO1_ENTRIES_BY_MOZ_BANK.get(
            moz, tuple(range(len(donors["wo1-x360"][wo1_bank]))))
        later = next(iter(banks.items()), None)
        if later and (len(donors[later[0]][later[1]]) != entries or None in donors[later[0]][later[1]]):
            raise ShoutBankError(f"SE bank {moz} has {entries} entries and its officer's {later[0]} bank "
                                 f"{later[1]} has {len(donors[later[0]][later[1]])}")
        plan[moz] = []
        for k in range(entries):
            entry = wo1_entries[k] if k < len(wo1_entries) else LATER_DONOR
            if entry is LATER_DONOR and later is None:
                raise ShoutBankError(f"SE bank {moz} entry {k} has no donor entry")
            plan[moz].append((*later, k) if entry is LATER_DONOR else ("wo1-x360", wo1_bank, entry))
    return plan


def english_se_bank(seidx: bytes, se: bytes, wo1_hdx: bytes, wo1_bdx: Path, wo2_hdx: bytes,
                    wo2_bdx: Path, psp_pack: bytes, jobs: int | None = None) -> bytes:
    """Assemble sound banks from paired donor entries; psp_pack is WO2 PSP LINKDATA.ENS member 1 and jobs the
    ffmpeg process count (default: CPU count)."""
    stock = moz_se_banks(seidx, se)
    donors = {"wo1-x360": wo2_se_entries(wo1_hdx), "wo2-x360": wo2_se_entries(wo2_hdx), "wo2-psp": psp_se_entries(psp_pack)}
    files = {"wo1-x360": wo1_bdx, "wo2-x360": wo2_bdx}
    for disc, bdx in files.items():
        if max(clip.offset + clip.size for bank in donors[disc] for clip in bank) > bdx.stat().st_size:
            raise ShoutBankError(f"{bdx.name} is shorter than its HDX describes")
    work, volumes = {}, {}
    with files["wo1-x360"].open("rb") as one, files["wo2-x360"].open("rb") as two:
        read = {"wo1-x360": lambda o, n: _read(one, o, n), "wo2-x360": lambda o, n: _read(two, o, n),
                "wo2-psp": lambda o, n: psp_pack[o:o + n]}
        for moz, sources in se_plan(stock, donors).items():
            header = stock[moz][0]
            work[moz], volumes[moz] = [], []
            for at, (disc, bank, j) in zip(se_entries(header), sources, strict=True):
                clip = donors[disc][bank][j]
                work[moz].append((disc, read[disc](clip.offset, clip.size), clip.rate,
                                  struct.unpack_from("<H", header, at + 4)[0]))
                volumes[moz].append(clip.volume)
    converted = iter(_pcm16([job for entries in work.values() for job in entries], jobs))
    banks = {moz: _se_bank(stock[moz][0], [(next(converted), volume) for volume in volumes[moz]]) for moz in work}
    table = bytearray(_aligned(4 + 16 * SE_BANKS))
    struct.pack_into("<I", table, 0, SE_BANKS)
    struct.pack_into("<I", table, 4 + 16 * SE_BANKS, pool_growth(stock, banks))
    parts, at = [table], len(table)
    for moz, (header, data) in sorted(banks.items()):
        struct.pack_into("<4I", table, 4 + 16 * moz, at, len(header), at + _aligned(len(header)), len(data))
        parts += [header, bytes(_aligned(len(header)) - len(header)), data, bytes(_aligned(len(data)) - len(data))]
        at += _aligned(len(header)) + _aligned(len(data))
    return b"".join(parts)


def _read(stream, offset: int, size: int) -> bytes:
    """The caller has checked that the stream holds offset + size bytes."""
    stream.seek(offset)
    return stream.read(size)


def pool_growth(stock: list[tuple[bytes, bytes]], english: dict[int, tuple[bytes, bytes]]) -> int:
    """How many bytes more than stock's the game's sound pool needs for the English banks of any one battle; SE.bin
    holds it after its table. A bank the pool has no room for stays silent (0x66DCC0 returns 0).

    An officer's bank is his type plus 9 (0x513363). 0x512900 gives the types below 0x30 one channel and the rest
    another. A channel has 15 slots of its own (0x5E1E50) and one the rest share, whose next bank loads before the old
    one goes (0x5D61B0): 17 banks at once. 0x513D20 loads three officers for each of two players besides. Every other
    bank stays loaded."""
    def blocks(bank: tuple[bytes, bytes]) -> int:
        return sum(_aligned(len(part) + POOL_BLOCK_HEADER) for part in bank if part)

    growth = {bank: max(0, blocks(parts) - blocks(stock[bank])) for bank, parts in english.items()}

    def largest(banks: range, count: int) -> int:
        return sum(sorted((growth.get(bank, 0) for bank in banks), reverse=True)[:count])

    resident = sum(size for bank, size in growth.items() if bank not in OFFICER_BANKS)
    return (resident + largest(OFFICER_BANKS[:0x30], CHANNEL_BANKS) + largest(OFFICER_BANKS[0x30:], CHANNEL_BANKS)
            + largest(OFFICER_BANKS, TEAM_OFFICERS))


def _aligned(size: int) -> int:
    """Each part of SE.bin starts on a 16-byte boundary."""
    return -(-size // 16) * 16
