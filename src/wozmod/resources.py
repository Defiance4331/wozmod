"""Where wozmod finds its own files: data/, runtime/ and the bundled ffmpeg."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from wozmod import platform

PACKAGED = ("data/art", "data/text", "data/movies.json", "data/stock_pieces.json", "data/true_rate", "runtime")


def root() -> Path:
    """The folder that holds data/, runtime/ and ffmpeg/: the PyInstaller bundle, else the repository."""
    bundle = getattr(sys, "_MEIPASS", None)
    return Path(bundle) if bundle else Path(__file__).resolve().parents[2]


def packaged(name: str) -> Path:
    """A file the release bundles (PACKAGED), or KeyError. Pass its whole path as one string: a step's key covers the
    bundled files its code names in a string (install.manifest)."""
    if not any(name == each or name.startswith(each + "/") for each in PACKAGED):
        raise KeyError(f"{name} is not in resources.PACKAGED")
    return root() / name


def bundled_ffmpeg(bundle: Path) -> Path:
    """Where a release's root() has its ffmpeg."""
    return bundle / "ffmpeg/bin" / platform.executable("ffmpeg")


def bundled_voice_encoder(bundle: Path) -> Path:
    """Where a release's root() has its voice encoder library."""
    return bundled_ffmpeg(bundle).with_name(platform.shared_library("wozmod_voice"))


def ffmpeg() -> str | None:
    """The bundled ffmpeg when the release ships one, else the ffmpeg on PATH (None when neither)."""
    bundled = bundled_ffmpeg(root())
    return str(bundled) if bundled.is_file() else shutil.which("ffmpeg")


def voice_encoder() -> str | None:
    """The bundled in-process donor voice encoder library beside ffmpeg, else beside the ffmpeg on PATH (None when
    absent)."""
    bundled = bundled_voice_encoder(root())
    if bundled.is_file():
        return str(bundled)
    program = ffmpeg()
    if not program:
        return None
    for folder in (Path(program).parent, Path(program).resolve().parent):
        candidate = folder / bundled.name
        if candidate.is_file():
            return str(candidate)
    return None
