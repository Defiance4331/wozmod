"""English-timed lip blocks for event lines, keyed by voice id.

A block's three tracks of keys pose the face (0x4A2110). Track B, the second, is the mouth. Its values are mouth shapes
in three sets, the first from SHUT and each SET above the one before; a set's first shape is the shut mouth.
"""

from __future__ import annotations

import bisect
import itertools
import struct
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from wozmod import native
from wozmod.formats.audio import OnDemand, parse_kovs_record
from wozmod.formats.voice_ids import STOCK_VOICE_IDS

from . import phones


TAG = b"PAC02_00JM20"
X360_TAG = b"00_20CAP02MJ"
FRAMES_PER_SECOND = 30


def lip_blocks(data: bytes, order: str = "<") -> dict[int, list[bytes]]:
    """Each event line's lip blocks by line index, in file order, as little-endian blocks.

    A line record is FFFFFFFF, u16 index, u16 size, text, and its block follows at record + 4 + size:
    tag, u32 length in frames, three u16 key counts, a u16 at +0x16, a u32 at +0x18, rest values at +0x1C,
    then 3-byte keys from +0x20.
    """
    found: dict[int, list[bytes]] = {}
    at = -1
    while (at := data.find(TAG if order == "<" else X360_TAG, at + 1)) >= 0:
        record = next((r for r in range(at - 20, max(at - 0x400, -1), -16)
                       if data[r:r + 4] == b"\xff" * 4
                       and struct.unpack_from(f"{order}H", data, r + 6)[0] == at - r - 4), None)
        if at % 16 or record is None:
            continue
        index = struct.unpack_from(f"{order}H", data, record + 4)[0]
        length, *counts, word, dword = struct.unpack_from(f"{order}I4HI", data, at + 12)
        block = bytearray(data[at:at + 0x20 + 3 * sum(counts)])
        struct.pack_into("<12sI4HI", block, 0, TAG, length, *counts, word, dword)
        found.setdefault(index, []).append(bytes(block))
    return found


def frames(block: bytes) -> int:
    return struct.unpack_from("<I", block, 12)[0]


class Key(NamedTuple):
    """weight is out of 127, frames count from the key before it. Key 0 is at frame 0 whatever its frames say: while the
    lip time is within them the game looks no further than key 1 (0x4BCA80)."""
    value: int
    weight: int
    frames: int


MOUTH = 1
FULL = 127
SHUT = 55
SET = 15
EASE = 2
SILENCE = -60.0


def _tracks(block: bytes) -> list[list[Key]]:
    out, at = [], 0x20
    for count in struct.unpack_from("<3H", block, 16):
        out.append([Key(*block[k:k + 3]) for k in range(at, at + 3 * count, 3)])
        at += 3 * count
    return out


def _held(key: Key, frames: int) -> list[Key]:
    return [key._replace(frames=min(255, frames - k)) for k in range(0, frames, 255)]


def _block(block: bytes, length: int, tracks: list[list[Key]]) -> bytes:
    """block's header with length and tracks. A stretch past a key's byte (255 frames) holds the key before it until
    the last 255 frames."""
    fitted = []
    for keys in tracks:
        out = keys[:1]
        for key in keys[1:]:
            if key.frames > 255:
                out += _held(out[-1], key.frames - 255)
            out.append(key._replace(frames=min(255, key.frames)))
        fitted.append(out)
    head = bytearray(block[:0x20])
    struct.pack_into("<I3H", head, 12, length, *map(len, fitted))
    return bytes(head) + b"".join(bytes(key) for keys in fitted for key in keys)


def _times(keys: list[Key]) -> list[int]:
    """The lip frame each key is at."""
    return list(itertools.accumulate((key.frames for key in keys[1:]), initial=0))


def _keys_at(keys: list[Key], times: list[int]) -> list[Key]:
    """keys moved to times. Key 0 counts one frame, as Koei gives it: more would hide the keys after key 1 (Key)."""
    return [key._replace(frames=n) for key, n in
            zip(keys, [1, *(b - a for a, b in itertools.pairwise(times))], strict=True)]


def retimed(block: bytes, length: int) -> bytes:
    """The block stretched to length frames: its first and last frames stay first and last, every key keeps its place
    between them, and keys that would share a frame take one each."""
    scale = (length - 1) / max(frames(block) - 1, 1)
    tracks = []
    for keys in _tracks(block):
        if not keys:
            tracks.append(keys)
            continue
        wanted = [round(t * scale) for t in _times(keys)]
        times = [0]
        for after, at in zip(range(len(keys) - 2, -1, -1), wanted[1:], strict=True):
            times.append(max(times[-1] + 1, min(at, wanted[-1] - after)))
        tracks.append(_keys_at(keys, times))
    return _block(block, length, tracks)


