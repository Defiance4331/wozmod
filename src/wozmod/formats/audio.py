"""Voice clips: the KOVS records of Ogg Vorbis the game plays, the donors' dialogue banks, decoding and encoding
clips with ffmpeg, and the English voice bank (Voice.bin) with its gains."""

from __future__ import annotations

import hashlib
import mmap
import os
import struct
import zlib
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

from wozmod import ffmpeg, native, resources
from wozmod.formats.linkdata import ps2_extents
from wozmod.formats.voice_ids import MOZ_VOICE_IDS
from wozmod.progress import report

if TYPE_CHECKING:
    from wozmod.game_files import StockVoices


KOVS_HEADER_BYTES = 32
VOICE_RECORD_ALIGNMENT = 16
OGG_CAPTURE_PATTERN = b"OggS"


class VoiceBankError(ValueError):
    """Invalid voice-bank structure."""


@dataclass(frozen=True)
class OggStreamMetadata:
    """Ogg stream metadata."""

    page_count: int
    stream_serial: int
    channels: int
    sample_rate: int
    sample_count: int


def _read_exact(stream: BinaryIO, size: int, label: str) -> bytes:
    payload = stream.read(size)
    if len(payload) != size:
        raise VoiceBankError(f"{label} is truncated")
    return payload


def _aligned_size(logical_bytes: int) -> int:
    return (
        (logical_bytes + VOICE_RECORD_ALIGNMENT - 1)
        // VOICE_RECORD_ALIGNMENT
        * VOICE_RECORD_ALIGNMENT
    )


_BIT_REVERSED = bytes(int(f"{value:08b}"[::-1], 2) for value in range(256))


def _ogg_checksum(payload: bytes | bytearray) -> int:
    """Ogg's MSB-first CRC-32 (polynomial 0x04C11DB7, zero start), computed by zlib on bit-reversed bytes."""
    reflected = zlib.crc32(bytes(payload).translate(_BIT_REVERSED), 0xFFFFFFFF) ^ 0xFFFFFFFF
    return int(f"{reflected:032b}"[::-1], 2)


