"""Stage the pinned Windows x86 SDL runtime and its notice before packaging."""
from __future__ import annotations

import hashlib
import io
import urllib.request
import zipfile
from pathlib import Path

VERSION = "3.4.22"
ARCHIVE = f"SDL3-{VERSION}-win32-x86.zip"
SHA256 = "e6b549abf20568a9c841fe75bc8a44452620ce1d464707de344a9a7de1d9828b"


def stage(cache: Path, folder: Path) -> None:
    archive = cache / ARCHIVE
    if archive.exists():
        data = archive.read_bytes()
    else:
        url = f"https://github.com/libsdl-org/SDL/releases/download/release-{VERSION}/{ARCHIVE}"
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError(f"Unexpected checksum for {ARCHIVE}")
    cache.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        archive.write_bytes(data)
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        (folder / "SDL3.dll").write_bytes(package.read("SDL3.dll"))
        (folder / "SDL3-LICENSE.txt").write_bytes(package.read("LICENSE.txt"))
