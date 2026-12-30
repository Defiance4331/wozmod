"""Exercise the installer and the DLL against the same action and equipment records."""

import ctypes
import json
import os
import struct
from pathlib import Path

import pytest

from wozmod.art import musou
from wozmod.formats.linkdata import archive
from wozmod.runtime.musou import grip_index


def sample():
    clip = bytearray(208)
    clip[:4] = b"_A1G"
    struct.pack_into("<I", clip, 8, len(clip) // 16)
    struct.pack_into("<f", clip, 16, 1)
    struct.pack_into("<I", clip, 32, 1)
    struct.pack_into("<HHII", clip, 48, 1, 33, 33, 1)
    struct.pack_into("<I", clip, 64, 2)
    for j in range(4):
        struct.pack_into("<II", clip, 68 + 8 * j, 1, 3)
    struct.pack_into("<5f", clip, 112, 2, 0, 0, 3, 1)
    bank = bytearray(44) + clip + bytes(48) + bytearray(16 + 36 * 200)
    struct.pack_into("<4I", bank, 4, 32, 252, 268, 300)
    struct.pack_into("<3I", bank, 32, 2, 12, 12)
    for action in (197, 199):
        struct.pack_into("<HH", bank, 316 + 36 * action, action, 1)
    model = bytearray(64 + 80 * 48)
    struct.pack_into("<III", model, 12, 32, 0, 1)
    model[32:36] = b"SM1G"
    struct.pack_into("<I", model, 44, 32)
    struct.pack_into("<f", model, 64 + 33 * 48 + 32, 12)
    return bytes(bank), bytes(model), bytes(clip)


def test_installer_preserves_aliases_and_actions_and_resamples_in_local_time():
    bank, model, clip = sample()
    unit = musou.SCALE
    zero = [0] * 4
    adjusted = [0, zero, [0, 0, 0, unit]]
    added = [1, [0, 0, 0, -2 * unit]]
    recipe = dict(
        action=199,
        source=1,
        first=2,
        grids=[[unit // 2, -1], [-1]],
        fits=[
            {"33": [adjusted, None, None, None, added, added, added]},
            {"33": [None, 330, None, None]},
        ],
    )
    out = musou.rebuild(bank, model, recipe)
    assert musou.clip_data(out, 0) == musou.clip_data(out, 1) == clip
    assert musou.word(out, 32) == 4
    assert musou.word(out, 36) == musou.word(out, 40)
    for p in (8, 12, 16):
        assert out[musou.word(out, p) :] == bank[musou.word(bank, p) :]
    curves = musou.tracks(musou.clip_data(out, 2))[33]
    assert curves[0] == ([(0.25, 0, 0, 3), (0.25, 0.75, 0.75, 4.25)], (0.5, 1))
    assert curves[4] == ([(0, 0, 0, 10)], (1,))
    assert musou.tracks(musou.clip_data(out, 3))[33][1] == curves[1]
    with pytest.raises(ValueError, match="source"):
        musou.rebuild(bank, model, dict(recipe, source=0))


def test_follow_up_uses_its_own_source_and_preserves_shared_actions():
    bank, model, clip = sample()
    follow = dict(action=197, source=1, grids=[], fits=[{}])
    recipe = dict(follow, action=199, first=2, follow=follow)
    result = musou.rebuild(bank, model, recipe)
    assert musou.word(result, 32) == 4
    assert musou.tracks(musou.clip_data(result, 3)) == musou.tracks(clip)
    assert result[musou.word(result, 16):] == bank[musou.word(bank, 16):]
    with pytest.raises(ValueError, match="opening fits"):
        musou.rebuild(bank, model, dict(recipe, fits=[{}, {}]))
    with pytest.raises(ValueError, match="source"):
        musou.rebuild(bank, model, dict(recipe, follow=dict(follow, source=0)))


def test_equipment_dispatch_matches_every_recipe_and_no_other_action(c_library):
    dll = c_library(
        "musou",
        grip_index()
        + """
#include "musou.h"
unsigned int select_clip(unsigned int who, unsigned int act, unsigned char *parts, int closeup) {
    if (!grip_entry(grip_roster[who].key)) return 0;
    return grip_clip(&grip_roster[who], act, parts, closeup);
}
""",
    )
    index = json.loads((musou.RECIPES / "index.json").read_text(encoding="utf-8"))
    assert len(index) == 88
    seen = set()
    for name, (w, key, action, first, choices) in index.items():
        recipe = json.loads((musou.RECIPES / name).read_text(encoding="utf-8"))
        assert (key, action, first) == (
            recipe["bank"],
            recipe["action"],
            recipe["first"],
        )
        assert {i for t, i, p in choices} == set(
            range(first, first + len(recipe["fits"]))
        )
        for tier, clip, attachments in choices:
            parts = ctypes.create_string_buffer(192 * 4)
            for j, (model, socket) in enumerate(attachments):
                struct.pack_into("<IH3xB", parts, j * 192, 1, model, socket)
            assert dll.select_clip(w, action, parts, 0) == clip
            assert not dll.select_clip(w, action - 2, parts, 1)
            assert not dll.select_clip(w, 216, parts, 0)
            assert dll.select_clip(w, 216, parts, 1) == (clip + 4 if w in (52, 56, 64) else 0)
            parts[9] = 255
            assert not dll.select_clip(w, 216, parts, 1)
            assert not dll.select_clip(w, action, parts, 0)
            seen.add((w, tier))
    assert len(seen) == 350


def test_packed_recipes_round_trip_exact_integers_and_reject_truncation(tmp_path):
    """Bug: spline prediction or byte transposition alters a coefficient, drops a follow-up fit, or accepts
    truncated packed data."""
    sample_recipes = {
        "01.json": {
            "bank": 100, "model": 200, "action": 199, "source": 1, "first": 2,
            "grids": [[500_000_000, -1]],
            "fits": [
                {"27": [[0, [63651, -1729859, 7848594, -7912219], [96743, -1535127, 4583515, -1729977]], None, 330]},
                {"27": [[0, [-92250614512095, 685027113594776, 0, -1], [0, 0, 0, 0]]]},
            ],
            "follow": {
                "action": 197, "source": 3, "grids": [[-1]],
                "fits": [{"33": [[0, [1, -2, 3, -4]]]}],
            },
        },
    }
    packed = musou.pack_recipes(sample_recipes)
    assert musou.unpack_recipes(packed) == sample_recipes
    folder = tmp_path / "musou"
    folder.mkdir()
    (folder / "index.json").write_text(json.dumps({"01.json": []}), encoding="utf-8")
    (folder / Path(musou.PACKED).name).write_bytes(packed)
    assert musou.load_recipes(folder) == sample_recipes
    with pytest.raises(ValueError):
        musou.unpack_recipes(musou.zstd.compress(b"BAD!"))
    raw = musou.zstd.decompress(packed)
    with pytest.raises(ValueError, match="Truncated"):
        musou.unpack_recipes(musou.zstd.compress(raw[:-1]))


@pytest.mark.skipif(os.environ.get("WOZMOD_ART_COMPOSE") != "1", reason="set WOZMOD_ART_COMPOSE=1 for the installed art build")
def test_installed_grips_extend_only_the_animation_directory(tmp_path, built):
    """Unused clips and duplicate offsets stay intact."""
    game = Path(os.environ.get("WOZMOD_GAME", ""))
    if not (game / "LINKDATA1.BIN").is_file():
        pytest.skip("set WOZMOD_GAME")
    stock = archive(game / "LINKDATA1")
    entries = built("art", tmp_path) / "out/wozmod/entries"
    index = json.loads((musou.RECIPES / "index.json").read_text(encoding="utf-8"))
    for slot, key, action, first, choices in index.values():
        original = stock[key]
        bank = (entries / f"{key}.bin").read_bytes()
        base = musou.word(original, 4)
        count = musou.word(bank, base)
        assert first == musou.word(original, base)
        assert count == max(clip for _, clip, _ in choices) + 1 + (4 if slot in (52, 56, 64) else 0)
        for pos in range(base + 4, base + 4 + 4 * first, 4):
            assert musou.word(bank, pos) == musou.word(original, pos) + 4 * (count - first)
        end = base + musou.word(bank, base + 4 + 4 * first)
        assert bank[base + 4 + 4 * count : end] == original[base + 4 + 4 * first : musou.word(original, 8)]
        for pos in (8, 12, 16):
            assert bank[musou.word(bank, pos) :] == original[musou.word(original, pos) :]
        for i in range(first, count):
            fitted = musou.tracks(musou.clip_data(bank, i))
            assert fitted, (slot, i)
            if slot == 42:
                source = musou.word(original, 16) + 18 + 36 * action
                stock_clip = struct.unpack_from("<H", original, source)[0]
                assert_cao_pi_blades(musou.tracks(musou.clip_data(original, stock_clip))[39], fitted[39])


def assert_cao_pi_blades(stock, fitted):
    """The second sword is relative to the first. Keep the hilt join until the split and the entire turn."""
    assert fitted[:4] == stock[:4]
    for axis, (values, ends) in enumerate(fitted[4:], 4):
        start = 0
        for coefficients, end in zip(values, ends, strict=True):
            if start >= 2 / 60:
                break
            assert coefficients == pytest.approx(musou.basis(stock[axis], 0, start, end), abs=1e-5)
            start = end
