#!/usr/bin/env python3
"""Wait for background jobs to exit or write a marker, using Linux pidfd and inotify with no sleep polling.

    python3 tools/wait_job.py --pid PID [--pid PID...] [--timeout SECONDS]
    python3 tools/wait_job.py --pid PID --log FILE --until REGEX [--timeout SECONDS]
    python3 tools/wait_job.py --path FILE [--pid PID] [--timeout SECONDS]

Exits 0 as soon as the marker appears (or every watched PID exits when no marker is given). Exits 1 immediately if
every watched PID dies before the marker appears, printing the log's tail. Exits 124 on timeout.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import re
import select
import sys
import time
from pathlib import Path

# Linux inotify constants: https://man7.org/linux/man-pages/man7/inotify.7.html
IN_MODIFY = 0x00000002
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_NONBLOCK = 0x00000800
IN_CLOEXEC = 0x00080000
WATCH_MASK = IN_MODIFY | IN_CLOSE_WRITE | IN_MOVED_TO | IN_CREATE


class _Inotify:
    """Thin wrapper over Linux inotify_init1 / inotify_add_watch on watched directories."""

    def __init__(self, paths: list[Path]) -> None:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.inotify_init1.argtypes = [ctypes.c_int]
        libc.inotify_init1.restype = ctypes.c_int
        libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        libc.inotify_add_watch.restype = ctypes.c_int
        self.fd = libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC)
        if self.fd < 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        watched: set[Path] = set()
        for target in paths:
            parent = target.resolve().parent
            if parent in watched:
                continue
            parent.mkdir(parents=True, exist_ok=True)
            wd = libc.inotify_add_watch(self.fd, os.fsencode(parent), WATCH_MASK)
            if wd < 0:
                err = ctypes.get_errno()
                self.close()
                raise OSError(err, os.strerror(err))
            watched.add(parent)

    def drain(self) -> None:
        while True:
            try:
                if not os.read(self.fd, 65536):
                    break
            except BlockingIOError:
                break

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


def _tail(path: Path | None, lines: int = 20) -> str:
    if path is None or not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(text[-lines:])


def _scan_log(log: Path, pattern: re.Pattern[str], offset: int) -> tuple[str | None, int]:
    if not log.is_file():
        return None, 0
    size = log.stat().st_size
    if size < offset:
        offset = 0
    with log.open("rb") as stream:
        stream.seek(offset)
        chunk = stream.read()
    new_offset = offset + len(chunk)
    text = chunk.decode("utf-8", errors="replace")
    for line in text.splitlines():
        if pattern.search(line):
            return line, new_offset
    return None, new_offset


def wait(pids: list[int] = (), log: Path | None = None, until: str | None = None,
         path: Path | None = None, timeout: float | None = None) -> tuple[int, str]:
    """Wait until `path` exists, `until` matches a line in `log`, or every PID in `pids` exits.
    Returns (exit_code, message)."""
    if sys.platform != "linux":
        raise RuntimeError("wait_job.py requires Linux pidfd_open and inotify")
    if not pids and path is None and (log is None or until is None):
        raise ValueError("give at least one of --pid, --path, or --log with --until")
    if (log is None) != (until is None) and path is None and not pids:
        raise ValueError("--until requires --log")
    if until is not None and log is None:
        raise ValueError("--until requires --log")

    pattern = re.compile(until) if until is not None else None
    has_marker = path is not None or pattern is not None
    offset = 0

    def check_marker() -> str | None:
        nonlocal offset
        if path is not None and path.exists():
            return f"path ready: {path}"
        if log is not None and pattern is not None:
            matched, offset = _scan_log(log, pattern, offset)
            if matched is not None:
                return matched
        return None

    if found := check_marker():
        return 0, found

    poller = select.poll()
    pidfds: dict[int, int] = {}
    watch_paths = [p for p in (log, path) if p is not None]
    notifier = _Inotify(watch_paths) if watch_paths else None
    try:
        if notifier is not None:
            poller.register(notifier.fd, select.POLLIN)
        for pid in dict.fromkeys(pids):
            try:
                pfd = os.pidfd_open(pid, 0)
            except ProcessLookupError:
                continue
            pidfds[pfd] = pid
            poller.register(pfd, select.POLLIN)

        if found := check_marker():
            return 0, found
        if pids and not pidfds:
            if has_marker:
                tail = _tail(log)
                return 1, "all watched PIDs exited before marker matched" + (f"\n{tail}" if tail else "")
            return 0, "all watched PIDs exited"

        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            wait_ms = -1
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    tail = _tail(log)
                    return 124, "timed out waiting" + (f"\n{tail}" if tail else "")
                wait_ms = max(1, int(remaining * 1000))
            events = poller.poll(wait_ms)
            if not events:
                continue
            for fd, _ in events:
                if notifier is not None and fd == notifier.fd:
                    notifier.drain()
                elif fd in pidfds:
                    poller.unregister(fd)
                    os.close(fd)
                    del pidfds[fd]
            if found := check_marker():
                return 0, found
            if pids and not pidfds:
                if has_marker:
                    tail = _tail(log)
                    return 1, "all watched PIDs exited before marker matched" + (f"\n{tail}" if tail else "")
                return 0, "all watched PIDs exited"
    finally:
        for pfd in list(pidfds):
            os.close(pfd)
        if notifier is not None:
            notifier.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pid", type=int, action="append", default=[], help="process id to watch (repeatable)")
    parser.add_argument("--log", type=Path, help="log file to watch for --until and report on failure")
    parser.add_argument("--until", help="regex that ends the wait when matched in --log")
    parser.add_argument("--path", type=Path, help="file or directory whose creation ends the wait")
    parser.add_argument("--timeout", type=float, help="maximum seconds to wait (exit 124 on timeout)")
    args = parser.parse_args(argv)
    try:
        code, message = wait(args.pid, args.log, args.until, args.path, args.timeout)
    except (OSError, ValueError, RuntimeError, re.error) as exc:
        print(f"wait_job: {exc}", file=sys.stderr)
        return 2
    stream = sys.stdout if code == 0 else sys.stderr
    if message:
        print(message, file=stream, flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
