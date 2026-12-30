"""Export this machine's input paths, so tests that need stock or donor files run instead of skipping.

The paths live in the `[tests]` table of the main checkout's `work/harness.toml` (ignored, per machine; a linked
checkout reads the main checkout's; `WOZMOD_HARNESS_CONFIG` names another file). A variable already set in the
environment wins.

An ordinary run can omit game inputs. Verification requires the selected integration tests to run.
Release requires all applicable tests to run.
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import checkout
import pytest

RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
MACHINE = pytest.StashKey[int | None]()
REQUIRE_INPUTS = os.environ.get("WOZMOD_REQUIRE_INPUTS") == "1"
os.environ.update(checkout.inputs())
if os.name == "posix":
    os.environ.setdefault("WOZMOD_DLL_CACHE", str(checkout.work() / "verify/dll-cache"))
TEST_TMP = Path(__file__).resolve().parents[1] / "work" / "test-tmp"
TEST_TMP.mkdir(parents=True, exist_ok=True)
os.environ["TMPDIR"] = str(TEST_TMP)
# gettempdir() caches its answer: https://docs.python.org/3/library/tempfile.html#tempfile.tempdir
tempfile.tempdir = None


C_LIBRARY = "C logic compiled for the host with cc; the Wine stand-in exes cover the DLL on Windows"
FONT_PYTHON = ("draws with the font Python (the pinned renderer, tools/sdk/prepare-renderer), a developer tool; "
               "players get what it draws in lettering.zip")
WINE_PREFIX = "runs stand-in Windows programs under Wine on Linux"
LINUX_FIXTURES = {"c_library": C_LIBRARY, "font_python": FONT_PYTHON, "wine_prefix": WINE_PREFIX}
REAL_WINDOWS = sys.platform == "win32" and not hasattr(ctypes.CDLL("ntdll"), "wine_get_version")
SYSTEM_MARKS = {"linux_only": (sys.platform == "linux", "Linux only"),
                "real_windows": (REAL_WINDOWS, "Windows only, not Wine")}
ELSEWHERE = pytest.StashKey[bool]()


def _private_display() -> subprocess.Popen | None:
    """Point the run at a private virtual display (Xvfb), so a Wine program a test starts opens its windows there and
    never on the desktop, where it takes the focus from whatever the user is doing. Without Xvfb, no display at all."""
    if not shutil.which("Xvfb"):
        return None
    read, write = os.pipe()
    server = subprocess.Popen(["Xvfb", "-displayfd", str(write), "-nolisten", "tcp", "-noreset", "-screen", "0",
                               "1280x1024x24"], pass_fds=(write,), stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)
    os.close(write)
    with os.fdopen(read, encoding="ascii") as numbers:
        number = numbers.readline().strip()
    if number:
        os.environ["DISPLAY"] = f":{number}"
    return server


def pytest_configure(config) -> None:
    config.addinivalue_line("markers", "slow_first: a test of 2 s or more, started before the others")
    config.addinivalue_line("markers", "linux_only(reason): skipped on other systems, with the reason, which is required")
    config.addinivalue_line("markers", "real_windows(reason): skipped but on Windows itself (not Wine), with the reason "
                            "(what Wine cannot show), which is required")
    if os.name == "posix" and not hasattr(config, "workerinput"):
        if getattr(config.option, "numprocesses", None) not in (None, 0):
            import machine_lock

            config.stash[MACHINE] = machine_lock.hold("test", "this test run")

        os.environ.pop("DISPLAY", None)
        os.environ.pop("WAYLAND_DISPLAY", None)


@pytest.fixture(scope="session")
def window():
    """Load Tk only when a test needs the setup window."""
    pytest.importorskip("tkinter", exc_type=ImportError)
    from wozmod import window

    return window


@pytest.fixture(scope="session")
def private_display():
    server = _private_display() if os.name == "posix" else None
    try:
        yield
    finally:
        if server:
            server.terminate()
            server.wait()
            os.environ.pop("DISPLAY", None)


def _wine_template() -> Path:
    import fcntl
    import getpass
    import hashlib

    wine_bin = Path(shutil.which("wine")).resolve()
    version = subprocess.check_output([str(wine_bin), "--version"], text=True, encoding="utf-8").strip()
    stamp = f"{getpass.getuser()}\n{wine_bin}\n{wine_bin.stat().st_mtime_ns}\n{version}\n"
    base = checkout.work() / "verify/wine-test-template"
    target = base / hashlib.sha256(stamp.encode()).hexdigest()[:16]
    if target.is_dir():
        return target
    base.mkdir(parents=True, exist_ok=True)
    with target.with_suffix(".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if target.is_dir():
            return target
        partial = target.with_suffix(".partial")
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir()
        env = {**os.environ, "WINEPREFIX": str(partial), "WINEDEBUG": "-all", "WINEDLLOVERRIDES": "mscoree,mshtml="}
        subprocess.run(["wineboot", "-i"], env=env, check=True, capture_output=True, timeout=120)
        subprocess.run(["wineserver", "-w"], env=env, check=True, timeout=60)
        partial.rename(target)
    return target


@pytest.fixture(scope="session")
def wine_prefix(private_display, tmp_path_factory):
    """wine_prefix(overrides='mscoree,mshtml=') -> env dict: a worker-local Wine prefix cloned via reflink from the
    shared machine template with a warmed persistent wineserver on /dev/null so subprocess pipe capture returns as
    soon as the test executable exits."""
    if os.name != "posix" or not shutil.which("wine"):
        pytest.skip("wine absent")
    template = _wine_template()
    prefix = tmp_path_factory.mktemp("wine-session") / "prefix"
    subprocess.run(["cp", "--reflink=auto", "-a", str(template), str(prefix)], check=True)
    base = {**os.environ, "WINEPREFIX": str(prefix), "WINEDEBUG": "-all", "WINEDLLOVERRIDES": "mscoree,mshtml="}
    subprocess.run(["wineserver", "-p"], env=base, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, check=True)
    subprocess.run(["wine", "cmd", "/c", "exit", "0"], env=base, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, check=True, timeout=60)

    def env(overrides: str = "mscoree,mshtml=") -> dict[str, str]:
        return {**os.environ, "WINEPREFIX": str(prefix), "WINEDEBUG": "-all", "WINEDLLOVERRIDES": overrides}

    try:
        yield env
    finally:
        subprocess.run(["wineserver", "-k"], env=base, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)


# before xdist reads xdist_group: https://github.com/pytest-dev/pytest-xdist/blob/v3.8.0/src/xdist/remote.py#L236-L254
@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items, config) -> None:
    """Keep the tests that share a module fixture on one worker, and move the slow_first tests to the front.

    xdist hands tests to any worker, and each worker makes its own copy of a module fixture: the step keys' builds
    ran twice at once (31 minutes each), the voice maps' three times. xdist starts tests in the sorted order, so a
    slow test that sorts late keeps one worker busy after the others are done (the fast run took 20 s instead of 15).
    """
    if os.environ.get("WOZMOD_STRICT_SELECTION") == "1":
        files = {item.nodeid.split("::")[0] for item in items}
        for target in config.args:
            path = target.split("::")[0]
            if path.endswith(".py") and path not in files:
                raise pytest.UsageError(f"no tests collected from {path}")
    for item in items:
        if config.pluginmanager.hasplugin("xdist") and any(defs[-1].scope == "module" for defs in item._fixtureinfo.name2fixturedefs.values()):
            item.add_marker(pytest.mark.xdist_group(item.module.__name__))
        _system_marks(item)
    items.sort(key=lambda item: item.get_closest_marker("slow_first") is None)


def _system_marks(item) -> None:
    """Skip a linux_only or real_windows test elsewhere, saying why; refuse the mark without a reason, which would
    hide the why."""
    for fixture, reason in LINUX_FIXTURES.items():
        if fixture in item.fixturenames:
            item.add_marker(pytest.mark.linux_only(reason))
    for name, (here, label) in SYSTEM_MARKS.items():
        for mark in item.iter_markers(name):
            reason = mark.args[0] if mark.args else mark.kwargs.get("reason")
            if not isinstance(reason, str) or not reason.strip():
                raise pytest.UsageError(f"{item.nodeid}: pytest.mark.{name} needs a reason (why it runs only there)")
            if not here:
                item.add_marker(pytest.mark.skip(reason=f"{label}: {reason}"))
                item.stash[ELSEWHERE] = True
                item.user_properties.append(("other_platform", name))
            else:
                item.user_properties.append(("only_on", name))


@pytest.fixture(autouse=True)
def _temporary_folder_left_as_found():
    """Bug: a test sets TMPDIR for its own folder, Python caches that folder as the temporary folder, pytest deletes
    it once the test passes, and a later test on the same worker fails to make a temporary file. That later test
    depends on which tests share its worker, so the failure looks random; this names the test that left it."""
    yield
    assert Path(tempfile.gettempdir()).resolve() == TEST_TMP.resolve(), (
        f"this test left Python's temporary folder at {tempfile.gettempdir()}: set tempfile.tempdir with monkeypatch")


def pytest_collectreport(report):
    if os.environ.get("WOZMOD_STRICT_SELECTION") == "1" and report.skipped:
        report.outcome = "failed"
        report.longrepr = f"required collection skipped: {report.longrepr}"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    report = (yield).get_result()
    if REQUIRE_INPUTS and report.skipped and not hasattr(report, "wasxfail") and not item.stash.get(ELSEWHERE, False):
        reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
        if os.environ.get("WOZMOD_STRICT_SELECTION") or all(os.environ.get(name) for name in re.findall(r"WOZMOD_[A-Z0-9_]+", reason)):
            report.outcome = "failed"
            report.longrepr = f"required test skipped: {reason}"


# outside the terminal reporter, which prints the counts: https://github.com/pytest-dev/pytest/blob/9.1.1/src/_pytest/terminal.py#L957-L993
@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_sessionfinish(session):
    """End the output with the failed and errored tests' ids, so `pytest -q | tail -1` names what to rerun instead
    of only counting it. A run with none adds nothing."""
    result = yield
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None and not hasattr(session.config, "workerinput"):
        named = [f"{kind}: " + " ".join(dict.fromkeys(report.nodeid for report in reporter.stats.get(kind, [])))
                 for kind in ("failed", "error") if reporter.stats.get(kind)]
        if named:
            reporter.write_line("; ".join(named))
    return result


@pytest.fixture(scope="session")
def c_library(tmp_path_factory):
    """Compile C test glue against runtime/ with the DLL's warning flags, and load it: c_library(name, source).

    Its users are linux_only (C_LIBRARY): the flags, cc and .so are the Linux host's."""
    compiler = shutil.which("cc")
    if not compiler:
        pytest.skip("a native C compiler is unavailable")

    def build(name: str, source: str) -> ctypes.CDLL:
        directory = tmp_path_factory.mktemp(name)
        (directory / f"{name}.c").write_text(source, encoding="utf-8")
        subprocess.run([compiler, "-std=c11", "-O2", "-Wall", "-Werror", "-shared", "-fPIC", "-I", str(RUNTIME),
                        str(directory / f"{name}.c"), "-o", str(directory / f"{name}.so")], check=True)
        return ctypes.CDLL(str(directory / f"{name}.so"))

    return build


