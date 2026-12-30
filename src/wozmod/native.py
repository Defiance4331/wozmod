"""The `wozmod-native` package: fast LZP2 and DXT5 codecs, the audio alignment search, the learned mouth shapes and
the lettering faces' pixel loops.

`module` is None when the package is not installed, or when `WOZMOD_NATIVE=0`
asks for the Python codecs. Both give the same bytes. The audio alignment, the
mouths, the stage scripts' stream alignments and the pixel loops have no Python
twin: the voices step needs the package for the Dream movies and scenes and for
the event lines' mouths, the text and voices steps for the stage joins, and the
art step to read the lettering faces.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

try:
    if os.environ.get("WOZMOD_NATIVE") == "0":
        raise ImportError("WOZMOD_NATIVE=0")
    import wozmod_native as module
except ImportError:
    module = None


def sha256_bytes(data: bytes | bytearray | memoryview) -> str:
    """Lowercase hex SHA-256 of data, using the native SHA-256 when loaded."""
    if module is not None:
        return module.sha256_bytes(data)
    return hashlib.sha256(data).hexdigest()


def sha256_digest(data: bytes | bytearray | memoryview) -> bytes:
    """Raw 32-byte SHA-256 of data, using the native SHA-256 when loaded."""
    if module is not None:
        return module.sha256_digest(data)
    return hashlib.sha256(data).digest()


def sha256_file(path: str | os.PathLike[str]) -> str:
    """Lowercase hex SHA-256 of a file, preserving Python open() errors and audit hooks."""
    with Path(path).open("rb") as stream:
        if module is None:
            return hashlib.file_digest(stream, "sha256").hexdigest()
        hasher = module.Sha256()
        buf = bytearray(262_144)
        view = memoryview(buf)
        while n := stream.readinto(buf):
            hasher.update(view[:n])
        return hasher.hexdigest()