def _shape(value: int) -> int:
    """The shape of a track B value, or the native LIP_UNLABELLED for one outside the three sets."""
    shape = (value - SHUT) % SET
    return shape if SHUT <= value < SHUT + 3 * SET and shape < native.module.LIP_SHAPES else native.module.LIP_UNLABELLED


def _set(block: bytes) -> int:
    """The set of shapes block's mouth uses most (the lowest of a tie), 0 when it never opens."""
    sets = Counter((key.value - SHUT) // SET for key in _tracks(block)[MOUTH]
                   if _shape(key.value) not in (0, native.module.LIP_UNLABELLED))
    return max(sorted(sets), key=sets.__getitem__, default=0)


def shapes(block: bytes) -> bytes:
    """Per lip frame of block, the shape of its nearest track B key (the earlier of two as near), as 0x4BCA80 times
    them: key 0 at frame 0, each later key its frames after the one before."""
    keys = _tracks(block)[MOUTH]
    if not keys:
        return bytes([native.module.LIP_UNLABELLED]) * frames(block)
    times = _times(keys)
    out = bytearray()
    for t in range(frames(block)):
        near = bisect.bisect_left(times, t)
        if near == len(times) or near and t - times[near - 1] <= times[near] - t:
            near -= 1
        out.append(_shape(keys[bisect.bisect_left(times, times[near])].value))
    return bytes(out)


