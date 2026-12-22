"""Local feedback only. A single-threaded parent keeps libraries warm, never the code being tested."""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.metadata
import os
import subprocess
import sys
import sysconfig
import tempfile
import time
import traceback
from pathlib import Path

import checkout


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


SAME_RESULT_WITHOUT_PLUGINS = {"tests/test_frame_tie.py", "tests/test_menu_sheets.py", "tests/test_display_fit.py"}
ENVIRONMENT = {Path(sys.executable), Path(sys.prefix) / "pyvenv.cfg", Path(sysconfig.get_path("purelib"))}


def stamps() -> dict[Path, tuple]:
    paths = [Path(os.fsdecode(p)) for p in git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split(b"\0") if p]
    paths.append(checkout.config())
    paths.extend(ENVIRONMENT)
    result = {}
    for p in paths:
        try:
            s = p.stat()
        except FileNotFoundError:
            continue
        result[p] = (s.st_ino, s.st_size, s.st_ctime_ns, s.st_mtime_ns, s.st_mode)
    return result


IN_ATTRIB, IN_CLOSE_WRITE, IN_MOVED_FROM, IN_MOVED_TO, IN_CREATE, IN_DELETE = 0x04, 0x08, 0x40, 0x80, 0x100, 0x200


def wait_for_save(state):
    """Return on a save, or after 2 s, and at once when a file has changed since state was taken: a save made before the
    watches exist notifies no one. Notifications only wake the watcher. A full scan also catches lost events and new
    directories."""
    if sys.platform != "linux":
        time.sleep(0.15)
        return
    import ctypes
    import select

    libc = ctypes.CDLL(None)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0:
        time.sleep(0.15)
        return
    try:
        events = IN_ATTRIB | IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE
        for parent in {p.parent for p in state}:
            libc.inotify_add_watch(fd, os.fsencode(parent), events)
        if stamps() == state:
            select.select([fd], [], [], 2)
    finally:
        os.close(fd)


def read(paths) -> dict[Path, bytes]:
    result = {}
    for p in paths:
        try:
            if p not in ENVIRONMENT and p.is_file():
                result[p] = p.read_bytes()
        except FileNotFoundError:
            continue
    return result


