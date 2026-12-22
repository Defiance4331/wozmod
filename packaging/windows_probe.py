#!/usr/bin/env python3
"""Build the stand-in game that shows on real Windows whether a release's d3d9.dll loads and Direct3D 9 draws.

    uv run python packaging/windows_probe.py OUT.exe

It cross-compiles windows_probe.c with 32-bit MinGW-w64 (i686-w64-mingw32-gcc). packaging/windows_check.py runs it.
"""

from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

from wozmod.runtime import guards

REPO = Path(__file__).resolve().parents[1]
COMPILER = "i686-w64-mingw32-gcc"


def stand_in(source: Path, exe: Path, *flags: str) -> Path:
    """source compiled to exe as a stand-in for the game: at the game's base address, with version 1.00's build stamp and
    image size, by which the DLL knows the game. The program must be smaller than the game: Windows refuses to load
    one whose image size is below what its sections need."""
    subprocess.run([COMPILER, "-O2", "-Wl,--disable-dynamicbase", "-Wl,--image-base,0x400000", *flags, str(source),
                    "-o", str(exe)], check=True)
    image = bytearray(exe.read_bytes())
    nt = struct.unpack_from("<I", image, 0x3C)[0]
    stamp, size = guards.V100
    if struct.unpack_from("<I", image, nt + 24 + 56)[0] > size:
        raise ValueError(f"{source} makes a program larger than the game")
    struct.pack_into("<I", image, nt + 8, stamp)
    struct.pack_into("<I", image, nt + 24 + 56, size)
    exe.write_bytes(bytes(image))
    return exe


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    stand_in(REPO / "packaging/windows_probe.c", Path(sys.argv[1]), "-static", "-Wall", "-Wextra", "-Werror", "-I",
             str(REPO / "runtime"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
