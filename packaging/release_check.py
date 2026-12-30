"""Check release zips for build-machine paths, unpinned timestamps, and compiler metadata.

    python3 packaging/release_check.py ZIP...

Used both at the end of packaging/build.py (and packaging/build_windows.sh) so bad archives fail
before leaving the build step, and by tests/test_repository_hygiene.py during release verification.
"""

from __future__ import annotations

import hashlib
import io
import marshal
import os
import struct
import sys
import zipfile
import zlib
from pathlib import Path

PYINSTALLER_MAGIC = b"MEI\x0c\x0b\x0a\x0b\x0e"
PYINSTALLER_COOKIE = struct.Struct(">8siiii64s")
PYINSTALLER_ENTRY = struct.Struct(">iIIIBc")
FIXED_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
OWN_NESTED_ZIPS = frozenset({"base_library.zip", "lettering.zip"})
GENERIC_USERS = frozenset({"root", "user", "admin", "runner", "builder", "ubuntu", "linux", "windows", "default", "guest"})

_NESTED_PATH_CACHE: dict[tuple[str, str, str], list[str]] = {}


def pyinstaller_members(data: bytes, prefix: str):
    """(name, bytes) of every entry in a PyInstaller CArchive and its embedded PYZ archive."""
    cookie = data.rfind(PYINSTALLER_MAGIC)
    if cookie < 0 or len(data) - cookie < PYINSTALLER_COOKIE.size:
        return
    _, pkg_len, toc_pos, toc_len, _, _ = PYINSTALLER_COOKIE.unpack_from(data, cookie)
    pkg_start = cookie + PYINSTALLER_COOKIE.size - pkg_len
    if pkg_start < 0 or toc_pos < 0 or pkg_start + toc_pos + toc_len > len(data):
        return
    pos, end = pkg_start + toc_pos, pkg_start + toc_pos + toc_len
    while pos < end:
        entry_len, dpos, dlen, _, flag, typ = PYINSTALLER_ENTRY.unpack_from(data, pos)
        if entry_len <= PYINSTALLER_ENTRY.size or pos + entry_len > end:
            break
        name = data[pos + PYINSTALLER_ENTRY.size:pos + entry_len].rstrip(b"\x00").decode("utf-8", "replace")
        pos += entry_len
        raw = data[pkg_start + dpos:pkg_start + dpos + dlen]
        if flag == 1:
            raw = zlib.decompress(raw)
        yield f"{prefix}{name}", raw
        if typ == b"z" and raw.startswith(b"PYZ\x00"):
            toc_offset = struct.unpack_from("!i", raw, 8)[0]
            toc = marshal.loads(raw[toc_offset:])
            items = toc.items() if isinstance(toc, dict) else toc
            for mod_name, (_, mpos, mlen) in items:
                yield f"{prefix}{name}!{mod_name}", zlib.decompress(raw[mpos:mpos + mlen])


