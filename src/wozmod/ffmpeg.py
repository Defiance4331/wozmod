"""Running ffmpeg on many small inputs: batched into few processes, in parallel, with progress."""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from itertools import batched
from pathlib import Path

from wozmod import platform, resources
from wozmod.progress import check_cancelled, report
from wozmod.workers import ordered_map


BATCH = 8


def each(jobs: Iterable[tuple[list[str], bytes, list[str]]], count: int, workers: int | None = None,
         label: str = "converting audio", span: tuple[float, float] = (0.0, 1.0)) -> Iterator[bytes]:
    """Run ffmpeg once per (input options, input bytes, output options) job, BATCH jobs per process, and yield
    each output in the jobs' order. jobs is read a batch at a time as a process comes free, so a generator makes each
    job's input only when its batch starts and nothing holds all the inputs; each output is the caller's to keep or
    drop. count is how many jobs there are.

    label and span say what the progress view shows: the part of the voices stage this call covers.
    """
    import subprocess
    import tempfile

    finished = [0]

    def batch(part: tuple[tuple[list[str], bytes, list[str]], ...]) -> list[bytes]:
        with tempfile.TemporaryDirectory(prefix="wozmod-ffmpeg-", ignore_cleanup_errors=True) as folder:
            command = [resources.ffmpeg() or "ffmpeg", "-hide_banner", "-loglevel", "error", "-filter_threads", "1"]
            for k, (before, data, _) in enumerate(part):
                Path(folder, f"{k}.in").write_bytes(data)
                command += [*before, "-i", str(Path(folder, f"{k}.in"))]
            for k, (_, _, after) in enumerate(part):
                command += ["-map", f"{k}:a", *after, str(Path(folder, f"{k}.out"))]
            # ffmpeg reads commands from standard input: https://ffmpeg.org/ffmpeg.html#Main-options
            platform.run_hidden(command, capture_output=True, check=True, stdin=subprocess.DEVNULL)
            return [Path(folder, f"{k}.out").read_bytes() for k in range(len(part))]

    def progress(part: tuple) -> None:
        finished[0] += len(part)
        if label:
            report("voices", label, span[0] + (span[1] - span[0]) * finished[0] / count, (finished[0], count))
        else:
            check_cancelled()

    for outputs in ordered_map(batch, batched(jobs, BATCH, strict=False), workers or os.process_cpu_count(), progress):
        yield from outputs
