"""tools/wait_job.py: event-driven Linux pidfd + inotify waiter with immediate exit on marker or process death."""

from __future__ import annotations

import subprocess
import sys
import threading
import time

import pytest

pytestmark = pytest.mark.linux_only("tools/wait_job.py uses Linux pidfd_open and inotify")


def test_wait_wakes_immediately_on_marker_and_fails_fast_when_pid_dies(tmp_path):
    """Bugs: a polling loop overshoots marker creation by seconds or keeps sleeping after the background job crashed;
    or misses a marker already written before the watch started."""
    import wait_job

    log = tmp_path / "job.log"
    proc = subprocess.Popen([sys.executable, "-c",
                             "import sys, time; time.sleep(0.15); "
                             "open(sys.argv[1], 'a', encoding='utf-8').write('step 1\\nDONE ready\\n'); "
                             "time.sleep(30)", str(log)])
    try:
        t0 = time.monotonic()
        code, msg = wait_job.wait(pids=[proc.pid], log=log, until=r"DONE \w+", timeout=5)
        elapsed = time.monotonic() - t0
        assert code == 0 and msg == "DONE ready" and elapsed < 1.5
    finally:
        proc.kill()
        proc.wait()

    code, msg = wait_job.wait(log=log, until=r"DONE \w+", timeout=1)
    assert code == 0 and msg == "DONE ready"

    crash_log = tmp_path / "crash.log"
    crash = subprocess.Popen([sys.executable, "-c",
                              "import sys, time; open(sys.argv[1], 'w', encoding='utf-8').write('boom\\n'); "
                              "time.sleep(0.1); sys.exit(1)", str(crash_log)])
    t0 = time.monotonic()
    code, msg = wait_job.wait(pids=[crash.pid], log=crash_log, until=r"NEVER", timeout=10)
    elapsed = time.monotonic() - t0
    crash.wait()
    assert code == 1 and "boom" in msg and elapsed < 1.5


def test_wait_watches_path_creation_and_timeout(tmp_path):
    """Bugs: wait_job misses a file created in the watched directory after startup, or hangs past --timeout."""
    import wait_job

    marker = tmp_path / "ready.flag"
    threading.Timer(0.1, lambda: marker.write_text("ok", encoding="utf-8")).start()
    t0 = time.monotonic()
    code, msg = wait_job.wait(path=marker, timeout=5)
    assert code == 0 and "ready.flag" in msg and time.monotonic() - t0 < 1.5

    code, _ = wait_job.wait(path=tmp_path / "absent.flag", timeout=0.1)
    assert code == 124