def _parse_ogg_stream(
    encoded_stream: bytes,
    *,
    ordinal: int,
    verify_checksums: bool,
) -> OggStreamMetadata:
    stream = _position_transform(encoded_stream)

    offset = 0
    page_count = 0
    stream_serial: int | None = None
    sample_count: int | None = None
    first_packet: bytes | None = None
    packet = bytearray()
    packet_continues = False
    saw_eos = False

    while offset < len(stream):
        if len(stream) - offset < 27 or stream[offset : offset + 4] != OGG_CAPTURE_PATTERN:
            raise VoiceBankError(
                f"record {ordinal} has an invalid Ogg page at stream byte {offset}"
            )
        if stream[offset + 4] != 0:
            raise VoiceBankError(f"record {ordinal} uses an unsupported Ogg version")
        header_type = stream[offset + 5]
        if header_type & ~0x07:
            raise VoiceBankError(f"record {ordinal} has invalid Ogg header flags")
        if page_count == 0:
            if not header_type & 0x02 or header_type & 0x01:
                raise VoiceBankError(f"record {ordinal} lacks a valid Ogg BOS page")
        elif header_type & 0x02:
            raise VoiceBankError(f"record {ordinal} has a second Ogg BOS page")
        if bool(header_type & 0x01) != packet_continues:
            raise VoiceBankError(
                f"record {ordinal} has inconsistent Ogg packet continuation"
            )

        granule, page_serial, sequence = struct.unpack_from("<QII", stream, offset + 6)
        if stream_serial is None:
            stream_serial = page_serial
        elif page_serial != stream_serial:
            raise VoiceBankError(f"record {ordinal} contains multiple Ogg streams")
        if sequence != page_count:
            raise VoiceBankError(f"record {ordinal} Ogg page sequence is not contiguous")

        segment_count = stream[offset + 26]
        table_end = offset + 27 + segment_count
        if table_end > len(stream):
            raise VoiceBankError(f"record {ordinal} Ogg segment table is truncated")
        lacing = stream[offset + 27 : table_end]
        body_bytes = sum(lacing)
        page_end = table_end + body_bytes
        if page_end > len(stream):
            raise VoiceBankError(f"record {ordinal} Ogg page body is truncated")
        if verify_checksums:
            page = bytearray(stream[offset:page_end])
            expected_checksum = struct.unpack_from("<I", page, 22)[0]
            page[22:26] = bytes(4)
            if _ogg_checksum(page) != expected_checksum:
                raise VoiceBankError(f"record {ordinal} Ogg page checksum is invalid")

        body_position = table_end
        for segment_bytes in lacing:
            segment_end = body_position + segment_bytes
            if first_packet is None:
                packet.extend(stream[body_position:segment_end])
            body_position = segment_end
            packet_continues = segment_bytes == 255
            if not packet_continues and first_packet is None:
                first_packet = bytes(packet)
                packet.clear()

        is_final_page = page_end == len(stream)
        if header_type & 0x04:
            if not is_final_page:
                raise VoiceBankError(f"record {ordinal} has an early Ogg EOS page")
            saw_eos = True
        if granule != 0xFFFFFFFFFFFFFFFF:
            sample_count = granule
        offset = page_end
        page_count += 1

    if page_count == 0 or stream_serial is None:
        raise VoiceBankError(f"record {ordinal} has an empty Ogg stream")
    if not saw_eos:
        raise VoiceBankError(f"record {ordinal} lacks a final Ogg EOS page")
    if packet_continues:
        raise VoiceBankError(f"record {ordinal} ends inside an Ogg packet")
    if first_packet is None or len(first_packet) < 30:
        raise VoiceBankError(f"record {ordinal} lacks a Vorbis identification packet")
    if first_packet[:7] != b"\x01vorbis":
        raise VoiceBankError(f"record {ordinal} first Ogg packet is not Vorbis identification")
    version = struct.unpack_from("<I", first_packet, 7)[0]
    channels = first_packet[11]
    sample_rate = struct.unpack_from("<I", first_packet, 12)[0]
    if version != 0 or channels == 0 or sample_rate == 0:
        raise VoiceBankError(f"record {ordinal} has invalid Vorbis identification")
    if sample_count is None:
        raise VoiceBankError(f"record {ordinal} has no timed Ogg page")

    return OggStreamMetadata(
        page_count=page_count,
        stream_serial=stream_serial,
        channels=channels,
        sample_rate=sample_rate,
        sample_count=sample_count,
    )


def parse_kovs_record(
    payload: bytes,
    *,
    ordinal: int = 0,
    verify_checksums: bool = True,
) -> tuple[int, int | None, OggStreamMetadata]:
    """Validate a KOVS record and return stream metadata."""

    if len(payload) < KOVS_HEADER_BYTES or payload[:4] != b"KOVS":
        raise VoiceBankError(f"record {ordinal} does not start with KOVS")
    stream_bytes, loop_start = struct.unpack_from("<Ii", payload, 4)
    if stream_bytes != len(payload) - KOVS_HEADER_BYTES:
        raise VoiceBankError(f"record {ordinal} KOVS stream length is inconsistent")
    if any(payload[12:KOVS_HEADER_BYTES]):
        raise VoiceBankError(f"record {ordinal} KOVS reserved bytes are non-zero")
    ogg = _parse_ogg_stream(
        payload[KOVS_HEADER_BYTES:],
        ordinal=ordinal,
        verify_checksums=verify_checksums,
    )
    return stream_bytes, loop_start if loop_start != 0 else None, ogg


def _vorbis_block_flags(setup: bytes) -> list[int]:
    """Each Vorbis mode's block flag (0 short, 1 long), read backwards from the end of the setup header.

    The mode list closes the header: a 6-bit count less one, then per mode a block flag, two 16-bit zeros and an
    8-bit mapping, then the framing bit. The codebooks before it are not parsed, so the scan keeps the longest run
    of modes whose count field agrees, as ffmpeg's vorbis_parser does.
    """
    bits, position = int.from_bytes(setup, "little"), len(setup) * 8 - 1
    while position >= 0 and not bits >> position & 1:
        position -= 1
    flags: list[int] = []
    found: list[int] | None = None
    while position >= 41 and len(flags) < 64:
        mode = bits >> (position - 41) & ((1 << 41) - 1)
        if mode >> 1 & 0xFFFFFFFF or mode >> 33 > 63:
            break
        flags.insert(0, mode & 1)
        position -= 41
        if position >= 6 and (bits >> (position - 6) & 63) + 1 == len(flags):
            found = list(flags)
    if not found:
        raise VoiceBankError("Vorbis setup header has no mode list")
    return found