@pytest.fixture(scope="session")
def font_python() -> str:
    """The font Python (lettering.font_python), made on its first use.

    Its users are linux_only (FONT_PYTHON)."""
    from wozmod.art import lettering

    if missing := [tool for tool in ("docker", "bwrap") if not shutil.which(tool)]:
        pytest.skip(f"the pinned font renderer needs {' and '.join(missing)}")
    return lettering.font_python()


@pytest.fixture
def run_font_python(font_python, tmp_path):
    """run(code, *args): what code prints (JSON) under the font Python, in tmp_path, with src/ importable."""
    import json

    def run(code: str, *args):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        env["PYTHONPATH"] = os.pathsep.join(filter(None, (env.get("PYTHONPATH", ""), str(RUNTIME.parent / "src"))))
        done = subprocess.run([font_python, "-c", code, *map(str, args)],
                              cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8")
        assert done.returncode == 0, done.stdout + done.stderr
        return json.loads(done.stdout)

    return run


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    """Read-only installer output. Verify supplies a keyed build shared across workers.
    Direct pytest runs build each requested step once per worker in session storage."""
    import json

    import reference

    shared = {}

    def build(step: str, folder: Path) -> Path:
        if named := os.environ.get(f"WOZMOD_REFERENCE_{step.upper()}"):
            made = json.loads((Path(named) / "build.json").read_text(encoding="utf-8"))["key"]
            mine = reference.keys([step])[step]
            assert made == mine, f"{named} is the {step} build of another tree: its key is {made}, this tree's {mine}"
            return Path(named)
        if step not in shared:
            staging = folder / step
            staging.mkdir(parents=True)
            reference.build(step, staging)
            shared[step] = staging.rename(tmp_path_factory.mktemp("built") / step)
        return shared[step]

    return build


@pytest.fixture
def linked_worktree(tmp_path):
    """(main, worktree): a main checkout in tmp_path and a linked worktree of it, as `git worktree add` leaves them."""
    main, worktree = tmp_path / "main", tmp_path / "worktree"
    (main / ".git/worktrees/worktree").mkdir(parents=True)
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {main / '.git/worktrees/worktree'}\n", encoding="utf-8")
    return main, worktree


@pytest.fixture
def letters(monkeypatch):
    """letters(draw, **more): the art build letters each request with draw(request) -> (image, metrics) instead of
    the font Python; more gives the producer's other methods (native, latin, outlines)."""
    from types import SimpleNamespace

    from wozmod.art import lettering

    return lambda draw, **more: monkeypatch.setattr(lettering, "PRODUCER", SimpleNamespace(produce=draw, **more))


@pytest.fixture
def hires_sheet(monkeypatch, tmp_path):
    """hires_sheet(served, mapping, entry, item, dark=STYLE | plate=(w, h, band, per_col) | native=True, donors=None,
    **options) -> {(entry, item): (row, art)}: the rows vector.hires_bin writes when the stock texture `served`
    (power-of-two sides) at entry.item is its only large-menu texture, listed as a dark row of that style, a plate of
    that layout or a native menu label; art is each row's 3x sheet (level 0) decoded back from its DXT5 blocks.
    options go to hires_bin."""
    import io

    from PIL import Image

    from synthetic import g1t as synthetic_g1t
    from wozmod.art import vector, words
    from wozmod.art.hires import HIRES_PACKINGS, hires_extent, read_hires_bank
    from wozmod.formats.textures import PIXEL_FORMAT_BGRA8, PIXEL_FORMAT_DXT5, parse_g1t

    def g1t(pixel_format: int, width: int, height: int, payload: bytes) -> bytes:
        return synthetic_g1t((pixel_format, width.bit_length() - 1, height.bit_length() - 1, payload))

    def decoded(row) -> Image.Image:
        scale, levels = HIRES_PACKINGS[0]
        w, h = hires_extent(scale, row.w, row.h, row.band, row.per_col, levels)
        sides = [1 << (n - 1).bit_length() for n in (w, h)]
        pitch, blocks = w // 4 * 16, row.blocks[0][0]
        payload = b"".join(blocks[y * pitch:(y + 1) * pitch] + bytes(sides[0] // 4 * 16 - pitch) for y in range(h // 4))
        payload += bytes(sides[0] * sides[1] - len(payload))
        texture = parse_g1t(g1t(PIXEL_FORMAT_DXT5, *sides, payload)).textures[0]
        return Image.frombytes("RGBA", tuple(sides), texture.decode_rgba()).crop((0, 0, w, h))

    def sheet(served, mapping, entry, item, dark=None, plate=None, native=False, donors=None, **options):
        assert [dark is not None, plate is not None, native].count(True) == 1, "list the texture as one kind"
        monkeypatch.setattr(vector, "HIRES", [(entry, item, *plate)] if plate else [])
        monkeypatch.setattr(vector, "DARK", {(entry, item): dark} if dark else {})
        monkeypatch.setattr(vector, "HIRES_NATIVE_MENU", {(entry, item)} if native else set())
        monkeypatch.setattr(words, "DONORS", None)
        member = g1t(PIXEL_FORMAT_BGRA8, *served.size, served.tobytes("raw", "BGRA"))
        entries = tmp_path / "hires-entries"
        entries.mkdir(exist_ok=True)
        (entries / f"{entry}.bin").write_bytes((member + bytes(-len(member) % 2048)) * (item + 1))
        out = io.BytesIO()
        vector.hires_bin(entries, (mapping, donors or {}), out, **options)
        return {(row.entry, row.item): (row, decoded(row)) for row in read_hires_bank(out.getvalue())}

    return sheet
