#!/usr/bin/env python3
"""Headless game control for the wozmod checks."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import fcntl
import hashlib
import json
import math
import os
import re
import resource
import select
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from enum import IntEnum
from pathlib import Path

import av_sync
import video_encoder
import machine_lock
import routes
from checkout import work
from prepare_run import local_path, verify_copy
from wozmod import resources
from wozmod.formats import pe
from wozmod.runtime.english_runtime import DLL_BASE
from wozmod.runtime.text_table import decode_english, encode_english
from wozmod.runtime.layout import DEFINES, c_array
from wozmod.runtime.shared import defines
from wozmod.runtime.text_lanes import LANES


TARGET = "musou-orochi-z-pc-jp"
XENIA = "warriors-orochi-2-x360-usa"
MAX_KEYS = 100
GAME_PROCESS = "OROCHI_Z.exe"
ADDRESS_LIMIT = 1 << 32
MAX_PEEK, MAX_POKE, MAX_PATTERN, MAX_HITS = 65536, 4096, 256, 64
FIND_CHUNK = 1 << 24
TEST_MAGIC, TEST_VERSION = b"ENRT-TEST-BLOCK\0", DEFINES["TEST_VERSION"]
TEST_TEXTS, TEST_QUADS, TEST_SETS, TEST_INPUT = DEFINES["TEST_TEXTS"], DEFINES["TEST_QUADS"], DEFINES["TEST_SETS"], 1024
TEST_TEXT = struct.Struct(f"<2I3i{DEFINES['TEST_CHARS']}s")
TEST_QUAD = struct.Struct("<4I4i")
TEST_HEADER = struct.Struct(f"<16s8I{TEST_INPUT}sI")
TEST_SNAPSHOT = TEST_HEADER.size + TEST_SETS * TEST_TEXT.size
TEST_RELOADS = TEST_SNAPSHOT + 12 + TEST_TEXTS * TEST_TEXT.size + TEST_QUADS * TEST_QUAD.size
TEST_SIZE = TEST_RELOADS + 4
RELOAD_SECONDS = 5
TEST_COMMAND_SECONDS = 5
STAGE, STAGE_DATA, SCRIPT_TABLE, SCRIPT_EVENTS = 0x801AA0, 0x9C8FD4, 0x9C919C, 0x9C91B0
UNITS, UNIT_SIZE, UNIT_COUNT, ACTOR_AT = 0x7DDC30, 0xD0, 255, 0x40
CHARACTERS, CHARACTER_SIZE, RIDING = 0x9DE420, 0x2200, 0x1944
TEAM_ACTIVE = 0x801B34
CAPTION_CALLERS = next(tuple(map(hex, row.sites)) for row in LANES if row.element == "event subtitles")
SPAWN_MAX = 220
SPAWN_INNER = 600
SPAWN_SPACING = defines((resources.root() / "runtime/troop_ring.h").read_text(encoding="utf-8"))["TROOP_SPACING"]
SPAWN_SQUAD = 13
SPAWN_SCATTER = 500
PAD_BUTTONS = {"A": 0x130, "B": 0x131, "X": 0x133, "Y": 0x134, "LB": 0x136, "RB": 0x137,
               "BACK": 0x13A, "START": 0x13B, "GUIDE": 0x13C, "LS": 0x13D, "RS": 0x13E}
STICK = 32767
PAD_HIDDEN = "/dev/harness-pad"
PAD_HIDDEN_SLOTS = ("/dev/harness-pad-a", "/dev/harness-pad-b")
PAD_PRESSES = {"LT": (2, 255), "RT": (5, 255), "UP": (0x11, -1), "DOWN": (0x11, 1), "LEFT": (0x10, -1),
               "RIGHT": (0x10, 1), "L-UP": (1, -STICK), "L-DOWN": (1, STICK), "L-LEFT": (0, -STICK),
               "L-RIGHT": (0, STICK), "R-UP": (4, -STICK), "R-DOWN": (4, STICK), "R-LEFT": (3, -STICK),
               "R-RIGHT": (3, STICK)}
PAD_AXES = {0: (-32768, STICK), 1: (-32768, STICK), 3: (-32768, STICK), 4: (-32768, STICK),
            2: (0, 255), 5: (0, 255), 0x10: (-1, 1), 0x11: (-1, 1)}
XINPUT_PADS = {"x360": (0x045E, 0x028E, b"Microsoft X-Box 360 pad"),
               "xone": (0x045E, 0x02EA, b"Microsoft X-Box One S pad"),
               "8bitdo": (0x2DC8, 0x3106, b"8BitDo Ultimate Wireless / Pro 2 Wired Controller"),
               "switch": (0x057E, 0x2009, b"Nintendo Switch Pro Controller"),
               "steam": (0x28DE, 0x11FF, b"Microsoft X-Box 360 pad 0")}
DS4_DESCRIPTOR = bytes.fromhex(
    "05010905a1018501"
    "0930093109320935150026ff00750895048102"
    "0939150025073500463b0165147504950181426500"
    "05091901290e15002501750195 0e8102"
    "0600ff09207506950115 00257f8102"
    "050109330934150026ff00750895028102"
    "0600ff0921953681028505092295 1f9102c0".replace(" ", ""))
DUALSENSE_DESCRIPTOR = bytes.fromhex(
    "05010905a1018501"
    "09300931093209350933093415 0026ff00750895068102"
    "0600ff092095018102"
    "05010939150025073500463b0165147504950181426500"
    "05091901290f150025017501950f8102"
    "0600ff0921950d8102"
    "0600ff0922150026ff0075089534810285020923952f9102c0".replace(" ", ""))
CALIBRATION = struct.pack("<3h6h2h6h", 0, 0, 0, 8000, -8000, 8000, -8000, 8000, -8000, 540, 540,
                          8192, -8192, 8192, -8192, 8192, -8192)
HID_PADS = {
    "ds4": dict(vendor=0x054C, product=0x05C4, name=b"Sony Computer Entertainment Wireless Controller",
                descriptor=DS4_DESCRIPTOR, features={0x02: CALIBRATION.ljust(36, b"\0"), 0x12: bytes(range(1, 7)).ljust(15, b"\0"),
                                                      0x81: bytes(range(1, 7)),
                                                      0xA3: bytes(48)},
                sticks=1, triggers=8, buttons=5, idle={35: 0x80, 39: 0x80}),
    "dualsense": dict(vendor=0x054C, product=0x0CE6, name=b"Sony Interactive Entertainment DualSense Wireless Controller",
                      descriptor=DUALSENSE_DESCRIPTOR,
                      features={0x05: CALIBRATION.ljust(40, b"\0"), 0x09: bytes(range(1, 7)).ljust(19, b"\0"),
                                0x20: bytes(63)},
                      sticks=1, triggers=5, buttons=8, idle={33: 0x80, 37: 0x80}),
}
PAD_MODELS = [*XINPUT_PADS, *HID_PADS]
HID_BUTTONS = {"X": (0, 0x10), "A": (0, 0x20), "B": (0, 0x40), "Y": (0, 0x80), "LB": (1, 0x01), "RB": (1, 0x02),
               "BACK": (1, 0x10), "START": (1, 0x20), "LS": (1, 0x40), "RS": (1, 0x80), "GUIDE": (2, 0x01)}
HID_TRIGGERS = {"LT": (0, 0x04), "RT": (1, 0x08)}
HID_HAT = {"UP": 0, "RIGHT": 2, "DOWN": 4, "LEFT": 6}
HID_STICKS = {"L-LEFT": (0, 0), "L-RIGHT": (0, 255), "L-UP": (1, 0), "L-DOWN": (1, 255),
              "R-LEFT": (2, 0), "R-RIGHT": (2, 255), "R-UP": (3, 0), "R-DOWN": (3, 255)}


def bounded(value: str) -> float:
    number = float(value)
    if not math.isfinite(number) or not 0 < number <= 3600:
        raise argparse.ArgumentTypeError("use a finite value greater than 0 and at most 3600")
    return number


def stir_rate(value: str) -> int:
    rate = int(value)
    if not 0 <= rate <= 2000:
        raise argparse.ArgumentTypeError("use 0 (sticks still) to 2000 reports a second")
    return rate


def render_size_arg(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"(\d{3,4})x(\d{3,4})", value)
    if not match or not (640 <= int(match[1]) <= 5120 and 480 <= int(match[2]) <= 2160):
        raise argparse.ArgumentTypeError("use WxH, at most 5120x2160")
    return int(match[1]), int(match[2])


def write_json(path: Path, value: dict) -> None:
    temporary = path.with_suffix(".next")
    temporary.write_text(json.dumps(value) + "\n", encoding="utf-8")
    temporary.replace(path)


X_INPUT = None
PRIME_SETTLE = 0.1


def prime_xwayland(xtst, x11, display) -> None:
    """Ready a new Xwayland connection for input: call it once, before the connection's first key or click."""
    if not xtst.XTestFakeMotionEvent(display, 0, 640, 360, 0):
        raise RuntimeError("XTEST pointer priming failed")
    x11.XSync(display, 0)
    time.sleep(PRIME_SETTLE)


def x_input() -> tuple:
    """The isolated Xwayland display for key input, opened and primed on first use. Use only inside headless Gamescope."""
    global X_INPUT
    if X_INPUT:
        return X_INPUT
    if not os.environ.get("GAMESCOPE_WAYLAND_DISPLAY"):
        raise ValueError("key input requires the isolated Gamescope child")
    x11 = ctypes.CDLL("libX11.so.6")
    xtst = ctypes.CDLL("libXtst.so.6")
    display_type = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = display_type
    x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
    x11.XStringToKeysym.restype = ctypes.c_ulong
    x11.XKeysymToKeycode.argtypes = [display_type, ctypes.c_ulong]
    x11.XKeysymToKeycode.restype = ctypes.c_uint
    x11.XFlush.argtypes = [display_type]
    x11.XSync.argtypes = [display_type, ctypes.c_int]
    x11.XCloseDisplay.argtypes = [display_type]
    xtst.XTestFakeKeyEvent.argtypes = [display_type, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
    xtst.XTestFakeMotionEvent.argtypes = [
        display_type, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong,
    ]
    display = x11.XOpenDisplay(None)
    if not display:
        raise ValueError("cannot open the isolated DISPLAY")
    try:
        prime_xwayland(xtst, x11, display)
    except RuntimeError:
        x11.XCloseDisplay(display)
        raise
    X_INPUT = (x11, xtst, display)
    return X_INPUT


# The game's keyboard poll sets a key's repeat flag, which menus move on (0x548205), from the state its last poll
# left (0x5E4600), before it reads the new events (0x5E46EA). A press and release read by one poll move no cursor.
KEY_PUMPS = 2


@contextlib.contextmanager
def game_pumps():
    """A reader of the game's message-pump count (the --test runtime's mailbox frame count), or None while no --test
    runtime is up (the boot before the DLL loads, a release or --log build): keys then keep their wall-clock timing."""
    try:
        memory = open(f"/proc/{game_pid()}/mem", "rb", buffering=0)
    except (OSError, ValueError):
        yield None
        return
    with memory:
        try:
            block = test_block(memory.fileno())
        except (OSError, ValueError):
            yield None
            return
        yield lambda: struct.unpack("<I", os.pread(memory.fileno(), 4, block + FRAME_COUNT))[0]


def wait_pumps(pumps, since: int, what: str) -> None:
    """Wait until the game has pumped KEY_PUMPS times since the count ``since``."""
    deadline = time.monotonic() + TEST_COMMAND_SECONDS
    while (pumps() - since) & 0xFFFFFFFF < KEY_PUMPS:
        if time.monotonic() >= deadline:
            raise TimeoutError(f"the game ran no frame for {TEST_COMMAND_SECONDS} s with {what}; it reads keys once a frame")
        time.sleep(0.005)


def tap_keys(names: list[str], hold: float, gap: float, settle: float | None = None) -> None:
    """Tap keys in order, gap seconds apart; wait ``settle`` seconds (default ``gap``) after the last release. Each key
    stays down at least ``hold`` seconds and up at least the gap or settle, and both until the game has seen it
    (KEY_PUMPS). An unknown name raises ValueError before any key is sent.

    The display stays open between calls (x_input), so a call after the first needs no priming second."""
    global X_INPUT
    x11, xtst, display = x_input()
    keys = []
    for name in names:
        key = x11.XKeysymToKeycode(display, x11.XStringToKeysym(name.encode("ascii")))
        if not key:
            raise ValueError(f"unknown X keysym: {name}")
        keys.append(key)
    with game_pumps() as pumps:
        for n, key in enumerate(keys):
            try:
                if not xtst.XTestFakeKeyEvent(display, key, 1, 0):
                    x11.XCloseDisplay(display)
                    X_INPUT = None
                    raise RuntimeError("XTEST key press failed")
                x11.XFlush(display)
                down = pumps() if pumps else None
                pressed = time.monotonic()
                if os.environ.get("MUSOU_HARNESS_ROOT"):
                    with open(Path(os.environ["MUSOU_HARNESS_ROOT"], "evidence/key-presses.tsv"), "a", encoding="utf-8") as log:
                        log.write(f"{pressed:.7f}\t{names[n]}\n")
                time.sleep(hold)
                if pumps:
                    wait_pumps(pumps, down, f"{names[n]} down")
            finally:
                xtst.XTestFakeKeyEvent(display, key, 0, 0)
                x11.XFlush(display)
            up = pumps() if pumps else None
            time.sleep(gap if n < len(keys) - 1 or settle is None else settle)
            if pumps:
                wait_pumps(pumps, up, f"{names[n]} released")


def click_point(x: int, y: int) -> None:
    """Click the left button on the isolated Xwayland display."""
    if not os.environ.get("GAMESCOPE_WAYLAND_DISPLAY"):
        raise ValueError("click input requires the isolated Gamescope child")
    x11 = ctypes.CDLL("libX11.so.6")
    xtst = ctypes.CDLL("libXtst.so.6")
    display_type = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = display_type
    x11.XFlush.argtypes = [display_type]
    x11.XSync.argtypes = [display_type, ctypes.c_int]
    x11.XCloseDisplay.argtypes = [display_type]
    xtst.XTestFakeMotionEvent.argtypes = [
        display_type, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong,
    ]
    xtst.XTestFakeButtonEvent.argtypes = [display_type, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
    display = x11.XOpenDisplay(None)
    if not display:
        raise ValueError("cannot open the isolated DISPLAY")
    try:
        prime_xwayland(xtst, x11, display)
        if not xtst.XTestFakeMotionEvent(display, 0, x, y, 0):
            raise RuntimeError("XTEST pointer positioning failed")
        x11.XFlush(display)
        time.sleep(0.05)
        try:
            if not xtst.XTestFakeButtonEvent(display, 1, 1, 0):
                raise RuntimeError("XTEST left-button press failed")
            x11.XFlush(display)
            time.sleep(0.08)
        finally:
            xtst.XTestFakeButtonEvent(display, 1, 0, 0)
            x11.XFlush(display)
        time.sleep(1)
    finally:
        x11.XCloseDisplay(display)


class Stir:
    """Both sticks of a pad circling at rate reports a second (one turn a second) while the caller waits; rate 0
    leaves them alone. Each report moves every stick axis, so a game reading the pad's event buffer gets four
    axis events per report, as from a real pad's sticks in play."""

    def __init__(self, pad, rate: float) -> None:
        self.pad, self.rate, self.moved, self.start = pad, rate, False, time.monotonic()

    def wait(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while self.rate and (now := time.monotonic()) < end:
            turn = 2 * math.pi * (now - self.start)
            self.pad.stick_report(0.6 * math.cos(turn), 0.6 * math.sin(turn))
            self.moved = True
            time.sleep(min(1 / self.rate, max(0.0, end - time.monotonic())))
        time.sleep(max(0.0, end - time.monotonic()))

    def stop(self) -> None:
        if self.moved:
            self.pad.stick_report(0, 0)


EV_KEY, EV_ABS, BUS_USB = 1, 3, 3
UI_DEV_CREATE, UI_DEV_DESTROY, UI_DEV_SETUP, UI_ABS_SETUP = 0x5501, 0x5502, 0x405C5503, 0x401C5504
UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT, UI_SET_PHYS = 0x40045564, 0x40045565, 0x40045567, 0x4008556C
SYSNAME_SIZE = 64
UI_GET_SYSNAME = 0x8000552C | SYSNAME_SIZE << 16


class VirtualPad:
    """A uinput XInput pad (XINPUT_PADS), created outside the sandbox; its event node is bound in."""

    def __init__(self, model: str) -> None:
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        try:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_ABS)
            for code in PAD_BUTTONS.values():
                fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
            for axis, (low, high) in PAD_AXES.items():
                fcntl.ioctl(self.fd, UI_SET_ABSBIT, axis)
                flat = 128 if high == STICK else 0
                fcntl.ioctl(self.fd, UI_ABS_SETUP,
                            struct.pack("<H2x6i", axis, 0, low, high, 16 if flat else 0, flat, 0))
            fcntl.ioctl(self.fd, UI_SET_PHYS, b"wozmod-pad\0")
            vendor, product, name = XINPUT_PADS[model]
            fcntl.ioctl(self.fd, UI_DEV_SETUP, struct.pack("<4H80sI", BUS_USB, vendor, product, 0x110, name, 0))
            fcntl.ioctl(self.fd, UI_DEV_CREATE)
            sysname = fcntl.ioctl(self.fd, UI_GET_SYSNAME, bytes(SYSNAME_SIZE)).split(b"\0")[0].decode()
            deadline = time.monotonic() + 5
            while not (nodes := list(Path(f"/sys/devices/virtual/input/{sysname}").glob("event*"))):
                if time.monotonic() >= deadline:
                    raise RuntimeError("the virtual pad got no event node")
                time.sleep(0.05)
            self.node = f"/dev/input/{nodes[0].name}"
            while not os.access(self.node, os.R_OK):
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"no access to {self.node}; udev did not tag it for this seat")
                time.sleep(0.05)
        except BaseException:
            os.close(self.fd)
            raise

    def send(self, events: list[tuple[int, int, int]]) -> None:
        now = time.time()
        stamp = struct.pack("<qq", int(now), int(now % 1 * 1e6))
        os.write(self.fd, b"".join(stamp + struct.pack("<HHi", *event) for event in events + [(0, 0, 0)]))

    def stick_report(self, x: float, y: float) -> None:
        """Both sticks at (x, y) and (y, x), from -1 to 1."""
        lx, ly = round(x * STICK), round(y * STICK)
        self.send([(3, 0, lx), (3, 1, ly), (3, 3, ly), (3, 4, lx)])

    def tap(self, names: list[str], hold: float, gap: float, stir: float = 0) -> None:
        """Press each name (parts joined by + go down together) for hold seconds, then release it; with stir, both
        sticks circle at that many reports a second throughout, as a played pad's sticks do."""
        motion = Stir(self, stir)
        for name in names:
            down, up = [], []
            for part in name.split("+"):
                if part in PAD_BUTTONS:
                    down.append((1, PAD_BUTTONS[part], 1)), up.append((1, PAD_BUTTONS[part], 0))
                else:
                    axis, value = PAD_PRESSES[part]
                    down.append((3, axis, value)), up.append((3, axis, 0))
            try:
                self.send(down)
                motion.wait(hold)
            finally:
                self.send(up)
            motion.wait(gap)
        motion.stop()

    def close(self) -> None:
        fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        os.close(self.fd)


UHID_EVENT = 4376
UHID_DESTROY, UHID_GET_REPORT, UHID_GET_REPORT_REPLY, UHID_CREATE2 = 1, 9, 10, 11
UHID_INPUT2, UHID_SET_REPORT, UHID_SET_REPORT_REPLY = 12, 13, 14


class UhidLink:
    """An open uhid descriptor, and the thread that answers the kernel's feature-report requests on it. close() ends
    the thread before it frees the descriptor: the number goes to the next file opened, which the thread would read."""

    def __init__(self, fd: int, features: dict[int, bytes]) -> None:
        self.fd, self.features = fd, features
        self.stop = os.eventfd(0)
        self.thread = threading.Thread(target=self.answer, daemon=True)
        self.thread.start()

    def write(self, kind: int, payload: bytes) -> None:
        os.write(self.fd, struct.pack("<I", kind) + payload.ljust(UHID_EVENT - 4, b"\0"))

    def answer(self) -> None:
        """Answer GET_REPORT with the pad's feature report and SET_REPORT with success; drop the rest."""
        while self.stop not in (ready := select.select([self.fd, self.stop], [], [])[0]):
            event = os.read(ready[0], UHID_EVENT)
            kind = struct.unpack_from("<I", event)[0]
            if kind == UHID_GET_REPORT:
                ident, number = struct.unpack_from("<IB", event, 4)
                data = self.features.get(number)
                reply = bytes([number]) + data if data is not None else b""
                self.write(UHID_GET_REPORT_REPLY, struct.pack("<IHH", ident, 0 if reply else 5, len(reply)) + reply)
            elif kind == UHID_SET_REPORT:
                self.write(UHID_SET_REPORT_REPLY, struct.pack("<IH", struct.unpack_from("<I", event, 4)[0], 0))

    def close(self) -> None:
        os.eventfd_write(self.stop, 1)
        self.thread.join()
        os.close(self.stop)
        os.close(self.fd)


class HidPad:
    """A uhid PlayStation pad (HID_PADS), created outside the sandbox; its hidraw node is bound in. hid-playstation
    needs its feature-report requests answered (UhidLink) to finish binding the pad."""

    def __init__(self, model: str) -> None:
        self.spec = spec = HID_PADS[model]
        self.report = bytearray(64)
        self.report[0] = 1
        self.report[spec["sticks"]:spec["sticks"] + 4] = b"\x80" * 4
        self.report[spec["buttons"]] = 8
        for offset, value in spec["idle"].items():
            self.report[offset] = value
        self.link = UhidLink(os.open("/dev/uhid", os.O_RDWR), spec["features"])
        try:
            known = {p.name for p in Path("/sys/class/hidraw").iterdir()}
            create = struct.pack("<128s64s64sHHIIII", spec["name"], b"harness-pad", b"", len(spec["descriptor"]), BUS_USB,
                                 spec["vendor"], spec["product"], 0x100, 0) + spec["descriptor"]
            self.link.write(UHID_CREATE2, create)
            deadline = time.monotonic() + 10
            ids = f"0003:{spec['vendor']:04X}:{spec['product']:04X}."
            while True:
                nodes = [p for p in Path("/sys/class/hidraw").iterdir()
                         if p.name not in known and p.resolve().parent.parent.name.startswith(ids)]
                if nodes and os.access(f"/dev/{nodes[0].name}", os.R_OK | os.W_OK):
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError("the virtual pad got no usable hidraw node; is /dev/uhid open to this seat "
                                       "(udev uaccess) and hid-playstation loaded?")
                time.sleep(0.05)
            self.node = f"/dev/{nodes[0].name}"
            self.send_report()
        except BaseException:
            self.link.close()
            raise

    def send_report(self) -> None:
        self.link.write(UHID_INPUT2, struct.pack("<H", len(self.report)) + self.report)

    def press(self, part: str, down: bool) -> None:
        spec, report = self.spec, self.report
        if part in HID_BUTTONS:
            index, bit = HID_BUTTONS[part]
            report[spec["buttons"] + index] = report[spec["buttons"] + index] & ~bit | (bit if down else 0)
        elif part in HID_TRIGGERS:
            index, bit = HID_TRIGGERS[part]
            report[spec["triggers"] + index] = 255 if down else 0
            report[spec["buttons"] + 1] = report[spec["buttons"] + 1] & ~bit | (bit if down else 0)
        elif part in HID_HAT:
            report[spec["buttons"]] = report[spec["buttons"]] & 0xF0 | (HID_HAT[part] if down else 8)
        else:
            index, value = HID_STICKS[part]
            report[spec["sticks"] + index] = value if down else 0x80

    def stick_report(self, x: float, y: float) -> None:
        """Both sticks at (x, y) and (y, x), from -1 to 1."""
        lx, ly = round(127.5 + x * 127.5), round(127.5 + y * 127.5)
        self.report[self.spec["sticks"]:self.spec["sticks"] + 4] = bytes([lx, ly, ly, lx])
        self.send_report()

    def tap(self, names: list[str], hold: float, gap: float, stir: float = 0) -> None:
        """Press each name (parts joined by + go down together) for hold seconds, then release it; with stir, both
        sticks circle at that many reports a second throughout, as a played pad's sticks do."""
        motion = Stir(self, stir)
        for name in names:
            try:
                for part in name.split("+"):
                    self.press(part, True)
                self.send_report()
                motion.wait(hold)
            finally:
                for part in name.split("+"):
                    self.press(part, False)
                self.send_report()
            motion.wait(gap)
        motion.stop()

    def close(self) -> None:
        self.link.write(UHID_DESTROY, b"")
        self.link.close()


def pad_names(names: object) -> list[str]:
    if not isinstance(names, list) or not 0 < len(names) <= MAX_KEYS or not all(
        isinstance(name, str) and all(part in PAD_BUTTONS or part in PAD_PRESSES for part in name.split("+"))
        for name in names
    ):
        raise ValueError(f"use 1 to {MAX_KEYS} pad inputs from {', '.join([*PAD_BUTTONS, *PAD_PRESSES])}, "
                         "joined by + to press together")
    return names


def game_pid() -> int:
    """The game's pid in this PID namespace: the server only sees its own run's processes."""
    pids = [p.parent.name for p in Path("/proc").glob("[0-9]*/comm")
            if p.read_text(errors="replace", encoding="utf-8").strip() == GAME_PROCESS]
    if len(pids) != 1:
        raise ValueError(f"expected one {GAME_PROCESS} process, found {len(pids)}")
    return int(pids[0])


def hex_bytes(value: object, limit: int) -> bytes:
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{2}){1,%d}" % limit, value):
        raise ValueError(f"use 1 to {limit} bytes as plain hex, such as 00000000")
    return bytes.fromhex(value)


