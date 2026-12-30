"""Exercise the control protocol without a game, compositor, or host input."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
from itertools import pairwise
import json
import os
import socket
import struct
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import checkout
import prepare_run
import pytest
import routes
from synthetic import pe_image


pytestmark = pytest.mark.linux_only("the harness drives the game through gamescope, uinput and fcntl locks")
if sys.platform == "linux":
    SPEC = importlib.util.spec_from_file_location(
        "game_harness", Path(__file__).resolve().parents[1] / "tools/game_harness.py",
    )
    harness = importlib.util.module_from_spec(SPEC)
    SPEC.loader.exec_module(harness)


def _staged(game: Path) -> Path:
    """A run folder as prepare_run.py leaves it: one mod file and its record."""
    (game / "wozmod").mkdir(parents=True, exist_ok=True)
    (game / "wozmod/table.bin").write_bytes(b"mod")
    prepare_run.write_record(game.parent, {"wozmod/table.bin": hashlib.sha256(b"mod").hexdigest()}, {})
    return game


def test_control_round_trip(tmp_path, monkeypatch):
    """Bugs: the server does not answer through the control folder, runs a malformed or unknown request (a key name
    with a shell character, a path out of evidence/), leaves ready.json behind after stop, or does not log the stop.
    The key defaults and a taken capture name have their own tests."""
    (tmp_path / "control").mkdir()
    (tmp_path / "evidence").mkdir()
    (tmp_path / "launch.sh").write_text("exec sleep 60\n", encoding="utf-8")
    monkeypatch.setenv("MUSOU_HARNESS_ROOT", str(tmp_path))
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "synthetic-test-only")
    monkeypatch.setattr(harness, "start_audio", lambda root: None)
    keys = []
    monkeypatch.setattr(harness, "tap_keys", lambda names, hold, gap, settle: keys.append((names, hold, gap, settle)))

    def capture(command, **kwargs):
        assert command[:2] == ["gamescopectl", "screenshot"]
        Path(command[2]).write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\0IEND\xaeB\x60\x82")

    monkeypatch.setattr(harness.subprocess, "run", capture)
    results = []
    thread = threading.Thread(target=lambda: results.append(harness.serve(tmp_path)))
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not (tmp_path / "control/ready.json").exists():
            assert thread.is_alive() and time.monotonic() < deadline
            time.sleep(0.01)
        assert harness.send(tmp_path, {"action": "status"}, 5)["ok"]
        assert harness.send(tmp_path, {"action": "key", "key": "Return", "hold": 0.08}, 5)["ok"]
        assert harness.send(tmp_path, {
            "action": "keys", "keys": ["Down", "Down", "Return"], "hold": 0.08, "gap": 0.3,
        }, 5)["ok"]
        for bad in ({"keys": []}, {"keys": ["Down", "Down;id"]}, {"keys": "Down"}, {"gap": 0.01},
                    {"keys": ["Down"] * (harness.MAX_KEYS + 1)}):
            request = {"action": "keys", "keys": ["Down"], "hold": 0.08, "gap": 0.3} | bad
            assert not harness.send(tmp_path, request, 5)["ok"]
        assert len(keys) == 2
        assert harness.send(tmp_path, {"action": "capture", "name": "menu"}, 5)["ok"]
        assert not harness.send(tmp_path, {"action": "capture", "name": "../escape"}, 5)["ok"]
        assert not harness.send(tmp_path, {
            "action": "key", "key": "Return", "hold": float("nan"),
        }, 5)["ok"]
        assert not harness.send(tmp_path, {"action": "shell"}, 5)["ok"]
    finally:
        if thread.is_alive():
            harness.send(tmp_path, {"action": "stop"}, 5)
        thread.join(timeout=10)
    assert not thread.is_alive()
    assert results == [0]
    assert not (tmp_path / "control/ready.json").exists()
    records = [
        json.loads(line)
        for line in (tmp_path / "evidence/actions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert records[-1]["request"]["action"] == "stop"
    assert harness.exit_record(tmp_path, 139, False)["reason"] == "stopped"


def _slot_runtime(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    template = tmp_path / "work/runtime-tests/_template"
    template.mkdir(parents=True)
    return template


def test_launch_boundaries_and_isolation(tmp_path, monkeypatch):
    """A build changed since staging is never launched."""
    template = _slot_runtime(tmp_path, monkeypatch)
    root = tmp_path / "run"
    root.mkdir()
    game = _staged(root / "game")
    (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
    args = argparse.Namespace(game=tmp_path, target=harness.TARGET, timeout=30, pad=False)
    with pytest.raises(ValueError, match="disposable"):
        harness.run(root, args)
    args.game = game
    (root / "prefix").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="symlinks"):
        harness.run(root, args)
    (root / "prefix").unlink()
    (game / "wozmod/table.bin").write_bytes(b"mud")
    with pytest.raises(ValueError, match="changed since"):
        harness.run(root, args)
    (game / "wozmod/table.bin").write_bytes(b"mod")
    calls = []

    def launch(command, **kwargs):
        calls.append(command)
        assert kwargs["start_new_session"]
        return SimpleNamespace(wait=lambda: 0, poll=lambda: 0, returncode=0)

    monkeypatch.setattr(harness.subprocess, "Popen", launch)
    assert harness.run(root, args) == 0
    command = calls[0]
    for flag in ("--unshare-net", "--unshare-pid", "--unshare-ipc", "--die-with-parent"):
        assert flag in command
    assert command[command.index("--backend") + 1] == "headless"
    binds = [command[i + 1:i + 3] for i, item in enumerate(command) if item == "--bind"]
    shader_cache = template / "shader-cache"
    assert binds == [[str(root), str(root)], [str(root / "tmp"), "/tmp"],
                     [str(root / "runtime"), f"/run/user/{harness.os.getuid()}"],
                     *[[str(shader_cache / name), str(root / "home/cache" / name)] for name in
                       ("nvidia", "dxvk", "mesa_shader_cache", "mesa_shader_cache_db", "mesa_shader_cache_sf")]]
    assert command[command.index("WINEPREFIX") + 1] == str(root / "prefix")
    assert json.loads((root / "evidence/session.json").read_text(encoding="utf-8"))["game"] == str(game)
    with pytest.raises(FileExistsError):
        harness.run(root, args)


def test_size_renders_and_outputs_unscaled(tmp_path, monkeypatch):
    """Bug: --size is dropped (the run renders 1080p) or still upscales with FSR, so an ultrawide capture is wrong."""
    _slot_runtime(tmp_path, monkeypatch)
    root = tmp_path / "work/runtime-tests/wide"
    game = _staged(root / "game")
    (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(harness.subprocess, "Popen", lambda command, **kwargs: calls.append(command)
                        or SimpleNamespace(wait=lambda: 0, poll=lambda: 0, returncode=0))
    assert harness.main(["run", "--root", str(root), "--game", str(game),
                         "--target", harness.TARGET, "--size", "3440x1440"]) == 0
    command = calls[0]
    for flag, value in (("-W", "3440"), ("-H", "1440"), ("-w", "3440"), ("-h", "1440")):
        assert command[command.index(flag) + 1] == value
    assert "-F" not in command
    session = json.loads((root / "evidence/session.json").read_text(encoding="utf-8"))
    assert session["render_size"] == session["output_size"] == [3440, 1440] and not session["fsr"]


def test_screen_refreshes_at_the_frame_rate_the_game_setting_asks_for(tmp_path, monkeypatch):
    """Bug: the compositor stays at 60 Hz under a display.fps=120 or 240 setting, so a high frame rate check silently
    runs at 60."""
    _slot_runtime(tmp_path, monkeypatch)
    monkeypatch.delenv("MUSOU_HARNESS_HZ", raising=False)
    rates = {}
    for name, ini in (("hz120", "[display]\nfps=120\n"), ("hz240", "[display]\nfps=240\n"), ("hz60", "")):
        root = tmp_path / "work/runtime-tests" / name
        game = _staged(root / "game")
        if ini:
            (game / "wozmod").mkdir(exist_ok=True)
            (game / "wozmod/settings.ini").write_text(ini, encoding="utf-8")
        (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
        calls = []
        monkeypatch.setattr(harness.subprocess, "Popen", lambda command, **kwargs: calls.append(command)
                            or SimpleNamespace(wait=lambda: 0, poll=lambda: 0, returncode=0))
        assert harness.main(["run", "--root", str(root), "--game", str(game),
                             "--target", harness.TARGET]) == 0
        rates[name] = calls[0][calls[0].index("-r") + 1]
    assert rates == {"hz120": "120", "hz240": "240", "hz60": "60"}


def test_bare_run_name_addresses_the_run_under_work_runtime_tests(tmp_path, monkeypatch):
    """Bug: a bare --root name resolves against the shell's directory, so a command sent from the repo root misses the
    run (or reaches another directory of that name)."""
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    (tmp_path / "work/runtime-tests/r1").mkdir(parents=True)
    (tmp_path / "r1").mkdir()
    sent = []
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: sent.append(root) or {"ok": True})
    monkeypatch.chdir(tmp_path)
    assert harness.main(["status", "--root", "r1"]) == 0
    assert sent == [(tmp_path / "work/runtime-tests/r1").resolve()]


def test_xenia_launch_keeps_native_frame_and_save_inside_its_storage(tmp_path, monkeypatch):
    """Bug: the reference emulator inherits MOZ scaling/save edits or accepts another run store."""
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    monkeypatch.setenv("MUSOU_HARNESS_HZ", "120")
    root = tmp_path / "work/xenia/runs/reference"
    game = root / "game"
    game.mkdir(parents=True)
    (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
    calls = []

    def launch(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(wait=lambda: 0, poll=lambda: 0, returncode=0)

    monkeypatch.setattr(harness.subprocess, "Popen", launch)
    arguments = ["run", "--root", str(root), "--game", str(game),]
    assert harness.main(arguments + ["--target", harness.XENIA]) == 0
    command = calls[0]
    for flag, value in (("-W", "1280"), ("-H", "720"), ("-w", "1280"), ("-h", "720"), ("-r", "60")):
        assert command[command.index(flag) + 1] == value
    assert "-F" not in command
    for flag in ("--unshare-net", "--unshare-pid", "--unshare-ipc", "--die-with-parent"):
        assert flag in command
    session = json.loads((root / "evidence/session.json").read_text(encoding="utf-8"))
    assert session["render_size"] == session["output_size"] == [1280, 720]
    assert not session["fsr"]
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: {"ok": True})
    assert harness.main(["status", "--root", str(root)]) == 0
    assert harness.main(arguments + ["--target", harness.TARGET]) == 1
    outside = tmp_path / "work/runtime-tests/reference"
    outside.mkdir(parents=True)
    assert harness.main(["run", "--root", str(outside), "--game", str(game),
                         "--target", harness.XENIA]) == 1
    assert harness.main(["status", "--root", str(tmp_path / "work/xenia/runs")]) == 1
    assert len(calls) == 1


def test_timeout_does_not_overwrite_pending_input(tmp_path):
    (tmp_path / "control").mkdir()
    harness.write_json(tmp_path / "control/ready.json", {})
    with pytest.raises(TimeoutError, match="outcome is unknown"):
        harness.send(tmp_path, {"action": "status"}, 0.01)
    pending = (tmp_path / "control/request.json").read_bytes()
    with pytest.raises(ValueError, match="pending"):
        harness.send(tmp_path, {"action": "stop"}, 0.01)
    assert (tmp_path / "control/request.json").read_bytes() == pending
    for value in ("nan", "inf", "0", "3601"):
        with pytest.raises(argparse.ArgumentTypeError):
            harness.bounded(value)


def test_reject_host_input_and_capture_symlink(tmp_path, monkeypatch):
    monkeypatch.delenv("GAMESCOPE_WAYLAND_DISPLAY", raising=False)
    with pytest.raises(ValueError, match="isolated"):
        harness.tap_keys(["Return"], 0.08, 1.0)
    (tmp_path / "evidence").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="symlinks"):
        harness.perform(tmp_path, {"action": "capture", "name": "escape"})


def test_click_rejects_points_outside_the_run_frame_before_delivery(tmp_path, monkeypatch):
    """Bug: a click outside the native frame reaches XTest, or input uses the host display."""
    monkeypatch.delenv("GAMESCOPE_WAYLAND_DISPLAY", raising=False)
    with pytest.raises(ValueError, match="isolated"):
        harness.click_point(100, 200)
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    root = tmp_path / "work/xenia/runs/click-test"
    (root / "evidence").mkdir(parents=True)
    harness.write_json(root / "evidence/session.json", {"render_size": [1280, 720]})
    clicked = []
    monkeypatch.setattr(harness, "click_point", lambda x, y: clicked.append((x, y)))
    response = harness.perform(root, {"action": "click", "x": 1279, "y": 719})
    assert response == {"action": "click", "x": 1279, "y": 719, "button": "left"}
    for x, y in ((-1, 0), (0, -1), (1280, 0), (0, 720), (1.5, 200), (True, 200)):
        with pytest.raises(ValueError, match="inside 1280x720"):
            harness.perform(root, {"action": "click", "x": x, "y": y})
    assert clicked == [(1279, 719)]
    sent = []
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: sent.append(request) or {"ok": True})
    assert harness.main(["click", "--root", str(root), "100", "200"]) == 0
    assert sent == [{"action": "click", "x": 100, "y": 200}]


def test_key_command_keeps_one_key_request_and_times_sequences(tmp_path, monkeypatch):
    root = tmp_path / "work/runtime-tests/run"
    root.mkdir(parents=True)
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    sent = []
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: sent.append((request, timeout)) or {"ok": True})
    assert harness.main(["key", "--root", str(root), "Return"]) == 0
    assert harness.main(["key", "--root", str(root), "--gap", "0.5", "Down", "Down"]) == 0
    assert sent[0] == ({"action": "key", "key": "Return", "hold": 0.08}, 30)
    assert sent[1] == ({"action": "keys", "keys": ["Down", "Down"], "hold": 0.08, "gap": 0.5}, 30 + 2 * 0.58)


def test_pad_request_reaches_supervisor_and_reports_its_failure(tmp_path):
    """Bugs: a mistyped input goes to the pad unchecked, or a failed press is reported as done."""
    (tmp_path / "control").mkdir()
    with pytest.raises(ValueError, match="pad inputs"):
        harness.perform(tmp_path, {"action": "pad", "names": ["A+Q"], "hold": 0.08, "gap": 0.05})
    assert not (tmp_path / "control/pad.json").exists()

    def supervisor(error):
        request = tmp_path / "control/pad.json"
        while not request.exists():
            time.sleep(0.01)
        taken.append(json.loads(request.read_text(encoding="utf-8"))["names"])
        harness.write_json(tmp_path / "control/pad-done.json", {"error": error} if error else {})
        request.unlink()

    taken = []
    for error in (None, "device gone"):
        thread = threading.Thread(target=supervisor, args=(error,))
        thread.start()
        request = {"action": "pad", "names": ["A", "LB+R-UP"], "hold": 0.08, "gap": 0.05}
        if error:
            with pytest.raises(ValueError, match=error):
                harness.perform(tmp_path, request)
        else:
            harness.perform(tmp_path, request)
        thread.join()
    assert taken == [["A", "LB+R-UP"]] * 2


def test_memory_actions_peek_poke_and_find_across_chunks(tmp_path, monkeypatch):
    """Bug: find misses a pattern that straddles two chunks."""
    import ctypes
    import mmap
    import os

    monkeypatch.setattr(harness, "game_pid", os.getpid)
    monkeypatch.setattr(harness, "ADDRESS_LIMIT", 1 << 64)
    monkeypatch.setattr(harness, "FIND_CHUNK", mmap.PAGESIZE)
    pages = mmap.mmap(-1, 2 * mmap.PAGESIZE)
    base = ctypes.addressof(ctypes.c_char.from_buffer(pages))
    pattern, at = os.urandom(24), mmap.PAGESIZE - 8
    pages[at:at + 24] = pattern
    assert f"{base + at:#x}" in harness.perform(tmp_path, {"action": "find", "hex": pattern.hex()})["addresses"]
    peeked = harness.perform(tmp_path, {"action": "peek", "address": base + at, "length": 24})
    assert peeked["hex"] == pattern.hex()
    poked = harness.perform(tmp_path, {"action": "poke", "address": base + at, "hex": "deadbeef"})
    assert poked["before"] == pattern[:4].hex() and pages[at:at + 4] == bytes.fromhex("deadbeef")
    for request in (
        {"action": "peek", "address": -1, "length": 4},
        {"action": "peek", "address": base, "length": harness.MAX_PEEK + 1},
        {"action": "poke", "address": base, "hex": "abc"},
        {"action": "poke", "address": base, "hex": "00" * (harness.MAX_POKE + 1)},
        {"action": "find", "hex": ""},
    ):
        with pytest.raises(ValueError):
            harness.perform(tmp_path, request)
    monkeypatch.setattr(harness, "ADDRESS_LIMIT", 1 << 32)
    with pytest.raises(ValueError, match="below"):
        harness.perform(tmp_path, {"action": "peek", "address": (1 << 32) - 2, "length": 4})


def test_troops_near_counts_used_units_by_their_actors_x_and_z_around_the_player(tmp_path):
    """Bug: a wrong unit stride, the player or a free unit counted, height counted as distance, or the last unit
    dropped: the spawn row would pass or fail on the wrong number."""
    import os
    import struct

    actors = 0x100000
    me = (5000.0, 0.0, 5000.0)
    units = {0: me, 1: (5900.0, 300.0, 4100.0), 2: (6100.0, 0.0, 5000.0), 3: me, 4: (4000.0, 0.0, 6000.0),
             5: (5000.0, 9000.0, 5000.0), 254: (5500.0, 0.0, 5500.0)}
    free = {3}
    memory = tmp_path / "memory"
    with memory.open("wb") as f:
        for i, at in units.items():
            f.seek(harness.UNITS + i * harness.UNIT_SIZE + 0x14)
            f.write(struct.pack("<I", actors + i * 0x100))
            f.seek(harness.UNITS + i * harness.UNIT_SIZE + 0xBC)
            f.write(struct.pack("<I", 0 if i in free else 1))
            f.seek(actors + i * 0x100 + harness.ACTOR_AT)
            f.write(struct.pack("<3f", *at))
        f.truncate(harness.UNITS + harness.UNIT_COUNT * harness.UNIT_SIZE)
    fd = os.open(memory, os.O_RDONLY)
    try:
        assert harness.troops_near(fd, 1000) == 4
    finally:
        os.close(fd)


def test_test_mailbox_screen_wait_and_say(tmp_path, monkeypatch):
    """Bugs: a wait is met by text set before it began; a refusal loses the number a check branches on; a scene (op 8)
    is sent as a script, or one whose cast is absent is reported as nonexistent."""
    import ctypes
    import mmap
    import os
    import struct

    monkeypatch.setattr(harness, "game_pid", os.getpid)
    image = mmap.mmap(-1, 0x1000 + harness.TEST_SIZE + 0x20)
    base = ctypes.addressof(ctypes.c_char.from_buffer(image))
    monkeypatch.setattr(harness, "DLL_BASE", base)
    image[:0x1000] = pe_image(0x1000, (b".data", harness.TEST_SIZE + 0x20, 0x1000, 0, 0))
    block = 0x1010
    image[block:block + 24] = struct.pack("<16s2I", harness.TEST_MAGIC, harness.TEST_VERSION, harness.TEST_SIZE)

    def put(at: int, *records: tuple[struct.Struct, tuple]) -> None:
        for layout, values in records:
            layout.pack_into(image, at, *values)
            at += layout.size

    text, quad = harness.TEST_TEXT, harness.TEST_QUAD
    put(block + harness.TEST_HEADER.size - 4, (struct.Struct("<I"), (2,)),
        (text, (6, 0x4F4D1F, 2, 5, 0, "Rowan!".encode())), (text, (7, 0x1, 1, 40, 0, b"Save?")))
    put(block + harness.TEST_SNAPSHOT, (struct.Struct("<3I"), (41, 2, 4)),
        (text, (1, 0x53C225, 100, 200, 300, b"Defeat \x84\x40da\nNobunaga")),
        (text, (4, 0x1, 0, 0, 0, b"caption")))
    at = block + harness.TEST_SNAPSHOT + 12 + harness.TEST_TEXTS * text.size
    put(at, *[(quad, (21, 0x581A22, 7, 4074 << 16 | 3, 10, 20, 168, 28))] * 2,
        (quad, (21, 0x1, 8, 0, 0, 0, 1, 1)), (quad, (22, 0x2, 9, 4079 << 16 | 12, 5, 6, 7, 8)))
    received, stop = [], threading.Event()

    def game() -> None:
        while not stop.is_set():
            command, done, op, arg = struct.unpack_from("<4I", image, block + 28)
            struct.pack_into("<I", image, block + 24, 50)
            if command != done:
                if op == 2:
                    received.append((arg, image[block + 48:block + 48 + harness.TEST_INPUT].rstrip(b"\0")))
                if op in (3, 4, 5, 6, 8):
                    received.append((op, arg))
                    busy = op == 4 and received.count((4, arg)) == 1
                    refused = {(3, 8): 3, (8, 2): 7}.get((op, arg), 4 if busy else 0)
                    struct.pack_into("<I", image, block + 44, refused)
                struct.pack_into("<I", image, block + 32, command)
            time.sleep(0.005)

    thread = threading.Thread(target=game)
    thread.start()
    try:
        seen = harness.perform(tmp_path, {"action": "screen"})
        assert seen["frame"] == 41 and seen["texts"][0] == {
            "x": 100, "y": 200, "width": 300, "caller": "0x53c225", "text": "Defeat Ōda\nNobunaga"}
        assert seen["texts"][1]["hook"] == "caption" and seen["unnamed_quads"] == 1
        assert seen["boxes"] == [{"x": 0, "y": 0, "width": 1, "height": 1, "caller": "0x1", "count": 1}]
        assert seen["textures"][0] == {"texture": "4074.3", "x": 10, "y": 20, "width": 168, "height": 28,
                                       "caller": "0x581a22", "count": 2}
        assert [w["set"] for w in seen["windows"]] == ["window 2", "message box"]
        wait = {"action": "wait", "seconds": 0.3}
        assert harness.perform(tmp_path, wait | {"text": "Ōda Nobunaga"})["matches"][0]["y"] == 200
        assert harness.perform(tmp_path, wait | {"texture": "4079.12"})["matches"][0]["x"] == 5
        with pytest.raises(TimeoutError):
            harness.perform(tmp_path, wait | {"text": "Rowan"})
        with pytest.raises(ValueError):
            harness.perform(tmp_path, wait | {"text": "a", "texture": "4079.12"})
        assert harness.perform(tmp_path, {"action": "say", "text": "Ōda"}) == {"window": 1}
        harness.perform(tmp_path, {"action": "notice", "text": "\u6575"})
        assert harness.perform(tmp_path, {"action": "win"}) == {"queued": "win"}
        with pytest.raises(harness.Refused, match="not in a battle") as refused:
            harness.perform(tmp_path, {"action": "lose"})
        assert refused.value.result == harness.Refused.BATTLE_ENDING
        assert harness.perform(tmp_path, {"action": "script", "number": 12}) == {"queued": 12}
        assert harness.perform(tmp_path, {"action": "scene", "number": 1}) == {"scene": 1}
        with pytest.raises(RuntimeError, match="not on the field"):
            harness.perform(tmp_path, {"action": "scene", "number": 2})
        harness.perform(tmp_path, {"action": "unlock"})
        assert received == [(1, b"\x84\x40da"), (2, "\u6575".encode("cp932")), (3, 7), (3, 8), (4, 12), (4, 12), (8, 1),
                            (8, 2), (5, 0)]
    finally:
        stop.set()
        thread.join()
    struct.pack_into("<I", image, block + 20, harness.TEST_SIZE + 4)
    with pytest.raises(ValueError, match="does not match"):
        harness.perform(tmp_path, {"action": "screen"})
    image[block:block + 16] = bytes(16)
    with pytest.raises(ValueError, match="--test"):
        harness.perform(tmp_path, {"action": "screen"})


def test_stage_scripts_name_the_dialog_and_notice_records(tmp_path, monkeypatch):
    import builtins
    import struct

    mem_file = tmp_path / "mem.bin"
    memory = bytearray(0x400)
    mem_file.write_bytes(memory)
    real_open = builtins.open
    monkeypatch.setattr(harness, "game_pid", lambda: 4242)
    monkeypatch.setattr(builtins, "open",
                        lambda file, *a, **kw: real_open(mem_file if file == "/proc/4242/mem" else file, *a, **kw))
    base = 0x100
    globals_ = {"STAGE": base, "STAGE_DATA": base + 4, "SCRIPT_TABLE": base + 8, "SCRIPT_EVENTS": base + 16}
    for name, address in globals_.items():
        monkeypatch.setattr(harness, name, address)
    with pytest.raises(RuntimeError, match="not in a battle"):
        harness.perform(tmp_path, {"action": "scripts"})
    scripts, events = base + 0x40, base + 0x20
    struct.pack_into("<5I", memory, base, 1, 0xBEEF, scripts, 2, events)
    struct.pack_into("<2I", memory, base + 0x4C, 0x20, 0x40)
    struct.pack_into("<2I", memory, base + 0x20, scripts + 0x100, scripts + 0x140)
    memory[base + 0x60:base + 0x66] = bytes([1, 2, 0, 0, 1, 2])
    memory[base + 0x80:base + 0x86] = bytes([0, 7, 0, 1, 0, 1])
    struct.pack_into("<16H", memory, base + 0x140, 0x26, 59, 6, 1, 0, 0, 1, 0, 0x25, 42, 55, 0, 0, 0, 0, 0)
    struct.pack_into("<8H", memory, base + 0x180, 0x0A, 1, 0, 0, 0, 0, 0, 0)
    mem_file.write_bytes(memory)
    assert harness.perform(tmp_path, {"action": "scripts"}) == {"stage": 1, "scripts": [
        {"index": 0, "type": 2, "fired": True, "queued": True, "dialogs": [6], "notices": [42]},
        {"index": 1, "type": 7, "fired": False, "queued": False, "dialogs": [], "notices": []}]}


def test_tour_checks_screens_and_diff(tmp_path):
    from PIL import Image

    seen = {"texts": [
        {"x": 100, "y": 100, "width": 200, "text": "Larch", "caller": "0x1"},
        {"x": 250, "y": 110, "width": 100, "text": "Sound", "caller": "0x2"},
        {"x": 1200, "y": 300, "width": 120, "text": "Too wide", "caller": "0x3"},
        {"x": 100, "y": 400, "width": 48, "text": "\u8a2d\u5b9a", "caller": "0x3"},
    ], "windows": [{"text": "\u672a\u7ffb\u8a33"}], "textures": [{"texture": "4085.6"}, {"texture": "4080.0"}]}
    checks = harness.tour_checks(seen)
    assert checks == {"cjk": ["\u672a\u7ffb\u8a33", "\u8a2d\u5b9a"], "overflow": ["Too wide"], "overlap": [["Larch", "Sound"]]}

    runs = []
    for shade, texts in ((0, ["Larch", "Sound"]), (200, ["Larch", "Sounds"])):
        root = tmp_path / f"run{shade}"
        (root / "evidence").mkdir(parents=True)
        Image.new("L", (8, 8), shade).save(root / "evidence/tour-00-options.png")
        stop = {"name": "options", "png": "evidence/tour-00-options.png",
                "screen": {"texts": [{"text": t} for t in texts]}, "checks": {}}
        (root / "evidence/tour-report.json").write_text(json.dumps({"stops": [stop]}), encoding="utf-8")
        runs.append(root)
    same, = harness.tour_diff(runs[0], runs[0])
    assert not same["changed"] and same["image_change"] == 0
    row, = harness.tour_diff(*runs)
    assert row["changed"] and row["gone"] == ["Sound"] and row["new"] == ["Sounds"]
    assert row["image_change"] == round(200 / 255, 4)


@pytest.mark.parametrize("script, reason", [("exit 0\n", "quit"), ("exit 5\n", "crash")])
def test_ended_run_tells_a_crash_from_a_quit(tmp_path, monkeypatch, script, reason):
    """Bug: a game crash and a quit both end the harness with 139, so a crash reads as a clean exit."""
    _slot_runtime(tmp_path, monkeypatch)
    root = tmp_path / "run"
    _staged(root / "game")
    (root / "launch.sh").write_text(script, encoding="utf-8")
    monkeypatch.setenv("MUSOU_HARNESS_ROOT", str(root))
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "synthetic-test-only")
    monkeypatch.setattr(harness, "start_audio", lambda root: None)
    real = harness.subprocess.Popen

    def launch(command, **kwargs):
        if command[0] == "bash":
            return real(command, **kwargs)
        harness.serve(root)
        return SimpleNamespace(poll=lambda: 139, wait=lambda **kwargs: 139, returncode=139, pid=0)

    monkeypatch.setattr(harness.subprocess, "Popen", launch)
    args = argparse.Namespace(game=root / "game", target=harness.TARGET, timeout=30, pad=False)
    assert harness.run(root, args) == 139
    record = harness.exit_info(root)
    assert record["reason"] == reason and record["game_returncode"] == int(script.split()[1])
    with pytest.raises(ValueError, match=rf"the run has ended: {reason} \(game exit status {script.split()[1]}\)"):
        harness.send(root, {"action": "status"}, 1)


def test_server_reports_its_end_and_never_exits_into_gamescope(tmp_path, monkeypatch):
    """Bug: the server exits after a start failure, so gamescope runs its exit path and segfaults."""
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    root = tmp_path / "work/runtime-tests/serve-test"
    (root / "control").mkdir(parents=True)

    def fail(root):
        raise harness.subprocess.CalledProcessError(1, ["pactl", "set-default-sink"])

    class Held(Exception):
        pass

    def sleep(seconds):
        raise Held

    monkeypatch.setattr(harness, "serve", fail)
    monkeypatch.setattr(harness.time, "sleep", sleep)
    with pytest.raises(Held):
        harness.main(["_serve", "--root", str(root)])
    assert json.loads((root / "control/serve-exit.json").read_text(encoding="utf-8")) == {"returncode": 1}


def test_run_kills_the_sandbox_once_the_server_ends(tmp_path, monkeypatch):
    """Bug: the supervisor waits for gamescope to exit on its own, and gamescope segfaults on exit."""
    _slot_runtime(tmp_path, monkeypatch)
    root = tmp_path / "run"
    _staged(root / "game")
    (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
    killed, polls = [], []

    def poll():
        polls.append(1)
        assert len(polls) < 500, "the supervisor waited for gamescope to exit"
        return -9 if killed else None

    def launch(command, **kwargs):
        harness.write_json(root / "evidence/game-exit.json", {"stopped": True, "time": 0})
        harness.write_json(root / "control/serve-exit.json", {"returncode": 0})
        return SimpleNamespace(pid=4242, returncode=None, poll=poll, wait=lambda **kwargs: -9)

    monkeypatch.setattr(harness.subprocess, "Popen", launch)
    monkeypatch.setattr(harness.os, "killpg", lambda pid, sig: killed.append((pid, sig)))
    args = argparse.Namespace(game=root / "game", target=harness.TARGET, timeout=30, pad=False)
    assert harness.run(root, args) == 0
    assert killed == [(4242, harness.signal.SIGKILL)]
    assert harness.exit_info(root)["reason"] == "stopped"


def test_story_first_step_puts_the_story_select_cursor_on_shu_from_wherever_it_opened(monkeypatch):
    """Bugs: the select opens on the story last played (Wei after a check's Wei chapter), and the main menu's Return
    sends the camp edges' keys from that row, into the wrong camp; a step that walks the column it opened in never
    leaves Story Z; Up and Down swapped walk past Shu. A fake select with the stock rules (0x59F1D0: Left and Right swap
    the column and keep each column's row, Up and Down wrap), started from every column and row."""
    state, stories = 0x5000, [[0, 1, 2, 3], [5, 6, 7, 8, 4]]
    for column in (0, 1):
        for row in range(len(stories[column])):
            at = {"column": column, "rows": [row if column == 0 else 0, row if column == 1 else 0]}

            def peek(root, address, at=at):
                c = at["column"]
                return {harness.STORY_SELECT: state, state + harness.STORY_COLUMN: c,
                        state + harness.STORY_UNDER_CURSOR: stories[c][at["rows"][c]],
                        state + harness.STORY_COUNTS: len(stories[0]),
                        **{state + harness.STORY_TABLE + 4 * r: s for r, s in enumerate(stories[0])}}[address]

            def press(root, keys, *args, at=at, **kwargs):
                for key in keys:
                    c = at["column"]
                    if key in ("Left", "Right"):
                        at["column"] = 1 - c
                    else:
                        at["rows"][c] = (at["rows"][c] + (1 if key == "Down" else -1)) % len(stories[c])

            monkeypatch.setattr(harness, "peek_u32", peek)
            monkeypatch.setattr(harness, "drive_step", press)
            harness.pick_story_first(Path("run"), "menu@story -> story-select")
            assert (at["column"], at["rows"][0]) == (0, 0), (column, row)


def test_discard_step_fills_the_played_officers_eight_weapon_slots_and_drops_one_per_officer(monkeypatch):
    """Bugs: a wrong officer stride or slot offset fills another officer's weapons, so the drop is simply stored and the
    discard list never opens; a copy with no skill squares draws no pips; a drop for the played officer alone (what a
    pickup never writes) leaves the next officer's weapon-acquired page empty, and it never accepts input."""
    officers = [5, 6, 7]
    memory = {0x801ABC + 0x28 * i: f"{o:02x}000000" for i, o in enumerate(officers)}
    for o in officers:
        memory[0x7FB668 + o * 220] = f"{o:02x}" * 24
    pokes = {}

    def fake_ask(root, request, timeout=30):
        if request["action"] == "peek":
            return {"hex": memory[request["address"]]}
        pokes[request["address"]] = request["hex"]
        return {}

    monkeypatch.setattr(harness, "ask", fake_ask)
    assert harness.stage_discard(Path("run")) == 5
    copy = lambda o: f"{o:02x}" * 6 + "04" + f"{o:02x}" * 17
    held = [0x7FB668 + 5 * 220 + 0x18 * slot for slot in range(1, 8)]
    drops = [0x801C3C + 0x1A * i for i in range(3)]
    assert sorted(pokes) == held + drops
    assert all(pokes[address] == copy(5) for address in held)
    assert [pokes[address] for address in drops] == [copy(o) + f"00{i:02x}" for i, o in enumerate(officers)]


def test_route_resumes_where_it_left_and_stops_after_outside_input(tmp_path, monkeypatch):
    """Bug: a key sent by hand, or a route that failed midway, leaves the recorded screen stale,
    and the next route sends its keys from the wrong screen."""
    (tmp_path / "evidence").mkdir()
    journal, sent, at = tmp_path / "evidence/actions.jsonl", [], ["boot"]
    moves = {}
    for source, destination, steps in routes.EDGES:
        if len(steps) == 1 and isinstance(steps[0][0], list):
            moves[(source, tuple(steps[0][0]))] = destination
    moves[("boot", ("Escape",))] = "title"

    def game(root, request, timeout):
        sent.append(request)
        keys = request.get("keys") or [request.get("key")]
        at[0] = moves.get((at[0], tuple(keys)), at[0])
        with journal.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"request": request, "response": {"ok": True}}) + "\n")
        texture = (routes.SCREENS[at[0]] or {"texture": "none"})["texture"].split("|")[0]
        return {"ok": True, "texts": [], "windows": [], "textures": [{"texture": texture}]}

    real_sleep = harness.time.sleep
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: real_sleep(min(seconds, 0.01)))
    monkeypatch.setattr(harness, "send", game)
    assert harness.route(tmp_path, "options") == 0 and at[0] == "options"
    assert harness.route(tmp_path, "game-settings") == 0 and at[0] == "game-settings"
    assert json.loads((tmp_path / "evidence/route.json").read_text(encoding="utf-8"))["at"] == "game-settings"
    with journal.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"request": {"action": "key", "key": "Down"}, "response": {"ok": True}}) + "\n")
    before = len(sent)
    assert harness.route(tmp_path, "options") == 1
    assert len(sent) == before

    journal.unlink()
    (tmp_path / "evidence/route.json").unlink()
    at[0] = "boot"
    del moves[("options", ("Return",))]
    monkeypatch.setattr(harness, "TOUR_WAIT", 0.1)
    assert harness.route(tmp_path, "game-settings") == 1 and at[0] == "options"
    before = len(sent)
    assert harness.route(tmp_path, "options") == 1
    assert len(sent) == before


