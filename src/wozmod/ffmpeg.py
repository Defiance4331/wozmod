"""Running ffmpeg on many small inputs: batched into few processes, in parallel, with progress."""

from __future__ import annotations

import os
from collections.abc import Iterable, Iterator
from itertools import batched
from pathlib import Path

from wozmod import platform, resources
from wozmod.progress import report
from wozmod.workers import ordered_map


# Clips per ffmpeg process: starting ffmpeg costs more than encoding one short clip, but each clip in a process
# keeps its own encoder alive, and 32 of them cost 12 % more CPU than 8 (measured, same output).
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
        # On Windows a virus scanner can hold a new file, so the folder delete fails; a leftover folder is harmless.
        with tempfile.TemporaryDirectory(prefix="wozmod-ffmpeg-", ignore_cleanup_errors=True) as folder:
            command = [resources.ffmpeg() or "ffmpeg", "-hide_banner", "-loglevel", "error", "-filter_threads", "1"]
            for k, (before, data, _) in enumerate(part):
                Path(folder, f"{k}.in").write_bytes(data)
                command += [*before, "-i", str(Path(folder, f"{k}.in"))]
            for k, (_, _, after) in enumerate(part):
                command += ["-map", f"{k}:a", *after, str(Path(folder, f"{k}.out"))]
            platform.run_hidden(command, capture_output=True, check=True, stdin=subprocess.DEVNULL)  # never read the terminal
            return [Path(folder, f"{k}.out").read_bytes() for k in range(len(part))]

    def progress(part: tuple) -> None:  # report() raises Cancelled when the player cancelled: no batch starts after
        finished[0] += len(part)
        report("voices", label, span[0] + (span[1] - span[0]) * finished[0] / count, (finished[0], count))

    for outputs in ordered_map(batch, batched(jobs, BATCH, strict=False), workers or os.process_cpu_count(), progress):
        yield from outputs