_WORD_BYTE = frozenset(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_")


def _host_matcher(home: str, user: str):
    path_needles = tuple(
        home.replace("/", separator).encode(encoding).lower()
        for separator in "/\\_"
        for encoding in ("utf-8", "utf-16-le")
    )
    check_user = len(user) >= 4 and user.lower() not in GENERIC_USERS
    utf8_needle = user.encode("utf-8").lower() if check_user else None
    utf16_needle = user.encode("utf-16-le").lower() if check_user else None

    def matches(data: bytes) -> bool:
        lower = data.lower()
        if any(needle in lower for needle in path_needles):
            return True
        if utf8_needle is not None and utf8_needle in lower:
            pos = 0
            nlen = len(utf8_needle)
            while (idx := lower.find(utf8_needle, pos)) >= 0:
                before = idx > 0 and lower[idx - 1] in _WORD_BYTE
                after = idx + nlen < len(lower) and lower[idx + nlen] in _WORD_BYTE
                if not before and not after:
                    return True
                pos = idx + 1
        if utf16_needle is not None and utf16_needle in lower:
            pos = 0
            nlen = len(utf16_needle)
            while (idx := lower.find(utf16_needle, pos)) >= 0:
                before = idx >= 2 and lower[idx - 1] == 0 and lower[idx - 2] in _WORD_BYTE
                after = idx + nlen + 1 < len(lower) and lower[idx + nlen + 1] == 0 and lower[idx + nlen] in _WORD_BYTE
                if not before and not after:
                    return True
                pos = idx + 1
        return False

    return matches


def machine_paths(release: Path, *, home: str | None = None, user: str | None = None) -> list[str]:
    """Release zip members (nested zips and PyInstaller PYZ opened) carrying the build host's home path or username."""
    machine = home or Path.home().as_posix()
    username = Path(machine).name if user is None else user
    found = _host_matcher(machine, username)

    def scan(archive: zipfile.ZipFile, prefix: str = "") -> list[str]:
        hits = []
        for name in archive.namelist():
            data = archive.read(name)
            if name.lower().endswith(".zip"):
                key = (hashlib.sha256(data).hexdigest(), machine, username)
                cached = _NESTED_PATH_CACHE.get(key)
                if cached is None:
                    with zipfile.ZipFile(io.BytesIO(data)) as inner:
                        cached = scan(inner, "")
                    _NESTED_PATH_CACHE[key] = cached
                hits.extend(f"{prefix}{name}!{hit}" for hit in cached)
            else:
                if found(data):
                    hits.append(prefix + name)
                if PYINSTALLER_MAGIC in data:
                    for inner_name, inner_data in pyinstaller_members(data, f"{prefix}{name}!"):
                        if found(inner_data):
                            hits.append(inner_name)
        return hits

    with zipfile.ZipFile(release) as archive:
        return scan(archive)


def non_fixed_zip_times(release: Path) -> list[str]:
    """Outer zip members, and members of nested zips we build, whose DOS timestamp is not FIXED_ZIP_TIME."""
    found = []

    def scan(archive: zipfile.ZipFile, prefix: str = "") -> None:
        for info in archive.infolist():
            if info.date_time != FIXED_ZIP_TIME:
                found.append(f"{prefix}{info.filename} ({info.date_time})")
            if Path(info.filename).name.lower() in OWN_NESTED_ZIPS:
                with zipfile.ZipFile(io.BytesIO(archive.read(info.filename))) as inner:
                    scan(inner, f"{prefix}{info.filename}!")

    with zipfile.ZipFile(release) as archive:
        scan(archive)
    return found


def _own_binary_kind(base: str) -> str | None:
    if base in ("d3d9.dll", "wozmod-setup.exe"):
        return "c_pe"
    if base.startswith("wozmod_native") and base.endswith(".pyd"):
        return "rust_pe"
    if base in ("ffmpeg", "ffmpeg.exe") or base.startswith(("wozmod_native", "wozmod_voice", "libwozmod_voice")):
        return "ident"
    return None


def _pe_timestamp(data: bytes) -> int | None:
    if len(data) < 0x40 or data[:2] != b"MZ":
        return None
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_offset + 12 > len(data) or data[pe_offset:pe_offset + 4] != b"PE\x00\x00":
        return None
    return struct.unpack_from("<I", data, pe_offset + 8)[0]


def compiler_metadata(release: Path) -> list[str]:
    """Own compiled release binaries still carrying GCC ident strings, C DWARF sections, or non-zero PE link times."""
    found = []

    def check(archive: zipfile.ZipFile, prefix: str = "") -> None:
        for name in archive.namelist():
            if name.lower().endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(archive.read(name))) as inner:
                    check(inner, f"{prefix}{name}!")
            elif kind := _own_binary_kind(Path(name).name.lower()):
                data = archive.read(name)
                bad = b"GCC:" in data or (kind == "c_pe" and b".debug_" in data)
                if not bad and kind in ("c_pe", "rust_pe"):
                    stamp = _pe_timestamp(data)
                    bad = stamp is not None and stamp != 0
                if bad:
                    found.append(prefix + name)

    with zipfile.ZipFile(release) as archive:
        check(archive)
    return found


def check_release_zip(release: Path, *, home: str | None = None, user: str | None = None) -> list[str]:
    """All build-machine path, timestamp, and compiler metadata issues in release, in one archive pass."""
    machine = home or Path.home().as_posix()
    username = Path(machine).name if user is None else user
    found = _host_matcher(machine, username)
    problems: list[str] = []

    def scan(archive: zipfile.ZipFile, prefix: str, check_times: bool) -> None:
        for info in archive.infolist():
            name = info.filename
            if check_times and info.date_time != FIXED_ZIP_TIME:
                problems.append(f"non-fixed zip timestamp: {prefix}{name} ({info.date_time})")
            data = archive.read(name)
            if name.lower().endswith(".zip"):
                inner_times = Path(name).name.lower() in OWN_NESTED_ZIPS
                with zipfile.ZipFile(io.BytesIO(data)) as inner:
                    scan(inner, f"{prefix}{name}!", inner_times)
                continue
            if found(data):
                problems.append(f"build machine path or username: {prefix}{name}")
            if PYINSTALLER_MAGIC in data:
                for inner_name, inner_data in pyinstaller_members(data, f"{prefix}{name}!"):
                    if found(inner_data):
                        problems.append(f"build machine path or username: {inner_name}")
            if kind := _own_binary_kind(Path(name).name.lower()):
                bad = b"GCC:" in data or (kind == "c_pe" and b".debug_" in data)
                if not bad and kind in ("c_pe", "rust_pe"):
                    stamp = _pe_timestamp(data)
                    bad = stamp is not None and stamp != 0
                if bad:
                    problems.append(f"compiler or link metadata: {prefix}{name}")

    with zipfile.ZipFile(release) as archive:
        scan(archive, "", True)
    return problems


def main(argv: list[str]) -> int:
    if not argv:
        raise SystemExit(__doc__)
    home = os.environ.get("WOZMOD_BUILD_HOME") or None
    user = os.environ.get("WOZMOD_BUILD_USER") or None
    failed = False
    for raw in argv:
        release = Path(raw)
        if issues := check_release_zip(release, home=home, user=user):
            failed = True
            print(f"{release}: failed release hygiene check:", file=sys.stderr)
            for issue in issues:
                print(f"  - {issue}", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
