"""Read and write the rendered lettering layer bundle, with the glyph outlines the runtime draws game text from."""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

from PIL import Image, ImageChops
from PIL._util import DeferredError

from wozmod import native
from wozmod.atomic import replacing

FORMAT_VERSION = 5
OUTLINES = "glyph-outlines.json"
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_MODES = {"L", "LA", "RGB", "RGBA"}
_INDEX_FIELDS = {"format_version", "recipe_sha256", "outlines_sha256", "layers"}
_LAYER_FIELDS = {"key", "path", "sha256", "mode", "size", "box", "fill", "metrics"}


def _digest(value: object, name: str) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError(f"invalid {name} SHA-256")
    return value


class MetricsOnly(Image.Image):
    """A layer shipped without pixels: size and mode only, any pixel read fails."""

    def __init__(self, key: str, mode: str, size: tuple[int, int]) -> None:
        super().__init__()
        self._mode, self._size = mode, size
        self._im = DeferredError(ValueError(f"lettering layer {key} was shipped without pixels"))
        self._key = key

    def load(self):
        raise ValueError(f"lettering layer {self._key} was shipped without pixels")

    def copy(self) -> "MetricsOnly":
        return self


def _layer_path(digest: str) -> str:
    return f"layers/{digest}.raw"


def _json_bytes(value: object) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=True, allow_nan=False).encode("ascii")
    except (TypeError, ValueError) as error:
        raise ValueError("bundle metadata must contain finite JSON values") from error