def _vorbis_decoded_samples(payload: bytes) -> tuple[int, int]:
    """(samples a validated KOVS record's Vorbis packets decode to, samples in its last packet), from block sizes.

    A packet decodes to a quarter of its block plus a quarter of the one before it, and the first audio packet
    to none. The final granule position is what the game plays: at most the last packet's samples below this.
    """
    stream = kovs_ogg(payload)
    headers: list[bytes] = []  # the three header packets whole, then only each audio packet's first byte
    audio: list[int] = []
    packet, started, offset = bytearray(), False, 0
    while offset < len(stream):
        table_end = offset + 27 + stream[offset + 26]
        body = table_end
        for size in stream[offset + 27:table_end]:
            if len(headers) < 3:
                packet += stream[body:body + size]
            elif size and not started:
                audio.append(stream[body])
                started = True
            body += size
            if size < 255:
                if len(headers) < 3:
                    headers.append(bytes(packet))
                    packet.clear()
                started = False
        offset = body
    if not audio:
        return 0, 0
    blocks = (1 << (headers[0][28] & 15), 1 << (headers[0][28] >> 4))
    flags = _vorbis_block_flags(headers[2])
    mode_bits = (len(flags) - 1).bit_length()
    total, last, previous = 0, 0, None
    for head in audio:
        mode = head >> 1 & ((1 << mode_bits) - 1)
        if head & 1 or mode >= len(flags):
            raise VoiceBankError("Vorbis audio packet is malformed")
        current = blocks[flags[mode]]
        last = 0 if previous is None else (previous + current) // 4
        total, previous = total + last, current
    return total, last


SLOT_BYTES = 0x4EF84  # the game reads a voice clip whole into a buffer this long
WO2_VORBIS_QUALITY = 7

# The dialogue donors, in the order a voice id takes its clip from: the first whose clip for it is usable. The WO2 PSP's
# lower-quality takes fill only lines neither Xbox 360 disc has.
_DONORS = ("wo2-x360", "wo1-x360", "wo2-psp")

# A donor's dialogue voice bank: its clips' (byte offset, size) extents and its file.
Bank = tuple[list[tuple[int, int]], Path]


def dialogue_banks(*, wo1: Path | None = None, wo2: Path | None = None, psp: Path | None = None) -> dict[str, Bank]:
    """The dialogue voice bank of each donor given, by donor: wo1 and wo2 are Xbox 360 disc folders (linkdata_ans.idx
    indexes link_vodat.bdx), psp the WO2 PSP's sound/voice_na.bns."""
    banks = {}
    for donor, folder in (("wo2-x360", wo2), ("wo1-x360", wo1)):
        if folder is not None:
            banks[donor] = (_x360_voice_records((folder / "linkdata_ans.idx").read_bytes()), folder / "link_vodat.bdx")
    if psp is not None:
        banks["wo2-psp"] = (ps2_extents(psp), psp)
    return banks


def donor_clips(banks: Mapping[str, Bank], clips: Iterable[tuple[str, int]]) -> dict[tuple[str, int], bytes]:
    """Each (donor, record) clip, a RIFF WAVE (Xbox 360 XMA or PSP ATRAC3plus), as ffmpeg should decode it
    (_donor_clip)."""
    wanted = sorted(set(clips))
    found = {}
    for source in sorted({donor for donor, _ in wanted}):
        records, bank = banks[source]
        with bank.open("rb") as stream:
            found |= {clip: _donor_clip(source, stream, records[clip[1]]) for clip in wanted if clip[0] == source}
    return found