def game_range(address: object, length: int) -> int:
    if not isinstance(address, int) or not 0 <= address <= ADDRESS_LIMIT - length:
        raise ValueError(f"address range must lie below {ADDRESS_LIMIT:#x}")
    return address


def find_bytes(pid: int, pattern: bytes) -> list[int]:
    """Addresses of pattern in the game's writable memory, up to MAX_HITS."""
    hits, chunk = [], FIND_CHUNK
    with open(f"/proc/{pid}/mem", "rb", buffering=0) as memory:
        for line in Path(f"/proc/{pid}/maps").read_text(encoding="utf-8").splitlines():
            span, permissions = line.split()[:2]
            start, end = (int(x, 16) for x in span.split("-"))
            if not permissions.startswith("rw") or end > ADDRESS_LIMIT:
                continue
            for offset in range(start, end, chunk):
                try:
                    data = os.pread(memory.fileno(), min(chunk + len(pattern) - 1, end - offset), offset)
                except OSError:
                    break
                at = data.find(pattern)
                while at != -1 and at < chunk:
                    hits.append(offset + at)
                    if len(hits) == MAX_HITS:
                        return hits
                    at = data.find(pattern, at + 1)
    return hits


FRAME_COUNT = 24
SLOW = 0.95


def _shared_shader_cache() -> Path | None:
    """Shared GPU shader cache under work/runtime-tests/_template/shader-cache when the template exists."""
    template = work() / "runtime-tests/_template"
    return template / "shader-cache" if template.is_dir() else None


def target_fps(game: Path) -> int:
    """The frame rate the mod's display.fps setting asks for (the runtime's default 60 when unset)."""
    ini = game / "wozmod/settings.ini"
    text = ini.read_text(errors="replace", encoding="utf-8") if ini.is_file() else ""
    section = re.search(r"(?ims)^\[display\](.*?)(?=^\[|\Z)", text)
    fps = section and re.search(r"(?im)^fps\s*=\s*(\d+)\s*$", section.group(1))
    fixed_rates = set(c_array("fps_rates")) - {0}
    return int(fps[1]) if fps and int(fps[1]) in fixed_rates else 60


def run_target(root: Path) -> int:
    """The run's target frame rate, as its launch recorded it (60 for a run without one)."""
    session = root / "evidence/session.json"
    return json.loads(session.read_text(encoding="utf-8")).get("target_fps", 60) if session.is_file() else 60


def fps_seconds(root: Path, start: float = 0, end: float = float("inf")) -> list[float]:
    """Frames per second for each logged second from start to end (wall-clock times)."""
    path = root / "evidence/fps.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []
    return [(b["frames"] - a["frames"]) / (b["time"] - a["time"]) for a, b in zip(rows, rows[1:], strict=False)
            if start <= a["time"] and b["time"] <= end and b["time"] > a["time"] and b["frames"] >= a["frames"]]


