"""Inspect the local development tools without launching a game or changing a prefix."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import checkout
import cleanup
import video_encoder
import wine_template
import verify
from wozmod.art.lettering import FONT_PYTHON
from wozmod.art.render import renderer_key

sys.path.insert(0, str(checkout.REPO / "packaging"))
import notices  # noqa: E402


def owner():
    library = subprocess.check_output(["x86_64-w64-mingw32-gcc", "-print-file-name=libmingwex.a"], text=True, encoding="utf-8")
    part = notices.system_package(Path(library.strip()).resolve(strict=True))
    notices.render([], [part])
    return f"{part.name} {part.version}"


def tkinter_version():
    import tkinter
    return tkinter.TkVersion


def main() -> int:
    errors = []
    for command in ("rustc", "rustup", "cargo", "i686-w64-mingw32-gcc", "i686-w64-mingw32-as",
                    "x86_64-w64-mingw32-gcc", "wine", "wineboot", "wineserver", "winepath", "Xvfb",
                    "xvfb-run", "bwrap", "gamescope", "gamescopectl", "dbus-run-session", "pipewire",
                    "wireplumber", "pipewire-pulse", "pactl", "parec", "ffmpeg", "mkvmerge"):
        if not shutil.which(command):
            errors.append(f"{command} missing from PATH")
    for label, check in (
        ("Verification workers", verify.worker_capacity),
        ("Tk", tkinter_version),
        ("MinGW notices", owner),
        ("Renderer", lambda: renderer_key(FONT_PYTHON)),
        ("Storage", lambda: ", ".join(sorted(cleanup.storage(checkout.work())[0]))),
        ("DXVK", lambda: wine_template.dxvk(checkout.work())),
        ("1080p60 capture", lambda: " ".join(video_encoder.encoder(1920, 1080, 60))),
        ("Offline H.264", lambda: video_encoder.check_offline()),
    ):
        try:
            print(f"{label}: {check()}")
        except (ImportError, OSError, ValueError, subprocess.SubprocessError, SystemExit) as error:
            detail = getattr(error, "stderr", None) or error
            errors.append(f"{label}: {detail}")
    for device in ("/dev/uinput", "/dev/uhid"):
        if os.access(device, os.W_OK):
            print(f"{device}: writable")
        else:
            errors.append(f"{device}: unavailable for virtual controllers")
    for reason in errors:
        print(reason, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
