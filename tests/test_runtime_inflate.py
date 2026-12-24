"""The runtime's DEFLATE decoder (inflate.h) against zlib, the format's reference decoder."""

from __future__ import annotations

import ctypes
import random
import zlib

import pytest

GLUE = r"""
#define _GNU_SOURCE
#include <string.h>
#include <sys/mman.h>
#include "inflate.h"
enum { ROOM = 1 << 20, PAGE = 4096 };
static uint8_t *fenced(void)
{
    static uint8_t *room[2];
    static int turn;
    turn ^= 1;
    if (!room[turn]) {
        room[turn] = mmap(0, ROOM + PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        mprotect(room[turn] + ROOM, PAGE, PROT_NONE);
    }
    return room[turn] + ROOM;
}
/* The input and the output each end at a page that faults. */
int inflate_fenced(const uint8_t *src, uint32_t src_len, uint8_t *dst, uint32_t dst_len)
{
    uint8_t *in = fenced() - src_len, *out = fenced() - dst_len;
    int ok;
    memcpy(in, src, src_len);
    ok = inflate_raw(in, src_len, out, dst_len);
    memcpy(dst, out, dst_len);
    return ok;
}
"""


@pytest.fixture(scope="module")
def inflate(c_library):
    run = c_library("inflate", GLUE).inflate_fenced
    run.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32]

    def decode(stream: bytes, size: int) -> bytes | None:
        out = ctypes.create_string_buffer(size + 1)
        return out.raw[:size] if run(stream, len(stream), out, size) else None

    return decode


def _reference(stream: bytes, size: int) -> bytes | None:
    decoder = zlib.decompressobj(wbits=-15)
    try:
        out = decoder.decompress(stream)
    except zlib.error:
        return None
    return out if decoder.eof and len(out) == size else None


def _contents(rng: random.Random) -> dict[str, bytes]:
    """What each names drives a path of its own: skewed data needs codes longer than either lookup table's index, each
    short period repeats bytes that the same match has just written, and far copies need every distance bit."""
    fibonacci = [1, 1]
    while len(fibonacci) < 22:
        fibonacci.append(fibonacci[-1] + fibonacci[-2])
    skewed = [value for value, times in enumerate(fibonacci) for _ in range(times)]
    rng.shuffle(skewed)
    far = rng.randbytes(33000)
    blocks = [rng.randbytes(16) for _ in range(40)]
    near_end = {f"a copy {tail} bytes before the end": far[:100] + far[80:97] + far[200:200 + tail] for tail in range(20)}
    return near_end | {
        "empty": b"", "one byte": b"\x07", "noise": rng.randbytes(70000), "zeros": bytes(70000), "skewed": bytes(skewed),
        "far copies": far + b"".join(far[at:at + rng.randrange(3, 300)] for at in rng.sample(range(32000), 400)),
        "texture blocks": b"".join(rng.choice(blocks) for _ in range(4000)),
        "short periods": b"".join((rng.randbytes(period) * 300)[:rng.randrange(1, 600)] for period in range(1, 40)),
    }


def _compressed(rng: random.Random) -> list[tuple[str, bytes, int]]:
    streams = []
    for name, data in _contents(rng).items():
        for level, strategy in ((0, zlib.Z_DEFAULT_STRATEGY), (1, zlib.Z_DEFAULT_STRATEGY), (9, zlib.Z_DEFAULT_STRATEGY),
                                (6, zlib.Z_FIXED), (6, zlib.Z_HUFFMAN_ONLY), (6, zlib.Z_RLE)):
            packer = zlib.compressobj(level, zlib.DEFLATED, -15, 8, strategy)
            half = len(data) // 2
            stream = packer.compress(data[:half]) + packer.flush(zlib.Z_FULL_FLUSH) + packer.compress(data[half:]) + packer.flush()
            streams.append((f"{name}, level {level}, strategy {strategy}", stream, len(data)))
    return streams


def test_every_kind_of_stream_decodes_as_zlib_does(inflate):
    """Bugs: a code longer than the lookup table, a pair of literals, a match that overlaps itself or a refill at the end
    of the input gives a wrong byte, or one is read or written past a buffer's end (a fault)."""
    wrong = []
    for name, stream, size in _compressed(random.Random(1)):
        expected = _reference(stream, size)
        assert expected is not None, name
        wrong += [f"{name}: {what}" for what, got, want in (
            ("whole", inflate(stream, size), expected), ("followed by more input", inflate(stream + b"\xff" * 9, size), expected),
            ("room for a byte less", inflate(stream, max(size - 1, 0)), None if size else expected),
            ("room for a byte more", inflate(stream, size + 1), None)) if got != want]
    assert not wrong


