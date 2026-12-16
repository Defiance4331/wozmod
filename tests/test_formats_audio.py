from __future__ import annotations

import dataclasses
import io
import os
import shutil
import struct
from pathlib import Path

import pytest

from wozmod.game_files import StockVoices
from wozmod import ffmpeg
from wozmod.formats import audio
from wozmod.formats.audio import (
    ATRAC3PLUS_DECODER_DELAY,
    BankClips,
    VoiceBankError,
    dialogue_banks,
    english_voice_bank,
    english_voice_clips,
    parse_kovs_record,
    voice_gains,
)
from wozmod.formats.voice_ids import MOZ_VOICE_IDS
from synthetic import kovs, ogg_crc


def voice_bank(clips: dict[int, bytes]) -> bytes:
    """The Voice.bin english_voice_bank writes for clips."""
    out = io.BytesIO()
    english_voice_bank(clips, out)
    return out.getvalue()


def x360_disc(folder: Path, riffs: list[bytes]) -> Path:
    """An Xbox 360 disc folder whose dialogue bank holds riffs as its records, each a 48 kHz clip by its index."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "link_vodat.bdx").write_bytes(b"".join(c + bytes(-len(c) % 2048) for c in riffs))
    starts = [sum(-(-len(c) // 2048) for c in riffs[:i]) for i in range(len(riffs))]
    (folder / "linkdata_ans.idx").write_bytes(struct.pack(">II", len(riffs), 0) + b"".join(
        struct.pack(">5I", i, starts[i], -(-len(c) // 2048), len(c), 48_000) for i, c in enumerate(riffs)))
    return folder


def no_stock(folder: Path) -> StockVoices:
    """The stock clips of a test with no WO1 X360 clip, whose stock takes english_voice_clips never reads."""
    (folder / "stock.bin").write_bytes(b"")
    return StockVoices(b"", folder / "stock.bin")



def test_kovs_rejects_corruption_after_the_identification_packet() -> None:
    changed = bytearray(kovs(101))
    changed[-1] ^= 1

    with pytest.raises(VoiceBankError, match="checksum"):
        parse_kovs_record(bytes(changed))
    assert parse_kovs_record(bytes(changed), verify_checksums=False)[2].sample_rate == 48_000


@pytest.mark.parametrize("damage", ["length", "reserved"])
def test_kovs_rejects_a_wrong_stream_length_or_nonzero_reserved_header(damage: str) -> None:
    changed = bytearray(kovs(90))
    if damage == "length":
        struct.pack_into("<I", changed, 4, 59)
    else:
        changed[31] = 1

    with pytest.raises(VoiceBankError):
        parse_kovs_record(bytes(changed))


def test_kovs_metadata_does_not_drop_signed_loop_start_or_use_a_fixed_sample_rate() -> None:
    looped = bytearray(kovs(101, serial=18, samples=4321, rate=22_050))
    struct.pack_into("<i", looped, 8, -123)
    size, loop, metadata = parse_kovs_record(bytes(looped))
    assert (size, loop, dataclasses.astuple(metadata)) == (69, -123, (1, 18, 1, 22_050, 4321))



def test_wo2_voice_index_requires_contiguous_sector_starts(tmp_path: Path) -> None:
    index = struct.pack(">II", 2, 0) + struct.pack(">10I", 0, 0, 2, 100, 48_000, 1, 2, 3, 201, 48_000)
    (tmp_path / "linkdata_ans.idx").write_bytes(index)

    assert dialogue_banks(wo2=tmp_path)["wo2-x360"][0] == [(0, 100), (4096, 201)]
    changed = bytearray(index)
    struct.pack_into(">I", changed, 32, 3)
    (tmp_path / "linkdata_ans.idx").write_bytes(changed)
    with pytest.raises(VoiceBankError, match="contiguous"):
        dialogue_banks(wo2=tmp_path)


def test_voice_bank_table_serves_sparse_ids_with_their_own_aligned_records() -> None:
    # Bugs: a record served under another id or misaligned; a voice slot past the stock ids (voices.maps.voice_slots)
    # left out of the count, so the runtime (english_voice: id < count) never plays it.
    clips = {MOZ_VOICE_IDS - 1: kovs(90, serial=1), 5: kovs(101, serial=2), MOZ_VOICE_IDS + 1: kovs(80, serial=3)}
    bank = voice_bank(clips)
    count = struct.unpack_from("<I", bank)[0]
    table = [struct.unpack_from("<II", bank, 4 + 8 * i) for i in range(count)]

    assert count == MOZ_VOICE_IDS + 2
    assert {i: (off % 16, bank[off:off + size]) for i, (off, size) in enumerate(table) if size} == {i: (0, clip) for i, clip in clips.items()}


def test_voice_bank_is_written_clip_by_clip_not_built_whole_beside_the_clips() -> None:
    # Bug: Voice.bin (about 1 GB) is assembled in memory beside the clips it is made of before it is written, which
    # set the voices step's peak (2026-11: 2.87 GiB, a third of it the bank's copy).
    import tracemalloc

    class Sink(io.RawIOBase):  # keeps nothing it is given
        def write(self, data) -> int:
            return len(data)

    clips = {voice: kovs(345, serial=voice) for voice in range(4000)}  # 1.4 MB: four times the table
    given = sum(map(len, clips.values()))
    tracemalloc.start()
    try:
        english_voice_bank(clips, Sink())
        held = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert held < given / 2, (held, given)


def test_clips_read_back_from_a_written_bank_are_the_clips_it_was_written_from(tmp_path) -> None:
    # Bug: the voices step reads its clips back from Voice.bin once it is written (BankClips), so a span read from
    # the wrong table row, or a voice slot past the stock ids left out, hands the lip sync and the event timing
    # another line's clip, or none.
    clips = {MOZ_VOICE_IDS + 1: kovs(80, serial=3), 5: kovs(101, serial=2), 0: kovs(90, serial=1)}
    with open(tmp_path / "Voice.bin", "wb") as out:
        english_voice_bank(clips, out)
    with BankClips(tmp_path / "Voice.bin") as back:
        assert dict(back) == clips and list(back) == sorted(clips)



def _wav(samples: int, rate: int = 48_000, channels: int = 1, tone: int = 7) -> bytes:
    """Use float PCM, the WAV format the standalone release FFmpeg decodes."""
    pcm = b"".join(struct.pack("<f", ((i * tone) % 4000 - 2000) / 32768) for i in range(samples * channels))
    fmt = struct.pack("<IHHIIHH", 16, 3, channels, rate, rate * channels * 4, channels * 4, 32)
    return b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + fmt + b"data" + struct.pack("<I", len(pcm)) + pcm


@pytest.mark.skipif(os.environ.get("WOZMOD_AUDIO") != "1" or not shutil.which("ffmpeg"), reason="set WOZMOD_AUDIO=1 with ffmpeg")
def test_x360_placeholder_falls_back_without_blocking_a_usable_shared_clip(tmp_path: Path) -> None:
    # Bug: a repeated WO2 placeholder is installed or blocks the WO1 clip for its id, a WO1 clip overrides a
    # usable WO2 one, or a WO1 clip that is the stock take (as long as the stock clip) replaces it.
    wo2 = x360_disc(tmp_path / "wo2", [_wav(4800, tone=7)] * 3 + [_wav(9600, tone=13)])
    wo1 = x360_disc(tmp_path / "wo1", [_wav(6000, tone=5), _wav(7000, tone=11), _wav(1234, tone=3)])
    stock = tmp_path / "stock.bin"
    stock.write_bytes(kovs(96, samples=1234))
    stock_index = bytes(8) + struct.pack(">II", 0, 96) * 14

    selected, sources, _ = english_voice_clips({"wo1-x360": {10: 0, 11: 1, 12: 2}, "wo2-x360": {10: 3, 11: 0, 12: 2, 13: 1}},
                                               dialogue_banks(wo1=wo1, wo2=wo2), StockVoices(stock_index, stock))

    assert {i: parse_kovs_record(clip)[2].sample_count for i, clip in selected.items()} == {10: 9600, 11: 7000}
    assert sources == {10: "wo2-x360", 11: "wo1-x360"}


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_psp_voice_fills_only_a_line_neither_xbox_360_disc_has_and_leaves_as_48_khz(tmp_path: Path) -> None:
    # Bug: the lower-quality PSP take replaces an Xbox 360 line, a line only the PSP has stays Japanese, its 44.1 kHz
    # clip reaches the bank unconverted (which the build rejects), or a repeated PSP placeholder ships.
    from synthetic import write_ps2_archive

    wo2 = x360_disc(tmp_path / "wo2", [_wav(4800, 48_000)])  # 0.1 s
    wo1 = x360_disc(tmp_path / "wo1", [_wav(9600, 48_000)])  # 0.2 s
    placeholder = _wav(441, 44_100)
    psp_bank = write_ps2_archive(tmp_path / "voice_na.bns", {
        0: _wav(13_230, 44_100), 1: _wav(17_640, 44_100), 2: _wav(22_050, 44_100),  # 0.3, 0.4 and 0.5 s
        3: placeholder, 4: placeholder, 5: placeholder,
    })
    stock = tmp_path / "stock.bin"
    stock.write_bytes(kovs(96, samples=1234))
    stock_index = bytes(8) + struct.pack(">II", 0, 96) * 15

    clips, sources, _ = english_voice_clips(
        {"wo1-x360": {11: 0}, "wo2-x360": {10: 0}, "wo2-psp": {10: 0, 11: 1, 12: 2, 14: 3}},
        dialogue_banks(wo1=wo1, wo2=wo2, psp=psp_bank), StockVoices(stock_index, stock))

    assert sources == {10: "wo2-x360", 11: "wo1-x360", 12: "wo2-psp"}
    seconds = {i: round(parse_kovs_record(clip)[2].sample_count / 48_000, 2) for i, clip in clips.items()}
    assert seconds == {10: 0.1, 11: 0.2, 12: 0.5}
    voice_bank(clips)  # raises unless every clip is 48 kHz mono


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_only_the_psp_clips_recorded_in_stereo_are_raised(tmp_path: Path) -> None:
    # Bug: a mono PSP clip (the Z Dream briefings 580-591, mastered at the Xbox 360 level) takes the stereo dialogue's
    # +2.7 dB and plays over the briefings around it, a stereo PSP line loses it and plays under its neighbours, or an
    # Xbox 360 clip takes it (text ledger row 54).
    from synthetic import write_ps2_archive

    x360 = x360_disc(tmp_path / "x360", [_wav(4410, 44_100, 2)])
    psp = write_ps2_archive(tmp_path / "voice_na.bns", {0: _wav(4410, 44_100), 1: _wav(4410, 44_100, 2)})

    clips, _, stereo = english_voice_clips({"wo2-x360": {10: 0}, "wo2-psp": {11: 0, 12: 1}},
                                           dialogue_banks(wo2=x360, psp=psp), no_stock(tmp_path))

    gains = struct.unpack_from("<13h", voice_gains(clips, stereo), 4)
    assert [i for i, gain in enumerate(gains) if gain] == [12] and gains[12] > 0  # 10 Xbox 360 stereo, 11 PSP mono, 12 PSP stereo


def _atrac3plus_riff(frames: int, fact: tuple[int, int] | None, stereo: bool = False) -> bytes:
    """An ATRAC3plus RIFF labeled 44.1 kHz, laid out as the PSP bank's are (frames of 2048 samples: 192 bytes mono,
    280 stereo), silent, with the bank's fact chunk (sample count, samples to skip) when fact is given."""
    import uuid
    channels, block, mask = (2, 280, 3) if stereo else (1, 192, 4)
    frame = bytes((0b0110_0000,)) + bytes(block - 1)  # a zero start bit, then the channel-unit terminator
    subtype = uuid.UUID("e923aabf-cb58-4471-a119-fffa01e4ce62").bytes_le  # KSDATAFORMAT_SUBTYPE_ATRAC3PLUS
    fmt = struct.pack("<HHIIHHHHI", 0xFFFE, channels, 44_100, block * 44_100 // 2048, block, 0, 22, 2048, mask) + subtype
    data = frame * frames
    facts = b"fact" + struct.pack("<III", 8, *fact) if fact else b""
    body = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt + facts + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_psp_atrac3plus_clip_declares_the_length_its_fact_chunk_counts(tmp_path: Path) -> None:
    # Bug: ffmpeg stamps each two-frame ATRAC3plus packet with one frame's duration, the Ogg granule positions follow
    # those timestamps, and the clip declares about half its length: the game stops every PSP line halfway. A clip
    # that keeps the decoder's padding or the encoder's tail declares more than the fact chunk's count, and a start
    # trimmed past the decoder's padding (a delay too long, or the fact chunk's words read the wrong way round) runs
    # out of samples before the count: the recording here ends on the decode's last sample.
    from synthetic import write_ps2_archive

    count = 16 * 2048 - 2048 - ATRAC3PLUS_DECODER_DELAY  # 16 frames decode to 32768 samples: the skip, the delay, these
    bank = write_ps2_archive(tmp_path / "voice_na.bns", {0: _atrac3plus_riff(16, (count, 2048))})
    clips, *_ = english_voice_clips({"wo2-psp": {12: 0}}, dialogue_banks(psp=bank), no_stock(tmp_path))

    assert abs(parse_kovs_record(clips[12])[2].sample_count - count * 48_000 / 44_100) <= 1  # the resampler rounds
    voice_bank(clips)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_psp_stereo_dialogue_clip_read_from_its_bank_decodes_at_its_real_rate(tmp_path: Path) -> None:
    # Bug: donor_clips hands out a WO2 PSP stereo dialogue clip with the bank's 44100 header, so a developer tool that
    # decodes it (text.contexts.audible_ends without the text stage's event-audible.json, tools/asr_audit.py) plays
    # its 22050 Hz recording at twice its speed: the audible end measures half, the transcript is of sped-up speech.
    # Oracle: each ATRAC3plus frame is 2048 samples of the 22050 Hz recording.
    from synthetic import write_ps2_archive

    from wozmod.formats.audio import decoded_clips, donor_clips

    bank = write_ps2_archive(tmp_path / "voice_na.bns", {0: _atrac3plus_riff(16, None, stereo=True)})
    pcm = decoded_clips(donor_clips(dialogue_banks(psp=bank), [("wo2-psp", 0)]), 16_000)[("wo2-psp", 0)]

    assert abs(len(pcm) // 2 - 16 * 2048 * 16_000 / 22_050) <= 1  # the resampler rounds


@pytest.mark.skipif(os.environ.get("WOZMOD_AUDIO") != "1" or not os.environ.get("WOZMOD_DONORS")
                    or not shutil.which("ffmpeg"),
                    reason="set WOZMOD_AUDIO=1 and WOZMOD_DONORS, with ffmpeg")
def test_psp_line_starts_where_its_xbox_360_take_starts(tmp_path: Path) -> None:
    # Bug: ffmpeg's ATRAC3plus decode starts 2417 samples (110 ms at 22050 Hz) late, so a PSP line starts after its
    # subtitle; a trim off by a frame misses by 93 ms, and one applied to XMA moves the Xbox 360 take instead.
    # PSP members 5375, 6305 and 6510 hold the same edit as WO2 X360 records 2116, 6959 and 10218 (voice ids 12880,
    # 18958 and 22271).
    import subprocess

    import numpy as np

    donors = Path(os.environ["WOZMOD_DONORS"])
    psp, x360 = donors / "wo2-psp/PSP_GAME/USRDIR/sound/voice_na.bns", donors / "wo2-x360"
    pairs = {1: (5375, 2116), 2: (6305, 6959), 3: (6510, 10218)}
    built, *_ = english_voice_clips({"wo2-psp": {k: p for k, (p, _) in pairs.items()},
                                     "wo2-x360": {10 * k: x for k, (_, x) in pairs.items()}},
                                    dialogue_banks(wo2=x360, psp=psp), no_stock(tmp_path))

    def pcm(record: bytes) -> np.ndarray:
        ogg = bytearray(record[32:])  # the Ogg stream inside the KOVS record, its first 256 bytes XORed by position
        for position in range(min(256, len(ogg))):
            ogg[position] ^= position
        out = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-f", "f32le", "-"], input=bytes(ogg),
                             capture_output=True, check=True).stdout
        return np.frombuffer(out, "<f4").astype(np.float64)

    for k in pairs:
        a, b = pcm(built[10 * k]), pcm(built[k])
        n = min(len(a), len(b))
        size = 1 << (2 * n).bit_length()
        c = np.fft.irfft(np.fft.rfft(b[:n], size) * np.conj(np.fft.rfft(a[:n], size)), size)
        lag = int(np.argmax(np.r_[c[:9600], c[-9600:]]))
        lag = lag if lag < 9600 else lag - 19_200  # samples at 48 kHz the PSP clip trails the Xbox 360 one
        assert abs(lag) <= 12, (pairs[k], lag)  # a quarter of a millisecond


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_stereo_clip_with_the_same_signal_in_both_channels_keeps_its_level(tmp_path: Path) -> None:
    # Bug: -ac 1 mixes each channel of a PSP dialogue clip (the same signal in both) at 0.707 into the encoder's float
    # samples, so the mono clip runs 3 dB over its source and 445 of the PSP lines clip. Its level must be one channel's.
    import math
    import subprocess
    from array import array

    from synthetic import write_ps2_archive

    def rms_db(command: list[str], data: bytes = b"") -> float:
        pcm = array("f", subprocess.run(["ffmpeg", "-v", "error", *command, "-f", "f32le", "-ac", "1", "-"], input=data,
                                        capture_output=True, check=True).stdout)
        return 10 * math.log10(sum(s * s for s in pcm) / len(pcm))

    tone = ["-f", "lavfi", "-i", "sine=frequency=440:duration=1:sample_rate=48000"]
    riff = subprocess.run(["ffmpeg", "-v", "error", *tone, "-af", "pan=stereo|c0=c0|c1=c0", "-c:a", "pcm_f32le",
                           "-f", "wav", "-"], capture_output=True, check=True).stdout
    bank = write_ps2_archive(tmp_path / "voice_na.bns", {0: riff})
    clips, *_ = english_voice_clips({"wo2-psp": {12: 0}}, dialogue_banks(psp=bank), no_stock(tmp_path))

    ogg = bytearray(clips[12][32:])  # the Ogg stream inside the KOVS record, its first 256 bytes XORed by position
    for position in range(min(256, len(ogg))):
        ogg[position] ^= position
    built = rms_db(["-i", "-"], bytes(ogg))
    assert abs(built - rms_db(tone)) < 0.2, built
    voice_bank(clips)  # and it is a mono clip the bank takes


@pytest.mark.skipif(os.environ.get("WOZMOD_AUDIO") != "1" or not os.environ.get("WOZMOD_DONORS")
                    or not shutil.which("ffmpeg"),
                    reason="set WOZMOD_AUDIO=1 and WOZMOD_DONORS, with ffmpeg")
def test_psp_stereo_dialogue_keeps_the_samples_of_a_22050_hz_source(tmp_path: Path) -> None:
    # Bug: voice_na.bns stereo dialogue is 22050 Hz audio in a 44100 Hz header, so the built clip has half
    # the samples and plays an octave high. A mono clip from the same bank is a stock take at the labeled rate.
    from synthetic import write_ps2_archive

    from wozmod.formats.linkdata import ps2_members
    from wozmod.formats.voice_ids import RECORD_BASE

    dialogue = RECORD_BASE["wo2-psp"]
    bank_path = Path(os.environ["WOZMOD_DONORS"]) / "wo2-psp/PSP_GAME/USRDIR/sound/voice_na.bns"
    members = ps2_members(bank_path, [0, dialogue])
    bank = write_ps2_archive(tmp_path / "voice_na.bns", members)
    clips, *_ = english_voice_clips({"wo2-psp": {1: 0, 2: dialogue}}, dialogue_banks(psp=bank), no_stock(tmp_path))

    for moz_id, member, rate in ((1, 0, 44_100), (2, dialogue, 22_050)):
        fact = members[member].find(b"fact")
        count = struct.unpack_from("<I", members[member], fact + 8)[0]  # the samples the encoder counted
        samples = parse_kovs_record(clips[moz_id])[2].sample_count
        expect = round(count * 48_000 / rate)
        assert abs(samples - expect) <= 1, (moz_id, samples, expect)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_voice_bank_refuses_a_clip_that_declares_less_than_it_holds(tmp_path: Path) -> None:
    # Bug: a clip whose final granule position is short of its audio ships, and the game cuts the line there.
    import subprocess

    wav = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5:sample_rate=48000",
                          "-ac", "1", "-c:a", "pcm_f32le", "-f", "wav", "-"], capture_output=True, check=True).stdout
    record = bytearray(audio.vorbis_records({1: (["-f", "wav"], wav, "anull")})[1])
    last = record.rindex(b"OggS")  # past the first 256 bytes of the stream, which KOVS transforms
    end = last + 27 + record[last + 26] + sum(record[last + 27:last + 27 + record[last + 26]])
    assert end == len(record) and struct.unpack_from("<Q", record, last + 6)[0] == 24_000
    voice_bank({1: bytes(record)})

    struct.pack_into("<Q", record, last + 6, 12_000)  # the final page now declares half the clip
    record[last + 22:last + 26] = bytes(4)
    struct.pack_into("<I", record, last + 22, ogg_crc(record[last:end]))
    with pytest.raises(VoiceBankError, match="declares 12000 samples but holds"):
        voice_bank({1: bytes(record)})


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_batched_x360_clips_keep_their_own_audio_across_batch_boundaries(tmp_path: Path) -> None:
    # Bug: one ffmpeg process converts several clips; a clip gets a neighbour's audio, or the last
    # partial batch is dropped.
    lengths = [4800 + 400 * i for i in range(17)]  # more than two batches of ffmpeg's eight, the last one partial
    disc = x360_disc(tmp_path / "x360", [_wav(n) for n in lengths])

    converted, *_ = english_voice_clips({"wo2-x360": {100 + i: i for i in range(len(lengths))}}, dialogue_banks(wo2=disc),
                                        no_stock(tmp_path), jobs=2)

    assert {moz_id: parse_kovs_record(clip)[2].sample_count for moz_id, clip in converted.items()} == {
        100 + i: n for i, n in enumerate(lengths)}



