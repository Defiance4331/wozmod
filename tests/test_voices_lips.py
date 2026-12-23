import itertools
import math
import random
import struct

import pytest

from wozmod.formats.voice_ids import EVENT_VOICES
from wozmod.voices.lips import (
    TAG, X360_TAG, Speech, donor_lips, english_lips, learned_shapes, lip_bank, mouthed, retimed, shapes, stock_lips,
    wo1_fits, x360_fits,
)
from synthetic import kovs

native = pytest.importorskip("wozmod_native")


REST = b"\x00\x37\x64\x00"
SHUT = 55
SPEECH_RATE = native.LIP_SPEECH_RATE
FRAME = SPEECH_RATE // 30


def _block(order, length, tracks):
    tag = TAG if order == "<" else X360_TAG
    keys = b"".join(bytes(key) for track in tracks for key in track)
    return tag + struct.pack(f"{order}I4HI", length, *map(len, tracks), 0x12, 0x7E41) + REST + keys


def _event(order, lines):
    """Line records at 12 mod 16, each followed by its block; a record's text may be empty."""
    data = bytearray(12)
    for index, text, block in lines:
        data += b"\xff" * 4 + struct.pack(f"{order}HH", index, 16) + text.ljust(12, b"\0") + block
        data += bytes(-(len(data) - 12) % 16)
    return bytes(data)


def _clip(frames):
    return kovs(96, samples=frames * 1600)


def _speech(pattern):
    """16-bit samples for one lip frame per character: '#' speech at -9 dB of full scale, '+' 10 dB quieter, '-' 25 dB
    quieter, '.' a hiss at -70 dB, ' ' silence."""
    level = {"#": 0.5, "+": 0.5 * 10 ** -0.5, "-": 0.5 * 10 ** -1.25, ".": 0.0004, " ": 0.0}
    return b"".join(struct.pack("<h", round(32767 * level[c] * math.sin(2 * math.pi * 200 * i / SPEECH_RATE)))
                    for c in pattern for i in range(FRAME))


class Deaf:
    """A listener that hears no phones: the mouths then come from the sound alone."""

    def aligned(self, lines):
        return {}

    def heard(self, lines):
        return {}


def _said(sound, text=None):
    return Speech(sound, b"", text)


def _tracks(block):
    counts, at, out = struct.unpack_from("<3H", block, 16), 0x20, []
    for count in counts:
        out.append([tuple(block[k:k + 3]) for k in range(at, at + 3 * count, 3)])
        at += 3 * count
    return out


def test_each_english_clip_gets_the_block_its_donor_plays_with_it_or_one_made_from_its_speech():
    """Catches: a block read from the wrong offset, X360 lengths, counts or the header words after them left
    big-endian, a line with no text dropped, a donor line paired with the wrong clip, one donor's fit rule applied to
    the other, a made block that misses the clip length or keeps the Japanese mouth, and the clips of the lines with
    their own block left out of what the mouths are learned from."""
    tracks = [[(0, 127, 10)], [(55, 127, 4), (60, 127, 6)], [(100, 127, 10)]]
    face = [[(0, 127, 1)], [(100, 127, 1)]]
    x360 = _event(">", [(3, b"donor", _block(">", 20, tracks)), (4, b"", _block(">", 10, tracks))])
    wo1 = _event(">", [(3, b"donor", _block(">", 20, tracks))])
    stock = _event("<", [(5, b"stock", _block("<", 10, tracks))])
    clips = {100: _clip(20), 101: _clip(20), 200: _clip(30), 201: _clip(20)}
    sources = {100: "wo2-x360", 101: "wo2-x360", 200: "wo1-x360", 201: "wo1-x360"}
    speech = " " * 4 + "#" * 26
    decoded = []

    def decode(some, rate):
        decoded.append((sorted(some), rate))
        return {voice: _speech(speech) for voice in some}

    lips, tiers = english_lips(clips, sources, stock_lips([(196, stock)]), {
        "wo2-x360": ({100: 1401, 101: 1402}, donor_lips([x360], ">", *EVENT_VOICES["wo2-x360"][1:]), x360_fits),
        "wo1-x360": ({200: 960, 201: 961}, donor_lips([wo1], ">", *EVENT_VOICES["wo1-x360"][1:]), wo1_fits),
    }, decode, {}, Deaf())

    assert lips[100] == _block("<", 20, tracks)
    assert lips[200] == _block("<", 20, tracks)
    for voice in (101, 201):
        made = _tracks(lips[voice])
        assert (struct.unpack_from("<I", lips[voice], 12)[0], made[0], made[2]) == (20, *face)
        assert shapes(lips[voice]) == bytes([0] * 4 + [5] * 16)
    every = [100, 101, 200, 201]
    assert (tiers, decoded) == ({"donor": 2, "generated": 2}, [(every, SPEECH_RATE), (every, native.PHONE_RATE)])
    bank = lip_bank(lips)
    for voice, block in lips.items():
        offset, size = struct.unpack_from("<II", bank, 4 + 8 * voice)
        assert bank[offset:offset + size] == block