def mouth(shapes: bytes, group: int) -> list[Key]:
    """Track B for len(shapes) lip frames, its shapes from set group: each run of one shape keyed EASE frames in from
    either end (a run of 2 * EASE + 1 frames or fewer once, at its middle), and on the first and last frames."""
    points, at = [], 0
    for shape, run in itertools.groupby(shapes):
        n, value = len(list(run)), SHUT + SET * group + shape
        points += [(at + (n - 1) // 2, value)] if n <= 2 * EASE + 1 else [(at + EASE, value), (at + n - 1 - EASE, value)]
        at += n
    if points[0][0]:
        points.insert(0, (0, points[0][1]))
    if points[-1][0] < len(shapes) - 1:
        points.append((len(shapes) - 1, points[-1][1]))
    return [Key(points[0][1], FULL, 1)] + [Key(v, FULL, t - points[i][0]) for i, (t, v) in enumerate(points[1:])]


def mouthed(block: bytes, shapes: bytes) -> bytes:
    """block stretched to len(shapes) lip frames, its mouth keyed to those shapes in the set block's mouth uses."""
    tracks = _tracks(retimed(block, len(shapes)))
    tracks[MOUTH] = mouth(shapes, _set(block))
    return _block(block, len(shapes), tracks)


@dataclass(frozen=True)
class Speech:
    """A line's speech, as 16-bit little-endian mono samples at the native LIP_SPEECH_RATE (its sound) and at
    PHONE_RATE (its phones), and the English it says, or None when that is not known."""
    sound: bytes
    phones: bytes
    text: str | None


def learned_shapes(known: dict[int, tuple[Speech, bytes]], lines: dict[int, tuple[Speech, int]],
                   listener: phones.Listener) -> dict[int, bytes]:
    """Per line in lines (speech, lip frames), its shapes, learned from known (speech, a block keyed for it), the
    phones of each from listener: aligned to its text, else, for a line in lines whose text is not known or does not
    align, heard with no words (and then those of the known lines heard the same way)."""
    every = {voice: speech for voice, (speech, _) in (known | lines).items()}
    aligned = listener.aligned({v: (s.phones, s.text) for v, s in every.items() if s.text is not None})
    unaligned = [voice for voice in lines if aligned.get(voice) is None]
    heard = listener.heard({v: every[v].phones for v in sorted(set(known) | set(unaligned))}) if unaligned else {}

    def contexts(voice: int, frames: int) -> tuple[bytes | None, bytes | None]:
        return tuple(None if (found := which.get(voice)) is None else phones.frame_phones(found, frames)
                     for which in (aligned, heard))

    found = native.module.lip_shapes(
        [(speech.sound, labels, *contexts(voice, len(labels)))
         for voice, (speech, block) in sorted(known.items()) for labels in [shapes(block)]],
        [(speech.sound, n, *contexts(voice, n)) for voice, (speech, n) in sorted(lines.items())], SILENCE)
    return dict(zip(sorted(lines), found, strict=True))


def clip_frames(clip: bytes) -> int:
    ogg = parse_kovs_record(clip, verify_checksums=False)[2]
    return round(ogg.sample_count * FRAMES_PER_SECOND / ogg.sample_rate)


def stock_lips(events: list[tuple[int, bytes]]) -> dict[int, bytes]:
    """The first stock block of each voice id, from (voice base, event) pairs."""
    found: dict[int, bytes] = {}
    for base, data in events:
        for index, blocks in lip_blocks(data).items():
            found.setdefault(base + index, blocks[0])
    return found


def donor_lips(events, order: str, base: int, limit: int) -> dict[int, list[bytes]]:
    """Donor blocks by the voice record their line plays: line index i plays base + i below limit, in any event."""
    found: dict[int, list[bytes]] = {}
    for data in events:
        for index, blocks in lip_blocks(data, order).items():
            if index < limit:
                found.setdefault(base + index, []).extend(blocks)
    return found


def x360_fits(block: bytes, clip: int) -> bool:
    """Whether a WO2 X360 block was made for a clip of clip lip frames: its blocks run the whole clip."""
    return abs(frames(block) - clip) <= 4


def wo1_fits(block: bytes, clip: int) -> bool:
    """x360_fits for a WO1 X360 block, which ends with the speech, up to 0.8 s before the clip does."""
    return -4 <= clip - frames(block) <= 24


Donors = dict[str, tuple[dict[int, int], dict[int, list[bytes]], Callable[[bytes, int], bool]]]


def own_blocks(clips: dict[int, bytes], sources: dict[int, str], stock: dict[int, bytes], donors: Donors,
               ) -> tuple[dict[int, bytes], dict[int, bytes]]:
    """(the block made for each clip, a face block for each other clip of an event line with a donor or stock block).

    donors maps a clip source to (voice id to donor record, donor blocks by record, fit test). The donor game
    plays those blocks with the very clip we install, so one that fits the clip is the line's own. Another clip's face
    is the donor's block, else the stock one.
    """
    own: dict[int, bytes] = {}
    faces: dict[int, bytes] = {}
    for voice in sorted(clips):
        mapping, blocks, fits = donors[sources[voice]]
        theirs = blocks.get(mapping.get(voice), [])
        frames = clip_frames(clips[voice]) if theirs else 0
        if matched := [b for b in theirs if fits(b, frames)]:
            own[voice] = matched[0]
        elif theirs or voice in stock:
            faces[voice] = (theirs or [stock[voice]])[0]
    return own, faces


def english_lips(clips: dict[int, bytes], sources: dict[int, str], stock: dict[int, bytes], donors: Donors,
                 decode: Callable[[dict[int, bytes], int], dict[int, bytes]], texts: dict[int, str],
                 listener: phones.Listener) -> tuple[dict[int, bytes], dict[str, int]]:
    """One lip block per English voice id of an event line: the block made for its clip (own_blocks), else its face
    block stretched to the clip with a mouth from learned_shapes, learned from the clips that have their own block.
    decode(clips, rate) gives clips' speech as 16-bit mono samples at rate; texts holds the English a clip says, where
    it is known; listener gives their phones."""
    own, faces = own_blocks(clips, sources, stock, donors)
    if not faces:
        return own, {"donor": len(own), "generated": 0}
    if not hasattr(native.module, "LIP_SPEECH_RATE"):
        raise RuntimeError("the mouths need the wozmod-native package (uv sync --extra native)")
    wanted = OnDemand(sorted(own | faces), clips.__getitem__)
    sound, heard = decode(wanted, native.module.LIP_SPEECH_RATE), decode(wanted, native.module.PHONE_RATE)
    speech = {voice: Speech(sound[voice], heard[voice], texts.get(voice)) for voice in wanted}
    found = learned_shapes({voice: (speech[voice], block) for voice, block in own.items()},
                           {voice: (speech[voice], clip_frames(clips[voice])) for voice in faces}, listener)
    generated = {voice: mouthed(face, found[voice]) for voice, face in faces.items()}
    return own | generated, {"donor": len(own), "generated": len(generated)}


def lip_bank(blocks: dict[int, bytes]) -> bytes:
    """u32 id count, then (u32 offset, u32 size) per voice id, then the blocks; size 0 keeps the stock block."""
    table, body = bytearray(4 + 8 * STOCK_VOICE_IDS), bytearray()
    struct.pack_into("<I", table, 0, STOCK_VOICE_IDS)
    for voice, block in sorted(blocks.items()):
        struct.pack_into("<II", table, 4 + 8 * voice, len(table) + len(body), len(block))
        body += block
    return bytes(table + body)