def _metrics(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("layer metrics must be an object")
    def check_keys(item: object) -> None:
        if isinstance(item, dict):
            if any(not isinstance(key, str) for key in item):
                raise ValueError("layer metrics keys must be strings")
            for child in item.values():
                check_keys(child)
        elif isinstance(item, (list, tuple)):
            for child in item:
                check_keys(child)
    check_keys(value)
    return json.loads(_json_bytes(value))


def _zip_member(name: str) -> zipfile.ZipInfo:
    member = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    member.compress_type = zipfile.ZIP_LZMA
    member.create_system = 3
    member.external_attr = 0o100644 << 16
    return member


def write_bundle(path: str | Path, layers: dict[str, tuple[Image.Image, dict]],
                 recipe_sha256: str, metrics_only: frozenset[str] = frozenset(), *, outlines: bytes) -> None:
    """Write each layer's raw pixels (Image.tobytes), the glyph outlines and their checked index, deterministically;
    metrics_only keys get no pixels."""
    _digest(recipe_sha256, "recipe")
    if not isinstance(outlines, bytes) or not outlines:
        raise ValueError("the bundle needs the glyph outlines")
    if not isinstance(layers, dict) or any(not isinstance(key, str) or not key for key in layers):
        raise ValueError("layer keys must be nonempty strings")
    rows = []
    for key in sorted(layers):
        image, metrics = layers[key]
        if not isinstance(image, Image.Image) or image.mode not in _MODES:
            raise ValueError(f"unsupported layer image mode for {key}")
        if min(image.size) <= 0:
            raise ValueError(f"invalid layer image size for {key}")
        rows.append({"key": key, "path": None, "sha256": None, "mode": image.mode,
                     "size": list(image.size), "box": None, "fill": None, "metrics": _metrics(metrics)})
    shipped = [row for row in rows if row["key"] not in metrics_only]
    payloads: dict[str, bytes] = {}
    for row in shipped:
        image = layers[row["key"]][0]
        corner = image.getpixel((0, 0))
        if image.mode in {"RGBA", "LA"} and corner[-1] == 0:
            bg, fill = corner, list(corner)
            is_zero = all(channel == 0 for channel in corner)
        elif image.mode == "L":
            bg, fill, is_zero = 0, 0, True
        else:
            bg = (0,) * len(image.mode)
            fill, is_zero = list(bg), True
        if is_zero:
            box = image.getbbox(alpha_only=False)
        else:
            box = ImageChops.difference(image, Image.new(image.mode, image.size, bg)).getbbox(alpha_only=False)
        if box is None:
            crop_box = [0, 0, 0, 0]
            payload = b""
        else:
            crop_box = list(box)
            payload = (image if box == (0, 0, *image.size) else image.crop(box)).tobytes()
        digest = native.sha256_bytes(payload)
        member = _layer_path(digest)
        row["path"], row["sha256"], row["box"], row["fill"] = member, digest, crop_box, fill
        payloads.setdefault(member, payload)
    index = _json_bytes({"format_version": FORMAT_VERSION,
                         "recipe_sha256": recipe_sha256,
                         "outlines_sha256": native.sha256_bytes(outlines), "layers": rows})
    with replacing(path) as temporary, zipfile.ZipFile(temporary, "w") as archive:
        archive.writestr(_zip_member("index.json"), index)
        for name in sorted(payloads):
            archive.writestr(_zip_member(name), payloads[name])
        archive.writestr(_zip_member(OUTLINES), outlines)


def unique_object(pairs: list[tuple[str, object]], kind: str = "JSON") -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate {kind} key: {key}")
        result[key] = value
    return result


def _read_index(payload: bytes) -> dict:
    try:
        index = json.loads(payload, object_pairs_hook=unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("invalid bundle index JSON") from error
    if not isinstance(index, dict) or set(index) != _INDEX_FIELDS:
        raise ValueError("invalid bundle index fields")
    if type(index["format_version"]) is not int or index["format_version"] != FORMAT_VERSION:
        raise ValueError("unsupported bundle format version")
    _digest(index["recipe_sha256"], "recipe")
    _digest(index["outlines_sha256"], "outlines")
    if not isinstance(index["layers"], list):
        raise ValueError("bundle layers must be an array")
    return index


def read_bundle(path: str | Path, expected_recipe_sha256: str | None = None
                ) -> tuple[dict[str, tuple[Image.Image, dict]], bytes]:
    """(layers, glyph outlines) of a bundle, after validating all names, hashes and image declarations."""
    if expected_recipe_sha256 is not None:
        _digest(expected_recipe_sha256, "expected recipe")
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise ValueError("duplicate bundle member")
            if "index.json" not in names:
                raise ValueError("missing bundle index")
            index = _read_index(archive.read("index.json"))
            if (expected_recipe_sha256 is not None
                    and index["recipe_sha256"] != expected_recipe_sha256):
                raise ValueError("bundle recipe SHA-256 mismatch")
            declared = {"index.json", OUTLINES}
            rows = {}
            for row in index["layers"]:
                if not isinstance(row, dict) or set(row) != _LAYER_FIELDS:
                    raise ValueError("invalid layer index fields")
                key = row["key"]
                if not isinstance(key, str) or not key or key in rows:
                    raise ValueError("invalid or duplicate layer key")
                if not isinstance(row["mode"], str) or row["mode"] not in _MODES:
                    raise ValueError(f"unsupported layer image mode: {key}")
                size = row["size"]
                if (not isinstance(size, list) or len(size) != 2
                        or any(type(value) is not int or value <= 0 for value in size)):
                    raise ValueError(f"invalid layer image size: {key}")
                if row["path"] is None and row["sha256"] is None and row["box"] is None and row["fill"] is None:
                    pass
                else:
                    if row["sha256"] is None or row["path"] is None or row["box"] is None or row["fill"] is None:
                        raise ValueError(f"invalid layer declaration: {key}")
                    _digest(row["sha256"], "layer")
                    if row["path"] != _layer_path(row["sha256"]):
                        raise ValueError(f"misnamed layer: {key}")
                    box = row["box"]
                    if (not isinstance(box, list) or len(box) != 4
                            or any(type(value) is not int for value in box)
                            or (box != [0, 0, 0, 0]
                                and not (0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1]))):
                        raise ValueError(f"invalid layer box: {key}")
                    fill = row["fill"]
                    channels = len(row["mode"])
                    if channels == 1:
                        if type(fill) is not int or not 0 <= fill <= 255:
                            raise ValueError(f"invalid layer fill: {key}")
                    elif (not isinstance(fill, list) or len(fill) != channels
                          or any(type(value) is not int or not 0 <= value <= 255 for value in fill)):
                        raise ValueError(f"invalid layer fill: {key}")
                row["metrics"] = _metrics(row["metrics"])
                rows[key] = row
                if row["path"] is not None:
                    declared.add(row["path"])
            if set(names) != declared:
                raise ValueError("bundle members do not match declared layers")
            outlines = archive.read(OUTLINES)
            if native.sha256_bytes(outlines) != index["outlines_sha256"]:
                raise ValueError("glyph outlines SHA-256 mismatch")
            verified: dict[str, bytes] = {}
            result = {}
            for key, row in rows.items():
                if row["path"] is None:
                    result[key] = MetricsOnly(key, row["mode"], tuple(row["size"])), row["metrics"]
                    continue
                member = row["path"]
                payload = verified.get(member)
                if payload is None:
                    payload = archive.read(member)
                    if native.sha256_bytes(payload) != row["sha256"]:
                        raise ValueError(f"layer SHA-256 mismatch: {key}")
                    verified[member] = payload
                width, height = row["size"]
                x0, y0, x1, y1 = row["box"]
                crop_w, crop_h = x1 - x0, y1 - y0
                if len(payload) != crop_w * crop_h * len(row["mode"]):
                    raise ValueError(f"layer mode or size mismatch: {key}")
                if row["box"] == [0, 0, width, height]:
                    image = Image.frombytes(row["mode"], (width, height), payload)
                else:
                    fill = tuple(row["fill"]) if isinstance(row["fill"], list) else row["fill"]
                    image = Image.new(row["mode"], (width, height), fill)
                    if payload:
                        image.paste(Image.frombytes(row["mode"], (crop_w, crop_h), payload), (x0, y0))
                result[key] = image, row["metrics"]
            return result, outlines
    except (zipfile.BadZipFile, RuntimeError, OSError) as error:
        raise ValueError("invalid lettering bundle") from error
