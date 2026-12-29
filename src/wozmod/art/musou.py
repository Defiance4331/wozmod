"""Apply authored grip corrections to private copies of True Musou clips.

All offsets in a G1A track are in 16-byte units. A curve stores the cubic
coefficients of each interval followed by their end times. Each interval
uses its own local clock from 0 to 1. Corrections use that same basis,
relative to the PC curve (or to the bind pose for an absent channel).
"""

from __future__ import annotations

import json
import struct
from bisect import bisect_right
from pathlib import Path

from wozmod import game_files, resources

SCALE = 10**10
RECIPES = resources.root() / "data/art/musou"
Curve = tuple[list[tuple[float, ...]], tuple[float, ...]]


def word(data: bytes, at: int) -> int:
    return struct.unpack_from("<I", data, at)[0]


def clip_data(bank: bytes, index: int) -> bytes:
    directory = word(bank, 4)
    if not 0 <= index < word(bank, directory):
        raise ValueError("Missing True Musou source clip")
    at = directory + word(bank, directory + 4 + index * 4)
    end = at + 16 * word(bank, at + 8)
    if bank[at : at + 4] != b"_A1G" or not at < end <= word(bank, 8):
        raise ValueError("Invalid True Musou clip bounds")
    return bank[at:end]


def tracks(clip: bytes) -> dict[int, list[Curve]]:
    base = 32 + word(clip, 32) * 16
    result = {}
    for i in range(word(clip, base) & 65535):
        bone, offset = struct.unpack_from("<II", clip, base + 4 + 8 * i)
        at = base + offset * 16
        count = {2: 4, 4: 7}[word(clip, at)]
        curves = []
        for j in range(count):
            n, pos = struct.unpack_from("<II", clip, at + 4 + 8 * j)
            start = at + pos * 16
            values = list(struct.iter_unpack("<4f", clip[start : start + 16 * n]))
            ends = struct.unpack_from(f"<{n}f", clip, start + 16 * n)
            curves.append((values, ends))
        result[bone] = curves
    return result


def basis(curve: Curve | None, bind: float, start: float, end: float):
    """Express the stock polynomial at start in the clock of the fitted segment."""
    if curve is None:
        return 0, 0, 0, bind
    values, ends = curve
    i = bisect_right(ends, start)
    if i == len(ends):
        return 0, 0, 0, sum(values[-1])
    a, b, c, d = values[i]
    left = ends[i - 1] if i else 0
    span = ends[i] - left
    u = (start - left) / span
    h = (end - start) / span
    return (
        a * h**3,
        (3 * a * u + b) * h * h,
        ((3 * a * u + 2 * b) * u + c) * h,
        ((a * u + b) * u + c) * u + d,
    )


def bind_pose(model: bytes) -> list[tuple[float, ...]]:
    p = word(model, 12)
    for _ in range(word(model, 20)):
        if model[p : p + 4] == b"SM1G":
            start = p + word(model, p + 12)
            return [
                struct.unpack_from("<7f", model, start + 48 * i + 16) for i in range(80)
            ]
        p += word(model, p + 8)
    raise ValueError("Missing officer skeleton")