def test_voice_clip_too_long_for_the_game_slot_is_encoded_again_one_step_lower(monkeypatch) -> None:
    # Bug: a clip above the game's slot buffer stays in the bank (the build then fails or the game cuts it),
    # or the whole bank drops in quality because one clip is long.
    riffs = [b"A" * 2048, b"B" * 2048]
    calls = []

    def fake(jobs, count, workers=None, *progress):
        jobs = list(jobs)
        quality = int(jobs[0][2][jobs[0][2].index("-q:a") + 1])
        calls.append((quality, [job[1] for job in jobs]))
        # clip B is longer than the game's clip buffer at the first quality and fits one step lower
        return [b"x" * (1 << 20 if job[1][:1] == b"B" and len(calls) == 1 else 100) for job in jobs]

    monkeypatch.setattr(ffmpeg, "each", fake)
    clips = audio.vorbis_records({7: ([], riffs[0], "anull"), 8: ([], riffs[1], "anull")})

    assert [(quality - calls[0][0], clips) for quality, clips in calls] == [(0, riffs), (-1, [riffs[1]])]
    assert {i: len(c) for i, c in clips.items()} == {7: 132, 8: 132}


@pytest.mark.linux_only("exercises the pinned Linux encoder with the native module")
def test_in_process_voice_encoder_preserves_order_trims_psp_and_retries_oversized_clips(tmp_path: Path, monkeypatch) -> None:
    # Bug: the in-process Rust/libwozmod_voice path shuffles clip order across worker threads, drops ATRAC3plus trim
    # spans, fails to downmix stereo at 0.5*c0+0.5*c1, or skips SLOT_BYTES quality retry (leaving oversized clips).
    import importlib.util
    import math
    from synthetic import write_ps2_archive
    from wozmod import native, resources

    spec = importlib.util.spec_from_file_location("pins", Path(__file__).resolve().parents[1] / "packaging/pins.py")
    pins_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pins_mod)
    lib = pins_mod.release_assets() / pins_mod.voice_encoder_pin("linux")["file"]
    if not lib.is_file() or not hasattr(native.module, "transcode_voice_clips"):
        pytest.skip("needs built libwozmod_voice and wozmod_native.transcode_voice_clips")

    def wav(samples: int, rate: int = 48_000, channels: int = 1) -> bytes:
        frame = [int(12000 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(samples)]
        pcm = b"".join(struct.pack(f"<{channels}h", *([s] * channels)) for s in frame)
        fmt = struct.pack("<IHHIIHH", 16, 1, channels, rate, 2 * channels * rate, 2 * channels, 16)
        return b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " + fmt + b"data" + struct.pack("<I", len(pcm)) + pcm

    lengths = [4800 + 300 * i for i in range(10)]
    x360 = x360_disc(tmp_path / "x360", [wav(n) for n in lengths])
    psp_count = 16 * 2048 - 2048 - ATRAC3PLUS_DECODER_DELAY
    psp = write_ps2_archive(tmp_path / "voice_na.bns", {
        0: _atrac3plus_riff(16, (psp_count, 2048)),
        1: wav(4800, 48_000, channels=2),
    })

    monkeypatch.setattr(resources, "voice_encoder", lambda: str(lib))
    monkeypatch.setattr(ffmpeg, "each", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("fell back to ffmpeg.each")))

    clips, sources, stereo = english_voice_clips(
        {"wo2-x360": {100 + i: i for i in range(len(lengths))}, "wo2-psp": {200: 0, 201: 1}},
        dialogue_banks(wo2=x360, psp=psp), no_stock(tmp_path), jobs=4,
    )
    assert stereo == {201}
    assert {100 + i: parse_kovs_record(clips[100 + i])[2].sample_count for i in range(len(lengths))} == {
        100 + i: n for i, n in enumerate(lengths)}
    assert abs(parse_kovs_record(clips[200])[2].sample_count - psp_count * 48_000 / 44_100) <= 1
    assert parse_kovs_record(clips[201])[2].sample_count == 4800
    voice_bank(clips)

    # Also verify SLOT_BYTES retry reduces quality only on the oversized clip
    seen: list[tuple[float, int]] = []
    real_transcode = native.module.transcode_voice_clips

    def wrapped(enc, batch, quality, workers):
        seen.append((round(quality, 2), len(batch)))
        recs = real_transcode(enc, batch, quality, workers)
        if len(seen) == 1:
            return [b"x" * (audio.SLOT_BYTES + 16), *recs[1:]]
        return recs

    monkeypatch.setattr(native.module, "transcode_voice_clips", wrapped)
    retried, *_ = english_voice_clips({"wo2-x360": {10: 0, 11: 1}}, dialogue_banks(wo2=x360), no_stock(tmp_path), jobs=2)
    assert seen == [(0.7, 2), (0.6, 1)]
    assert all(len(c) <= audio.SLOT_BYTES for c in retried.values())
    voice_bank(retried)