def test_run_root_is_the_main_checkouts_work_from_any_worktree(tmp_path, monkeypatch, linked_worktree):
    """Bugs: a harness started from a linked worktree refuses the runs prepare_run.py staged in the main checkout's
    work/, or accepts runs under the worktree's own work/ or another checkout's."""
    main, worktree = linked_worktree
    monkeypatch.setattr(checkout, "REPO", worktree)
    sent = []
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: sent.append(root) or {"ok": True})
    mine, xenia = main / "work/runtime-tests/run", main / "work/xenia/runs/run"
    refused = [main / "work/runtime-tests", worktree / "work/runtime-tests/run", tmp_path / "old/work/runtime-tests/run"]
    for root in [mine, xenia, *refused]:
        root.mkdir(parents=True, exist_ok=True)
    assert [harness.main(["status", "--root", str(root)]) for root in (mine, xenia, *refused)] == [0, 0, 1, 1, 1]
    assert sent == [mine.resolve(), xenia.resolve()]


def fake_game(monkeypatch, quad_visible):
    """A test mailbox in fake game memory whose pump runs commands and calls quad_visible(t) each tick,
    which sets whether the texture 4079.12 is drawn. Returns (stop, thread, frame counter)."""
    import ctypes
    import mmap
    import os
    import struct

    monkeypatch.setattr(harness, "game_pid", os.getpid)
    image = mmap.mmap(-1, 0x1000 + harness.TEST_SIZE + 0x20)
    base = ctypes.addressof(ctypes.c_char.from_buffer(image))
    monkeypatch.setattr(harness, "DLL_BASE", base)
    image[:0x1000] = pe_image(0x1000, (b".data", harness.TEST_SIZE + 0x20, 0x1000, 0, 0))
    block = 0x1010
    image[block:block + 24] = struct.pack("<16s2I", harness.TEST_MAGIC, harness.TEST_VERSION, harness.TEST_SIZE)
    quads = block + harness.TEST_SNAPSHOT + 12 + harness.TEST_TEXTS * harness.TEST_TEXT.size
    harness.TEST_QUAD.pack_into(image, quads, 21, 0x1, 7, 4079 << 16 | 12, 5, 6, 7, 8)
    stop, frames, start = threading.Event(), [0], time.monotonic()

    def pump() -> None:
        while not stop.is_set():
            frames[0] += 1
            struct.pack_into("<I", image, block + 24, frames[0])
            struct.pack_into("<3I", image, block + harness.TEST_SNAPSHOT, frames[0], 0,
                             int(quad_visible(time.monotonic() - start)))
            command, done = struct.unpack_from("<2I", image, block + 28)
            if command != done:
                struct.pack_into("<I", image, block + 32, command)
            time.sleep(0.005)

    thread = threading.Thread(target=pump)
    thread.start()
    return stop, thread, frames


