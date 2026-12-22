"""Inspect the local development tools without launching a game or changing a prefix."""
import contextlib
import os
import select
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import asr_audit
import checkout
import cleanup
import video_encoder
import wine_template
import verify
from wozmod.art.lettering import font_python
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


def speech():
    model = asr_audit.speech_option("WOZMOD_WHISPER_MODEL")
    if not model:
        raise FileNotFoundError("set WOZMOD_WHISPER_MODEL for the default GPU audit or use --engine cpu")
    if not Path(model).is_file():
        raise FileNotFoundError(model)
    return f"{asr_audit.whisper_cli()} (GPU required at inference)"


def monitor():
    import game_harness as game

    with tempfile.TemporaryDirectory() as tmp:
        game.build_monitor(Path(tmp) / "sink-clock")
    return "PipeWire capture helper compiled"


def controller(model):
    import game_harness as game

    xbox = model in game.XINPUT_PADS
    device = "/dev/uinput" if xbox else "/dev/uhid"
    if not os.path.exists(device):
        raise RuntimeError(f"{device} missing, load its kernel module")
    pad = game.VirtualPad if xbox else game.HidPad
    with contextlib.closing(pad(model)) as active, open(active.node, "rb", buffering=0) as reader:
        active.tap(["A"], 0.05, 0)
        if not select.select([reader], [], [], 1)[0]:
            raise RuntimeError(f"no input on {active.node}")
        data = reader.read(4096)
        if xbox:
            pressed = any(event[2:] == (1, game.PAD_BUTTONS["A"], 1)
                          for event in struct.iter_unpack("@llHHi", data))
        else:
            index, bit = game.HID_BUTTONS["A"]
            offset = active.spec["buttons"] + index
            pressed = len(data) > offset and data[offset] & bit
        if not pressed:
            raise RuntimeError(f"missing button press on {active.node}")
        return active.node


def main() -> int:
    errors = []
    for command in ("rustc", "rustup", "cargo", "i686-w64-mingw32-gcc", "i686-w64-mingw32-as",
                    "x86_64-w64-mingw32-gcc", "wine", "wineboot", "wineserver", "winepath", "Xvfb",
                    "xvfb-run", "bwrap", "docker", "gamescope", "gamescopectl", "dbus-run-session", "pipewire",
                    "wireplumber", "pipewire-pulse", "pactl", "parecord", "ffmpeg", "ffprobe", "mkvmerge"):
        if not shutil.which(command):
            errors.append(f"{command} missing from PATH")
    for label, check in (
        ("Verification workers", verify.worker_capacity),
        ("Tk", tkinter_version),
        ("Monitor clock", monitor),
        ("Xbox", lambda: controller("x360")),
        ("PlayStation", lambda: controller("ds4")),
        ("MinGW notices", owner),
        ("Renderer", lambda: renderer_key(font_python())),
        ("Storage", lambda: ", ".join(sorted(cleanup.storage(checkout.work())[0]))),
        ("DXVK", lambda: wine_template.dxvk(checkout.work())),
        ("1080p60 capture", lambda: " ".join(video_encoder.encoder(1920, 1080, 60))),
        ("Speech audit", speech),
        ("Offline H.264", lambda: video_encoder.check_offline()),
    ):
        try:
            print(f"{label}: {check()}")
        except (RuntimeError, ImportError, OSError, ValueError, subprocess.SubprocessError, SystemExit) as error:
            detail = getattr(error, "stderr", None) or error
            errors.append(f"{label}: {detail}")
    for reason in errors:
        print(reason, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