def functions(source: bytes) -> dict[str, str]:
    return {node.name: ast.dump(node) for node in ast.parse(source).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def suggest(changed, old, new) -> list[str]:
    tests = {p for p in new if p.match("tests/test_*.py")}
    if edited := tests.intersection(changed):
        return sorted(map(str, edited))
    names = set()
    for p in changed:
        if p.suffix == ".h":
            names.add(f'#include "{p.name}"'.encode())
        if p.suffix == ".py":
            try:
                before = functions(old.get(p, b""))
            except SyntaxError:
                before = {}
            after = functions(new.get(p, b""))
            names.update(n.encode() for n in after.keys() | before.keys() if after.get(n) != before.get(n))
    return sorted(str(p) for p in tests if any(name in new[p] for name in names))


def run(target: str, warm: bool, core: bool) -> tuple[int, str]:
    args = ["-q", "-p", "no:cacheprovider", target]
    # Python reuses the bytecode of a source whose timestamp and size are unchanged, even when its text differs:
    # https://docs.python.org/3/reference/import.html#cached-bytecode-invalidation
    with tempfile.TemporaryDirectory() as cache, tempfile.TemporaryFile() as output:
        if not warm:
            code = subprocess.run([sys.executable, "-B", "-X", f"pycache_prefix={cache}", "-m", "pytest", *args],
                                  stdout=output, stderr=subprocess.STDOUT).returncode
        else:
            import pytest

            sys.stdout.flush()
            sys.stderr.flush()
            pid = os.fork()
            if not pid:
                os.dup2(output.fileno(), 1)
                os.dup2(output.fileno(), 2)
                sys.pycache_prefix, sys.dont_write_bytecode = cache, True
                code = 2
                try:
                    code = int(pytest.main((["--disable-plugin-autoload"] if core else []) + args))
                except BaseException:
                    traceback.print_exc()
                finally:
                    sys.stdout.flush()
                    sys.stderr.flush()
                    os._exit(code)
            try:
                code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
            except KeyboardInterrupt:
                os.waitpid(pid, 0)
                raise
        output.seek(0)
        return code, output.read().decode(errors="replace")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", help="pin a test file or FILE::test")
    parser.add_argument("--once", action="store_true", help="exit after the first current result")
    args = parser.parse_args()
    if args.target and (not args.target.startswith("tests/") or not args.target.split("::")[0].endswith(".py")
                        or ".." in Path(args.target).parts):
        parser.error("choose tests/FILE.py or tests/FILE.py::test")
    warm = sys.platform == "linux" and Path("/proc/self/task").is_dir()
    if warm:
        import capstone, pytest, PIL.Image, PIL.ImageDraw, PIL.ImageFilter  # noqa: F401

        warm = len(list(Path("/proc/self/task").iterdir())) == 1
    plugins = {ep.name for ep in importlib.metadata.entry_points(group="pytest11")}
    core = not plugins - {"xdist", "xdist.looponfail", "hypothesispytest"} and not os.getenv("PYTEST_ADDOPTS")
    state = stamps()
    current = read(state)
    changed = set()
    if not args.target:
        changed = {Path(os.fsdecode(p)) for p in git("diff", "--name-only", "-z", "--no-renames", "HEAD").split(b"\0") if p}
    tracked = {Path(os.fsdecode(p)) for p in git("ls-files", "-z").split(b"\0") if p}
    old = {p: git("show", f"HEAD:{p}") for p in changed if p.suffix == ".py"
           and subprocess.run(["git", "cat-file", "-e", f"HEAD:{p}"], stderr=subprocess.DEVNULL).returncode == 0}
    changed |= {p for p in current if not p.is_absolute() and p not in tracked}
    hashes = {p: hashlib.sha256(data).digest() for p, data in current.items()}
    failed = None
    while True:
        target = args.target or failed
        reason = "pinned" if args.target else "retry" if failed else "edited test or unique reference"
        if not target:
            try:
                choices = suggest(changed, old, current)
            except SyntaxError as exc:
                print(f"Syntax error in edited code: {exc}", flush=True)
                choices = []
            if len(choices) == 1:
                target = choices[0]
            else:
                print("Preview needs a focus. Choose a test or use tools/verify.py --plan.",
                      *choices, sep="\n", flush=True)
        code = 2
        superseded = False
        if target:
            p = Path(target.split("::")[0])
            digest = hashlib.sha256()
            for name, value in sorted(hashes.items()):
                digest.update(os.fsencode(name) + b"\0" + value)
            print(f"Preview {digest.hexdigest()[:12]}  {target} ({reason})", flush=True)
            standard = str(p) in SAME_RESULT_WITHOUT_PLUGINS and core and not any(
                b"hypothesis" in data or b"pytest_plugins" in data
                for path, data in current.items() if path == p or path.name == "conftest.py")
            code, output = run(target, warm and core, standard)
            if code < 0:
                output += f"Preview interrupted by signal {-code}\n"
            if stamps() == state:
                print(output, end="", flush=True)
                failed = target if code == 1 else None
                if args.once:
                    return code
            else:
                superseded = True
                print("Preview superseded by another save.", flush=True)
                failed = target
        elif args.once:
            return code
        while True:
            while (latest := stamps()) == state:
                wait_for_save(state)
            changed = {p for p in state.keys() | latest.keys() if state.get(p) != latest.get(p)}
            native = any(p.parts[0] == "native" for p in changed)
            if native or ENVIRONMENT & changed or any(p.name in {"uv.lock", "pyproject.toml", "watch.py", "checkout.py"}
                                                     for p in changed):
                rebuild = ["--reinstall-package", "wozmod-native"] if native else []
                os.execvp("uv", ["uv", "run", "--extra", "native", "--locked", *rebuild, "python", *sys.argv])
            updated = current.copy()
            for p in changed:
                updated.pop(p, None)
                hashes.pop(p, None)
            for p, data in read(changed & latest.keys()).items():
                updated[p] = data
                hashes[p] = hashlib.sha256(data).digest()
            mode_changed = any(state[p][-1] != latest[p][-1] for p in changed & latest.keys() & state.keys())
            old, current, state = current, updated, latest
            if current != old or mode_changed or superseded or args.once or not target or code:
                break
            print(f"Unchanged source. Retaining preview {digest.hexdigest()[:12]} for {target}.", flush=True)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