def test_wait_capture_takes_the_screenshot_while_the_match_is_still_drawn(tmp_path, monkeypatch):
    """Bug: capturing after the wait returns, or after a fixed settle, misses a banner that is up for
    half a second."""
    (tmp_path / "evidence").mkdir()
    stop, thread, _ = fake_game(monkeypatch, lambda t: 0.15 <= t < 0.65)
    shots = []

    def screenshot(command, **kwargs):
        shots.append(time.monotonic())
        drawn = harness.perform(tmp_path, {"action": "screen"})["textures"]
        assert [q["texture"] for q in drawn] == ["4079.12"]
        Path(command[2]).write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\0IEND\xaeB\x60\x82")

    monkeypatch.setattr(harness.subprocess, "run", screenshot)
    try:
        started = time.monotonic()
        found = harness.perform(tmp_path, {"action": "wait", "texture": "4079.12", "seconds": 3,
                                           "capture": "banner"})
    finally:
        stop.set()
        thread.join()
    assert found["path"] == str(tmp_path / "evidence/banner.png") and (tmp_path / "evidence/banner.png").is_file()
    assert len(shots) == 1 and shots[0] - started < 0.45
    assert found["frames_to_capture"] >= 0 and found["matches"][0]["x"] == 5


def test_wait_capture_refuses_a_taken_name_at_once_and_skips_the_shot_on_timeout(tmp_path, monkeypatch):
    """Bugs: a matched wait that then fails on a taken name wastes the transient it waited for, and a
    timed-out wait captures a screen that never matched."""
    (tmp_path / "evidence").mkdir()
    (tmp_path / "evidence/taken.png").write_bytes(b"")
    stop, thread, _ = fake_game(monkeypatch, lambda t: 0)
    shots = []
    monkeypatch.setattr(harness.subprocess, "run", lambda *a, **k: shots.append(a))
    wait = {"action": "wait", "texture": "4079.12", "seconds": 0.3}
    try:
        started = time.monotonic()
        with pytest.raises(ValueError, match="already exists"):
            harness.perform(tmp_path, wait | {"seconds": 30, "capture": "taken"})
        assert time.monotonic() - started < 1
        with pytest.raises(ValueError, match="filename stem"):
            harness.perform(tmp_path, wait | {"capture": "../x"})
        with pytest.raises(TimeoutError):
            harness.perform(tmp_path, wait | {"capture": "never"})
    finally:
        stop.set()
        thread.join()
    assert shots == [] and not (tmp_path / "evidence/never.png").exists()