def _donor_clip(source: str, stream: BinaryIO, extent: tuple[int, int]) -> bytes:
    """The clip at extent (byte offset, size) of source's open bank: as the bank holds it, but a WO2 PSP stereo
    dialogue clip, whose header gives twice its rate, relabeled at its real rate (_psp_dialogue_riff)."""
    data = _read_at(stream, *extent)
    return _psp_dialogue_riff(data) if source == "wo2-psp" else data


def _x360_voice_records(index: bytes) -> list[tuple[int, int]]:
    """Read byte offsets and logical sizes from an X360 voice index."""
    count = struct.unpack_from(">I", index)[0]
    records = list(struct.iter_unpack(">5I", index[8:]))
    sector = 0
    for i, (clip, start, sectors, size, rate) in enumerate(records):
        if (clip, start, rate) != (i, sector, 48_000) or size > sectors * 2048:
            raise VoiceBankError(f"WO2 voice index record {i} is not a contiguous 48 kHz clip")
        sector += sectors
    if len(records) != count or len(index) != 8 + 20 * count:
        raise VoiceBankError("not a WO2 Xbox 360 voice index")
    return [(start * 2048, size) for _, start, _, size, _ in records]


def _position_transform(stream: bytes) -> bytes:
    """KOVS's transform of an Ogg stream, its own inverse: each of the first 256 bytes XORed with its position."""
    out = bytearray(stream)
    for position in range(min(256, len(out))):
        out[position] ^= position
    return bytes(out)


def _kovs_record(ogg: bytes) -> bytes:
    """Wrap an Ogg stream in a KOVS header and position transform."""
    stream = _position_transform(ogg)
    return b"KOVS" + struct.pack("<Ii", len(stream), 0) + bytes(20) + stream


def kovs_ogg(record: bytes) -> bytes:
    """The Ogg stream a KOVS record holds."""
    return _position_transform(record[KOVS_HEADER_BYTES:])


def decoded_clips(clips: Mapping, rate: int, jobs: int | None = None, label: str = "decoding voice clips",
                  span: tuple[float, float] = (0.0, 1.0), sample_format: str = "s16le") -> dict:
    """Each clip, a KOVS record or a donor's RIFF clip (donor_clips), as mono samples at rate in ffmpeg's
    sample_format (s16le: 16-bit little-endian; f32le: 32-bit float), by key; jobs caps the ffmpeg processes, label
    and span are what the progress view shows (ffmpeg.each). Each clip is looked up once, as its batch starts: a
    mapping that makes its values on demand (OnDemand) keeps the clips out of memory. A RIFF clip is decoded as its
    header describes it."""
    keys = list(clips)

    def jobs_of():
        for key in keys:
            data = clips[key]
            before, data = (["-f", "ogg"], kovs_ogg(data)) if data[:4] == b"KOVS" else (["-threads", "1", "-f", "wav"], data)
            yield before, data, ["-ac", "1", "-ar", str(rate), "-f", sample_format]

    return dict(zip(keys, ffmpeg.each(jobs_of(), len(keys), jobs, label, span), strict=True))


def donor_voice_choice(maps: Mapping[str, dict[int, int]], banks: Mapping[str, Bank]) -> dict[int, tuple[str, int]]:
    """Each stock voice id's (donor, record), maps giving each donor's record by stock voice id: the first donor in
    the dialogue order whose record for it is not a placeholder, which is a clip repeated more than twice in its bank.
    Only the donors banks holds take part."""
    from collections import Counter
    chosen: dict[int, tuple[str, int]] = {}
    for source in (donor for donor in _DONORS if donor in banks):
        records, bank = banks[source]
        with bank.open("rb") as stream:
            digests = [hashlib.sha256(_read_at(stream, *record)).digest() for record in records]
        copies = Counter(digests)
        for moz_id, clip in maps[source].items():
            if moz_id not in chosen and copies[digests[clip]] <= 2:
                chosen[moz_id] = (source, clip)
    return chosen


# KSDATAFORMAT_SUBTYPE_ATRAC3PLUS. Stereo dialogue in voice_na.bns (members from voice_ids.RECORD_BASE["wo2-psp"]
# on, 280-byte frames) is 22050 Hz audio in a header that says 44100: the same line on the Xbox 360 disc is twice as
# long and an octave lower, and rewriting this rate makes them match, apart from the Xbox clip's trailing padding.
# Mono clips earlier in the bank are the stock takes at the labeled 44100.
ATRAC3PLUS_GUID = bytes.fromhex("bfaa23e958cb7144a119fffa01e4ce62")