TONES = {1: 300.0, 2: 700.0, 3: 1500.0, 4: 3200.0}


def _runs(seed, frames, allowed):
    """A line's shapes: runs of 4 to 11 lip frames, each another shape than the one before."""
    rng, out = random.Random(seed), []
    while len(out) < frames:
        out += [rng.choice([s for s in allowed if not out or s != out[-1]])] * rng.randint(4, 11)
    return out[:frames]


def _sound(line, seed):
    rng = random.Random(seed)
    return b"".join(struct.pack("<h", round(32767 * (0.25 * math.sin(2 * math.pi * TONES[s] * i / SPEECH_RATE)
                                                     + rng.gauss(0, 0.01)) if s else 0))
                    for t, s in enumerate(line) for i in range(t * FRAME, (t + 1) * FRAME))


def _keyed(line, group):
    """Track B keyed as Koei keys it: each run's shape (in set group) one frame in from either end, so a frame's
    nearest key is its own run's."""
    points, at = [], 0
    for n in (len(run) for run in _split(line)):
        points += [(at + 1, 55 + 15 * group + line[at]), (at + n - 2, 55 + 15 * group + line[at])]
        at += n
    points = [(0, points[0][1])] + points + [(len(line) - 1, points[-1][1])]
    return [(points[0][1], 127, 1)] + [(v, 127, t - points[i][0]) for i, (t, v) in enumerate(points[1:]) if t > points[i][0]]


def _split(line):
    runs = [[line[0]]]
    for s in line[1:]:
        runs[-1].append(s) if s == runs[-1][0] else runs.append([s])
    return runs


def test_a_line_without_its_own_block_gets_the_shapes_its_sound_had_in_the_lines_with_one():
    """Bugs: features or labels a lip frame off from the speech, so every change of shape lands a frame early or late;
    a value of the second or third set read as the wrong shape, or dropped, when learning (most known lines here use
    those sets, and only they show shapes 3 and 4); the mouth written in the first set under a face of the third;
    a silent frame given an open mouth."""
    lines = {voice: _runs(voice, 120, [0, 1, 2] if voice < 4 else [0, 1, 2, 3, 4]) for voice in range(12)}
    unseen = _runs(99, 150, [0, 1, 2, 3, 4])
    face = _block(">", 40, [[(0, 127, 40)], [(85, 127, 1), (88, 127, 39)], [(100, 127, 40)]])
    blocks = {voice: _block(">", 120, [[(0, 127, 120)], _keyed(line, voice % 3 if voice >= 4 else 0), [(100, 127, 120)]])
              for voice, line in lines.items()} | {99: face}
    speech = {voice: _sound(line, voice) for voice, line in lines.items()} | {99: _sound(unseen, 99)}
    x360 = _event(">", [(voice, b"", block) for voice, block in sorted(blocks.items())])
    lips, tiers = english_lips({voice: _clip(len(line)) for voice, line in (lines | {99: unseen}).items()},
                               dict.fromkeys([*lines, 99], "wo2-x360"), {}, {
        "wo2-x360": ({voice: 1398 + voice for voice in blocks}, donor_lips([x360], ">", *EVENT_VOICES["wo2-x360"][1:]),
                     x360_fits)}, lambda some, rate: {voice: speech[voice] for voice in some}, {}, Deaf())
    assert tiers == {"donor": 12, "generated": 1}
    assert list(shapes(lips[99])) == unseen
    assert {value for value, _, _ in _tracks(lips[99])[1]} == {85 + s for s in set(unseen)}


def test_a_sound_shorter_than_any_run_of_the_known_mouths_does_not_change_the_mouth():
    """Bug: the path changes shape wherever a frame or two sound like another shape, so the mouth twitches inside a
    held shape, though every mouth it learned from (Koei's, here runs of 4 frames or more) holds a shape longer."""
    lines = {voice: _runs(voice, 120, [0, 1, 2, 3, 4]) for voice in range(8)}
    known = {voice: (_said(_sound(line, voice)), _block("<", 120, [[(0, 127, 120)], _keyed(line, 0), [(100, 127, 120)]]))
             for voice, line in lines.items()}
    held, heard = _runs(99, 150, [0, 1, 2, 3, 4]), []
    for run in _split(held):
        if run[0] and len(run) >= 8:
            blip = [1 + run[0] % 4] * (1 + len(run) % 2)
            run = run[:3] + blip + run[3 + len(blip):]
        heard += run
    assert heard != held
    assert list(learned_shapes(known, {99: (_said(_sound(heard, 99)), len(heard))}, Deaf())[99]) == held