def test_wait_command_sends_capture_and_allows_time_for_the_screenshot(tmp_path, monkeypatch):
    """Bug: the --capture flag is dropped before the request, or the client gives up before the shot."""
    root = tmp_path / "work/runtime-tests/run"
    root.mkdir(parents=True)
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    sent = []
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: sent.append((request, timeout)) or {"ok": True})
    assert harness.main(["wait", "--root", str(root), "--text", "x", "--timeout", "60"]) == 0
    assert harness.main(["wait", "--root", str(root), "--text", "x", "--timeout", "60", "--capture", "b"]) == 0
    plain, shot = sent
    assert "capture" not in plain[0] and shot[0]["capture"] == "b" and shot[1] > plain[1]


def test_check_exits_one_and_reports_a_failed_row(tmp_path, monkeypatch):
    """Bug: check exits 0 or drops a failed assertion, so a regression run reads as green."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    (tmp_path / "evidence").mkdir()
    spec = tmp_path / "spec.toml"
    spec.write_text('[[screen]]\nname = "two-lines"\nroute = "menu"\n'
                    '[[screen.assert]]\nkind = "line_count"\nmax = 1\n', encoding="utf-8")
    drawn = {"texts": [{"text": "a\nb", "x": 10, "y": 10, "width": 40, "caller": "0x1"}],
             "textures": [], "windows": []}
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(harness, "route", lambda root, name, stage, movie=None: 0)
    monkeypatch.setattr(harness, "ask", lambda root, request: drawn)
    assert harness.check(tmp_path, spec) == 1
    report = json.loads((tmp_path / "evidence/check-report.json").read_text(encoding="utf-8"))
    assert [(row["screen"], row["assertion"], row["ok"]) for row in report["rows"]] == [
        ("two-lines", "line_count", False)]


def test_check_driver_holds_the_battle_and_fires_its_script_before_routing_on(tmp_path, monkeypatch):
    """Bugs: the script is sent after the route to the screen, so a screen that fills from the script (the battle
    history) is checked empty; the battle is not held while the script waits out the opening dialog, so the idle player
    can lose it first (run 2026-11-13_1723-check)."""
    steps = []
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(harness, "route", lambda root, name, stage, movie=None: steps.append(name) or 0)

    def ask(root, request):
        if request["action"] == "screen":
            return {"frames_run": 0}
        steps.append(request["action"] + str(request.get("number", sorted(request.get("keep", [])))))
        return {"ok": True}

    monkeypatch.setattr(harness, "ask", ask)
    driver = harness.CheckDriver(tmp_path)
    driver.route("battle-history", script=10)
    driver.route("battle", script=7)
    held = "keep['life', 'no-defeat']"
    assert steps == ["battle", held, "script10", "battle-history", "battle", held, "script7"]


def test_check_driver_waits_out_the_opening_dialog_in_game_frames(tmp_path, monkeypatch):
    """Bugs: a refusal while the opening dialog plays ends the screen's row as unreachable; the wait is counted in wall
    seconds, so a loaded machine that runs the dialog's 2,700 frames in over a minute loses the screen; the wait never
    gives up while the game keeps refusing."""
    monkeypatch.setattr(harness, "route", lambda root, name, stage, movie=None: 0)
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    clock = iter(range(0, 100000, 100))
    monkeypatch.setattr(harness.time, "monotonic", lambda: next(clock))

    def game(accept_at):
        frames = iter(range(0, 100000, 300))
        state = {"now": 0, "sent": 0}

        def ask(root, request):
            if request["action"] == "screen":
                state["now"] = next(frames)
                return {"frames_run": state["now"]}
            state["sent"] += request["action"] == "script"
            assert state["sent"] < 100, "the wait never gives up"
            if request["action"] == "script" and state["now"] < accept_at:
                raise harness.Refused(harness.Refused.BUSY, "script: a script or scene is playing; retry")
            return {"ok": True}
        return ask

    monkeypatch.setattr(harness, "ask", game(2700))
    harness.CheckDriver(tmp_path).route("battle-history", script=10)
    monkeypatch.setattr(harness, "ask", game(10 ** 6))
    with pytest.raises(RuntimeError, match="retry"):
        harness.CheckDriver(tmp_path).route("battle-history", script=10)


def test_ask_carries_the_runtimes_refusal_number_across_the_supervisor(tmp_path, monkeypatch):
    """Bug: the supervisor's reply carries only the refusal's text, so a check cannot tell a battle that is ending from
    a script that is busy without matching words that change with the message."""
    replies = iter([{"ok": False, "error": "the game refused test op 4: ...", "refused": 3},
                    {"ok": False, "error": "no game is running"}])
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: next(replies))
    with pytest.raises(harness.Refused) as refused:
        harness.ask(tmp_path, {"action": "script", "number": 10})
    assert refused.value.result == harness.Refused.BATTLE_ENDING
    with pytest.raises(RuntimeError) as other:
        harness.ask(tmp_path, {"action": "script", "number": 10})
    assert not isinstance(other.value, harness.Refused)


def test_check_driver_forgets_the_battle_when_the_game_says_it_is_ending(tmp_path, monkeypatch):
    """Bug: the route position stays on the battle the game reported ending, so the next screen's route sends Escape
    into it and waits 90 s for a pause screen (run 2026-11-13_1723-check), where it should say the position is
    unknown. A refusal that leaves the battle up keeps the position."""
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)

    def route(root, name, stage, movie=None):
        harness.write_json(root / "evidence/route.json", {"at": name, "journal": 0})
        return 0

    def refuse(result):
        def ask(root, request):
            if request["action"] == "screen":
                return {"frames_run": 0}
            if request["action"] == "script":
                raise harness.Refused(result, f"script: the game refused test op 4 (result {result})")
            return {"ok": True}
        return ask

    monkeypatch.setattr(harness, "route", route)
    for result, after in ((harness.Refused.BATTLE_ENDING, None), (5, "battle")):
        root = tmp_path / str(after)
        (root / "evidence").mkdir(parents=True)
        monkeypatch.setattr(harness, "ask", refuse(result))
        with pytest.raises(harness.Refused, match=f"result {result}"):
            harness.CheckDriver(root).route("battle-history", script=10)
        assert harness.route_position(root) == after


def test_check_driver_reads_a_banner_once_its_plate_holds_still(tmp_path, monkeypatch):
    """Bug: the banner is read while it still slides in, so its text is at a passing x."""
    clock = iter(range(0, 1000, 5))
    monkeypatch.setattr(harness.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    plate = lambda x: {"x": x, "y": 273, "width": 28, "height": 35, "caller": "0x550211", "count": 1}
    frames = iter([[], [], [plate(1100)], [plate(1000)], [plate(986)], [plate(986)], [plate(986)]])
    monkeypatch.setattr(harness, "ask", lambda root, request: {"texts": [], "textures": [], "boxes": next(frames)})
    assert harness.CheckDriver(tmp_path).wait({"box_caller": "0x5501dd|0x550211", "timeout": 600})
    assert next(frames, "all read") == "all read"


def test_check_driver_keys_keep_the_route_position_only_while_its_screen_shows(tmp_path, monkeypatch):
    """Bugs: a cursor key on a screen loses the route position, so the next screen in the check is unreachable;
    or a key that left the screen keeps it, so the next route starts from the wrong place."""
    (tmp_path / "evidence").mkdir()
    harness.write_json(tmp_path / "evidence/route.json", {"at": "gallery-backgrounds", "journal": 0})
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    for drawn, after in (("4064.17", "gallery-backgrounds"), ("4079.169", None)):
        def ask(root, request):
            if request["action"] == "screen":
                return {"texts": [], "textures": [{"texture": drawn, "caller": "0x1"}], "boxes": []}
            with (root / "evidence/actions.jsonl").open("a", encoding="utf-8") as journal:
                journal.write(json.dumps({"request": request}) + "\n")
            return {}

        monkeypatch.setattr(harness, "ask", ask)
        harness.CheckDriver(tmp_path).keys(["Right"])
        assert harness.route_position(tmp_path) == after


def test_screen_names_the_routed_screen_it_shows_or_says_none_reaches_it(tmp_path, monkeypatch, capsys):
    """Bugs: a frame of a routed screen is reported as unrouted (agents add a duplicate route), or a screen reached by
    hand reads as routed, so nobody adds the route the next agent needs."""
    (tmp_path / "work/runtime-tests/r1").mkdir(parents=True)
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    frames = {"title": [{"texture": "4085.0"}], "unrouted": [{"texture": "9999.0"}]}
    for frame, textures in frames.items():
        monkeypatch.setattr(harness, "send", lambda root, request, timeout: {"ok": True, "texts": [],
                                                                             "textures": textures})
        assert harness.main(["screen", "--root", "r1"]) == 0
        out = capsys.readouterr()
        assert json.loads(out.out)["routes"] == ([] if frame == "unrouted" else ["title"])
        assert (harness.NO_ROUTE in out.err) == (frame == "unrouted")


@pytest.mark.parametrize("result, reason", [(6, "already riding"), (7, "allows no horse"), (3, "not in a battle")])
def test_mount_refusal_gives_the_ops_own_reason_and_the_shared_ones(tmp_path, result, reason):
    """Bugs: an op's own refusal text is lost behind the shared one (result 7 read as the sub-scene cast error), or a
    shared result such as 3 crashes because the op has no text of its own for it."""
    block, memory = 0x100, tmp_path / "mem"
    memory.write_bytes(bytes(block + 48 + harness.TEST_INPUT))
    fd = os.open(memory, os.O_RDWR)

    def game():
        while not (command := struct.unpack("<I", os.pread(fd, 4, block + 28))[0]):
            time.sleep(0.005)
        os.pwrite(fd, struct.pack("<I", result), block + 44)
        os.pwrite(fd, struct.pack("<I", command), block + 32)

    threading.Thread(target=game, daemon=True).start()
    with pytest.raises(RuntimeError, match=reason):
        harness.mount(fd, block, 0)
    os.close(fd)


def answer_ops(fd: int, block: int, results: list[int]) -> list[tuple[int, int]]:
    """Run each mailbox command as the game thread would, answering with the next result; the (op, arg) pairs seen."""
    seen = []

    def game():
        for result in results:
            while (command := struct.unpack("<I", os.pread(fd, 4, block + 28))[0]) == \
                    struct.unpack("<I", os.pread(fd, 4, block + 32))[0]:
                time.sleep(0.005)
            seen.append(struct.unpack("<2I", os.pread(fd, 8, block + 36)))
            os.pwrite(fd, struct.pack("<I", result), block + 44)
            os.pwrite(fd, struct.pack("<I", command), block + 32)

    threading.Thread(target=game, daemon=True).start()
    return seen


def test_mount_waits_while_the_players_afterimage_is_on_the_field(tmp_path):
    """Bug: `mount` put the player on its horse while an attack's afterimage still replayed its motions; the
    afterimage took the riding motion with no horse and the game crashed at 0x468DEA (run 2026-11-27_0211-mount-b).
    The runtime now answers busy until none is live, and the harness resends instead of failing."""
    block, memory = 0x100, tmp_path / "mem"
    memory.write_bytes(bytes(0x400 + harness.CHARACTERS + harness.CHARACTER_SIZE))
    fd = os.open(memory, os.O_RDWR)
    seen = answer_ops(fd, block, [4, 4, 0])
    assert harness.mount(fd, block, 0)["mounted"] == 0
    assert seen == [(10, 0)] * 3
    os.close(fd)


def test_unlock_in_a_battle_is_refused_with_what_to_do_instead(tmp_path):
    """Bug: `unlock` in a battle gave the team weapons whose models the battle never loaded, and the next member
    switched in crashed the game at 0x6228BB (run 2026-11-26_2226-ftp-sw-plain). The runtime refuses it there."""
    block, memory = 0x100, tmp_path / "mem"
    memory.write_bytes(bytes(block + 48 + harness.TEST_INPUT))
    fd = os.open(memory, os.O_RDWR)
    answer_ops(fd, block, [5])
    with pytest.raises(harness.Refused, match="before the battle loads"):
        harness.test_command(fd, block, 5)
    os.close(fd)


def test_relative_teleport_offsets_x_and_z_from_where_the_player_stands(tmp_path):
    """Bug: the offset lands on the height (y) instead of z, or is sent as an absolute spot, so the player is set down
    far from where the agent asked."""
    block, actor = 0x100, 0x400
    memory = tmp_path / "mem"
    memory.write_bytes(bytes(harness.UNITS + 0x20))
    fd = os.open(memory, os.O_RDWR)
    os.pwrite(fd, struct.pack("<I", actor), harness.UNITS + 0x14)
    os.pwrite(fd, struct.pack("<3f", 1000.0, -50.0, 2000.0), actor + harness.ACTOR_AT)
    sent = []

    def game():
        while not (command := struct.unpack("<I", os.pread(fd, 4, block + 28))[0]):
            time.sleep(0.005)
        sent.append(struct.unpack("<3f", os.pread(fd, 12, block + 48)))
        os.pwrite(fd, struct.pack("<I", command), block + 32)

    threading.Thread(target=game, daemon=True).start()
    harness.teleport(fd, block, 300.0, -400.0, 1.5, relative=True)
    os.close(fd)
    assert sent == [(1300.0, 1600.0, 1.5)]


def test_movie_cursor_reaches_every_list_entry_from_every_cell():
    """Bugs: the cursor bounces between two cells on the last page (its second row has only column 0), or heads to the
    wrong page, so the route plays another movie or never arrives."""
    pages = harness.MOVIE_PAGES

    def press(page: int, cell: int, key: str) -> tuple[int, int]:  # the game's list input (0x556840)
        row, col, last = cell // 5, cell % 5, pages[page] - 1
        if key == "Right":
            if col < 4:
                return page, min(cell + 1, last)
            return (page + 1, min(row * 5, pages[page + 1] - 1 - (pages[page + 1] - 1) % 5)) if page < 2 else (page, cell)
        if key == "Left":
            if col > 0:
                return page, cell - 1
            return (page - 1, row * 5 + 4) if page > 0 else (page, cell)
        step = 5 if key == "Down" else 10
        cell = (cell + step) % 15
        while cell > last:
            cell = (cell + step) % 15
        return page, cell

    stuck = []
    for start in range(sum(pages)):
        for target in range(sum(pages)):
            page, cell = divmod(start, 15)
            for _ in range(2 * sum(pages)):
                if page * 15 + cell == target:
                    break
                page, cell = press(page, cell, harness.movie_key(page, cell, target))
            else:
                stuck.append((start, target))
    assert stuck == []


def test_a_recording_made_while_the_game_ran_slow_is_flagged_and_a_full_speed_one_is_not(tmp_path):
    """Bug: a recording taken while load held the game at 40 fps reads as good evidence (subtitle timing judged on a
    slowed cutscene), or a full-speed one is flagged so every warning gets ignored."""
    (tmp_path / "evidence").mkdir()
    frames, rows = 0, []
    for second in range(16):
        rows.append({"time": 1000.0 + second, "frames": frames})
        frames += 60 if second < 10 else 40
    (tmp_path / "evidence/fps.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    actions = [{"time": 1001.0, "request": {"action": "video", "name": "fast", "seconds": 5}, "response": {"ok": True}},
               {"time": 1010.0, "request": {"action": "video", "name": "slow", "seconds": 5}, "response": {"ok": True}}]
    (tmp_path / "evidence/actions.jsonl").write_text("".join(json.dumps(a) + "\n" for a in actions), encoding="utf-8")
    assert harness.recordings_slow(tmp_path, 60) == ["slow"]
    assert harness.fps_summary(tmp_path, 60) == {"target": 60, "median": 60.0, "lowest": 40.0, "slow_seconds": 5,
                                                 "loading_seconds": 0, "seconds": 15}


def test_a_game_nobody_commands_stops_after_its_idle_limit(tmp_path, monkeypatch):
    """Bug: a game an agent left up with --to keeps a slot until its 30-minute timeout, so the next launch waits or
    times out."""
    for folder in ("control", "evidence"):
        (tmp_path / folder).mkdir()
    (tmp_path / "launch.sh").write_text("exec sleep 60\n", encoding="utf-8")
    (tmp_path / "evidence/session.json").write_text(json.dumps({"idle_seconds": 0.3}), encoding="utf-8")
    monkeypatch.setenv("MUSOU_HARNESS_ROOT", str(tmp_path))
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "synthetic-test-only")
    began = time.monotonic()
    assert harness.serve(tmp_path) == 0
    assert time.monotonic() - began < 5
    assert harness.exit_record(tmp_path, 0, False)["reason"] == "idle"


def test_scripts_reads_the_stage_at_the_real_addresses(tmp_path):
    """Bug: a later module constant rebinds the stage address (once a route dict), so every live scripts call fails."""
    memory = tmp_path / "mem"
    with memory.open("wb") as out:
        for address, value in ((harness.STAGE_DATA, 1), (harness.STAGE, 42), (harness.SCRIPT_TABLE, 0x1000),
                               (harness.SCRIPT_TABLE + 4, 0), (harness.SCRIPT_EVENTS, 0x2000)):
            out.seek(address)
            out.write(value.to_bytes(4, "little"))
    with memory.open("rb") as handle:
        assert harness.stage_scripts(handle.fileno()) == {"stage": 42, "scripts": []}


def test_tap_keys_waits_the_settle_after_the_last_key_and_the_gap_only_between_keys(monkeypatch):
    """Bugs: the last key of a sequence still waits the gap (or a route's settle=0 is ignored), so every
    step of a route pays a second it already spends polling for the next screen; every call primes the
    display again and spends a second before its first key."""
    class Lib:
        def __getattr__(self, name):
            def call(*args):
                return 1
            return call

    sleeps = []
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "synthetic-test-only")
    monkeypatch.setattr(harness, "X_INPUT", None)
    monkeypatch.setattr(harness.ctypes, "CDLL", lambda name: Lib())
    monkeypatch.setattr(harness.time, "sleep", sleeps.append)
    monkeypatch.setattr(harness, "game_pumps", lambda: contextlib.nullcontext())
    harness.tap_keys(["Down", "Return"], 0.08, 0.3, 0)
    assert sleeps == [harness.PRIME_SETTLE, 0.08, 0.3, 0.08, 0]
    sleeps.clear()
    harness.tap_keys(["Return"], 0.08, 1.0)
    assert sleeps == [0.08, 1.0]


def test_tap_keys_holds_each_key_down_and_up_until_the_game_has_pumped_past_it(monkeypatch):
    """Bug: a key held a fixed 80 ms is pressed and released between two of the game's input polls when a frame takes
    longer, so the game never sees it held and a menu that moves on the key-repeat word does not move (run
    2026-11-13_1716-am-trim132a: the second Down of Left Left Down Down lost on the Dream select); or the next press
    of the same key comes before the game has seen the release, or the call returns before the game has seen the last
    key, so a cursor read after it is stale. A game that stops pumping still gets its key released."""
    clock = {"now": 0.0}
    events = []

    class Lib:
        def __getattr__(self, name):
            def call(*args):
                if name == "XTestFakeKeyEvent":
                    events.append((args[2], pumps()))
                return 1
            return call

    def pumps():
        return int(clock["now"] / 0.5)

    def sleep(seconds):
        clock["now"] += max(seconds, 0.001)

    monkeypatch.delenv("MUSOU_HARNESS_ROOT", raising=False)
    monkeypatch.setenv("GAMESCOPE_WAYLAND_DISPLAY", "synthetic-test-only")
    monkeypatch.setattr(harness, "X_INPUT", None)
    monkeypatch.setattr(harness.ctypes, "CDLL", lambda name: Lib())
    monkeypatch.setattr(harness.time, "sleep", sleep)
    monkeypatch.setattr(harness.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(harness, "game_pumps", lambda: contextlib.nullcontext(pumps))
    harness.tap_keys(["Down", "Down"], 0.08, 0.3, 0)
    assert [down for down, _ in events] == [1, 0, 1, 0]
    steps = [later - earlier for (_, earlier), (_, later) in pairwise(events)] + [pumps() - events[-1][1]]
    assert all(step >= 2 for step in steps), steps

    events.clear()
    monkeypatch.setattr(harness, "game_pumps", lambda: contextlib.nullcontext(lambda: 7))
    with pytest.raises(TimeoutError, match="no frame"):
        harness.tap_keys(["Return"], 0.08, 0.3, 0)
    assert [down for down, _ in events] == [1, 0]


def test_server_passes_settle_to_the_keys_and_refuses_one_out_of_range(tmp_path, monkeypatch):
    """Bug: the settle field is dropped (a route's keys settle 1 s again) or unchecked (a typo sleeps for an hour)."""
    sent = []
    monkeypatch.setattr(harness, "tap_keys", lambda names, hold, gap, settle: sent.append((names, gap, settle)))
    perform = lambda **request: harness.perform(tmp_path, request)
    perform(action="key", key="Return", hold=0.08, settle=0)
    perform(action="keys", keys=["Up", "Up"], hold=0.08, gap=0.5, settle=0)
    perform(action="key", key="Return", hold=0.08)
    assert sent == [(["Return"], 1.0, 0.0), (["Up", "Up"], 0.5, 0.0), (["Return"], 1.0, 1.0)]
    with pytest.raises(ValueError, match="settle"):
        perform(action="key", key="Return", hold=0.08, settle=3600)


def screen_after(polls, texture="X"):
    """A game that shows ``texture`` from its ``polls``-th screen request on."""
    count = iter(range(1, 1000))
    return lambda root, request, timeout=30: {"ok": True, "texts": [], "windows": [], "textures": (
        [{"texture": texture}] if request["action"] == "screen" and next(count) >= polls else [])}


def test_route_step_with_a_screen_to_wait_for_sends_no_settle_and_waits_for_the_screen(tmp_path, monkeypatch):
    """Bugs: a route key settles a second the poll for the next screen already covers; or the step returns
    before the destination is drawn and the next key goes to a screen still sliding in."""
    sleeps, requests = [], []
    game = screen_after(4)
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: requests.append(request) or game(root, request, timeout))
    monkeypatch.setattr(harness.time, "sleep", sleeps.append)
    elsewhere = {"texts": [], "textures": [{"texture": "Y"}]}
    shown = harness.drive_step(tmp_path, ["Return"], {"texture": "X"}, None, "a -> b", quick=True, before=elsewhere)
    assert shown["textures"] == [{"texture": "X"}]
    assert requests[0] == {"action": "key", "key": "Return", "hold": 0.08, "settle": 0}
    assert [r["action"] for r in requests] == ["key"] + ["screen"] * 4
    assert sleeps == [harness.ROUTE_POLL] * 3
    requests.clear()
    harness.drive_step(tmp_path, ["Down", "Down"], {"texture": "X"}, None, "a -> b", quick=True, before=elsewhere)
    assert requests[0]["settle"] == 0 and requests[0]["gap"] == harness.ROUTE_KEY_GAP


def test_route_step_whose_screen_was_showing_already_settles_because_the_poll_gates_nothing(tmp_path, monkeypatch):
    """Bug: a main-menu cursor move (same fingerprint before and after) passes its poll at once, and the next key
    follows 0.2 s later while the cursor still moves, so the menu drops it (Return after Down Down Down opened
    the wrong item)."""
    requests = []
    game = screen_after(1)
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: requests.append(request) or game(root, request, timeout))
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    showing = {"texts": [], "textures": [{"texture": "X"}]}
    harness.drive_step(tmp_path, ["Down"], {"texture": "X"}, None, "menu -> menu", quick=True, before=showing)
    harness.drive_step(tmp_path, ["Down"], {"texture": "X"}, None, "after a blind step", quick=True, before=None)
    assert [r["settle"] for r in requests if r["action"] == "key"] == [harness.ROUTE_GAP] * 2