def _chunk_body(riff: bytes, tag: bytes = b"fmt ") -> tuple[int, int] | None:
    """A chunk's body offset and size, or None when riff is not a WAVE file with one whole."""
    if len(riff) < 12 or riff[:4] != b"RIFF" or riff[8:12] != b"WAVE":
        return None
    position = 12
    while position + 8 <= len(riff):
        size = struct.unpack_from("<I", riff, position + 4)[0]
        if riff[position:position + 4] == tag:
            return (position + 8, size) if position + 8 + size <= len(riff) else None
        position += 8 + size + (size & 1)
    return None


def _channels(riff: bytes) -> int | None:
    """The channel count a RIFF's fmt chunk declares, or None without one."""
    found = _chunk_body(riff)
    return struct.unpack_from("<H", riff, found[0] + 2)[0] if found and 4 <= found[1] and found[0] + 4 <= len(riff) else None


def _psp_dialogue_riff(riff: bytes) -> bytes:
    """The rate ffmpeg should resample this PSP clip from.

    A stereo ATRAC3plus clip labeled 44100 is 22050 Hz dialogue: each frame is 2048 samples of that slower
    waveform, and the header's byte rate was computed from the wrong rate. Mono clips are not that dialogue.
    """
    found = _chunk_body(riff)
    if found is None:
        return riff
    body, size = found
    if size < 40 or body + size > len(riff):
        return riff
    tag, channels, rate, _average, align = struct.unpack_from("<HHIIH", riff, body)
    if (tag, channels, rate, align) != (0xFFFE, 2, 44_100, 280) or riff[body + 24:body + 40] != ATRAC3PLUS_GUID:
        return riff
    out = bytearray(riff)
    struct.pack_into("<I", out, body + 4, 22_050)
    struct.pack_into("<I", out, body + 8, align * 22_050 // 2048)  # one ATRAC3plus frame is 2048 samples
    return bytes(out)


# ffmpeg's ATRAC3plus decoder puts out this many samples before the first one the encoder's fact chunk counts from,
# on top of the skip that chunk declares (2048 in every PSP clip). Measured: 28 PSP dialogue lines whose WO2 X360
# take is the same edit trail it by 2416.58-2416.88 samples at 22050 Hz (median 2416.77), and the PSP's MEV_201
# Japanese track trails stock movie200 by the same 2416-2418 samples at 44100 Hz, so the delay is in the decoder's
# samples, not in either reference.
ATRAC3PLUS_DECODER_DELAY = 369


def _atrac3plus_samples(riff: bytes) -> tuple[int, int | None] | None:
    """The (first, end) samples of ffmpeg's decode of an ATRAC3plus RIFF that hold the recording, end None when
    no fact chunk counts them; None for any other codec, whose decode is kept whole."""
    found = _chunk_body(riff)
    if found is None or found[1] < 40 or riff[found[0]:found[0] + 2] != b"\xfe\xff" \
            or riff[found[0] + 24:found[0] + 40] != ATRAC3PLUS_GUID:
        return None
    fact = _chunk_body(riff, b"fact")
    count, skip = struct.unpack_from("<II", riff, fact[0]) if fact and fact[1] >= 8 else (None, 0)
    first = skip + ATRAC3PLUS_DECODER_DELAY
    return first, None if count is None else first + count


def _donor_voice_clips(maps: Mapping[str, dict[int, int]], banks: Mapping[str, Bank],
                       jobs: int | None = None) -> tuple[dict[int, bytes], dict[int, str]]:
    """Convert the donor RIFF clips donor_voice_choice picks, with each clip's source. ffmpeg reads any RIFF codec
    the donors use (Xbox 360 XMA, PSP ATRAC3plus) and every clip leaves as 48 kHz mono Vorbis."""
    chosen = donor_voice_choice(maps, banks)
    sources = {moz_id: source for source in _DONORS for moz_id, (picked, _) in chosen.items() if picked == source}
    # The Ogg granule positions, which the game reads as the clip's length, come from the frame timestamps.
    # ffmpeg's RIFF reader packs two ATRAC3plus frames per packet but stamps one frame's duration, so the PSP
    # timestamps repeat and advance at half speed: asetpts numbers them by the decoded samples instead, rounded
    # because it truncates the quotient and N/SR/TB can land a hair under the whole number (one sample short).
    # A stereo clip (PSP dialogue: the same signal in both channels) becomes mono as the mean of its channels.
    # -ac 1 is not that: into the encoder's float samples it mixes each channel at 0.707, 3 dB over either one.
    # An ATRAC3plus clip first loses the decoder's start padding and the encoder's tail (_atrac3plus_samples), so
    # a PSP line starts with its subtitle as an XMA one does, and asetpts numbers what is left from zero.
    def filters(riff: bytes) -> str:
        mono = ",pan=mono|c0=0.5*c0+0.5*c1" if _channels(riff) == 2 else ""
        span = _atrac3plus_samples(riff)
        trim = "" if span is None else f"atrim=start_sample={span[0]}" + (
            "" if span[1] is None else f":end_sample={span[1]}") + ","
        return trim + "asetpts=round(N/SR/TB)" + mono

    with ExitStack() as files:  # each clip is read from its bank only when its batch starts
        streams = {source: (files.enter_context(bank.open("rb")), records) for source, (records, bank) in banks.items()}

        def read_riff(moz_id: int) -> bytes:
            stream, records = streams[sources[moz_id]]
            return _donor_clip(sources[moz_id], stream, records[chosen[moz_id][1]])

        encoder = resources.voice_encoder()
        if encoder and hasattr(native.module, "transcode_voice_clips"):
            return _native_donor_clips(encoder, list(sources), read_riff, jobs), sources

        def job(moz_id: int) -> tuple[list[str], bytes, str]:
            riff = read_riff(moz_id)
            return ["-threads", "1", "-f", "wav"], riff, filters(riff)

        return vorbis_records(OnDemand(list(sources), job), jobs, "converting voice clips", (0.1, 0.8)), sources


def _native_donor_clips(encoder: str, moz_ids: list[int], read_riff: Callable[[int], bytes],
                        jobs: int | None = None, label: str = "converting voice clips",
                        span: tuple[float, float] = (0.1, 0.8)) -> dict[int, bytes]:
    """Encode donor RIFF clips in-process via native.module.transcode_voice_clips (libwozmod_voice), in memory-bounded
    chunks with progress reporting and SLOT_BYTES quality retry."""
    workers = jobs or os.process_cpu_count() or 1
    chunk_size = max(workers * 4, 64)

    def encode(ids: list[int], quality: int, part_span: tuple[float, float]) -> dict[int, bytes]:
        out: dict[int, bytes] = {}
        total = len(ids)
        for start in range(0, total, chunk_size):
            batch_ids = ids[start:start + chunk_size]
            batch = []
            for moz_id in batch_ids:
                riff = read_riff(moz_id)
                trim = _atrac3plus_samples(riff)
                trim_start = -1 if trim is None else trim[0]
                trim_end = -1 if trim is None or trim[1] is None else trim[1]
                batch.append((riff, trim_start, trim_end))
            records = native.module.transcode_voice_clips(encoder, batch, quality / 10.0, workers)
            out.update(zip(batch_ids, records, strict=True))
            done = start + len(batch_ids)
            report("voices", label, part_span[0] + (part_span[1] - part_span[0]) * done / total, (done, total))
        return out

    clips = encode(moz_ids, WO2_VORBIS_QUALITY, span)
    for quality in range(WO2_VORBIS_QUALITY - 1, -1, -1):
        if not (long := [i for i, clip in clips.items() if len(clip) > SLOT_BYTES]):
            break
        clips |= encode(long, quality, (span[1], span[1]))
    return clips


class OnDemand(Mapping):
    """A mapping of keys to values make(key) builds afresh at each lookup and nothing keeps: inputs too large to
    hold all at once (a step's donor clips), made one at a time as their work starts."""

    def __init__(self, keys: list, make: Callable) -> None:
        self._keys, self._make = dict.fromkeys(keys), make

    def __getitem__(self, key):
        if key not in self._keys:
            raise KeyError(key)
        return self._make(key)

    def __iter__(self) -> Iterator:
        return iter(self._keys)

    def __len__(self) -> int:
        return len(self._keys)


def vorbis_records(sources: Mapping[int, tuple[list[str], bytes, str]], jobs: int | None = None,
                   label: str = "converting voice clips", span: tuple[float, float] = (0.0, 1.0)) -> dict[int, bytes]:
    """Each source, (ffmpeg input options, input bytes, audio filters), as the KOVS record of the 48 kHz mono Vorbis
    clip the voice bank takes, by voice id; jobs caps the ffmpeg processes, label and span are what the progress
    view shows (ffmpeg.each). Each source is looked up once per encode, as its batch starts: a mapping that makes
    its values on demand keeps the inputs out of memory."""
    def encode(moz_ids: list[int], quality: int, span: tuple[float, float]) -> dict[int, bytes]:
        def vorbis(audio_filters: str) -> list[str]:
            return ["-af", audio_filters, "-ar", "48000", "-c:a", "libvorbis", "-threads", "1", "-q:a", str(quality),
                    "-fflags", "+bitexact", "-flags:a", "+bitexact", "-f", "ogg"]

        def jobs_of():
            for i in moz_ids:
                before, data, audio_filters = sources[i]
                yield before, data, vorbis(audio_filters)

        oggs = ffmpeg.each(jobs_of(), len(moz_ids), jobs, label, span)
        return dict(zip(moz_ids, map(_kovs_record, oggs), strict=True))  # each Ogg stream let go of once wrapped

    clips = encode(list(sources), WO2_VORBIS_QUALITY, span)
    # The game reads a clip whole into a SLOT_BYTES buffer: a clip that does not fit is encoded again, one step lower.
    for quality in range(WO2_VORBIS_QUALITY - 1, -1, -1):
        if not (long := [i for i, clip in clips.items() if len(clip) > SLOT_BYTES]):
            break
        clips |= encode(long, quality, (span[1], span[1]))  # progress stays put
    return clips


def english_voice_clips(maps: Mapping[str, dict[int, int]], banks: Mapping[str, Bank], stock: StockVoices,
                        jobs: int | None = None, *, stock_ids: dict[int, int] | None = None,
                        ) -> tuple[dict[int, bytes], dict[int, str], set[int]]:
    """Each stock voice id's English clip as a KOVS record of 48 kHz mono Vorbis, from the donor donor_voice_choice
    picks (maps and banks as it takes them), with each clip's donor and the ids whose WO2 PSP clip is recorded in
    stereo, the ones PSP_DIALOGUE_GAIN_MB raises; jobs is the ffmpeg process count. A WO1 clip as long as the stock
    clip is the stock take, not an English one, and is left out (stock: the game's own clips); stock_ids names the
    stock id whose take a voice slot stands in for."""
    stock_ids = stock_ids or {}
    clips, sources = _donor_voice_clips(maps, banks, jobs)
    stereo: set[int] = set()
    if "wo2-psp" in banks:
        extents, bank = banks["wo2-psp"]
        with bank.open("rb") as stream:  # a PSP id's clip is its mapped record (donor_voice_choice)
            stereo = {i for i, source in sources.items()
                      if source == "wo2-psp" and _channels(_read_at(stream, *extents[maps["wo2-psp"][i]])) == 2}
    samples = lambda record: parse_kovs_record(record, verify_checksums=False)[2].sample_count  # noqa: E731
    wo1 = [moz_id for moz_id, source in sources.items() if source == "wo1-x360"]
    takes = stock.clips(stock_ids.get(moz_id, moz_id) for moz_id in wo1)
    stock_takes = {moz_id for moz_id in wo1 if samples(clips[moz_id]) == samples(takes[stock_ids.get(moz_id, moz_id)])}
    return ({i: clip for i, clip in clips.items() if i not in stock_takes},
            {i: source for i, source in sources.items() if i not in stock_takes}, stereo)


def _read_at(stream: BinaryIO, offset: int, size: int) -> bytes:
    stream.seek(offset)
    return _read_exact(stream, size, "donor voice record")


def english_voice_bank(clips: dict[int, bytes], out: BinaryIO) -> None:
    """Write an indexed bank of validated mono 48 kHz clips to out: every stock voice id, then any voice slot past
    them (wozmod.voices.maps.voice_slots). Every clip is checked before anything is written, and the clips are written
    as they are, so the bank (about 1 GB) never sits in memory beside them."""
    ids = _bank_ids(clips)
    table = bytearray(_aligned_size(4 + 8 * ids))
    struct.pack_into("<I", table, 0, ids)
    at = len(table)
    for moz_id, data in sorted(clips.items()):
        ogg = parse_kovs_record(data, ordinal=moz_id)[2]
        if (ogg.sample_rate, ogg.channels) != (48_000, 1) or len(data) > SLOT_BYTES:
            raise VoiceBankError(f"voice id {moz_id} is not a 48 kHz mono clip under {SLOT_BYTES} bytes")
        decoded, last = _vorbis_decoded_samples(data)
        if not 0 <= decoded - ogg.sample_count <= last:  # the game stops a clip at its declared length
            raise VoiceBankError(f"voice id {moz_id} declares {ogg.sample_count} samples but holds {decoded}")
        struct.pack_into("<II", table, 4 + 8 * moz_id, at, len(data))
        at += _aligned_size(len(data))
    out.write(table)
    for _, data in sorted(clips.items()):
        out.write(data)
        out.write(bytes(_aligned_size(len(data)) - len(data)))


def _bank_ids(clips: Iterable[int]) -> int:
    """How many voice ids a bank of these clips indexes: every stock id, then any slot past them."""
    return max(MOZ_VOICE_IDS, max(clips, default=0) + 1)


# The WO2 PSP's English recorded in stereo plays this much louder, in mB (text ledger rows 53 and 54), on top of the
# raise of all dialogue: the runtime applies it on the dialogue stream (runtime/sound_headroom.h), not in the clip,
# where 784 of the 876 PSP clips would pass full scale. Basis (work/handbacks/psp-dialogue-gain.md): one channel of
# the PSP's stereo dialogue measures -15.2 LUFS pooled, against -12.5 for the Xbox 360 English and -12.6 for the stock
# Japanese of the same ids; the donors' own playback gains and music masters give +2.6 dB (sigma 1.1). The PSP's mono
# clips (the Z Dream briefings 580-591, and 94-95) were mastered at the others' level and play without it: with it
# the briefings played 3.8 dB over their stock takes, against 1.1 for the Xbox 360 briefings.
PSP_DIALOGUE_GAIN_MB = 270


def voice_gains(clips: Iterable[int], raised: Collection[int]) -> bytes:
    """voice/Gains.bin for a bank of these clip ids: u32 id count, as the bank indexes, then each id's clip gain in
    mB, s16: PSP_DIALOGUE_GAIN_MB for an id in raised, 0 for any other."""
    gains = [0] * _bank_ids(clips)
    for voice in raised:
        gains[voice] = PSP_DIALOGUE_GAIN_MB
    return struct.pack(f"<I{len(gains)}h", len(gains), *gains)


class BankClips(Mapping[int, bytes]):
    """The clips of a voice bank file english_voice_bank wrote, by voice id in ascending order, each read from the
    file when asked for: what later steps read of the bank without holding its 1 GB. Use it as a context manager;
    the file stays mapped (read-only) until it closes."""

    def __init__(self, path: Path) -> None:
        with open(path, "rb") as stream:
            self._map = mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ)
        count = struct.unpack_from("<I", self._map)[0]
        self._spans = {voice: span for voice in range(count)
                       if (span := struct.unpack_from("<II", self._map, 4 + 8 * voice))[1]}

    def __getitem__(self, voice: int) -> bytes:
        at, size = self._spans[voice]
        return self._map[at:at + size]

    def __iter__(self) -> Iterator[int]:
        return iter(self._spans)

    def __len__(self) -> int:
        return len(self._spans)

    def __enter__(self) -> BankClips:
        return self

    def __exit__(self, *_) -> None:
        self._map.close()