def test_damaged_streams_are_refused_where_zlib_refuses_them(inflate):
    """Bugs: input that ends early decodes as if zeros followed, a copy reaches back before the output, or a code with
    unused or too many lengths is taken. zlib decides which damage still makes a stream."""
    rng = random.Random(2)
    wrong, accepted = [], 0
    for name, stream, size in _compressed(rng):
        if len(stream) > 3000:
            head = zlib.compressobj(6, zlib.DEFLATED, -15)
            data = _reference(stream, size)[:2000]
            stream, size = head.compress(data) + head.flush(), len(data)
        damaged = [stream[:cut] for cut in {rng.randrange(len(stream)) for _ in range(40)} | {len(stream) - 1}]
        for _ in range(250):
            flipped = bytearray(stream)
            for _ in range(rng.randrange(1, 3)):
                flipped[min(int(rng.expovariate(1 / 40)), len(stream) - 1)] ^= 1 << rng.randrange(8)
            damaged.append(bytes(flipped))
        for i, bad in enumerate(damaged):
            expected = _reference(bad, size)
            accepted += expected is not None
            if inflate(bad, size) != expected:
                wrong.append(f"{name}: {i}")
    assert not wrong
    assert accepted > 100


def _codes(lens: list[int]) -> dict[int, str]:
    """Each symbol's code, as RFC 1951 section 3.2.2 numbers them."""
    codes, code = {}, 0
    for length in range(1, 16):
        code <<= 1
        for symbol, own in enumerate(lens):
            if own == length:
                codes[symbol] = f"{code:0{length}b}"[-length:]
                code += 1
    return codes


def _dynamic(literals: list[int], distances: list[int], body: str, repeat: int | None = None) -> bytes:
    """A last block with these code lengths, then body, bits in stream order. repeat: the place of three lengths given
    as three times the length before them."""
    def number(value: int, bits: int) -> str:
        return f"{value:0{bits}b}"[::-1]

    order = [16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15]
    header = [4] * 13 + [5] * 6
    codes = _codes(header)
    bits = (number(1, 1) + number(2, 2) + number(len(literals) - 257, 5) + number(len(distances) - 1, 5) + number(15, 4)
            + "".join(number(header[symbol], 3) for symbol in order)
            + "".join(codes[16] + "00" if place == repeat else codes[length]
                      for place, length in enumerate(literals + distances) if repeat is None or place - repeat not in (1, 2))
            + body)
    return int(bits[::-1], 2).to_bytes(len(bits) // 8 + 1, "little")


def test_code_lengths_no_compressor_writes_decode_as_in_zlib(inflate):
    """Bugs: a copy whose codes and extra bits take 48 bits, or 20 at the end of the input, runs out of bits, a 15-bit
    code is unknown, a header whose last lengths are a repeat is refused, or one that breaks a rule is taken (too many
    codes, unused ones, a repeat of nothing, more symbols than exist)."""
    chain = list(range(1, 15))
    literals, distances = chain + [0] * 242 + [15] + [0] * 27 + [15], chain + [0] * 14 + [15, 15]
    lit, dist = _codes(literals), _codes(distances)
    far = "".join(lit[literal] + lit[284] + f"{extra % 31:05b}" + dist[29] + f"{extra * 37 % 8192:013b}"
                  for extra in range(1, 200) for literal in [extra % 14])
    noise = random.Random(3).randbytes(33000)
    before = b"\0" + len(noise).to_bytes(2, "little") + (len(noise) ^ 0xFFFF).to_bytes(2, "little") + noise
    end = [0] * 256
    two = [1] + [0] * 255 + [1]
    ends = [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15] + [0] * 242 + [1] + [0] * 27 + [15]
    length = _codes(ends)
    streams = {
        f"a long length code in the last bytes, after {count} literals": _dynamic(
            ends, [1, 1], length[1] * count + length[284] + "11110" + "0" + length[256]) for count in range(1, 9)
    } | {
        "far copies in the longest codes": before + _dynamic(literals, distances, far + lit[256]),
        "a repeat up to the last length": _dynamic(two, [2, 2, 2, 2], "1", repeat=258),
        "one distance code of one bit": _dynamic(two, [1], "1"),
        "no distance code": _dynamic(two, [0], "1"),
        "only an end": _dynamic([*end, 1], [0], "0"),
        "an end of two bits": _dynamic([*end, 2], [0], "00"),
        "a gap in the literals": _dynamic([2] + [0] * 255 + [1], [0], "0"),
        "too many literals": _dynamic([1, 1] + [0] * 254 + [1], [0], "0"),
        "a gap in the distances": _dynamic(two, [2, 2, 2], "1"),
        "too many distances": _dynamic(two, [1, 1, 1], "1"),
        "287 literals": _dynamic(two + [0] * 30, [0], "1"),
        "31 distances": _dynamic(two, [0] * 31, "1"),
        "a repeat of nothing": _dynamic([0] * 3 + [1] + [0] * 252 + [1], [0], "1", repeat=0),
    }
    wrong, taken = [], set()
    for name, stream in streams.items():
        decoder = zlib.decompressobj(wbits=-15)
        try:
            size = len(decoder.decompress(stream))
        except zlib.error:
            size = 0
        expected = _reference(stream, size)
        if expected is not None:
            taken.add(name)
        if inflate(stream, size) != expected:
            wrong.append(name)
    assert not wrong
    assert taken == set(list(streams)[:13])