def test_blind_route_step_and_the_tour_keep_their_settle(tmp_path, monkeypatch):
    """Bug: a step with no screen to wait for loses its settle and the next key hits a menu mid-transition, or falls
    back to the interactive 1 s settle instead of ROUTE_KEY_GAP; or the tour (not a route) changes timing."""
    sleeps, requests = [], []
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: requests.append(request) or {"ok": True})
    monkeypatch.setattr(harness.time, "sleep", sleeps.append)
    harness.drive_step(tmp_path, ["Left"], None, None, "blind", quick=True)
    assert requests[0]["settle"] == harness.ROUTE_KEY_GAP and sleeps == [0]
    harness.drive_step(tmp_path, ["Left"], None, None, "blind tour step")
    assert sleeps[-1] == harness.TOUR_SETTLE
    requests.clear()
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: requests.append(request) or screen_after(1)(root, request))
    harness.drive_step(tmp_path, ["Return"], {"texture": "X"}, None, "tour step")
    assert "settle" not in requests[0]


def test_check_driver_goes_back_to_the_scenario_select_for_another_stage(tmp_path, monkeypatch):
    """Bug: the driver routes straight to the screen and plays the previous stage."""
    (tmp_path / "evidence").mkdir()
    harness.write_json(tmp_path / "evidence/route.json", {"at": "pause", "journal": 0})
    legs = []
    monkeypatch.setattr(harness, "route", lambda root, name, stage, movie=None: legs.append((name, stage)) or 0)
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    driver = harness.CheckDriver(tmp_path)
    driver.loaded = 40
    driver.route("briefing", battle=45)
    assert legs == [("dream-select", 45), ("briefing", 45)] and driver.loaded == 45