def _phoned(line, phone_of):
    """PocketSphinx segments for a line of lip-frame runs 6 frames long (20 of its 10 ms frames): each run's phone."""
    return [(phone_of[run[0]], 20 * k, 20) for k, run in enumerate(_split(line))]


def test_the_phones_choose_between_shapes_that_sound_alike():
    """Bugs: the phone table left out of the scores, or added with the wrong sign; the table of phones heard with no
    words used for a line aligned to its words, or the other way round; a line's phones read for another line.
    Here shapes 3 and 5 sound the same, so only the phones tell them apart, and the two kinds of phone disagree."""
    def line(seed):
        rng = random.Random(seed)
        return [s for _ in range(20) for s in [0] * 6 + [rng.choice((3, 5))] * 6]

    aligned, heard = {0: "SIL", 3: "D", 5: "K"}, {0: "SIL", 3: "K", 5: "D"}
    lines = {voice: line(voice) for voice in range(10)} | {98: line(98), 99: line(99)}
    sound = {voice: _sound([1 if s else 0 for s in shapes], voice) for voice, shapes in lines.items()}

    class Listener:
        def aligned(self, lines_):
            return {voice: _phoned(lines[voice], aligned) for voice, (_, text) in lines_.items() if text}

        def heard(self, lines_):
            return {voice: _phoned(lines[voice], heard) for voice in lines_}

    known = {voice: (_said(sound[voice], "words"), _block("<", 240, [[(0, 127, 240)], _keyed(lines[voice], 0),
                                                                       [(100, 127, 240)]])) for voice in range(10)}
    found = learned_shapes(known, {98: (_said(sound[98], "words"), 240), 99: (_said(sound[99]), 240)}, Listener())
    assert (list(found[98]), list(found[99])) == (lines[98], lines[99])
    assert {3, 5} <= set(lines[98]) and {3, 5} <= set(lines[99])


def _pose(keys, t):
    """Where a track is at lip time t, as 0x4BCA80 finds it: (value before, value after, how far between them)."""
    if len(keys) == 1:
        return keys[0][0], keys[0][0], 0
    start = 0
    for before, after in itertools.pairwise(keys):
        if t <= max(start + after[2], keys[0][2] if not start else 0):
            break
        start += after[2]
    else:
        start -= after[2]
    return before[0], after[0], min(1, (t - start) / after[2])


def test_a_stretched_face_moves_at_the_same_points_of_the_line():
    """Bugs: key 0's frames scaled with the rest, so the last pose comes early (stretched ten times, 9 frames early);
    a track that rests before the block ends stretched until it fills the block, so its brows move late; a long key 0
    kept, which hides every key after key 1."""
    face = _block("<", 41, [[(0, 127, 1), (10, 127, 20), (20, 127, 20)], [(55, 127, 1)],
                            [(100, 127, 31), (110, 127, 5), (120, 127, 5)]])
    brows, _, eyes = _tracks(retimed(face, 401))
    assert [_pose(brows, t) for t in (0, 100, 200, 300, 400)] == [
        (0, 10, 0), (0, 10, 0.5), (0, 10, 1), (10, 20, 0.5), (10, 20, 1)]
    assert [_pose(eyes, t) for t in (0, 25, 50, 75, 100, 400)] == [
        (100, 110, 0), (100, 110, 0.5), (100, 110, 1), (110, 120, 0.5), (110, 120, 1), (110, 120, 1)]


def test_a_face_squeezed_into_a_short_line_keeps_every_key_and_ends_with_it():
    """Bug: keys rounded onto one frame, which the game divides by zero between, or pushed past the last frame, so the
    face never reaches its last pose."""
    face = _block("<", 100, [[(0, 127, 1), (1, 127, 1), (2, 127, 1), (3, 127, 95), (4, 127, 1), (5, 127, 1)], [], []])
    assert _tracks(retimed(face, 10))[0] == [(0, 127, 1), (1, 127, 1), (2, 127, 1), (3, 127, 5), (4, 127, 1), (5, 127, 1)]


def test_every_track_runs_the_whole_of_a_long_line():
    """Bug: a key's frames are a byte, so a stretch longer than 255 frames was cut short: the track then ended early
    and the mouth or face jumped to its last pose too soon."""
    line = bytes([0] * 10 + [3] * 30 + [0] * 560)
    face = _block("<", 10, [[(0, 127, 1), (20, 127, 9)], [(60, 127, 10)], [(100, 127, 1), (100, 127, 9)]])
    for block in (mouthed(face, line), retimed(face, 600)):
        assert {sum(n for _, _, n in keys) for keys in _tracks(block) if len(keys) > 1} == {600}
        assert all(n <= 255 for keys in _tracks(block) for _, _, n in keys)
    assert shapes(mouthed(face, line)) == line
