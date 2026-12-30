from __future__ import annotations

import hashlib
import json
import zipfile
from contextlib import nullcontext

import pytest
from PIL import Image

from wozmod.art import bundle
from wozmod.art.bundle import read_bundle, write_bundle


RECIPE_SHA256 = "1" * 64
OUTLINES = b'{"glyphs":{}}'


def layers():
    mask = Image.new("L", (3, 2))
    mask.putdata([0, 17, 255, 31, 89, 143])
    color = Image.new("RGBA", (2, 1))
    color.putdata([(3, 5, 7, 11), (13, 17, 19, 23)])
    return {"mask/full": (mask, {"advance": 4.25, "origin": [-2, 3]}),
            "label/squish": (color, {"height": 1})}


def test_failed_write_leaves_the_old_bundle_whole_for_a_reader(tmp_path, monkeypatch):
    path = tmp_path / "bundle.zip"
    write_bundle(path, layers(), RECIPE_SHA256, outlines=OUTLINES)
    before = path.read_bytes()
    members = iter(range(2))
    original = bundle._zip_member
    monkeypatch.setattr(bundle, "_zip_member", lambda name: original(name) if next(members, None) is not None
                        else (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        write_bundle(path, layers(), RECIPE_SHA256, outlines=OUTLINES)
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["bundle.zip"]


def test_bundle_round_trip_cannot_drop_edge_pixels_or_layer_metrics(tmp_path):
    first = tmp_path / "bundle.zip"
    write_bundle(first, layers(), RECIPE_SHA256, outlines=OUTLINES)
    restored, outlines = read_bundle(first, RECIPE_SHA256)
    assert outlines == OUTLINES
    actual = {key: (image.mode, image.size, list(image.get_flattened_data()), metrics)
              for key, (image, metrics) in restored.items()}
    assert actual == {
        "mask/full": ("L", (3, 2), [0, 17, 255, 31, 89, 143],
                      {"advance": 4.25, "origin": [-2, 3]}),
        "label/squish": ("RGBA", (2, 1), [(3, 5, 7, 11), (13, 17, 19, 23)], {"height": 1}),
    }
    with zipfile.ZipFile(first) as archive:
        mask_sha = hashlib.sha256(layers()["mask/full"][0].tobytes()).hexdigest()
        color_sha = hashlib.sha256(layers()["label/squish"][0].tobytes()).hexdigest()
        assert set(archive.namelist()) == {
            "index.json", "glyph-outlines.json",
            f"layers/{mask_sha}.raw",
            f"layers/{color_sha}.raw",
        }


def test_bundle_deduplicates_identical_layers_and_trims_transparent_borders_losslessly(tmp_path):
    """Bug: duplicate pixel payloads are stored twice, or trimming drops edge pixels, alters nonzero RGB under
    transparent borders, or corrupts uniform layers."""
    padded = Image.new("RGBA", (8, 6), (105, 40, 41, 0))
    padded.putpixel((3, 2), (10, 20, 30, 255))
    padded.putpixel((5, 4), (40, 50, 60, 128))
    blank = Image.new("RGBA", (4, 3), (2, 0, 33, 0))
    path = tmp_path / "bundle.zip"
    write_bundle(path, {
        "a": (padded, {"n": 1}),
        "b": (padded.copy(), {"n": 2}),
        "blank": (blank, {"n": 3}),
    }, RECIPE_SHA256, outlines=OUTLINES)
    with zipfile.ZipFile(path) as archive:
        raw_members = [n for n in archive.namelist() if n.startswith("layers/")]
        assert len(raw_members) == 2
        cropped_len = 3 * 3 * 4
        assert sorted(archive.getinfo(n).file_size for n in raw_members) == [0, cropped_len]
    restored, _ = read_bundle(path, RECIPE_SHA256)
    assert restored["a"][0].tobytes() == padded.tobytes()
    assert restored["b"][0].tobytes() == padded.tobytes()
    assert restored["blank"][0].tobytes() == blank.tobytes()
    assert restored["a"][1] == {"n": 1} and restored["b"][1] == {"n": 2}


def test_bundle_bytes_cannot_change_with_layer_input_order(tmp_path):
    first, second = tmp_path / "first.zip", tmp_path / "second.zip"
    original = layers()
    write_bundle(first, original, RECIPE_SHA256, outlines=OUTLINES)
    write_bundle(second, dict(reversed(list(original.items()))), RECIPE_SHA256, outlines=OUTLINES)
    assert first.read_bytes() == second.read_bytes()


def test_parallel_lzma_bundle_matches_stdlib_zipfile_bytes_across_worker_counts(tmp_path):
    """Bug: parallel ZIP_LZMA assembly writes wrong headers, CRC or sizes, or varies with worker count, breaking ZIP
    readers or the pinned lettering.zip digest."""
    serial, parallel, reference = tmp_path / "serial.zip", tmp_path / "parallel.zip", tmp_path / "reference.zip"
    data = layers()
    write_bundle(serial, data, RECIPE_SHA256, outlines=OUTLINES, jobs=1)
    write_bundle(parallel, data, RECIPE_SHA256, outlines=OUTLINES, jobs=4)
    with zipfile.ZipFile(serial) as source, zipfile.ZipFile(reference, "w") as target:
        for name in source.namelist():
            target.writestr(bundle._zip_member(name), source.read(name))
    expected = reference.read_bytes()
    assert serial.read_bytes() == expected
    assert parallel.read_bytes() == expected


@pytest.mark.parametrize("bug, message", [
    ("dropped_layer", "members do not match"),
    ("misnamed_layer", "misnamed layer"),
    ("wrong_layer_hash", "layer SHA-256 mismatch"),
    ("wrong_format_version", "format version"),
    ("wrong_recipe_identity", "recipe SHA-256 mismatch"),
    ("extra_layer", "members do not match"),
    ("duplicate_zip_member", "duplicate bundle member"),
    ("duplicate_logical_key", "duplicate layer key"),
    ("wrong_declared_mode", "mode or size mismatch"),
    ("wrong_declared_size", "mode or size mismatch"),
    ("box_outside_size", "invalid layer box"),
    ("truncated_layer", "mode or size mismatch"),
    ("missing_index", "missing bundle index"),
    ("duplicate_json_field", "duplicate JSON key"),
    ("boolean_format_version", "format version"),
    ("nonfinite_metric", "finite JSON values"),
    ("dropped_outlines", "members do not match"),
    ("wrong_outlines", "glyph outlines SHA-256 mismatch"),
])
def test_bundle_corruption_cannot_silently_ship_a_dropped_or_wrong_layer(tmp_path, bug, message):
    path = tmp_path / "bundle.zip"
    write_bundle(path, layers(), RECIPE_SHA256, outlines=OUTLINES)
    with zipfile.ZipFile(path) as archive:
        members = [(member.filename, archive.read(member)) for member in archive.infolist()]
    index = json.loads(members[0][1])
    row = index["layers"][0]
    if bug == "dropped_layer":
        members = [(name, data) for name, data in members if name != row["path"]]
    elif bug == "misnamed_layer":
        previous = row["path"]
        row["path"] = "layers/misnamed.raw"
        members = [(row["path"] if name == previous else name, data) for name, data in members]
    elif bug == "wrong_layer_hash":
        members = [(name, (data[:-1] + bytes([data[-1] ^ 1])) if name == row["path"] else data)
                   for name, data in members]
    elif bug == "wrong_format_version":
        index["format_version"] = 1
    elif bug == "wrong_recipe_identity":
        index["recipe_sha256"] = "2" * 64
    elif bug == "extra_layer":
        members.append(("layers/unlisted.raw", members[1][1]))
    elif bug == "duplicate_zip_member":
        members.append(members[1])
    elif bug == "duplicate_logical_key":
        index["layers"].append(row.copy())
    elif bug == "wrong_declared_mode":
        row["mode"] = "RGB"
        row["fill"] = row["fill"][:3]
    elif bug == "wrong_declared_size":
        row["size"][0] -= 1
        row["box"][2] -= 1
    elif bug == "box_outside_size":
        row["size"][0] -= 1
    elif bug == "truncated_layer":
        data = dict(members)[row["path"]][:-1]
        new_sha = hashlib.sha256(data).hexdigest()
        old_path = row["path"]
        row["sha256"] = new_sha
        row["path"] = f"layers/{new_sha}.raw"
        members = [(row["path"], data) if name == old_path else (name, payload) for name, payload in members]
    elif bug == "missing_index":
        members = members[1:]
    elif bug == "boolean_format_version":
        index["format_version"] = True
    elif bug == "nonfinite_metric":
        row["metrics"] = {"advance": float("nan")}
    elif bug == "dropped_outlines":
        members = [(name, data) for name, data in members if name != "glyph-outlines.json"]
    elif bug == "wrong_outlines":
        members = [(name, data + b" " if name == "glyph-outlines.json" else data) for name, data in members]
    payload = json.dumps(index).encode()
    if bug == "duplicate_json_field":
        payload = b'{"format_version":1,' + payload[1:]
    members = [(name, payload if name == "index.json" else data) for name, data in members]
    warning = pytest.warns(UserWarning, match="Duplicate name") if bug == "duplicate_zip_member" else nullcontext()
    with warning, zipfile.ZipFile(path, "w") as archive:
        for name, data in members:
            archive.writestr(name, data)
    with pytest.raises(ValueError, match=message):
        read_bundle(path, RECIPE_SHA256)


def test_metrics_only_layer_cannot_be_drawn_as_blank_pixels(tmp_path):
    """Bug: a layer shipped without pixels composes silently as a transparent image."""
    path = tmp_path / "bundle.zip"
    write_bundle(path, layers(), RECIPE_SHA256, frozenset({"mask/full"}), outlines=OUTLINES)
    restored, _ = read_bundle(path, RECIPE_SHA256)
    stub, metrics = restored["mask/full"]
    assert (stub.mode, stub.size, metrics) == ("L", (3, 2), {"advance": 4.25, "origin": [-2, 3]})
    with zipfile.ZipFile(path) as archive:
        assert len(archive.namelist()) == 3
    for read in (stub.getbbox, stub.tobytes, lambda: Image.new("L", (4, 4)).paste(stub, (0, 0))):
        with pytest.raises(ValueError, match="shipped without pixels"):
            read()
    assert list(restored["label/squish"][0].get_flattened_data()) == [(3, 5, 7, 11), (13, 17, 19, 23)]