def test_check_only_runs_the_named_screens_and_refuses_a_misspelt_one(tmp_path, monkeypatch):
    """Bugs: --only runs everything, or ignores a misspelt name and checks nothing yet exits 0; the order
    used is not recorded."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    (tmp_path / "evidence").mkdir()
    spec = tmp_path / "spec.toml"
    spec.write_text("".join(f'[[screen]]\nname = "{n}"\nroute = "menu"\n[[screen.assert]]\nkind = "no_cjk"\n'
                            for n in ("a", "b", "c")), encoding="utf-8")
    visited = []
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(harness, "route", lambda root, name, stage, movie=None: visited.append(name) or 0)
    monkeypatch.setattr(harness, "ask", lambda root, request: {"texts": [{"text": "x", "x": 0, "y": 0, "width": 1, "caller": "0x1"}],
                                                               "textures": [], "windows": []})
    assert harness.check(tmp_path, spec, ["c", "a"]) == 0
    report = json.loads((tmp_path / "evidence/check-report.json").read_text(encoding="utf-8"))
    assert report["order"] == ["a", "c"] and [r["screen"] for r in report["rows"]] == ["a", "c"]
    with pytest.raises(ValueError, match="no screen zz"):
        harness.check(tmp_path, spec, ["a", "zz"])


def test_check_learn_saves_each_screens_stock_relations_under_its_name_and_keeps_the_others(tmp_path, monkeypatch):
    """Bugs: a learn run on some screens drops the relations of screens it did not visit, or files one screen's
    relations under another's name, so every later check of that screen compares against the wrong layout."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "tools"))
    (tmp_path / "evidence").mkdir()
    spec = tmp_path / "spec.toml"
    spec.write_text("".join(f'[[screen]]\nname = "{n}"\nroute = "menu"\n[[screen.assert]]\nkind = "no_cjk"\n'
                            for n in ("a", "b")), encoding="utf-8")
    shown = iter([{"x": 0, "y": 0, "width": 1, "height": 1}, {"x": 500, "y": 0, "width": 9, "height": 9}])
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(harness, "route", lambda root, name, stage, movie=None: 0)
    monkeypatch.setattr(harness, "ask", lambda root, request: {
        "texts": [{"text": "x", "x": 0, "y": 0, "width": 1, "caller": "0x1"}], "textures": [], "windows": [],
        "boxes": [{**next(shown), "caller": "0x2", "count": 1}]})
    structure = tmp_path / "structure.json"
    structure.write_text(json.dumps({"z": [{"rule": "on_screen", "el": "box@0x9#0"}]}), encoding="utf-8")
    harness.check(tmp_path, spec, learn=structure)
    learned = json.loads(structure.read_text(encoding="utf-8"))
    place = {name: [r["rect"] for r in rels if r["rule"] == "place" and r["el"] == "box@0x2#0"]
             for name, rels in learned.items()}
    assert place == {"a": [[0, 0, 1, 1]], "b": [[500, 0, 509, 9]], "z": []}


def test_route_waits_for_the_main_menu_items_before_the_next_input(tmp_path, monkeypatch):
    """Bug: the menu's wheel art is its fingerprint and shows at once, so a route that goes on to Down Down Down
    sends them while the items still slide in and the game loses or misapplies them; or a menu-to-menu cursor hop
    pays MENU_SETTLE a second time after ROUTE_GAP."""
    events = []
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: events.append(request["action"]) or
                        {"ok": True, "texts": [], "windows": [], "textures": [{"texture": "4085.6"}, {"texture": "4085.0"}]})
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: events.append(("sleep", seconds)))
    (tmp_path / "evidence").mkdir()
    harness.write_json(tmp_path / "evidence/route.json", {"at": "title", "journal": 0})
    assert harness.route(tmp_path, "menu@vs") == 0
    assert events.index("key") < events.index(("sleep", harness.MENU_SETTLE)) < events.index("keys")
    assert events.count(("sleep", harness.MENU_SETTLE)) == 1


def test_route_step_with_a_gap_waits_after_its_screen_shows_not_after_its_keys(tmp_path, monkeypatch):
    """Bug: the wait for a slow screen (the battle shows its fingerprint at its first frame, then ignores input
    for seconds) runs inside the key press, ends before the screen exists, and the next Escape is lost."""
    events = []
    game = screen_after(3)
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: events.append(request["action"]) or game(root, request, timeout))
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: events.append(("sleep", seconds)))
    elsewhere = {"texts": [], "textures": []}
    harness.drive_step(tmp_path, ["Return"], {"texture": "X", "gap": 3.0}, None, "a -> b", quick=True, before=elsewhere)
    assert events[-1] == ("sleep", 3.0) and events.count("screen") == 3


def test_route_waits_a_second_after_the_screen_that_ends_an_edge_shows(tmp_path, monkeypatch):
    """Bug: a submenu's fingerprint shows while it slides in, and the next edge's first key (Down, Return) is lost
    (story camp -> weapons never opened)."""
    events = []
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: events.append(request["action"]) or
                        {"ok": True, "texts": [], "windows": [], "textures": [{"texture": "4085.6"}, {"texture": "4079.171"}]})
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: events.append(("sleep", seconds)))
    (tmp_path / "evidence").mkdir()
    harness.write_json(tmp_path / "evidence/route.json", {"at": "menu@option", "journal": 0})
    assert harness.route(tmp_path, "options") == 0
    assert events[-1] == ("sleep", routes.ARRIVE_GAP)


def test_resent_key_is_not_sent_to_a_screen_that_came_up_since_the_last_poll(tmp_path, monkeypatch):
    """Bug: the Escape that skips a movie is resent on schedule even when the narration came up in the
    last 0.1 s, and the Escape then ends the narration."""
    clock, requests = [0.0], []
    monkeypatch.setattr(harness.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))

    def send(root, request, timeout):
        requests.append(request["action"])
        if request["action"] != "screen":
            return {"ok": True}
        up = clock[0] >= 0.55
        return {"ok": True, "texts": [{"caller": "0x561111", "x": 0}] if up else [], "textures": []}

    monkeypatch.setattr(harness, "send", send)
    harness.drive_step(tmp_path, ["Escape"], {"caller": "0x561111", "every": 0.5}, None, "movie -> narration", quick=True)
    assert requests.count("key") == 1


def test_route_leaves_a_gallery_movie_between_two_captions_and_keeps_its_place_across_unlock(tmp_path, monkeypatch):
    """Bugs: a caption is on screen only for seconds, so the next route's start check finds the movie gone and refuses
    to leave it; or `unlock` (not a move) makes the route forget where the game is."""
    (tmp_path / "evidence").mkdir()
    harness.write_json(tmp_path / "evidence/route.json", {"at": "gallery-movie-play", "journal": 0})
    sent = []
    monkeypatch.setattr(harness, "send", lambda root, request, timeout: sent.append(request["action"]) or
                        {"ok": True, "texts": [{"caller": "0x556821", "x": 0}], "textures": [], "windows": []})
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    assert harness.route(tmp_path, "gallery-movies") == 0 and "key" in sent
    journal = tmp_path / "evidence/actions.jsonl"
    journal.write_text(json.dumps({"request": {"action": "unlock"}, "response": {"ok": True}}) + "\n", encoding="utf-8")
    assert harness.route_position(tmp_path) == "gallery-movies"


