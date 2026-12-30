#!/usr/bin/env python3
"""The checks that need real Windows but no game files, as .github/workflows/windows.yml runs them.

    python packaging/windows_check.py suite [--out DIR]
    python packaging/windows_check.py release ZIP PROBE

`suite` runs the test suite with a full ffmpeg on PATH (pinned in windows-build.json). It fails when a test fails, when a
test was skipped for another reason than being for Linux or needing a player's files (WOZMOD_... names them), and
when no test marked real_windows ran: those run nowhere else.

`release` takes a release's Windows zip as a player gets it. Both programs in it must start: wozmod.exe says its version,
wozmod-setup.exe opens its window. PROBE (windows_probe.py) stands in for the game beside the release's d3d9.dll:
Windows must load the DLL, and Direct3D 9 must draw through it on both kinds of device the game makes.

Both need a logged-in desktop, and `suite` administrator rights (the tests make symlinks). A GitHub-hosted runner gives
its jobs administrator rights; that it also gives them a desktop shows in the run.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PINS = REPO / "packaging/windows-build.json"
ZIP_NAME = re.compile(r"wozmod-(\d+\.\d+\.\d+)-windows\.zip")
LINUX, INPUT = "Linux only: ", "WOZMOD_"
SETUP_TITLE = "wozmod setup"


def ffmpeg(folder: Path) -> Path:
    """The folder of the pinned full ffmpeg, unpacked under folder."""
    pin = json.loads(PINS.read_text(encoding="utf-8"))["test_ffmpeg"]
    archive = folder / "ffmpeg.zip"
    # Not urllib: Python trusts only the root certificates Windows has already fetched, and curl has it fetch the rest:
    # https://github.com/python/cpython/issues/80192
    subprocess.run(["curl", "--fail", "--location", "--silent", "--show-error", "--retry", "3", "--output", str(archive),
                    pin["url"]], check=True)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != pin["sha256"]:
        raise SystemExit(f"{pin['url']} does not match its pinned SHA-256")
    with zipfile.ZipFile(archive) as unpacked:
        unpacked.extractall(folder)
    return next(folder.rglob("ffmpeg.exe")).parent


def problems(junit: Path) -> list[str]:
    """What is wrong with a suite's results: each test that failed or that Windows should have run and did not, or a run
    with no real_windows test in it."""
    found, ran = [], 0
    for case in ET.parse(junit).getroot().iter("testcase"):
        name = f"{case.get('classname')}::{case.get('name')}"
        skip = case.find("skipped")
        if case.find("failure") is not None or case.find("error") is not None:
            found.append(f"failed: {name}")
        elif skip is not None:
            why = skip.get("message") or ""
            if not (why.startswith(LINUX) or INPUT in why):
                found.append(f"skipped: {name}: {why}")
        else:
            ran += any(p.get("name") == "only_on" and p.get("value") == "real_windows" for p in case.iter("property"))
    return found or ([] if ran else ["no real_windows test ran"])


def suite(out: Path) -> list[str]:
    out.mkdir(parents=True, exist_ok=True)
    junit = out / "junit.xml"
    junit.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        environment = {**os.environ, "PATH": f"{ffmpeg(Path(folder))};{os.environ['PATH']}"}
        status = subprocess.run([sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "-n", "auto", "--dist",
                                 "loadgroup", f"--junitxml={junit}"], cwd=REPO, env=environment).returncode
    if not junit.is_file():
        return [f"pytest wrote no results (exit {status})"]
    return problems(junit) or ([f"pytest ended with {status}"] if status else [])


def windows_titled(title: str) -> int:
    """How many visible windows have this title."""
    user32, count = ctypes.WinDLL("user32"), 0

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(window, _):
        nonlocal count
        text = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(ctypes.c_void_p(window), text, 256)
        count += text.value == title and bool(user32.IsWindowVisible(ctypes.c_void_p(window)))
        return True

    user32.EnumWindows(each, None)
    return count


def setup_opens(program: Path, seconds: float = 60) -> bool:
    """Whether the setup window shows and stays. A failed start shows a message box with the same title, and then the
    program that should hold the window is gone."""
    child = subprocess.Popen([program])
    try:
        deadline = time.monotonic() + seconds
        while not windows_titled(SETUP_TITLE):
            if child.poll() is not None or time.monotonic() > deadline:
                return False
            time.sleep(0.5)
        time.sleep(3)
        running = subprocess.run(["tasklist", "/fi", "imagename eq wozmod.exe", "/nh"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        return child.poll() is None and "wozmod.exe" in running.stdout
    finally:
        subprocess.run(["taskkill", "/f", "/t", "/pid", str(child.pid)], capture_output=True)


def release(package: Path, probe: Path) -> list[str]:
    if not (named := ZIP_NAME.fullmatch(package.name)):
        return [f"{package.name} is not a Windows release zip"]
    found = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        with zipfile.ZipFile(package) as unpacked:
            unpacked.extractall(folder)
        root = Path(folder) / package.stem
        said = subprocess.run([root / "wozmod.exe", "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(f"wozmod.exe --version: {said.stdout.strip()}")
        if said.returncode or said.stdout.strip() != f"wozmod {named[1]}":
            found.append(f"wozmod.exe --version ended with {said.returncode}: {said.stdout}{said.stderr}")
        if not setup_opens(root / "wozmod-setup.exe"):
            found.append("wozmod-setup.exe opened no window")
        game = Path(folder) / "game"
        (game / "wozmod").mkdir(parents=True)
        (game / "d3d9.dll").write_bytes((root / "_internal/d3d9.dll").read_bytes())
        (game / "OROCHI_Z.exe").write_bytes(probe.read_bytes())
        drew = subprocess.run([game / "OROCHI_Z.exe"], cwd=game, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=120)
        print(drew.stdout)
        if drew.returncode:
            found.append(f"the stand-in game ended with {drew.returncode:#x}: {drew.stdout.strip()[-300:]}")
        from wozmod.runtime.diagnostics import release_problems
        folder = game / "wozmod"
        record = folder / "session.bin"
        report = folder / "reports/latest.txt"
        found.extend(release_problems(record.read_bytes() if record.exists() else b"",
                                      report.read_text(encoding="ascii") if report.exists() else "", probe=True))
        if list(folder.glob("runtime*.log")):
            found.append("the release created a private developer log without consent")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("suite").add_argument("--out", type=Path, default=REPO / "work/windows-check")
    package = commands.add_parser("release")
    package.add_argument("zip", type=Path)
    package.add_argument("probe", type=Path)
    options = parser.parse_args()
    found = suite(options.out.resolve()) if options.command == "suite" else release(options.zip.resolve(), options.probe.resolve())
    for line in found:
        print(f"windows_check: {line}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
