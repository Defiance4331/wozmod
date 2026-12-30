"""Read and write the rendered lettering layer bundle, with the glyph outlines the runtime draws game text from."""

from __future__ import annotations

import json
import os
import re
import struct
import zipfile
import zlib
from pathlib import Path

from PIL import Image, ImageChops
from PIL._util import DeferredError

from wozmod import native
from wozmod.atomic import replacing
from wozmod.workers import ordered_map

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


def _compress_lzma(item: tuple[str, bytes]) -> tuple[str, int, int, bytes]:
    name, data = item
    compressor = zipfile.LZMACompressor()
    compressed = compressor.compress(data) + compressor.flush()
    return name, zlib.crc32(data) & 0xFFFFFFFF, len(data), compressed


def _encode_filename(member: zipfile.ZipInfo) -> tuple[bytes, int]:
    try:
        return member.filename.encode("ascii"), member.flag_bits
    except UnicodeEncodeError:
        return member.filename.encode("utf-8"), member.flag_bits | 0x800


def _write_lzma_zip(path: Path, members: list[tuple[str, bytes]], jobs: int) -> None:
    """Write a deterministic ZIP_LZMA archive with parallel member compression."""
    entries: list[zipfile.ZipInfo] = []
    with path.open("wb") as stream:
        for name, crc, file_size, compressed in ordered_map(_compress_lzma, members, jobs):
            member = _zip_member(name)
            # PKZIP APPNOTE 4.4.4 bit 1 marks the LZMA end-of-stream marker:
            # https://pkware.cachefly.net/webdocs/casestudies/APPNOTE.TXT
            member.flag_bits |= 0x02
            member.CRC = crc
            member.file_size = file_size
            member.compress_size = len(compressed)
            member.header_offset = stream.tell()
            zip64 = file_size > zipfile.ZIP64_LIMIT or member.compress_size > zipfile.ZIP64_LIMIT
            stream.write(member.FileHeader(zip64))
            stream.write(compressed)
            entries.append(member)
        start_dir = stream.tell()
        for member in entries:
            dt = member.date_time
            dosdate = (dt[0] - 1980) << 9 | dt[1] << 5 | dt[2]
            dostime = dt[3] << 11 | dt[4] << 5 | (dt[5] // 2)
            extra = []
            if member.file_size > zipfile.ZIP64_LIMIT or member.compress_size > zipfile.ZIP64_LIMIT:
                extra.extend((member.file_size, member.compress_size))
                file_size = compress_size = 0xFFFFFFFF
            else:
                file_size, compress_size = member.file_size, member.compress_size
            if member.header_offset > zipfile.ZIP64_LIMIT:
                extra.append(member.header_offset)
                header_offset = 0xFFFFFFFF
            else:
                header_offset = member.header_offset
            extra_data = member.extra
            min_version = zipfile.LZMA_VERSION
            if extra:
                extra_data = struct.pack("<HH" + "Q" * len(extra), 1, 8 * len(extra), *extra) + extra_data
                min_version = max(min_version, zipfile.ZIP64_VERSION)
            filename, flag_bits = _encode_filename(member)
            stream.write(struct.pack(
                "<4s4B4HL2L5H2L", b"PK\x01\x02", max(min_version, member.create_version), member.create_system,
                max(min_version, member.extract_version), member.reserved, flag_bits, member.compress_type,
                dostime, dosdate, member.CRC, compress_size, file_size, len(filename), len(extra_data),
                len(member.comment), 0, member.internal_attr, member.external_attr, header_offset))
            stream.write(filename)
            stream.write(extra_data)
            stream.write(member.comment)
        end_dir = stream.tell()
        cd_count, cd_size, cd_offset = len(entries), end_dir - start_dir, start_dir
        if cd_count > zipfile.ZIP_FILECOUNT_LIMIT or cd_offset > zipfile.ZIP64_LIMIT or cd_size > zipfile.ZIP64_LIMIT:
            stream.write(struct.pack(
                "<4sQ2H2L4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, cd_count, cd_count, cd_size, cd_offset))
            stream.write(struct.pack("<4sLQL", b"PK\x06\x07", 0, end_dir, 1))
            cd_count = min(cd_count, 0xFFFF)
            cd_size = min(cd_size, 0xFFFFFFFF)
            cd_offset = min(cd_offset, 0xFFFFFFFF)
        stream.write(struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, cd_count, cd_count, cd_size, cd_offset, 0))


def write_bundle(path: str | Path, layers: dict[str, tuple[Image.Image, dict]],
                 recipe_sha256: str, metrics_only: frozenset[str] = frozenset(), *, outlines: bytes,
                 jobs: int | None = None) -> None:
    """Write each layer's raw pixels (Image.tobytes), the glyph outlines and their checked index, deterministically;
    metrics_only keys get no pixels."""
    jobs = (os.process_cpu_count() or 1) if jobs is None else jobs
    if type(jobs) is not int or jobs < 1:
        raise ValueError("bundle jobs must be a positive integer")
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
    members = [("index.json", index), *((name, payloads[name]) for name in sorted(payloads)), (OUTLINES, outlines)]
    with replacing(path) as temporary:
        _write_lzma_zip(temporary, members, jobs)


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