def test_staged_run_sees_the_template_prefix_through_an_overlay_on_its_own_folder(tmp_path, monkeypatch):
    """Bug: the overlay is missing, or mounted before the run's own bind hides it, so Wine finds an empty
    prefix (or writes into the shared template) and the run plays a different Wine setup than the template's."""
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    root = tmp_path / "work/runtime-tests/overlay"
    _staged(root / "game")
    (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
    template = tmp_path / "work/runtime-tests/_template"

    overlays = {"prefix": str(template / "prefix")}
    (root / "fixtures.json").write_text(json.dumps({**json.loads((root / "fixtures.json").read_text(encoding="utf-8")), "overlays": overlays}), encoding="utf-8")
    calls = []
    monkeypatch.setattr(harness.subprocess, "Popen", lambda command, **kwargs: calls.append(command) or
                        SimpleNamespace(wait=lambda: 0, poll=lambda: 0, returncode=0))
    monkeypatch.setattr(harness, "start_audio", lambda root: None)
    harness.main(["run", "--root", str(root), "--game", str(root / "game"), "--target", harness.TARGET])
    command = next(c for c in calls if "bwrap" in c)
    after = command.index("--bind") + 3
    for part, lower in overlays.items():
        at = command.index(lower) - 1
        assert at > after and command[at:at + 6] == ["--overlay-src", lower, "--overlay", str(root / part),
                                                      str(root / "overlay-work" / part), str(root / part)]


def test_check_report_names_the_shortcuts_behind_each_capture(tmp_path, monkeypatch):
    """Bugs: a results screen reached by `win` (seconds of battle, no KOs), or any screen after `unlock`, is reported
    as plain play, so its capture passes for a typical one; or a later screen keeps a one-off shortcut's label."""
    (tmp_path / "evidence").mkdir()
    monkeypatch.setattr(harness, "route", lambda root, name, stage, movie=None: 0)
    monkeypatch.setattr(harness, "ask", lambda root, request: {"ok": True})
    driver = harness.CheckDriver(tmp_path)

    def visit(at, name):
        harness.write_json(tmp_path / "evidence/route.json", {"at": at, "journal": 0})
        driver.route(name)
        driver.capture()

    visit("pause", "save-prompt")
    visit("customize-fusion-officers", "customize-fusion-weapons")
    visit("menu@story", "options")
    assert driver.shortcuts == {"save-prompt": ["win"], "customize-fusion-weapons": ["unlock"], "options": ["unlock"]}


def test_two_runs_hold_the_two_game_slots_and_a_third_waits_across_worktrees(monkeypatch, linked_worktree):
    """Bugs: two runs lock the same slot file (one waits for nothing, or both slots go to one run), a third run
    starts while two games are up, or a linked worktree locks slots of its own and starts a third game."""
    main, worktree = linked_worktree
    (main / "work").mkdir()
    monkeypatch.setattr(checkout, "REPO", main)
    first, _ = harness.take_slot(poll=0.01)
    monkeypatch.setattr(checkout, "REPO", worktree)
    second, _ = harness.take_slot(poll=0.01)
    third, got = threading.Event(), []
    thread = threading.Thread(target=lambda: got.append(harness.take_slot(poll=0.01)[0]) or third.set(), daemon=True)
    thread.start()
    assert not third.wait(0.3)
    os.close(first)
    assert third.wait(2)
    for fd in (second, *got):
        os.close(fd)


def test_two_games_at_once_each_run_their_own_writable_steam_runtime(tmp_path, monkeypatch):
    """The two slots now isolate writes through private Wine prefixes, without any Steam runtime."""
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    calls = []
    monkeypatch.setattr(harness.subprocess, "Popen", lambda command, **kwargs: calls.append(command) or
                        SimpleNamespace(wait=lambda: 0, poll=lambda: 0, returncode=0))
    monkeypatch.setattr(harness, "start_audio", lambda root: None)
    held = None
    for name in ("first", "second"):
        root = tmp_path / "work/runtime-tests" / name
        _staged(root / "game")
        (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
        harness.main(["run", "--root", str(root), "--game", str(root / "game"),
                      "--target", harness.TARGET])
        held = held or harness.take_slot("first")[0]
    os.close(held)
    launched = [c for c in calls if "bwrap" in c]
    assert [c[c.index("WINEPREFIX") + 1] for c in launched] == [
        str(tmp_path / "work/runtime-tests" / name / "prefix") for name in ("first", "second")]


def test_a_game_launch_waits_while_a_measuring_run_has_the_machine(tmp_path, monkeypatch):
    """Bug: a launch takes only a game slot, so a game check starts beside a benchmark holding the machine lock and
    skews its numbers."""
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    monkeypatch.delenv(harness.machine_lock.HELD, raising=False)
    launched = threading.Event()
    monkeypatch.setattr(harness, "launch_in_slot", lambda *arguments: launched.set() or 0)
    root = tmp_path / "work/runtime-tests/run"
    _staged(root / "game")
    (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
    bench = harness.machine_lock.hold("measure", "bench", 0.01)
    threading.Thread(target=harness.main, args=(["run", "--root", str(root), "--game", str(root / "game"),
                                                 "--target", harness.TARGET],), daemon=True).start()
    assert not launched.wait(0.5)
    os.close(bench)
    assert launched.wait(5)


def test_a_queued_game_waiting_for_a_slot_does_not_starve_a_measuring_run(tmp_path, monkeypatch):
    """Bug: run() took machine_lock.hold('game') before take_slot(), so a third game waiting for a busy slot already
    held LOCK_SH on .machine.lock and starved a waiting measuring run."""
    monkeypatch.setattr(checkout, "REPO", tmp_path)
    monkeypatch.delenv(harness.machine_lock.HELD, raising=False)
    monkeypatch.setattr(harness, "launch_in_slot", lambda *arguments: 0)
    (tmp_path / "work").mkdir()
    slots = [harness.take_slot(f"busy-{i}", poll=0.01)[0] for i in range(2)]
    root = tmp_path / "work/runtime-tests/queued"
    _staged(root / "game")
    (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
    done = threading.Event()
    threading.Thread(target=lambda: harness.main(["run", "--root", str(root), "--game", str(root / "game"),
                                                  "--target", harness.TARGET]) or done.set(), daemon=True).start()
    time.sleep(0.25)
    got_measure = []
    bench = threading.Thread(target=lambda: got_measure.append(harness.machine_lock.hold("measure", "bench", 0.01)),
                             daemon=True)
    bench.start()
    bench.join(2)
    try:
        assert got_measure, "third game waiting for a slot blocked the measuring run"
    finally:
        for fd in got_measure:
            os.close(fd)
        for fd in slots:
            os.close(fd)
    assert done.wait(5)
    log_text = (tmp_path / "work/machine-lock.log").read_text(encoding="utf-8")
    assert "\tgame\tgame queued\t" in log_text


def test_measure_command_upgrades_and_releases_exclusive_lock(tmp_path, monkeypatch):
    """Bug: a timed game probe must hold LOCK_EX across the entire 45 s boot and route because a running game holds
    LOCK_SH and cannot upgrade in place; releasing back to shared must let queued runs in immediately."""
    import subprocess

    monkeypatch.setattr(checkout, "REPO", tmp_path)
    monkeypatch.delenv(harness.machine_lock.HELD, raising=False)
    root = tmp_path / "work/runtime-tests/two-phase"
    _staged(root / "game")
    (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
    ready, release = threading.Event(), threading.Event()

    def fake_launch(run_root, *rest):
        (run_root / "control").mkdir(exist_ok=True)
        (run_root / "evidence").mkdir(exist_ok=True)
        ready.set()
        while not release.is_set():
            req = run_root / "control/measure.json"
            if req.exists():
                taken = json.loads(req.read_text(encoding="utf-8"))
                req.unlink(missing_ok=True)
                exclusive = harness._MEASURE_SWITCH.fn(bool(taken["on"]), str(taken.get("what") or ""))
                harness.write_json(run_root / "control/measure-done.json",
                                   {"id": taken["id"], "exclusive": exclusive})
            time.sleep(0.01)
        return 0

    monkeypatch.setattr(harness, "launch_in_slot", fake_launch)
    done = threading.Event()
    threading.Thread(target=lambda: harness.main(["run", "--root", str(root), "--game", str(root / "game"),
                                                  "--target", harness.TARGET]) or done.set(), daemon=True).start()
    assert ready.wait(5)
    lock_dir = str(Path(harness.machine_lock.__file__).parent)
    work_dir = str(tmp_path / "work")
    clean_env = {k: v for k, v in os.environ.items() if k != harness.machine_lock.HELD}
    shared_ready = tmp_path / "shared-ready"
    shared_go = tmp_path / "shared-go"
    shared_proc = subprocess.Popen(
        [sys.executable, "-c",
         f"import os, sys, time; from pathlib import Path; sys.path.insert(0, {lock_dir!r}); import machine_lock; "
         f"machine_lock.work = lambda: Path({work_dir!r}); fd = machine_lock.hold('build', 'beside-boot', 0.01); "
         f"Path({str(shared_ready)!r}).write_text('ok', encoding='utf-8')\n"
         f"while not Path({str(shared_go)!r}).exists(): time.sleep(0.01)\n"
         "os.close(fd)"],
        env=clean_env,
    )
    after_ready = tmp_path / "after-ready"
    other_proc = None
    try:
        deadline = time.monotonic() + 5
        while not shared_ready.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert shared_ready.exists()
        upgrading = []
        t = threading.Thread(target=lambda: upgrading.append(harness.request_measure(root, True, "timed-window", 5)),
                             daemon=True)
        t.start()
        time.sleep(0.2)
        assert not upgrading
        shared_go.write_text("go", encoding="utf-8")
        assert shared_proc.wait(5) == 0
        t.join(5)
        assert upgrading == [{"ok": True, "exclusive": True}]

        other_proc = subprocess.Popen(
            [sys.executable, "-c",
             f"import os, sys; from pathlib import Path; sys.path.insert(0, {lock_dir!r}); import machine_lock; "
             f"machine_lock.work = lambda: Path({work_dir!r}); fd = machine_lock.hold('build', 'after', 0.01); "
             f"Path({str(after_ready)!r}).write_text('ok', encoding='utf-8'); os.close(fd)"],
            env=clean_env,
        )
        time.sleep(0.2)
        assert not after_ready.exists()
        assert harness.request_measure(root, False, timeout=5) == {"ok": True, "exclusive": False}
        assert other_proc.wait(5) == 0
        assert after_ready.exists()
    finally:
        shared_go.write_text("go", encoding="utf-8")
        shared_proc.kill()
        shared_proc.wait()
        if other_proc is not None:
            other_proc.kill()
            other_proc.wait()
        release.set()
    assert done.wait(5)
    log_text = (tmp_path / "work/machine-lock.log").read_text(encoding="utf-8")
    assert "\tmeasure\ttimed-window\t" in log_text


def test_measure_wait_cancels_cleanly_on_timeout_and_leaves_no_stale_ticket(tmp_path, monkeypatch):
    """Bug: a supervisor blocked waiting to upgrade to measure never wakes on timeout or game stop, leaving its
    .machine.line ticket blocking every later run."""
    import subprocess

    monkeypatch.setattr(checkout, "REPO", tmp_path)
    monkeypatch.delenv(harness.machine_lock.HELD, raising=False)
    root = tmp_path / "work/runtime-tests/cancel-measure"
    _staged(root / "game")
    (root / "launch.sh").write_text("exit 0\n", encoding="utf-8")
    ready, release = threading.Event(), threading.Event()

    def fake_launch(run_root, *rest):
        (run_root / "control").mkdir(exist_ok=True)
        (run_root / "evidence").mkdir(exist_ok=True)
        ready.set()
        while not release.is_set():
            req = run_root / "control/measure.json"
            if req.exists():
                taken = json.loads(req.read_text(encoding="utf-8"))
                req.unlink(missing_ok=True)
                deadline = time.monotonic() + float(taken.get("timeout", 5))
                done = {"id": taken["id"]}
                try:
                    done["exclusive"] = harness._MEASURE_SWITCH.fn(
                        bool(taken["on"]), str(taken.get("what") or ""), lambda: time.monotonic() >= deadline)
                except (OSError, ValueError, RuntimeError) as exc:
                    done["error"] = str(exc)
                harness.write_json(run_root / "control/measure-done.json", done)
            time.sleep(0.01)
        return 0

    monkeypatch.setattr(harness, "launch_in_slot", fake_launch)
    done = threading.Event()
    threading.Thread(target=lambda: harness.main(["run", "--root", str(root), "--game", str(root / "game"),
                                                  "--target", harness.TARGET]) or done.set(), daemon=True).start()
    assert ready.wait(5)
    lock_dir = str(Path(harness.machine_lock.__file__).parent)
    work_dir = str(tmp_path / "work")
    clean_env = {k: v for k, v in os.environ.items() if k != harness.machine_lock.HELD}
    blocker_ready = tmp_path / "blocker-ready"
    blocker_go = tmp_path / "blocker-go"
    blocker = subprocess.Popen(
        [sys.executable, "-c",
         f"import os, sys, time; from pathlib import Path; sys.path.insert(0, {lock_dir!r}); import machine_lock; "
         f"machine_lock.work = lambda: Path({work_dir!r}); fd = machine_lock.hold('build', 'blocker', 0.01); "
         f"Path({str(blocker_ready)!r}).write_text('ok', encoding='utf-8')\n"
         f"while not Path({str(blocker_go)!r}).exists(): time.sleep(0.01)\n"
         "os.close(fd)"],
        env=clean_env,
    )
    try:
        deadline = time.monotonic() + 5
        while not blocker_ready.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert blocker_ready.exists()
        with pytest.raises((RuntimeError, TimeoutError)):
            harness.request_measure(root, True, "timed-out", timeout=0.4)
        time.sleep(0.1)
        assert list((tmp_path / "work" / harness.machine_lock.LINE).iterdir()) == []
    finally:
        blocker_go.write_text("go", encoding="utf-8")
        blocker.kill()
        blocker.wait()
        release.set()
    assert done.wait(5)


def test_a_resend_loop_sends_nothing_when_its_screen_is_up_already(monkeypatch):
    """Bug: after `win` on a stage with no victory event the results are up at once, and the Escape meant to skip the
    event lands on the results screen."""
    sent = []
    results = {"textures": [{"texture": "4079.52", "caller": "0x1"}], "texts": []}
    monkeypatch.setattr(harness, "ask", lambda root, request, *a: sent.append(request) or results)
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    until = {**routes.SCREENS["results"], "every": 3}
    assert harness.drive_step(Path("."), ["Escape"], until, None, "skip", quick=True, before=results) is results
    assert sent == []


def test_a_pad_run_routes_with_pad_buttons(tmp_path, monkeypatch):
    """Bugs: a `--route-input pad` run still presses the keyboard, so every capture shows the keyboard prompts; or
    Return becomes B (back) and the route leaves the screen it meant to enter; or a key with no button is dropped."""
    (tmp_path / "evidence").mkdir()
    harness.write_json(tmp_path / "evidence/session.json", {"route_input": "pad"})
    sent = []
    monkeypatch.setattr(harness, "ask", lambda root, request, *a: sent.append(request) or {"textures": [], "texts": []})
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    harness.drive_step(tmp_path, ["Down", "Return", "Escape"], None, None, "pad", quick=True)
    assert [(r["action"], r["names"]) for r in sent] == [("pad", ["DOWN", "A", "B"])]
    with pytest.raises(ValueError, match="F1"):
        harness.drive_step(tmp_path, ["F1"], None, None, "pad", quick=True)


def test_video_pins_the_screen_stream_to_bgrx(tmp_path, monkeypatch):
    """Bug: left to negotiate, NVENC takes Gamescope's NV12, whose per-frame conversion halves the game to 30 fps."""
    (tmp_path / "evidence").mkdir()
    calls = []
    monkeypatch.setattr(harness.subprocess, "Popen", lambda command, **kwargs: calls.append(command))
    monkeypatch.setattr(harness, "watch_recording", lambda *args: None)

    def no_game():
        raise ValueError("no game")
    monkeypatch.setattr(harness, "game_pid", no_game)
    (tmp_path / "evidence/session.json").write_text(json.dumps({"output_size": [1920, 1080], "target_fps": 60}), encoding="utf-8")
    monkeypatch.setattr(harness.video_encoder, "encoder", lambda *args: ("x264enc", "!", "h264parse"))
    harness.perform(tmp_path, {"action": "video", "name": "clip", "seconds": 5})
    command = calls[0]
    link = command.index("!", command.index("pipewiresrc"))
    assert command[link + 1] == "video/x-raw,format=BGRx"
    assert "use-bufferpool=false" in command[command.index("pipewiresrc"):link]


def hid_inputs(descriptor: bytes) -> dict[int, list[tuple[int, int, list[int]]]]:
    """Per report id, each Input main item of a HID report descriptor: (bits per field, fields, the usages queued
    for it). A minimal walk of short items, independent of the harness's report builder."""
    reports, size, count, report, usages, at = {}, 0, 0, 0, [], 0
    while at < len(descriptor):
        prefix = descriptor[at]
        length = (0, 1, 2, 4)[prefix & 3]
        value = int.from_bytes(descriptor[at + 1:at + 1 + length], "little")
        tag = prefix & 0xFC
        if tag == 0x74:
            size = value
        elif tag == 0x94:
            count = value
        elif tag == 0x84:
            report = value
        elif tag == 0x08:
            usages.append(value)
        elif tag == 0x80:
            reports.setdefault(report, []).append((size, count, usages))
        if tag in (0x80, 0x90, 0xB0, 0xA0):
            usages = []
        at += 1 + length
    return reports


def test_virtual_playstation_pads_declare_the_report_they_send_and_the_axes_windows_shows():
    """Bugs: a miscounted descriptor field makes the declared input report differ from the 64 bytes the virtual pad
    sends, so the kernel drops every report and the pad never moves; or the axes are declared in another order than
    the real pad's (X Y Z Rz for the sticks), so the game reads a trigger as a stick."""
    got = {}
    for model, spec in harness.HID_PADS.items():
        inputs = hid_inputs(spec["descriptor"])[1]
        axes = [u for _, _, usages in inputs for u in usages if 0x30 <= u <= 0x35]
        got[model] = (1 + sum(size * count for size, count, _ in inputs) // 8, axes[:4])
    assert got == {model: (64, [0x30, 0x31, 0x32, 0x35]) for model in harness.HID_PADS}


def test_switch_and_8bitdo_are_different_xinput_identities():
    """Bug: the two identities share a vendor and product, so a dongle that comes back as the other device is still
    the same DirectInput device and the game never sees it leave."""
    assert harness.XINPUT_PADS["switch"][:2] != harness.XINPUT_PADS["8bitdo"][:2]


def test_a_closed_playstation_pad_leaves_the_next_file_unread():
    """Bug: the pad's thread outlives close(), wakes on the kernel's last event and reads from the reused descriptor
    number, so the next command run loses its output."""
    kernel, pad = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    link = harness.UhidLink(pad.detach(), {5: b"calibration"})
    kernel.send(struct.pack("<IIB", 9, 1, 5).ljust(harness.UHID_EVENT, b"\0"))
    assert b"\x05calibration" in kernel.recv(harness.UHID_EVENT)
    time.sleep(0.2)
    link.close()
    reader, writer = os.pipe()
    with kernel, open(reader, "rb") as output:
        with contextlib.suppress(BrokenPipeError):
            kernel.send(struct.pack("<I", 3).ljust(harness.UHID_EVENT, b"\0"))
        time.sleep(0.2)
        os.write(writer, b"output of the next command")
        time.sleep(0.2)
        os.close(writer)
        assert output.read() == b"output of the next command"


def test_spare_is_a_second_xinput_identity_and_not_a_playstation_pad():
    """Bugs: --spare without --pad launches a pad the game was not given, or a PlayStation spare is treated as an
    XInput identity swap and never appears as its own HID device."""
    assert harness.pad_plan(SimpleNamespace(pad="switch", spare="8bitdo")) == ["switch", "8bitdo"]
    assert harness.pad_plan(SimpleNamespace(pad="x360", spare=None)) == ["x360"]
    assert harness.pad_plan(SimpleNamespace(pad=None, spare=None)) == []
    with pytest.raises(ValueError, match="needs --pad"):
        harness.pad_plan(SimpleNamespace(pad=None, spare="8bitdo"))
    with pytest.raises(ValueError, match="XInput"):
        harness.pad_plan(SimpleNamespace(pad="ds4", spare="8bitdo"))


def test_reenumerate_unlinks_one_identity_and_links_the_other(tmp_path):
    """Bugs: a pad that comes back as another vendor and product stays the old device, so the game keeps reading the
    one that left; or both identities are linked and the game sees two pads at once."""
    (tmp_path / "evidence").mkdir()
    (tmp_path / "control").mkdir()
    first, second = tmp_path / "event-a", tmp_path / "event-b"
    hide_a, hide_b = tmp_path / "hide-a", tmp_path / "hide-b"
    hide_a.write_bytes(b"a")
    hide_b.write_bytes(b"b")
    harness.write_json(tmp_path / "evidence/session.json", {
        "pad": str(first), "pad_hidden": str(hide_a), "pad_active": 0,
        "pads": [
            {"model": "switch", "node": str(first), "hidden": str(hide_a)},
            {"model": "8bitdo", "node": str(second), "hidden": str(hide_b)},
        ],
    })
    first.symlink_to(hide_a)
    got = harness.reenumerate_pad(tmp_path)
    assert got == {"pad": "8bitdo", "index": 1}
    assert not first.exists()
    assert second.is_symlink() and second.readlink() == hide_b
    session = json.loads((tmp_path / "evidence/session.json").read_text(encoding="utf-8"))
    assert session["pad"] == str(second) and session["pad_active"] == 1
    assert json.loads((tmp_path / "control/pad-active.json").read_text(encoding="utf-8")) == {"index": 1}
    harness.plug_pad(tmp_path, False)
    assert not second.exists()
    harness.plug_pad(tmp_path, True)
    assert second.is_symlink() and second.readlink() == hide_b
    back = harness.reenumerate_pad(tmp_path)
    assert back == {"pad": "switch", "index": 0}
    assert first.is_symlink() and not second.exists()
    one = tmp_path / "one"
    (one / "evidence").mkdir(parents=True)
    harness.write_json(one / "evidence/session.json", {"pads": [{"model": "switch", "node": str(first), "hidden": str(hide_a)}]})
    with pytest.raises(ValueError, match="second pad"):
        harness.reenumerate_pad(one)


def test_xrun_count_is_the_err_column_of_pw_tops_last_iteration() -> None:
    """Bugs: reading the first iteration (pw-top's first is taken before any cycle ran), or another column."""
    text = """S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME 
R   54    256  48000  50.8us   9.4us  0.01  0.00    0    F32LE 2 48000 musou_harness
R   57    480  48000  24.3us  18.6us  0.00  0.00   14    F32LE 2 48000  + game window title
S   ID  QUANT   RATE    WAIT    BUSY   W/Q   B/Q  ERR FORMAT           NAME 
S   30      0      0    ---     ---   ---   ---     2                  Dummy-Driver
R   54    256  48000  38.3us   5.6us  0.01  0.00    1    F32LE 2 48000 musou_harness
R   57    480  48000  24.5us   6.8us  0.00  0.00 2721    F32LE 2 48000  + game window title
R   66   6521  48000  25.0us  18.6us  0.00  0.00   30    F32LE 2 48000  + parecord
"""
    assert harness.pw_top_errors(text) == 2 + 1 + 2721 + 30


def test_shared_shader_cache_uses_template_dir_only_when_present(tmp_path, monkeypatch) -> None:
    """Bug: every game run writes a fresh 3.4 MiB NVIDIA shader cache into its own home/, or a test without a template
    tries to bind-mount a missing shader-cache directory."""
    monkeypatch.setattr(harness, "work", lambda: tmp_path)
    assert harness._shared_shader_cache() is None
    (tmp_path / "runtime-tests/_template").mkdir(parents=True)
    assert harness._shared_shader_cache() == tmp_path / "runtime-tests/_template/shader-cache"


def test_saved_observation_rejudges_the_same_frame_without_routing_or_overwriting(tmp_path, monkeypatch):
    _staged(tmp_path / "game")
    (tmp_path / "evidence").mkdir()
    spec = tmp_path / "spec.toml"
    rule = '[[screen]]\nname="label"\nroute="menu"\n[[screen.assert]]\nkind="line_count"\nmax=2\n'
    spec.write_text(rule, encoding="utf-8")
    monkeypatch.setattr(harness, "route", lambda *a, **k: 0)
    monkeypatch.setattr(harness.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(harness, "ask", lambda *a: {"texts": [
        {"text": "a\nb", "x": 10, "y": 10, "width": 40, "caller": "0x1"}], "textures": [], "windows": []})
    assert harness.check(tmp_path, spec) == 0
    original = (tmp_path / "evidence/check-report.json").read_bytes()
    monkeypatch.setattr(harness, "ask", lambda *a: pytest.fail("replay contacted the game"))
    spec.write_text(rule.replace("max=2", "max=1"), encoding="utf-8")
    assert harness.recheck(tmp_path, spec) == 1
    assert original == (tmp_path / "evidence/check-report.json").read_bytes()
    spec.write_text(rule.replace('route="menu"', 'route="title"'), encoding="utf-8")
    with pytest.raises(ValueError):
        harness.recheck(tmp_path, spec)


def test_a_changed_capture_cannot_satisfy_a_saved_assertion(tmp_path, monkeypatch):
    from PIL import Image

    _staged(tmp_path / "game")
    (tmp_path / "evidence").mkdir()
    spec = tmp_path / "spec.toml"
    spec.write_text('[[screen]]\nname="label"\nroute="menu"\n[[screen.assert]]\nkind="route_capture"\n', encoding="utf-8")

    def answer(root, request):
        if request["action"] == "capture":
            Image.new("RGB", (80, 45)).save(root / "evidence" / (request["name"] + ".png"))
        return {"texts": [], "textures": []}

    monkeypatch.setattr(harness, "route", lambda *a, **k: 0)
    monkeypatch.setattr(harness, "ask", answer)
    assert harness.check(tmp_path, spec) == 0
    with pytest.raises(ValueError, match="live check"):
        harness.recheck(tmp_path, spec)
    next((tmp_path / "evidence").glob("*.png")).write_bytes(b"replaced")
    with pytest.raises(ValueError, match="capture changed"):
        harness.recheck(tmp_path, spec)


def test_a_label_already_visible_cannot_prove_a_reload(tmp_path, monkeypatch):
    def answer(root, request):
        assert request["action"] == "screen"
        return {"texts": [{"text": "synthetic"}]}

    monkeypatch.setattr(harness, "ask", answer)
    monkeypatch.setattr(routes, "shows", lambda *args: True)
    with pytest.raises(ValueError, match="absent"):
        harness.preview(tmp_path, tmp_path / "unused", "free-select", "synthetic")


def test_a_monitor_gap_is_flagged_even_when_the_game_stream_reports_no_xruns(tmp_path):
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    rows = [dict(name=name, first=0, last=0) for name in ("steady", "lost")]
    (evidence / "xruns.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    for name, error in (("steady", 374), ("lost", 5333148)):
        (evidence / f"{name}.timing.json").write_text(json.dumps({"monitor": {"max_error_ns": error}}), encoding="utf-8")
    (evidence / "gap.timing.json").write_text(json.dumps({"presents_missing": 1}), encoding="utf-8")
    assert harness.recordings_dropped(tmp_path) == ["gap", "lost"]


def test_tick_recording_cannot_fall_back_to_the_compositor(tmp_path, monkeypatch):
    for folder in ("evidence", "game", "tmp"):
        (tmp_path / folder).mkdir()
    session = {"target_fps": 240, "output_size": [1280, 720], "render_size": [1280, 720]}
    (tmp_path / "evidence/session.json").write_text(json.dumps(session), encoding="utf-8")
    monkeypatch.setattr(harness.video_encoder, "encoder", lambda *args: ("x264enc",))
    monkeypatch.setattr(harness, "build_capture", lambda *args: None)
    def no_game():
        raise ValueError("no game")

    monkeypatch.setattr(harness, "game_pid", no_game)
    with pytest.raises(ValueError, match="test runtime"):
        harness.perform(tmp_path, {"action": "video", "name": "clip", "seconds": 1, "tick_frames": True})
    assert not (tmp_path / "game/frames.bin").exists()


def test_display_bit_packing_round_trip_and_invalid_fps_rejection(monkeypatch):
    """Bug: display() encodes the wrong arg bits for fps/all_characters/long_distance, decodes monitor (0) as 0
    instead of 'monitor', or posts invalid fps values to the runtime."""
    import struct
    import tempfile

    seen: list[tuple[int, int]] = []
    reply = [0]

    with tempfile.TemporaryFile() as mem:
        mem.truncate(128)
        fd = mem.fileno()

        def fake_cmd(memory, block, op, arg=0, data=b"", busy=0):
            seen.append((op, arg))
            os.pwrite(memory, struct.pack("<I", reply[0]), block + 48)

        monkeypatch.setattr(harness, "test_command", fake_cmd)
        reply[0] = 240 | 0x10000 | 0x40000
        assert harness.display(fd, 0, fps=240, all_characters=True, long_distance=False, fast_menu=True) == {
            "fps": 240, "all_characters": True, "long_distance": False, "fast_menu": True,
        }
        reply[0] = 0 | 0x30000
        assert harness.display(fd, 0, fps="monitor", fast_menu=False) == {
            "fps": "monitor", "all_characters": True, "long_distance": True, "fast_menu": False,
        }
        assert harness.display(fd, 0) == {
            "fps": "monitor", "all_characters": True, "long_distance": True, "fast_menu": False,
        }
        assert seen == [
            (harness.TestOp.DISPLAY, 240 | 0x30000 | 0x80000 | 0x300000),
            (harness.TestOp.DISPLAY, 1 | 0x200000),
            (harness.TestOp.DISPLAY, 0),
        ]
        for bad in (90, True, "bogus"):
            with pytest.raises(ValueError, match="fps"):
                harness.display(fd, 0, fps=bad)
        assert len(seen) == 3
        refusals = harness.OP_REFUSALS[harness.TestOp.DISPLAY]
        assert harness.TestResult.IN_BATTLE != harness.TestResult.BAD_VALUE
        assert "battle" in refusals[harness.TestResult.IN_BATTLE]
        assert "fps" in refusals[harness.TestResult.BAD_VALUE]


def test_route_toggles_fast_menu_and_always_restores_it_on_failure(tmp_path, monkeypatch):
    """Bugs: route() leaves fast_menu enabled after returning or failing (corrupting captures/timing), or aborts
    when driving an older DLL that does not support TestOp.DISPLAY."""
    (tmp_path / "evidence").mkdir()
    toggles: list[bool] = []
    fail_on_step = [False]
    refuse_display = [False]

    def fake_ask(root, request, timeout=30):
        if request["action"] == "display":
            if refuse_display[0]:
                raise harness.Refused(harness.TestResult.UNKNOWN_OP, "unknown op")
            toggles.append(bool(request["fast_menu"]))
            return {"ok": True, "fast_menu": bool(request["fast_menu"])}
        if request["action"] == "screen":
            return {"ok": True, "texts": [], "windows": [], "textures": [{"texture": "4085.0"}]}
        raise AssertionError(request)

    def fake_drive(root, keys, until, every, label, quick=False, before=None, fast=False):
        if fail_on_step[0]:
            raise RuntimeError("boom")
        return {"texts": [], "windows": [], "textures": [{"texture": "4085.6"}]}

    monkeypatch.setattr(harness, "ask", fake_ask)
    monkeypatch.setattr(harness, "drive_step", fake_drive)

    assert harness.route(tmp_path, "menu") == 0
    assert toggles == [True, False]

    toggles.clear()
    (tmp_path / "evidence/route.json").unlink()
    fail_on_step[0] = True
    assert harness.route(tmp_path, "menu") == 1
    assert toggles == [True, False]

    toggles.clear()
    fail_on_step[0] = False
    refuse_display[0] = True
    assert harness.route(tmp_path, "menu") == 0
    assert toggles == []


def test_wait_frames_handles_uint32_wrap_and_rejects_bad_counts():
    """Bug: wait_frames() subtracts without uint32 wrap handling and stalls across 0xFFFFFFFF -> 0, or accepts 0,
    negative, or boolean frame counts."""
    import struct
    import tempfile
    import threading
    import time

    with tempfile.TemporaryFile() as mem:
        mem.truncate(64)
        fd = mem.fileno()
        os.pwrite(fd, struct.pack("<I", 0xFFFFFFFE), 24)

        def advance():
            time.sleep(0.02)
            os.pwrite(fd, struct.pack("<I", 2), 24)

        worker = threading.Thread(target=advance)
        worker.start()
        try:
            assert harness.wait_frames(fd, 0, 3, 2.0) == {"frames": 4, "from": 0xFFFFFFFE, "to": 2}
        finally:
            worker.join()
        for bad in (0, -1, True, 60001):
            with pytest.raises(ValueError, match="wait-frames"):
                harness.wait_frames(fd, 0, bad, 1.0)
