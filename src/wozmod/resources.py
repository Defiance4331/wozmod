"""Where wozmod finds its own files: data/, runtime/ and the bundled ffmpeg."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from wozmod import platform

# The files and folders under root() that the release bundles (packaging/wozmod.spec reads this list).
PACKAGED = ("data/art", "data/text", "data/movies.json", "data/stock_pieces.json", "data/true_rate", "runtime")


def root() -> Path:
    """The folder that holds data/, runtime/ and ffmpeg/: the PyInstaller bundle, else the repository."""
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) if bundle else Path(__file__).resolve().parents[2]


def ffmpeg() -> str | None:
    """The bundled ffmpeg when the release ships one, else the ffmpeg on PATH (None when neither)."""
    bundled = root() / "ffmpeg/bin" / platform.executable("ffmpeg")
    return str(bundled) if bundled.is_file() else shutil.which("ffmpeg")


def voice_encoder() -> str | None:
    """The bundled in-process donor voice encoder library beside ffmpeg, else beside the ffmpeg on PATH (None when
    absent)."""
    name = platform.shared_library("wozmod_voice")
    bundled = root() / "ffmpeg/bin" / name
    if bundled.is_file():
        return str(bundled)
    program = ffmpeg()
    if not program:
        return None
    for folder in (Path(program).parent, Path(program).resolve().parent):
        candidate = folder / name
        if candidate.is_file():
            return str(candidate)
    return None