def encode(source: bytes, poses: dict[int, list[Curve]]) -> bytes:
    base = 32 + 16 * word(source, 32)
    data = bytearray(source[:base])
    data.extend(struct.pack("<HH", len(poses), max(poses)))
    data.extend(bytes(8 * len(poses)))
    data.extend(bytes(-len(data) % 16))
    records = []
    for i, (bone, curves) in enumerate(sorted(poses.items())):
        at = len(data)
        struct.pack_into("<II", data, base + 4 + i * 8, bone, (at - base) // 16)
        data.extend(bytes({4: 48, 7: 64}[len(curves)]))
        struct.pack_into("<I", data, at, 2 if len(curves) == 4 else 4)
        records.append((at, curves))
    struct.pack_into("<I", data, 20, len(data) // 16)
    shared = {}
    for at, curves in records:
        for j, (values, ends) in enumerate(curves):
            raw = b"".join(struct.pack("<4f", *v) for v in values) + struct.pack(
                f"<{len(ends)}f", *ends
            )
            if raw not in shared:
                shared[raw] = len(data)
                data.extend(raw)
                data.extend(bytes(-len(data) % 16))
            struct.pack_into(
                "<II", data, at + 4 + j * 8, len(ends), (shared[raw] - at) // 16
            )
    struct.pack_into("<I", data, 8, len(data) // 16)
    return bytes(data)


def fit(source, old, rest, grids, corrections):
    poses = old.copy()
    for bone, changes in corrections.items():
        bone = int(bone)
        curves = list(old.get(bone, ()))
        for axis, rule in enumerate(changes):
            if rule is None:
                continue
            if isinstance(rule, int):
                curve = old[rule // 10][rule % 10]
            else:
                grid, *adjustments = rule
                ends = grids[grid]
                stock = curves[axis] if axis < len(curves) else None
                values = []
                start = 0
                for stop, offset in zip(ends, adjustments, strict=True):
                    coefficients = basis(stock, rest[bone][axis], start, stop)
                    values.append(
                        tuple(
                            v + delta / SCALE
                            for v, delta in zip(coefficients, offset, strict=True)
                        )
                    )
                    start = stop
                curve = values, ends
            curves[axis : axis + 1] = [curve]
        poses[bone] = curves
    return encode(source, poses)


def append_clips(bank: bytes, clips: list[bytes]) -> bytes:
    """Extend the officer's first directory without touching any action or existing animation."""
    base, limit = word(bank, 4), word(bank, 8)
    n = word(bank, base)
    first = base + 4 + n * 4
    extra = len(clips) * 4
    if n + len(clips) > 256 or word(bank, base + 4) != first - base:
        raise ValueError("Unexpected officer animation directory")
    result = bytearray(bank[:first]) + bytes(extra) + bank[first:limit]
    struct.pack_into("<I", result, base, n + len(clips))
    for i in range(n):
        at = base + 4 + i * 4
        struct.pack_into("<I", result, at, word(bank, at) + extra)
    for i, clip in enumerate(clips):
        struct.pack_into("<I", result, first + i * 4, len(result) - base)
        result.extend(clip)
    growth = len(result) - limit
    result.extend(bank[limit:])
    for at in (8, 12, 16):
        struct.pack_into("<I", result, at, word(bank, at) + growth)
    return bytes(result)


def fitted_clips(bank: bytes, model: bytes, recipe: dict) -> list[bytes]:
    action = word(bank, 16) + 16 + 36 * recipe["action"]
    if struct.unpack_from(
        "<HH", bank, action
    ) != (recipe["action"], recipe["source"]):
        raise ValueError("True Musou action does not match its source")
    source = clip_data(bank, recipe["source"])
    rest = bind_pose(model)
    old = tracks(source)
    duration = struct.unpack_from("<f", source, 16)[0]
    knots = sorted(
        {end for curves in old.values() for _, ends in curves for end in ends}
    )
    grids = [
        tuple(
            knots[-v - 1]
            if v < 0
            else struct.unpack("<f", struct.pack("<f", v * duration / SCALE))[0]
            for v in grid
        )
        for grid in recipe["grids"]
    ]
    return [fit(source, old, rest, grids, correction) for correction in recipe["fits"]]


def rebuild(bank: bytes, model: bytes, recipe: dict) -> bytes:
    if word(bank, word(bank, 4)) != recipe["first"]:
        raise ValueError("True Musou directory does not match its source")
    clips = fitted_clips(bank, model, recipe)
    if follow := recipe.get("follow"):
        if len(follow["fits"]) != len(clips):
            raise ValueError("True Musou follow-up must match the opening fits")
        clips.extend(fitted_clips(bank, model, follow))
    return append_clips(bank, clips)


def build(game: Path, entries: Path) -> None:
    stock = game_files.archive(game / "LINKDATA1")
    for name in json.loads((RECIPES / "index.json").read_text(encoding="utf-8")):
        recipe = json.loads((RECIPES / name).read_text(encoding="utf-8"))
        key = recipe["bank"]
        result = rebuild(stock[key], stock[recipe["model"]], recipe)
        with (entries / f"{key}.bin").open("xb") as f:
            f.write(result)