def fps_summary(root: Path, target: int, start: float = 0, end: float = float("inf")) -> dict | None:
    """The median and lowest frame rate over a stretch's drawing seconds, its seconds below SLOW of the target, and its
    seconds with no frame (loading screens, which draw nothing); None unlogged."""
    seconds = fps_seconds(root, start, end)
    rates = sorted(rate for rate in seconds if rate > 0)
    if not seconds:
        return None
    return {"target": target, "median": round(rates[len(rates) // 2], 1) if rates else 0.0,
            "lowest": round(rates[0], 1) if rates else 0.0, "slow_seconds": sum(rate < SLOW * target for rate in rates),
            "loading_seconds": len(seconds) - len(rates), "seconds": len(seconds)}


def recordings_slow(root: Path, target: int) -> list[str]:
    """Recordings (record, video) whose stretch had a slow second: their timing is the machine's."""
    path = root / "evidence/actions.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []
    slow = []
    for row in rows:
        request = row["request"]
        if request.get("action") in ("record", "video") and row["response"].get("ok"):
            summary = fps_summary(root, target, row["time"], row["time"] + float(request.get("seconds", 0)))
            if summary and summary["slow_seconds"]:
                slow.append(request["name"])
    return slow


def pw_top_errors(text: str) -> int | None:
    """The ERR column of `pw-top --batch-mode`'s last iteration, summed over its nodes: the server's xruns so far."""
    lines = text.splitlines()
    heads = [i for i, line in enumerate(lines) if line.split()[:2] == ["S", "ID"]]
    if not heads:
        return None
    rows = [line.split() for line in lines[heads[-1] + 1:]]
    return sum(int(row[8]) for row in rows if len(row) > 8 and row[8].isdigit())


def watch_recording(root: Path, name: str, seconds: float) -> None:
    """Journal the private audio server's xruns over a recording, from 2 s in (a new recorder counts its own at start)
    to its last seconds. A rise means the server, or a stream feeding it, missed a cycle, so the recording lost or
    gained time in 256-sample steps: a loaded host, not the mod."""
    def errors() -> int | None:
        try:
            return pw_top_errors(subprocess.run(["pw-top", "--batch-mode", "--iterations", "2"], capture_output=True,
                                                text=True, timeout=10, encoding="utf-8").stdout)
        except (OSError, subprocess.SubprocessError):
            return None
    if seconds < 5:
        return
    time.sleep(2)
    first, start = errors(), time.monotonic()
    time.sleep(max(0.0, seconds - 4.5 - (time.monotonic() - start)))
    with (root / "evidence/xruns.jsonl").open("a", encoding="utf-8") as log:
        log.write(json.dumps({"name": name, "first": first, "last": errors()}) + "\n")


def watch_growth(wav: Path, seconds: float = 3.0, gap: float = 0.002) -> None:
    """Journal a `record` WAV's size against the wall clock for its first seconds, to NAME.growth.json, so a check
    can put the recording on the clock its screen polls use (voice_checks.recording_start): the recorder writes each
    block once captured, so a block's arrival bounds when the recording began."""
    rows, end, last = [], time.time() + seconds, -1
    while time.time() < end:
        size = wav.stat().st_size if wav.exists() else 0
        if size != last:
            rows.append([time.time(), size])
            last = size
        time.sleep(gap)
    wav.with_suffix(".growth.json").write_text(json.dumps(rows), encoding="utf-8")


def recordings_dropped(root: Path) -> list[str]:
    """Recordings with lost samples, incomplete frame evidence or a timing failure."""
    evidence = root / "evidence"
    path = evidence / "xruns.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []
    dropped = {row["name"] for row in rows if row["first"] is not None and row["last"] is not None
               and row["last"] > row["first"]}
    for timing in evidence.glob("*.timing.json"):
        video = json.loads(local_path(root, f"evidence/{timing.name}").read_text(encoding="utf-8"))
        error = video.get("monitor", {}).get("max_error_ns", 0)
        if ("error" in video or error * av_sync.RATE >= 1_000_000_000
                or video.get("presents_missing") or video.get("unread_codes")):
            dropped.add(timing.name.removesuffix(".timing.json"))
    return sorted(dropped)


def log_frames(root: Path, stop: "threading.Event") -> None:
    """The supervisor's sampler: the runtime's frame count once a second, until stop is set."""
    block = None
    with (root / "evidence/fps.jsonl").open("a", encoding="utf-8") as log:
        while not stop.wait(1.0):
            try:
                with open(f"/proc/{game_pid()}/mem", "rb", buffering=0) as memory:
                    block = block or test_block(memory.fileno())
                    frames, = struct.unpack("<I", os.pread(memory.fileno(), 4, block + FRAME_COUNT))
            except (OSError, ValueError, RuntimeError):
                continue
            log.write(json.dumps({"time": time.time(), "frames": frames}) + "\n")
            log.flush()


def test_block(memory: int) -> int:
    """Address of a --test runtime's mailbox: its magic in the d3d9.dll image at its fixed base."""
    try:
        header = os.pread(memory, 4096, DLL_BASE)
    except OSError:
        header = b""
    if header[:2] != b"MZ":
        raise ValueError("no English runtime d3d9.dll at its base; is WINEDLLOVERRIDES=d3d9=n,b set?")
    for section in pe.sections(header):
        at = os.pread(memory, section["vsize"], DLL_BASE + section["rva"]).find(TEST_MAGIC)
        if at >= 0:
            block = DLL_BASE + section["rva"] + at
            layout = struct.unpack("<2I", os.pread(memory, 8, block + 16))
            if layout != (TEST_VERSION, TEST_SIZE):
                raise ValueError(f"test mailbox version/size {layout} does not match this harness")
            return block
    raise ValueError("the game has no test mailbox; build the runtime with --test")


TestOp = IntEnum("TestOp", {name.removeprefix("TEST_OP_"): value for name, value in DEFINES.items()
                            if name.startswith("TEST_OP_")})
TestResult = IntEnum("TestResult", {name.removeprefix("TEST_RESULT_"): value for name, value in DEFINES.items()
                                    if name.startswith("TEST_RESULT_")})
OP_REFUSALS = {
    TestOp.UNLOCK: {
        TestResult.IN_BATTLE:
            "a battle is loaded, with the models of the weapons it started with: a member switched in with a new "
            "weapon would crash the game; send unlock before the battle loads (keep life holds the player up)"},
    TestOp.MOUNT: {
        TestResult.BUSY:
            "a script or scene is playing, or the player's afterimage or switched-out member is still on the field "
            "(it would take the riding motion with no horse); retry",
        TestResult.NOT_FOUND: "no player in that slot",
        TestResult.RIDING_OR_HELD: "already riding, or held by or linked to another character",
        TestResult.NO_HORSE_HERE: "this stage or this spot allows no horse; move and retry",
        TestResult.NO_HORSE_CAME: "the game's horse call brought no horse (no free horse unit, or it refused here)",
        TestResult.MOUNT_FAILED: "the mount did not take"},
    TestOp.SWITCH: {
        TestResult.NOT_FOUND: "no such team member, or that one is already active",
        TestResult.OFFICER_DOWN: "that officer is down"},
    TestOp.DISPLAY: {
        TestResult.IN_BATTLE:
            "a battle is loaded, with its terrain windows allocated: leave to the menu before changing "
            "all_characters or long_distance",
        TestResult.BAD_VALUE: "fps must be one of 60, 120, 144, 165, 240, or monitor"},
}
KEEPS = {"life": DEFINES["KEEP_LIFE"], "clock": DEFINES["KEEP_CLOCK"], "no-defeat": DEFINES["KEEP_NO_DEFEAT"],
         "no-victory": DEFINES["KEEP_NO_VICTORY"], "rival": DEFINES["KEEP_RIVAL"]}
SWITCH_SECONDS = 5


def switch(memory: int, block: int, member: int) -> dict:
    """Switch player 0 to team member 0-2, resending until the game's switch gate lets it through."""
    def active() -> int:
        return struct.unpack("<I", os.pread(memory, 4, TEAM_ACTIVE))[0]

    was, deadline = active(), time.monotonic() + SWITCH_SECONDS
    while active() != member:
        if time.monotonic() >= deadline:
            raise RuntimeError(f"the game kept refusing the switch for {SWITCH_SECONDS} s (mid-attack, or a scene); retry")
        test_command(memory, block, TestOp.SWITCH, member, busy=SWITCH_SECONDS)
        settle = time.monotonic() + 0.5
        while active() != member and time.monotonic() < settle:
            time.sleep(0.02)
    return {"officer": member, "was": was}


def player_at(memory: int) -> tuple[float, float, float]:
    actor, = struct.unpack("<I", os.pread(memory, 4, UNITS + 0x14))
    if not actor:
        raise RuntimeError("the player has no unit; is a battle loaded?")
    return struct.unpack("<3f", os.pread(memory, 12, actor + ACTOR_AT))


def teleport(memory: int, block: int, x: float, z: float, facing: float, relative: bool) -> dict:
    """Put player 0, with its horse, at world x, z (or that far from where it stands) facing a heading in radians,
    and read back where the game set it down (y from the ground)."""
    if relative:
        here = player_at(memory)
        x, z = here[0] + x, here[2] + z
    test_command(memory, block, TestOp.TELEPORT, 0, struct.pack("<3f", x, z, facing), busy=10)
    return {"at": [round(v, 1) for v in struct.unpack("<3f", os.pread(memory, 12, block + 48))]}


def keep(memory: int, block: int, names: list[str]) -> dict:
    """Hold battle state every frame until the battle ends: the player's life, the time left, no defeat."""
    unknown = set(names) - set(KEEPS)
    if unknown:
        raise ValueError(f"keep takes {', '.join(KEEPS)} (none: stop keeping), not {', '.join(sorted(unknown))}")
    test_command(memory, block, TestOp.KEEP, sum(KEEPS[n] for n in set(names)))
    return {"keep": sorted(set(names))}


DISPLAY_FPS = (60, 120, 144, 165, 240)


def display(memory: int, block: int, fps: int | str | None = None,
            all_characters: bool | int | None = None, long_distance: bool | int | None = None,
            fast_menu: bool | int | None = None) -> dict:
    """Read or update live display settings via TestOp.DISPLAY. ``fps`` applies on the next pump even in battle;
    ``all_characters`` and ``long_distance`` apply on the next stage load and refuse changes while in battle;
    ``fast_menu`` uncaps non-battle menu/intro pacing while no input is held."""
    arg = 0
    if fps is not None:
        if isinstance(fps, bool):
            raise ValueError("fps must be one of 60, 120, 144, 165, 240, or monitor")
        if fps == "monitor":
            arg |= 1
        else:
            try:
                rate = int(fps)
            except (TypeError, ValueError) as exc:
                raise ValueError("fps must be one of 60, 120, 144, 165, 240, or monitor") from exc
            if rate not in DISPLAY_FPS:
                raise ValueError("fps must be one of 60, 120, 144, 165, 240, or monitor")
            arg |= rate
    if all_characters is not None:
        arg |= 0x20000 | (int(bool(all_characters)) << 16)
    if long_distance is not None:
        arg |= 0x80000 | (int(bool(long_distance)) << 18)
    if fast_menu is not None:
        arg |= 0x200000 | (int(bool(fast_menu)) << 20)
    test_command(memory, block, TestOp.DISPLAY, arg)
    packed, = struct.unpack("<I", os.pread(memory, 4, block + 48))
    rate = packed & 0xFFFF
    return {"fps": "monitor" if rate == 0 else rate, "all_characters": bool(packed & 0x10000),
            "long_distance": bool(packed & 0x20000), "fast_menu": bool(packed & 0x40000)}


def wait_frames(memory: int, block: int, count: int, seconds: float) -> dict:
    """Wait until the game presents ``count`` new frames, polling the mailbox frame counter directly."""
    if not isinstance(count, int) or isinstance(count, bool) or not 0 < count <= 60000:
        raise ValueError("wait-frames takes an integer from 1 to 60000")
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not 0 < seconds <= 600:
        raise ValueError("wait-frames seconds must be greater than 0 and at most 600")
    start, = struct.unpack("<I", os.pread(memory, 4, block + 24))
    deadline = time.monotonic() + seconds
    while True:
        now, = struct.unpack("<I", os.pread(memory, 4, block + 24))
        elapsed = (now - start) & 0xFFFFFFFF
        if elapsed >= count:
            return {"frames": elapsed, "from": start, "to": now}
        if time.monotonic() >= deadline:
            raise TimeoutError(f"only {elapsed} of {count} frames ran within {seconds:g} s")
        time.sleep(0.005)


def mount(memory: int, block: int, slot: int) -> dict:
    """Put player slot on its horse, and read back the horse it rides. The game holds the mount (busy,
    resent for up to 10 s) while a script or scene plays or the player's afterimage or switched-out member lives."""
    if slot not in (0, 1):
        raise ValueError("mount takes player slot 0 or 1")
    test_command(memory, block, TestOp.MOUNT, slot, busy=10)
    horse, = struct.unpack("<I", os.pread(memory, 4, CHARACTERS + CHARACTER_SIZE * slot + RIDING))
    return {"mounted": slot, "horse": hex(horse)}


CRASHES = {"fault": 1, "cxx": 2, "gs": 3}


def post_command(memory: int, block: int, op: int, arg: int = 0, data: bytes = b"") -> int:
    """Put one op in the mailbox for the game's next frame; the command number the game answers with."""
    command = (struct.unpack("<I", os.pread(memory, 4, block + 28))[0] + 1) & 0xFFFFFFFF
    os.pwrite(memory, struct.pack("<3I", op, arg, 0) + data, block + 36)
    os.pwrite(memory, struct.pack("<I", command), block + 28)
    return command


def send_without_waiting(memory: int, block: int, op: int, arg: int) -> None:
    """Post an op that ends the game, which therefore never answers it."""
    post_command(memory, block, op, arg)


def test_command(memory: int, block: int, op: int, arg: int = 0, data: bytes = b"", busy: float = 0) -> None:
    """Run one mailbox op on the game thread, at the game's next frame, retrying TestResult.BUSY for busy seconds."""
    if len(data) >= TEST_INPUT:
        raise ValueError(f"text must be under {TEST_INPUT} bytes in CP932")
    busy_until = time.monotonic() + busy
    while True:
        command, done = struct.unpack("<2I", os.pread(memory, 8, block + 28))
        if command != done:
            raise RuntimeError("the game has not run the previous test command yet; is it loading?")
        command = post_command(memory, block, op, arg, data.ljust(TEST_INPUT, b"\0"))
        deadline = time.monotonic() + TEST_COMMAND_SECONDS
        while struct.unpack("<I", os.pread(memory, 4, block + 32))[0] != command:
            if time.monotonic() >= deadline:
                raise TimeoutError("the game ran no frame for the test command; it runs once the game pumps again")
            time.sleep(0.01)
        result = struct.unpack("<I", os.pread(memory, 4, block + 44))[0]
        if result != TestResult.BUSY or time.monotonic() >= busy_until:
            break
        time.sleep(0.2)
    if result:
        raise Refused(result, f"the game refused test op {op}: " + (OP_REFUSALS.get(op, {}).get(result) or {
            TestResult.NO_SUCH_WINDOW: "use window 1 or 2",
            TestResult.UNKNOWN_OP: "unknown op, rebuild the runtime with this harness",
            TestResult.NO_BATTLE: "not in a battle, or the battle is already ending",
            TestResult.BUSY: "a script or scene is playing, or the event queue is full; retry",
            TestResult.NOT_FOUND:
                "no such sub-scene in this stage's event scene, or the game refused it" if op == TestOp.SCENE else
                "no such queued script in this stage; run scripts",
            TestResult.CAST_NOT_LOADED:
                "an officer that sub-scene casts is not on the field (no model loaded); the stage would not start it now",
        }.get(result, f"result {result}")))


def troops_near(memory: int, radius: float) -> int:
    """Units in use, the player aside, whose actor stands within radius of the player's (x and z, the larger)."""
    table = os.pread(memory, UNIT_SIZE * UNIT_COUNT, UNITS)
    at = []
    for i in range(UNIT_COUNT):
        flags, = struct.unpack_from("<I", table, i * UNIT_SIZE + 0xBC)
        actor, = struct.unpack_from("<I", table, i * UNIT_SIZE + 0x14)
        at.append(struct.unpack("<3f", os.pread(memory, 12, actor + ACTOR_AT)) if flags & 1 and actor else None)
    me = at[0]
    if me is None:
        raise RuntimeError("the player has no unit; is a battle loaded?")
    return sum(1 for p in at[1:] if p and max(abs(p[0] - me[0]), abs(p[2] - me[2])) <= radius)


def ring_reach(count: int, inner: int) -> int:
    """How far out (x or z, the larger) the runtime's square rings (troop_ring.h) place count troops, plus a spacing
    for float rounding."""
    half = inner
    while count > (ring := int(8 * half / SPAWN_SPACING)):
        count, half = count - ring, half + SPAWN_SPACING
    return half + SPAWN_SPACING


def spawn(memory: int, block: int, count: int, inner: int) -> dict:
    """Spawn enemy squads around the player, and count the troops near the player before and after."""
    if not 0 < count <= SPAWN_MAX or not 0 < inner < 0x10000:
        raise ValueError(f"spawn takes 1 to {SPAWN_MAX} troops and a nearest ring from 1 to 65535 units")
    reach = ring_reach(count + SPAWN_SQUAD - 1, inner) + SPAWN_SCATTER
    before = troops_near(memory, reach)
    test_command(memory, block, TestOp.TROOPS, count | inner << 16, busy=10)
    spawned, despawned, off_grid = struct.unpack("<3I", os.pread(memory, 12, block + 48))
    return {"asked": count, "spawned": spawned, "despawned": despawned, "off_grid_spots": off_grid,
            "near_before": before, "near_after": troops_near(memory, reach), "within": reach}


def stage_scripts(memory: int) -> dict:
    """The loaded stage's event scripts and the dialog and notice records each shows."""
    def u32s(address: int, count: int = 1) -> tuple:
        return struct.unpack(f"<{count}I", os.pread(memory, 4 * count, address))

    if not u32s(STAGE_DATA)[0]:
        raise RuntimeError("not in a battle")
    (stage,), (base, count), (events,) = u32s(STAGE), u32s(SCRIPT_TABLE, 2), u32s(SCRIPT_EVENTS)
    scripts = []
    for i, (offset, at) in enumerate(zip(u32s(base + 12, count), u32s(events, count), strict=True)):
        flags, kind, setup, immediate, _, n = os.pread(memory, 6, base + offset)
        rows = list(struct.iter_unpack("<8H", os.pread(memory, 16 * n, at)))
        scripts.append({"index": i, "type": kind, "fired": bool(flags & 1), "queued": not setup and not immediate,
                        "dialogs": [r[2] for r in rows if r[0] == 0x26],
                        "notices": [r[1] for r in rows if r[0] == 0x25]})
    return {"stage": stage, "scripts": scripts}


def english(raw: bytes) -> str:
    return decode_english(raw.split(b"\0")[0], "replace")


def screen(memory: int, block: int) -> dict:
    """Text and named textures the last frame drew, and the latest window texts set."""
    test_command(memory, block, TestOp.REPORT)
    data = os.pread(memory, TEST_SIZE, block)
    now, sets = struct.unpack_from("<I", data, 24)[0], struct.unpack_from("<I", data, TEST_HEADER.size - 4)[0]
    frame, texts, quads = struct.unpack_from("<3I", data, TEST_SNAPSHOT)
    windows = []
    for n in range(max(0, sets - TEST_SETS), sets):
        hook, caller, which, when, _, raw = TEST_TEXT.unpack_from(data, TEST_HEADER.size + n % TEST_SETS * TEST_TEXT.size)
        windows.append({"set": f"window {which}" if hook == 6 else "message box", "frame": when,
                        "caller": f"{caller:#x}", "text": english(raw)})
    drawn = []
    for n in range(min(texts, TEST_TEXTS)):
        hook, caller, x, y, width, raw = TEST_TEXT.unpack_from(data, TEST_SNAPSHOT + 12 + n * TEST_TEXT.size)
        drawn.append({"x": x, "y": y, "width": width, "caller": f"{caller:#x}", "text": english(raw),
                      **({"hook": "caption"} if hook == 4 else {})})
    named, unnamed = {}, {}
    for n in range(min(quads, TEST_QUADS)):
        at = TEST_SNAPSHOT + 12 + TEST_TEXTS * TEST_TEXT.size + n * TEST_QUAD.size
        _, caller, _, name, x, y, width, height = TEST_QUAD.unpack_from(data, at)
        found = named if name else unnamed
        key = (f"{name >> 16}.{name & 0xFFFF}" if name else None, x, y, width, height, f"{caller:#x}")
        found[key] = found.get(key, 0) + 1
    textures = [dict(zip(("texture", "x", "y", "width", "height", "caller"), key, strict=True), count=count)
                for key, count in named.items()]
    boxes = [dict(zip(("x", "y", "width", "height", "caller"), key[1:], strict=True), count=count) for key, count in unnamed.items()]
    return {"frame": frame, "frames_run": now, "texts": drawn, "textures": textures,
            "unnamed_quads": sum(unnamed.values()), "boxes": boxes,
            "dropped": {"texts": max(0, texts - TEST_TEXTS), "quads": max(0, quads - TEST_QUADS)},
            "windows": windows}


def wait_for(memory: int, block: int, text: str | None, texture: str | None, seconds: float,
             on_match=None) -> dict:
    """Poll frames until text is drawn or set in a window after the wait began, or texture is drawn.

    on_match runs straight after the matching poll, before the answer is built; the poll gap
    shrinks to 20 ms when it is set, so a capture lands within a few frames of the match."""
    deadline, start = time.monotonic() + seconds, None
    while True:
        seen = screen(memory, block)
        start = seen["frames_run"] if start is None else start
        if text is not None:
            recent = [w for w in seen["windows"] if w["frame"] >= start]
            hits = [t for t in seen["texts"] + recent if text in t["text"].replace("\n", " ")]
        else:
            hits = [q for q in seen["textures"] if q["texture"] == texture]
        if hits:
            found = {"frame": seen["frame"], "matches": hits}
            if on_match:
                found.update(on_match())
                found["frames_to_capture"] = screen(memory, block)["frames_run"] - seen["frames_run"]
            return found
        if time.monotonic() >= deadline:
            raise TimeoutError(f"not drawn within {seconds:g} s; run screen to see what is")
        time.sleep(0.02 if on_match else 0.1)


def capture_name(root: Path, name: object) -> Path:
    """The PNG path for a new capture; refuses an unsafe stem or an existing file."""
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", name):
        raise ValueError("capture name must be a short filename stem, without slashes")
    destination = local_path(root, f"evidence/{name}.png")
    if destination.exists():
        raise ValueError(f"capture already exists: {destination}")
    return destination


def check_capture_name(root: Path, name: object) -> None:
    """Raise ValueError unless capture_name accepts name."""
    capture_name(root, name)


def capture_png(root: Path, name: object) -> Path:
    destination = capture_name(root, name)
    subprocess.run(["gamescopectl", "screenshot", str(destination)], check=True, timeout=10)
    deadline = time.monotonic() + 10
    while not destination.exists() or not destination.read_bytes().endswith(
        b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
    ):
        if time.monotonic() >= deadline:
            raise TimeoutError("Gamescope did not produce the screenshot")
        time.sleep(0.1)
    return destination


def pad_plan(args: argparse.Namespace) -> list[str]:
    """The XInput or PlayStation model on --pad, and with --spare a second XInput identity bound but not linked."""
    spare = getattr(args, "spare", None)
    if spare and not getattr(args, "pad", None):
        raise ValueError("--spare needs --pad")
    if spare and (args.pad in HID_PADS or spare in HID_PADS):
        raise ValueError("--spare swaps two XInput identities; a PlayStation pad stays on --pad")
    models = [args.pad] if getattr(args, "pad", None) else []
    if spare:
        models.append(spare)
    return models


def plug_pad(root: Path, on: bool) -> dict:
    """Link or unlink the active pad's event node. The node is the host path; it points at the hidden bind."""
    session = json.loads((root / "evidence/session.json").read_text(encoding="utf-8"))
    node = session.get("pad")
    if not node:
        raise ValueError("this run has no pad; start it with run --pad")
    if on:
        Path(node).symlink_to(session.get("pad_hidden") or PAD_HIDDEN)
    else:
        Path(node).unlink()
    return {"plugged": on}


def reenumerate_pad(root: Path) -> dict:
    """Unlink the identity that is in and link the other one. From the game that is a disconnect and a new device,
    with a different vendor and product, which is what a dongle does when its first identity gives way to the second."""
    path = root / "evidence/session.json"
    session = json.loads(path.read_text(encoding="utf-8"))
    pads = session.get("pads") or []
    if len(pads) < 2:
        raise ValueError("this run has no second pad; start it with run --spare")
    active = session.get("pad_active", 0)
    current = Path(pads[active]["node"])
    if current.is_symlink():
        current.unlink()
    active = (active + 1) % len(pads)
    nxt = pads[active]
    link = Path(nxt["node"])
    if link.is_symlink():
        link.unlink()
    link.symlink_to(nxt["hidden"])
    session["pad_active"] = active
    session["pad"] = nxt["node"]
    session["pad_hidden"] = nxt["hidden"]
    write_json(path, session)
    write_json(root / "control/pad-active.json", {"index": active})
    return {"pad": nxt["model"], "index": active}


def perform(root: Path, request: dict) -> dict:
    action = request["action"]
    if action == "scripts":
        with open(f"/proc/{game_pid()}/mem", "rb", buffering=0) as memory:
            return stage_scripts(memory.fileno())
    if action in ("screen", "wait", "wait-frames", "display", "say", "notice", "win", "lose", "script", "scene",
                  "unlock", "spawn", "mount", "switch", "teleport", "keep", "crash", "slow-voice", "av-probe",
                  "lip-test", "stock-voices"):
        with open(f"/proc/{game_pid()}/mem", "r+b", buffering=0) as memory:
            block = test_block(memory.fileno())
            if action == "screen":
                return screen(memory.fileno(), block)
            if action == "wait-frames":
                return wait_frames(memory.fileno(), block, request["frames"], request.get("seconds", 30))
            if action == "display":
                return display(memory.fileno(), block, request.get("fps"), request.get("all_characters"),
                               request.get("long_distance"), request.get("fast_menu"))
            if action in ("script", "scene"):
                number = request["number"]
                if not isinstance(number, int) or not 0 <= number <= 0xFF:
                    raise ValueError(f"{action} takes a number from 0 to 255")
                test_command(memory.fileno(), block, TestOp.SCRIPT_INDEX if action == "script" else TestOp.SCENE, number,
                             busy=10)
                return {"queued": number} if action == "script" else {"scene": number}
            if action == "spawn":
                return spawn(memory.fileno(), block, request["count"], request.get("inner", SPAWN_INNER))
            if action == "mount":
                return mount(memory.fileno(), block, request.get("slot", 0))
            if action == "switch":
                return switch(memory.fileno(), block, request["member"])
            if action == "teleport":
                return teleport(memory.fileno(), block, request["x"], request["z"], request.get("facing", 0.0),
                                request.get("relative", False))
            if action == "keep":
                return keep(memory.fileno(), block, request["keep"])
            if action == "slow-voice":
                test_command(memory.fileno(), block, TestOp.SLOW_VOICE, request["ms"])
                return {"slow-voice": request["ms"]}
            if action == "lip-test":
                test_command(memory.fileno(), block, TestOp.LIP_STALL,
                             request["stall"] | request["event_clock"] << 16)
                return {"lip-test": {"stall": request["stall"], "event_clock": request["event_clock"]}}
            if action == "stock-voices":
                test_command(memory.fileno(), block, TestOp.STOCK_VOICES, request["on"])
                return {"stock-voices": request["on"]}
            if action == "av-probe":
                test_command(memory.fileno(), block, TestOp.AV_PROBE, request["mode"])
                return {"av-probe": request["mode"]}
            if action == "crash":
                send_without_waiting(memory.fileno(), block, TestOp.CRASH, CRASHES[request["how"]])
                return {"crash": request["how"]}
            if action == "unlock":
                test_command(memory.fileno(), block, TestOp.UNLOCK)
                return {"officers": "level 99, four weapons each"}
            if action == "wait":
                text, texture, seconds = request.get("text"), request.get("texture"), request["seconds"]
                if (text is None) == (texture is None) or not isinstance(text or texture, str):
                    raise ValueError("wait needs one of text or texture")
                if texture is not None and not re.fullmatch(r"\d+\.\d+", texture):
                    raise ValueError("texture is key.member, such as 4079.12")
                if not isinstance(seconds, (int, float)) or not 0 < seconds <= 600:
                    raise ValueError("wait seconds must be greater than 0 and at most 600")
                shot = request.get("capture")
                if shot is not None:
                    check_capture_name(root, shot)
                return wait_for(memory.fileno(), block, text, texture, seconds,
                                (lambda: {"path": str(capture_png(root, shot))}) if shot is not None else None)
            if action in ("win", "lose"):
                test_command(memory.fileno(), block, TestOp.SCRIPT_KIND, 7 if action == "win" else 8)
                return {"queued": action}
            if not isinstance(request["text"], str) or not request["text"]:
                raise ValueError("say and notice need text")
            test_command(memory.fileno(), block, TestOp.WINDOW, 1 if action == "say" else 2,
                         encode_english(request["text"]))
            return {"window": 1 if action == "say" else 2}
    if action == "reload":
        source = Path(request["table"])
        if not source.is_file():
            raise ValueError(f"no table at {source}")
        with open(f"/proc/{game_pid()}/mem", "rb", buffering=0) as memory:
            block = test_block(memory.fileno())
            before = struct.unpack("<I", os.pread(memory.fileno(), 4, block + TEST_RELOADS))[0]
            if before >= 8:
                raise ValueError("eight table reloads used, restart this disposable session")
            target = root / "game/wozmod/table.bin"
            partial = target.with_name("table.bin.partial")
            shutil.copyfile(source, partial)
            os.replace(partial, target)
            start = time.monotonic()
            while (now := struct.unpack("<I", os.pread(memory.fileno(), 4, block + TEST_RELOADS))[0]) == before:
                if time.monotonic() - start > RELOAD_SECONDS:
                    raise TimeoutError(f"table.bin not reloaded within {RELOAD_SECONDS} s; see wozmod/runtime.log")
                time.sleep(0.05)
            return {"reloads": now, "seconds": round(time.monotonic() - start, 2)}
    if action == "peek":
        length = request["length"]
        if not isinstance(length, int) or not 0 < length <= MAX_PEEK:
            raise ValueError(f"peek length must be 1 to {MAX_PEEK} bytes")
        address = game_range(request["address"], length)
        with open(f"/proc/{game_pid()}/mem", "rb", buffering=0) as memory:
            return {"address": f"{address:#x}", "hex": os.pread(memory.fileno(), length, address).hex()}
    if action == "poke":
        data = hex_bytes(request["hex"], MAX_POKE)
        address = game_range(request["address"], len(data))
        with open(f"/proc/{game_pid()}/mem", "r+b", buffering=0) as memory:
            before = os.pread(memory.fileno(), len(data), address)
            if os.pwrite(memory.fileno(), data, address) != len(data):
                raise OSError("short write to game memory")
        return {"address": f"{address:#x}", "before": before.hex(), "after": data.hex()}
    if action == "plug":
        return plug_pad(root, bool(request["on"]))
    if action == "reenumerate":
        return reenumerate_pad(root)
    if action == "find":
        return {"addresses": [f"{a:#x}" for a in find_bytes(game_pid(), hex_bytes(request["hex"], MAX_PATTERN))]}
    if action == "click":
        size = json.loads(local_path(root, "evidence/session.json").read_text(encoding="utf-8"))["render_size"]
        if not isinstance(size, list) or len(size) != 2 or any(type(value) is not int for value in size):
            raise ValueError("run has no valid render size for click input")
        width, height = size
        if not 0 < width <= 5120 or not 0 < height <= 2160:
            raise ValueError("click render size must fit 5120x2160")
        x, y = request["x"], request["y"]
        if type(x) is not int or type(y) is not int or not 0 <= x < width or not 0 <= y < height:
            raise ValueError(f"click coordinates must be integers inside {width}x{height}")
        click_point(x, y)
        return {"action": "click", "x": x, "y": y, "button": "left"}
    if action in ("key", "keys"):
        names = [request["key"]] if action == "key" else request["keys"]
        hold = float(request["hold"])
        gap = float(request["gap"]) if action == "keys" else 1.0
        settle = float(request["settle"]) if "settle" in request else gap
        if not isinstance(names, list) or not 0 < len(names) <= MAX_KEYS or not all(
            isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_]+", name) for name in names
        ):
            raise ValueError(f"use 1 to {MAX_KEYS} X keysyms, such as Return or Down")
        if not math.isfinite(hold) or not 0 < hold <= 2:
            raise ValueError("key hold must be greater than 0 and at most 2 seconds")
        if not math.isfinite(gap) or not 0.05 <= gap <= 2:
            raise ValueError("key gap must be from 0.05 to 2 seconds")
        if not math.isfinite(settle) or not 0 <= settle <= 10:
            raise ValueError("key settle must be from 0 to 10 seconds")
        tap_keys(names, hold, gap, settle)
    elif action == "pad":
        control = root / "control"
        write_json(control / "pad.json", dict(request, names=pad_names(request["names"])))
        deadline = time.monotonic() + 10 + len(request["names"]) * (request["hold"] + request["gap"])
        while (control / "pad.json").exists():
            if time.monotonic() >= deadline:
                raise TimeoutError("the supervisor did not take the pad input")
            time.sleep(0.02)
        done = json.loads((control / "pad-done.json").read_text(encoding="utf-8"))
        if done.get("error"):
            raise ValueError(done["error"])
        time.sleep(request["gap"])
    elif action == "capture":
        path, now = capture_png(root, request["name"]), time.time()
        recent = fps_summary(root, run_target(root), now - 3, now)
        return {"path": str(path), **({"fps": recent["median"], "slow": bool(recent["slow_seconds"])} if recent else {})}
    elif action == "record":
        name, seconds = request["name"], request["seconds"]
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", name):
            raise ValueError("record name must be a short filename stem, without slashes")
        if not isinstance(seconds, (int, float)) or not 0 < seconds <= 600:
            raise ValueError("record seconds must be greater than 0 and at most 600")
        destination = local_path(root, f"evidence/{name}.wav")
        if destination.exists():
            raise ValueError(f"recording already exists: {destination}")
        subprocess.Popen(["timeout", str(seconds), "parecord", "--device=musou_harness.monitor", "--latency-msec=20",
                          "--format=float32le", "--rate=48000", "--channels=2", "--file-format=wav", str(destination)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        threading.Thread(target=watch_recording, args=(root, name, seconds), daemon=True).start()
        threading.Thread(target=watch_growth, args=(destination,), daemon=True).start()
        return {"path": str(destination), "seconds": seconds}
    elif action == "video":
        name, seconds = request["name"], request["seconds"]
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", name):
            raise ValueError("video name must be a short filename stem, without slashes")
        if not isinstance(seconds, (int, float)) or not 0 < seconds <= 600:
            raise ValueError("video seconds must be greater than 0 and at most 600")
        destination = local_path(root, f"evidence/{name}.mkv")
        if destination.exists():
            raise ValueError(f"video already exists: {destination}")
        session = json.loads((root / "evidence/session.json").read_text(encoding="utf-8"))
        pipeline = video_encoder.encoder(*session["output_size"], session["target_fps"])
        ring = None
        if request.get("tick_frames"):
            if any(t.is_alive() for t in FINISHING):
                raise ValueError("wait for the previous video to finish")
            w, h = session["output_size"]
            hz = session["target_fps"]
            if hz <= 60 or w > 1920 or h > 1080 or session["render_size"] != [w, h]:
                raise ValueError("tick recording requires --video at up to 1920x1080 and a target above 60")
            helper = root / "tmp/tick-capture"
            if not helper.exists():
                build_capture(helper, "tick_capture.c", "gstreamer-app-1.0")
            ring = local_path(root, "game/frames.bin")
            with ring.open("xb") as f:
                f.truncate(4096 + w * h * 4 * 8)
        log_path, ended = local_path(root, "game/lipav.log"), 0
        try:
            ended = log_path.read_text(errors="replace", encoding="utf-8").count("E probe ended") if log_path.exists() else 0
            with open(f"/proc/{game_pid()}/mem", "r+b", buffering=0) as memory:
                bits = DEFINES["AV_LOG"] | DEFINES["AV_PAINT"] | (DEFINES["AV_SAMPLE"] if ring else 0)
                test_command(memory.fileno(), test_block(memory.fileno()), TestOp.AV_PROBE,
                             bits | (int(seconds) + 2) << DEFINES["AV_SECONDS_SHIFT"])
            probe = True
        except (ValueError, Refused):
            if ring:
                ring.unlink()
                raise ValueError("tick recording requires a test runtime") from None
            probe = False
        picture = destination.with_suffix(".raw.mkv") if probe else destination
        if probe:
            monitor = root / "tmp/sink-clock"
            if not monitor.exists():
                build_monitor(monitor)
            tail = ["!", "matroskamux", "!", "filesink", f"location={picture}"]
        else:
            tail = ["!", "queue", "!", "mux.", "pulsesrc", "device=musou_harness.monitor", "do-timestamp=true", "!",
                    "audioconvert", "!", "opusenc", "bitrate=192000", "!", "queue", "!", "mux.",
                    "matroskamux", "name=mux", "!", "filesink", f"location={picture}"]
        if ring:
            command = ["timeout", "-k", "3", str(seconds + 10), str(helper), str(w), str(h), str(hz),
                       str(ring), str(seconds), "appsrc", "name=input", "is-live=true", "format=time",
                       f"caps=video/x-raw,format=BGRx,width={w},height={h},framerate={hz}/1", "!", *pipeline, *tail]
        else:
            trace = os.environ.get("WOZMOD_VIDEO_TRACE") == "1"
            source = ["identity", "name=received", "silent=false", "!"] if trace else []
            encoded = ["!", "identity", "name=encoded", "silent=false"] if trace else []
            # Offered NV12, Gamescope adds a conversion pass to every frame, which slows the game:
            # https://github.com/ValveSoftware/gamescope/blob/3.16.17/src/rendervulkan.cpp#L3866
            command = ["timeout", "-s", "INT", str(seconds), "gst-launch-1.0", "-e", *(["-v"] if trace else []),
                       "pipewiresrc", "use-bufferpool=false", "target-object=gamescope", "do-timestamp=true", "!",
                       "video/x-raw,format=BGRx", "!", *source, "queue", "!", *pipeline, *encoded, *tail]
        with local_path(root, f"evidence/{name}.log").open("w", encoding="utf-8") as log:
            recorder = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        threading.Thread(target=watch_recording, args=(root, name, seconds), daemon=True).start()
        if probe:
            sink = destination.with_suffix(".sink.f32")
            with sink.open("wb") as audio:
                reader = subprocess.Popen(["timeout", str(seconds + 5), str(monitor), str(seconds),
                                           str(sink.with_suffix(".json"))], stdout=audio)
            finisher = threading.Thread(target=finish_video, args=(recorder, reader, log_path, ended, destination, ring))
            FINISHING.append(finisher)
            finisher.start()
        return {"path": str(destination), "seconds": seconds, "clock": "game" if probe else "arrival",
                "source": "ticks" if ring else "screen", "encoder": " ".join(pipeline)}
    elif action not in ("status", "stop"):
        raise ValueError(f"unknown action: {action}")
    return {"action": action}


FINISHING: list[threading.Thread] = []


def build_monitor(destination: Path) -> None:
    build_capture(destination, "sink_clock.c", "libpipewire-0.3 >= 1.0.5")


def build_capture(destination: Path, source: str, package: str) -> None:
    import shlex

    flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", package],
                                    text=True, encoding="utf-8")
    subprocess.run(["cc", "-O2", str(Path(__file__).with_name(source)), *shlex.split(flags),
                    "-o", str(destination)], check=True)


def finish_video(recorder: subprocess.Popen, reader: subprocess.Popen, log: Path, ended: int, destination: Path,
                 ring: Path | None = None) -> None:
    """Once the picture and the sound are recorded and the probe has written its last rows, the video on the game's
    clock (av_sync.retime_files); the raw recordings go once it is made, and stay, with the error, if it fails."""
    video_status = recorder.wait()
    audio_status = reader.wait()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and log.read_text(errors="replace", encoding="utf-8").count("E probe ended") <= ended:
        time.sleep(0.25)
    if ring:
        ring.unlink(missing_ok=True)
    try:
        if ring and video_status:
            raise ValueError(f"tick recorder exited {video_status}, see {destination.stem}.log")
        if audio_status:
            raise ValueError(f"PipeWire monitor exited {audio_status}")
        av_sync.retime_files(destination, log)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = exc.stderr.decode(errors="replace")[-400:] if getattr(exc, "stderr", None) else ""
        write_json(destination.with_suffix(".timing.json"), {"error": str(exc), "stderr": detail})


def start_audio(root: Path) -> None:
    """Keep Wine's audio backend available without host playback. Call it before Gamescope starts: Gamescope connects to
    PipeWire once, at its start, for its screen stream."""
    runtime = os.environ["XDG_RUNTIME_DIR"]
    os.environ["PULSE_SERVER"] = f"unix:{runtime}/pulse/native"
    daemons: dict[str, subprocess.Popen[bytes]] = {}

    def start(name: str) -> None:
        with (root / f"evidence/{name}.log").open("w", encoding="utf-8") as log:
            daemons[name] = subprocess.Popen([name], stdout=log, stderr=subprocess.STDOUT)

    def wait(ready: Callable[[], bool], what: str) -> None:
        deadline = time.monotonic() + 10
        while not ready():
            for name, process in daemons.items():
                if process.poll() is not None:
                    raise RuntimeError(f"{name} exited before {what}; see evidence/{name}.log")
            if time.monotonic() >= deadline:
                raise TimeoutError(f"{what} did not happen within 10 s")
            time.sleep(0.1)

    start("pipewire")
    wait(lambda: all(Path(runtime, s).is_socket() for s in ("pipewire-0", "pipewire-0-manager")), "PipeWire listening")
    start("wireplumber")
    start("pipewire-pulse")
    wait(lambda: Path(runtime, "pulse/native").is_socket(), "the PulseAudio socket appearing")
    subprocess.run(
        ["pactl", "load-module", "module-null-sink", "sink_name=musou_harness", "format=float32le", "rate=48000", "channels=2"],
        check=True, timeout=10, stdout=subprocess.DEVNULL,
    )
    wait(lambda: not subprocess.run(["pactl", "set-default-sink", "musou_harness"], timeout=10,
                                    stderr=subprocess.DEVNULL).returncode, "musou_harness becoming the default sink")


def serve(root: Path) -> int:
    """Internal entry point, invoked only within the isolated compositor."""
    if (
        not os.environ.get("GAMESCOPE_WAYLAND_DISPLAY")
        or os.environ.get("MUSOU_HARNESS_ROOT") != str(root)
    ):
        raise ValueError("serve requires the harness Gamescope environment")
    control = root / "control"
    session_path = root / "evidence/session.json"
    session = json.loads(session_path.read_text(encoding="utf-8")) if session_path.is_file() else {}
    idle, target = session.get("idle_seconds"), session.get("target_fps", 60)
    # Yama lets a process read the memory of its descendants only, and Wine may start the game through a process that
    # exits: https://docs.kernel.org/admin-guide/LSM/Yama.html
    pr_set_child_subreaper = 36
    if ctypes.CDLL(None, use_errno=True).prctl(pr_set_child_subreaper, 1, 0, 0, 0):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    sampling = threading.Event()
    threading.Thread(target=log_frames, args=(root, sampling), daemon=True).start()
    with (root / "evidence/launcher.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            ["bash", str(root / "launch.sh")], cwd=root,
            stdout=log, stderr=subprocess.STDOUT,
        )
        try:
            write_json(control / "ready.json", {"display": os.environ.get("DISPLAY")})
            busy_until = time.monotonic()
            while process.poll() is None:
                path = control / "request.json"
                if not path.exists():
                    if idle and time.monotonic() - busy_until > idle:
                        write_json(root / "evidence/game-exit.json", {"stopped": True, "idle": idle, "time": time.time()})
                        return 0
                    time.sleep(0.02)
                    continue
                request = json.loads(path.read_text(encoding="utf-8"))
                response = {"id": request.get("id"), "ok": False}
                try:
                    response.update(perform(root, request), ok=True)
                except (
                    OSError, ValueError, KeyError, TypeError,
                    RuntimeError, subprocess.SubprocessError,
                ) as exc:
                    response["error"] = str(exc)
                    if isinstance(exc, Refused):
                        response["refused"] = exc.result
                busy_until = time.monotonic() + (float(request.get("seconds", 0)) if request.get("action") in
                                                 ("record", "video") else 0)
                if request.get("action") == "stop":
                    response.update(fps=fps_summary(root, target), slow_recordings=recordings_slow(root, target),
                                    dropped_recordings=recordings_dropped(root),
                                    pending_videos=sorted(p.name.removesuffix(".raw.mkv")
                                                          for p in (root / "evidence").glob("*.raw.mkv")
                                                          if not p.with_suffix("").with_suffix(".timing.json").exists()))
                with (root / "evidence/actions.jsonl").open("a", encoding="utf-8") as journal:
                    journal.write(json.dumps({
                        "time": time.time(), "request": request,
                        "response": response,
                    }) + "\n")
                write_json(control / "response.json", response)
                path.unlink()
                if request.get("action") == "stop" and response["ok"]:
                    write_json(root / "evidence/game-exit.json", {"stopped": True, "time": time.time()})
                    return 0
            write_json(root / "evidence/game-exit.json", {"returncode": process.returncode, "time": time.time()})
            return process.returncode
        finally:
            sampling.set()
            (control / "ready.json").unlink(missing_ok=True)
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def last_actions(root: Path, count: int = 3) -> list[str]:
    """The run's last journaled requests, as `action args -> ok|error`."""
    journal = root / "evidence/actions.jsonl"
    lines = journal.read_text(encoding="utf-8").splitlines()[-count:] if journal.is_file() else []
    out = []
    for line in lines:
        entry = json.loads(line)
        request, response = entry["request"], entry["response"]
        detail = request.get("keys") or request.get("key") or request.get("name") or request.get("number") or ""
        out.append(f"{request['action']} {detail}".strip() + f" -> {'ok' if response['ok'] else response.get('error')}")
    return out


def hold_for_supervisor(root: Path, code: int) -> None:
    """Report the server's end and wait to be killed. gamescope 3.16 on NVIDIA segfaults in its own
    exit path once its child exits (the CVulkanDevice destructor, or the pipeline-compile thread on
    an early exit), so the compositor's child never exits: the supervisor SIGKILLs the sandbox."""
    for finisher in FINISHING:
        finisher.join(timeout=300)
    write_json(root / "control/serve-exit.json", {"returncode": code})
    while True:
        time.sleep(1)


def exit_record(root: Path, returncode: int | None, interrupted: bool) -> dict:
    """Why a run ended. The harness exits with the server's code after both a crash and a quit; the game's own exit
    status (evidence/game-exit.json, written inside the sandbox) separates them. The reason is "unknown" when the
    compositor or the sandbox ended before the game did: see evidence/harness.log."""
    path = root / "evidence/game-exit.json"
    game = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    if game and game.get("idle"):
        reason = "idle"
    elif game and game.get("stopped"):
        reason = "stopped"
    elif game:
        reason = "quit" if game["returncode"] == 0 else "crash"
    elif interrupted:
        reason = "interrupted"
    elif returncode in (124, 137):
        reason = "timeout"
    else:
        reason = "unknown"
    record = {"returncode": returncode, "reason": reason, "last_actions": last_actions(root)}
    if game and "returncode" in game:
        record["game_returncode"] = game["returncode"]
    if summary := fps_summary(root, run_target(root)):
        record["fps"] = summary
    return record


def exit_info(root: Path) -> dict | None:
    """The exit_record the supervisor wrote as it ended, or None before then."""
    path = root / "evidence/exit.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def describe_exit(record: dict) -> str:
    """An exit record's reason, with the game's own exit status when it has one."""
    code = f" (game exit status {record['game_returncode']})" if "game_returncode" in record else ""
    fps = record.get("fps")
    rate = (f"; {fps['median']} fps median, lowest {fps['lowest']}, {fps['slow_seconds']} of {fps['seconds']} s slow "
            f"(target {fps['target']}; {fps.get('loading_seconds', 0)} s loading)" if fps else "")
    return f"{record.get('reason', 'unknown')}{code}{rate}"


def ended(root: Path) -> str | None:
    """A one-line account of a finished run, or None while it has not ended."""
    record = exit_info(root)
    if record is None and (root / "evidence/game-exit.json").is_file():
        record = exit_record(root, None, False)
    if record is None:
        return None
    last = "; ".join(record.get("last_actions", [])) or "none"
    return f"the run has ended: {describe_exit(record)}; last actions: {last}"


SLOTS = machine_lock.SLOTS
_MEASURE_SWITCH = threading.local()


def take_slot(holder: str = "", poll: float = 1.0) -> tuple[int, int]:
    """Wait for a free game slot and lock it: (descriptor, slot index). The lock lasts until the process ends."""
    return machine_lock.take(SLOTS, holder, poll)


def slot_holders() -> list[str]:
    """Who holds each busy game slot, and for how long: `run-name (12 min)`."""
    return machine_lock.holders(SLOTS)


def request_measure(root: Path, on: bool, what: str = "", timeout: float = 600) -> dict:
    """Ask a running game supervisor to upgrade its shared game lock to an exclusive measuring lock (on=True) or drop
    back to shared (on=False), so boot and routing stay shared and only the timed window holds the machine alone."""
    control = root / "control"
    if not control.is_dir():
        raise ValueError(f"{root} has no running harness control directory")
    token = uuid.uuid4().hex
    done_path = control / "measure-done.json"
    done_path.unlink(missing_ok=True)
    write_json(control / "measure.json", {"id": token, "on": on, "what": what, "timeout": timeout})
    deadline = time.monotonic() + timeout
    while True:
        if done_path.is_file():
            try:
                reply = json.loads(done_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                reply = None
            if isinstance(reply, dict) and reply.get("id") == token:
                done_path.unlink(missing_ok=True)
                if reply.get("error"):
                    raise RuntimeError(reply["error"])
                return {"ok": True, "exclusive": bool(reply.get("exclusive"))}
        if reason := ended(root):
            raise RuntimeError(reason)
        if time.monotonic() >= deadline:
            raise TimeoutError("the supervisor did not answer the measure lock request")
        time.sleep(0.05)


def run(root: Path, args: argparse.Namespace) -> int:
    """Launch the game in root, wait for its end and return the exit code. A root serves one launch: its control/ and
    evidence/ must not exist yet. MUSOU_HARNESS_HZ overrides the screen's refresh rate, which otherwise is the frame
    rate the game's display.fps setting asks for."""
    game = args.game.resolve(strict=True)
    if not game.is_dir() or not game.is_relative_to(root):
        raise ValueError("--game must be a disposable directory inside --root")
    launcher = local_path(root, "launch.sh")
    if not launcher.is_file():
        raise ValueError("prepare and review a run-local launch.sh first")
    lock, slot = take_slot(root.name)
    try:
        with contextlib.ExitStack() as stack:
            state: dict[str, object] = {"kind": None, "row": None}

            def enter(kind: machine_lock.Kind, what: str, cancel: Callable[[], bool] | None = None) -> None:
                stack.close()
                state["kind"] = kind
                state["row"] = stack.enter_context(machine_lock.holding(kind, what, poll=0.2 if cancel else 1.0,
                                                                        cancel=cancel))

            def switch(on: bool, what: str, cancel: Callable[[], bool] | None = None,
                       stopping: Callable[[], bool] | None = None) -> bool:
                if on:
                    if state["kind"] != "measure":
                        try:
                            enter("measure", what or f"measure {root.name}", cancel=cancel)
                        except BaseException:
                            state["kind"] = None
                            if stopping is None or not stopping():
                                enter("game", f"game {root.name}", cancel=stopping)
                            raise
                    return True
                if state["kind"] == "measure":
                    enter("game", f"game {root.name}", cancel=stopping)
                return False

            enter("game", f"game {root.name}")
            write_json(root / "slot.json", {"slot": slot, "time": time.time()})
            previous = getattr(_MEASURE_SWITCH, "fn", None)
            _MEASURE_SWITCH.fn = switch
            try:
                code = launch_in_slot(root, args, game, launcher, slot)
            finally:
                _MEASURE_SWITCH.fn = previous
            if isinstance(state["row"], dict):
                state["row"]["status"] = code
            return code
    finally:
        os.close(lock)


AUDIO_DAEMONS = ("pipewire", "wireplumber", "pipewire-pulse")
RTKIT = ["busctl", "call", "--system", "org.freedesktop.RealtimeKit1", "/org/freedesktop/RealtimeKit1",
         "org.freedesktop.RealtimeKit1"]


def raise_audio_priority(root: Path, raised: dict[int, str]) -> None:
    """Give the run's private audio server the priority a desktop session gives its own: each daemon's data-loop
    threads real-time (SCHED_RR 20) and its main thread nice -11, through rtkit. Without it the server inherits
    run_check's nice 10 and, on a busy host, misses 5 ms graph cycles, so recordings lose time in 256-sample steps.
    Runs outside the sandbox because rtkit takes host thread ids, which the sandbox's PID namespace hides; falls back
    to the lowest nice RLIMIT_NICE allows. ``raised`` (thread id -> what it got) makes a repeat skip done threads."""
    tag = f"MUSOU_HARNESS_ROOT={root}".encode()
    floor = 20 - resource.getrlimit(resource.RLIMIT_NICE)[0]
    before = len(raised)
    for proc in Path("/proc").iterdir():
        try:
            if (not proc.name.isdigit() or (proc / "comm").read_text(encoding="utf-8").strip() not in AUDIO_DAEMONS
                    or tag not in (proc / "environ").read_bytes().split(b"\0")):
                continue
            pid = int(proc.name)
            threads = [(int(task.name), (task / "comm").read_text(encoding="utf-8").strip()) for task in (proc / "task").iterdir()]
        except (OSError, ValueError):
            continue
        for tid, name in threads:
            loop = name.startswith("data-loop")
            if tid in raised or not (loop or tid == pid):
                continue
            # rtkit refuses a process whose RLIMIT_RTTIME is over 200 ms:
            # https://github.com/heftig/rtkit/blob/master/rtkit-daemon.c
            with contextlib.suppress(OSError):
                resource.prlimit(pid, resource.RLIMIT_RTTIME, (200000, 200000))
            call = ["MakeThreadRealtimeWithPID", "ttu", str(pid), str(tid), "20"] if loop else \
                   ["MakeThreadHighPriorityWithPID", "tti", str(pid), str(tid), "-11"]
            if not subprocess.run(RTKIT + call, capture_output=True, timeout=5).returncode:
                raised[tid] = "SCHED_RR 20" if loop else "nice -11"
                continue
            try:
                os.setpriority(os.PRIO_PROCESS, tid, max(floor, -11))
                raised[tid] = f"nice {max(floor, -11)} (rtkit refused)"
            except OSError as exc:
                raised[tid] = f"unchanged ({exc.strerror})"
    if len(raised) != before:
        write_json(root / "evidence/audio-priority.json", {str(tid): got for tid, got in raised.items()})


def launch_in_slot(root: Path, args: argparse.Namespace, game: Path, launcher: Path, slot: int) -> int:
    if args.target != XENIA:
        verify_copy(root, game)
    for name in ("tmp", "runtime", "home", "prefix"):
        local_path(root, name).mkdir(mode=0o700, exist_ok=True)
    local_path(root, "control").mkdir(mode=0o700)
    local_path(root, "evidence").mkdir(mode=0o700)
    size = getattr(args, "size", None)
    render_size = (1280, 720) if args.target == XENIA else size or (1920, 1080)
    fsr = args.target != XENIA and not getattr(args, "video", False) and not size
    output_size = (3840, 2160) if fsr else render_size
    identity = {"target": args.target, "game": str(game), "root": str(root),
                "launch_sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
                "timeout_seconds": args.timeout, "render_size": render_size,
                "output_size": output_size, "fsr": fsr, "target_fps": target_fps(game),
                "idle_seconds": getattr(args, "idle", None)}
    models = pad_plan(args)
    if getattr(args, "route_input", "keys") == "pad" and not models:
        raise ValueError("--route-input pad needs --pad")
    hidden = [PAD_HIDDEN] if len(models) == 1 else list(PAD_HIDDEN_SLOTS[:len(models)])
    pads: list = []
    try:
        for model in models:
            pads.append((HidPad if model in HID_PADS else VirtualPad)(model))
    except BaseException:
        for made in pads:
            made.close()
        raise
    described = [{"model": model, "node": device.node, "hidden": hide}
                 for model, device, hide in zip(models, pads, hidden, strict=True)]
    identity["pad"] = described[0]["node"] if described else None
    identity["pad_hidden"] = described[0]["hidden"] if described else None
    identity["pad_active"] = 0
    identity["pads"] = described
    identity["route_input"] = getattr(args, "route_input", "keys")
    write_json(root / "evidence/session.json", identity)
    runtime = f"/run/user/{os.getuid()}"
    shader_cache = _shared_shader_cache()
    dxvk_cache = root / "home/cache/dxvk" if shader_cache else root / "home/cache"
    command = [
        "timeout", "--kill-after=10", str(args.timeout), "bwrap",
        "--die-with-parent", "--new-session", "--unshare-pid",
        "--unshare-net", "--unshare-ipc", "--ro-bind", "/", "/",
        "--bind", str(root), str(root), "--bind", str(root / "tmp"), "/tmp",
        "--bind", str(root / "runtime"), runtime,

        "--dev", "/dev", "--proc", "/proc",
    ]
    if shader_cache:
        for name in ("nvidia", "dxvk", "mesa_shader_cache", "mesa_shader_cache_db", "mesa_shader_cache_sf"):
            shared_sub = shader_cache / name
            shared_sub.mkdir(parents=True, exist_ok=True)
            target_sub = root / "home/cache" / name
            target_sub.mkdir(parents=True, exist_ok=True)
            command += ["--bind", str(shared_sub), str(target_sub)]
    fixtures = root / "fixtures.json"
    for part, lower in (json.loads(fixtures.read_text(encoding="utf-8")).get("overlays", {}) if fixtures.is_file() else {}).items():
        upper, scratch = local_path(root, part), local_path(root, f"overlay-work/{part}")
        scratch.mkdir(parents=True)
        command += ["--overlay-src", lower, "--overlay", str(upper), str(scratch), str(upper)]
    for device in (
        "/dev/dri", "/dev/nvidia0", "/dev/nvidiactl", "/dev/nvidia-modeset",
        "/dev/nvidia-uvm", "/dev/nvidia-uvm-tools",
    ):
        if Path(device).exists():
            command += ["--dev-bind", device, device]
    if pads:
        command += ["--dir", "/dev/input"]
        for device, hide in zip(pads, hidden, strict=True):
            command += ["--dev-bind", device.node, hide]
        if not args.unplugged:
            command += ["--symlink", hidden[0], pads[0].node]
    for variable in (
        "DISPLAY", "WAYLAND_DISPLAY", "GAMESCOPE_WAYLAND_DISPLAY", "XAUTHORITY",
        "DBUS_SESSION_BUS_ADDRESS", "PULSE_SERVER", "PIPEWIRE_REMOTE",
    ):
        command += ["--unsetenv", variable]
    environment = {
        "MUSOU_HARNESS_ROOT": str(root), "GAME_DIR": str(game),
        "XDG_RUNTIME_DIR": runtime, "PULSE_SERVER": "unix:/nonexistent",
        "HOME": str(root / "home"), "XDG_CACHE_HOME": str(root / "home/cache"),
        "XDG_CONFIG_HOME": str(root / "home/config"), "XDG_STATE_HOME": str(root / "home/state"),
        "WINEPREFIX": str(root / "prefix"), "WINEARCH": "win64",
        "DXVK_LOG_PATH": str(root / "evidence"), "DXVK_STATE_CACHE_PATH": str(dxvk_cache),

    }
    for key, value in environment.items():
        command += ["--setenv", key, value]
    hz = "60" if args.target == XENIA else os.environ.get("MUSOU_HARNESS_HZ") or str(target_fps(game))
    if not hz.isdigit() or not 30 <= int(hz) <= 360:
        raise ValueError("MUSOU_HARNESS_HZ must be a refresh rate from 30 to 360")
    command += ["dbus-run-session", "--", sys.executable, str(Path(__file__).resolve()), "_audio", "--root", str(root),
                "gamescope", "--backend", "headless",
                "-W", str(output_size[0]), "-H", str(output_size[1]),
                "-w", str(render_size[0]), "-h", str(render_size[1])]
    if fsr:
        command += ["-F", "fsr"]
    command += ["-r", hz, "--",
                sys.executable, str(Path(__file__).resolve()), "_serve", "--root", str(root)]

    def interrupted(signum: int, frame: object) -> None:
        raise KeyboardInterrupt

    served = root / "control/serve-exit.json"
    served.unlink(missing_ok=True)
    previous_handler = signal.signal(signal.SIGTERM, interrupted)
    code = None
    try:
        with (root / "evidence/harness.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                command, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,
                preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (0, 0)),
            )
            try:
                active, raised = 0, {}
                audio_until, audio_next = time.monotonic() + 60, 0.0
                while process.poll() is None and not served.exists():
                    if audio_next <= time.monotonic() < audio_until:
                        raise_audio_priority(root, raised)
                        audio_next = time.monotonic() + 1
                    which = root / "control/pad-active.json"
                    if which.is_file():
                        try:
                            chosen = int(json.loads(which.read_text(encoding="utf-8"))["index"])
                            if 0 <= chosen < len(pads):
                                active = chosen
                        except (OSError, ValueError, KeyError, TypeError):
                            pass
                        which.unlink(missing_ok=True)
                    request = root / "control/pad.json"
                    if pads and request.exists():
                        taken = json.loads(request.read_text(encoding="utf-8"))
                        done = {"id": taken.get("id")}
                        try:
                            pads[active].tap(pad_names(taken["names"]), float(taken["hold"]), float(taken["gap"]),
                                             float(taken.get("stir", 0)))
                        except (OSError, ValueError, KeyError) as exc:
                            done["error"] = str(exc)
                        write_json(root / "control/pad-done.json", done)
                        request.unlink()
                    measure_req = root / "control/measure.json"
                    if measure_req.exists():
                        taken = json.loads(measure_req.read_text(encoding="utf-8"))
                        measure_req.unlink(missing_ok=True)
                        done = {"id": taken.get("id")}
                        switch = getattr(_MEASURE_SWITCH, "fn", None)
                        wait_deadline = time.monotonic() + float(taken.get("timeout", 600))
                        stopping = lambda: served.exists() or process.poll() is not None
                        cancel = lambda: stopping() or time.monotonic() >= wait_deadline
                        try:
                            if switch is None:
                                raise RuntimeError("this session has no supervisor lock controller")
                            done["exclusive"] = switch(bool(taken.get("on")), str(taken.get("what") or ""),
                                                       cancel, stopping)
                        except (OSError, ValueError, RuntimeError) as exc:
                            done["error"] = str(exc)
                        write_json(root / "control/measure-done.json", done)
                    time.sleep(0.02)
                if served.exists():
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    code = json.loads(served.read_text(encoding="utf-8"))["returncode"]
                    return code
                return process.returncode
            finally:
                interrupted = process.poll() is None
                if interrupted:
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                write_json(root / "evidence/exit.json", exit_record(root, process.returncode if code is None else code, interrupted))
    finally:
        signal.signal(signal.SIGTERM, previous_handler)
        (root / "control/ready.json").unlink(missing_ok=True)
        for device in pads:
            device.close()


class NotReady(ValueError):
    """The run is still starting or busy: the same request may succeed later."""


def send(root: Path, request: dict, timeout: float) -> dict:
    control = local_path(root, "control")
    deadline = time.monotonic() + timeout
    with (control / "client.lock").open("a", encoding="utf-8") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("another agent holds this run's control lock") from None
                time.sleep(0.1)
        if not (control / "ready.json").exists():
            if reason := ended(root):
                raise ValueError(reason)
            raise NotReady("harness is not ready; read evidence/harness.log and launcher.log")
        if (control / "request.json").exists():
            raise NotReady("an earlier command is pending; do not replay it")
        request = dict(request, id=uuid.uuid4().hex)
        write_json(control / "request.json", request)
        while time.monotonic() < deadline:
            response_path = control / "response.json"
            if response_path.exists():
                response = json.loads(response_path.read_text(encoding="utf-8"))
                if response.get("id") == request["id"] and not (control / "request.json").exists():
                    return response
            time.sleep(0.02)
        raise TimeoutError("no acknowledgement; command outcome is unknown, do not repeat input")


TOUR = [
    (["Escape"], {"texture": "4085.0"}, "title"),
    (["Return"], {"texture": routes.MENU}, None),
    (["Up", "Up", "Return"], {"texture": "4079.171"}, "options"),
    (["Return"], {"texture": "4069.14"}, "game-settings"),
    (["Escape", "Escape"], {"texture": routes.MENU}, None),
    (["Down", "Down", "Return"], {"texture": "4082.0"}, "story-select"),
    (["Return"], {"texture": "4079.170"}, "camp"),
    (["Escape"], {"texture": "4082.0"}, None),
    (["Escape"], {"texture": routes.MENU}, None),
    (["Down", "Down", "Return"], {"texture": "4094.5"}, "dream-select"),
    (["Escape"], {"texture": routes.MENU}, None),
    (["Down", "Down", "Down", "Return"], {"texture": "4079.169"}, "gallery"),
    (["Escape"], {"texture": routes.MENU}, None),
    (["Up", "Up", "Up", "Return"], {"texture": "4094.5"}, None),
    (["Return"], None, None),
    (["Left"], None, None),
    (["Left"], None, None),
    (["Left"], None, None),
    (["Return"], None, None),
    (["Return"], {"texture": "4079.170"}, None),
    (["Up", "Return"], {"caller": "0x548f52"}, "briefing"),
    (["Escape"], {"texture": "4079.168"}, "pre-battle"),
    (["Up", "Return"], {"texture": "4079.148"}, "first-dialog"),
    ([], {"caller": "0x550f0b"}, "first-notice"),
    (["Escape"], {"texture": "4079.223"}, "pause"),
    (["Escape"], {"texture": "4079.148"}, None),
    ({"action": "win"}, {"texture": "4079.52", "without": "4080.0"}, "results"),
    (["Return"], {"caller": "0x54e76f"}, "save-prompt"),
    (["Return"], None, "save-cancelled"),
    (["Return"], {"texture": routes.MENU}, None),
]
SWEEP_START = TOUR[:2] + [(["Down", "Down"], None, None)]


def stage_route(stage: int, dialog: float = 25) -> list:
    return [
        (["Return"], {"texture": "4094.5"}, None),
        ({"stage": stage}, None, None),
        *[([key], None, None) for key in ("Return", "Left", "Left", "Left", "Return")],
        (["Return"], {"texture": "4079.170"}, None),
        (["Up", "Return"], {"caller": "0x548f52"}, f"{stage:03d}-briefing"),
        (["Escape"], {"texture": "4079.168"}, None),
        (["Up", "Return"], {"texture": "4079.148"}, None),
        ([], {"seconds": dialog}, f"{stage:03d}-dialog"),
        ({"action": "win"}, None, None),
        (["Return"], {"texture": routes.MENU, "every": 3}, f"{stage:03d}-victory"),
    ]


TOUR_WAIT, TOUR_SETTLE, TOUR_GAP = 90, 2.0, 0.5
ROUTE_POLL = 0.1
ROUTE_GAP = 0.4
ROUTE_KEY_GAP = 0.2
MENU_SETTLE = 0.8
SCREEN_WIDTH, LINE_HEIGHT = 1280, 24
CJK = re.compile("[\u3000-\u30ff\u3400-\u9fff\uff00-\uffef]")
IMAGE_CHANGE = 0.03


def tour_checks(seen: dict) -> dict:
    """The design's Tier 2 checks on one screen: Japanese that missed the table, text past the
    screen edge, and text rectangles that intersect."""
    texts = seen["texts"]
    boxes = [(t["x"], t["y"], t["x"] + t["width"], t["y"] + LINE_HEIGHT * (t["text"].count("\n") + 1))
             for t in texts]
    return {
        "cjk": sorted({t["text"] for t in texts + seen["windows"] if CJK.search(t["text"])}),
        "overflow": [t["text"] for t, (x, _, right, _) in zip(texts, boxes, strict=True) if x < 0 or right > SCREEN_WIDTH],
        "overlap": [[a["text"], b["text"]] for i, (a, p) in enumerate(zip(texts, boxes, strict=True))
                    for b, q in zip(texts[i + 1:], boxes[i + 1:], strict=True)
                    if a["text"] != b["text"] and p[0] < q[2] and q[0] < p[2] and p[1] < q[3] and q[1] < p[3]],
    }


NO_ROUTE = ("no route reaches this screen: if you drove here by hand, add its route before you hand back "
            "(wozmod-game-harness skill, Routes)")


class Refused(RuntimeError):
    """The runtime refused a test op: ``result`` is its TestResult."""
    BATTLE_ENDING, BUSY = TestResult.NO_BATTLE, TestResult.BUSY

    def __init__(self, result: int, text: str):
        super().__init__(text)
        self.result = result


def ask(root: Path, request: dict, timeout: float = 30) -> dict:
    response = send(root, request, timeout)
    if not response["ok"]:
        text = f"{request['action']}: {response.get('error')}"
        raise Refused(response["refused"], text) if "refused" in response else RuntimeError(text)
    return response


PAD_FOR_KEY = {"Return": "A", "Escape": "B", "Tab": "Y", "space": "START", "Up": "UP", "Down": "DOWN", "Left": "LEFT", "Right": "RIGHT"}


def route_input(root: Path) -> str:
    try:
        return json.loads((root / "evidence/session.json").read_text(encoding="utf-8")).get("route_input", "keys")
    except (OSError, ValueError):
        return "keys"


def drive_step(root: Path, keys: list | dict, until: dict | None, every: float | None, label: str,
               quick: bool = False, before: dict | None = None, fast: bool = False) -> dict | None:
    """Send keys (or one request), then wait until the screen shows ``until``, resending every
    ``every`` seconds; without ``until``, settle instead. With ``every``, nothing is sent once ``until`` shows, not even
    the first time when ``before`` shows it already. ``quick`` (routes): a step with a screen to
    wait for sends its keys with no settle after the last one and polls fast, since the poll gates the next step.
    That holds only if the screen did not show ``until`` already: ``before`` is the last screen seen (None: unknown),
    and when it shows ``until`` the poll gates nothing, so the keys settle ROUTE_GAP seconds instead (a menu cursor
    still moving drops the next input). An ``until`` with ``gap`` S waits S more seconds once its screen shows: the
    screen is drawn before it takes input (a battle loads for seconds after its first frame). With ``fast``, menu
    animation waits scale down conservatively for the 8x fast-menu clock. Returns the screen that matched, None after
    a step with nothing to wait for."""
    deadline, sent = time.monotonic() + TOUR_WAIT * (2 if until and "every" in until else 1), None
    pad = route_input(root) == "pad"
    scale = 0.25 if fast else 1.0
    every = every or (until or {}).get("every")
    if every and fast:
        every = max(0.2, every * scale)
    gated = quick and until is not None and "seconds" not in until
    key_gap = max(0.06, ROUTE_KEY_GAP * scale) if quick else TOUR_GAP
    settle_gap = ROUTE_GAP * scale

    def drawn() -> dict | None:
        try:
            return seen if routes.shows(seen := ask(root, {"action": "screen"}), until) else None
        except RuntimeError:
            return None

    def arrived(seen: dict) -> dict:
        if gated and until.get("gap"):
            time.sleep(until["gap"] * scale)
        return seen

    if every and until and before is not None and "seconds" not in until and routes.shows(before, until):
        return arrived(before)
    while True:
        if sent is None or (every and time.monotonic() - sent > every):
            if sent is not None and until is not None and "seconds" not in until and (seen := drawn()):
                return arrived(seen)
            if isinstance(keys, dict):
                ask(root, keys)
            elif keys and pad:
                if not set(keys) <= set(PAD_FOR_KEY) | {"START"}:
                    raise ValueError(f"{label}: no pad button for {sorted(set(keys) - set(PAD_FOR_KEY))}")
                ask(root, {"action": "pad", "names": [PAD_FOR_KEY.get(k, k) for k in keys], "hold": 0.08, "gap": key_gap},
                    30 + len(keys) * key_gap)
                if gated and (before is None or routes.shows(before, until)):
                    time.sleep(settle_gap)
            elif keys:
                extra = ({"settle": settle_gap if before is None or routes.shows(before, until) else 0} if gated
                         else {"settle": key_gap} if quick else {})
                ask(root, {"action": "key", "key": keys[0], "hold": 0.08, **extra} if len(keys) == 1 else
                    {"action": "keys", "keys": keys, "hold": 0.08, "gap": key_gap, **extra},
                    30 + len(keys) * key_gap)
            sent = time.monotonic()
        if until is None or "seconds" in until:
            time.sleep(until["seconds"] * scale if until else 0 if quick else TOUR_SETTLE)
            return None
        if seen := drawn():
            return arrived(seen)
        if time.monotonic() >= deadline:
            raise TimeoutError(f"{label}: {until} not drawn in {TOUR_WAIT} s")
        time.sleep((0.03 if fast else ROUTE_POLL) if gated else 0.5)


DREAM_STATE = 0xC275E4
GALLERY_STATE, MOVIE_PAGE, MOVIE_CELL, MOVIE_IDS = 0xC2E774, 0x1A90, 0x1A8C, 0x713688
MOVIE_PAGES = (15, 15, 6)
DEFAULT_MOVIE = 102
FREE_STATE, FREE_HOVER, FREE_GROUP, FREE_ROWS, FREE_COUNTS, FREE_GRID = 0xC275C0, 0x3354, 0x35E4, 0x35E8, 0x35C0, 0x33E0
FREE_NAME = "0x543382"
FREE_PLAYER = 0x3608
STAGE_SELECT, STAGE_CURSOR, STAGE_LIST = 0xC54AF0, 0xB8, 0xFC
FREE_STORIES = 10
STORY_LIST_CURSOR = 23
CAMP_STATE, CAMP_CURSOR, CAMP_ITEMS = 0xC268D8, 0x18, 0x1EB4
STORY_SELECT, STORY_COLUMN, STORY_UNDER_CURSOR, STORY_TABLE, STORY_COUNTS = 0xC5D54C, 0xC4, 0x44, 0xE0, 0xD4


PLAYED_OFFICER, WEAPON_TABLE, WEAPON_SIZE, OFFICER_SIZE, WEAPON_SLOTS, DROPS = 0x801ABC, 0x7FB668, 0x18, 0xDC, 8, 0x801C3C
SKILL_SQUARES, SKILL_SQUARES_BYTE = 4, 6
OFFICERS_PER_TEAM, SLOT_STRIDE, DROP_SIZE = 3, 0x28, 0x1A


def stage_discard(root: Path) -> int:
    """Fill the played officer's eight weapon slots with copies of its first weapon, four skill squares each, and write the
    drop records a weapon pickup writes (FUN_0047A820): one per officer of team 0, each a copy of that officer's own first
    weapon; returns the played officer."""
    officer = peek_u32(root, PLAYED_OFFICER)
    drops = []
    for slot in range(OFFICERS_PER_TEAM):
        who = peek_u32(root, PLAYED_OFFICER + slot * SLOT_STRIDE)
        base = WEAPON_TABLE + who * OFFICER_SIZE
        record = bytearray(bytes.fromhex(ask(root, {"action": "peek", "address": base, "length": WEAPON_SIZE})["hex"]))
        record[SKILL_SQUARES_BYTE] = SKILL_SQUARES
        drops.append(record.hex())
        if slot == 0:
            for held in range(1, WEAPON_SLOTS):
                ask(root, {"action": "poke", "address": base + held * WEAPON_SIZE, "hex": record.hex()})
    for slot, weapon in enumerate(drops):
        ask(root, {"action": "poke", "address": DROPS + slot * DROP_SIZE, "hex": weapon + f"00{slot:02x}"})
    return officer


SKILL_COUNTS, EFFECT_MASK = 0x8014A0, 2


def stage_upgrade(root: Path) -> None:
    """Set skill 0's count to 0 and effect 0 on officer 0's first weapon; after `unlock`, which gives it a second, and
    before the Upgrade Skills page opens, when the game reads the weapons."""
    ask(root, {"action": "poke", "address": SKILL_COUNTS, "hex": "00"})
    mask = int(ask(root, {"action": "peek", "address": WEAPON_TABLE + EFFECT_MASK, "length": 1})["hex"], 16)
    ask(root, {"action": "poke", "address": WEAPON_TABLE + EFFECT_MASK, "hex": f"{mask | 1:02x}"})


NAVIGATION = {"key", "keys", "pad", "click", "win", "lose"}


def route_position(root: Path) -> str | None:
    """The screen the last route left the game on: "boot" for a run with no input yet, None once
    input was sent after it (by hand, or by a route that then failed)."""
    journal = root / "evidence/actions.jsonl"
    lines = journal.read_text(encoding="utf-8").splitlines() if journal.is_file() else []
    state_path = root / "evidence/route.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {"at": "boot", "journal": 0}
    if any(json.loads(line)["request"]["action"] in NAVIGATION for line in lines[state["journal"]:]):
        return None
    return state["at"]


def dream_cursor(root: Path) -> int:
    state = int.from_bytes(bytes.fromhex(ask(root, {"action": "peek", "address": DREAM_STATE, "length": 4})["hex"]), "little")
    return int.from_bytes(bytes.fromhex(ask(root, {"action": "peek", "address": state + 0x64, "length": 4})["hex"]), "little")


def peek_u32(root: Path, address: int) -> int:
    return int.from_bytes(bytes.fromhex(ask(root, {"action": "peek", "address": address, "length": 4})["hex"]), "little")


def movie_id(movie: int) -> int:
    """The game's id for movieNNN.wmv: NNN below 36, 100-109 from 36, 200 and up from 46."""
    if 0 <= movie < 36:
        return movie
    if 100 <= movie < 110:
        return 36 + movie - 100
    if movie >= 200:
        return 46 + movie - 200
    raise ValueError(f"movie{movie:03d} is no movie the game names")


def movie_key(page: int, cell: int, target: int) -> str:
    """One key that moves the Gallery cursor toward list index ``target``: Right and Left cross pages from the last and
    first column; Up and Down wrap over the page's rows; a column a row lacks is left first (the last page's second
    row has only column 0)."""
    target_page, target_cell = divmod(target, 15)
    if target_page != page:
        return "Right" if target_page > page else "Left"
    (row, col), (target_row, target_col) = divmod(cell, 5), divmod(target_cell, 5)
    rows = -(-MOVIE_PAGES[page] // 5)
    if row != target_row and target_row * 5 + col < MOVIE_PAGES[page]:
        return "Down" if (target_row - row) % rows <= rows // 2 else "Up"
    if col != target_col:
        return "Right" if target_col > col else "Left"
    return "Down" if (target_row - row) % rows <= rows // 2 else "Up"


def pick_movie(root: Path, movie: int, label: str, before: dict | None = None) -> None:
    """Move the Gallery movie cursor onto movieNNN a key at a time, reading the game's own cursor after each."""
    ids = struct.unpack(f"<{sum(MOVIE_PAGES)}I", bytes.fromhex(
        ask(root, {"action": "peek", "address": MOVIE_IDS, "length": 4 * sum(MOVIE_PAGES)})["hex"]))
    if movie_id(movie) not in ids:
        raise ValueError(f"movie{movie:03d} is not in the Gallery's movie list")
    target, state = ids.index(movie_id(movie)), peek_u32(root, GALLERY_STATE)
    for _ in range(2 * sum(MOVIE_PAGES)):
        page, cell = peek_u32(root, state + MOVIE_PAGE), peek_u32(root, state + MOVIE_CELL)
        if page * 15 + cell == target:
            return
        before = drive_step(root, [movie_key(page, cell, target)], None, None, label, quick=True, before=before)
    raise RuntimeError(f"the Gallery cursor did not reach movie{movie:03d} (list index {target})")


def free_select(root: Path) -> dict:
    """Free Mode's character select as the game holds it: grid (group -> officer ids), cursor and hovered officer."""
    state = peek_u32(root, FREE_STATE)

    def u32s(offset: int, count: int) -> tuple[int, ...]:
        raw = ask(root, {"action": "peek", "address": state + offset, "length": 4 * count})["hex"]
        return struct.unpack(f"<{count}I", bytes.fromhex(raw))

    counts, cells = u32s(FREE_COUNTS, 8), u32s(FREE_GRID, 8 * 15)
    group = u32s(FREE_GROUP, 1)[0]
    return {"grid": [list(cells[g * 15:g * 15 + counts[g]]) for g in range(8)], "group": group,
            "row": u32s(FREE_ROWS + 4 * group, 1)[0], "hover": u32s(FREE_HOVER, 1)[0]}


def officer_key(seen: dict, officer: int) -> str | None:
    """One key toward ``officer`` on the character select: Up and Down step the group (wrapping over 8), Left and Right
    the row (wrapping over the group); None when it is hovered."""
    if seen["hover"] == officer:
        return None
    group = next(g for g, ids in enumerate(seen["grid"]) if officer in ids)
    if group != seen["group"]:
        return "Down" if (group - seen["group"]) % 8 <= 4 else "Up"
    size, row = len(seen["grid"][group]), seen["grid"][group].index(officer)
    return "Right" if (row - seen["row"]) % size <= size // 2 else "Left"


def hover_officer(root: Path, officer: int, label: str) -> None:
    for _ in range(24):
        seen = free_select(root)
        if (key := officer_key(seen, officer)) is None:
            return
        drive_step(root, [key], None, None, label, quick=True)
    raise RuntimeError(f"the character select cursor did not reach officer {officer}")


def officer_by_name(root: Path, name: str, label: str) -> int:
    """The id of the officer the select shows as ``name``, found by hovering each until its name is drawn."""
    for officer in [o for ids in free_select(root)["grid"] for o in ids if o < 0x60]:
        hover_officer(root, officer, label)
        texts = ask(root, {"action": "screen"})["texts"]
        if any(t["caller"] == FREE_NAME and t["text"].casefold() == name.casefold() for t in texts):
            return officer
    raise ValueError(f"no officer named {name!r} on the character select")


def pick_officers(root: Path, names: list[str], label: str) -> None:
    """Fill Free Mode's three team slots: the named officers (a name, or an id), then the first others unlocked."""
    if len(names) > 3:
        raise ValueError("a Free Mode team has three officers")
    team = [int(n) if n.isdigit() else officer_by_name(root, n, label) for n in names]
    if len(set(team)) < len(team):
        raise ValueError("pick three different officers")
    team += [o for ids in free_select(root)["grid"] for o in ids if o < 0x60 and o not in team][:3 - len(team)]
    for officer in team:
        hover_officer(root, officer, label)
        drive_step(root, ["Return"], None, None, label, quick=True)


def wait_select_player(root: Path, player: int, label: str, seconds: float = 10.0) -> None:
    """Wait until the two-player character select fills ``player``'s team."""
    deadline = time.monotonic() + seconds
    while peek_u32(root, peek_u32(root, FREE_STATE) + FREE_PLAYER) != player:
        if time.monotonic() >= deadline:
            raise RuntimeError(f"{label}: the character select did not turn to player {player + 1}")
        time.sleep(0.1)


def pick_teams(root: Path, names: list[str], label: str) -> None:
    """Fill both players' teams on the two-player member select: the first three names are player 1's, the rest
    player 2's (each team topped up as pick_officers does). Player 2's select opens on player 1's third pick."""
    if len(names) > 6:
        raise ValueError("two teams have six officers")
    pick_officers(root, names[:3], label)
    wait_select_player(root, 1, label)
    pick_officers(root, names[3:], label)


def stage_under_cursor(root: Path) -> tuple[int, int]:
    state = peek_u32(root, STAGE_SELECT)
    index = peek_u32(root, state + STAGE_CURSOR)
    return index, peek_u32(root, state + STAGE_LIST + 4 * index)


def pick_free_stage(root: Path, stage: int | None, label: str) -> None:
    """Open the Free Mode chapter of ``stage`` (None: the story and chapter the select starts on). Right and Left on the
    story list swap the main stories and the Story Z ones, Down steps through a column's stories; a story's chapters
    run Right along the top row, then Down to the second row's end and Left (run 2026-10-25_1446-free4)."""
    def press(key: str) -> None:
        drive_step(root, [key], None, None, label, quick=True)

    def moved(key: str) -> bool:
        """Press key; False when the cursor stays where it was, as at the end of a row."""
        index, deadline = stage_under_cursor(root)[0], time.monotonic() + 1.5
        press(key)
        while stage_under_cursor(root)[0] == index:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)
        return True

    def walk(key: str) -> bool:
        """Press key until stage is under the cursor; False when the row ends first."""
        while stage_under_cursor(root)[1] != stage:
            if not moved(key):
                return False
        return True

    def level(chapters: bool, key: str) -> None:
        """Press key until the cursor is in the chapter list, or in the story list when chapters is false."""
        press(key)
        deadline, again = time.monotonic() + 15, time.monotonic() + 3
        while (stage_under_cursor(root)[0] != STORY_LIST_CURSOR) != chapters:
            if time.monotonic() >= deadline:
                raise RuntimeError(f"{key} did not open the Free Mode {'chapters' if chapters else 'stories'}")
            if time.monotonic() >= again:
                press(key)
                again = time.monotonic() + 3
            time.sleep(0.1)
        time.sleep(0.5)

    level(True, "Return")
    if stage is None:
        return
    for _ in range(FREE_STORIES):
        if (stage_under_cursor(root)[1] < 40) != (stage < 40):
            level(False, "Escape")
            press("Right")
            level(True, "Return")
            continue
        if walk("Right"):
            return
        if moved("Down") and walk("Left"):
            return
        level(False, "Escape")
        press("Down")
        level(True, "Return")
    raise ValueError(f"stage {stage} is in no Free Mode story")


def pick_camp_next(root: Path, label: str, before: dict | None = None) -> None:
    """Move the story camp's cursor to NEXT, its last item, from wherever it is, and check the game's own cursor."""
    state = peek_u32(root, CAMP_STATE)
    items = peek_u32(root, state + CAMP_ITEMS) & 0xFFFF
    drive_step(root, routes.wrapped(items - 1 - peek_u32(root, state + CAMP_CURSOR), items, "Down", "Up"), None, None, label,
               quick=True, before=before)
    if (cursor := peek_u32(root, state + CAMP_CURSOR)) != items - 1:
        raise RuntimeError(f"the camp cursor is on item {cursor}, not NEXT ({items - 1})")


def pick_story_first(root: Path, label: str, before: dict | None = None) -> None:
    """Move the story select cursor to Shu, the first main story, from wherever it opened, and check the game's own
    cursor."""
    state = peek_u32(root, STORY_SELECT)
    if peek_u32(root, state + STORY_COLUMN):
        drive_step(root, ["Left"], None, None, label, quick=True, before=before)
    stories = [peek_u32(root, state + STORY_TABLE + 4 * row) for row in range(peek_u32(root, state + STORY_COUNTS))]
    row = stories.index(peek_u32(root, state + STORY_UNDER_CURSOR))
    drive_step(root, routes.wrapped(-row, len(stories), "Down", "Up"), None, None, label, quick=True)
    if (cursor := (peek_u32(root, state + STORY_COLUMN), peek_u32(root, state + STORY_UNDER_CURSOR))) != (0, stories[0]):
        raise RuntimeError(f"the story select cursor is on column {cursor[0]}, story {cursor[1]}, not Shu ({stories[0]})")


def pick_dream(root: Path, stage: int, label: str, before: dict | None = None) -> None:
    """Move the Dream select cursor to the stage's scenario, from wherever it is, and check the game's own cursor."""
    drive_step(root, routes.dream_keys(stage, dream_cursor(root)), None, None, label, quick=True, before=before)
    if (cursor := dream_cursor(root)) != routes.DREAM_STAGES.index(stage):
        raise RuntimeError(f"the Dream cursor is on scenario {cursor}, not {routes.DREAM_STAGES.index(stage)} (stage {stage})")


def route(root: Path, target: str, stage: int | None = None, movie: int | None = None,
          officers: list[str] | None = None) -> int:
    """Drive the game to ``target`` on a running --test build; print the screens passed."""
    state_path = local_path(root, "evidence/route.json")

    def settle(at: str) -> None:
        journal = root / "evidence/actions.jsonl"
        count = len(journal.read_text(encoding="utf-8").splitlines()) if journal.is_file() else 0
        write_json(state_path, {"at": at, "journal": count})

    start = route_position(root)
    try:
        if start is None:
            raise ValueError("position unknown: input was sent outside a route, or a route failed; "
                             "start a fresh run")
        if start == "boot":
            try:
                start = "title" if routes.shows(ask(root, {"action": "screen"}), routes.SCREENS["title"]) else start
            except RuntimeError:
                pass
        plan = routes.plan(start, target)
        steps = [step[0] for edge in plan for step in edge[2]]
        if routes.DREAM_STEP in steps:
            stage = routes.DREAM_STAGES[0] if stage is None else stage
            routes.check_dream_stage(stage)
        if routes.STORY_STEP in steps:
            if stage is None:
                raise ValueError(f"route {target} needs --stage, the story chapter to play")
            routes.check_story_stage(stage)
        seen = None
        if start != "boot":
            seen = ask(root, {"action": "screen"})
            if not routes.SCREENS[start].get("transient") and not routes.shows(seen, routes.SCREENS[start]):
                raise ValueError(f"the screen no longer shows {start}; start a fresh run")
        passed = [start]
        fast = False
        try:
            if plan:
                try:
                    fast = bool(ask(root, {"action": "display", "fast_menu": True}).get("fast_menu"))
                except (Refused, ValueError, RuntimeError):
                    pass
            battle_targets = routes.PAUSE_SOURCES | {"free-battle", "vs-battle"}
            for source, destination, steps in plan:
                fast_edge = fast and destination not in battle_targets
                for n, (keys, until) in enumerate(steps):
                    if keys is routes.DREAM_STEP:
                        pick_dream(root, stage, f"{source} -> {destination}", seen)
                        continue
                    if keys is routes.OFFICER_STEP:
                        pick_officers(root, officers or [], f"{source} -> {destination}")
                        continue
                    if keys is routes.TEAMS_STEP:
                        pick_teams(root, officers or [], f"{source} -> {destination}")
                        continue
                    if keys is routes.UPGRADE_STEP:
                        stage_upgrade(root)
                        continue
                    if keys is routes.DISCARD_STEP:
                        stage_discard(root)
                        continue
                    if keys is routes.FREE_STAGE_STEP:
                        pick_free_stage(root, stage, f"{source} -> {destination}")
                        continue
                    if keys is routes.NARRATION_STEP:
                        # Escape cancels a Story Z chapter's narration, even while it still fades in (0x55FF49).
                        narration = routes.SCREENS["story-stage-narration"]
                        seen = drive_step(root, [], narration, None, f"{source} -> {destination}", quick=True,
                                          before=seen, fast=fast_edge) \
                            if stage < 40 else drive_step(root, ["Escape"], {**narration, "every": 1}, None,
                                                          f"{source} -> {destination}", quick=True, before=seen,
                                                          fast=fast_edge)
                        continue
                    if keys is routes.CAMP_NEXT_STEP:
                        pick_camp_next(root, f"{source} -> {destination}", seen)
                        continue
                    if keys is routes.STORY_FIRST_STEP:
                        pick_story_first(root, f"{source} -> {destination}", seen)
                        continue
                    if keys is routes.MOVIE_STEP:
                        pick_movie(root, DEFAULT_MOVIE if movie is None else movie, f"{source} -> {destination}", seen)
                        continue
                    if (source == "boot" or source in routes.PAUSE_SOURCES) and isinstance(keys, list) and route_input(root) == "pad":
                        keys = ["START" if k == "Escape" else k for k in keys]
                    if keys is routes.STORY_STEP:
                        keys = routes.story_keys(stage)[0]
                    elif keys is routes.CHAPTER_STEP:
                        keys, until = routes.story_keys(stage)[1], routes.strip(stage)
                    if n == len(steps) - 1 and until is not None and "seconds" not in until:
                        default_gap = (0 if source.startswith("menu@") and destination.startswith("menu@")
                                       else MENU_SETTLE if destination.startswith("menu@") else routes.ARRIVE_GAP)
                        until = {"gap": default_gap, **until}
                    seen = drive_step(root, keys, until, None, f"{source} -> {destination}", quick=True, before=seen,
                                      fast=fast_edge)
                passed.append(destination)
                settle(destination)
        finally:
            if fast:
                with contextlib.suppress(OSError, ValueError, RuntimeError, TimeoutError):
                    ask(root, {"action": "display", "fast_menu": False})
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"game-harness: route to {target}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"at": passed[-1], "passed": passed}))
    return 0


SCRIPT_WAIT_FRAMES = 7200


class CheckDriver:
    """Reaches check screens only by route, so every screen in a spec is one the route table knows."""

    def __init__(self, root: Path) -> None:
        self.root, self.count, self.loaded = root, 0, None
        for path in (root / "evidence").glob("*"):
            if match := re.fullmatch(r"(?:heard|check)-(\d+)", path.stem):
                self.count = max(self.count, int(match[1]))
        self.unlocked, self.used, self.name, self.shortcuts = False, [], None, {}

    def route(self, name: str, fixture: str | None = None, battle: int | None = None,
              script: int | None = None, movie: int | None = None) -> None:
        if fixture:
            seeded = self.root / "fixtures.json"
            if not seeded.is_file() or fixture not in seeded.read_text(encoding="utf-8"):
                raise ValueError(f"needs save fixture {fixture!r}; stage the run with --save {fixture}")
        stage = battle
        position = route_position(self.root)
        used = set()
        if position is None:
            legs, after = [name], self.loaded
        else:
            legs, _, _, after, _ = routes.check_legs(position, self.loaded, name, battle, script)
            at = position
            for leg in legs:
                plan = routes.plan(at, leg)
                keys = [step[0] for edge in plan for step in edge[2]]
                used |= {k["action"] for k in keys if isinstance(k, dict) and k.get("action") in ("win", "lose", "unlock")}
                used |= {"discard drops" for k in keys if k is routes.DISCARD_STEP}
                at = plan[-1][1] if plan else at
        self.unlocked |= "unlock" in used
        self.name = name
        self.used = sorted(used - {"unlock"} | ({"unlock"} if self.unlocked else set())
                           | ({f"script {script}", "keep life no-defeat"} if script is not None else set()))
        if position == name and routes.SCREENS[name].get("transient"):
            legs = [next(d for s, d, _ in routes.EDGES if s == name), *legs]
        for leg in legs:
            if route(self.root, leg, stage, movie):
                raise RuntimeError(f"route to {leg} failed")
            if script is not None and leg in routes.PAUSE_SOURCES:
                try:
                    self.fire(script)
                except Refused as exc:
                    if exc.result == Refused.BATTLE_ENDING:
                        write_json(local_path(self.root, "evidence/route.json"), {"at": None, "journal": 0})
                    raise
        self.loaded = after

    def notice(self, text: str) -> None:
        ask(self.root, {"action": "notice", "text": text})

    def lip_test(self, stall: int, event_clock: bool = False) -> None:
        """TestOp.LIP_STALL from now on: each voiced event line stalls the game stall ms once, 1 s into its voice."""
        ask(self.root, {"action": "lip-test", "stall": stall, "event_clock": int(event_clock)})

    def listen(self, seconds: float, scene: int | None = None, stock: bool = False) -> dict:
        """Record the game's audio for ``seconds`` from now, polling the screen for event captions meanwhile; with
        ``scene``, first hold the battle (life, no defeat) and play that sub-scene of the stage's event scene, as the
        stage's own events would. What voice_checks reads: the WAV, its growth journal, the polls, the bank, the game
        folder. With ``stock``, the scene plays twice: first with every voice the stock Japanese one,
        whose recording is the result's ``stock``, then as the voice setting picks."""
        if not stock:
            return self._listen(seconds, scene)
        ask(self.root, {"action": "stock-voices", "on": 1})
        try:
            first = self._listen(seconds, scene)
        finally:
            ask(self.root, {"action": "stock-voices", "on": 0})
        return self._listen(seconds, scene) | {"stock": first}

    def _listen(self, seconds: float, scene: int | None) -> dict:
        self.count += 1
        name = f"heard-{self.count:03d}"
        if scene is not None:
            ask(self.root, {"action": "keep", "keep": ["life", "no-defeat"]})
            self.used = sorted(set(self.used) | {f"scene {scene}", "keep life no-defeat"})
        if self.used:
            self.shortcuts[self.name] = self.used
        wav = Path(ask(self.root, {"action": "record", "name": name, "seconds": seconds})["path"])
        if scene is not None:
            ask(self.root, {"action": "scene", "number": scene})
        polls, end = [], time.time() + seconds
        while time.time() < end - 0.1:
            before = time.time()
            seen = ask(self.root, {"action": "screen"})
            polls.append([(before + time.time()) / 2, [[t["y"], t["x"], t.get("text", "")] for t in seen["texts"]
                                                       if t["caller"] in CAPTION_CALLERS]])
            time.sleep(0.02)
        time.sleep(max(0.0, end - time.time()) + 1.0)
        write_json(self.root / f"evidence/{name}.polls.json", polls)
        at = route_position(self.root)
        if at in routes.SCREENS and routes.SCREENS[at].get("transient"):
            seen = ask(self.root, {"action": "screen"})
            back = [d for s, d, _ in routes.EDGES if s == at and routes.shows(seen, routes.SCREENS[d])]
            if not routes.shows(seen, routes.SCREENS[at]) and len(back) == 1:
                journal = self.root / "evidence/actions.jsonl"
                write_json(local_path(self.root, "evidence/route.json"),
                           {"at": back[0], "journal": len(journal.read_text(encoding="utf-8").splitlines())})
        return {"wav": str(wav), "growth": str(wav.with_suffix(".growth.json")), "polls": polls, "end": end,
                "bank": str(self.root / "game/wozmod/voice/Voice.bin"), "game": str(self.root / "game"),
                "log": (self.root / "game/wozmod/runtime.log").read_text(errors="replace", encoding="utf-8")}

    def spawn(self, count: int) -> dict:
        """Enemy troops around the player, in the battle the route reached; the rest of the run keeps them."""
        self.used = sorted(set(self.used) | {f"spawn {count}"})
        self.shortcuts[self.name] = self.used
        return ask(self.root, {"action": "spawn", "count": count})

    def keys(self, names: list[str]) -> None:
        """Keys within a screen (a cursor); the route position holds while the screen still shows."""
        at = route_position(self.root)
        for name in names:
            ask(self.root, {"action": "key", "key": name, "hold": 0.08})
            time.sleep(ROUTE_GAP)
        if at in routes.SCREENS and routes.shows(ask(self.root, {"action": "screen"}), routes.SCREENS[at]):
            journal = self.root / "evidence/actions.jsonl"
            write_json(local_path(self.root, "evidence/route.json"),
                       {"at": at, "journal": len(journal.read_text(encoding="utf-8").splitlines()) if journal.is_file() else 0})

    def fire(self, script: int) -> None:
        """Send a battle script once the stage's own scripts let it run: the game runs one at a time, and a battle's
        opening dialog holds that slot for up to about 2,700 frames on stage 40 (accepted 1,540 to 2,680 frames in, five
        2026-11-13 full checks), with the player idle. The battle is held first (life, no defeat), or it can be lost by
        then (run 2026-11-13_1723-check: lost by frame 2,076, at 60 fps). The wait counts game frames, which load does
        not stretch."""
        ask(self.root, {"action": "keep", "keep": ["life", "no-defeat"]})
        start = self.screen()["frames_run"]
        while True:
            try:
                ask(self.root, {"action": "script", "number": script})
                return
            except Refused as exc:
                if exc.result != Refused.BUSY or self.screen()["frames_run"] - start >= SCRIPT_WAIT_FRAMES:
                    raise
                time.sleep(1)

    def wait(self, until: dict) -> bool:
        deadline, steady = time.monotonic() + until.get("timeout", 10), []
        while time.monotonic() < deadline:
            seen = ask(self.root, {"action": "screen"})
            if not routes.shows(seen, until):
                steady = []
            elif "box_caller" not in until:
                return True
            else:
                steady = (steady + [[b for b in seen["boxes"] if b["caller"] in until["box_caller"].split("|")]])[-3:]
                if len(steady) == 3 and steady[0] == steady[1] == steady[2]:
                    return True
            time.sleep(0.2)
        return False

    def screen(self) -> dict:
        return ask(self.root, {"action": "screen"})

    def capture(self) -> Path:
        self.count += 1
        name = f"check-{self.count:03d}"
        ask(self.root, {"action": "capture", "name": name})
        if self.used:
            self.shortcuts[self.name] = self.used
        return self.root / f"evidence/{name}.png"


def check(root: Path, spec: Path, only: list[str] | None = None, learn: Path | None = None) -> int:
    """Run a check spec (data/checks/*.toml) on a running --test build; write evidence/check-report.json.
    ``only`` names the screens to run. They are visited in the order routes.order_screens picks, which is printed.
    On the stock game, ``learn`` merges each screen's layout relations into that structure file under the
    screen's name, for the `stock_layout` assertions."""
    import layout_rules
    import screen_checks

    screens = screen_checks.load_spec(spec, only)
    screens = routes.order_screens(screens, route_position(root))
    order = [sc["name"] for sc in screens]
    print("order: " + ", ".join(order))
    seen: dict = {}
    driver = CheckDriver(root)
    table = local_path(root, "game/wozmod/table.bin")
    version = digest(table) if table.is_file() else None
    rows = screen_checks.run_spec(screens, driver, seen)
    if (digest(table) if table.is_file() else None) != version:
        raise ValueError("the table changed during the check, capture again")
    if learn:
        structure = json.loads(learn.read_text(encoding="utf-8")) if learn.is_file() else {}
        structure.update({name: layout_rules.learn(data, img) for name, (data, img) in seen.items()})
        learn.write_text(json.dumps(structure, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"learned {', '.join(seen)} into {learn}")
    captures = {r.screen: Path(r.capture) for r in rows if r.capture}
    observations = {name: {"screen": data, "png": captures[name].name if name in captures else None,
                           "sha256": digest(captures[name]) if name in captures else None}
                    for name, (data, _) in seen.items()}
    evidence = {"run": root.name, "inputs": staged_inputs(root), "rules": screens, "table": version,
                "observations": observations, "shortcuts": driver.shortcuts}
    write_json(local_path(root, "evidence/check-report.json"),
               {"spec": str(spec), "order": order, "shortcuts": driver.shortcuts, "rows": [vars(row) for row in rows],
                "evidence": evidence, "sha256": evidence_hash(evidence)})
    print(screen_checks.format_table(rows))
    for screen_name, used in driver.shortcuts.items():
        print(f"shortcut: {screen_name} was reached with {', '.join(used)}, so its capture is not a typical one")
    return 0 if rows and all(row.ok for row in rows) else 1


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def staged_inputs(root: Path) -> dict:
    return {name: digest(local_path(root, name)) for name in ("game.sha256", "fixtures.json") if (root / name).is_file()}


def evidence_hash(evidence: dict) -> str:
    return hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()


def recheck(root: Path, spec: Path, only: list[str] | None = None, watch: bool = False) -> int:
    """Judge a fixed observation again. Never contact the game or overwrite the original result."""
    from PIL import Image
    import screen_checks

    report = json.loads(local_path(root, "evidence/check-report.json").read_text(encoding="utf-8"))
    saved = report.get("evidence")
    if (not saved or evidence_hash(saved) != report.get("sha256") or saved["run"] != root.name
            or not saved["inputs"] or saved["inputs"] != staged_inputs(root)):
        raise ValueError("missing, changed or mismatched evidence, capture the screen again")
    rules = {sc["name"]: sc for sc in saved["rules"]}
    images = {}
    last = None
    while True:
        try:
            version = digest(spec)
            if version == last:
                time.sleep(0.15)
                continue
            last = version
            rows = []
            for sc in screen_checks.load_spec(spec, only):
                name = sc["name"]
                frame = saved["observations"].get(name)
                setup = {k: v for k, v in sc.items() if k not in ("assert", "crop")}
                original = {k: v for k, v in rules.get(name, {}).items() if k not in ("assert", "crop")}
                if not frame or setup != original or sc.get("spawn"):
                    raise ValueError(f"{name}: missing observation or changed scenario, run live")
                png = None
                if frame["png"]:
                    png = local_path(root, "evidence/" + Path(frame["png"]).name)
                    if digest(png) != frame["sha256"]:
                        raise ValueError(f"{name}: capture changed")
                    if name not in images:
                        with Image.open(png) as image:
                            images[name] = screen_checks.layout_area(image.convert("RGB"))
                rows.extend(screen_checks.judge(sc, frame["screen"], str(png) if png else None, images.get(name)))
            if digest(spec) != version:
                continue
            print(f"Saved preview {root.name} rules {version[:12]}", screen_checks.format_table(rows), sep="\n", flush=True)
            if not watch:
                return 0 if rows and all(r.ok for r in rows) else 1
        except (ValueError, OSError) as error:
            if not watch:
                raise
            print(f"Cannot recheck: {error}", file=sys.stderr)
            time.sleep(0.15)


def preview(root: Path, table: Path, screen: str, expect: str) -> int:
    """Verify a newly visible label in a running interactive session. This never creates a landing result."""
    from PIL import Image
    import screen_checks

    def observe():
        data = ask(root, {"action": "screen"})
        if not routes.shows(data, routes.SCREENS[screen]):
            raise ValueError(f"expected the game to be on {screen}")
        return data, [row for row in data["texts"] if row["text"] == expect]

    if not expect.strip() or observe()[1]:
        raise ValueError("give a new, nonempty label absent from the current screen")
    wanted = digest(table)
    generation = ask(root, {"action": "reload", "table": str(table.resolve(strict=True))})["reloads"]
    deadline = time.monotonic() + RELOAD_SECONDS
    while True:
        data, rows = observe()
        if rows:
            break
        if time.monotonic() >= deadline:
            raise ValueError("table reloaded but the expected label did not appear")
        time.sleep(0.05)
    name = f"preview-{generation}"
    ask(root, {"action": "capture", "name": name})
    png = local_path(root, f"evidence/{name}.png")
    if digest(local_path(root, "game/wozmod/table.bin")) != wanted or observe()[1] != rows:
        raise ValueError("table or screen changed during capture")
    with Image.open(png) as image:
        result = screen_checks.text_has_ink({"texts": rows}, screen_checks.layout_area(image), None)
    evidence = {"run": root.name, "inputs": staged_inputs(root), "table": wanted, "generation": generation,
                "route": screen, "screen": data, "png": png.name, "sha256": digest(png), "ink": vars(result)}
    write_json(png.with_suffix(".json"), evidence)
    print("PASS" if result.ok else "FAIL", "live label preview", png, result.numbers)
    return int(not result.ok)


def tour(root: Path, stages: range | None = None, dialog: float = 25) -> int:
    """Drive TOUR, or the stage sweep over ``stages``, on a running --test --log build; write
    evidence/tour-report.json and a PNG per stop, and copy the log into the corpus."""
    game = Path(json.loads(local_path(root, "evidence/session.json").read_text(encoding="utf-8"))["game"])
    log, logged = game / "enrt_log.txt", 0
    report = {"build": local_path(root, "game.sha256").read_text(encoding="utf-8").split("\n"), "stops": [], "failed": None}
    try:
        route = TOUR if stages is None else SWEEP_START + [s for n in stages for s in stage_route(n, dialog)]
        for n in stages or ():
            routes.check_dream_stage(n)
        for step, (keys, until, name) in enumerate(route):
            if isinstance(keys, dict) and "stage" in keys:
                pick_dream(root, keys["stage"], f"step {step} (stage {keys['stage']})")
                continue
            drive_step(root, keys, until, 4 if step == 0 else None, f"step {step} ({name or keys})")
            if name:
                time.sleep(TOUR_SETTLE)
                seen = {k: v for k, v in ask(root, {"action": "screen"}).items() if k not in ("id", "ok")}
                png = f"tour-{len(report['stops']):02d}-{name}"
                ask(root, {"action": "capture", "name": png})
                lines = []
                if log.is_file():
                    with log.open("rb") as stream:
                        stream.seek(logged)
                        data = stream.read()
                    data = data[:data.rfind(b"\n") + 1]
                    logged += len(data)
                    lines = data.decode("ascii", "replace").splitlines()
                report["stops"].append({"name": name, "png": f"evidence/{png}.png", "screen": seen,
                                        "log": lines, "checks": tour_checks(seen)})
    except (OSError, ValueError, RuntimeError) as exc:
        report["failed"] = str(exc)
    report["summary"] = {check: sum(len(s["checks"][check]) for s in report["stops"])
                         for check in ("cjk", "overflow", "overlap")}
    write_json(local_path(root, "evidence/tour-report.json"), report)
    if log.is_file():
        corpus = work() / "enrt-log-corpus"
        corpus.mkdir(exist_ok=True)
        shutil.copyfile(log, corpus / f"{root.name}.txt")
    print(json.dumps({"stops": len(report["stops"]), "failed": report["failed"], **report["summary"]}))
    return 1 if report["failed"] else 0


def tour_diff(one: Path, two: Path) -> list[dict]:
    """Per stop of base run one's tour: the drawn texts gone and new in run two's, and the image change."""
    from PIL import Image, ImageChops, ImageStat

    a, b = (json.loads(local_path(root, "evidence/tour-report.json").read_text(encoding="utf-8")) for root in (one, two))
    theirs = {stop["name"]: stop for stop in b["stops"]}
    rows = []
    for stop in a["stops"]:
        other = theirs.get(stop["name"])
        if other is None:
            rows.append({"stop": stop["name"], "changed": True, "missing": True})
            continue
        old, new = ({t["text"] for t in s["screen"]["texts"]} for s in (stop, other))
        with Image.open(one / stop["png"]) as p, Image.open(two / other["png"]) as q:
            grey = ImageChops.difference(p.convert("L"), q.convert("L").resize(p.size))
            change = ImageStat.Stat(grey).mean[0] / 255
        rows.append({"stop": stop["name"], "changed": bool(old ^ new) or change > IMAGE_CHANGE,
                     "gone": sorted(old - new), "new": sorted(new - old), "image_change": round(change, 4),
                     "checks": other["checks"]})
    return rows


DESCRIPTIONS = {
    "recheck": "Judge a saved run's evidence by an edited spec, for a changed static rule. A change to rendering, sound, "
               "timing or navigation needs new evidence from a new run.",
    "preview": "Load a prepared text table into a running game (run_check.py --to SCREEN) and check that it draws the new "
               "label. Start a new session after eight reloads, or to check startup or a DLL.",
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("run", "status", "key", "click", "pad", "plug", "reenumerate", "capture", "record", "video", "peek", "poke",
                   "find", "screen", "wait", "wait-frames", "display", "say", "notice", "win", "lose", "scripts", "script",
                   "scene", "spawn", "mount", "switch", "teleport", "keep", "unlock", "crash", "slow-voice", "av-probe",
                   "lip-test", "stock-voices", "reload", "preview", "tour", "route", "check", "recheck", "measure",
                   "stop", "_audio", "_serve"):
        command = commands.add_parser(action, description=DESCRIPTIONS.get(action))
        command.add_argument("--root", required=True, type=Path,
                             help="the run directory, or a bare run name under work/runtime-tests")
        command.add_argument("--timeout", type=bounded, default=1800 if action == "run" else 600 if action == "measure" else 30)
        if action == "run":
            command.add_argument("--target", required=True, choices=[TARGET, XENIA])
            command.add_argument("--game", type=Path, required=True)
            command.add_argument("--pad", nargs="?", const="x360", choices=PAD_MODELS,
                                 help="give the game a virtual pad (default x360): an XInput pad, Steam Input's virtual pad (steam), "
                                      "or a PlayStation pad on USB (ds4, dualsense); driven by the pad command")
            command.add_argument("--unplugged", action="store_true", help="the pad starts unplugged; see plug")
            command.add_argument("--spare", choices=[model for model in PAD_MODELS if model in XINPUT_PADS],
                                 help="a second XInput pad, bound but not linked; reenumerate unlinks the first and links this one")
            command.add_argument("--video", action="store_true",
                                 help="output 1080p without FSR, so the video command keeps the game at full speed")
            command.add_argument("--size", type=render_size_arg, metavar="WxH",
                                 help="render and output at this size without FSR (default: 1920x1080 upscaled)")
            command.add_argument("--route-input", choices=["keys", "pad"], default="keys",
                                 help="what routes press: the keyboard, or (with --pad) the pad, for the pad's prompts")
            command.add_argument("--slot", action="store_true",
                                 help="kept for old callers: every run waits for one of the two game slots")
            command.add_argument("--idle", type=bounded, metavar="SECONDS",
                                 help="stop the game after this long with no command (run_check --to passes 900)")
        if action == "plug":
            command.add_argument("state", choices=["on", "off"])
        if action == "measure":
            command.add_argument("state", choices=["on", "off"])
            command.add_argument("--what", default="", help="label logged in machine-lock.log for the measured window")
        if action == "key":
            command.add_argument("keys", nargs="+", metavar="key")
        if action == "click":
            command.add_argument("x", type=int)
            command.add_argument("y", type=int)
        if action == "pad":
            command.add_argument("names", nargs="+", metavar="input",
                                 help="A B X Y LB RB LT RT BACK START LS RS, UP DOWN LEFT RIGHT (D-pad), "
                                      "L-UP ... R-RIGHT (sticks); join with + to press together")
        if action == "pad":
            command.add_argument("--stir", type=stir_rate, default=0, metavar="HZ",
                                 help="circle both sticks at HZ reports a second throughout, as in play (0: still)")
        if action in ("key", "pad"):
            command.add_argument("--hold", type=bounded, default=0.08)
            command.add_argument("--gap", type=bounded, default=0.3,
                                 help="seconds between keys of a sequence (one key settles 1 s)")
        if action == "capture":
            command.add_argument("name")
        if action == "video":
            command.add_argument("--tick-frames", action="store_true", help="read the high-rate game back buffer")
        if action in ("record", "video"):
            command.add_argument("name")
            command.add_argument("--seconds", type=bounded, default=60,
                                 help="record the game's audio (video: picture and audio) this long, in the background")
        if action == "_audio":
            command.add_argument("compositor", nargs=argparse.REMAINDER)
        if action in ("peek", "poke"):
            command.add_argument("address", type=lambda value: int(value, 0), help="such as 0xC2AE00")
        if action == "peek":
            command.add_argument("length", type=int, nargs="?", default=16)
        if action in ("poke", "find"):
            command.add_argument("hex", help="bytes in memory order (little-endian), such as 01000000")
        if action == "wait":
            wanted = command.add_mutually_exclusive_group(required=True)
            wanted.add_argument("--text", help="drawn text containing this (line breaks match spaces)")
            wanted.add_argument("--texture", help="drawn package texture key.member, such as 4079.12")
            command.add_argument("--capture", metavar="NAME",
                                 help="capture evidence/NAME.png on the frame that matches, as the capture command does")
        if action == "wait-frames":
            command.add_argument("frames", type=int, help="number of presented game frames to wait for")
        if action == "display":
            command.add_argument("--fps", choices=[*[str(r) for r in DISPLAY_FPS], "monitor"],
                                 help="live frame-rate cap (applies immediately, even in battle)")
            command.add_argument("--all-characters", type=int, choices=(0, 1),
                                 help="enable Full+ character rendering on the next stage load (must be outside battle)")
            command.add_argument("--long-distance", type=int, choices=(0, 1),
                                 help="enable extended draw distance on the next stage load (must be outside battle)")
        if action in ("say", "notice"):
            command.add_argument("text", help="English or stock Japanese; the runtime translates and wraps it")
        if action == "script":
            command.add_argument("number", type=int, help="script index from scripts")
        if action == "scene":
            command.add_argument("number", type=int, help="sub-scene of the current stage's event scene (0: its opening)")
        if action == "switch":
            command.add_argument("member", type=int, choices=[0, 1, 2], help="the team member to play, 0-2")
        if action == "teleport":
            command.add_argument("x", type=float)
            command.add_argument("z", type=float)
            command.add_argument("--facing", type=float, default=0.0, help="heading in radians")
            command.add_argument("--relative", action="store_true", help="x and z are offsets from the player")
        if action == "keep":
            command.add_argument("keep", nargs="*", choices=list(KEEPS), metavar="WHAT",
                                 help=f"any of {', '.join(KEEPS)}, held until the battle ends; none stops keeping")
        if action == "slow-voice":
            command.add_argument("ms", type=int, help="milliseconds each English voice read takes longer, as on a "
                                 "slow disk (0: none); the archive reader stays busy that much longer per voice load")
        if action == "lip-test":
            command.add_argument("stall", type=int, help="milliseconds the game stalls once in each voiced event line, "
                                 "1 s into its voice, as a slow frame would (0: none)")
            command.add_argument("--event-clock", action="store_true",
                                 help="leave mouths to the event clock, as stock; the lip clock only measures them")
        if action == "stock-voices":
            command.add_argument("on", type=int, choices=(0, 1),
                                 help="1: every voice from now on is the stock Japanese one; 0: the voice setting's")
        if action == "av-probe":
            command.add_argument("mode", type=lambda x: int(x, 0),
                                 help="the A/V probe (english_runtime.c, enum av_bits): 1 lipav.log rows, 2 corner code, 4 square-wave "
                                      "mouths (ticks per half in bits 8-15); seconds until it ends in bits 16-31; 0 stops")
        if action == "crash":
            command.add_argument("how", choices=list(CRASHES),
                                 help="fault: a read through NULL in the game's code; cxx: an uncaught C++ exception; "
                                      "gs: the C runtime's failed buffer check")
        if action == "mount":
            command.add_argument("--slot", type=int, choices=[0, 1], default=0, help="the player (0, or 1 in 2P)")
        if action == "spawn":
            command.add_argument("count", type=int, help=f"enemy troops to put around the player (whole squads; at most {SPAWN_MAX})")
            command.add_argument("--inner", type=int, default=SPAWN_INNER, help="the nearest ring, in world units")
        if action == "preview":
            command.add_argument("--screen", required=True, choices=sorted(routes.SCREENS))
            command.add_argument("--expect", required=True, help="the exact new label to verify")
        if action in ("reload", "preview"):
            command.add_argument("table", type=Path, help="a prepared table.bin from the text build")
        if action == "route":
            command.add_argument("screen", choices=sorted(set(routes.SCREENS) - {"boot"} | {"menu"}),
                                 help="drive there from where the last route left the game")
            command.add_argument("--stage", type=int, help="the stage a battle route picks on the scenario or chapter "
                                 f"select, as a player does (Dream default {routes.DREAM_STAGES[0]}; a story chapter needs it)")
            command.add_argument("--movie", type=int, help="gallery-movie-play: the movie NNN (movieNNN.wmv) to play "
                                 f"(default {DEFAULT_MOVIE})")
            command.add_argument("--officer", action="append", default=[], metavar="NAME",
                                 help="free-camp onward: an officer for the Free Mode team, by name as the select shows "
                                      "it or by id (repeat, up to 3; the rest are filled in); battle-camp-2p onward: up to 6, "
                                      "player 1's three, then player 2's")
        if action in ("check", "recheck"):
            command.add_argument("spec", type=Path, help="a check file such as data/checks/layout.toml")
            command.add_argument("--only", type=lambda value: value.split(","), metavar="SCREEN,...",
                                 help="run only these screens of the spec")
        if action == "recheck":
            command.add_argument("--watch", action="store_true", help="keep the same evidence open and rejudge on spec saves")
        if action == "check":
            command.add_argument("--learn", type=Path, metavar="STRUCTURE",
                                 help="on the stock game: save each screen's layout relations into this file")
        if action == "tour":
            command.add_argument("--stages", type=lambda value: range(int(value.split("-")[0]),
                                                                       int(value.split("-")[-1]) + 1),
                                 metavar="A-B", help="sweep these stages (0-143) instead of touring")
            command.add_argument("--dialog-seconds", type=bounded, default=25,
                                 help="seconds of opening dialog before the win; shorter where the player falls first")
            command.add_argument("--diff", type=Path, metavar="RUN",
                                 help="compare this run's tour with a base run's, such as a golden, instead of touring")
    args = parser.parse_args(argv)
    try:
        root = (args.root if len(args.root.parts) > 1 else work() / "runtime-tests" / args.root).resolve(strict=True)
        storage = (work() / "runtime-tests").resolve()
        xenia_storage = (work() / "xenia/runs").resolve()
        permitted = (storage, xenia_storage)
        if args.action == "run":
            permitted = (xenia_storage,) if args.target == XENIA else (storage,)
        if not any(root != base and root.is_relative_to(base) for base in permitted):
            locations = " or ".join(str(base) for base in permitted)
            raise ValueError(f"--root must be a run directory inside {locations}")
        if args.action == "run":
            return run(root, args)
        if args.action == "_audio":
            if os.environ.get("MUSOU_HARNESS_ROOT") != str(root):
                raise ValueError("_audio requires the harness sandbox")
            start_audio(root)
            os.execvp(args.compositor[0], args.compositor)
        if args.action == "_serve":
            try:
                code = serve(root)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                print(f"game-harness: {exc}", file=sys.stderr)
                code = 1
            hold_for_supervisor(root, code)
        if args.action == "tour" and args.diff:
            rows = tour_diff(args.diff.resolve(strict=True), root)
            print(json.dumps(rows, indent=1))
            return 1 if any(row["changed"] for row in rows) else 0
        if args.action == "tour":
            return tour(root, args.stages, args.dialog_seconds)
        if args.action == "route":
            return route(root, args.screen, args.stage, args.movie, args.officer)
        if args.action == "recheck":
            return recheck(root, args.spec.resolve(strict=True), args.only, args.watch)
        if args.action == "preview":
            return preview(root, args.table, args.screen, args.expect)
        if args.action == "check":
            return check(root, args.spec.resolve(strict=True), args.only, args.learn)
        if args.action == "measure":
            print(json.dumps(request_measure(root, args.state == "on", args.what, args.timeout)))
            return 0
        request = {"action": args.action}
        timeout = args.timeout
        if args.action == "key" and len(args.keys) == 1:
            request.update(key=args.keys[0], hold=args.hold)
        elif args.action == "key":
            request.update(action="keys", keys=args.keys, hold=args.hold, gap=args.gap)
            timeout += len(args.keys) * (args.hold + args.gap)
        if args.action == "click":
            request.update(x=args.x, y=args.y)
        if args.action == "pad":
            request.update(names=args.names, hold=args.hold, gap=args.gap, stir=args.stir)
            timeout += len(args.names) * (args.hold + args.gap)
        if args.action == "capture":
            request["name"] = args.name
        if args.action == "plug":
            request["on"] = args.state == "on"
        if args.action == "video" and args.tick_frames:
            request["tick_frames"] = True
        if args.action in ("record", "video"):
            request.update(name=args.name, seconds=args.seconds)
        if args.action in ("peek", "poke"):
            request["address"] = args.address
        if args.action == "peek":
            request["length"] = args.length
        if args.action in ("poke", "find"):
            request["hex"] = args.hex
        if args.action == "wait":
            request.update(text=args.text, texture=args.texture, seconds=args.timeout)
            timeout += 2 * TEST_COMMAND_SECONDS
            if args.capture:
                request["capture"] = args.capture
                timeout += 10
        if args.action == "wait-frames":
            request.update(frames=args.frames, seconds=args.timeout)
            timeout += 5
        if args.action == "display":
            if args.fps is not None:
                request["fps"] = args.fps
            if args.all_characters is not None:
                request["all_characters"] = bool(args.all_characters)
            if args.long_distance is not None:
                request["long_distance"] = bool(args.long_distance)
        if args.action in ("say", "notice"):
            request["text"] = args.text
        if args.action in ("script", "scene"):
            request["number"] = args.number
        if args.action == "spawn":
            request.update(count=args.count, inner=args.inner)
        if args.action == "mount":
            request["slot"] = args.slot
        if args.action == "crash":
            request["how"] = args.how
        if args.action == "switch":
            request["member"] = args.member
            timeout += SWITCH_SECONDS
        if args.action == "teleport":
            request.update(x=args.x, z=args.z, facing=args.facing, relative=args.relative)
        if args.action == "keep":
            request["keep"] = args.keep
        if args.action == "slow-voice":
            request["ms"] = args.ms
        if args.action == "lip-test":
            request.update(stall=args.stall, event_clock=int(args.event_clock))
        if args.action == "stock-voices":
            request["on"] = args.on
        if args.action == "av-probe":
            request["mode"] = args.mode
        if args.action == "reload":
            request["table"] = str(args.table.resolve(strict=True))
            timeout += RELOAD_SECONDS
        response = send(root, request, timeout)
        if args.action == "screen" and response["ok"]:
            response = {"routes": routes.screens_shown(response), **response}
            if not response["routes"]:
                print(f"game-harness: {NO_ROUTE}", file=sys.stderr)
        print(json.dumps(response))
        return 0 if response["ok"] else 1
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"game-harness: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
